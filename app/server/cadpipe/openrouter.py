"""Minimal OpenRouter client: chat, image generation, model catalog, key/spend info.

API notes (checked against OpenRouter docs, Dec 2026):
- Chat: POST /chat/completions (OpenAI-compatible). `usage.cost` is included in every response.
- Images: POST /images with {model, prompt, quality?, input_references?} -> data[i].b64_json, usage.cost.
  input_references = [{"type": "image_url", "image_url": {"url": "data:image/...;base64,..."}}].
  GET /images/models -> supported_parameters.input_references {min, max} (absent = no reference images).
- Models: GET /models (filter output_modalities=image for image models).
- Key: GET /key -> data.usage, usage_monthly, limit, limit_remaining.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx


class LLMError(Exception):
    pass


@dataclass
class ChatResult:
    text: str
    cost: float = 0.0
    model: str = ""
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass
class ImageResult:
    data: bytes
    media_type: str = "image/png"
    cost: float = 0.0


class LLM(Protocol):
    def chat(self, model: str, messages: list[dict[str, Any]], *, temperature: float | None = None,
             reasoning_effort: str | None = None, json_mode: bool = False) -> ChatResult: ...

    def image(self, model: str, prompt: str, *, quality: str | None = None,
              references: list[str] | None = None) -> ImageResult: ...


def image_part(path: Path) -> dict[str, Any]:
    """OpenAI-style content part with an image as data URL."""
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    b64 = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def extract_json(text: str) -> Any:
    """Parse the first JSON object/array in a model reply (tolerates code fences and prose)."""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    candidate = m.group(1) if m else text
    pairs = [("{", "}"), ("[", "]")]
    # Try whichever bracket opens first, so a top-level array isn't mistaken for its first object.
    pairs.sort(key=lambda p: candidate.find(p[0]) if candidate.find(p[0]) != -1 else len(candidate))
    for opener, closer in pairs:
        start, end = candidate.find(opener), candidate.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(candidate[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError(f"no JSON found in reply: {text[:300]}")


def extract_code(text: str) -> str:
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    if "import" in text and "part" in text:
        return text.strip() + "\n"
    raise LLMError("no python code block in reply")


class OpenRouterClient:
    def __init__(self, api_key: str, base_url: str = "https://openrouter.ai/api/v1", timeout: float = 600):
        if not api_key:
            raise LLMError("OPENROUTER_API_KEY is not set")
        self.base_url = base_url.rstrip("/")
        self.http = httpx.Client(
            timeout=timeout,
            headers={"Authorization": f"Bearer {api_key}",
                     "HTTP-Referer": "https://github.com/agentic-cad-pipeline",
                     "X-Title": "agentic-cad-pipeline"},
        )

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        r = self.http.post(f"{self.base_url}{path}", json=body)
        try:
            data = r.json()
        except ValueError:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:500]}")
        if r.status_code >= 400 or data.get("error"):
            raise LLMError(f"HTTP {r.status_code}: {json.dumps(data.get('error', data))[:800]}")
        return data

    def chat(self, model, messages, *, temperature=None, reasoning_effort=None, json_mode=False) -> ChatResult:
        body: dict[str, Any] = {"model": model, "messages": messages}
        if temperature is not None:
            body["temperature"] = temperature
        if reasoning_effort:
            body["reasoning"] = {"effort": reasoning_effort}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        data = self._post("/chat/completions", body)
        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"empty response: {json.dumps(data)[:500]}")
        usage = data.get("usage") or {}
        return ChatResult(text=choices[0]["message"].get("content") or "", cost=float(usage.get("cost") or 0),
                          model=data.get("model", model), usage=usage)

    def image(self, model, prompt, *, quality=None, references=None) -> ImageResult:
        body: dict[str, Any] = {"model": model, "prompt": prompt}
        if quality:
            body["quality"] = quality
        if references:
            body["input_references"] = [{"type": "image_url", "image_url": {"url": u}} for u in references]
        data = self._post("/images", body)
        items = data.get("data") or []
        if not items or not items[0].get("b64_json"):
            raise LLMError("image response contained no image")
        usage = data.get("usage") or {}
        return ImageResult(data=base64.b64decode(items[0]["b64_json"]),
                           media_type=items[0].get("media_type") or "image/png",
                           cost=float(usage.get("cost") or 0))

    def list_models(self, output_modalities: str | None = None) -> list[dict[str, Any]]:
        params = {"output_modalities": output_modalities} if output_modalities else None
        r = self.http.get(f"{self.base_url}/models", params=params)
        r.raise_for_status()
        return r.json().get("data", [])

    def list_image_models(self) -> list[dict[str, Any]]:
        """Image models with their parameters (incl. input_references)."""
        r = self.http.get(f"{self.base_url}/images/models")
        r.raise_for_status()
        return r.json().get("data", [])

    def key_info(self) -> dict[str, Any]:
        r = self.http.get(f"{self.base_url}/key")
        r.raise_for_status()
        return r.json().get("data", {})
