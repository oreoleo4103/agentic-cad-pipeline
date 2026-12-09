"""Idea generation: several brainstorm runs -> filter -> concept images -> idea cards.

Ideas are stored as projects/<project>/ideas/<id>.yaml (+ <id>.png). Status: new | greenlit | rejected.
"""
from __future__ import annotations

import json
import shutil
import uuid
from typing import Any

from .agents import Agents
from .jobs import JobContext
from .openrouter import extract_json
from .photos import Photos
from .repo import Invalid, Repo, now, slugify

# One brainstorm run per angle; `runs` in the settings picks how many of these are used.
ANGLES = [
    "Only printed parts, no hardware beyond screws.",
    "Printed parts plus at most one bought or salvaged part listed in the context (magnets, inserts, LEDs, ...).",
    "Find an annoyance or friction in the context and remove it.",
    "Upgrade or extend something that already exists in the project.",
    "Something purely aesthetic that fits the design language.",
]


class Ideation:
    def __init__(self, repo: Repo, agents: Agents, photos: Photos):
        self.repo, self.agents, self.photos = repo, agents, photos

    def run_job(self, ctx: JobContext) -> dict[str, Any]:
        """Job kind `ideas`. params: prompt? (extra direction), overrides?"""
        p = ctx.job.project
        overrides = ctx.job.params.get("overrides") or {}
        extra = (ctx.job.params.get("prompt") or "").strip()
        bcfg = self.agents.models.role("brainstorm", overrides.get("brainstorm"))
        base = self._base_context(p)
        photos = self.photos.content_parts(p)  # labelled caption + image pairs

        raw: list[dict[str, Any]] = []
        for i, angle in enumerate(ANGLES[: int(bcfg.get("runs", 3))]):
            ctx.step(f"Brainstorm run {i + 1}: {angle}")
            text = (f"{base}\n\n# Angle for this run\n{angle}\n\n# Extra direction from LK\n{extra or '(none)'}\n\n"
                    f"Give {bcfg.get('ideas_per_run', 6)} ideas as a JSON array.")
            content = [{"type": "text", "text": text}]
            if photos:
                content += [{"type": "text", "text": "# Project photos (each label + description, then the photo)"}]
                content += photos
            res, _ = self.agents.chat("brainstorm", content if photos else text,
                                      override=overrides.get("brainstorm"), ctx=ctx, project=p)
            try:
                ideas = extract_json(res.text)
                raw += ideas if isinstance(ideas, list) else ideas.get("ideas", [])
            except Exception as e:  # noqa: BLE001
                ctx.log(f"Brainstorm run {i + 1} returned no usable JSON: {e}")

        if not raw:
            raise RuntimeError("no ideas generated")
        ctx.step(f"Filter: {len(raw)} candidates")
        fcfg = self.agents.models.role("idea_filter", overrides.get("idea_filter"))
        res, _ = self.agents.chat(
            "idea_filter",
            f"{base}\n\n# Candidates\n```json\n{json.dumps(raw, indent=1)}\n```\n\n"
            f"Keep at most {fcfg.get('keep', 8)}. Reply with a JSON array.",
            override=overrides.get("idea_filter"), json_mode=False, ctx=ctx, project=p)
        kept = extract_json(res.text)
        kept = kept if isinstance(kept, list) else kept.get("ideas", [])

        saved = []
        for idea in kept:
            idea_id = f"{slugify(idea.get('title', 'idea'))[:40]}-{uuid.uuid4().hex[:4]}"
            rec = {"id": idea_id, "status": "new", "created": now(), "job": ctx.job.id,
                   "title": idea.get("title"), "summary": idea.get("summary"),
                   "printed_parts": idea.get("printed_parts", []), "extra_parts": idea.get("extra_parts", []),
                   "filament": idea.get("filament"), "orientation": idea.get("orientation"),
                   "structure_notes": idea.get("structure_notes"), "effort": idea.get("effort"),
                   "score": idea.get("score"), "reason": idea.get("reason"),
                   "image_prompt": idea.get("image_prompt"), "image": None}
            self.repo.write_idea(p, rec)
            saved.append(rec)

        icfg = self.agents.models.role("concept_image", overrides.get("concept_image"))
        top = sorted(saved, key=lambda r: -(r.get("score") or 0))[: int(icfg.get("top_n", 3))]
        for rec in top:
            ctx.step(f"Concept image: {rec['title']}")
            try:
                img = self.agents.image(self._image_prompt(rec), override=overrides.get("concept_image"),
                                        ctx=ctx, project=p)
                ext = "jpg" if "jpeg" in img.media_type else img.media_type.split("/")[-1]
                fname = f"{rec['id']}.{ext}"
                (self.repo.ideas_dir(p) / fname).write_bytes(img.data)
                rec["image"], rec["image_rev"] = fname, int(rec.get("image_rev") or 0) + 1
                self.repo.write_idea(p, rec)
            except Exception as e:  # noqa: BLE001
                ctx.log(f"Concept image failed for {rec['id']}: {e}")
        return {"ideas": [r["id"] for r in saved]}

    def generate_image(self, ctx: JobContext) -> dict[str, Any]:
        """Job kind `idea_image`: concept image for one idea on demand. params: idea_id."""
        p = ctx.job.project
        rec = self.repo.read_idea(p, ctx.job.params["idea_id"])
        ctx.step(f"Concept image: {rec['title']}")
        img = self.agents.image(self._image_prompt(rec), ctx=ctx, project=p)
        fname = f"{rec['id']}.{'jpg' if 'jpeg' in img.media_type else img.media_type.split('/')[-1]}"
        d = self.repo.ideas_dir(p)
        (d / fname).write_bytes(img.data)
        old = rec.get("image")
        if old and old != fname:  # regenerated with a different format: drop the old file
            (d / old).unlink(missing_ok=True)
        rec["image"], rec["image_rev"] = fname, int(rec.get("image_rev") or 0) + 1  # image_rev: UI cache-buster
        self.repo.write_idea(p, rec)
        return {"image": fname}

    def note(self, project: str, title: str, summary: str = "") -> dict[str, Any]:
        """An idea LK writes down himself (e.g. sparked by a generated one). Not part of the context."""
        self.repo.get_project(project)
        title = (title or "").strip()
        if not title:
            raise Invalid("give the idea a title")
        if len(title) > 200 or len(summary or "") > 4000:
            raise Invalid("idea text too long")
        rec = {"id": f"{slugify(title)[:40]}-{uuid.uuid4().hex[:4]}", "status": "new", "created": now(),
               "source": "manual", "title": title, "summary": (summary or "").strip(),
               "printed_parts": [], "extra_parts": [], "filament": None, "orientation": None,
               "structure_notes": None, "effort": None, "score": None, "reason": None,
               "image_prompt": None, "image": None}
        self.repo.write_idea(project, rec)
        return rec

    def edit(self, project: str, idea_id: str, title: str | None = None, summary: str | None = None) -> dict[str, Any]:
        rec = self.repo.read_idea(project, idea_id)
        if title is not None:
            if not title.strip():
                raise Invalid("give the idea a title")
            rec["title"] = title.strip()[:200]
        if summary is not None:
            rec["summary"] = summary.strip()[:4000]
        if title is not None or summary is not None:
            rec["image_prompt"] = None  # image follows the edited text
        self.repo.write_idea(project, rec)
        return rec

    def greenlight(self, project: str, idea_id: str, part_name: str | None = None) -> dict[str, Any]:
        rec = self.repo.read_idea(project, idea_id)
        name = slugify(part_name or rec.get("title") or idea_id)
        filament = rec.get("filament") if rec.get("filament") in {f["name"] for f in self.repo.filaments()} else None
        meta = self.repo.create_part(project, name, title=rec.get("title") or name, status="greenlit",
                                     filament=filament, orientation=rec.get("orientation"), source_idea=idea_id)
        if rec.get("image"):
            src = self.repo.ideas_dir(project) / rec["image"]
            if src.exists():
                shutil.copy2(src, self.repo.part_dir(project, name) / "refs" / f"concept{src.suffix}")
        rec["status"], rec["part"] = "greenlit", name
        self.repo.write_idea(project, rec)
        return meta

    def reject(self, project: str, idea_id: str) -> dict[str, Any]:
        rec = self.repo.read_idea(project, idea_id)
        rec["status"] = "rejected"
        self.repo.write_idea(project, rec)
        return rec

    # ---------- helpers ----------
    def _base_context(self, p: str) -> str:
        existing = [f"- {m['name']}: {m.get('title')} ({m['status']})" for m in self.repo.list_parts(p)]
        old = []
        for i in self.repo.list_ideas(p):
            tag = ", LK's own idea" if i.get("source") == "manual" else ""
            old.append(f"- {i.get('title')} ({i.get('status')}{tag})")
        filaments = "\n".join(f"- {f['name']} {f['notes']}" for f in self.repo.filaments()) or "(none listed)"
        return (
            f"# Project context\n{self.repo.read_context(p)}\n\n"
            + (f"{photos}\n\n" if (photos := self.photos.context_text(p)) else "")
            + f"# Printer\n{json.dumps(self.repo.printer())}\n\n"
            f"# Available filaments (one filament per printed part; multi-colour = multi-part)\n{filaments}\n\n"
            f"# Existing parts\n" + ("\n".join(existing) or "(none)") + "\n\n"
            f"# Earlier ideas (don't repeat)\n" + ("\n".join(old) or "(none)")
        )

    @staticmethod
    def _image_prompt(rec: dict[str, Any]) -> str:
        base = rec.get("image_prompt") or f"{rec.get('title')}: {rec.get('summary')}"
        return (f"Product concept render of a 3D-printed object. {base} "
                f"Matte FDM plastic with visible fine layer lines, studio lighting, neutral background, "
                f"no text, no logos.")
