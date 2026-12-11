"""Calls to the model for one role: uses the run's profile (API key + model per role), loads the role prompt,
logs cost."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .keys import Keys
from .openrouter import LLM, ChatResult, ImageResult
from .spend import SpendLog


class Agents:
    def __init__(self, llm_factory: Callable[[str, str], LLM], keys: Keys, prompts_dir: Path, spend: SpendLog):
        self.llm_factory = llm_factory  # (secret, provider) -> client
        self.keys = keys
        self.prompts_dir = prompts_dir
        self.spend = spend
        self._clients: dict[tuple[str, str], LLM] = {}

    @staticmethod
    def profile_of(ctx) -> str | None:
        """A job runs on the profile stored in its params (fixed when it was submitted)."""
        return ctx.job.params.get("profile") if ctx else None

    def llm(self, profile_id: str | None = None) -> LLM:
        return self.client(*self.keys.credentials(profile_id))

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
        res = self.llm(profile).chat(cfg["model"], messages, temperature=cfg.get("temperature"),
                                 reasoning_effort=cfg.get("reasoning_effort"), json_mode=json_mode)
        self._record(role, cfg["model"], res.cost, ctx, project, part)
        return res, cfg

    def image(self, prompt: str, *, ctx=None, project: str | None = None, part: str | None = None) -> ImageResult:
        profile = self.profile_of(ctx)
        cfg = self.keys.role("concept_image", profile)
        res = self.llm(profile).image(cfg["model"], prompt, quality=cfg.get("quality"))
        self._record("concept_image", cfg["model"], res.cost, ctx, project, part)
        return res

    def _record(self, role, model, cost, ctx, project, part) -> None:
        self.spend.record(role=role, model=model, cost=cost, project=project, part=part,
                          job=ctx.job.id if ctx else None, profile=self.keys.resolve(self.profile_of(ctx)),
                          key=self.keys.key_of(self.profile_of(ctx)))
        if ctx:
            ctx.add_cost(cost)
