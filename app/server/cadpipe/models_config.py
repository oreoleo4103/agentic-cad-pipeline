"""Role definitions, default models for new keys (app/agents/models.yaml) and the OpenRouter model catalog."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import yaml

# Role definitions: what each role needs from a model, and which settings it has.
ROLES: dict[str, dict[str, Any]] = {
    "brainstorm": {"label": "Brainstorm", "input": ["text", "image"], "output": "text",  # sees project photos
                   "settings": {"temperature": 1.1, "runs": 3, "ideas_per_run": 6}},
    "idea_filter": {"label": "Idea filter", "input": ["text"], "output": "text",
                    "settings": {"keep": 8}},
    # turns one idea (+ the photos it names) into a precise prompt for the image model
    "image_brief": {"label": "Image brief", "input": ["text", "image"], "output": "text",
                    "settings": {}},
    "concept_image": {"label": "Concept image", "input": ["text"], "output": "image",
                      "settings": {"quality": "medium", "top_n": 3}},
    "spec": {"label": "Spec", "input": ["text", "image"], "output": "text",
             "settings": {"reasoning_effort": "high"}},
    "coder": {"label": "Coder", "input": ["text"], "output": "text",
              "settings": {"reasoning_effort": "medium", "max_iterations": 4}},
    "reviewer": {"label": "Reviewer", "input": ["text", "image"], "output": "text",
                 "settings": {"reasoning_effort": "medium"}},
}

SETTING_CHOICES = {
    "reasoning_effort": ["minimal", "low", "medium", "high"],
    "quality": ["low", "medium", "high"],
}


class ModelsConfig:
    """Starting models for a new profile (app/agents/models.yaml), per provider. Each profile keeps its own copy (keys.py)."""

    def __init__(self, path: Path):
        self.path = path

    def load(self, provider: str = "openrouter") -> dict[str, Any]:
        """Starting roles for a provider: `roles` (OpenRouter ids) or `mistral` (Mistral's own ids)."""
        data = (yaml.safe_load(self.path.read_text()) if self.path.exists() else {}) or {}
        roles = data.get("roles", {}) if provider == "openrouter" else data.get(provider, {})
        out = {}
        for role, spec in ROLES.items():
            cfg = dict(spec["settings"])
            cfg.update(roles.get(role, {}) or {})
            cfg.setdefault("model", None)
            out[role] = cfg
        return out


class ModelCatalog:
    """Cached model list per provider (OpenRouter, Mistral), refreshed at most once a day."""

    def __init__(self, cache_dir: Path, client_factory, mistral_prices=None, max_age_s: int = 86400):
        self.cache_dir = cache_dir
        self.client_factory = client_factory  # provider -> client
        self.mistral_prices = mistral_prices
        self.max_age_s = max_age_s

    def _file(self, provider: str) -> Path:
        return self.cache_dir / ("models_cache.json" if provider == "openrouter" else f"models_cache_{provider}.json")

    def _load(self, refresh: bool = False, provider: str = "openrouter") -> dict[str, Any]:
        f = self._file(provider)
        if f.exists() and not refresh:
            data = json.loads(f.read_text())
            if time.time() - data.get("fetched", 0) < self.max_age_s:
                return data
        client = self.client_factory(provider)
        if provider == "openrouter":
            data = {"fetched": time.time(), "text": client.list_models(), "image": client.list_models("image")}
            try:  # the image list with parameters: which models take reference images
                data["image_params"] = {m["id"]: m.get("supported_parameters") or {}
                                        for m in client.list_image_models()}
            except Exception:  # noqa: BLE001
                data["image_params"] = {}
        else:
            data = {"fetched": time.time(), "text": client.list_models()}
        f.write_text(json.dumps(data))
        return data

    def _mistral_summary(self, m: dict[str, Any]) -> dict[str, Any]:
        caps = m.get("capabilities") or {}
        price = self.mistral_prices.per_m(m.get("id") or "") if self.mistral_prices else None
        return {"id": m.get("id"), "name": m.get("name") or m.get("id"), "context": m.get("max_context_length"),
                "input_modalities": ["text", "image"] if caps.get("vision") else ["text"],
                "output_modalities": ["text"] if caps.get("completion_chat") else [],
                "tools": bool(caps.get("function_calling")),
                "price_in_per_m": price[0] if price else None, "price_out_per_m": price[1] if price else None,
                "price_image": self.mistral_prices.image if self.mistral_prices else None}

    @staticmethod
    def _summary(m: dict[str, Any]) -> dict[str, Any]:
        pricing = m.get("pricing", {}) or {}
        arch = m.get("architecture", {}) or {}

        def per_m(x):
            try:
                return round(float(x) * 1_000_000, 3)
            except (TypeError, ValueError):
                return None
        return {"id": m.get("id"), "name": m.get("name"), "context": m.get("context_length"),
                "input_modalities": arch.get("input_modalities", []),
                "output_modalities": arch.get("output_modalities", []),
                "price_in_per_m": per_m(pricing.get("prompt")),
                "price_out_per_m": per_m(pricing.get("completion")),
                "price_image": pricing.get("image")}

    def for_role(self, role: str, refresh: bool = False, provider: str = "openrouter") -> list[dict[str, Any]]:
        spec = ROLES[role]
        data = self._load(refresh, provider)
        if provider == "mistral":
            out, seen = [], set()
            for m in data.get("text", []):
                s = self._mistral_summary(m)
                if not s["id"] or s["id"] in seen or "text" not in s["output_modalities"]:
                    continue
                if m.get("deprecation") or m.get("archived"):
                    continue
                # images: the chat model that calls Mistral's image tool, so it needs tool calling
                ok = s["tools"] if spec["output"] == "image" else set(spec["input"]) <= set(s["input_modalities"])
                if ok:
                    seen.add(s["id"])
                    out.append(s)
            return sorted(out, key=lambda s: s["id"])
        if spec["output"] == "image":
            params = data.get("image_params") or {}
            out = []
            for m in data.get("image", []):
                s = self._summary(m)
                refs = (params.get(m.get("id")) or {}).get("input_references")
                s["references"] = int(refs.get("max") or 0) if isinstance(refs, dict) else (0 if params else None)
                out.append(s)
            return out
        out = []
        for m in data.get("text", []):
            s = self._summary(m)
            ins = set(s["input_modalities"] or ["text"])
            outs = set(s["output_modalities"] or ["text"])
            if "text" in outs and set(spec["input"]) <= ins:
                out.append(s)
        return sorted(out, key=lambda s: s["id"] or "")

    def reference_limit(self, model: str) -> int | None:
        """How many reference images an OpenRouter image model takes (0 = none), None if unknown."""
        try:
            params = self._load(False, "openrouter").get("image_params") or {}
        except Exception:  # noqa: BLE001
            return None
        if model not in params:
            return None
        refs = params[model].get("input_references")
        return int(refs.get("max") or 0) if isinstance(refs, dict) else 0
