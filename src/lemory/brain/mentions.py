"""Backlinks with sentence context, unlinked mentions, and the agent's-eye
view of a note (abstract / overview / full, with token estimates).

Snippets follow the console highlight convention: the matched title is
wrapped in U+E000 … U+E001 (private-use characters that never occur in
note text)."""

from __future__ import annotations
from ..textio import read_text_any

import re

from . import NotFound
from .util import estimate_tokens, sentences, split_frontmatter

HL_START, HL_END = "", ""
MAX_NOTES = 30
MAX_SNIPPETS = 3
_WIKI_RE = re.compile(r"\[\[([^\]\|#]+)(#[^\]\|]*)?(?:\|([^\]]*))?\]\]")


def _norm(path: str) -> str:
    rel = (path or "").strip().replace("\\", "/")
    return rel if rel.endswith(".md") else rel + ".md"


def _names(engine, doc) -> list[str]:
    """Title plus aliases, longest first."""
    names = [doc.title]
    try:
        fm = engine.store.docs_meta([doc.id]).get(doc.id, {})
        al = fm.get("aliases") or fm.get("alias") or []
        if isinstance(al, str):
            al = [al]
        names += [a.strip() for a in al if isinstance(a, str) and a.strip()]
    except Exception:
        pass
    return sorted(set(names), key=lambda s: -len(s))


def _clip(s: str, limit: int = 220) -> str:
    """Clip around the first highlight so the match stays visible."""
    s = " ".join(s.split())
    if len(s) <= limit:
        return s
    i = s.find(HL_START)
    start = max(0, min(i - limit // 3, len(s) - limit)) if i >= 0 else 0
    out = s[start:start + limit]
    # never cut a highlight pair in half
    if out.count(HL_START) != out.count(HL_END):
        j = out.rfind(HL_START)
        out = out[:j]
    return ("…" if start > 0 else "") + out.strip() + ("…" if start + limit < len(s) else "")


def _highlight_wiki(sent: str, names_low: set[str]) -> tuple[str, bool]:
    hit = False

    def sub(m):
        nonlocal hit
        target = m.group(1).strip()
        shown = (m.group(3) or target).strip()
        if target.lower() in names_low or target.rsplit("/", 1)[-1].lower() in names_low:
            hit = True
            return f"{HL_START}{shown}{HL_END}"
        return shown

    return _WIKI_RE.sub(sub, sent), hit


def _highlight_text(sent: str, names: list[str]) -> tuple[str, bool]:
    plain = _WIKI_RE.sub(lambda m: (m.group(3) or m.group(1)).strip(), sent)
    for n in names:
        pat = re.compile(re.escape(n), re.I)
        if pat.search(plain):
            return pat.sub(lambda m: f"{HL_START}{m.group(0)}{HL_END}", plain, count=3), True
    return plain, False


def _body(engine, path: str) -> str:
    try:
        raw = read_text_any(engine.safe_path(path))
    except (OSError, ValueError):
        return ""
    return split_frontmatter(raw)[1]


def snippets_for(engine, src_path: str, names: list[str], wiki: bool) -> list[str]:
    body = _body(engine, src_path)
    low = {n.lower() for n in names}
    out: list[str] = []
    for sent in sentences(body):
        if wiki:
            s, ok = _highlight_wiki(sent, low)
        else:
            s, ok = _highlight_text(sent, names)
        if ok:
            out.append(_clip(s))
            if len(out) >= MAX_SNIPPETS:
                break
    return out


def mentions(engine, path: str) -> dict:
    rel = _norm(path)
    engine.safe_path(rel)
    store = engine.store
    doc = store.get_doc_by_path(rel)
    if doc is None:
        raise NotFound(f"색인된 노트가 아닙니다: {rel}")
    names = _names(engine, doc)
    detail = store.doc_detail(rel) or {}
    backlinks, seen = [], set()
    for ln in detail.get("links_in", []):
        if ln["kind"] not in ("wiki",) or ln["path"] in seen or ln["path"] == rel:
            continue
        seen.add(ln["path"])
        backlinks.append({"path": ln["path"], "title": ln["title"], "kind": "wiki",
                          "snippets": snippets_for(engine, ln["path"], names, wiki=True)})
        if len(backlinks) >= MAX_NOTES:
            break
    # unlinked mentions = the link-suggestion machinery's inbound rows
    # (mention edges exist only where no wiki edge covers the pair)
    unlinked, useen = [], set()
    try:
        rows = engine.link_suggestions(path=rel, k=500)
    except ValueError:
        rows = []
    for r in rows:
        if r["to_path"] != rel or r["from_path"] in useen or r["from_path"] in seen:
            continue
        useen.add(r["from_path"])
        snips = snippets_for(engine, r["from_path"], names, wiki=False)
        if not snips and r.get("snippet"):
            snips = [_clip(_highlight_text(r["snippet"], names)[0])]
        unlinked.append({"path": r["from_path"], "title": r["from_title"],
                         "snippets": snips})
        if len(unlinked) >= MAX_NOTES:
            break
    return {"backlinks": backlinks, "unlinked": unlinked}


def note_levels(engine, path: str) -> dict:
    rel = _norm(path)
    target = engine.safe_path(rel)
    if not target.is_file():
        raise NotFound(f"노트가 없습니다: {rel}")
    full = engine.note_view(rel, level="full")
    abstract = engine.note_view(rel, level="abstract")
    overview = engine.note_view(rel, level="overview")
    return {
        "path": rel, "title": target.stem,
        "levels": {
            "abstract": {"text": abstract, "tokens": estimate_tokens(abstract)},
            "overview": {"text": overview, "tokens": estimate_tokens(overview)},
            "full": {"tokens": estimate_tokens(full), "chars": len(full)},
        },
        "token_estimator": "hangul/1.7 + latin-words/4 + cjk + digits/3 + symbols",
    }
