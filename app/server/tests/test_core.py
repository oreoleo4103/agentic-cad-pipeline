from __future__ import annotations

import pytest

from cadpipe.models_config import ModelsConfig
from cadpipe.openrouter import extract_code, extract_json
from cadpipe.params import read_params, set_params
from cadpipe.repo import Invalid

from .conftest import GOOD_SCRIPT


def test_params_roundtrip():
    params = {p["name"]: p for p in read_params(GOOD_SCRIPT)}
    assert params["width"]["value"] == 40.0
    assert params["width"]["comment"] == "overall width"
    new = set_params(GOOD_SCRIPT, {"width": 55, "height": "12.5"})
    p2 = {p["name"]: p["value"] for p in read_params(new)}
    assert p2["width"] == 55.0 and p2["height"] == 12.5 and p2["depth"] == 20.0
    assert "# overall width" in new
    with pytest.raises(KeyError):
        set_params(GOOD_SCRIPT, {"nope": 1})


def test_params_non_ascii_comment_line():
    code = 'x = 1.0  # Breite für Ä\nλ = 2  # unicode name\n'
    out = set_params(code, {"x": 3.5, "λ": 7})
    assert "x = 3.5  # Breite für Ä" in out and "λ = 7" in out


def test_extractors():
    assert extract_json('sure: ```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('[1, 2] trailing') == [1, 2]
    assert "Box" in extract_code("x\n```python\nfrom build123d import *\npart = Box(1,1,1)\n```")


def test_filaments_and_slugs(svc):
    names = [f["name"] for f in svc.repo.filaments()]
    assert names == ["PLA-white", "PETG-grey"]
    with pytest.raises(Invalid):
        svc.repo.create_project("Bad Name")
    with pytest.raises(Invalid):
        svc.repo.require_filament("ABS-black")


def test_models_config_roundtrip(root):
    mc = ModelsConfig(root / "app" / "agents" / "models.yaml")
    assert mc.role("coder")["model"]
    mc.save({"coder": {"model": "x/y", "max_iterations": 2}})
    assert mc.role("coder")["model"] == "x/y"
    assert mc.role("coder", {"model": "z/w"})["model"] == "z/w"
    with pytest.raises(ValueError):
        mc.save({"coder": {"reasoning_effort": "extreme"}})
    with pytest.raises(ValueError):
        mc.save({"coder": {"temperature": 1}})


def test_safe_path(svc):
    svc.repo.create_project("proj")
    assert svc.repo.safe_path("projects/proj/context.md").name == "context.md"
    with pytest.raises(Invalid):
        svc.repo.safe_path("app/agents/models.yaml")
    with pytest.raises(Invalid):
        svc.repo.safe_path("projects/../app/agents/models.yaml")
