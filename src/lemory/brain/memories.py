"""Memory inspector: the typed fragments an agent (or the user) wrote, with
attribution, revision trail, pyramid membership and real usage."""

from __future__ import annotations
from ..textio import read_text_any

import re
from pathlib import Path

from . import NotFound
from .util import flat_snippet, json_safe, parse_epoch, split_frontmatter

FRAGMENT_TYPES = ("fact", "decision", "error", "preference", "procedure",
                  "relation", "episode", "belief")

_TRAIL_RE = re.compile(r"(?ms)^## 변천\s*\n(.*?)(?=^## |\Z)")
_ENTRY_RE = re.compile(r"^\s*-\s*(\d{4}-\d{2}-\d{2})\s*(?:·\s*)?(.*)$")
_WIKI_RE = re.compile(r"\[\[([^\]\|#]+)(?:#[^\]\|]*)?(?:\|[^\]]*)?\]\]")
_SOURCE_SECTIONS = ("참조한 노트", "출처", "근거", "sources", "Sources")


def _conf(v):
    try:
        return round(float(v), 3)
    except (TypeError, ValueError):
        return None


def _clients_by_path(engine) -> dict[str, dict]:
    """Earliest memory-write event per path (the ring buffer may have
    forgotten old writes · then attribution comes from frontmatter only)."""
    out: dict[str, dict] = {}
    try:
        events = engine.store.events(kinds=["memory", "append"], limit=1000)
    except Exception:
        return out
    for ev in events:  # newest first → keep overwriting to end at the earliest
        p = ev.get("path")
        if p and ev.get("client"):
            det = ev.get("detail") if isinstance(ev.get("detail"), dict) else {}
            out[p] = {"client": ev["client"], "session": (det or {}).get("session")}
    return out


def _client_of(fm: dict, ev: dict | None) -> str | None:
    for key in ("client", "captured_by", "author", "agent"):
        v = fm.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    if ev and ev.get("client"):
        return ev["client"]
    return None


def revisions(body: str) -> list[dict]:
    """`## 변천` trail → [{"date", "text"}], newest first."""
    m = _TRAIL_RE.search(body)
    if not m:
        return []
    out = []
    for ln in m.group(1).splitlines():
        e = _ENTRY_RE.match(ln)
        if e:
            out.append({"date": e.group(1), "text": e.group(2).strip()})
    out.reverse()
    return out


def _fragments(engine):
    store = engine.store
    meta = store.docs_meta()
    for d in store.all_docs():
        fm = meta.get(d.id, {})
        t = str(fm.get("type", "") or "").strip().lower()
        if t in FRAGMENT_TYPES:
            yield d, fm, t


def list_memories(engine, type: str = "", q: str = "", client: str = "",
                  limit: int = 100, offset: int = 0) -> dict:
    limit = max(0, min(int(limit), 500))
    offset = max(0, int(offset))
    want_type = (type or "").strip().lower()
    want_client = (client or "").strip()
    frags = list(_fragments(engine))
    evs = _clients_by_path(engine)
    hits = engine.store.hit_stats()

    rows = []
    for d, fm, t in frags:
        cl = _client_of(fm, evs.get(d.path))
        if want_client and (cl or "") != want_client:
            continue
        rows.append((d, fm, t, cl))

    order: dict[str, int] | None = None
    if (q or "").strip():
        try:
            found = engine.recall(query=q.strip(), k=200)
        except Exception:
            found = []
        order = {}
        for i, r in enumerate(found):
            order.setdefault(r["path"], i)
        rows = [r for r in rows if r[0].path in order]

    types = {k: 0 for k in FRAGMENT_TYPES}
    for _d, _fm, t, _c in rows:
        types[t] += 1
    if want_type:
        rows = [r for r in rows if r[2] == want_type]

    def created(d, fm) -> float:
        return parse_epoch(fm.get("remembered_at") or fm.get("captured_at")
                           or fm.get("created") or fm.get("date"), d.mtime)

    if order is not None:
        rows.sort(key=lambda r: (order[r[0].path], r[0].path))
    else:
        rows.sort(key=lambda r: (-created(r[0], r[1]), r[0].path))
    total = len(rows)
    page = rows[offset:offset + limit]
    bodies = engine.store.body_text([r[0].id for r in page]) if page else {}
    items = []
    for d, fm, t, cl in page:
        try:
            raw = read_text_any(engine.safe_path(d.path))
        except (OSError, ValueError):
            raw = ""
        body = split_frontmatter(raw)[1] if raw else bodies.get(d.id, "")
        h = hits.get(d.id)
        items.append({
            "path": d.path, "title": d.title, "type": t,
            "case": str(fm.get("case")) if fm.get("case") else None,
            "topic": str(fm.get("topic")) if fm.get("topic") else None,
            "status": str(fm.get("status")) if fm.get("status") else None,
            "confidence": _conf(fm.get("confidence")),
            "anchor": str(fm.get("anchor", "")).lower() in ("true", "yes", "1"),
            "client": cl,
            "created": created(d, fm), "mtime": d.mtime,
            "revisions": 1 + len(revisions(body)),
            "snippet": flat_snippet(body.split("\n## 변천", 1)[0], 200),
            "hits": int(h[0]) if h else 0,
            "last_hit": float(h[1]) if h and h[1] else None,
        })
    return {"total": total, "types": types, "items": items}


def _section_links(body: str) -> list[str]:
    out: list[str] = []
    for name in _SOURCE_SECTIONS:
        m = re.search(rf"(?ms)^##\s+{re.escape(name)}\s*\n(.*?)(?=^## |\Z)", body)
        if m:
            out += [x.strip() for x in _WIKI_RE.findall(m.group(1))]
    return out


def memory_detail(engine, path: str) -> dict:
    rel = (path or "").strip().replace("\\", "/")
    rel = rel if rel.endswith(".md") else rel + ".md"
    target = engine.safe_path(rel)
    if not target.is_file():
        raise NotFound(f"노트가 없습니다: {rel}")
    raw = read_text_any(target)
    fm, body = split_frontmatter(raw)
    t = str(fm.get("type", "") or "").strip().lower()
    if t not in FRAGMENT_TYPES:
        raise NotFound(f"기억 노트가 아닙니다 (type 없음): {rel}")
    store = engine.store
    detail = store.doc_detail(rel) or {}
    ev = _clients_by_path(engine).get(rel)

    titles = store.title_map()
    docs = {d.id: d for d in store.all_docs()}
    refs: list[str] = []
    for key in ("sources", "source_notes", "related", "derived_from"):
        v = fm.get(key)
        vals = v if isinstance(v, list) else [v] if v else []
        for x in vals:
            refs += [m.strip() for m in _WIKI_RE.findall(str(x))] or (
                [str(x).strip()] if key != "related" and str(x).strip().endswith(".md") else [])
    refs += _section_links(body)
    sources, seen = [], set()
    for r in refs:
        did = titles.get(r.lower()) or titles.get(Path(r).stem.lower())
        d = docs.get(did) if did else None
        p = d.path if d else None
        key = p or r
        if key in seen:
            continue
        seen.add(key)
        sources.append({"path": p, "title": d.title if d else Path(r).stem})

    # pyramid: scenes built from this fragment's group (case or '일반'), or
    # that link to it
    scene_folder = (getattr(engine.cfg, "scene_folder", "장면") or "장면").strip("/")
    group = str(fm.get("case", "") or "").strip() or "일반"
    meta = store.docs_meta()
    scenes = []
    links_in = detail.get("links_in", [])
    linking = {x["path"] for x in links_in}
    for d in docs.values():
        if not d.path.startswith(scene_folder + "/"):
            continue
        sg = str(meta.get(d.id, {}).get("scene_group", "") or d.title)
        if sg == group or d.path in linking:
            scenes.append({"path": d.path, "title": d.title})
    scenes.sort(key=lambda s: s["path"])

    return {
        "path": rel, "title": target.stem, "type": t,
        "frontmatter": json_safe(fm), "body": body,
        "revisions": revisions(body),
        "provenance": {"client": _client_of(fm, ev),
                       "session": (str(fm.get("session")) if fm.get("session")
                                   else (ev or {}).get("session")),
                       "sources": sources},
        "links_out": detail.get("links_out", []),
        "links_in": links_in,
        "scenes": scenes,
    }
