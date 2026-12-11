"""End-to-end through the HTTP API with a fake LLM and the real build123d runner."""
from __future__ import annotations

import json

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
    assert spend["local"]["calls"] == 3 and spend["keys"][0]["openrouter"]["limit"] == 20


def test_loop_retries_on_error_and_review_fail(root):
    from cadpipe.config import Settings
    from cadpipe.services import Services
    from .conftest import GOOD_SCRIPT

    broken = "from build123d import *\npart = undefined_name\n"
    llm = FakeLLM(coder_scripts=[broken, GOOD_SCRIPT, GOOD_SCRIPT], reviewer_verdicts=["fail", "pass"])
    svc = Services(Settings(root=root, openrouter_api_key="t", git_commit=False), llm_factory=lambda secret, provider: llm)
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
    assert c.get("/files/app/.state/keys.yaml").status_code == 400
    r = c.patch("/api/settings/profiles/default", json={"roles": {"coder": {"model": "a/b"}}})
    assert r.status_code == 200 and r.json()["roles"]["coder"]["model"] == "a/b"
    assert c.patch("/api/settings/profiles/default", json={"roles": {"coder": {"bogus": 1}}}).status_code == 400
    assert c.post("/api/projects/g/parts/a/run", json={"profile": "nope"}).status_code == 404


def test_profiles_pick_key_and_models(root):
    """Env key -> key 'main' + profile 'Default'. Profiles choose a key and their models; a run uses its profile."""
    import os
    import stat

    from cadpipe.config import Settings
    from cadpipe.services import Services

    clients: dict[str, FakeLLM] = {}

    def factory(secret, provider):
        return clients.setdefault(secret, FakeLLM())

    svc = Services(Settings(root=root, openrouter_api_key="sk-env-1234", git_commit=False), llm_factory=factory)
    c = TestClient(create_app(svc))
    assert c.get("/api/settings/keys").json() == [
        {"id": "main", "name": "Main", "provider": "openrouter", "provider_label": "OpenRouter",
         "masked": "…1234", "used_by": ["Default"]}]
    prof = c.get("/api/settings/profiles").json()
    assert prof["default"] == "default" and prof["profiles"][0]["keys"] == ["Main"]
    assert {r["key"] for r in prof["profiles"][0]["roles"].values()} == {"main"}
    assert stat.S_IMODE(os.stat(svc.settings.keys_file).st_mode) == 0o600

    assert c.post("/api/settings/keys", json={"name": "Side", "key": "sk-side-9999"}).json()["id"] == "side"
    cheap = c.post("/api/settings/profiles", json={"name": "Cheap tests", "key": "side"}).json()
    assert cheap["id"] == "cheap-tests" and not cheap["default"] and cheap["keys"] == ["Side"]
    assert cheap["roles"]["coder"]["model"] == prof["profiles"][0]["roles"]["coder"]["model"]  # copied
    c.patch("/api/settings/profiles/cheap-tests",
            json={"roles": {r: {"model": f"cheap/{r}"} for r in ("spec", "coder", "reviewer")}})
    # a second profile on the same key, with other models
    c.post("/api/settings/profiles", json={"name": "Best", "key": "side"})
    c.patch("/api/settings/profiles/best", json={"roles": {"coder": {"model": "best/coder"}}})
    body = json.dumps([c.get("/api/settings/keys").json(), c.get("/api/settings/profiles").json()])
    assert "sk-side-9999" not in body and "sk-env-1234" not in body  # secrets never leave the server
    assert c.delete("/api/settings/keys/side").status_code == 400  # still used by profiles

    c.post("/api/projects", json={"name": "p"})
    c.post("/api/projects/p/parts", json={"name": "x", "filament": "PETG-grey"})
    job = c.post("/api/projects/p/parts/x/run", json={"profile": "cheap-tests"}).json()
    assert job["params"]["profile"] == "cheap-tests"
    _wait(svc)
    assert "sk-env-1234" not in clients  # the default profile's key was never used
    assert clients["sk-side-9999"].calls == [("spec", "cheap/spec"), ("coder", "cheap/coder"),
                                             ("reviewer", "cheap/reviewer")]
    assert c.get("/api/projects/p/parts/x").json()["history"][-1]["profile"] == "Cheap tests"
    # image jobs on the Ideas page run on the picked profile too, not always the default
    c.patch("/api/settings/profiles/cheap-tests", json={"roles": {"image_brief": {"model": "cheap/brief"},
                                                                  "concept_image": {"model": "cheap/img"}}})
    r = c.post("/api/projects/p/ideas", json={"title": "Hook", "generate_image": True, "profile": "cheap-tests"})
    assert r.json()["job"]["params"]["profile"] == "cheap-tests"
    _wait(svc)
    idea = r.json()["idea"]["id"]
    job = c.post(f"/api/projects/p/ideas/{idea}/image", json={"rebrief": True, "profile": "cheap-tests"}).json()
    assert job["params"]["profile"] == "cheap-tests"
    _wait(svc)
    assert clients["sk-side-9999"].calls[-2:] == [("image_brief", "cheap/brief"), ("concept_image", "cheap/img")]
    assert c.post(f"/api/projects/p/ideas/{idea}/image").json()["params"]["profile"] == "default"  # no body
    _wait(svc)
    spend = c.get("/api/spend").json()
    assert spend["local"]["by_profile"]["cheap-tests"] > 0 and {k["id"] for k in spend["keys"]} == {"main", "side"}

    # switch a profile's key; no profile given -> default, stored on the job
    c.patch("/api/settings/profiles/best", json={"key": "main"})
    c.post("/api/settings/profiles/best/default")
    job = c.post("/api/projects/p/parts/x/run", json={"instruction": "again"}).json()
    assert job["params"]["profile"] == "best"
    _wait(svc)
    assert ("coder", "best/coder") in clients["sk-env-1234"].calls
    c.delete("/api/settings/profiles/best")
    assert c.get("/api/settings/profiles").json()["default"] == "default"


def test_profiles_migrate_from_per_key_models(root):
    """The short-lived format where each key had its own models becomes one profile per key."""
    import yaml

    from cadpipe.keys import Keys
    from cadpipe.models_config import ModelsConfig

    f = root / "app" / ".state" / "keys.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(yaml.safe_dump({"default": "b", "keys": [
        {"id": "a", "name": "A", "key": "sk-a", "roles": {"coder": {"model": "a/coder"}}},
        {"id": "b", "name": "B", "key": "sk-b", "roles": {"coder": {"model": "b/coder"}}}]}))
    keys = Keys(f, ModelsConfig(root / "app" / "agents" / "models.yaml"), env_key="sk-ignored")
    profs = keys.list_profiles()
    assert profs["default"] == "b" and [(p["name"], p["keys"]) for p in profs["profiles"]] == [("A", ["A"]), ("B", ["B"])]
    assert keys.role("coder")["model"] == "b/coder" and keys.credentials("coder") == ("sk-b", "openrouter")
    assert "roles" not in f.read_text().split("profiles:")[0]  # keys are credentials only now


def _jpeg(w=3000, h=2000, color=(200, 80, 40), exif_orientation=None) -> bytes:
    import io

    from PIL import Image

    im = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation  # Orientation tag
        im.save(buf, "JPEG", exif=exif.tobytes())
    else:
        im.save(buf, "JPEG")
    return buf.getvalue()


def test_project_photos_bound_to_captions(svc, fake_llm):
    import io

    from PIL import Image

    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "desk"})

    # phone-sized photo shot in portrait (EXIF rotate 90) -> downscaled, upright, EXIF dropped
    r = c.post("/api/projects/desk/photos", files={"file": ("PXL_001.jpg", _jpeg(exif_orientation=6), "image/jpeg")},
               data={"caption": "Desk from the left. The monitor arm clamp is where I want a headphone hook."})
    assert r.status_code == 200, r.text
    p1 = r.json()
    assert p1["id"] == "IMG-1" and p1["caption"].startswith("Desk from the left")
    img = Image.open(io.BytesIO(c.get(p1["url"]).content))
    assert img.size == (1067, 1600) and not img.getexif()  # rotated to portrait, long side 1600

    p2 = c.post("/api/projects/desk/photos", files={"file": ("cables.png", _png(), "image/png")}).json()
    assert p2["id"] == "IMG-2" and p2["caption"] == ""  # caption optional
    assert c.patch("/api/projects/desk/photos/IMG-2", json={"text": "Cable mess under the desk"}).json()["caption"] \
        == "Cable mess under the desk"
    p3 = c.post("/api/projects/desk/photos", files={"file": ("x.jpg", _jpeg(40, 30), "image/jpeg")},
                data={"caption": "delete me"}).json()
    assert c.delete(f"/api/projects/desk/photos/{p3['id']}").json() == {"ok": True}
    p4 = c.post("/api/projects/desk/photos", files={"file": ("y.jpg", _jpeg(40, 30), "image/jpeg")},
                data={"caption": "Shelf above the desk"}).json()
    assert p4["id"] == "IMG-4"  # labels are never reused
    proj = c.get("/api/projects/desk").json()
    assert [p["id"] for p in proj["photos"]] == ["IMG-1", "IMG-2", "IMG-4"]

    bad = c.post("/api/projects/desk/photos", files={"file": ("IMG_1.heic", b"not an image", "image/heic")})
    assert bad.status_code == 400 and "HEIC" in bad.json()["detail"]

    # brainstorm sees every caption in the text and each image right after its own label
    c.post("/api/projects/desk/ideas/generate", json={"prompt": "something for IMG-1"})
    _wait(svc)
    content = fake_llm.user_content["brainstorm"][0]
    assert isinstance(content, list)
    assert "IMG-1: Desk from the left" in content[0]["text"] and "IMG-4: Shelf above the desk" in content[0]["text"]
    pairs = [(content[i]["text"], content[i + 1]["type"]) for i in range(len(content) - 1)
             if content[i]["type"] == "text" and content[i]["text"].startswith("IMG-")]
    assert pairs == [("IMG-1: Desk from the left. The monitor arm clamp is where I want a headphone hook.",
                      "image_url"),
                     ("IMG-2: Cable mess under the desk", "image_url"),
                     ("IMG-4: Shelf above the desk", "image_url")]
    # text-only filter gets the captions, no images
    assert isinstance(fake_llm.user_content["idea_filter"][0], str)
    assert "IMG-2: Cable mess under the desk" in fake_llm.user_content["idea_filter"][0]

    # spec writer gets the labelled photos too
    c.post("/api/projects/desk/parts", json={"name": "hook"})
    c.post("/api/projects/desk/parts/hook/run", json={})
    _wait(svc)
    spec = fake_llm.user_content["spec"][0]
    assert "IMG-1: Desk from the left" in spec[0]["text"]
    assert sum(1 for x in spec if x["type"] == "image_url") == 3


def _png() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (800, 600), (0, 0, 0, 0)).save(buf, "PNG")
    return buf.getvalue()


def test_own_idea(svc, fake_llm):
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "desk"})
    context_before = c.get("/api/projects/desk").json()["context"]
    c.post("/api/projects/desk/ideas/generate", json={})
    _wait(svc)
    gen = c.get("/api/projects/desk/ideas").json()[0]

    r = c.post("/api/projects/desk/ideas", json={
        "title": "Cable comb that clips onto the desk leg", "summary": "Like the comb idea, but on the leg.",
        "generate_image": True})
    assert r.status_code == 200, r.text
    own, job = r.json()["idea"], r.json()["job"]
    assert own["source"] == "manual" and own["status"] == "new" and own["score"] is None
    assert job["kind"] == "idea_image"
    _wait(svc)
    ideas = c.get("/api/projects/desk/ideas").json()
    assert ideas[0]["id"] == own["id"] and ideas[0]["image"]  # own ideas listed first, image generated
    assert fake_llm.calls[-1] == ("concept_image", "openai/gpt-image-2")

    assert gen["id"] != own["id"]
    # generated ideas are editable too; other fields stay, the stored image prompt is dropped
    g = c.patch(f"/api/projects/desk/ideas/{gen['id']}",
                json={"title": "Cable comb, 6 slots", "summary": "For the 6 cables behind the monitor."}).json()
    assert g["title"] == "Cable comb, 6 slots" and g["summary"] == "For the 6 cables behind the monitor."
    assert g["score"] == gen["score"] and g["filament"] == gen["filament"] and g["image_prompt"] is None
    # without image; edit text; not part of the context
    plain = c.post("/api/projects/desk/ideas", json={"title": "Monitor riser drawer"}).json()
    assert plain["job"] is None
    e = c.patch(f"/api/projects/desk/ideas/{plain['idea']['id']}", json={"summary": "Shallow, for pens"}).json()
    assert e["summary"] == "Shallow, for pens" and e["title"] == "Monitor riser drawer"
    assert c.get("/api/projects/desk").json()["context"] == context_before

    # edit an idea that has an image, then regenerate: prompt uses the new text, file replaced in place
    c.patch(f"/api/projects/desk/ideas/{own['id']}", json={"summary": "Matte black, two prongs."})
    before = next(i for i in c.get("/api/projects/desk/ideas").json() if i["id"] == own["id"])
    prompts = []
    orig_image = fake_llm.image
    fake_llm.image = lambda model, prompt, quality=None, references=None: (prompts.append(prompt),
                                                                          orig_image(model, prompt))[1]
    c.post(f"/api/projects/desk/ideas/{own['id']}/image")
    _wait(svc)
    after = next(i for i in c.get("/api/projects/desk/ideas").json() if i["id"] == own["id"])
    # the edit dropped the old brief, so a new one was written from the new text and went to the image model
    brief_in = fake_llm.user_content["image_brief"][-1][0]["text"]
    assert "Matte black, two prongs." in brief_in and "Like the comb idea" not in brief_in
    assert after["image_brief"] in prompts[-1] and after["image_brief"].startswith("Part: cable comb")
    assert after["image"] == before["image"] and after["image_rev"] == before["image_rev"] + 1
    assert sorted(p.name for p in svc.repo.ideas_dir("desk").glob(own["id"] + ".*")) == \
        [own["id"] + ".png", own["id"] + ".yaml"]

    assert c.post("/api/projects/desk/ideas", json={"title": "  "}).status_code == 400

    # greenlight works like for generated ideas; brainstorm knows it's my idea (don't repeat)
    part = c.post(f"/api/projects/desk/ideas/{own['id']}/greenlight", json={}).json()
    assert part["source_idea"] == own["id"]
    c.post("/api/projects/desk/ideas/generate", json={})
    _wait(svc)
    last = fake_llm.user_content["brainstorm"][-1]
    assert "- Cable comb that clips onto the desk leg (greenlit, LK's own idea)" in last


def test_referenced_photos_reach_spec_coder_reviewer(svc, fake_llm):
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "desk"})
    for n in range(1, 11):  # 10 photos: IMG-1 and IMG-2 are outside the newest 8
        c.post("/api/projects/desk/photos", files={"file": (f"p{n}.jpg", _jpeg(64, 48), "image/jpeg")},
               data={"caption": f"photo number {n}"})
    idea = c.post("/api/projects/desk/ideas",
                  json={"title": "Headphone hook", "summary": "Clamps onto the pole in IMG-1."}).json()["idea"]
    c.post(f"/api/projects/desk/ideas/{idea['id']}/greenlight", json={"part_name": "hook"})
    c.post("/api/projects/desk/parts/hook/run", json={})
    _wait(svc)

    def labels(content):
        return [x["text"].split(":")[0] for x in content if x["type"] == "text" and x["text"].startswith("IMG-")]

    spec_in = fake_llm.user_content["spec"][0]
    assert labels(spec_in)[0] == "IMG-1" and len(labels(spec_in)) == 8  # named photo first, then newest 7
    assert "IMG-2" not in labels(spec_in)
    assert "IMG-" not in fake_llm.user_content["coder"][0]  # spec names no photo -> nothing extra
    assert labels(fake_llm.user_content["reviewer"][0]) == []

    # a spec that names IMG-2: the coder gets its description, the reviewer the photo itself
    spec = c.get("/api/projects/desk/parts/hook").json()["spec"]
    c.put("/api/projects/desk/parts/hook/spec", json={"text": spec + "\nMounts under the shelf in IMG-2.\n"})
    c.post("/api/projects/desk/parts/hook/run", json={})
    _wait(svc)
    coder_in = fake_llm.user_content["coder"][-1]
    assert "- IMG-2: photo number 2" in coder_in and "IMG-1:" not in coder_in
    rev = fake_llm.user_content["reviewer"][-1]
    assert labels(rev) == ["IMG-2"]
    i = next(k for k, x in enumerate(rev) if x["type"] == "text" and x["text"].startswith("IMG-2"))
    assert rev[i + 1]["type"] == "image_url"


def test_image_brief_between_idea_and_image(svc, fake_llm):
    """A light call turns the idea + its filament + the photos it names into the image prompt; stored, editable,
    reused on regenerate, rewritten on request, and the image still comes when the brief fails."""
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "desk"})
    c.post("/api/projects/desk/photos", files={"file": ("a.jpg", _jpeg(40, 30), "image/jpeg")},
           data={"caption": "Black monitor-arm pole"})
    c.post("/api/projects/desk/photos", files={"file": ("b.jpg", _jpeg(40, 30), "image/jpeg")},
           data={"caption": "Unrelated shelf"})
    own = c.post("/api/projects/desk/ideas", json={
        "title": "Headphone hook", "summary": "Clamps onto the pole in IMG-1.", "generate_image": True}).json()["idea"]
    _wait(svc)
    rec = next(i for i in c.get("/api/projects/desk/ideas").json() if i["id"] == own["id"])
    content = fake_llm.user_content["image_brief"][-1]
    text = content[0]["text"]
    assert "Clamps onto the pole in IMG-1." in text and "PLA-white" in text  # idea + filament list
    images = [x for x in content if x.get("type") == "image_url"]
    labels = " ".join(x["text"] for x in content if x.get("type") == "text")
    assert len(images) == 1 and "Black monitor-arm pole" in labels and "Unrelated shelf" not in labels.split("# Photos")[-1]
    assert rec["image_brief"] and rec["image_brief"] in fake_llm.image_prompts[-1]
    # the Size line comes back as the last thing the image model reads
    assert fake_llm.image_prompts[-1].rstrip().endswith("whatever else this prompt or the reference images suggest.")
    assert "Hard rule: the part is exactly 60 mm wide × 15 mm deep × 25 mm tall (shorter than the mug" \
        in fake_llm.image_prompts[-1]
    # the image model gets the same photo as a reference, with a note on how to use it
    assert len(fake_llm.image_refs[-1]) == 1 and fake_llm.image_refs[-1][0].startswith("data:image/")
    assert "IMG-1: Black monitor-arm pole" in fake_llm.image_prompts[-1].split(rec["image_brief"])[1]

    # an idea that names no photo: the brief model gets the project photos to find the spot itself
    other = c.post("/api/projects/desk/ideas", json={"title": "Cover for the monitor holder",
                                                    "generate_image": True}).json()["idea"]
    _wait(svc)
    content = fake_llm.user_content["image_brief"][-1]
    labels = " ".join(x["text"] for x in content if x.get("type") == "text")
    assert "names none of them" in labels
    assert len([x for x in content if x.get("type") == "image_url"]) == 2
    assert "Black monitor-arm pole" in labels.split("# Project photos")[-1] and "Unrelated shelf" in labels
    assert other["id"] != own["id"]

    # regenerate reuses the stored brief: no second brief call
    n = len(fake_llm.user_content["image_brief"])
    c.post(f"/api/projects/desk/ideas/{own['id']}/image")
    _wait(svc)
    assert len(fake_llm.user_content["image_brief"]) == n and rec["image_brief"] in fake_llm.image_prompts[-1]

    # LK edits the brief by hand -> used as is
    c.patch(f"/api/projects/desk/ideas/{own['id']}", json={"image_brief": "A red hook on a black pole."})
    c.post(f"/api/projects/desk/ideas/{own['id']}/image")
    _wait(svc)
    assert "A red hook on a black pole." in fake_llm.image_prompts[-1] and len(fake_llm.user_content["image_brief"]) == n

    # rebrief -> a fresh brief replaces the hand-written one
    c.post(f"/api/projects/desk/ideas/{own['id']}/image", json={"rebrief": True})
    _wait(svc)
    assert len(fake_llm.user_content["image_brief"]) == n + 1
    assert "Part: cable comb" in fake_llm.image_prompts[-1]

    # a failing brief call doesn't block the image: it keeps the last brief, or without one uses the idea text
    c.patch(f"/api/projects/desk/ideas/{own['id']}", json={"image_brief": ""})
    assert next(i for i in c.get("/api/projects/desk/ideas").json() if i["id"] == own["id"])["image_brief"] is None
    orig = fake_llm.chat

    def broken(model, messages, **kw):
        if "You write the image brief" in messages[0]["content"]:
            raise RuntimeError("model down")
        return orig(model, messages, **kw)
    fake_llm.chat = broken
    c.post(f"/api/projects/desk/ideas/{own['id']}/image")
    _wait(svc)
    assert "Headphone hook" in fake_llm.image_prompts[-1]


def test_reference_photos_need_a_key_and_model_that_take_them(svc, fake_llm):
    """With photos, the image job sends them as references; a Mistral key or a model without image input is a
    clear error, not a quiet text-only image."""
    c = TestClient(create_app(svc))
    c.post("/api/projects", json={"name": "desk"})
    c.post("/api/projects/desk/photos", files={"file": ("a.jpg", _jpeg(40, 30), "image/jpeg")},
           data={"caption": "The desk"})
    c.post("/api/settings/keys", json={"name": "Mistral", "key": "B" * 32})
    c.patch("/api/settings/profiles/default", json={"roles": {"concept_image": {"key": "mistral"}}})
    job = c.post("/api/projects/desk/ideas", json={"title": "Hook", "generate_image": True}).json()["job"]
    _wait(svc)
    j = c.get(f"/api/jobs/{job['id']}").json()
    assert j["status"] == "failed" and "Mistral key 'Mistral'" in j["error"] and "OpenRouter key" in j["error"]

    c.patch("/api/settings/profiles/default", json={"roles": {"concept_image": {"key": "main"}}})
    svc.agents.reference_limit = lambda model: 0
    idea = c.get("/api/projects/desk/ideas").json()[0]["id"]
    job = c.post(f"/api/projects/desk/ideas/{idea}/image", json={}).json()
    _wait(svc)
    j = c.get(f"/api/jobs/{job['id']}").json()
    assert j["status"] == "failed" and "doesn't accept reference photos" in j["error"]

    svc.agents.reference_limit = lambda model: 4
    job = c.post(f"/api/projects/desk/ideas/{idea}/image", json={}).json()
    _wait(svc)
    assert c.get(f"/api/jobs/{job['id']}").json()["status"] == "done" and len(fake_llm.image_refs[-1]) == 1
