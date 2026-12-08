"""Calls to the model for one role: loads the role prompt, applies role settings, logs cost."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .models_config import ModelsConfig
from .openrouter import LLM, ChatResult, ImageResult
from .spend import SpendLog


class Agents:
    def __init__(self, llm_factory: Callable[[], LLM], models: ModelsConfig, prompts_dir: Path, spend: SpendLog):
        self.llm_factory = llm_factory
        self.models = models
        self.prompts_dir = prompts_dir
        self.spend = spend
        self._llm: LLM | None = None

    @property
    def llm(self) -> LLM:
        if self._llm is None:
            self._llm = self.llm_factory()
        return self._llm

    def prompt(self, role: str) -> str:
        f = self.prompts_dir / f"{role}.md"
        return f.read_text() if f.exists() else ""

    def chat(self, role: str, user_content: str | list[dict[str, Any]], *, override: dict[str, Any] | None = None,
             history: list[dict[str, Any]] | None = None, json_mode: bool = False,
             ctx=None, project: str | None = None, part: str | None = None) -> tuple[ChatResult, dict[str, Any]]:
        cfg = self.models.role(role, override)
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.prompt(role)}]
        messages += history or []
        messages.append({"role": "user", "content": user_content})
        res = self.llm.chat(cfg["model"], messages, temperature=cfg.get("temperature"),
                            reasoning_effort=cfg.get("reasoning_effort"), json_mode=json_mode)
        self._record(role, cfg["model"], res.cost, ctx, project, part)
        return res, cfg

    def image(self, prompt: str, *, override: dict[str, Any] | None = None, ctx=None,
              project: str | None = None, part: str | None = None) -> ImageResult:
        cfg = self.models.role("concept_image", override)
        res = self.llm.image(cfg["model"], prompt, quality=cfg.get("quality"))
        self._record("concept_image", cfg["model"], res.cost, ctx, project, part)
        return res

    def _record(self, role, model, cost, ctx, project, part) -> None:
        self.spend.record(role=role, model=model, cost=cost, project=project, part=part,
                          job=ctx.job.id if ctx else None)
        if ctx:
            ctx.add_cost(cost)
