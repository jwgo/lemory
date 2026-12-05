"""/api/today must answer promptly while an index run holds the index lock
and the indexer's SQLite write transaction is open (a first index of a big
vault). Before the fix, review enrolment's INSERT (and a fresh DB's schema
apply) slept the store's 8 s busy timeout each · ~18 s per /api/today."""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager


def _seed(vault, n_facts: int = 6):
    mem = vault / "memories"
    mem.mkdir(exist_ok=True)
    for i in range(n_facts):
        (mem / f"사실{i}.md").write_text(
            f"---\ntype: fact\n---\n사실 {i}번: 레모리는 메모를 기억한다.\n", encoding="utf-8")
    (vault / "할일.md").write_text("# 할일\n- [ ] 회의록 정리\n", encoding="utf-8")


@contextmanager
def _busy_index(engine):
    """Hold the engine's index lock AND an open write transaction on the
    index DB from another connection · what a running index looks like to
    a request thread."""
    engine._index_lock.acquire()
    w = sqlite3.connect(str(engine.store.db_path), timeout=0, check_same_thread=False)
    try:
        w.execute("BEGIN IMMEDIATE")
        yield
    finally:
        try:
            w.rollback()
        finally:
            w.close()
            engine._index_lock.release()


def test_today_prompt_while_index_busy(engine, vault):
    _seed(vault)
    engine.index()   # cards not enrolled yet → today's enrol would INSERT
    with _busy_index(engine):
        t0 = time.monotonic()
        out = engine.today()
        took = time.monotonic() - t0
    assert took < 1.5, f"today took {took:.2f}s while the index was busy"
    assert out["briefing"]["open_loops"][0]["text"] == "회의록 정리"
    # enrolment simply happens on the next idle call
    assert engine.today()["briefing"]["counts"]["review_due"] == 0
    from lemory.brain.review import _cards

    assert len(_cards(engine)) == 6


def test_today_fresh_db_while_index_busy(engine, vault):
    """No review table yet (first index still writing) · no schema sleep."""
    _seed(vault)
    with _busy_index(engine):
        t0 = time.monotonic()
        out = engine.today()
        took = time.monotonic() - t0
    assert took < 1.5, f"today took {took:.2f}s on a fresh DB mid-index"
    assert out["briefing"]["counts"]["review_due"] == 0


def test_api_today_and_note_prompt_while_index_busy(engine, vault, client):
    _seed(vault)
    engine.index()
    with _busy_index(engine):
        t0 = time.monotonic()
        r = client.get("/api/today")
        took = time.monotonic() - t0
        assert r.status_code == 200
        assert took < 1.5, f"/api/today took {took:.2f}s while the index was busy"
        t0 = time.monotonic()
        n = client.get("/api/note", params={"path": "memories/사실0.md"})
        assert n.status_code == 200 and time.monotonic() - t0 < 1.5
        # auto-eligible fact, card not created yet → tracked, due unknown
        assert n.json()["tracked"] is True and n.json()["due"] is None


def test_briefing_scans_memoized_until_the_index_changes(engine, vault, monkeypatch):
    from lemory.brain import today as T

    _seed(vault, n_facts=1)
    engine.index()
    calls = []
    real = T.open_loops
    monkeypatch.setattr(T, "open_loops", lambda *a, **k: calls.append(1) or real(*a, **k))
    engine.today()
    engine.today()
    assert len(calls) == 1
    (vault / "새 할일.md").write_text("- [ ] 새 작업\n", encoding="utf-8")
    engine.index()
    texts = [x["text"] for x in engine.today()["briefing"]["open_loops"]]
    assert len(calls) == 2 and "새 작업" in texts
