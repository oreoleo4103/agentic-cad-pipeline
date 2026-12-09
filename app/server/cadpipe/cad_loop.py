"""The CAD loop: Spec -> (Coder -> Runner -> Reviewer)* -> human review.

Orchestration is plain code. Models only do the work inside a step.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .agents import Agents
from .config import Settings
from .jobs import JobContext
from .openrouter import extract_code, extract_json, image_part
from .params import set_params
from .photos import Photos
from .repo import Repo, now
from .runner import run_part

TEMPLATE_MARKER = "<!-- template -->"


class CadLoop:
    def __init__(self, settings: Settings, repo: Repo, agents: Agents, photos: Photos):
        self.s, self.repo, self.agents, self.photos = settings, repo, agents, photos

    # ---------- job handlers ----------
    def run_job(self, ctx: JobContext) -> dict[str, Any]:
        """Job kind `cad`. params: instruction?, overrides?{role:{...}}, regenerate_spec?"""
        p, part = ctx.job.project, ctx.job.part
        params = ctx.job.params
        overrides = params.get("overrides") or {}
        instruction = (params.get("instruction") or "").strip()

        spec = self.repo.read_spec(p, part)
        if params.get("regenerate_spec") or not spec.strip() or TEMPLATE_MARKER in spec:
            self.repo.update_meta(p, part, status="spec")
            ctx.step("Spec: writing SPEC.md")
            spec = self._write_spec(ctx, p, part, instruction, overrides.get("spec"))
            instruction = ""  # already folded into the spec

        self.repo.update_meta(p, part, status="modeling")
        max_iter = int(self.agents.models.role("coder", overrides.get("coder")).get("max_iterations", 4))
        feedback = ""
        verdict: dict[str, Any] = {}
        for i in range(1, max_iter + 1):
            ctx.step(f"Coder: iteration {i}/{max_iter}")
            res, cfg = self.agents.chat(
                "coder", self._coder_input(p, part, spec, instruction, feedback),
                override=overrides.get("coder"), ctx=ctx, project=p, part=part)
            self.repo.write_script(p, part, extract_code(res.text))
            iter_cost = res.cost
            models_used = {"coder": cfg["model"]}

            ctx.step(f"Runner: build, export, render ({i}/{max_iter})")
            report = run_part(self.repo.part_dir(p, part), self.repo.printer(), self.s.runner_timeout)
            n = self._next_iter(p, part)
            self.repo.snapshot_iteration(p, part, n)

            if not report.get("ok"):
                feedback = f"The script failed to run:\n{report.get('error')}\n{report.get('traceback', '')[-2000:]}"
                verdict = {"verdict": "error", "summary": report.get("error", "")}
                self._log_iter(p, part, n, models_used, verdict, iter_cost, instruction or feedback[:200], ctx)
                ctx.log(f"Iteration {n}: script error: {report.get('error')}")
                continue

            ctx.step(f"Reviewer: checking against SPEC ({i}/{max_iter})")
            rres, rcfg = self.agents.chat(
                "reviewer", self._reviewer_input(p, part, spec, report, instruction),
                override=overrides.get("reviewer"), json_mode=True, ctx=ctx, project=p, part=part)
            iter_cost += rres.cost
            models_used["reviewer"] = rcfg["model"]
            try:
                verdict = extract_json(rres.text)
            except Exception:  # noqa: BLE001
                verdict = {"verdict": "fail", "summary": "reviewer reply was not JSON", "raw": rres.text[:2000]}
            self._log_iter(p, part, n, models_used, verdict, iter_cost, instruction, ctx)
            if str(verdict.get("verdict", "")).lower() == "pass":
                break
            issues = verdict.get("issues") or [verdict.get("summary", "")]
            feedback = "Reviewer found these problems, fix them:\n" + "\n".join(f"- {x}" for x in issues)

        # ready = reviewer passed, waiting for LK's approval; review = needs LK's attention
        passed = str(verdict.get("verdict", "")).lower() == "pass"
        self.repo.update_meta(p, part, status="ready" if passed else "review")
        return {"verdict": verdict.get("verdict"), "summary": verdict.get("summary"),
                "iterations": self.repo.read_meta(p, part).get("iterations")}

    def rebuild_job(self, ctx: JobContext) -> dict[str, Any]:
        """Job kind `rebuild`: apply parameter edits (or a rollback) and re-run the runner. No LLM."""
        p, part = ctx.job.project, ctx.job.part
        params = ctx.job.params
        if params.get("rollback_to"):
            n = int(params["rollback_to"])
            snap = self.repo.part_dir(p, part) / "out" / f"iter-{n:03d}" / "part.py"
            if not snap.exists():
                raise FileNotFoundError(f"no snapshot for iteration {n}")
            self.repo.write_script(p, part, snap.read_text())
            note = f"rollback to iteration {n}"
        else:
            changes = params.get("changes") or {}
            self.repo.write_script(p, part, set_params(self.repo.read_script(p, part), changes))
            note = "parameter edit: " + ", ".join(f"{k}={v}" for k, v in changes.items())
        ctx.step("Runner: build, export, render")
        report = run_part(self.repo.part_dir(p, part), self.repo.printer(), self.s.runner_timeout)
        n = self._next_iter(p, part)
        self.repo.snapshot_iteration(p, part, n)
        verdict = {"verdict": "manual" if report.get("ok") else "error",
                   "summary": note if report.get("ok") else report.get("error")}
        self._log_iter(p, part, n, {}, verdict, 0.0, note, ctx)
        self.repo.update_meta(p, part, status="review")
        return {"ok": report.get("ok"), "iteration": n}

    # ---------- steps ----------
    def _write_spec(self, ctx, p, part, instruction, override) -> str:
        meta = self.repo.read_meta(p, part)
        idea = None
        if meta.get("source_idea"):
            try:
                idea = self.repo.read_idea(p, meta["source_idea"])
            except Exception:  # noqa: BLE001
                idea = None
        text = (
            f"# Project context\n{self.repo.read_context(p)}\n\n"
            + (f"{photos}\n\n" if (photos := self.photos.context_text(p)) else "")
            + f"# Part\nname: {part}\ntitle: {meta.get('title')}\n"
            f"filament: {meta.get('filament')}\norientation: {meta.get('orientation')}\ncopies: {meta.get('copies')}\n\n"
            f"# Idea\n{json.dumps(idea, indent=1) if idea else '(none)'}\n\n"
            f"# Current SPEC.md (draft, may be a template)\n{self.repo.read_spec(p, part)}\n\n"
            f"# Available filaments\n{self._filaments_text()}\n\n"
            f"# Printer\n{json.dumps(self.repo.printer())}\n\n"
            f"# Instruction from LK\n{instruction or '(none)'}\n\n"
            f"# Reference files\n{', '.join(self.repo.list_refs(p, part)) or '(none)'}"
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": text}]
        # photos named as IMG-n anywhere relevant always go in; the rest of the budget is the newest ones
        named = self.photos.referenced(p, self.repo.read_context(p), json.dumps(idea) if idea else "",
                                       instruction, self.repo.read_spec(p, part), meta.get("title"))
        project_photos = self.photos.content_parts(p, prefer=named)
        if project_photos:
            content += [{"type": "text", "text": "# Project photos (each label + description, then the photo)"}]
            content += project_photos
        refs = self.repo.ref_images(p, part)[:6]
        if refs:
            content += [{"type": "text", "text": "# Part reference images: " + ", ".join(f.name for f in refs)}]
            content += [image_part(f) for f in refs]
        res, _ = self.agents.chat("spec", content, override=override, ctx=ctx, project=p, part=part)
        spec_md = self._strip_fence(res.text)
        meta_json = self._trailing_json(spec_md)
        if meta_json:
            spec_md = spec_md[: spec_md.rfind("```json")].rstrip() + "\n"
            updates = {}
            fil = meta_json.get("filament")
            if fil and fil in {f["name"] for f in self.repo.filaments()}:
                updates["filament"] = fil
            elif fil:
                ctx.log(f"Spec proposed filament '{fil}', which is not in filaments.md; ignored")
            if meta_json.get("orientation"):
                updates["orientation"] = str(meta_json["orientation"])
            if meta_json.get("copies"):
                updates["copies"] = int(meta_json["copies"])
            if updates:
                self.repo.update_meta(p, part, **updates)
        self.repo.write_spec(p, part, spec_md)
        return spec_md

    def _coder_input(self, p, part, spec, instruction, feedback) -> str:
        current = self.repo.read_script(p, part)
        named = self.photos.referenced(p, spec, instruction)
        photos = self.photos.context_text(p, only=named) if named else ""
        return (
            f"# SPEC.md\n{spec}\n\n"
            + (f"{photos}\n(You can't see these photos; the descriptions say what they show.)\n\n" if photos else "")
            + f"# Printer\n{json.dumps(self.repo.printer())}\n\n"
            f"# Current part.py\n" + (f"```python\n{current}\n```" if current else "(none yet, write it from scratch)") + "\n\n"
            f"# Change request from LK\n{instruction or '(none)'}\n\n"
            f"# Feedback from the last run\n{feedback or '(none)'}\n\n"
            "Return the complete new part.py in one ```python block."
        )

    def _reviewer_input(self, p, part, spec, report, instruction) -> list[dict[str, Any]]:
        out = self.repo.part_dir(p, part) / "out"
        slim = {k: v for k, v in report.items() if k not in ("traceback", "stdout")}
        text = (
            f"# SPEC.md\n{spec}\n\n# Change request from LK\n{instruction or '(none)'}\n\n"
            f"# Measurements and printability report\n```json\n{json.dumps(slim, indent=1)}\n```\n\n"
            f"# part.py\n```python\n{self.repo.read_script(p, part)}\n```\n\n"
            "Renders follow (iso, front, top, right). Reply with JSON only."
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": text}]
        content += [image_part(out / r) for r in report.get("renders", []) if (out / r).exists()]
        named = self.photos.referenced(p, spec, instruction)
        if named:
            content.append({"type": "text", "text": (
                "# Project photos referenced in the spec\nThe real environment, for fit and look only: don't take "
                "measurements from them. Each label + description comes right before its photo.")})
            content += self.photos.content_parts(p, limit=4, prefer=named, only=named)
        return content

    # ---------- helpers ----------
    def _filaments_text(self) -> str:
        f = self.repo.filaments()
        return "\n".join(f"- {x['name']} {x['notes']}" for x in f) or "(none listed)"

    def _next_iter(self, p, part) -> int:
        return int(self.repo.read_meta(p, part).get("iterations") or 0) + 1

    def _log_iter(self, p, part, n, models, verdict, cost, note, ctx) -> None:
        self.repo.append_history(p, part, {
            "iteration": n, "t": now(), "job": ctx.job.id, "models": models,
            "verdict": verdict.get("verdict"), "summary": verdict.get("summary"),
            "issues": verdict.get("issues", []), "checks": verdict.get("checks", []),
            "cost_usd": round(cost, 6), "note": note,
        })
        meta = self.repo.read_meta(p, part)
        self.repo.update_meta(p, part, iterations=n,
                              cost_usd=round(float(meta.get("cost_usd") or 0) + cost, 6))

    @staticmethod
    def _strip_fence(text: str) -> str:
        m = re.match(r"^\s*```(?:markdown|md)?\s*\n(.*)\n```\s*$", text, re.S)
        return (m.group(1) if m else text).strip() + "\n"

    @staticmethod
    def _trailing_json(text: str) -> dict[str, Any] | None:
        m = re.search(r"```json\s*(\{.*?\})\s*```\s*$", text, re.S)
        if not m:
            return None
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return None
