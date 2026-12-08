"""Small git helper: commit tracked sources of a part on approve."""
from __future__ import annotations

import subprocess
from pathlib import Path


def commit(root: Path, paths: list[Path], message: str) -> str | None:
    """Stage the given paths and commit. Returns the short SHA, or None if nothing changed / no repo."""
    if not (root / ".git").exists():
        return None
    rel = [str(p.relative_to(root)) for p in paths if p.exists()]
    if not rel:
        return None
    subprocess.run(["git", "add", "--", *rel], cwd=root, check=True, capture_output=True)
    staged = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=root)
    if staged.returncode == 0:
        return None
    subprocess.run(["git", "commit", "-m", message], cwd=root, check=True, capture_output=True)
    out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, check=True,
                         capture_output=True, text=True)
    return out.stdout.strip()
