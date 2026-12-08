"""Run part.py in a separate process with a timeout and return its report."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


def run_part(part_dir: Path, printer: dict[str, Any], timeout: int = 300) -> dict[str, Any]:
    if not (part_dir / "part.py").exists():
        return {"ok": False, "error": "part.py does not exist yet"}
    server_dir = Path(__file__).resolve().parents[1]
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "cadpipe.runner_child", str(part_dir), json.dumps(printer)],
            cwd=server_dir, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"timeout after {timeout}s (script too slow or stuck)"}
    report_file = part_dir / "out" / "report.json"
    if report_file.exists():
        report = json.loads(report_file.read_text())
    else:
        report = {"ok": False, "error": "runner crashed", "traceback": proc.stderr[-4000:]}
    if proc.stdout.strip():
        report["stdout"] = proc.stdout[-2000:]
    return report
