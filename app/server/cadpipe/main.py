"""HTTP API. All routes under /api; generated files under /files; built frontend (if any) at /.

No authentication: the server binds to localhost and is exposed only via `tailscale serve`.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import gitops
from .models_config import ROLES, SETTING_CHOICES
from .keys import PROVIDERS
from .params import read_params
from .repo import STATUSES, Invalid, NotFound
from .services import Services


# ---------- request bodies ----------
class NewProject(BaseModel):
    name: str
    context: str | None = None


class TextBody(BaseModel):
    text: str


class NewPart(BaseModel):
    name: str
    title: str | None = None
    filament: str | None = None
    copies: int = 1
    orientation: str | None = None


class MetaPatch(BaseModel):
    title: str | None = None
    filament: str | None = None
    copies: int | None = None
    orientation: str | None = None
    status: str | None = None


class CadRun(BaseModel):
    instruction: str | None = None
    regenerate_spec: bool = False
    profile: str | None = None  # API key + model per role. None -> default profile


class ParamChanges(BaseModel):
    changes: dict[str, Any]


class IdeasRun(BaseModel):
    prompt: str | None = None
    profile: str | None = None


class NewIdea(BaseModel):
    title: str
    summary: str = ""
    generate_image: bool = False
    profile: str | None = None  # for the image; default profile if empty


class IdeaPatch(BaseModel):
    title: str | None = None
    summary: str | None = None
    image_brief: str | None = None  # the prompt the image model gets; "" = write a new one next time


class IdeaImage(BaseModel):
    rebrief: bool = False  # write a new image brief first instead of reusing the stored one
    profile: str | None = None  # default profile if empty


class Greenlight(BaseModel):
    part_name: str | None = None


class NewKey(BaseModel):
    name: str
    key: str
    provider: str | None = None  # openrouter | mistral; detected from the key if empty


class KeyPatch(BaseModel):
    name: str | None = None
    key: str | None = None  # replace the secret
    provider: str | None = None


class NewProfile(BaseModel):
    name: str
    key: str  # API key id


class ProfilePatch(BaseModel):
    name: str | None = None
    key: str | None = None  # API key id
    roles: dict[str, dict[str, Any]] | None = None


def create_app(services: Services | None = None) -> FastAPI:
    svc = services or Services()
    app = FastAPI(title="agentic-cad-pipeline", version="0.1.0")
    app.state.svc = svc
    repo, jobs = svc.repo, svc.jobs

    @app.exception_handler(NotFound)
    async def _nf(_: Request, e: NotFound):
        return JSONResponse({"detail": f"not found: {e}"}, status_code=404)

    @app.exception_handler(Invalid)
    async def _inv(_: Request, e: Invalid):
        return JSONResponse({"detail": str(e)}, status_code=400)

    def busy_guard(project: str, part: str | None) -> None:
        j = jobs.active_for(project, part)
        if j:
            raise HTTPException(409, f"job {j.id} is already {j.status} for this item")

    # ---------- meta ----------
    @app.get("/api/health")
    def health():
        return {"ok": True, "api_keys": len(svc.keys.list_keys()),
                "profiles": len(svc.keys.list_profiles()["profiles"])}

    @app.get("/api/meta")
    def meta():
        return {"statuses": STATUSES, "roles": ROLES, "setting_choices": SETTING_CHOICES,
                "filaments": repo.filaments(), "printer": repo.printer()}

    # ---------- projects ----------
    @app.get("/api/projects")
    def list_projects():
        return repo.list_projects()

    @app.post("/api/projects")
    def create_project(body: NewProject):
        return repo.create_project(body.name, body.context)

    @app.get("/api/projects/{project}")
    def get_project(project: str):
        return {**repo.get_project(project), "photos": svc.photos.list(project)}

    @app.put("/api/projects/{project}/context")
    def put_context(project: str, body: TextBody):
        repo.write_context(project, body.text)
        return {"ok": True}

    # ---------- project photos (image + caption, labelled IMG-n) ----------
    @app.get("/api/projects/{project}/photos")
    def list_photos(project: str):
        return svc.photos.list(project)

    @app.post("/api/projects/{project}/photos")
    async def add_photo(project: str, file: UploadFile = File(...), caption: str = Form("")):
        return svc.photos.add(project, file.filename or "photo", await file.read(), caption)

    @app.patch("/api/projects/{project}/photos/{photo_id}")
    def update_photo(project: str, photo_id: str, body: TextBody):
        return svc.photos.update(project, photo_id, body.text)

    @app.delete("/api/projects/{project}/photos/{photo_id}")
    def delete_photo(project: str, photo_id: str):
        svc.photos.delete(project, photo_id)
        return {"ok": True}

    # ---------- ideas ----------
    @app.get("/api/projects/{project}/ideas")
    def list_ideas(project: str):
        return repo.list_ideas(project)

    @app.post("/api/projects/{project}/ideas")
    def note_idea(project: str, body: NewIdea):
        rec = svc.ideation.note(project, body.title, body.summary)
        job = asdict(jobs.submit("idea_image", project, None, idea_id=rec["id"],
                                 profile=svc.keys.resolve(body.profile))) \
            if body.generate_image else None
        return {"idea": rec, "job": job}

    @app.patch("/api/projects/{project}/ideas/{idea_id}")
    def edit_idea(project: str, idea_id: str, body: IdeaPatch):
        return svc.ideation.edit(project, idea_id, body.title, body.summary, body.image_brief)

    @app.post("/api/projects/{project}/ideas/generate")
    def generate_ideas(project: str, body: IdeasRun):
        repo.get_project(project)
        busy_guard(project, None)
        return asdict(jobs.submit("ideas", project, None, prompt=body.prompt, profile=svc.keys.resolve(body.profile)))

    @app.post("/api/projects/{project}/ideas/{idea_id}/greenlight")
    def greenlight(project: str, idea_id: str, body: Greenlight):
        return svc.ideation.greenlight(project, idea_id, body.part_name)

    @app.post("/api/projects/{project}/ideas/{idea_id}/reject")
    def reject(project: str, idea_id: str):
        return svc.ideation.reject(project, idea_id)

    @app.post("/api/projects/{project}/ideas/{idea_id}/image")
    def idea_image(project: str, idea_id: str, body: IdeaImage | None = None):
        repo.read_idea(project, idea_id)
        return asdict(jobs.submit("idea_image", project, None, idea_id=idea_id,
                                  profile=svc.keys.resolve(body.profile if body else None),
                                  rebrief=bool(body and body.rebrief)))

    # ---------- parts ----------
    @app.post("/api/projects/{project}/parts")
    def create_part(project: str, body: NewPart):
        if body.filament:
            repo.require_filament(body.filament)
        return repo.create_part(project, body.name, title=body.title or body.name, filament=body.filament,
                                copies=body.copies, orientation=body.orientation, status="greenlit")

    @app.get("/api/projects/{project}/parts/{part}")
    def get_part(project: str, part: str):
        data = repo.get_part(project, part)
        code = repo.read_script(project, part)
        try:
            data["params"] = read_params(code) if code else []
        except SyntaxError as e:
            data["params"], data["params_error"] = [], str(e)
        active = jobs.active_for(project, part)
        data["active_job"] = asdict(active) if active else None
        data["files_base"] = f"/files/projects/{project}/parts/{part}"
        return data

    @app.patch("/api/projects/{project}/parts/{part}")
    def patch_part(project: str, part: str, body: MetaPatch):
        changes = {k: v for k, v in body.model_dump().items() if v is not None}
        return repo.update_meta(project, part, **changes)

    @app.put("/api/projects/{project}/parts/{part}/spec")
    def put_spec(project: str, part: str, body: TextBody):
        repo.read_meta(project, part)
        repo.write_spec(project, part, body.text)
        return {"ok": True}

    @app.get("/api/projects/{project}/parts/{part}/script")
    def get_script(project: str, part: str):
        return {"code": repo.read_script(project, part)}

    @app.post("/api/projects/{project}/parts/{part}/refs")
    async def upload_ref(project: str, part: str, file: UploadFile = File(...)):
        repo.read_meta(project, part)
        name = repo.save_ref(project, part, file.filename or "upload", await file.read())
        return {"name": name}

    @app.post("/api/projects/{project}/parts/{part}/run")
    def run_cad(project: str, part: str, body: CadRun):
        repo.read_meta(project, part)
        busy_guard(project, part)
        return asdict(jobs.submit("cad", project, part, instruction=body.instruction,
                                  regenerate_spec=body.regenerate_spec, profile=svc.keys.resolve(body.profile)))

    @app.post("/api/projects/{project}/parts/{part}/params")
    def set_params(project: str, part: str, body: ParamChanges):
        repo.read_meta(project, part)
        busy_guard(project, part)
        known = {p["name"] for p in read_params(repo.read_script(project, part))}
        unknown = set(body.changes) - known
        if unknown:
            raise HTTPException(400, f"unknown parameters: {sorted(unknown)}")
        return asdict(jobs.submit("rebuild", project, part, changes=body.changes))

    @app.post("/api/projects/{project}/parts/{part}/rollback/{iteration}")
    def rollback(project: str, part: str, iteration: int):
        repo.read_meta(project, part)
        busy_guard(project, part)
        return asdict(jobs.submit("rebuild", project, part, rollback_to=iteration))

    @app.post("/api/projects/{project}/parts/{part}/approve")
    def approve(project: str, part: str):
        busy_guard(project, part)
        res = svc.queue.approve(project, part)
        sha = None
        if svc.settings.git_commit:
            d = repo.part_dir(project, part)
            try:
                sha = gitops.commit(svc.settings.root,
                                    [d / "part.yaml", d / "SPEC.md", d / "part.py", d / "history.jsonl", d / "refs",
                                     repo.project_dir(project) / "context.md", svc.photos.dir(project)],
                                    f"{project}/{part}: approve iteration {repo.read_meta(project, part).get('iterations')}")
            except Exception as e:  # noqa: BLE001
                res["git_error"] = str(e)
        res["commit"] = sha
        return res

    @app.post("/api/projects/{project}/parts/{part}/unqueue")
    def unqueue(project: str, part: str):
        svc.queue.unqueue(project, part)
        return {"ok": True}

    @app.post("/api/projects/{project}/parts/{part}/printed")
    def printed(project: str, part: str):
        return svc.queue.mark_printed(project, part)  # {"ok": true}; status only, file stays

    # ---------- queue / filaments ----------
    @app.get("/api/queue")
    def queue(group_by: str = "filament"):
        return svc.queue.list(group_by)

    @app.get("/api/filaments")
    def filaments():
        return repo.filaments()

    # ---------- jobs ----------
    @app.get("/api/jobs")
    def list_jobs(project: str | None = None, part: str | None = None, limit: int = 50):
        return [asdict(j) for j in jobs.list(project, part)[:limit]]

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        if job_id not in jobs.jobs:
            raise HTTPException(404, "job not found")
        return asdict(jobs.jobs[job_id])

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        if job_id not in jobs.jobs:
            raise HTTPException(404, "job not found")
        return asdict(jobs.cancel(job_id))

    # ---------- settings ----------
    @app.get("/api/settings/keys")
    def list_keys():
        return svc.keys.list_keys()

    @app.post("/api/settings/keys")
    def add_key(body: NewKey):
        return svc.keys.add_key(body.name, body.key, body.provider or None)

    @app.patch("/api/settings/keys/{key_id}")
    def patch_key(key_id: str, body: KeyPatch):
        return svc.keys.update_key(key_id, body.name, body.key, body.provider or None)

    @app.delete("/api/settings/keys/{key_id}")
    def delete_key(key_id: str):
        svc.keys.delete_key(key_id)
        return {"ok": True}

    @app.get("/api/settings/profiles")
    def list_profiles():
        return {**svc.keys.list_profiles(), "definitions": ROLES, "setting_choices": SETTING_CHOICES,
                "providers": PROVIDERS}

    @app.post("/api/settings/profiles")
    def add_profile(body: NewProfile):
        return svc.keys.add_profile(body.name, body.key)

    @app.patch("/api/settings/profiles/{profile_id}")
    def patch_profile(profile_id: str, body: ProfilePatch):
        return svc.keys.update_profile(profile_id, body.name, body.key, body.roles)

    @app.post("/api/settings/profiles/{profile_id}/default")
    def default_profile(profile_id: str):
        return svc.keys.set_default(profile_id)

    @app.delete("/api/settings/profiles/{profile_id}")
    def delete_profile(profile_id: str):
        svc.keys.delete_profile(profile_id)
        return {"ok": True}

    @app.get("/api/settings/available-models/{role}")
    def available_models(role: str, refresh: bool = False, provider: str = "openrouter"):
        if role not in ROLES:
            raise HTTPException(404, "unknown role")
        if provider not in PROVIDERS:
            raise HTTPException(400, "unknown provider")
        try:
            return svc.catalog.for_role(role, refresh, provider)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"could not load the {PROVIDERS[provider]} model list: {e}")

    @app.get("/api/spend")
    def spend():
        out: dict[str, Any] = {"local": svc.spend.month_summary(), "keys": []}
        for k in svc.keys.list_keys():
            row: dict[str, Any] = {"id": k["id"], "name": k["name"], "provider": k["provider"]}
            if k["provider"] != "openrouter":
                row["note"] = ("Mistral doesn't report usage for a normal key. Spend here is estimated from tokens "
                               "and app/agents/mistral_prices.yaml; the real numbers are on console.mistral.ai.")
                out["keys"].append(row)
                continue
            try:
                info = svc.agents.client(svc.keys.key_secret(k["id"])).key_info()  # type: ignore[attr-defined]
                row["openrouter"] = {f: info.get(f) for f in
                                     ("usage", "usage_monthly", "usage_daily", "limit", "limit_remaining", "limit_reset")}
            except Exception as e:  # noqa: BLE001
                row["error"] = str(e)
            out["keys"].append(row)
        return out

    # ---------- files ----------
    @app.get("/print-out/{rel:path}")
    def print_out_file(rel: str):
        return FileResponse(svc.queue.file(rel))

    @app.get("/files/{rel:path}")
    def files(rel: str):
        return FileResponse(repo.safe_path(rel))

    if svc.settings.web_dist.exists():
        app.mount("/", StaticFiles(directory=svc.settings.web_dist, html=True), name="web")

    return app
