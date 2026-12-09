"""Per-role model settings (app/agents/models.yaml) and the OpenRouter model catalog."""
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
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        data = yaml.safe_load(self.path.read_text()) if self.path.exists() else {}
        roles = (data or {}).get("roles", {})
        out = {}
        for role, spec in ROLES.items():
            cfg = dict(spec["settings"])
            cfg.update(roles.get(role, {}) or {})
            cfg.setdefault("model", None)
            out[role] = cfg
        return out

    def role(self, role: str, override: dict[str, Any] | None = None) -> dict[str, Any]:
        if role not in ROLES:
            raise KeyError(role)
        cfg = dict(self.load()[role])
        if override:
            cfg.update({k: v for k, v in override.items() if v is not None})
        if not cfg.get("model"):
            raise ValueError(f"no model configured for role '{role}' (Settings page / app/agents/models.yaml)")
        return cfg

    def save(self, roles: dict[str, dict[str, Any]]) -> dict[str, Any]:
        current = self.load()
        for role, cfg in roles.items():
            if role not in ROLES:
                raise KeyError(f"unknown role {role}")
            allowed = set(ROLES[role]["settings"]) | {"model"}
            bad = set(cfg) - allowed
            if bad:
                raise ValueError(f"unknown settings for {role}: {sorted(bad)}")
            for k, choices in SETTING_CHOICES.items():
                if k in cfg and cfg[k] not in choices:
                    raise ValueError(f"{role}.{k} must be one of {choices}")
            current[role].update(cfg)
        header = "# Model per role. Edited from the Settings page; slugs are OpenRouter model IDs.\n"
        self.path.write_text(header + yaml.safe_dump({"roles": current}, sort_keys=False))
        return current


class ModelCatalog:
    """Cached OpenRouter model list, refreshed at most once a day."""

    def __init__(self, cache_file: Path, client_factory, max_age_s: int = 86400):
        self.cache_file = cache_file
        self.client_factory = client_factory
        self.max_age_s = max_age_s

    def _load(self, refresh: bool = False) -> dict[str, Any]:
        if self.cache_file.exists() and not refresh:
            data = json.loads(self.cache_file.read_text())
            if time.time() - data.get("fetched", 0) < self.max_age_s:
                return data
        client = self.client_factory()
        data = {"fetched": time.time(), "text": client.list_models(), "image": client.list_models("image")}
        self.cache_file.write_text(json.dumps(data))
        return data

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

    def for_role(self, role: str, refresh: bool = False) -> list[dict[str, Any]]:
        spec = ROLES[role]
        data = self._load(refresh)
        if spec["output"] == "image":
            models = data.get("image", [])
            return [self._summary(m) for m in models]
        out = []
        for m in data.get("text", []):
            s = self._summary(m)
            ins = set(s["input_modalities"] or ["text"])
            outs = set(s["output_modalities"] or ["text"])
            if "text" in outs and set(spec["input"]) <= ins:
                out.append(s)
        return sorted(out, key=lambda s: s["id"] or "")
