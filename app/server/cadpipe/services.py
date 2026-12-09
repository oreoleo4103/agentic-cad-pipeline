"""Wires everything together. One instance per server process."""
from __future__ import annotations

from typing import Callable

from .agents import Agents
from .cad_loop import CadLoop
from .config import Settings
from .ideation import Ideation
from .jobs import JobManager
from .models_config import ModelCatalog, ModelsConfig
from .openrouter import LLM, OpenRouterClient
from .photos import Photos
from .printqueue import PrintQueue
from .repo import Repo
from .spend import SpendLog


class Services:
    def __init__(self, settings: Settings | None = None, llm_factory: Callable[[], LLM] | None = None):
        self.settings = s = settings or Settings()
        self.repo = Repo(s)
        self.models = ModelsConfig(s.models_file)
        self.spend = SpendLog(s.state_dir / "spend.jsonl")
        self.llm_factory = llm_factory or (lambda: OpenRouterClient(s.openrouter_api_key, s.openrouter_base_url))
        self.catalog = ModelCatalog(s.state_dir / "models_cache.json",
                                    lambda: OpenRouterClient(s.openrouter_api_key, s.openrouter_base_url))
        self.agents = Agents(self.llm_factory, self.models, s.prompts_dir, self.spend)
        self.photos = Photos(self.repo)
        self.cad = CadLoop(s, self.repo, self.agents, self.photos)
        self.ideation = Ideation(self.repo, self.agents, self.photos)
        self.queue = PrintQueue(s, self.repo)
        self.jobs = JobManager(s.state_dir / "jobs.json", {
            "cad": self.cad.run_job,
            "rebuild": self.cad.rebuild_job,
            "ideas": self.ideation.run_job,
            "idea_image": self.ideation.generate_image,
        })
