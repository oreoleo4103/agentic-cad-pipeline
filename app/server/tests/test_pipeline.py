"""End-to-end through the HTTP API with a fake LLM and the real build123d runner."""
from __future__ import annotations

from fastapi.testclient import TestClient

from cadpipe.main import create_app

from .conftest import FakeLLM


def _wait(svc):
    svc.jobs.wait_idle(timeout=180)


def test_full_flow(svc, fake_llm):
    c = TestClient(create_app(svc))
    assert c.post("/api/projects", json={"name": "rack"}).status_code == 200
    assert c.post("/api/projects/rack/parts", json={"name": "block"}).status_code == 200

    job = c.post("/api/projects/rack/parts/block/run", json={}).json()
    _wait(svc)
    job = c.get(f"/api/jobs/{job['id']}").json()
    assert job["status"] == "done", job
    assert job["cost_usd"] > 0

    part = c.get("/api/projects/rack/parts/block").json()
    assert part["meta"]["status"] == "ready"
    assert part["meta"]["filament"] == "PLA-white" and part["meta"]["copies"] == 2  # from spec JSON
    assert "```json" not in part["spec"]
    assert part["report"]["ok"] and part["report"]["bbox"]["size"] == [40.0, 20.0, 10.0]
    assert part["history"][-1]["verdict"] == "pass"
    assert {p["name"] for p in part["params"]} == {"width", "depth", "height"}
    r = c.get(f"{part['files_base']}/out/render_iso.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert [r for r, _ in fake_llm.calls] == ["spec", "coder", "reviewer"]

    # parameter edit -> rebuild without LLM
    job = c.post("/api/projects/rack/parts/block/params", json={"changes": {"width": 60}}).json()
    _wait(svc)
    part = c.get("/api/projects/rack/parts/block").json()
    assert part["report"]["bbox"]["size"][0] == 60.0
    assert part["history"][-1]["verdict"] == "manual"
    assert len(fake_llm.calls) == 3

    # rollback to iteration 1
    c.post("/api/projects/rack/parts/block/rollback/1")
    _wait(svc)
    part = c.get("/api/projects/rack/parts/block").json()
    assert part["report"]["bbox"]["size"][0] == 40.0

    # approve -> output folder (default <root>/print/out) -> printed (status only)
    res = c.post("/api/projects/rack/parts/block/approve").json()
    assert res["path"] == "PLA-white/rack/block__x2.stl"
    out = svc.settings.print_out / res["path"]
    assert out == svc.settings.root / "print" / "out" / "PLA-white" / "rack" / "block__x2.stl" and out.is_file()
    q = c.get("/api/queue?group_by=project").json()
    assert q["groups"][0]["key"] == "rack" and q["groups"][0]["items"][0]["copies"] == 2
    assert "state" not in q["groups"][0]["items"][0]
    r = c.get("/print-out/" + res["path"])
    assert r.status_code == 200 and r.content == out.read_bytes()
    assert c.get("/api/projects/rack/parts/block").json()["meta"]["status"] == "queued"
    assert c.post("/api/projects/rack/parts/block/printed").json() == {"ok": True}
    assert c.get("/api/projects/rack/parts/block").json()["meta"]["status"] == "printed"
    assert out.is_file()  # mark printed never moves or deletes
    assert len(c.get("/api/queue").json()["groups"]) == 1
    out.unlink()  # the user deletes it from a synced device
    assert c.get("/api/queue").json()["groups"] == []

    spend = c.get("/api/spend").json()
    assert spend["local"]["calls"] == 3 and spend["openrouter"]["limit"] == 20


def test_loop_retries_on_error_and_review_fail(root):
    from cadpipe.config import Settings
    from cadpipe.services import Services
    from .conftest import GOOD_SCRIPT

    broken = "from build123d import *\npart = undefined_name\n"
    llm = FakeLLM(coder_scripts=[broken, GOOD_SCRIPT, GOOD_SCRIPT], reviewer_verdicts=["fail", "pass"])
    svc = Services(Settings(root=root, openrouter_api_key="t", git_commit=False), llm_factory=lambda: llm)
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "p"})
    c.post("/api/projects/p/parts", json={"name": "x", "filament": "PETG-grey"})
    c.post("/api/projects/p/parts/x/run", json={"instruction": "make a block"})
    _wait(svc)
    hist = c.get("/api/projects/p/parts/x").json()["history"]
    assert [h["verdict"] for h in hist] == ["error", "fail", "pass"]
    roles = [r for r, _ in llm.calls]
    assert roles == ["spec", "coder", "coder", "reviewer", "coder", "reviewer"]


def test_ideas_flow(svc, fake_llm):
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "desk"})
    job = c.post("/api/projects/desk/ideas/generate", json={"prompt": "cables"}).json()
    _wait(svc)
    assert c.get(f"/api/jobs/{job['id']}").json()["status"] == "done"
    ideas = c.get("/api/projects/desk/ideas").json()
    assert len(ideas) == 1 and ideas[0]["image"] and ideas[0]["score"] == 8
    assert c.get(f"/files/projects/desk/ideas/{ideas[0]['image']}").status_code == 200
    part = c.post(f"/api/projects/desk/ideas/{ideas[0]['id']}/greenlight", json={}).json()
    assert part["name"] == "cable-comb" and part["filament"] == "PLA-white"
    detail = c.get("/api/projects/desk/parts/cable-comb").json()
    assert "concept.png" in detail["refs"]
    assert c.get("/api/projects/desk/ideas").json()[0]["status"] == "greenlit"


def test_guards(svc):
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "g"})
    c.post("/api/projects/g/parts", json={"name": "a"})
    assert c.post("/api/projects/g/parts/a/approve").status_code == 400  # no filament
    assert c.patch("/api/projects/g/parts/a", json={"filament": "nope"}).status_code == 400
    assert c.get("/api/projects/missing").status_code == 404
    assert c.get("/files/app/agents/models.yaml").status_code == 400
    r = c.put("/api/settings/models", json={"roles": {"coder": {"model": "a/b"}}})
    assert r.status_code == 200 and r.json()["roles"]["coder"]["model"] == "a/b"
