"""Single-worker job queue. One job runs at a time (renders are CPU-bound on the server).

Jobs are persisted to app/.state/jobs.json so the UI can show history after a restart.
Jobs that were running when the server stopped are marked failed on startup.
"""
from __future__ import annotations

import json
import queue
import threading
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from .repo import now


class Cancelled(Exception):
    pass


@dataclass
class Job:
    id: str
    kind: str                      # cad | rebuild | ideas
    project: str
    part: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    status: str = "queued"         # queued | running | done | failed | cancelled
    step: str = ""                 # human-readable current step
    log: list[dict[str, str]] = field(default_factory=list)
    cost_usd: float = 0.0
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    created: str = field(default_factory=now)
    started: str | None = None
    finished: str | None = None
    cancel_requested: bool = False


class JobContext:
    """Handed to job functions: logging, step updates, cost tracking, cancellation checks."""

    def __init__(self, manager: "JobManager", job: Job):
        self.m, self.job = manager, job

    def log(self, msg: str) -> None:
        self.job.log.append({"t": now(), "msg": msg})
        self.m._persist()

    def step(self, name: str) -> None:
        self.check_cancel()
        self.job.step = name
        self.log(name)

    def add_cost(self, usd: float) -> None:
        self.job.cost_usd = round(self.job.cost_usd + usd, 6)
        self.m._persist()

    def check_cancel(self) -> None:
        if self.job.cancel_requested:
            raise Cancelled()


class JobManager:
    def __init__(self, state_file: Path, handlers: dict[str, Callable[[JobContext], dict[str, Any]]]):
        self.state_file = state_file
        self.handlers = handlers
        self.jobs: dict[str, Job] = {}
        self.q: queue.Queue[str] = queue.Queue()
        self.lock = threading.Lock()
        self._load()
        self.thread = threading.Thread(target=self._worker, daemon=True, name="cadpipe-worker")
        self.thread.start()

    def _load(self) -> None:
        if not self.state_file.exists():
            return
        for d in json.loads(self.state_file.read_text()):
            job = Job(**d)
            if job.status in ("queued", "running"):
                job.status, job.error = "failed", "server restarted while job was pending"
            self.jobs[job.id] = job

    def _persist(self) -> None:
        with self.lock:
            jobs = sorted(self.jobs.values(), key=lambda j: j.created)[-500:]
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps([asdict(j) for j in jobs], indent=1))
            tmp.replace(self.state_file)

    def submit(self, kind: str, project: str, part: str | None = None, **params: Any) -> Job:
        if kind not in self.handlers:
            raise ValueError(f"unknown job kind {kind}")
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, project=project, part=part, params=params)
        self.jobs[job.id] = job
        self._persist()
        self.q.put(job.id)
        return job

    def cancel(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status == "queued":
            job.status, job.finished = "cancelled", now()
        elif job.status == "running":
            job.cancel_requested = True
        self._persist()
        return job

    def list(self, project: str | None = None, part: str | None = None) -> list[Job]:
        jobs = [j for j in self.jobs.values()
                if (project is None or j.project == project) and (part is None or j.part == part)]
        return sorted(jobs, key=lambda j: j.created, reverse=True)

    def active_for(self, project: str, part: str | None) -> Job | None:
        for j in self.jobs.values():
            if j.project == project and j.part == part and j.status in ("queued", "running"):
                return j
        return None

    def wait_idle(self, timeout: float = 60) -> None:
        """Test helper: block until the queue is drained."""
        import time
        end = time.time() + timeout
        while time.time() < end:
            if self.q.empty() and not any(j.status in ("queued", "running") for j in self.jobs.values()):
                return
            time.sleep(0.05)
        raise TimeoutError("jobs still running")

    def _worker(self) -> None:
        while True:
            job_id = self.q.get()
            job = self.jobs.get(job_id)
            if job is None or job.status != "queued":
                continue
            job.status, job.started = "running", now()
            self._persist()
            ctx = JobContext(self, job)
            try:
                job.result = self.handlers[job.kind](ctx) or {}
                job.status = "done"
            except Cancelled:
                job.status = "cancelled"
            except Exception as e:  # noqa: BLE001
                job.status, job.error = "failed", f"{type(e).__name__}: {e}"
                job.log.append({"t": now(), "msg": traceback.format_exc()[-3000:]})
            job.finished, job.step = now(), ""
            self._persist()
