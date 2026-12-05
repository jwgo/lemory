"""Review queues: approvals, conflicts, drift, and spaced recall.

Spaced recall is SM-2-lite over a small derived table (the notes stay the
source of truth; the schedule is the only thing that lives in SQLite):

    again → 10 minutes, ease −0.20, reps reset
    hard  → max(1 d, last interval × 1.2), ease −0.15
    good  → step(reps+1) × ease/2.5
    easy  → step(reps+1) × ease/2.5 × 1.3, ease +0.15
    step  = 1, 3, 7, 16, 35, then ×2.2 per rep (77, 169, …) days

Enrolled: notes the user tracks explicitly, anchored notes, and memory
fragments of type fact/decision/procedure/preference/belief. Auto-enrolled
cards start due one day after enrolment, staggered so an old vault doesn't
dump hundreds of cards on the first morning. Un-tracking an auto-enrolled
note mutes it (it is not re-enrolled).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from . import BrainError, NotFound
from .util import day_seed, flat_snippet, now

REVIEW_DDL = """
CREATE TABLE IF NOT EXISTS review_cards (
    path TEXT PRIMARY KEY,               -- vault-relative POSIX path (no FK: survives reindex/rename)
    kind TEXT NOT NULL DEFAULT 'note',   -- 'note' | 'memory'
    tracked INTEGER NOT NULL DEFAULT 0,  -- 1 = user enrolled explicitly
    muted INTEGER NOT NULL DEFAULT 0,    -- 1 = user opted an auto-enrolled note out
    due REAL NOT NULL,
    interval_days REAL NOT NULL DEFAULT 0,
    ease REAL NOT NULL DEFAULT 2.5,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    last_review REAL,
    last_grade TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_review_cards_due ON review_cards(due);
"""

AUTO_TYPES = ("fact", "decision", "procedure", "preference", "belief")
GRADES = ("again", "hard", "good", "easy")
RECALL_MAX = 20
NEW_PER_DAY = 10          # auto-enrolled cards that become due per day, at most
_STEPS = (1, 3, 7, 16, 35)


def ensure_table(engine) -> None:
    """Idempotent and safe on an old DB (also re-run after the store's
    corrupt-DB quarantine recreates the file). Uses the store's extension
    schema registry when present (one SELECT once applied)."""
    ensure = getattr(engine.store, "ensure_schema", None)
    if ensure is not None:
        ensure("brain.review", REVIEW_DDL)
        return
    c = engine.store.conn()
    c.executescript(REVIEW_DDL)
    c.commit()


@contextmanager
def _no_wait(engine):
    """This thread's connection with busy_timeout=0 for the block. Read
    paths (today, the note view, the review queue) do small opportunistic
    writes (schema, enrolment); while an index run holds the DB's write
    lock those must fail fast instead of sleeping the store's 8 s busy
    timeout · that sleep was most of a ~18 s /api/today mid-first-index."""
    c = engine.store.conn()
    try:
        prev = int(c.execute("PRAGMA busy_timeout").fetchone()[0])
    except Exception:
        prev = 8000
    c.execute("PRAGMA busy_timeout=0")
    try:
        yield c
    finally:
        c.execute(f"PRAGMA busy_timeout={prev}")


def _has_table(engine) -> bool:
    row = engine.store.conn().execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='review_cards'").fetchone()
    return row is not None


def _prepare(engine, with_enrol: bool = True) -> bool:
    """ensure_table (+ enrol) without waiting on a busy writer. Skipped work
    is simply redone on the next call; enrolment never changes what is due
    TODAY (new cards start tomorrow). False → no table yet (fresh DB whose
    first index is still writing)."""
    try:
        with _no_wait(engine):
            ensure_table(engine)
            if with_enrol:
                enrol(engine)
        return True
    except sqlite3.OperationalError:
        try:
            engine.store.conn().rollback()
        except Exception:
            pass
        try:
            return _has_table(engine)
        except Exception:
            return False


def _step(n: int) -> float:
    if n <= 0:
        return 1.0
    if n <= len(_STEPS):
        return float(_STEPS[n - 1])
    v = float(_STEPS[-1])
    for _ in range(n - len(_STEPS)):
        v *= 2.2
    return round(v)


def schedule(card: dict, grade: str, t: float) -> dict:
    """Pure SM-2-lite transition. Returns the updated card fields."""
    ease = float(card.get("ease") or 2.5)
    reps = int(card.get("reps") or 0)
    lapses = int(card.get("lapses") or 0)
    last = float(card.get("interval_days") or 0.0)
    if grade == "again":
        ease = max(1.3, ease - 0.2)
        reps = 0
        lapses += 1
        interval = 10 / 1440
    elif grade == "hard":
        ease = max(1.3, ease - 0.15)
        interval = max(1.0, last * 1.2)
    elif grade == "good":
        reps += 1
        interval = _step(reps) * ease / 2.5
    elif grade == "easy":
        ease = min(3.0, ease + 0.15)
        reps += 1
        interval = _step(reps) * ease / 2.5 * 1.3
    else:
        raise BrainError("grade는 again/hard/good/easy 중 하나여야 합니다")
    return {"ease": round(ease, 3), "reps": reps, "lapses": lapses,
            "interval_days": round(interval, 4), "due": t + interval * 86400,
            "last_review": t, "last_grade": grade}


def _norm(path: str) -> str:
    p = (path or "").strip().replace("\\", "/")
    if not p:
        raise BrainError("path가 필요합니다")
    return p if p.endswith(".md") else p + ".md"


def _eligible(engine) -> dict[str, str]:
    """path → kind for every note that should have a card."""
    store = engine.store
    meta = store.docs_meta()
    out: dict[str, str] = {}
    for d in store.all_docs():
        fm = meta.get(d.id, {})
        ftype = str(fm.get("type", "") or "").lower()
        anchored = str(fm.get("anchor", "")).lower() in ("true", "yes", "1")
        if ftype in AUTO_TYPES:
            out[d.path] = "memory"
        elif anchored:
            out[d.path] = "memory" if ftype else "note"
    return out


def enrol(engine) -> None:
    """Create cards for newly eligible notes (staggered due dates)."""
    ensure_table(engine)
    c = engine.store.conn()
    have = {r["path"] for r in c.execute("SELECT path FROM review_cards")}
    t = now(engine)
    kinds = _eligible(engine)
    new = sorted(p for p in kinds if p not in have)
    if not new:
        return
    rows = []
    for i, p in enumerate(new):
        # day 1 for the first NEW_PER_DAY, day 2 for the next batch, … with a
        # stable per-path offset inside the day
        day = 1 + i // NEW_PER_DAY
        jitter = (day_seed("enrol", p) % 3600)
        rows.append((p, kinds[p], 0, 0, t + day * 86400 + jitter, 0.0, 2.5, 0, 0, None, None, t))
    c.executemany(
        "INSERT OR IGNORE INTO review_cards(path, kind, tracked, muted, due, interval_days, "
        "ease, reps, lapses, last_review, last_grade, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        rows)
    c.commit()


def _cards(engine, where: str = "", args: tuple = ()) -> list[dict]:
    ensure_table(engine)
    c = engine.store.conn()
    return [dict(r) for r in c.execute(f"SELECT * FROM review_cards {where}", args)]


def _live(engine, cards: list[dict]) -> list[dict]:
    """Cards whose note still exists and that are not muted."""
    eligible = _eligible(engine)
    indexed = {d.path for d in engine.store.all_docs()}
    out = []
    for card in cards:
        if card["muted"]:
            continue
        if not card["tracked"] and card["path"] not in eligible:
            continue  # no longer a fact/anchor etc.
        if card["path"] not in indexed:
            continue
        out.append(card)
    return out


def due_cards(engine, limit: int = RECALL_MAX) -> tuple[list[dict], int]:
    if not _prepare(engine):
        return [], 0
    t = now(engine)
    cards = _live(engine, _cards(engine, "WHERE due <= ? ORDER BY due, path", (t,)))
    return cards[:limit], len(cards)


def due_count(engine) -> int:
    try:
        return due_cards(engine, limit=0)[1]
    except Exception:
        return 0


def _recall_rows(engine, cards: list[dict]) -> list[dict]:
    store = engine.store
    docs = {d.path: d for d in store.all_docs()}
    ids = [docs[c["path"]].id for c in cards if c["path"] in docs]
    meta = store.docs_meta(ids) if ids else {}
    bodies = store.body_text(ids) if ids else {}
    rows = []
    for c in cards:
        d = docs.get(c["path"])
        if d is None:
            continue
        ftype = str(meta.get(d.id, {}).get("type", "") or "") or None
        rows.append({
            "path": d.path, "title": d.title,
            "kind": "memory" if ftype else c.get("kind") or "note",
            "type": ftype, "snippet": flat_snippet(bodies.get(d.id, ""), 220),
            "due": float(c["due"]), "interval_days": round(float(c["interval_days"]), 2),
            "reps": int(c["reps"]),
        })
    return rows


def conflict_rows(engine, limit: int = 20, threshold: float = 0.80) -> list[dict]:
    """Same row shape as GET /api/conflicts."""
    return [
        {
            "kind": c.kind, "similarity": round(c.similarity, 3),
            "detail": c.detail,
            "a": {"path": c.a.path, "title": c.a.title, "text": c.a.text[:240]},
            "b": {"path": c.b.path, "title": c.b.title, "text": c.b.text[:240]},
        }
        for c in engine.conflicts(threshold=threshold, limit=limit)
    ]


def review(engine, limit: int = RECALL_MAX) -> dict:
    approvals = engine.pending_notes()
    try:
        conflicts = conflict_rows(engine, limit=20)
    except Exception:
        conflicts = []
    drift = engine.find_drift()
    cards, total_due = due_cards(engine, limit=limit)
    broken = len(drift.get("broken_wikilinks", [])) + len(drift.get("missing_file_links", []))
    return {
        "counts": {"approvals": len(approvals), "conflicts": len(conflicts),
                   "broken_links": broken, "recall": total_due},
        "approvals": approvals,
        "conflicts": conflicts,
        "drift": drift,
        "recall": _recall_rows(engine, cards),
    }


def grade(engine, path: str, grade: str, client: str = "") -> dict:
    rel = _norm(path)
    grade = (grade or "").strip().lower()
    if grade not in GRADES:
        raise BrainError("grade는 again/hard/good/easy 중 하나여야 합니다")
    engine.safe_path(rel)
    ensure_table(engine)
    c = engine.store.conn()
    row = c.execute("SELECT * FROM review_cards WHERE path=?", (rel,)).fetchone()
    t = now(engine)
    if row is None:
        d = engine.store.get_doc_by_path(rel)
        if d is None:
            raise NotFound(f"노트가 없습니다: {rel}")
        card = {"path": rel, "kind": "note", "tracked": 1, "muted": 0, "due": t,
                "interval_days": 0.0, "ease": 2.5, "reps": 0, "lapses": 0, "created": t}
    else:
        card = dict(row)
    upd = schedule(card, grade, t)
    card.update(upd)
    card["muted"] = 0
    c.execute(
        "INSERT INTO review_cards(path, kind, tracked, muted, due, interval_days, ease, reps, "
        "lapses, last_review, last_grade, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(path) DO UPDATE SET due=excluded.due, interval_days=excluded.interval_days, "
        "ease=excluded.ease, reps=excluded.reps, lapses=excluded.lapses, muted=0, "
        "last_review=excluded.last_review, last_grade=excluded.last_grade",
        (rel, card.get("kind", "note"), int(card.get("tracked", 0)), 0, card["due"],
         card["interval_days"], card["ease"], card["reps"], card["lapses"],
         card["last_review"], card["last_grade"], card.get("created", t)))
    c.commit()
    if getattr(engine.cfg, "event_log", False):
        engine.store.log_event("review", client=client or "console", path=rel,
                               detail={"grade": grade,
                                       "interval_days": card["interval_days"]})
    return {"path": rel, "due": card["due"],
            "interval_days": round(float(card["interval_days"]), 2)}


def track(engine, path: str, on: bool = True, client: str = "") -> dict:
    rel = _norm(path)
    target = engine.safe_path(rel)
    ensure_table(engine)
    c = engine.store.conn()
    t = now(engine)
    if on:
        if not target.is_file() and engine.store.get_doc_by_path(rel) is None:
            raise NotFound(f"노트가 없습니다: {rel}")
        c.execute(
            "INSERT INTO review_cards(path, kind, tracked, muted, due, created) "
            "VALUES(?, 'note', 1, 0, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET tracked=1, muted=0",
            (rel, t, t))
    else:
        c.execute(
            "INSERT INTO review_cards(path, kind, tracked, muted, due, created) "
            "VALUES(?, 'note', 0, 1, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET tracked=0, muted=1", (rel, t + 10**9, t))
    c.commit()
    if getattr(engine.cfg, "event_log", False):
        engine.store.log_event("review", client=client or "console", path=rel,
                               detail={"tracked": bool(on)})
    return {"path": rel, "tracked": bool(on)}


def track_state(engine, path: str) -> dict:
    """Is this note in the recall queue? `tracked` follows the same rule as
    `_live` (a card, not muted, explicitly tracked or still auto-eligible ·
    an eligible note not enrolled yet counts, with `due` null until its card
    exists); `due` is the card's next due time (epoch seconds) when tracked.
    Two indexed lookups · cheap enough for every note open. Never raises."""
    off = {"tracked": False, "due": None}
    try:
        rel = _norm(path)
        if not _prepare(engine, with_enrol=False):
            row = None
        else:
            row = engine.store.conn().execute(
                "SELECT tracked, muted, due FROM review_cards WHERE path=?", (rel,)).fetchone()
    except Exception:
        return off
    if row is not None and row["muted"]:
        return off
    on = bool(row["tracked"]) if row is not None else False
    if not on:
        try:
            d = engine.store.get_doc_by_path(rel)
            fm = engine.store.docs_meta([d.id]).get(d.id, {}) if d else {}
        except Exception:
            fm = {}
        ftype = str(fm.get("type", "") or "").lower()
        on = ftype in AUTO_TYPES or str(fm.get("anchor", "")).lower() in ("true", "yes", "1")
    if not on:
        return off
    return {"tracked": True, "due": float(row["due"]) if row is not None else None}
