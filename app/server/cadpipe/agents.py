"""Calls to the model for one role: picks the run's API key, loads the role prompt, applies the key's
role settings, logs cost."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .keys import Keys
from .openrouter import LLM, ChatResult, ImageResult
from .spend import SpendLog


class Agents:
    def __init__(self, llm_factory: Callable[[str], LLM], keys: Keys, prompts_dir: Path, spend: SpendLog):
        self.llm_factory = llm_factory  # secret -> client
        self.keys = keys
        self.prompts_dir = prompts_dir
        self.spend = spend
        self._clients: dict[str, LLM] = {}

    @staticmethod
    def key_of(ctx) -> str | None:
        """A job runs on the key stored in its params (fixed when it was submitted)."""
        return ctx.job.params.get("key") if ctx else None

    def llm(self, key_id: str | None = None) -> LLM:
        secret = self.keys.secret(key_id)
        if secret not in self._clients:
            self._clients[secret] = self.llm_factory(secret)
        return self._clients[secret]

    def role(self, role: str, ctx=None) -> dict[str, Any]:
        return self.keys.role(role, self.key_of(ctx))

    def prompt(self, role: str) -> str:
        f = self.prompts_dir / f"{role}.md"
        return f.read_text() if f.exists() else ""

    def chat(self, role: str, user_content: str | list[dict[str, Any]], *,
             history: list[dict[str, Any]] | None = None, json_mode: bool = False,
             ctx=None, project: str | None = None, part: str | None = None) -> tuple[ChatResult, dict[str, Any]]:
        key = self.key_of(ctx)
        cfg = self.keys.role(role, key)
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.prompt(role)}]
        messages += history or []
        messages.append({"role": "user", "content": user_content})
        res = self.llm(key).chat(cfg["model"], messages, temperature=cfg.get("temperature"),
                                 reasoning_effort=cfg.get("reasoning_effort"), json_mode=json_mode)
        self._record(role, cfg["model"], res.cost, ctx, project, part)
        return res, cfg

    def image(self, prompt: str, *, ctx=None, project: str | None = None, part: str | None = None) -> ImageResult:
        key = self.key_of(ctx)
        cfg = self.keys.role("concept_image", key)
        res = self.llm(key).image(cfg["model"], prompt, quality=cfg.get("quality"))
        self._record("concept_image", cfg["model"], res.cost, ctx, project, part)
        return res

    def _record(self, role, model, cost, ctx, project, part) -> None:
        self.spend.record(role=role, model=model, cost=cost, project=project, part=part,
                          job=ctx.job.id if ctx else None, key=self.keys.resolve(self.key_of(ctx)))
        if ctx:
            ctx.add_cost(cost)
