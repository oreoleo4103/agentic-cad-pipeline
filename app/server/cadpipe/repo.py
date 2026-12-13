"""Filesystem layer: projects, parts, filaments, printer.

The files are the source of truth. Layout:

    projects/<project>/context.md
    projects/<project>/photos/ (photos.yaml + img-NNN.jpg, see photos.py)
    projects/<project>/ideas/<idea-id>.yaml (+ <idea-id>.png concept image)
    projects/<project>/parts/<part>/
        part.yaml      status + metadata (tracked)
        SPEC.md        spec (tracked)
        part.py        build123d script (tracked)
        history.jsonl  one line per CAD iteration (tracked)
        refs/          sketches, photos, concept image, mating STEP files (tracked)
        out/           renders, exports, per-iteration snapshots (gitignored)
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .config import Settings

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

STATUSES = ["idea", "greenlit", "spec", "modeling", "review", "ready", "queued", "printed"]

REF_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".step", ".stp", ".stl", ".pdf", ".md", ".txt"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


class NotFound(Exception):
    pass


class Invalid(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s or "item")[:64]


def check_slug(slug: str) -> str:
    if not SLUG_RE.match(slug or ""):
        raise Invalid(f"invalid name '{slug}': use lowercase letters, digits and dashes")
    return slug


class Repo:
    def __init__(self, settings: Settings):
        self.s = settings

    # ---------- projects ----------
    def project_dir(self, project: str) -> Path:
        return self.s.projects_dir / check_slug(project)

    def list_projects(self) -> list[dict[str, Any]]:
        if not self.s.projects_dir.exists():
            return []
        out = []
        for d in sorted(p for p in self.s.projects_dir.iterdir() if p.is_dir() and SLUG_RE.match(p.name)):
            parts = self.list_parts(d.name)
            counts: dict[str, int] = {}
            for p in parts:
                counts[p["status"]] = counts.get(p["status"], 0) + 1
            out.append({"slug": d.name, "parts": len(parts), "status_counts": counts,
                        "ideas_new": sum(1 for i in self.list_ideas(d.name) if i.get("status") == "new")})
        return out

    def create_project(self, project: str, context: str | None = None) -> dict[str, Any]:
        d = self.project_dir(project)
        if d.exists():
            raise Invalid(f"project '{project}' exists")
        (d / "parts").mkdir(parents=True)
        (d / "ideas").mkdir()
        tpl = self.s.templates_dir / "context.md"
        text = context if context is not None else (tpl.read_text() if tpl.exists() else f"# {project}\n")
        (d / "context.md").write_text(text)
        return self.get_project(project)

    def get_project(self, project: str) -> dict[str, Any]:
        d = self.project_dir(project)
        if not d.is_dir():
            raise NotFound(f"project '{project}'")
        ctx = d / "context.md"
        return {"slug": project, "context": ctx.read_text() if ctx.exists() else "",
                "parts": self.list_parts(project), "ideas": self.list_ideas(project)}

    def write_context(self, project: str, text: str) -> None:
        d = self.project_dir(project)
        if not d.is_dir():
            raise NotFound(f"project '{project}'")
        (d / "context.md").write_text(text)

    def read_context(self, project: str) -> str:
        f = self.project_dir(project) / "context.md"
        return f.read_text() if f.exists() else ""

    # ---------- parts ----------
    def part_dir(self, project: str, part: str) -> Path:
        return self.project_dir(project) / "parts" / check_slug(part)

    def list_parts(self, project: str) -> list[dict[str, Any]]:
        d = self.project_dir(project) / "parts"
        if not d.exists():
            return []
        return [self.read_meta(project, p.name) for p in sorted(d.iterdir())
                if p.is_dir() and (p / "part.yaml").exists()]

    def create_part(self, project: str, part: str, **meta: Any) -> dict[str, Any]:
        if not self.project_dir(project).is_dir():
            raise NotFound(f"project '{project}'")
        d = self.part_dir(project, part)
        if d.exists():
            raise Invalid(f"part '{part}' exists in '{project}'")
        (d / "refs").mkdir(parents=True)
        (d / "out").mkdir()
        base = {
            "name": part, "project": project, "title": meta.pop("title", part),
            "status": meta.pop("status", "greenlit"),
            "filament": meta.pop("filament", None), "copies": int(meta.pop("copies", 1) or 1),
            "orientation": meta.pop("orientation", None),
            "source_idea": meta.pop("source_idea", None),
            "cost_usd": 0.0, "iterations": 0, "created": now(), "updated": now(),
        }
        base.update(meta)
        self._write_yaml(d / "part.yaml", base)
        spec_tpl = self.s.templates_dir / "SPEC.md"
        (d / "SPEC.md").write_text(spec_tpl.read_text() if spec_tpl.exists() else "# Spec\n")
        return self.read_meta(project, part)

    def read_meta(self, project: str, part: str) -> dict[str, Any]:
        f = self.part_dir(project, part) / "part.yaml"
        if not f.exists():
            raise NotFound(f"part '{project}/{part}'")
        meta = yaml.safe_load(f.read_text()) or {}
        meta.setdefault("name", part)
        meta.setdefault("project", project)
        meta.setdefault("status", "greenlit")
        return meta

    def update_meta(self, project: str, part: str, **changes: Any) -> dict[str, Any]:
        meta = self.read_meta(project, part)
        if "status" in changes and changes["status"] not in STATUSES:
            raise Invalid(f"unknown status {changes['status']}")
        if "filament" in changes and changes["filament"]:
            self.require_filament(changes["filament"])
        meta.update(changes)
        meta["updated"] = now()
        self._write_yaml(self.part_dir(project, part) / "part.yaml", meta)
        return meta

    def add_cost(self, project: str, part: str, usd: float) -> None:
        meta = self.read_meta(project, part)
        self.update_meta(project, part, cost_usd=round(float(meta.get("cost_usd") or 0) + usd, 6))

    def get_part(self, project: str, part: str) -> dict[str, Any]:
        d = self.part_dir(project, part)
        meta = self.read_meta(project, part)
        script = d / "part.py"
        report = d / "out" / "report.json"
        return {
            "meta": meta,
            "spec": self.read_spec(project, part),
            "has_script": script.exists(),
            "refs": self.list_refs(project, part),
            "history": self.read_history(project, part),
            "report": json.loads(report.read_text()) if report.exists() else None,
        }

    def read_spec(self, project: str, part: str) -> str:
        f = self.part_dir(project, part) / "SPEC.md"
        return f.read_text() if f.exists() else ""

    def write_spec(self, project: str, part: str, text: str) -> None:
        (self.part_dir(project, part) / "SPEC.md").write_text(text)

    def read_script(self, project: str, part: str) -> str:
        f = self.part_dir(project, part) / "part.py"
        return f.read_text() if f.exists() else ""

    def write_script(self, project: str, part: str, code: str) -> None:
        (self.part_dir(project, part) / "part.py").write_text(code)

    def list_refs(self, project: str, part: str) -> list[str]:
        d = self.part_dir(project, part) / "refs"
        return sorted(p.name for p in d.iterdir() if p.is_file()) if d.exists() else []

    def ref_images(self, project: str, part: str) -> list[Path]:
        d = self.part_dir(project, part) / "refs"
        if not d.exists():
            return []
        return sorted(p for p in d.iterdir() if p.suffix.lower() in IMAGE_EXTS)

    def save_ref(self, project: str, part: str, filename: str, data: bytes) -> str:
        name = Path(filename).name
        if Path(name).suffix.lower() not in REF_EXTS:
            raise Invalid(f"file type not allowed: {name}")
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
        refs = self.part_dir(project, part) / "refs"
        refs.mkdir(exist_ok=True)  # parts made by hand or by older versions may not have one
        (refs / name).write_bytes(data)
        return name

    def append_history(self, project: str, part: str, entry: dict[str, Any]) -> None:
        with open(self.part_dir(project, part) / "history.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")

    def read_history(self, project: str, part: str) -> list[dict[str, Any]]:
        f = self.part_dir(project, part) / "history.jsonl"
        if not f.exists():
            return []
        return [json.loads(line) for line in f.read_text().splitlines() if line.strip()]

    # ---------- ideas ----------
    def ideas_dir(self, project: str) -> Path:
        d = self.project_dir(project) / "ideas"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_ideas(self, project: str) -> list[dict[str, Any]]:
        d = self.project_dir(project) / "ideas"
        if not d.exists():
            return []
        ideas = [self._read_yaml(f) for f in sorted(d.glob("*.yaml"))]
        own = sorted((i for i in ideas if i.get("source") == "manual"), key=lambda i: i.get("created", ""),
                     reverse=True)  # my own notes first, newest first
        generated = sorted((i for i in ideas if i.get("source") != "manual"),
                           key=lambda i: (-(i.get("score") or 0), i.get("id", "")))
        return own + generated

    def read_idea(self, project: str, idea_id: str) -> dict[str, Any]:
        f = self.ideas_dir(project) / f"{check_slug(idea_id)}.yaml"
        if not f.exists():
            raise NotFound(f"idea '{idea_id}'")
        return self._read_yaml(f)

    def write_idea(self, project: str, idea: dict[str, Any]) -> None:
        self._write_yaml(self.ideas_dir(project) / f"{check_slug(idea['id'])}.yaml", idea)

    # ---------- filaments / printer ----------
    def filaments(self) -> list[dict[str, str]]:
        """Parse print/filaments.md. Each list item `- NAME  notes...` is one filament.

        NAME is the first token and must be a valid folder name, e.g. `PETG-grey`.
        """
        f = self.s.filaments_file
        if not f.exists():
            return []
        out = []
        for line in f.read_text().splitlines():
            m = re.match(r"^\s*[-*]\s+([A-Za-z0-9][A-Za-z0-9_-]*)\s*(.*)$", line)
            if m:
                out.append({"name": m.group(1), "notes": m.group(2).strip(" -—:")})
        return out

    def require_filament(self, name: str) -> str:
        if name not in {f["name"] for f in self.filaments()}:
            raise Invalid(f"filament '{name}' is not listed in print/filaments.md")
        return name

    def printer(self) -> dict[str, Any]:
        f = self.s.printer_file
        data = yaml.safe_load(f.read_text()) if f.exists() else {}
        data = data or {}
        data.setdefault("name", "Bambu Lab P1S")
        data.setdefault("build_volume_mm", [256, 256, 256])
        data.setdefault("nozzle_mm", 0.4)
        data.setdefault("overhang_max_deg", 45)
        data.setdefault("min_wall_mm", 1.2)
        return data

    # ---------- helpers ----------
    @staticmethod
    def _read_yaml(path: Path) -> dict[str, Any]:
        return yaml.safe_load(path.read_text()) or {}

    @staticmethod
    def _write_yaml(path: Path, data: dict[str, Any]) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        tmp.replace(path)

    def safe_path(self, rel: str) -> Path:
        """Resolve a path under projects/ or print/ for file serving; refuse anything else."""
        p = (self.s.root / rel).resolve()
        for base in (self.s.projects_dir.resolve(), self.s.print_dir.resolve()):
            if p == base or base in p.parents:
                if p.is_file():
                    return p
                raise NotFound(rel)
        raise Invalid("path outside projects/ and print/")

    def snapshot_iteration(self, project: str, part: str, n: int) -> Path:
        """Copy current part.py + renders into out/iter-<n>/ (gitignored) for timeline + rollback."""
        d = self.part_dir(project, part)
        snap = d / "out" / f"iter-{n:03d}"
        snap.mkdir(parents=True, exist_ok=True)
        if (d / "part.py").exists():
            shutil.copy2(d / "part.py", snap / "part.py")
        for f in (d / "out").glob("*"):
            if f.is_file() and (f.suffix == ".png" or f.name == "report.json"):
                shutil.copy2(f, snap / f.name)
        return snap
