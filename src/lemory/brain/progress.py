"""Index progress for the first-run experience.

The server answers immediately and indexes in a background thread; this
tracker turns the indexer's per-file `progress` callback into a pollable
state (`GET /api/index/progress`). One tracker per Engine. A run lock keeps
two tracked indexes (startup + POST /index) from interleaving; the engine's
own `_index_lock` still serializes every sync underneath.

Writes made by second-brain features while a tracked index runs don't block
on the index lock (a first full index of a big vault can take minutes):
their paths are queued and indexed right after the run.
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("lemory.brain.progress")
INDEXED_ONCE_KEY = "brain_indexed_once"


class Tracker:
    def __init__(self, engine):
        self._lock = threading.Lock()
        self.run_lock = threading.Lock()
        self.state = "idle"
        self.phase: str | None = None
        self.done = 0
        self.total = 0
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.message = ""
        self.error: str | None = None
        self.keyless = False
        self.pending: set[str] = set()
        try:
            self.prior_indexed = bool(engine.store.get_meta(INDEXED_ONCE_KEY)
                                      or engine.store.get_meta("last_sync"))
        except Exception:
            self.prior_indexed = False

    def busy(self) -> bool:
        return self.state == "indexing"

    def _msg(self) -> str:
        verb = "색인 중" if self.keyless else "임베딩 중"
        if self.phase == "scan":
            return "볼트 살펴보는 중"
        if self.phase == "links":
            return "링크 그래프 정리 중"
        if self.phase == "done":
            return "색인 완료"
        return f"{verb} · {self.done}/{self.total}" if self.total else verb

    def tick(self, _msg: str = "") -> None:
        with self._lock:
            self.done += 1
            if self.total and self.done >= self.total:
                self.done = min(self.done, self.total)
                self.phase = "links"
            self.message = self._msg()

    def snapshot(self, engine) -> dict:
        with self._lock:
            pct = (round(100.0 * self.done / self.total, 1) if self.total
                   else (100.0 if self.state == "idle" and self.finished_at else 0.0))
            eta = None
            if self.state == "indexing" and self.done and self.total and self.started_at:
                el = time.time() - self.started_at
                eta = round(el / self.done * max(0, self.total - self.done), 1)
            try:
                once = bool(engine.store.get_meta(INDEXED_ONCE_KEY)) or self.prior_indexed
            except Exception:
                once = self.prior_indexed
            return {"state": self.state, "phase": self.phase, "done": self.done,
                    "total": self.total, "percent": pct, "eta_seconds": eta,
                    "started_at": self.started_at, "finished_at": self.finished_at,
                    "message": self.message or ("대기 중" if self.state == "idle" else ""),
                    "error": self.error, "first_run": not once}


def tracker(engine) -> Tracker:
    t = engine.__dict__.get("_brain_progress")
    if t is None:
        t = Tracker(engine)
        engine.__dict__["_brain_progress"] = t
    return t


def announce(engine) -> None:
    """Mark a tracked index as starting NOW (called synchronously before the
    background thread is spawned, so the very first poll already reads
    'indexing' instead of a misleading 'idle')."""
    t = tracker(engine)
    with t._lock:
        if t.state != "indexing":
            t.state, t.phase, t.done, t.total = "indexing", "scan", 0, 0
            t.started_at, t.finished_at, t.error = time.time(), None, None
            t.message = "볼트 살펴보는 중"


def run_index(engine, full: bool = False, embed_wait: float | None = None):
    """engine.index() with progress tracking. Returns the SyncReport."""
    extra = {} if embed_wait is None else {"embed_wait": embed_wait}
    t = tracker(engine)
    with t.run_lock:
        with t._lock:
            t.state, t.phase, t.done, t.total = "indexing", "scan", 0, 0
            t.started_at, t.finished_at, t.error = time.time(), None, None
            t.keyless = bool(getattr(engine, "keyless", False))
            t.message = t._msg()
        try:
            try:
                plan = engine.index_plan(full=full)
                total = int(plan.to_process) + int(plan.to_remove)
            except Exception:
                total = 0
            with t._lock:
                t.total, t.phase = total, ("embed" if total else "links")
                t.message = t._msg()
            rep = engine.index(full=full, progress=t.tick, **extra)
            try:
                engine.store.set_meta(INDEXED_ONCE_KEY, str(time.time()))
            except Exception:
                pass
            # drain writes queued meanwhile; a write that lands DURING a drain
            # pass is picked up by the next pass, and the flip to idle happens
            # under the same lock as the final empty check (nothing stranded)
            while True:
                with t._lock:
                    pending, t.pending = set(t.pending), set()
                    if not pending:
                        t.state, t.phase, t.finished_at = "idle", "done", time.time()
                        t.done = max(t.done, t.total)
                        t.message = t._msg()
                        break
                try:
                    engine.index(paths=pending, embed_wait=0)
                except Exception:
                    log.exception("indexing queued writes failed")
            return rep
        except Exception as e:
            with t._lock:
                t.state, t.finished_at = "error", time.time()
                t.error = f"{type(e).__name__}: {str(e)[:300]}"
                t.message = "색인 중 오류가 났습니다 · 서버 로그를 확인하세요"
            raise


def index_paths(engine, paths: set[str]) -> None:
    """Index freshly written notes now · or, while a tracked (first/full)
    index is running, queue them for right after it instead of blocking the
    request on the index lock."""
    t = engine.__dict__.get("_brain_progress")
    if t is not None and t.busy():
        with t._lock:
            t.pending |= set(paths)
        return
    # never wait on an embedding model that is downloading or unavailable
    # (offline machine: the default wait is minutes) · the note is searchable
    # lexically at once and its vectors are back-filled when the model loads
    engine.index(paths=set(paths), embed_wait=0)
