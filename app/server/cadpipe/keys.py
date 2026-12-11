"""API keys (OpenRouter or Mistral) and model profiles.

    app/.state/keys.yaml   (gitignored, mode 600)
      keys:                       # just credentials, each for one provider
        - {id: main, name: Main, provider: openrouter, key: sk-or-v1-...}
      default_profile: default
      profiles:                   # which key + which model per role
        - id: default
          name: Default
          key: main
          roles: {brainstorm: {model: ..., temperature: 1.1, ...}, spec: {...}, ...}

A run uses one profile (picked in the UI, else the default): that profile's key and its model for every role.
`app/agents/models.yaml` holds the starting roles per provider; a new profile copies the default one when it uses
the same provider, else it starts from that provider's defaults. A profile's models always fit its key's provider:
switching to a key of another provider resets models that belong to the old one.
On first start an OPENROUTER_API_KEY from the environment is imported as the key "main" with a profile
"Default". The secret never leaves the server: the API only shows its last 4 characters.
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

import yaml

from .models_config import ROLES, SETTING_CHOICES, ModelsConfig
from .repo import Invalid, NotFound, slugify

PROVIDERS = {"openrouter": "OpenRouter", "mistral": "Mistral"}


def detect_provider(secret: str) -> str:
    """Mistral keys are 32 letters/digits; everything else is treated as OpenRouter (sk-or-v1-...)."""
    return "mistral" if re.fullmatch(r"[A-Za-z0-9]{32}", secret.strip()) else "openrouter"


def fits(provider: str, model: str | None) -> bool:
    """OpenRouter ids are vendor/model; Mistral's own ids have no slash."""
    return bool(model) and (("/" in model) == (provider == "openrouter"))


class Keys:
    def __init__(self, path: Path, defaults: ModelsConfig, env_key: str = ""):
        self.path, self.defaults = path, defaults
        self._lock = threading.Lock()
        with self._lock:
            data = self._load()
            changed = False
            if env_key and not data["keys"]:
                data["keys"].append({"id": "main", "name": "Main", "provider": "openrouter", "key": env_key})
                changed = True
            for k in data["keys"]:  # keys from before providers existed
                if k.get("provider") not in PROVIDERS:
                    k["provider"] = detect_provider(k.get("key") or "")
                    changed = True
            if data["keys"] and not data["profiles"]:
                # first profile; or migrate the older format where each key carried its own models
                for k in data["keys"]:
                    if k.get("roles") or k is data["keys"][0]:
                        name = k["name"] if k.get("roles") else "Default"
                        data["profiles"].append({"id": _unique(data["profiles"], slugify(name) or "profile"),
                                                 "name": name, "key": k["id"],
                                                 "roles": k.pop("roles", None) or self.defaults.load(k["provider"])})
                old_default = data.pop("default", None)
                data["default_profile"] = next((p["id"] for p in data["profiles"] if p["key"] == old_default),
                                               data["profiles"][0]["id"])
                changed = True
            for p in data["profiles"]:  # e.g. a Mistral key on a profile that still has OpenRouter models
                changed |= self._fit(data, p)
            if changed:
                self._save(data)

    # ---------- storage ----------
    def _load(self) -> dict[str, Any]:
        data = (yaml.safe_load(self.path.read_text()) if self.path.exists() else None) or {}
        data.setdefault("keys", [])
        data.setdefault("profiles", [])
        if not data.get("default_profile") and data["profiles"]:
            data["default_profile"] = data["profiles"][0]["id"]
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("# OpenRouter keys and model profiles. Secret: keep out of git.\n")
            f.write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    @staticmethod
    def _key(data: dict[str, Any], key_id: str) -> dict[str, Any]:
        for k in data["keys"]:
            if k["id"] == key_id:
                return k
        raise NotFound(f"key '{key_id}'")

    @staticmethod
    def _profile(data: dict[str, Any], profile_id: str | None) -> dict[str, Any]:
        pid = profile_id or data.get("default_profile")
        for p in data["profiles"]:
            if p["id"] == pid:
                return p
        if not data["profiles"]:
            raise Invalid("no profile yet: add an API key and a profile on the Settings page")
        raise NotFound(f"profile '{pid}'")

    def _provider(self, data: dict[str, Any], rec: dict[str, Any]) -> str:
        k = next((k for k in data["keys"] if k["id"] == rec.get("key")), None)
        return k.get("provider", "openrouter") if k else "openrouter"

    def _fit(self, data: dict[str, Any], rec: dict[str, Any]) -> bool:
        """Replace models that belong to another provider with this provider's defaults. True if changed."""
        provider, defaults, changed = self._provider(data, rec), None, False
        for role, cfg in (rec.get("roles") or {}).items():
            if cfg and cfg.get("model") and not fits(provider, cfg["model"]):
                defaults = defaults or self.defaults.load(provider)
                cfg["model"] = defaults.get(role, {}).get("model")
                changed = True
        return changed

    def _roles(self, rec: dict[str, Any], provider: str = "openrouter") -> dict[str, dict[str, Any]]:
        """The profile's role settings over the defaults, so a role added later still has values."""
        base = self.defaults.load(provider)
        for role, cfg in (rec.get("roles") or {}).items():
            if role in base:
                base[role].update(cfg or {})
        return base

    @staticmethod
    def _masked(k: dict[str, Any]) -> str:
        return "…" + k["key"][-4:] if k.get("key") else ""

    # ---------- reads ----------
    def list_keys(self) -> list[dict[str, Any]]:
        data = self._load()
        return [{"id": k["id"], "name": k["name"], "provider": k["provider"],
                 "provider_label": PROVIDERS[k["provider"]], "masked": self._masked(k),
                 "used_by": [p["name"] for p in data["profiles"] if p.get("key") == k["id"]]}
                for k in data["keys"]]

    def list_profiles(self) -> dict[str, Any]:
        data = self._load()
        names = {k["id"]: k["name"] for k in data["keys"]}
        return {"default": data.get("default_profile"), "profiles": [
            {"id": p["id"], "name": p["name"], "key": p.get("key"), "key_name": names.get(p.get("key")),
             "provider": self._provider(data, p), "default": p["id"] == data.get("default_profile"),
             "roles": self._roles(p, self._provider(data, p))}
            for p in data["profiles"]]}

    def resolve(self, profile_id: str | None = None) -> str:
        """Id of the given profile, or of the default. Raises if it doesn't exist."""
        return self._profile(self._load(), profile_id)["id"]

    def profile_name(self, profile_id: str | None = None) -> str:
        return self._profile(self._load(), profile_id)["name"]

    def key_of(self, profile_id: str | None = None) -> str:
        data = self._load()
        p = self._profile(data, profile_id)
        if not p.get("key"):
            raise Invalid(f"profile '{p['name']}' has no API key (Settings page)")
        return self._key(data, p["key"])["id"]

    def secret(self, profile_id: str | None = None) -> str:
        """The API key secret a profile uses."""
        return self.key_secret(self.key_of(profile_id))

    def credentials(self, profile_id: str | None = None) -> tuple[str, str]:
        """(secret, provider) of the key a profile uses."""
        k = self._key(self._load(), self.key_of(profile_id))
        return k["key"], k["provider"]

    def key_secret(self, key_id: str) -> str:
        return self._key(self._load(), key_id)["key"]

    def provider_secret(self, provider: str) -> str:
        """A key of that provider (for the model list): the default profile's if it fits, else the first one."""
        data = self._load()
        try:
            secret, prov = self.credentials()
            if prov == provider:
                return secret
        except (Invalid, NotFound):
            pass
        for k in data["keys"]:
            if k["provider"] == provider:
                return k["key"]
        raise Invalid(f"no {PROVIDERS.get(provider, provider)} key yet (Settings page)")

    def role(self, role: str, profile_id: str | None = None) -> dict[str, Any]:
        if role not in ROLES:
            raise KeyError(role)
        data = self._load()
        p = self._profile(data, profile_id)
        cfg = self._roles(p, self._provider(data, p))[role]
        if not cfg.get("model"):
            raise ValueError(f"no model set for {ROLES[role]['label']} in profile '{p['name']}' (Settings page)")
        return cfg

    # ---------- keys ----------
    def add_key(self, name: str, secret: str, provider: str | None = None) -> dict[str, Any]:
        name, secret = (name or "").strip(), (secret or "").strip()
        if not name or not secret:
            raise Invalid("give the key a name and paste the key")
        provider = provider or detect_provider(secret)
        if provider not in PROVIDERS:
            raise Invalid(f"provider must be one of {list(PROVIDERS)}")
        with self._lock:
            data = self._load()
            rec = {"id": _unique(data["keys"], slugify(name) or "key"), "name": name[:60],
                   "provider": provider, "key": secret}
            data["keys"].append(rec)
            if not data["profiles"]:  # first key: make it usable right away
                data["profiles"].append({"id": "default", "name": "Default", "key": rec["id"],
                                         "roles": self.defaults.load(provider)})
                data["default_profile"] = "default"
            self._save(data)
        return next(k for k in self.list_keys() if k["id"] == rec["id"])

    def update_key(self, key_id: str, name: str | None = None, secret: str | None = None,
                   provider: str | None = None) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            rec = self._key(data, key_id)
            if name is not None:
                if not name.strip():
                    raise Invalid("the key needs a name")
                rec["name"] = name.strip()[:60]
            if secret and secret.strip():
                rec["key"] = secret.strip()
            if provider:
                if provider not in PROVIDERS:
                    raise Invalid(f"provider must be one of {list(PROVIDERS)}")
                rec["provider"] = provider
                for p in data["profiles"]:
                    self._fit(data, p)
            self._save(data)
        return next(k for k in self.list_keys() if k["id"] == key_id)

    def delete_key(self, key_id: str) -> None:
        with self._lock:
            data = self._load()
            rec = self._key(data, key_id)
            users = [p["name"] for p in data["profiles"] if p.get("key") == key_id]
            if users:
                raise Invalid(f"key is used by {', '.join(users)}: pick another key there first")
            data["keys"].remove(rec)
            self._save(data)

    # ---------- profiles ----------
    def add_profile(self, name: str, key_id: str) -> dict[str, Any]:
        name = (name or "").strip()
        if not name:
            raise Invalid("give the profile a name")
        with self._lock:
            data = self._load()
            provider = self._key(data, key_id)["provider"]
            # start from the default profile's models (same provider), so a new profile behaves like the current setup
            default = self._profile(data, None) if data["profiles"] else None
            roles = (self._roles(default, provider) if default and self._provider(data, default) == provider
                     else self.defaults.load(provider))
            rec = {"id": _unique(data["profiles"], slugify(name) or "profile"), "name": name[:60],
                   "key": key_id, "roles": roles}
            data["profiles"].append(rec)
            data["default_profile"] = data.get("default_profile") or rec["id"]
            self._save(data)
        return self._public_profile(rec["id"])

    def update_profile(self, profile_id: str, name: str | None = None, key_id: str | None = None,
                       roles: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            rec = self._profile(data, profile_id)
            if name is not None:
                if not name.strip():
                    raise Invalid("the profile needs a name")
                rec["name"] = name.strip()[:60]
            if key_id:
                rec["key"] = self._key(data, key_id)["id"]
                self._fit(data, rec)
            if roles:
                current = self._roles(rec, self._provider(data, rec))
                for role, cfg in roles.items():
                    _check_role(role, cfg)
                    current[role].update(cfg)
                rec["roles"] = current
            self._save(data)
        return self._public_profile(rec["id"])

    def set_default(self, profile_id: str) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            data["default_profile"] = self._profile(data, profile_id)["id"]
            self._save(data)
        return self.list_profiles()

    def delete_profile(self, profile_id: str) -> None:
        with self._lock:
            data = self._load()
            rec = self._profile(data, profile_id)
            data["profiles"].remove(rec)
            if data.get("default_profile") == rec["id"]:
                data["default_profile"] = data["profiles"][0]["id"] if data["profiles"] else None
            self._save(data)

    def _public_profile(self, profile_id: str) -> dict[str, Any]:
        return next(p for p in self.list_profiles()["profiles"] if p["id"] == profile_id)


def _unique(items: list[dict[str, Any]], base: str) -> str:
    ids, kid, n = {i["id"] for i in items}, base, 2
    while kid in ids:
        kid, n = f"{base}-{n}", n + 1
    return kid


def _check_role(role: str, cfg: dict[str, Any]) -> None:
    if role not in ROLES:
        raise Invalid(f"unknown role {role}")
    bad = set(cfg) - (set(ROLES[role]["settings"]) | {"model"})
    if bad:
        raise Invalid(f"unknown settings for {role}: {sorted(bad)}")
    for k, choices in SETTING_CHOICES.items():
        if k in cfg and cfg[k] not in choices:
            raise Invalid(f"{role}.{k} must be one of {choices}")
