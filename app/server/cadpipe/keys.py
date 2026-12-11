"""OpenRouter API keys, each with its own model per role.

    app/.state/keys.yaml   (gitignored, mode 600)
      default: main
      keys:
        - id: main
          name: Main
          key: sk-or-v1-...
          roles: {brainstorm: {model: ..., temperature: 1.1, ...}, spec: {...}, ...}

A run uses one key (picked in the UI, else the default) and that key's models for every role.
`app/agents/models.yaml` holds the starting roles for a new key. On first start an OPENROUTER_API_KEY from
the environment is imported as the key "main".
The secret never leaves the server: the API only shows its last 4 characters.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

import yaml

from .models_config import ROLES, SETTING_CHOICES, ModelsConfig
from .repo import Invalid, NotFound, slugify


class Keys:
    def __init__(self, path: Path, defaults: ModelsConfig, env_key: str = ""):
        self.path, self.defaults = path, defaults
        self._lock = threading.Lock()
        if env_key and not self._load()["keys"]:
            with self._lock:
                self._save({"default": "main", "keys": [
                    {"id": "main", "name": "Main", "key": env_key, "roles": self.defaults.load()}]})

    # ---------- storage ----------
    def _load(self) -> dict[str, Any]:
        data = yaml.safe_load(self.path.read_text()) if self.path.exists() else None
        data = data or {}
        data.setdefault("keys", [])
        data.setdefault("default", data["keys"][0]["id"] if data["keys"] else None)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("# OpenRouter keys and their models. Secret: keep out of git.\n")
            f.write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def _find(self, data: dict[str, Any], key_id: str | None) -> dict[str, Any]:
        key_id = key_id or data.get("default")
        for k in data["keys"]:
            if k["id"] == key_id:
                return k
        if not data["keys"]:
            raise Invalid("no OpenRouter key yet: add one on the Settings page")
        raise NotFound(f"key '{key_id}'")

    def _roles(self, rec: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """The key's role settings over the defaults, so a role added later still has values."""
        base = self.defaults.load()
        for role, cfg in (rec.get("roles") or {}).items():
            if role in base:
                base[role].update(cfg or {})
        return base

    def _public(self, data: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
        secret = rec.get("key") or ""
        return {"id": rec["id"], "name": rec["name"], "masked": "…" + secret[-4:] if secret else "",
                "default": rec["id"] == data.get("default"), "roles": self._roles(rec)}

    # ---------- reads ----------
    def list(self) -> dict[str, Any]:
        data = self._load()
        return {"default": data.get("default"), "keys": [self._public(data, k) for k in data["keys"]]}

    def resolve(self, key_id: str | None = None) -> str:
        """Id of the given key, or of the default. Raises if it doesn't exist."""
        return self._find(self._load(), key_id)["id"]

    def secret(self, key_id: str | None = None) -> str:
        return self._find(self._load(), key_id)["key"]

    def name(self, key_id: str | None = None) -> str:
        return self._find(self._load(), key_id)["name"]

    def role(self, role: str, key_id: str | None = None) -> dict[str, Any]:
        if role not in ROLES:
            raise KeyError(role)
        rec = self._find(self._load(), key_id)
        cfg = self._roles(rec)[role]
        if not cfg.get("model"):
            raise ValueError(f"no model set for {ROLES[role]['label']} on key '{rec['name']}' (Settings page)")
        return cfg

    # ---------- writes ----------
    def add(self, name: str, secret: str) -> dict[str, Any]:
        name, secret = (name or "").strip(), (secret or "").strip()
        if not name or not secret:
            raise Invalid("give the key a name and paste the key")
        with self._lock:
            data = self._load()
            base = slugify(name) or "key"
            kid, n = base, 2
            while any(k["id"] == kid for k in data["keys"]):
                kid, n = f"{base}-{n}", n + 1
            # start from the default key's models, so a new key behaves like the current setup
            roles = self._roles(self._find(data, None)) if data["keys"] else self.defaults.load()
            rec = {"id": kid, "name": name[:60], "key": secret, "roles": roles}
            data["keys"].append(rec)
            data["default"] = data.get("default") or kid
            self._save(data)
            return self._public(data, rec)

    def update(self, key_id: str, name: str | None = None, secret: str | None = None,
               roles: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            rec = self._find(data, key_id)
            if name is not None:
                if not name.strip():
                    raise Invalid("the key needs a name")
                rec["name"] = name.strip()[:60]
            if secret:
                rec["key"] = secret.strip()
            if roles:
                current = self._roles(rec)
                for role, cfg in roles.items():
                    _check_role(role, cfg)
                    current[role].update(cfg)
                rec["roles"] = current
            self._save(data)
            return self._public(data, rec)

    def set_default(self, key_id: str) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            data["default"] = self._find(data, key_id)["id"]
            self._save(data)
        return self.list()

    def delete(self, key_id: str) -> None:
        with self._lock:
            data = self._load()
            rec = self._find(data, key_id)
            data["keys"].remove(rec)
            if data.get("default") == rec["id"]:
                data["default"] = data["keys"][0]["id"] if data["keys"] else None
            self._save(data)


def _check_role(role: str, cfg: dict[str, Any]) -> None:
    if role not in ROLES:
        raise Invalid(f"unknown role {role}")
    bad = set(cfg) - (set(ROLES[role]["settings"]) | {"model"})
    if bad:
        raise Invalid(f"unknown settings for {role}: {sorted(bad)}")
    for k, choices in SETTING_CHOICES.items():
        if k in cfg and cfg[k] not in choices:
            raise Invalid(f"{role}.{k} must be one of {choices}")
