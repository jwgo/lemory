"""Today: the daily note plus a zero-LLM briefing.

* open loops    unchecked `- [ ]` tasks from notes touched in the last 30
                days, open `error` fragments, and open cases' next steps
* on this day   notes dated the same month-day in earlier years, plus one
                week and one month ago (date = filename → frontmatter → mtime)
* resurfaced    older notes linked or similar to what was read/edited
                recently that haven't been opened in a long time ·
                computed from activity BEFORE the requested day so the list
                is stable all day, tie-broken by a per-day hash
* recent AI writes, counts and index stats
"""

from __future__ import annotations
from ..textio import read_text_any

import datetime as _dt
import re
import time
from pathlib import Path

from . import BrainError
from .progress import index_paths
from .util import (WEEKDAYS_KO, day_seed, flat_snippet, note_date, now, safe_folder,
                   split_frontmatter)

_TASK_RE = re.compile(r"^\s*[-*+]\s+\[ \]\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_HUMAN_CLIENTS = {"console", "cli", "", "today", "inbox", "review", "import"}

OPEN_LOOPS_MAX = 12
ON_THIS_DAY_MAX = 10
RESURFACE_MAX = 3


def parse_day(date: str | None, engine) -> _dt.date:
    if not date:
        return _dt.datetime.fromtimestamp(now(engine)).date()
    try:
        return _dt.date.fromisoformat(str(date).strip())
    except ValueError:
        raise BrainError("date는 YYYY-MM-DD 형식이어야 합니다")


def daily_rel(engine, day: _dt.date) -> str:
    cfg = engine.cfg
    folder = safe_folder(getattr(cfg, "daily_folder", "일지") or "")
    fmt = getattr(cfg, "daily_format", "%Y-%m-%d") or "%Y-%m-%d"
    try:
        name = day.strftime(fmt)
    except (ValueError, TypeError):
        name = day.isoformat()
    # a format may contain '/' (e.g. %Y/%m/%Y-%m-%d) · sanitize each segment
    name = safe_folder(name) or day.isoformat()
    return f"{folder}/{name}.md" if folder else f"{name}.md"


def index_busy(engine) -> bool:
    """An index run is in progress (tracked first-run/full, or any holder of
    the engine's index lock). Never blocks."""
    lock = getattr(engine, "_index_lock", None)
    try:
        if lock is not None and lock.locked():
            return True
    except Exception:
        pass
    fn = getattr(engine, "index_progress", None)
    if callable(fn):
        try:
            return (fn() or {}).get("state") == "indexing"
        except Exception:
            return False
    return False


def _docs(engine):
    store = engine.store
    docs = store.all_docs()
    meta = store.docs_meta()
    return docs, meta


def _read(engine, rel: str) -> str:
    try:
        return read_text_any(engine.safe_path(rel))
    except (OSError, ValueError):
        return ""


# ------------------------------------------------------------ open loops

def open_loops(engine, day: _dt.date, docs, meta) -> list[dict]:
    t_now = now(engine)
    cutoff = t_now - 30 * 86400
    this_daily = daily_rel(engine, day)
    tasks: list[dict] = []
    recent = sorted((d for d in docs if d.mtime >= cutoff and d.path != this_daily),
                    key=lambda d: (-d.mtime, d.path))
    try:
        root = engine.cfg.resolved_vault()
    except Exception:
        root = None
    for d in recent[:200]:
        # indexed paths were already read by the indexer from inside the
        # vault · a plain join skips safe_path's per-file realpath (~2 ms
        # each on Windows, most of this loop's cost on a big vault)
        if root is not None and ".." not in d.path.split("/"):
            try:
                raw = read_text_any(root / d.path)
            except OSError:
                raw = ""
        else:
            raw = _read(engine, d.path)
        if "[ ]" not in raw:
            continue
        fm, body = split_frontmatter(raw)
        nd, _src = note_date(d.path, fm, d.mtime)
        fence = False
        for ln in body.splitlines():
            if _FENCE_RE.match(ln):
                fence = not fence
                continue
            if fence:
                continue
            m = _TASK_RE.match(ln)
            if m and m.group(1).strip():
                tasks.append({"kind": "task", "text": m.group(1).strip()[:200],
                              "path": d.path, "title": d.title,
                              "date": nd.isoformat()})
    errors: list[dict] = []
    for d in sorted(docs, key=lambda d: (-d.mtime, d.path)):
        fm = meta.get(d.id, {})
        if str(fm.get("type", "")).lower() == "error" and \
                str(fm.get("status", "open") or "open").lower() == "open":
            nd, _ = note_date(d.path, fm, d.mtime)
            text = flat_snippet(split_frontmatter(_read(engine, d.path))[1], 140) or d.title
            errors.append({"kind": "error", "text": text, "path": d.path,
                           "title": d.title, "date": nd.isoformat()})
    cases: list[dict] = []
    try:
        for c in engine.open_cases(limit=6):
            info = engine.resume_case(c["case"])
            steps = info.get("next_steps") or []
            if not steps:
                continue
            frags = info.get("fragments") or []
            src = next((f for f in reversed(frags) if f.get("type") == "episode"),
                       frags[-1] if frags else None)
            for s in steps[:2]:
                cases.append({"kind": "case", "text": f"{c['case']}: {s}"[:200],
                              "path": src["path"] if src else "",
                              "title": src["note"] if src else c["case"],
                              "date": c.get("last_touched")})
    except Exception:  # a broken case note must never break the briefing
        pass
    # fair share across kinds, then fill
    picked = tasks[:6] + errors[:3] + cases[:3]
    rest = tasks[6:] + errors[3:] + cases[3:]
    picked += rest[: max(0, OPEN_LOOPS_MAX - len(picked))]
    return picked[:OPEN_LOOPS_MAX]


# ------------------------------------------------------------ on this day

def _shift_month(day: _dt.date, months: int) -> _dt.date:
    y, m = divmod(day.month - 1 + months, 12)
    y += day.year
    m += 1
    import calendar
    return _dt.date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def on_this_day(engine, day: _dt.date, docs, meta) -> list[dict]:
    wanted: dict[_dt.date, str] = {
        day - _dt.timedelta(days=7): "1주 전",
        _shift_month(day, -1): "1달 전",
    }
    daily = daily_rel(engine, day)
    rows: list[tuple[int, str, int, dict]] = []
    for d in docs:
        if d.path == daily:
            continue
        nd, _src = note_date(d.path, meta.get(d.id, {}), d.mtime)
        label = wanted.get(nd)
        order = 0 if label == "1주 전" else 1
        if label is None and nd.year < day.year and (nd.month, nd.day) == (day.month, day.day):
            years = day.year - nd.year
            label, order = f"{years}년 전", 1 + years
        if label is None:
            continue
        rows.append((order, d.path, d.id, {
            "path": d.path, "title": d.title, "date": nd.isoformat(), "label": label}))
    rows.sort(key=lambda r: (r[0], r[1]))
    rows = rows[:ON_THIS_DAY_MAX]
    # bodies only for the rows shown (was: every note in the vault)
    bodies = engine.store.body_text([r[2] for r in rows]) if rows else {}
    out = []
    for _o, _p, did, item in rows:
        item["snippet"] = flat_snippet(bodies.get(did, ""), 140)
        out.append(item)
    return out


# ------------------------------------------------------------- resurfaced

def resurfaced(engine, day: _dt.date, docs, meta) -> list[dict]:
    store = engine.store
    by_id = {d.id: d for d in docs}
    by_path = {d.path: d for d in docs}
    day_start = _dt.datetime(day.year, day.month, day.day).timestamp()
    window = day_start - 7 * 86400
    hits = store.hit_stats()

    # seeds: what the user read or edited in the week before this day
    seeds: dict[int, float] = {}
    for did, (_n, last) in hits.items():
        if window <= last < day_start and did in by_id:
            seeds[did] = max(seeds.get(did, 0.0), last)
    for d in docs:
        if window <= d.mtime < day_start:
            seeds[d.id] = max(seeds.get(d.id, 0.0), d.mtime)
    try:
        for ev in store.events(kinds=["append", "memory", "search", "ask"], limit=300):
            if not (window <= ev["ts"] < day_start):
                continue
            paths = [ev["path"]] if ev.get("path") else []
            det = ev.get("detail") or {}
            if isinstance(det, dict):
                paths += [p for p in (det.get("top") or [])[:1] if isinstance(p, str)]
            for p in paths:
                d = by_path.get(p)
                if d:
                    seeds[d.id] = max(seeds.get(d.id, 0.0), ev["ts"])
    except Exception:
        pass

    old_cut = day_start - 45 * 86400   # "older": not touched for 45+ days
    unseen_cut = day_start - 30 * 86400  # and not opened for 30+ days

    def last_seen(did: int) -> float:
        d = by_id[did]
        return max(d.mtime, hits.get(did, (0, 0.0))[1])

    def eligible(did: int) -> bool:
        if did in seeds or did not in by_id:
            return False
        d = by_id[did]
        if d.mtime >= old_cut:
            return False
        h = hits.get(did, (0, 0.0))[1]
        return h < unseen_cut

    cand: dict[int, tuple[float, str]] = {}
    top_seeds = sorted(seeds, key=lambda s: (-seeds[s], by_id[s].path))[:12]
    nb = store.neighbors(top_seeds) if top_seeds else {}
    for s in top_seeds:
        for other, _kind, w in nb.get(s, []):
            if eligible(other):
                score = 1.0 + float(w or 0)
                if score > cand.get(other, (0.0, ""))[0]:
                    cand[other] = (score, f"최근 본 ‘{by_id[s].title}’와 연결됨")
    # vector neighbours need the embedding matrix, which an index run
    # invalidates on every write · mid-index, links alone carry the pick
    for s in ([] if index_busy(engine) else top_seeds[:3]):
        try:
            rel = engine.related(by_id[s].path, k=8)
        except Exception:
            rel = []
        for r in rel:
            d = by_path.get(r["path"])
            if d and eligible(d.id):
                score = 0.5 + float(r.get("score", 0))
                if score > cand.get(d.id, (0.0, ""))[0]:
                    cand[d.id] = (score, f"최근 본 ‘{by_id[s].title}’와 비슷함")

    if not cand:
        # nothing recent to anchor on: rotate through long-unseen hub notes
        deg = store.link_degrees()
        for did, n in deg.items():
            if did in by_id and eligible(did) and n > 0:
                cand[did] = (0.1 * n, "한동안 안 본 허브 노트")

    seed = day.isoformat()
    ranked = sorted(cand.items(), key=lambda kv: (
        -round(kv[1][0], 3), day_seed(seed, by_id[kv[0]].path)))
    # pick from the top band with a per-day rotation so the same three
    # notes don't come back every morning
    band = ranked[:9]
    band.sort(key=lambda kv: day_seed(seed, "pick", by_id[kv[0]].path))
    band = sorted(band[:RESURFACE_MAX], key=lambda kv: -kv[1][0])
    bodies = store.body_text([did for did, _ in band])
    out = []
    for did, (_score, reason) in band:
        d = by_id[did]
        out.append({
            "path": d.path, "title": d.title,
            "snippet": flat_snippet(bodies.get(did, ""), 140),
            "reason": reason,
            "last_seen_days": int(max(0.0, day_start - last_seen(did)) // 86400),
        })
    return out


# ------------------------------------------------------------ AI writes

_GENERATED_RE = re.compile(r"(?m)^lemory_generated:\s*true\s*$")


def _write_kind(ev: dict) -> tuple[str, bool]:
    """(kind, created_a_note) for one AI write event.

    memory  save_memory / skill / scene note → a NEW note, except a belief
            revision, which rewrites an existing one
    capture a quick capture / web clip → a new inbox note
    import  a file import → a new inbox note (a chat import's path is a
            folder and never reaches here)
    append  appended to a note that may be the user's own · never a whole
            note to undo"""
    det = ev.get("detail") if isinstance(ev.get("detail"), dict) else {}
    kind = ev.get("kind") or ""
    if kind == "memory":
        if det.get("capture"):
            return "capture", True
        return "memory", not det.get("belief_revised")
    if kind == "import":
        return "import", True
    return "append", False


def recent_ai_writes(engine, limit: int = 8) -> list[dict]:
    """Latest note per AI client write, newest first, with a SAFE undo:
    `undo: "trash"` only when that row's write created the whole note, the
    note still carries `lemory_generated: true` (the marker the trash guard
    trusts), no human touched it afterwards (event log) and the file wasn't
    modified after that write (an Obsidian edit leaves no event). Everything
    else is `undo: "none"` · an append must never offer to trash the user's
    note it was appended to."""
    try:
        events = engine.store.events(kinds=["memory", "append", "import"], limit=300)
    except Exception:
        return []
    by_path: dict[str, list[dict]] = {}
    for ev in events:   # newest first
        if ev.get("path"):
            by_path.setdefault(ev["path"], []).append(ev)
    out, seen = [], set()
    for ev in events:
        client = (ev.get("client") or "").strip()
        det = ev.get("detail") or {}
        path = ev.get("path") or ""
        if client.lower() in _HUMAN_CLIENTS or not path or path in seen:
            continue
        if isinstance(det, dict) and (det.get("edit") or det.get("daily")):
            continue
        try:
            p = engine.safe_path(path)
        except ValueError:
            continue
        if not p.is_file():
            continue
        seen.add(path)
        kind, created = _write_kind(ev)
        undo = "none"
        newest = by_path.get(path, [ev])[0]
        if created and newest is ev:
            try:
                head = read_text_any(p)[:4096]
                fresh = p.stat().st_mtime <= float(ev["ts"]) + 5.0
            except OSError:
                head, fresh = "", False
            fm_end = head.find("\n---", 3) if head.startswith("---") else -1
            if fresh and fm_end > 0 and _GENERATED_RE.search(head[:fm_end]):
                undo = "trash"
        out.append({"path": path, "title": Path(path).stem, "client": client,
                    "ts": ev["ts"], "kind": kind, "undo": undo})
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ verbs

_CACHE: dict = {}


_NO = object()


def _cached(engine, key: str, fn, ttl: float = 120.0, busy_default=_NO):
    """Expensive vault-wide counts, memoized on the index's last_sync plus a
    short TTL (pending notes are filesystem-only, so time also matters)."""
    sig = (id(engine.store), key, engine.store.get_meta("last_sync"))
    hit = _CACHE.get(sig)
    t = time.monotonic()
    if hit and t - hit[0] < ttl:
        return hit[1]
    if busy_default is not _NO and index_busy(engine):
        # mid-index: the last value for this store (any sync), else the
        # default · never a vault-wide scan against a half-written index
        last = [v for k, v in _CACHE.items() if k[:2] == sig[:2]]
        return last[-1][1] if last else busy_default
    val = fn()
    _CACHE[sig] = (t, val)
    if len(_CACHE) > 64:
        for k in list(_CACHE)[:32]:
            _CACHE.pop(k, None)
    return val


def counts(engine) -> dict:
    from .inbox import inbox_count
    from .review import due_count

    def _conf():
        try:
            return len(engine.conflicts(limit=20))
        except Exception:
            return 0

    def _pend():
        try:
            return len(engine.pending_notes())
        except Exception:
            return 0

    return {
        # CORE's list_pending reads every .md in the vault (~3 s cold at
        # 4,400 notes) · mid-index serve the last count instead
        "pending": _cached(engine, "pending", _pend, ttl=30.0, busy_default=0),
        "inbox": inbox_count(engine),
        "review_due": due_count(engine),
        "conflicts": _cached(engine, "conflicts", _conf, busy_default=0),
    }


_BRIEF: dict = {}
BRIEF_TTL = 120.0


def _scans(engine, day: _dt.date) -> dict:
    """open_loops / on_this_day / resurfaced · the vault-wide scans.
    Memoized per (store, date) on the store's write generation + last_sync.
    While an index run is writing (the generation moves with every note),
    the last result for that date is served for up to BRIEF_TTL s instead
    of rescanning a vault that is mid-change."""
    store = engine.store
    key = (id(store), str(getattr(store, "db_path", "")), day.isoformat())
    sig = (getattr(store, "generation", None), store.get_meta("last_sync"))
    t = time.monotonic()
    hit = _BRIEF.get(key)
    if hit is not None and t - hit[0] < BRIEF_TTL and (hit[1] == sig or index_busy(engine)):
        return hit[2]
    docs, meta = _docs(engine)
    parts = {"open_loops": open_loops(engine, day, docs, meta),
             "on_this_day": on_this_day(engine, day, docs, meta),
             "resurfaced": resurfaced(engine, day, docs, meta)}
    _BRIEF[key] = (t, sig, parts)
    if len(_BRIEF) > 16:
        for k in list(_BRIEF)[:8]:
            _BRIEF.pop(k, None)
    return parts


def today(engine, date: str | None = None) -> dict:
    """Daily note (always fresh) + briefing. Never waits on an index run:
    nothing here takes the engine's index lock, opportunistic DB writes
    (review enrolment) fail fast under a busy writer, and the vault scans
    are memoized (see `_scans`)."""
    day = parse_day(date, engine)
    rel = daily_rel(engine, day)
    target = engine.safe_path(rel)
    exists = target.is_file()
    content = read_text_any(target) if exists else ""
    scans = _scans(engine, day)
    st = engine.status()
    try:
        last_sync = float(st.get("last_sync") or 0.0)
    except (TypeError, ValueError):
        last_sync = 0.0
    return {
        "date": day.isoformat(),
        "weekday": WEEKDAYS_KO[day.weekday()],
        "daily": {"path": rel, "exists": exists, "content": content,
                  "mtime": target.stat().st_mtime if exists else None},
        "briefing": {
            "open_loops": [dict(x) for x in scans["open_loops"]],
            "on_this_day": [dict(x) for x in scans["on_this_day"]],
            "resurfaced": [dict(x) for x in scans["resurfaced"]],
            "recent_ai_writes": recent_ai_writes(engine),
            "counts": counts(engine),
            "stats": {"documents": int(st.get("documents") or 0),
                      "chunks": int(st.get("chunks") or 0),
                      "links": int(st.get("links") or 0),
                      "last_sync": last_sync},
        },
    }


def daily_template(day: _dt.date) -> str:
    return (f"---\ndate: {day.isoformat()}\ntags: [일지]\n---\n\n"
            f"# {day.isoformat()} ({WEEKDAYS_KO[day.weekday()]})\n\n"
            "## 오늘 할 일\n\n- [ ] \n\n## 메모\n\n\n## 회고\n\n")


def open_daily(engine, date: str | None = None, client: str = "") -> dict:
    day = parse_day(date, engine)
    rel = daily_rel(engine, day)
    target = engine.safe_path(rel)
    created = False
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(target, "x", encoding="utf-8", newline="\n") as fh:
                fh.write(daily_template(day))
            created = True
        except FileExistsError:
            created = False
        if created:
            index_paths(engine, {rel})
            if getattr(engine.cfg, "event_log", False):
                engine.store.log_event("append", client=client or "console", path=rel,
                                       detail={"daily": True, "created": True})
    return {"path": rel, "created": created, "mtime": target.stat().st_mtime}
