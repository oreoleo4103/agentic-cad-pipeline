"""Print queue = folders. print/queue/<filament>/<project>/<part>[__xN].stl, printed -> print/done/."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .config import Settings
from .repo import Invalid, NotFound, Repo


class PrintQueue:
    def __init__(self, settings: Settings, repo: Repo):
        self.s, self.repo = settings, repo

    @staticmethod
    def filename(part: str, copies: int) -> str:
        return f"{part}__x{copies}.stl" if copies and copies > 1 else f"{part}.stl"

    def approve(self, project: str, part: str) -> dict[str, Any]:
        """Export the current STL into the queue and mark the part queued."""
        meta = self.repo.read_meta(project, part)
        filament = meta.get("filament")
        if not filament:
            raise Invalid("set a filament on the part before approving")
        self.repo.require_filament(filament)
        stl = self.repo.part_dir(project, part) / "out" / "part.stl"
        if not stl.exists():
            raise NotFound("no STL yet: run the CAD loop or a rebuild first")
        self._remove_existing(project, part)
        dest_dir = self.s.queue_dir / filament / project
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / self.filename(part, int(meta.get("copies") or 1))
        shutil.copy2(stl, dest)
        self.repo.update_meta(project, part, status="queued")
        return {"path": str(dest.relative_to(self.s.root))}

    def mark_printed(self, project: str, part: str) -> dict[str, Any]:
        src = self._find(self.s.queue_dir, project, part)
        if not src:
            raise NotFound(f"{project}/{part} is not in the queue")
        dest = self.s.done_dir / src.relative_to(self.s.queue_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), dest)
        self._prune(src.parent)
        self.repo.update_meta(project, part, status="printed")
        return {"path": str(dest.relative_to(self.s.root))}

    def unqueue(self, project: str, part: str) -> None:
        self._remove_existing(project, part)
        self.repo.update_meta(project, part, status="review")

    def list(self, group_by: str = "filament", include_done: bool = False) -> dict[str, Any]:
        items = self._scan(self.s.queue_dir, "queued")
        if include_done:
            items += self._scan(self.s.done_dir, "printed")
        if group_by not in ("filament", "project"):
            raise Invalid("group_by must be filament or project")
        groups: dict[str, list[dict[str, Any]]] = {}
        for it in items:
            groups.setdefault(it[group_by], []).append(it)
        return {"group_by": group_by, "groups": [{"key": k, "items": v} for k, v in sorted(groups.items())],
                "filaments": self.repo.filaments()}

    # ---------- helpers ----------
    def _scan(self, base: Path, state: str) -> list[dict[str, Any]]:
        out = []
        if not base.exists():
            return out
        for f in sorted(base.glob("*/*/*.stl")):
            filament, project = f.parent.parent.name, f.parent.name
            stem = f.stem
            part, _, cnt = stem.partition("__x")
            out.append({"filament": filament, "project": project, "part": part,
                        "copies": int(cnt) if cnt.isdigit() else 1, "state": state,
                        "path": str(f.relative_to(self.s.root)), "size_bytes": f.stat().st_size})
        return out

    def _find(self, base: Path, project: str, part: str) -> Path | None:
        for f in base.glob(f"*/{project}/*.stl"):
            if f.stem.partition("__x")[0] == part:
                return f
        return None

    def _remove_existing(self, project: str, part: str) -> None:
        f = self._find(self.s.queue_dir, project, part)
        if f:
            f.unlink()
            self._prune(f.parent)

    def _prune(self, d: Path) -> None:
        for _ in range(2):
            if d.exists() and d not in (self.s.queue_dir, self.s.done_dir) and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
