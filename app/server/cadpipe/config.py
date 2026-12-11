"""Paths and environment settings.

Everything is derived from the repo root, which defaults to three levels above this
package (repo/app/server/cadpipe). Override with CADPIPE_ROOT.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_root() -> Path:
    return Path(__file__).resolve().parents[3]


@dataclass
class Settings:
    root: Path = field(default_factory=lambda: Path(os.environ.get("CADPIPE_ROOT", _default_root())))
    # Only imported once as the first key ("main") when app/.state/keys.yaml has none; keys live there after that.
    openrouter_api_key: str = field(default_factory=lambda: os.environ.get("OPENROUTER_API_KEY", ""))
    openrouter_base_url: str = field(
        default_factory=lambda: os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    )
    host: str = field(default_factory=lambda: os.environ.get("CADPIPE_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("CADPIPE_PORT", "8420")))
    # Seconds a part.py run (build + export + render) may take before it is killed.
    runner_timeout: int = field(default_factory=lambda: int(os.environ.get("CADPIPE_RUNNER_TIMEOUT", "300")))
    git_commit: bool = field(default_factory=lambda: os.environ.get("CADPIPE_GIT_COMMIT", "1") == "1")
    # Where approved STLs are written (<filament>/<project>/<part>[__xN].stl). Usually outside the repo and
    # synced to other devices (e.g. Nextcloud). Empty -> <root>/print/out.
    print_out_env: str = field(default_factory=lambda: os.environ.get("CADPIPE_PRINT_OUT", ""))

    @property
    def projects_dir(self) -> Path:
        return self.root / "projects"

    @property
    def print_dir(self) -> Path:
        return self.root / "print"

    @property
    def print_out(self) -> Path:
        return Path(self.print_out_env).expanduser() if self.print_out_env else self.print_dir / "out"

    @property
    def filaments_file(self) -> Path:
        return self.print_dir / "filaments.md"

    @property
    def printer_file(self) -> Path:
        return self.print_dir / "printer.yaml"

    @property
    def agents_dir(self) -> Path:
        return self.root / "app" / "agents"

    @property
    def models_file(self) -> Path:
        return self.agents_dir / "models.yaml"

    @property
    def mistral_prices_file(self) -> Path:
        return self.agents_dir / "mistral_prices.yaml"

    @property
    def prompts_dir(self) -> Path:
        return self.agents_dir / "prompts"

    @property
    def templates_dir(self) -> Path:
        return self.agents_dir / "templates"

    @property
    def state_dir(self) -> Path:
        """Runtime state (job log, spend log, model catalog cache). Gitignored."""
        d = self.root / "app" / ".state"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def keys_file(self) -> Path:
        """OpenRouter keys + their models (secret, mode 600)."""
        return self.state_dir / "keys.yaml"

    @property
    def web_dist(self) -> Path:
        return self.root / "app" / "web" / "dist"
