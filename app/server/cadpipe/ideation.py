"""Idea generation: several brainstorm runs -> filter -> (image brief -> concept image) -> idea cards.

Before each concept image a light "image brief" call turns the idea, its filament and the photos it names into a
precise prompt for the image model (which sees no photos and no project). The brief is stored on the idea
(`image_brief`), can be edited by LK, and is reused when the image is regenerated.

Ideas are stored as projects/<project>/ideas/<id>.yaml (+ <id>.png). Status: new | greenlit | rejected.
"""
from __future__ import annotations

import json
import re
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
        """Job kind `ideas`. params: prompt? (extra direction), profile (API key + model per role)"""
        p = ctx.job.project
        extra = (ctx.job.params.get("prompt") or "").strip()
        bcfg = self.agents.role("brainstorm", ctx)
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
            res, _ = self.agents.chat("brainstorm", content if photos else text, ctx=ctx, project=p)
            try:
                ideas = extract_json(res.text)
                raw += ideas if isinstance(ideas, list) else ideas.get("ideas", [])
            except Exception as e:  # noqa: BLE001
                ctx.log(f"Brainstorm run {i + 1} returned no usable JSON: {e}")

        if not raw:
            raise RuntimeError("no ideas generated")
        ctx.step(f"Filter: {len(raw)} candidates")
        fcfg = self.agents.role("idea_filter", ctx)
        res, _ = self.agents.chat(
            "idea_filter",
            f"{base}\n\n# Candidates\n```json\n{json.dumps(raw, indent=1)}\n```\n\n"
            f"Keep at most {fcfg.get('keep', 8)}. Reply with a JSON array.",
            json_mode=False, ctx=ctx, project=p)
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
                   "image_prompt": idea.get("image_prompt"), "image_brief": None, "image": None}
            self.repo.write_idea(p, rec)
            saved.append(rec)

        icfg = self.agents.role("concept_image", ctx)
        top = sorted(saved, key=lambda r: -(r.get("score") or 0))[: int(icfg.get("top_n", 3))]
        for rec in top:
            try:
                self._make_image(ctx, p, rec)
            except Exception as e:  # noqa: BLE001
                ctx.log(f"Concept image failed for {rec['id']}: {e}")
        return {"ideas": [r["id"] for r in saved]}

    def generate_image(self, ctx: JobContext) -> dict[str, Any]:
        """Job kind `idea_image`: concept image for one idea on demand. params: idea_id, rebrief? (write a new
        image brief first instead of reusing the stored one)"""
        p = ctx.job.project
        rec = self.repo.read_idea(p, ctx.job.params["idea_id"])
        return {"image": self._make_image(ctx, p, rec, rebrief=bool(ctx.job.params.get("rebrief")))}

    def _make_image(self, ctx: JobContext, p: str, rec: dict[str, Any], rebrief: bool = False) -> str:
        if rebrief or not rec.get("image_brief"):
            ctx.step(f"Image brief: {rec['title']}")
            try:
                rec["image_brief"] = self._brief(ctx, p, rec) or None
                self.repo.write_idea(p, rec)
            except Exception as e:  # noqa: BLE001  the image still works from the idea text alone
                ctx.log(f"Image brief failed for {rec['id']}, using the idea text: {e}")
        ctx.step(f"Concept image: {rec['title']}")
        brief = rec.get("image_brief")
        prompt = f"Realistic photo of one 3D-printed part:\n{brief}" if brief else self._image_prompt(rec)
        parts = self._idea_photos(p, rec)[1]
        refs = [x["image_url"]["url"] for x in parts if x.get("type") == "image_url"]
        if refs:  # LK's real room: the image model draws the part into it
            labels = "; ".join(x["text"] for x in parts if x.get("type") == "text")
            prompt += (f"\n\nThe {len(refs)} reference image(s) are LK's real room, in this order: {labels}. "
                       "Put the part into that real scene where the description says, matching the photo's "
                       "perspective, light and colours; keep everything else as it is in the photo. A drawing "
                       "among them only explains a shape: don't copy the paper into the image.")
        prompt += self._size_rule(brief or "")
        img = self.agents.image(prompt, references=refs or None, ctx=ctx, project=p)
        fname = f"{rec['id']}.{'jpg' if 'jpeg' in img.media_type else img.media_type.split('/')[-1]}"
        d = self.repo.ideas_dir(p)
        (d / fname).write_bytes(img.data)
        old = rec.get("image")
        if old and old != fname:  # regenerated with a different format: drop the old file
            (d / old).unlink(missing_ok=True)
        rec["image"], rec["image_rev"] = fname, int(rec.get("image_rev") or 0) + 1  # image_rev: UI cache-buster
        self.repo.write_idea(p, rec)
        return fname

    def _brief(self, ctx: JobContext, p: str, rec: dict[str, Any]) -> str:
        """One light call: idea + filament colour + photos -> a precise prompt for the image model. Photos named
        as IMG-n in the idea or the context go in alone; with none named, the project photos (newest 4)."""
        idea = {k: rec.get(k) for k in ("title", "summary", "printed_parts", "extra_parts", "filament",
                                         "orientation", "structure_notes") if rec.get(k)}
        filament = next((f"{f['name']} {f['notes']}".strip() for f in self.repo.filaments()
                         if f["name"] == rec.get("filament")), None)
        context = self.repo.read_context(p)
        named, parts = self._idea_photos(p, rec)
        text = (f"# Idea\n```json\n{json.dumps(idea, indent=1, ensure_ascii=False)}\n```\n\n"
                f"# Filament\n{filament or rec.get('filament') or '(not chosen: pick a plain colour from the list)'}\n\n"
                f"# Available filaments\n" + ("\n".join(f"- {f['name']} {f['notes']}" for f in self.repo.filaments())
                                             or "(none listed)") + "\n\n"
                f"# Printer\n{json.dumps(self.repo.printer())}\n\n"
                f"# Project context\n{context}\n\n"
                + (f"{t}\n\n" if (t := self.photos.context_text(p)) else ""))
        content: list[dict[str, Any]] = [{"type": "text", "text": text}]
        if named:
            head = ("# Photos the idea or the context refers to (label + description, then photo). "
                    "The part goes into the place shown here.")
        else:
            head = ("# Project photos (label + description, then photo). The idea names none of them: find the spot "
                    "the idea is about in them; a photo that doesn't show it is only there for the room's look.")
        if parts:
            content += [{"type": "text", "text": head}] + parts
        res, _ = self.agents.chat("image_brief", content, ctx=ctx, project=p)
        brief = res.text.strip().strip("`").strip()
        return brief[:2000]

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
               "image_prompt": None, "image_brief": None, "image": None}
        self.repo.write_idea(project, rec)
        return rec

    def edit(self, project: str, idea_id: str, title: str | None = None, summary: str | None = None,
             image_brief: str | None = None) -> dict[str, Any]:
        rec = self.repo.read_idea(project, idea_id)
        if title is not None:
            if not title.strip():
                raise Invalid("give the idea a title")
            rec["title"] = title.strip()[:200]
        if summary is not None:
            rec["summary"] = summary.strip()[:4000]
        if title is not None or summary is not None:
            rec["image_prompt"] = rec["image_brief"] = None  # the next image follows the edited text
        if image_brief is not None:  # LK's own wording for the image model; empty = write a new one next time
            if len(image_brief) > 4000:
                raise Invalid("image brief too long")
            rec["image_brief"] = image_brief.strip() or None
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

    def _idea_photos(self, p: str, rec: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
        """Photos for an idea's brief and image: the ones the idea or the context names as IMG-n (exactly
        those), else the project's newest 4. Returns (named labels, label + image content parts)."""
        idea = json.dumps({k: rec.get(k) for k in ("title", "summary", "printed_parts", "orientation",
                                                   "structure_notes")})
        named = self.photos.referenced(p, idea, self.repo.read_context(p))
        if named:
            return named, self.photos.content_parts(p, limit=4, prefer=named, only=named)
        return [], self.photos.content_parts(p, limit=4)

    @staticmethod
    def _size_rule(brief: str) -> str:
        """The brief's Size (and Scale check) line repeated as a hard rule at the end of the image prompt, so the
        size LK can correct in one place wins over everything else."""
        line = lambda name: next((m.group(1).strip() for m in  # noqa: E731
                                  [re.match(rf"\s*{name}\s*:\s*(.+)", x, re.I) for x in brief.splitlines()] if m), "")
        size, scale = line("size"), line("scale check")
        if not size:
            return ""
        return (f"\n\nHard rule: the part is exactly {size}" + (f" ({scale})" if scale else "") +
                ". Draw it at that size relative to everything around it; never larger or smaller, whatever else "
                "this prompt or the reference images suggest.")

    @staticmethod
    def _image_prompt(rec: dict[str, Any]) -> str:
        base = rec.get("image_prompt") or f"{rec.get('title')}: {rec.get('summary')}"
        return (f"Product concept render of a 3D-printed object. {base} "
                f"Matte FDM plastic with visible fine layer lines, studio lighting, neutral background, "
                f"no text, no logos.")
