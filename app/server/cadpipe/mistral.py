"""Minimal Mistral client with the same interface as OpenRouterClient (chat, image, list_models).

API notes (checked against docs.mistral.ai, Dec 2026):
- Chat: POST /v1/chat/completions (OpenAI-style messages, image_url parts, response_format json_object).
  `usage` has token counts only, no cost: the cost is estimated from app/agents/mistral_prices.yaml.
  Reasoning models may return `content` as a list of chunks (thinking + text); only text chunks are kept.
- Images: there is no image endpoint. A conversation (POST /v1/conversations) with the built-in
  `image_generation` tool makes the picture. Seen live (Dec 2026): the `tool.execution` entry has
  `info.result` = '{"url": "https://...blob.core.windows.net/...jpg?<signature>"}' and the reply text repeats it as
  a markdown image; that pre-signed URL is downloaded without the API key. The docs describe a `tool_file` chunk
  (file_id) instead, downloaded from GET /v1/files/{file_id}/content: handled too. The tool is given inline
  (model + tools); if the API wants an agent instead, one agent "cadpipe concept images" per model is created
  once and reused.
- Models: GET /v1/models -> data[] with id, capabilities {completion_chat, vision, function_calling, ...},
  max_context_length. No prices, and no usage/billing endpoint for a normal key.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import yaml

from .openrouter import ChatResult, ImageResult, LLMError

AGENT_NAME = "cadpipe concept images"
IMAGE_INSTRUCTIONS = ("Use the image generation tool to create exactly one image for the request. "
                      "Do not ask questions and do not describe the image afterwards.")


class MistralPrices:
    def __init__(self, path: Path):
        data = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
        self.models: dict[str, list[float]] = data.get("models") or {}
        self.image = float(data.get("image_generation") or 0)

    def per_m(self, model: str) -> tuple[float, float] | None:
        """[input, output] USD per 1M tokens for the longest matching prefix, or None."""
        best = max((p for p in self.models if model.startswith(p)), key=len, default=None)
        return tuple(self.models[best]) if best else None  # type: ignore[return-value]

    def cost(self, model: str, usage: dict[str, Any]) -> float:
        price = self.per_m(model)
        if not price:
            return 0.0
        tin = usage.get("prompt_tokens") or 0
        tout = (usage.get("completion_tokens") or 0) + (usage.get("connector_tokens") or 0)
        return (tin * price[0] + tout * price[1]) / 1_000_000


class MistralClient:
    def __init__(self, api_key: str, prices: MistralPrices, base_url: str = "https://api.mistral.ai/v1",
                 timeout: float = 600, transport: httpx.BaseTransport | None = None):
        if not api_key:
            raise LLMError("no Mistral API key")
        self.base_url = base_url.rstrip("/")
        self.prices = prices
        self.http = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {api_key}"}, transport=transport)
        self._no_reasoning_effort: set[str] = set()  # models that rejected the parameter
        self._agents: dict[str, str] = {}  # model -> agent id (fallback path for images)
        self._inline_images = True

    # ---------- http ----------
    def _send(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        return self.http.request(method, f"{self.base_url}{path}", json=body)

    def _json(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        r = self._send(method, path, body)
        try:
            data = r.json()
        except ValueError:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:500]}")
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {json.dumps(data)[:800]}")
        return data

    # ---------- chat ----------
    def chat(self, model, messages, *, temperature=None, reasoning_effort=None, json_mode=False) -> ChatResult:
        body: dict[str, Any] = {"model": model, "messages": messages}
        if temperature is not None:
            body["temperature"] = temperature
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if reasoning_effort and model not in self._no_reasoning_effort:
            body["reasoning_effort"] = reasoning_effort
        r = self._send("POST", "/chat/completions", body)
        if r.status_code in (400, 422) and "reasoning" in r.text and "reasoning_effort" in body:
            # this model doesn't take the setting: remember and ask again without it
            self._no_reasoning_effort.add(model)
            body.pop("reasoning_effort")
            r = self._send("POST", "/chat/completions", body)
        try:
            data = r.json()
        except ValueError:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:500]}")
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {json.dumps(data)[:800]}")
        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"empty response: {json.dumps(data)[:500]}")
        usage = data.get("usage") or {}
        return ChatResult(text=_text(choices[0]["message"].get("content")),
                          cost=self.prices.cost(data.get("model") or model, usage),
                          model=data.get("model", model), usage=usage)

    # ---------- images ----------
    def image(self, model, prompt, *, quality=None, references=None) -> ImageResult:
        """`model` is the chat model that calls Mistral's image tool. `quality` has no equivalent and is ignored.
        The tool only takes a text prompt, so reference images are refused."""
        if references:
            raise LLMError("Mistral's image tool can't take reference photos")
        data = None
        if self._inline_images:
            r = self._send("POST", "/conversations", {
                "model": model, "inputs": prompt, "instructions": IMAGE_INSTRUCTIONS,
                "tools": [{"type": "image_generation"}], "store": False})
            if r.status_code in (400, 404, 422):
                self._inline_images = False  # this API wants an agent: use the fallback from now on
            else:
                try:
                    data = r.json()
                except ValueError:
                    raise LLMError(f"HTTP {r.status_code}: {r.text[:500]}")
                if r.status_code >= 400:
                    raise LLMError(f"HTTP {r.status_code}: {json.dumps(data)[:800]}")
        if data is None:
            data = self._json("POST", "/conversations",
                              {"agent_id": self._agent(model), "inputs": prompt, "store": False})
        content, media_type = self._fetch_image(data.get("outputs") or [])
        usage = data.get("usage") or {}
        n = (usage.get("connectors") or {}).get("image_generation", 1)
        return ImageResult(data=content, media_type=media_type,
                           cost=self.prices.cost(model, usage) + n * self.prices.image)

    def _fetch_image(self, outputs: list[dict[str, Any]]) -> tuple[bytes, str]:
        # 1) a file on Mistral (documented shape)
        for out in outputs:
            for c in out.get("content") if isinstance(out.get("content"), list) else []:
                if c.get("type") == "tool_file":
                    r = self.http.get(f"{self.base_url}/files/{c['file_id']}/content",
                                      headers={"Accept": "application/octet-stream"})
                    if r.status_code >= 400:
                        raise LLMError(f"image download failed: HTTP {r.status_code}: {r.text[:300]}")
                    try:  # tidy up: the picture is stored in the project, not on Mistral
                        self.http.delete(f"{self.base_url}/files/{c['file_id']}")
                    except httpx.HTTPError:
                        pass
                    ftype = (c.get("file_type") or "png").lower().replace("jpg", "jpeg")
                    return r.content, f"image/{ftype}"
        # 2) a pre-signed URL in the tool result, or the markdown image in the reply
        urls = []
        for out in outputs:
            if out.get("type") == "tool.execution":
                try:
                    urls.append(json.loads((out.get("info") or {}).get("result") or "{}").get("url"))
                except (ValueError, AttributeError):
                    pass
        said = " ".join(_text(out.get("content")) for out in outputs)
        urls += re.findall(r"!\[[^\]]*\]\((https://[^)\s]+)\)", said)
        for url in [u for u in urls if isinstance(u, str) and u.startswith("https://")]:
            r = httpx.get(url, timeout=120, follow_redirects=True)  # no Authorization: the URL is signed
            # the storage host sends application/octet-stream, so go by the file's first bytes
            mime = _image_type(r.content) if r.status_code < 400 else None
            if mime:
                return r.content, mime
        said = re.sub(r"[?][^)\s]*", "", said)  # drop URL signatures from the error
        raise LLMError(f"Mistral returned no image: {said[:300] or 'empty reply'}")

    def _agent(self, model: str) -> str:
        """Id of the reusable image agent for this model; created once on the account."""
        if model in self._agents:
            return self._agents[model]
        listing = self._json("GET", "/agents?page_size=100")
        for a in listing if isinstance(listing, list) else listing.get("data", []):
            if a.get("name") == AGENT_NAME and a.get("model") == model:
                self._agents[model] = a["id"]
                return a["id"]
        a = self._json("POST", "/agents", {
            "model": model, "name": AGENT_NAME, "description": "Concept images for agentic-cad-pipeline",
            "instructions": IMAGE_INSTRUCTIONS, "tools": [{"type": "image_generation"}]})
        self._agents[model] = a["id"]
        return a["id"]

    # ---------- catalog ----------
    def list_models(self, output_modalities: str | None = None) -> list[dict[str, Any]]:
        r = self.http.get(f"{self.base_url}/models")
        r.raise_for_status()
        data = r.json()
        return data.get("data", []) if isinstance(data, dict) else data

    def key_info(self) -> dict[str, Any]:
        raise LLMError("Mistral has no usage endpoint for a normal API key")


def _text(content: Any) -> str:
    """Message content as text: a string, or the text chunks of a chunk list (thinking chunks dropped)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def _image_type(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None
