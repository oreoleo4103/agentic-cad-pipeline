"""Test fixtures: a temporary repo root with the real agents/ folder and a fake LLM."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from cadpipe.config import Settings
from cadpipe.openrouter import ChatResult, ImageResult
from cadpipe.services import Services

REPO = Path(__file__).resolve().parents[3]

GOOD_SCRIPT = '''from build123d import *

width = 40.0  # overall width
depth = 20.0  # overall depth
height = 10.0  # overall height

with BuildPart() as bp:
    Box(width, depth, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
part = bp.part
'''

SPEC_REPLY = """# Test block
## Purpose
A block.
## Dimensions
| Name | Value (mm) | Tolerance | Source |
|---|---|---|---|
| width | 40 | 0.2 | sketch |
## Acceptance checks
1. Size 40 x 20 x 10
```json
{"filament": "PLA-white", "orientation": "flat", "copies": 2}
```"""

# 1x1 transparent PNG
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


class FakeLLM:
    """Scripted replies per role, detected from the system prompt."""

    def __init__(self, coder_scripts=None, reviewer_verdicts=None):
        self.coder_scripts = list(coder_scripts or [GOOD_SCRIPT])
        self.reviewer_verdicts = list(reviewer_verdicts or ["pass"])
        self.calls: list[tuple[str, str]] = []
        self.user_content: dict[str, list] = {}  # role -> user message content of each call
        self.image_prompts: list[str] = []
        self.image_refs: list[list[str]] = []

    def chat(self, model, messages, *, temperature=None, reasoning_effort=None, json_mode=False):
        system = messages[0]["content"]
        if "You write the SPEC.md" in system:
            role, text = "spec", SPEC_REPLY
        elif "You write and edit `part.py`" in system:
            role = "coder"
            code = self.coder_scripts.pop(0) if len(self.coder_scripts) > 1 else self.coder_scripts[0]
            text = f"Here:\n```python\n{code}```"
        elif "You review one CAD iteration" in system:
            role = "reviewer"
            v = self.reviewer_verdicts.pop(0) if len(self.reviewer_verdicts) > 1 else self.reviewer_verdicts[0]
            text = json.dumps({"verdict": v, "summary": f"{v} summary",
                               "checks": [{"check": "size", "expected": "40", "measured": "40", "ok": v == "pass"}],
                               "issues": [] if v == "pass" else ["make it better"]})
        elif "You brainstorm" in system:
            role = "brainstorm"
            text = json.dumps([{"title": "Cable comb", "summary": "Keeps cables tidy.", "printed_parts": ["comb"],
                                "extra_parts": [], "filament": "PLA-white", "orientation": "flat",
                                "structure_notes": "fine", "effort": "S", "image_prompt": "a comb"}])
        elif "You write the image brief" in system:
            role = "image_brief"
            text = ("Part: cable comb\nPlacement: clipped to the desk edge\n"
                    "Size: 60 mm wide × 15 mm deep × 25 mm tall\nShape: flat bar with slots\nFeatures: 5 slots\n"
                    "Colour: matte light grey PETG\nScale check: shorter than the mug, a third of the keyboard's depth")
        elif "You filter" in system:
            role = "idea_filter"
            text = "```json\n" + json.dumps([{"title": "Cable comb", "summary": "Keeps cables tidy.",
                                              "printed_parts": ["comb"], "filament": "PLA-white",
                                              "orientation": "flat", "score": 8, "reason": "useful"}]) + "\n```"
        else:
            raise AssertionError("unknown role prompt")
        self.calls.append((role, model))
        self.user_content.setdefault(role, []).append(messages[-1]["content"])
        return ChatResult(text=text, cost=0.01, model=model)

    def image(self, model, prompt, *, quality=None, references=None):
        self.calls.append(("concept_image", model))
        self.image_prompts.append(prompt)
        self.image_refs.append(references or [])
        return ImageResult(data=PNG, media_type="image/png", cost=0.02)

    def key_info(self):
        return {"usage_monthly": 1.0, "limit": 20, "limit_remaining": 19}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(REPO / "app" / "agents", tmp_path / "app" / "agents")
    (tmp_path / "projects").mkdir()
    (tmp_path / "print").mkdir()
    (tmp_path / "print" / "filaments.md").write_text("# Filaments\n- PLA-white  test\n- PETG-grey\n")
    shutil.copy(REPO / "print" / "printer.yaml", tmp_path / "print" / "printer.yaml")
    return tmp_path


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def svc(root: Path, fake_llm: FakeLLM) -> Services:
    s = Settings(root=root, openrouter_api_key="test", git_commit=False, runner_timeout=120)
    return Services(s, llm_factory=lambda secret, provider: fake_llm)
