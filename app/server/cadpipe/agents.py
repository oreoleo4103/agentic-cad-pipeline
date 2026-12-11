"""Calls to the model for one role: uses the run's profile (per role an API key + model), loads the role
prompt, logs cost."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .keys import Keys
from .keys import PROVIDERS
from .openrouter import LLM, ChatResult, ImageResult, LLMError
from .spend import SpendLog


class Agents:
    def __init__(self, llm_factory: Callable[[str, str], LLM], keys: Keys, prompts_dir: Path, spend: SpendLog,
                 reference_limit: Callable[[str], int | None] | None = None):
        self.llm_factory = llm_factory  # (secret, provider) -> client
        # image model id -> how many reference images it takes (0 = none), None = unknown
        self.reference_limit = reference_limit or (lambda model: None)
        self.keys = keys
        self.prompts_dir = prompts_dir
        self.spend = spend
        self._clients: dict[tuple[str, str], LLM] = {}

    @staticmethod
    def profile_of(ctx) -> str | None:
        """A job runs on the profile stored in its params (fixed when it was submitted)."""
        return ctx.job.params.get("profile") if ctx else None

    def llm(self, role: str, profile_id: str | None = None) -> LLM:
        return self.client(*self.keys.credentials(role, profile_id))

    def client(self, secret: str, provider: str = "openrouter") -> LLM:
        if (secret, provider) not in self._clients:
            self._clients[(secret, provider)] = self.llm_factory(secret, provider)
        return self._clients[(secret, provider)]

    def role(self, role: str, ctx=None) -> dict[str, Any]:
        return self.keys.role(role, self.profile_of(ctx))

    def prompt(self, role: str) -> str:
        f = self.prompts_dir / f"{role}.md"
        return f.read_text() if f.exists() else ""

    def chat(self, role: str, user_content: str | list[dict[str, Any]], *,
             history: list[dict[str, Any]] | None = None, json_mode: bool = False,
             ctx=None, project: str | None = None, part: str | None = None) -> tuple[ChatResult, dict[str, Any]]:
        profile = self.profile_of(ctx)
        cfg = self.keys.role(role, profile)
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.prompt(role)}]
        messages += history or []
        messages.append({"role": "user", "content": user_content})
        res = self.llm(role, profile).chat(cfg["model"], messages, temperature=cfg.get("temperature"),
                                 reasoning_effort=cfg.get("reasoning_effort"), json_mode=json_mode)
        self._record(role, cfg["model"], res.cost, ctx, project, part)
        return res, cfg

    def image(self, prompt: str, *, references: list[str] | None = None, ctx=None, project: str | None = None,
              part: str | None = None) -> ImageResult:
        """`references`: images (data URLs) the image model should work from, e.g. LK's photo of the spot.
        Errors if the role's key or model can't take them, rather than quietly drawing from text only."""
        profile = self.profile_of(ctx)
        cfg = self.keys.role("concept_image", profile)
        if references:
            where = f"Concept image in profile '{self.keys.profile_name(profile)}'"
            if cfg["provider"] != "openrouter":
                raise LLMError(
                    f"{where} uses the {PROVIDERS[cfg['provider']]} key '{cfg['key_name']}', which can't take "
                    "reference photos. Pick an OpenRouter key and an image model that accepts input images for "
                    "that stage (Settings, Profiles).")
            limit = self.reference_limit(cfg["model"])
            if limit == 0:
                raise LLMError(
                    f"{where}: the model {cfg['model']} doesn't accept reference photos. Pick one that does "
                    "(the model list says \"takes up to N photos\").")
            if limit:
                references = references[:limit]
        res = self.llm("concept_image", profile).image(cfg["model"], prompt, quality=cfg.get("quality"),
                                                        references=references or None)
        self._record("concept_image", cfg["model"], res.cost, ctx, project, part)
        return res

    def _record(self, role, model, cost, ctx, project, part) -> None:
        self.spend.record(role=role, model=model, cost=cost, project=project, part=part,
                          job=ctx.job.id if ctx else None, profile=self.keys.resolve(self.profile_of(ctx)),
                          key=self.keys.key_of(role, self.profile_of(ctx)))
        if ctx:
            ctx.add_cost(cost)
