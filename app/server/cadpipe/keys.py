"""API keys (OpenRouter or Mistral) and model profiles.

    app/.state/keys.yaml   (gitignored, mode 600)
      keys:                       # just credentials, each for one provider
        - {id: main, name: Main, provider: openrouter, key: sk-or-v1-...}
      default_profile: default
      profiles:                   # per role: which key + which model (+ settings)
        - id: default
          name: Default
          roles: {brainstorm: {key: main, model: ..., temperature: 1.1, ...}, spec: {key: mistral, ...}, ...}

A run uses one profile (picked in the UI, else the default). Every role of a profile has its own key, so one
profile can mix providers (e.g. Mistral for the text roles, OpenRouter for concept images).
`app/agents/models.yaml` holds the starting models per provider. A role's model always fits its key's provider:
switching a role to a key of another provider resets its model to that provider's default.
On first start an OPENROUTER_API_KEY from the environment is imported as the key "main" with a profile
"Default". The secret never leaves the server: the API only shows its last 4 characters.
"""
from __future__ import annotations

import os
import re
import threading
from collections import Counter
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
            for p in data["profiles"]:
                if "key" in p:  # one key per profile (older format) -> that key on every role
                    key = p.pop("key")
                    roles = p.setdefault("roles", {}) or {}
                    p["roles"] = roles
                    for role in ROLES:
                        cfg = roles.setdefault(role, {}) or {}
                        roles[role] = cfg
                        cfg.setdefault("key", key)
                    changed = True
                changed |= self._fit(data, p)  # e.g. a Mistral key on a role that still has an OpenRouter model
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
            f.write("# API keys and model profiles. Secret: keep out of git.\n")
            f.write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    @staticmethod
    def _key(data: dict[str, Any], key_id: str | None) -> dict[str, Any]:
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

    @staticmethod
    def _provider_of(data: dict[str, Any], key_id: str | None) -> str:
        k = next((k for k in data["keys"] if k["id"] == key_id), None)
        return k.get("provider", "openrouter") if k else "openrouter"

    @staticmethod
    def _fallback_key(data: dict[str, Any], rec: dict[str, Any]) -> str | None:
        """Key for a role that has none yet (e.g. a role added later): the profile's most used key."""
        used = Counter(c.get("key") for c in (rec.get("roles") or {}).values() if c and c.get("key"))
        return used.most_common(1)[0][0] if used else (data["keys"][0]["id"] if data["keys"] else None)

    def _fit(self, data: dict[str, Any], rec: dict[str, Any]) -> bool:
        """Replace models that don't belong to their role's key provider with that provider's default."""
        changed, defaults = False, {}
        for role, cfg in (rec.get("roles") or {}).items():
            if not cfg or not cfg.get("model") or role not in ROLES:
                continue
            provider = self._provider_of(data, cfg.get("key") or self._fallback_key(data, rec))
            if not fits(provider, cfg["model"]):
                defaults.setdefault(provider, self.defaults.load(provider))
                cfg["model"] = defaults[provider].get(role, {}).get("model")
                changed = True
        return changed

    def _roles(self, data: dict[str, Any], rec: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Every role's settings over its provider's defaults (so a role added later still has values),
        with key, key_name and provider filled in."""
        names = {k["id"]: k["name"] for k in data["keys"]}
        fallback, defaults, out = self._fallback_key(data, rec), {}, {}
        for role in ROLES:
            cfg = dict((rec.get("roles") or {}).get(role) or {})
            key = cfg.get("key") or fallback
            provider = self._provider_of(data, key)
            defaults.setdefault(provider, self.defaults.load(provider))
            base = dict(defaults[provider][role])
            base.update(cfg)
            base.update(key=key, key_name=names.get(key), provider=provider)
            out[role] = base
        return out

    @staticmethod
    def _masked(k: dict[str, Any]) -> str:
        return "…" + k["key"][-4:] if k.get("key") else ""

    def _uses(self, data: dict[str, Any], p: dict[str, Any], key_id: str) -> bool:
        return any(c["key"] == key_id for c in self._roles(data, p).values())

    # ---------- reads ----------
    def list_keys(self) -> list[dict[str, Any]]:
        data = self._load()
        return [{"id": k["id"], "name": k["name"], "provider": k["provider"],
                 "provider_label": PROVIDERS[k["provider"]], "masked": self._masked(k),
                 "used_by": [p["name"] for p in data["profiles"] if self._uses(data, p, k["id"])]}
                for k in data["keys"]]

    def list_profiles(self) -> dict[str, Any]:
        data = self._load()
        out = []
        for p in data["profiles"]:
            roles = self._roles(data, p)
            out.append({"id": p["id"], "name": p["name"], "default": p["id"] == data.get("default_profile"),
                        "keys": sorted({c["key_name"] or "missing" for c in roles.values()}), "roles": roles})
        return {"default": data.get("default_profile"), "profiles": out}

    def resolve(self, profile_id: str | None = None) -> str:
        """Id of the given profile, or of the default. Raises if it doesn't exist."""
        return self._profile(self._load(), profile_id)["id"]

    def profile_name(self, profile_id: str | None = None) -> str:
        return self._profile(self._load(), profile_id)["name"]

    def key_of(self, role: str, profile_id: str | None = None) -> str:
        """Id of the key a profile's role uses."""
        data = self._load()
        p = self._profile(data, profile_id)
        key = self._roles(data, p)[role]["key"]
        if not key:
            raise Invalid(f"{ROLES[role]['label']} in profile '{p['name']}' has no API key (Settings page)")
        return self._key(data, key)["id"]

    def credentials(self, role: str, profile_id: str | None = None) -> tuple[str, str]:
        """(secret, provider) of the key a profile's role uses."""
        k = self._key(self._load(), self.key_of(role, profile_id))
        return k["key"], k["provider"]

    def key_name(self, key_id: str) -> str:
        return self._key(self._load(), key_id)["name"]

    def key_secret(self, key_id: str) -> str:
        return self._key(self._load(), key_id)["key"]

    def provider_secret(self, provider: str) -> str:
        """A key of that provider (for the model list): the first one."""
        for k in self._load()["keys"]:
            if k["provider"] == provider:
                return k["key"]
        raise Invalid(f"no {PROVIDERS.get(provider, provider)} key yet (Settings page)")

    def role(self, role: str, profile_id: str | None = None) -> dict[str, Any]:
        if role not in ROLES:
            raise KeyError(role)
        data = self._load()
        p = self._profile(data, profile_id)
        cfg = self._roles(data, p)[role]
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
                data["profiles"].append({"id": "default", "name": "Default",
                                         "roles": self._fresh_roles(provider, rec["id"])})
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
            users = [p["name"] for p in data["profiles"] if self._uses(data, p, key_id)]
            if users:
                raise Invalid(f"key is used by {', '.join(users)}: pick another key there first")
            data["keys"].remove(rec)
            self._save(data)

    # ---------- profiles ----------
    def _fresh_roles(self, provider: str, key_id: str) -> dict[str, dict[str, Any]]:
        return {role: {**cfg, "key": key_id} for role, cfg in self.defaults.load(provider).items()}

    def add_profile(self, name: str, key_id: str) -> dict[str, Any]:
        """A new profile with `key_id` on every role. Models come from the default profile where that role
        uses the same provider, else from the provider's defaults."""
        name = (name or "").strip()
        if not name:
            raise Invalid("give the profile a name")
        with self._lock:
            data = self._load()
            provider = self._key(data, key_id)["provider"]
            roles = self._fresh_roles(provider, key_id)
            if data["profiles"]:
                for role, cfg in self._roles(data, self._profile(data, None)).items():
                    if cfg["provider"] == provider:
                        roles[role] = {k: v for k, v in cfg.items() if k not in ("key_name", "provider")}
                        roles[role]["key"] = key_id
            rec = {"id": _unique(data["profiles"], slugify(name) or "profile"), "name": name[:60], "roles": roles}
            data["profiles"].append(rec)
            data["default_profile"] = data.get("default_profile") or rec["id"]
            self._save(data)
        return self._public_profile(rec["id"])

    def update_profile(self, profile_id: str, name: str | None = None, key_id: str | None = None,
                       roles: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        """`key_id` puts that key on every role; `roles` sets per role {key?, model?, settings...}."""
        with self._lock:
            data = self._load()
            rec = self._profile(data, profile_id)
            if name is not None:
                if not name.strip():
                    raise Invalid("the profile needs a name")
                rec["name"] = name.strip()[:60]
            current = {r: {k: v for k, v in c.items() if k not in ("key_name", "provider")}
                       for r, c in self._roles(data, rec).items()}
            if key_id:
                self._key(data, key_id)
                for cfg in current.values():
                    cfg["key"] = key_id
            for role, cfg in (roles or {}).items():
                _check_role(role, cfg)
                if cfg.get("key"):
                    self._key(data, cfg["key"])
                current[role].update(cfg)
            rec["roles"] = current
            self._fit(data, rec)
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
    bad = set(cfg) - (set(ROLES[role]["settings"]) | {"model", "key"})
    if bad:
        raise Invalid(f"unknown settings for {role}: {sorted(bad)}")
    for k, choices in SETTING_CHOICES.items():
        if k in cfg and cfg[k] not in choices:
            raise Invalid(f"{role}.{k} must be one of {choices}")
