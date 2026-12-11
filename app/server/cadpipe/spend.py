"""Local spend ledger (app/.state/spend.jsonl): one line per LLM/image call."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class SpendLog:
    def __init__(self, path: Path):
        self.path = path

    def record(self, *, role: str, model: str, cost: float, project: str | None = None,
               part: str | None = None, job: str | None = None, profile: str | None = None, key: str | None = None) -> None:
        entry = {"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "role": role,
                 "model": model, "cost": round(cost, 6), "project": project, "part": part, "job": job,
                 "profile": profile, "key": key}
        with open(self.path, "a") as f:
            f.write(json.dumps(entry) + "\n")

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    def month_summary(self, month: str | None = None) -> dict[str, Any]:
        month = month or datetime.now(timezone.utc).strftime("%Y-%m")
        rows = [e for e in self.entries() if e["t"].startswith(month)]
        by_role: dict[str, float] = {}
        by_model: dict[str, float] = {}
        by_key: dict[str, float] = {}
        by_profile: dict[str, float] = {}
        for e in rows:
            k = e.get("key") or "main"
            by_key[k] = round(by_key.get(k, 0) + e["cost"], 6)
            if e.get("profile"):
                by_profile[e["profile"]] = round(by_profile.get(e["profile"], 0) + e["cost"], 6)
            by_role[e["role"]] = round(by_role.get(e["role"], 0) + e["cost"], 6)
            by_model[e["model"]] = round(by_model.get(e["model"], 0) + e["cost"], 6)
        return {"month": month, "total_usd": round(sum(e["cost"] for e in rows), 4),
                "calls": len(rows), "by_role": by_role, "by_model": by_model, "by_key": by_key, "by_profile": by_profile}
