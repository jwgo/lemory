"""Graph JSON for the console: the whole vault (highest-degree first) or the
ego graph around one note (BFS over the links table, deterministic order)."""

from __future__ import annotations

import re
from collections import deque
from pathlib import PurePosixPath

from .memories import FRAGMENT_TYPES
from .util import safe_folder, under

MAX_LIMIT = 2000
_DATE_STEM = re.compile(r"^\d{4}[-.]\d{1,2}[-.]\d{1,2}$")


def _kind(engine, path: str, fm: dict) -> str:
    if str(fm.get("type", "") or "").lower() in FRAGMENT_TYPES:
        return "memory"
    daily = safe_folder(getattr(engine.cfg, "daily_folder", "일지") or "")
    stem = PurePosixPath(path).stem
    if (daily and under(path, daily)) or _DATE_STEM.match(stem):
        return "daily"
    return "note"


def graph(engine, focus: str = "", depth: int = 1, limit: int = 400) -> dict:
    store = engine.store
    limit = max(1, min(int(limit or 400), MAX_LIMIT))
    depth = max(1, min(int(depth or 1), 4))
    docs = {d.id: d for d in store.all_docs()}
    links = store.all_links()
    deg: dict[int, int] = {}
    adj: dict[int, list[tuple[int, str, float]]] = {}
    for s, t, kind, w in links:
        if s not in docs or t not in docs or s == t:
            continue
        deg[s] = deg.get(s, 0) + 1
        deg[t] = deg.get(t, 0) + 1
        adj.setdefault(s, []).append((t, kind, w))
        adj.setdefault(t, []).append((s, kind, w))

    truncated = False
    if focus:
        rel = focus.strip().replace("\\", "/")
        rel = rel if rel.endswith(".md") else rel + ".md"
        engine.safe_path(rel)   # traversal is still a 400
        start = store.get_doc_by_path(rel)
        if start is None:
            # a note not (yet) indexed · new, renamed, mid-first-index: an
            # empty ego graph, not an error the console has to special-case
            return {"nodes": [], "edges": [], "truncated": False,
                    "total_docs": len(docs), "focus_found": False}
        keep: dict[int, int] = {start.id: 0}
        q = deque([start.id])
        while q:
            cur = q.popleft()
            if keep[cur] >= depth:
                continue
            nbrs = sorted({n for n, _k, _w in adj.get(cur, [])},
                          key=lambda n: (-deg.get(n, 0), docs[n].path))
            for n in nbrs:
                if n in keep:
                    continue
                if len(keep) >= limit:
                    truncated = True
                    break
                keep[n] = keep[cur] + 1
                q.append(n)
        ids = list(keep)
    else:
        ordered = sorted(docs, key=lambda i: (-deg.get(i, 0), docs[i].path))
        truncated = len(ordered) > limit
        ids = ordered[:limit]

    kept = set(ids)
    meta = store.docs_meta(ids) if ids else {}
    nodes = []
    for i in ids:
        d = docs[i]
        folder = PurePosixPath(d.path).parent.as_posix()
        nodes.append({"id": i, "path": d.path, "title": d.title,
                      "folder": "" if folder == "." else folder,
                      "deg": deg.get(i, 0), "tags": list(d.tags or [])[:6],
                      "kind": _kind(engine, d.path, meta.get(i, {}))})
    edges, seen = [], set()
    for s, t, kind, w in links:
        if s not in kept or t not in kept or s == t:
            continue
        key = (min(s, t), max(s, t), kind)
        if key in seen:
            continue
        seen.add(key)
        edges.append({"s": s, "t": t, "kind": kind, "w": round(float(w or 0), 3)})
    edges.sort(key=lambda e: (e["s"], e["t"], e["kind"]))
    out = {"nodes": nodes, "edges": edges, "truncated": truncated,
           "total_docs": len(docs)}
    if focus:
        out["focus_found"] = True
    return out
