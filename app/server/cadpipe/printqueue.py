"""Print queue = files in the output folder: <print_out>/<filament>/<project>/<part>[__xN].stl.

The output folder is synced to other devices (Nextcloud) and is one-way: the pipeline only writes into it,
the user deletes files there after printing. The queue is whatever STLs are currently in the folder.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .config import Settings
from .repo import Invalid, NotFound, Repo


class PrintQueue:
    def __init__(self, settings: Settings, repo: Repo):
        self.s, self.repo = settings, repo

    @property
    def base(self) -> Path:
        return self.s.print_out

    @staticmethod
    def filename(part: str, copies: int) -> str:
        return f"{part}__x{copies}.stl" if copies and copies > 1 else f"{part}.stl"

    def approve(self, project: str, part: str) -> dict[str, Any]:
        """Write the current STL into the output folder and mark the part queued."""
        meta = self.repo.read_meta(project, part)
        filament = meta.get("filament")
        if not filament:
            raise Invalid("set a filament on the part before approving")
        self.repo.require_filament(filament)
        stl = self.repo.part_dir(project, part) / "out" / "part.stl"
        if not stl.exists():
            raise NotFound("no STL yet: run the CAD loop or a rebuild first")
        self._remove_existing(project, part)
        dest_dir = self.base / filament / project
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / self.filename(part, int(meta.get("copies") or 1))
        # copyfile, not copy2: new files get the process umask (group-writable for the synced folder)
        tmp = dest.with_name("." + dest.name + ".tmp")
        shutil.copyfile(stl, tmp)
        tmp.replace(dest)
        self.repo.update_meta(project, part, status="queued")
        return {"path": str(dest.relative_to(self.base))}

    def mark_printed(self, project: str, part: str) -> dict[str, Any]:
        """Status only. The file stays where it is; the user deletes it from the synced folder."""
        self.repo.read_meta(project, part)
        self.repo.update_meta(project, part, status="printed")
        return {"ok": True}

    def unqueue(self, project: str, part: str) -> None:
        self._remove_existing(project, part)
        self.repo.update_meta(project, part, status="review")

    def list(self, group_by: str = "filament") -> dict[str, Any]:
        if group_by not in ("filament", "project"):
            raise Invalid("group_by must be filament or project")
        groups: dict[str, list[dict[str, Any]]] = {}
        for it in self._scan():
            groups.setdefault(it[group_by], []).append(it)
        return {"group_by": group_by, "groups": [{"key": k, "items": v} for k, v in sorted(groups.items())],
                "filaments": self.repo.filaments()}

    def file(self, rel: str) -> Path:
        """Resolve a path inside the output folder for download; refuse anything else."""
        base = self.base.resolve()
        p = (base / rel).resolve()
        if base not in p.parents:
            raise Invalid("path outside the print output folder")
        if not p.is_file() or p.suffix.lower() != ".stl":
            raise NotFound(rel)
        return p

    # ---------- helpers ----------
    def _scan(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.base.exists():
            return out
        for f in sorted(self.base.glob("*/*/*.stl")):
            if f.name.startswith("."):
                continue
            filament, project = f.parent.parent.name, f.parent.name
            part, _, cnt = f.stem.partition("__x")
            try:
                size = f.stat().st_size
            except FileNotFoundError:  # deleted from another device mid-scan
                continue
            out.append({"filament": filament, "project": project, "part": part,
                        "copies": int(cnt) if cnt.isdigit() else 1,
                        "path": str(f.relative_to(self.base)), "size_bytes": size})
        return out

    def _find(self, project: str, part: str) -> Path | None:
        for f in self.base.glob(f"*/{project}/*.stl"):
            if f.stem.partition("__x")[0] == part:
                return f
        return None

    def _remove_existing(self, project: str, part: str) -> None:
        f = self._find(project, part)
        if f:
            f.unlink(missing_ok=True)
            self._prune(f.parent)

    def _prune(self, d: Path) -> None:
        base = self.base.resolve()
        for _ in range(2):
            try:
                if d.resolve() != base and base in d.resolve().parents and not any(d.iterdir()):
                    d.rmdir()
            except OSError:  # not empty / gone / not ours to remove
                return
            d = d.parent
