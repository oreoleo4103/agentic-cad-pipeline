from __future__ import annotations

import pytest

from cadpipe.models_config import ModelsConfig
from cadpipe.openrouter import extract_code, extract_json
from cadpipe.params import read_params, set_params
from cadpipe.repo import Invalid, NotFound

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


def test_profile_roles(root):
    from cadpipe.keys import Keys

    mc = ModelsConfig(root / "app" / "agents" / "models.yaml")
    keys = Keys(root / "app" / ".state" / "keys.yaml", mc)
    with pytest.raises(Invalid):
        keys.role("coder")  # nothing set up yet
    keys.add_key("Main", "sk-1")  # first key also creates the profile "Default"
    assert keys.role("coder")["model"] == mc.load()["coder"]["model"]  # starts from models.yaml
    keys.update_profile("default", roles={"coder": {"model": "x/y", "max_iterations": 2}})
    assert keys.role("coder")["model"] == "x/y" and keys.role("coder")["max_iterations"] == 2
    assert keys.role("spec")["model"] == mc.load()["spec"]["model"]
    with pytest.raises(Invalid):
        keys.update_profile("default", roles={"coder": {"reasoning_effort": "extreme"}})
    with pytest.raises(Invalid):
        keys.update_profile("default", roles={"coder": {"temperature": 1}})
    with pytest.raises(NotFound):
        keys.add_profile("Other", "no-such-key")


def test_safe_path(svc):
    svc.repo.create_project("proj")
    assert svc.repo.safe_path("projects/proj/context.md").name == "context.md"
    with pytest.raises(Invalid):
        svc.repo.safe_path("app/agents/models.yaml")
    with pytest.raises(Invalid):
        svc.repo.safe_path("projects/../app/agents/models.yaml")


def test_print_out_outside_repo(root, tmp_path_factory, monkeypatch):
    from cadpipe.config import Settings
    from cadpipe.services import Services

    out = tmp_path_factory.mktemp("nextcloud") / "print-out"
    monkeypatch.setenv("CADPIPE_PRINT_OUT", str(out))
    s = Settings(root=root, openrouter_api_key="test", git_commit=False)
    assert s.print_out == out
    svc = Services(s, llm_factory=lambda secret, provider: None)
    q, repo = svc.queue, svc.repo
    repo.create_project("rack")
    repo.create_part("rack", "hook", filament="PLA-white", copies=1)
    with pytest.raises(NotFound):
        q.approve("rack", "hook")  # no STL yet
    stl = repo.part_dir("rack", "hook") / "out" / "part.stl"
    stl.parent.mkdir(parents=True, exist_ok=True)
    stl.write_bytes(b"solid x\nendsolid x\n")

    assert q.approve("rack", "hook") == {"path": "PLA-white/rack/hook.stl"}
    f = out / "PLA-white" / "rack" / "hook.stl"
    assert f.read_bytes() == stl.read_bytes()
    assert not (root / "print" / "out").exists()
    assert q.file("PLA-white/rack/hook.stl") == f.resolve()
    with pytest.raises(Invalid):
        q.file("../outside.stl")

    # re-approve after a copies change replaces the old file
    repo.update_meta("rack", "hook", copies=3)
    assert q.approve("rack", "hook") == {"path": "PLA-white/rack/hook__x3.stl"}
    assert not f.exists()
    assert [i["path"] for i in q.list()["groups"][0]["items"]] == ["PLA-white/rack/hook__x3.stl"]

    # files dropped into the folder by hand are listed too; deleted ones drop out
    other = out / "PETG-grey" / "TEST" / "test.stl"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"solid t\nendsolid t\n")
    assert [g["key"] for g in q.list()["groups"]] == ["PETG-grey", "PLA-white"]
    other.unlink()
    assert [g["key"] for g in q.list()["groups"]] == ["PLA-white"]

    # mark printed: status only; unqueue: delete if still there, back to review
    assert q.mark_printed("rack", "hook") == {"ok": True}
    assert repo.read_meta("rack", "hook")["status"] == "printed"
    assert (out / "PLA-white" / "rack" / "hook__x3.stl").exists()
    q.unqueue("rack", "hook")
    assert repo.read_meta("rack", "hook")["status"] == "review"
    assert q.list()["groups"] == []
    assert not (out / "PLA-white").exists() and out.exists()  # empty subfolders pruned, root kept
    q.unqueue("rack", "hook")  # already gone: no error
