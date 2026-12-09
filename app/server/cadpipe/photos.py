"""Project photos: images with a caption, bound together by a stable label (IMG-1, IMG-2, ...).

    projects/<project>/photos/photos.yaml   index: label, file, caption, original name, time
    projects/<project>/photos/img-001.jpg   downscaled, EXIF-rotated JPEG

Labels are never reused, so "IMG-3" in context.md or a caption always means the same photo. Agents get
each photo as a labelled caption immediately followed by the image, plus a text list of all photos.
"""
from __future__ import annotations

import io
import re
import threading
from pathlib import Path
from typing import Any

import yaml
from PIL import Image, ImageOps, UnidentifiedImageError

from .openrouter import image_part
from .repo import Invalid, NotFound, Repo, now

MAX_UPLOAD_BYTES = 30 * 1024 * 1024
MAX_SIDE = 1600          # px, long side after downscaling
JPEG_QUALITY = 85
MAX_CAPTION = 2000
AGENT_IMAGE_LIMIT = 8    # images attached per agent call; all captions are always listed
LABEL_RE = re.compile(r"\bIMG-(\d+)\b", re.IGNORECASE)


class Photos:
    def __init__(self, repo: Repo):
        self.repo = repo
        self._lock = threading.Lock()

    # ---------- storage ----------
    def dir(self, project: str) -> Path:
        d = self.repo.project_dir(project)
        if not d.is_dir():
            raise NotFound(f"project '{project}'")
        return d / "photos"

    def _index_file(self, project: str) -> Path:
        return self.dir(project) / "photos.yaml"

    def _load(self, project: str) -> dict[str, Any]:
        f = self._index_file(project)
        data = yaml.safe_load(f.read_text()) if f.exists() else None
        return data or {"next": 1, "photos": []}

    def _save(self, project: str, data: dict[str, Any]) -> None:
        f = self._index_file(project)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        tmp.replace(f)

    def _public(self, project: str, rec: dict[str, Any]) -> dict[str, Any]:
        return {**rec, "url": f"/files/projects/{project}/photos/{rec['file']}"}

    # ---------- API ----------
    def list(self, project: str) -> list[dict[str, Any]]:
        return [self._public(project, r) for r in self._load(project)["photos"]]

    def add(self, project: str, filename: str, data: bytes, caption: str = "") -> dict[str, Any]:
        if not data:
            raise Invalid("empty upload")
        if len(data) > MAX_UPLOAD_BYTES:
            raise Invalid(f"image too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)")
        jpeg = self._normalize(data, filename)
        with self._lock:
            idx = self._load(project)
            n = int(idx.get("next", 1))
            rec = {"id": f"IMG-{n}", "file": f"img-{n:03d}.jpg", "caption": _clean(caption),
                   "original_name": Path(filename or "upload").name, "added": now()}
            d = self.dir(project)
            d.mkdir(parents=True, exist_ok=True)
            (d / rec["file"]).write_bytes(jpeg)
            idx["next"] = n + 1
            idx["photos"].append(rec)
            self._save(project, idx)
        return self._public(project, rec)

    def update(self, project: str, photo_id: str, caption: str) -> dict[str, Any]:
        with self._lock:
            idx = self._load(project)
            rec = self._find(idx, photo_id)
            rec["caption"] = _clean(caption)
            self._save(project, idx)
        return self._public(project, rec)

    def delete(self, project: str, photo_id: str) -> None:
        with self._lock:
            idx = self._load(project)
            rec = self._find(idx, photo_id)
            idx["photos"].remove(rec)
            (self.dir(project) / rec["file"]).unlink(missing_ok=True)
            self._save(project, idx)

    # ---------- for agents ----------
    def referenced(self, project: str, *texts: str | None) -> list[str]:
        """Labels of existing photos mentioned as IMG-n in any of the texts, in label order."""
        wanted = {int(m) for t in texts if t for m in LABEL_RE.findall(t)}
        return [r["id"] for r in self._load(project)["photos"] if int(r["id"].split("-")[1]) in wanted]

    def context_text(self, project: str, only: list[str] | None = None) -> str:
        """Text section listing every photo (or only the given labels) with its caption."""
        photos = self._load(project)["photos"]
        if only is not None:
            photos = [r for r in photos if r["id"] in only]
        if not photos:
            return ""
        lines = [f"- {r['id']}: {r['caption'] or '(no description)'}" for r in photos]
        head = ("# Project photos\nPhotos LK uploaded for this project. Each has a label; when LK or the context "
                "mentions IMG-n, it means that photo.\n") if only is None else \
            "# Project photos referenced in the spec\n"
        return head + "\n".join(lines)

    def content_parts(self, project: str, limit: int = AGENT_IMAGE_LIMIT, prefer: list[str] | None = None,
                      only: list[str] | None = None) -> list[dict[str, Any]]:
        """Multimodal parts: for each photo a label + caption text part immediately followed by the image, so
        caption and image stay bound. Photos in `prefer` (e.g. referenced as IMG-n) always go in first; the rest
        of the `limit` is filled with the newest. `only` restricts to those labels. Output in label order."""
        photos = self._load(project)["photos"]
        if only is not None:
            photos = [r for r in photos if r["id"] in only]
        prefer = prefer or []
        chosen = [r for r in photos if r["id"] in prefer][:limit] if limit > 0 else []
        for r in reversed(photos):
            if len(chosen) >= limit:
                break
            if r not in chosen:
                chosen.append(r)
        photos = sorted(chosen, key=lambda r: int(r["id"].split("-")[1]))
        d = self.dir(project) if photos else None
        out: list[dict[str, Any]] = []
        for r in photos:
            f = d / r["file"]
            if not f.exists():
                continue
            out.append({"type": "text", "text": f"{r['id']}: {r['caption'] or '(no description)'}"})
            out.append(image_part(f))
        return out

    # ---------- helpers ----------
    @staticmethod
    def _find(idx: dict[str, Any], photo_id: str) -> dict[str, Any]:
        for r in idx["photos"]:
            if r["id"].lower() == photo_id.lower():
                return r
        raise NotFound(f"photo '{photo_id}'")

    @staticmethod
    def _normalize(data: bytes, filename: str) -> bytes:
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
        except (UnidentifiedImageError, OSError) as e:
            hint = " (HEIC: set the camera to 'Most compatible' or upload from the browser's photo picker)" \
                if Path(filename or "").suffix.lower() in (".heic", ".heif") else ""
            raise Invalid(f"not a supported image{hint}") from e
        im = ImageOps.exif_transpose(im)  # phone photos: apply orientation, then drop EXIF (incl. GPS)
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.convert("RGBA").split()[-1])
            im = bg
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=JPEG_QUALITY, optimize=True)
        return buf.getvalue()


def _clean(caption: str | None) -> str:
    text = (caption or "").strip()
    if len(text) > MAX_CAPTION:
        raise Invalid(f"description too long (max {MAX_CAPTION} characters)")
    return text
