"""Sequential background job runner with persistent status, cancellation and resume.

Only ONE heavy job runs at a time (8 GB RAM laptop). Job state is stored in
SQLite so it survives restarts: anything still 'processing' when the app starts
is marked 'interrupted' and can be resumed; resumed jobs skip work that was
already checkpointed on disk.
"""
from __future__ import annotations

import queue
import threading
import traceback
from typing import Callable

from eduanimate_core.utils import new_id
from eduanimate_core.video import RenderCancelled

from .database import Job, SessionLocal, jdump, jload, log_activity, now

_HANDLERS: dict[str, Callable] = {}


def handler(kind: str):
    def deco(fn):
        _HANDLERS[kind] = fn
        return fn
    return deco


class JobContext:
    def __init__(self, job_id: str, project_id: str | None, params: dict, cancel_event: threading.Event):
        self.job_id, self.project_id, self.params = job_id, project_id, params
        self._cancel = cancel_event
        self._last = 0.0

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def progress(self, frac: float, message: str = "") -> None:
        frac = max(0.0, min(1.0, frac))
        if abs(frac - self._last) < 0.005 and not message:
            return
        self._last = frac
        with SessionLocal() as db:
            j = db.get(Job, self.job_id)
            if j:
                j.progress = round(frac, 4)
                if message:
                    j.message = message[:500]
                j.updated_at = now()
                db.commit()

    def log(self, line: str) -> None:
        with SessionLocal() as db:
            j = db.get(Job, self.job_id)
            if j:
                j.log = ((j.log or "") + line.rstrip() + "\n")[-20000:]
                db.commit()


class JobManager:
    def __init__(self):
        self.q: "queue.Queue[str]" = queue.Queue()
        self.cancel_events: dict[str, threading.Event] = {}
        self.current: str | None = None
        self.thread = threading.Thread(target=self._worker, daemon=True, name="eduanimate-worker")
        self.started = False

    def start(self):
        if not self.started:
            self.thread.start()
            self.started = True

    def recover_interrupted(self):
        with SessionLocal() as db:
            for j in db.query(Job).filter(Job.status.in_(["processing", "pending"])).all():
                j.status = "interrupted"
                j.message = "Interrupted (application was closed). Click Resume to continue from the last checkpoint."
                j.updated_at = now()
            db.commit()

    def submit(self, kind: str, project_id: str | None, params: dict, message: str = "Queued") -> str:
        if kind not in _HANDLERS:
            raise ValueError(f"Unknown job type {kind}")
        jid = new_id("job_")
        with SessionLocal() as db:
            db.add(Job(id=jid, project_id=project_id, kind=kind, status="pending", params=jdump(params), message=message))
            db.commit()
        self.cancel_events[jid] = threading.Event()
        self.q.put(jid)
        return jid

    def resume(self, jid: str) -> None:
        with SessionLocal() as db:
            j = db.get(Job, jid)
            if not j:
                raise KeyError(jid)
            if j.status in ("processing", "pending"):
                return
            j.status, j.error, j.message, j.progress = "pending", "", "Queued (resume)", 0.0
            j.updated_at = now()
            db.commit()
        self.cancel_events[jid] = threading.Event()
        self.q.put(jid)

    def cancel(self, jid: str) -> bool:
        ev = self.cancel_events.get(jid)
        with SessionLocal() as db:
            j = db.get(Job, jid)
            if not j:
                return False
            if j.status == "pending":
                j.status, j.message = "cancelled", "Cancelled before start"
                db.commit()
            elif j.status == "processing":
                j.message = "Cancelling…"
                db.commit()
        if ev:
            ev.set()
        return True

    def dismiss(self, jid: str) -> bool:
        """Hide an interrupted/failed job the user does not want to resume (files already made are kept)."""
        with SessionLocal() as db:
            j = db.get(Job, jid)
            if not j or j.status in ("processing", "pending"):
                return False
            j.status, j.message, j.updated_at = "dismissed", "Dismissed by user", now()
            db.commit()
        return True

    def active_count(self) -> int:
        with SessionLocal() as db:
            return db.query(Job).filter(Job.status.in_(["processing", "pending"])).count()

    def _worker(self):
        while True:
            jid = self.q.get()
            ev = self.cancel_events.setdefault(jid, threading.Event())
            with SessionLocal() as db:
                j = db.get(Job, jid)
                if not j or j.status != "pending":
                    continue
                j.status, j.message, j.updated_at = "processing", "Starting…", now()
                db.commit()
                kind, pid, params = j.kind, j.project_id, jload(j.params, {})
            self.current = jid
            ctx = JobContext(jid, pid, params, ev)
            try:
                result = _HANDLERS[kind](ctx) or {}
                status, msg, err = "completed", result.pop("_message", "Completed"), ""
            except RenderCancelled:
                status, msg, err, result = "cancelled", "Cancelled by user. Completed parts were kept.", "", {}
            except Exception as e:  # noqa: BLE001
                status, msg, err, result = "failed", f"Failed: {e}", traceback.format_exc(limit=6), {}
            self.current = None
            with SessionLocal() as db:
                j = db.get(Job, jid)
                j.status, j.message, j.error = status, str(msg)[:500], err[-6000:]
                if status == "completed":
                    j.progress = 1.0
                j.result = jdump(result)
                j.updated_at = j.finished_at = now()
                db.commit()
                log_activity(db, f"job_{status}", f"{kind} job {status}: {str(msg)[:200]}", pid)


manager = JobManager()
