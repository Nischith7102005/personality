"""Asynchronous job runner with persisted progress.

Every processing step (photo analysis, audio measurement, document extraction,
personality synthesis, avatar build) is a job row in SQLite. Progress is written
as it actually happens, failures keep their error text, and a failed job can be
retried. Jobs run one at a time by default so background ingestion cannot starve
the conversation loop on a 4 GB card.
"""

from __future__ import annotations

import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from . import config, db

Handler = Callable[["JobContext"], None]
_registry: dict[str, Handler] = {}
_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def register(kind: str) -> Callable[[Handler], Handler]:
    def decorator(handler: Handler) -> Handler:
        _registry[kind] = handler
        return handler

    return decorator


@dataclass
class JobContext:
    job_id: str
    person_id: str
    kind: str
    asset_id: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def progress(self, value: float, stage: str, detail: str = "") -> None:
        db.update("jobs", self.job_id, {
            "progress": max(0.0, min(1.0, float(value))),
            "stage": stage[:120],
            "detail": detail[:600],
        })

    def person(self) -> dict[str, Any]:
        found = db.row("SELECT * FROM persons WHERE id = ?", (self.person_id,))
        if not found:
            raise RuntimeError("Person was deleted while the job was running.")
        return dict(found)

    def asset(self) -> dict[str, Any]:
        if not self.asset_id:
            raise RuntimeError("Job has no asset.")
        found = db.row("SELECT * FROM assets WHERE id = ?", (self.asset_id,))
        if not found:
            raise RuntimeError("Asset was deleted while the job was running.")
        return dict(found)


def _ensure_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=max(1, config.MAX_CONCURRENT_JOBS), thread_name_prefix="persona-job"
        )
    return _executor


def create_job(person_id: str, kind: str, label: str, asset_id: str | None = None) -> dict[str, Any]:
    job_id = db.new_id("job")
    db.insert("jobs", {
        "id": job_id,
        "person_id": person_id,
        "asset_id": asset_id,
        "kind": kind,
        "label": label[:200],
        "status": "queued",
        "progress": 0.0,
        "stage": "queued",
        "created_at": db.now(),
    })
    return dict(db.row("SELECT * FROM jobs WHERE id = ?", (job_id,)))


def submit(person_id: str, kind: str, label: str, asset_id: str | None = None) -> dict[str, Any]:
    if kind not in _registry:
        raise ValueError(f"No handler registered for job kind '{kind}'")
    job = create_job(person_id, kind, label, asset_id)
    dispatch(job["id"])
    return job


def dispatch(job_id: str) -> None:
    _ensure_executor().submit(_execute, job_id)


def _execute(job_id: str) -> None:
    job = db.row("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job:
        return
    job = dict(job)
    handler = _registry.get(job["kind"])
    if handler is None:
        db.update("jobs", job_id, {
            "status": "error",
            "error": f"Unknown job kind: {job['kind']}",
            "finished_at": db.now(),
        })
        return
    db.update("jobs", job_id, {
        "status": "running",
        "started_at": db.now(),
        "attempts": int(job["attempts"] or 0) + 1,
        "stage": "starting",
        "error": None,
    })
    context = JobContext(
        job_id=job_id,
        person_id=job["person_id"],
        kind=job["kind"],
        asset_id=job["asset_id"],
    )
    started = time.time()
    try:
        handler(context)
        db.update("jobs", job_id, {
            "status": "done",
            "progress": 1.0,
            "stage": "complete",
            "finished_at": db.now(),
        })
        db.log_usage(job["person_id"], "job", job["kind"], {"jobId": job_id}, (time.time() - started) * 1000)
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI with its traceback tail
        trace = traceback.format_exc().strip().splitlines()[-1]
        db.update("jobs", job_id, {
            "status": "error",
            "error": f"{exc}"[:900] or trace,
            "stage": "failed",
            "finished_at": db.now(),
        })
        if job["asset_id"]:
            db.update("assets", job["asset_id"], {"status": "error"})


def retry(job_id: str) -> dict[str, Any] | None:
    job = db.row("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job:
        return None
    if job["status"] not in {"error", "queued"}:
        return dict(job)
    db.update("jobs", job_id, {
        "status": "queued",
        "progress": 0.0,
        "stage": "queued",
        "error": None,
    })
    dispatch(job_id)
    return dict(db.row("SELECT * FROM jobs WHERE id = ?", (job_id,)))


def resume_interrupted() -> int:
    """Jobs interrupted by a restart are marked retryable rather than left 'running'."""
    stuck = db.rows("SELECT id FROM jobs WHERE status = 'running'")
    for item in stuck:
        db.update("jobs", item["id"], {
            "status": "error",
            "stage": "interrupted",
            "error": "The server restarted while this job was running. Retry it to continue.",
        })
    return len(stuck)


def list_jobs(person_id: str, limit: int = 60) -> list[dict[str, Any]]:
    return [
        dict(item) for item in db.rows(
            "SELECT * FROM jobs WHERE person_id = ? ORDER BY created_at DESC LIMIT ?",
            (person_id, limit),
        )
    ]


def job_summary(person_id: str) -> dict[str, Any]:
    rows = db.rows(
        "SELECT status, COUNT(*) AS n FROM jobs WHERE person_id = ? GROUP BY status", (person_id,)
    )
    counts = {row["status"]: row["n"] for row in rows}
    active = db.row(
        "SELECT id, label, stage, progress FROM jobs WHERE person_id = ? AND status IN ('queued','running') "
        "ORDER BY created_at ASC LIMIT 1",
        (person_id,),
    )
    return {
        "counts": counts,
        "active": dict(active) if active else None,
        "pending": counts.get("queued", 0) + counts.get("running", 0),
        "failed": counts.get("error", 0),
    }
