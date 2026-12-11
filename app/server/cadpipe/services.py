"""Wires everything together. One instance per server process."""
from __future__ import annotations

from typing import Callable

from .agents import Agents
from .cad_loop import CadLoop
from .config import Settings
from .ideation import Ideation
from .jobs import JobManager
from .keys import Keys
from .mistral import MistralClient, MistralPrices
from .models_config import ModelCatalog, ModelsConfig
from .openrouter import LLM, OpenRouterClient
from .photos import Photos
from .printqueue import PrintQueue
from .repo import Repo
from .spend import SpendLog


class Services:
    def __init__(self, settings: Settings | None = None, llm_factory: Callable[[str, str], LLM] | None = None):
        self.settings = s = settings or Settings()
        self.repo = Repo(s)
        self.models = ModelsConfig(s.models_file)
        self.keys = Keys(s.keys_file, self.models, env_key=s.openrouter_api_key)
        self.spend = SpendLog(s.state_dir / "spend.jsonl")
        self.mistral_prices = MistralPrices(s.mistral_prices_file)

        def default_factory(secret: str, provider: str) -> LLM:
            if provider == "mistral":
                return MistralClient(secret, self.mistral_prices)
            return OpenRouterClient(secret, s.openrouter_base_url)
        self.llm_factory = llm_factory or default_factory
        # one model list per provider, fetched with any key of that provider
        self.catalog = ModelCatalog(s.state_dir, lambda provider: self.llm_factory(
            self.keys.provider_secret(provider), provider), self.mistral_prices)
        self.agents = Agents(self.llm_factory, self.keys, s.prompts_dir, self.spend,
                             reference_limit=self.catalog.reference_limit)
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
