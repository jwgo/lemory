"""Capture & inbox: everything lands as a plain note in the inbox folder,
then gets filed (moved, tagged, linked) or discarded (→ .trash).

Inbox notes carry `status: inbox`, `captured_at`, `source`, `url` and
`lemory_generated: true` (they were made by Lemory from input, so the AI-undo
path may remove them). Filing is the human's curation act: it drops both the
inbox status and the machine marker, so the filed note is the user's own.

`suggest` is zero-LLM: the related-notes machinery (vectors when present,
BM25 otherwise) proposes a folder (weighted majority of related notes'
folders), tags (shared by related notes), links, and near-duplicates
(token overlap / same URL).
"""

from __future__ import annotations
from ..textio import read_text_any

import datetime as _dt
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from . import BrainError, Conflict, NotFound, TooLarge, Unsupported
from .progress import index_paths
from .util import (create_exclusive, dump_frontmatter, flat_snippet, fm_update, jaccard,
                   now, parse_epoch, rel_path, safe_filename, safe_folder,
                   split_frontmatter, under)

SOURCES = ("quick", "web", "share", "voice", "import")
ATTACH = "첨부"
_SYSTEM_TAGS = {"chat-import", "scene", "persona", "memory-digest", "connector",
                "카카오톡", "일지", "inbox"}
MAX_CAPTURE_CHARS = 1_000_000


def inbox_folder(engine) -> str:
    return safe_folder(getattr(engine.cfg, "inbox_folder", "받은함") or "받은함") or "받은함"


def _inbox_dir(engine) -> Path:
    return engine.safe_path(inbox_folder(engine))


def _iso(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _norm_tags(tags) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = re.split(r"[,\s]+", tags)
    out: list[str] = []
    for t in tags:
        s = str(t).strip().lstrip("#").strip()
        s = re.sub(r"\s+", "-", s)
        if s and s not in out:
            out.append(s[:60])
    return out


def _title_from_text(text: str) -> str:
    for ln in text.splitlines():
        s = re.sub(r"^\s*(#{1,6}\s+|[-*+]\s+|>\s*)", "", ln).strip()
        if s:
            return s[:60]
    return ""


# ------------------------------------------------------------- suggestion

def _related(engine, rel: str, text: str, title: str, k: int = 8) -> list[dict]:
    inbox = inbox_folder(engine)

    def keep(p: str) -> bool:
        return p != rel and not under(p, inbox) and not p.startswith(".trash/")

    rows: list[dict] = []
    try:
        if engine.store.get_doc_by_path(rel) is not None:
            rows = [r for r in engine.related(rel, k=k + 4) if keep(r["path"])]
    except Exception:
        rows = []
    if rows:
        return rows[:k]
    # keyless / not embedded yet: lexical neighbours
    q = " ".join((title + " " + flat_snippet(text, 300)).split())[:300]
    if not q.strip():
        return []
    try:
        hits = engine.search(q, k=k * 3, mode="bm25")
    except Exception:
        return []
    best: dict[str, dict] = {}
    for h in hits:
        if not keep(h.path) or h.path in best:
            continue
        best[h.path] = {"path": h.path, "title": h.title, "score": float(h.score)}
    rows = list(best.values())[:k]
    top = max((r["score"] for r in rows), default=0.0)
    for r in rows:
        r["score"] = round(r["score"] / top, 4) if top > 0 else 0.0
    return rows


def suggest(engine, rel: str, raw: str | None = None) -> dict:
    if raw is None:
        try:
            raw = read_text_any(engine.safe_path(rel))
        except (OSError, ValueError):
            raw = ""
    fm, body = split_frontmatter(raw)
    own_tags = set(_norm_tags(fm.get("tags")))
    title = Path(rel).stem
    related = _related(engine, rel, body, title)
    store = engine.store

    # folder: score-weighted majority of the most related notes' folders ·
    # machine-managed folders (chat imports, daily notes) never qualify: a
    # capture filed into a KakaoTalk room or the journal folder is wrong
    daily = safe_folder(getattr(engine.cfg, "daily_folder", "") or "")
    managed = tuple(f + "/" for f in ("가져옴", daily) if f)
    votes: Counter = Counter()
    for r in related[:5]:
        folder = r["path"].rsplit("/", 1)[0] if "/" in r["path"] else ""
        if managed and (folder + "/").startswith(managed):
            folder = ""
        votes[folder] += max(0.05, float(r.get("score", 0)))
    folder = None
    if votes:
        f, w = votes.most_common(1)[0]
        if f and w >= 0.4 * sum(votes.values()):
            folder = f

    # tags: shared by ≥2 related notes (or the single best match's tags)
    tag_votes: Counter = Counter()
    first_tags: list[str] = []
    for i, r in enumerate(related[:5]):
        d = store.get_doc_by_path(r["path"])
        tags = [t for t in (d.tags if d else []) if t not in _SYSTEM_TAGS]
        if i == 0:
            first_tags = tags
        tag_votes.update(set(tags))
    tags = [t for t, n in tag_votes.most_common() if n >= 2 and t not in own_tags]
    if not tags and len(related) == 1:
        tags = [t for t in first_tags if t not in own_tags]
    tags = tags[:5]

    links = [{"path": r["path"], "title": r["title"],
              "score": round(float(r.get("score", 0)), 3)} for r in related[:5]]

    dups: dict[str, dict] = {}
    for r in related[:5]:
        try:
            other = read_text_any(engine.safe_path(r["path"]))
        except (OSError, ValueError):
            continue
        j = jaccard(body, split_frontmatter(other)[1])
        if j >= 0.6 or float(r.get("score", 0)) >= 0.97 and j >= 0.3:
            dups[r["path"]] = {"path": r["path"], "title": r["title"],
                               "score": round(max(j, float(r.get("score", 0)) if j >= 0.3 else j), 3)}
    url = str(fm.get("url") or "").strip()
    if url:
        meta = store.docs_meta()
        for d in store.all_docs():
            if d.path == rel or d.path in dups:
                continue
            if str(meta.get(d.id, {}).get("url") or "").strip() == url:
                dups[d.path] = {"path": d.path, "title": d.title, "score": 1.0}
    return {"folder": folder, "tags": tags, "links": links,
            "duplicates": sorted(dups.values(), key=lambda x: -x["score"])[:5]}


# ---------------------------------------------------------------- capture

def capture(engine, text: str = "", url: str = "", title: str = "",
            tags=None, source: str = "", client: str = "") -> dict:
    text = (text or "").strip()
    url = (url or "").strip()
    if not text and not url:
        raise BrainError("text 또는 url 중 하나는 있어야 합니다")
    if len(text) > MAX_CAPTURE_CHARS:
        raise TooLarge("캡처 내용이 너무 깁니다 (최대 100만 자)")
    if url:
        p = urlsplit(url)
        if p.scheme.lower() not in ("http", "https") or not p.netloc:
            raise BrainError("url은 http/https 주소여야 합니다")
    source = (source or "").strip().lower() or ("web" if url and not text else "quick")
    if source not in SOURCES:
        source = "quick"
    ts = now(engine)
    fetched = False
    error = ""
    site = ""
    clip_title = ""
    body = text
    if url and not text:
        from ..ingestion.webclip import ClipError, clip_url

        try:
            clip = clip_url(url, allow_private=bool(
                getattr(engine.cfg, "capture_allow_private_urls", False)))
            body, clip_title, site, fetched = clip.markdown, clip.title, clip.site, True
        except ClipError as e:
            error = str(e)
        except Exception as e:  # network stack surprises → still a bookmark
            error = f"페이지를 가져오지 못했습니다: {type(e).__name__}"
    host = urlsplit(url).hostname or "" if url else ""
    title = (title or "").strip() or clip_title or _title_from_text(text) or \
        (f"{host}{urlsplit(url).path}".rstrip("/") if url else "") or \
        f"캡처 {_dt.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H%M')}"
    stamp = _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    if url and fetched:
        body = f"> 출처: [{site or host}]({url}) · {stamp} 저장\n\n{body}"
    elif url and not text:
        body = f"[{title}]({url})\n\n> 페이지 본문을 가져오지 못해 북마크로 저장했습니다. ({error})"
    elif url:
        body = f"{body}\n\n출처: {url}"
    fm = {"status": "inbox", "captured_at": _iso(ts), "source": source,
          "url": url or None}
    if url and not text:
        fm["fetched"] = fetched
    if site:
        fm["site"] = site
    tag_list = _norm_tags(tags)
    if tag_list:
        fm["tags"] = tag_list
    if client and client not in ("console", "http"):
        fm["captured_by"] = client
    fm["lemory_generated"] = True
    content = dump_frontmatter(fm) + "\n" + body.rstrip() + "\n"
    stem = safe_filename(title, fallback=f"캡처 {stamp}")
    target = create_exclusive(_inbox_dir(engine), stem, ".md", content)
    rel = rel_path(engine, target)
    index_paths(engine, {rel})
    if getattr(engine.cfg, "event_log", False):
        engine.store.log_event("memory", client=client or "console", path=rel,
                               detail={"capture": source, "fetched": fetched,
                                       "chars": len(body)})
    out = {"path": rel, "title": target.stem, "fetched": fetched,
           "suggest": suggest(engine, rel, content)}
    if error:
        out["error"] = error
    return out


# ------------------------------------------------------------------ inbox

def _inbox_files(engine) -> list[Path]:
    d = _inbox_dir(engine)
    if not d.is_dir():
        return []
    return [p for p in d.iterdir() if p.is_file() and p.suffix.lower() == ".md"]


def inbox_count(engine) -> int:
    try:
        return len(_inbox_files(engine))
    except OSError:
        return 0


def list_inbox(engine, limit: int = 50, with_suggest: bool = True) -> dict:
    rows = []
    for p in _inbox_files(engine):
        try:
            raw = read_text_any(p)
            mtime = p.stat().st_mtime
        except OSError:
            continue
        fm, body = split_frontmatter(raw)
        rows.append((parse_epoch(fm.get("captured_at"), mtime), p, raw, fm, body))
    rows.sort(key=lambda r: (-r[0], r[1].name))
    items = []
    for cap, p, raw, fm, body in rows[:max(0, limit)]:
        rel = rel_path(engine, p)
        items.append({
            "path": rel, "title": p.stem, "captured_at": cap,
            "source": (str(fm.get("source")) if fm.get("source") else None),
            "url": (str(fm.get("url")) if fm.get("url") else None),
            "snippet": flat_snippet(body, 200), "chars": len(body.strip()),
            "suggest": suggest(engine, rel, raw) if with_suggest
            else {"folder": None, "tags": [], "links": [], "duplicates": []},
        })
    return {"folder": inbox_folder(engine), "items": items}


def _require_inbox_note(engine, path: str) -> str:
    rel = (path or "").strip().replace("\\", "/")
    if not rel:
        raise BrainError("path가 필요합니다")
    rel = rel if rel.endswith(".md") else rel + ".md"
    target = engine.safe_path(rel)
    if not under(rel, inbox_folder(engine)):
        raise BrainError("받은함에 있는 노트만 처리할 수 있습니다")
    if not target.is_file():
        raise NotFound(f"노트가 없습니다: {rel}")
    return rel


def _link_title(engine, ref: str) -> str:
    ref = (ref or "").strip()
    if not ref:
        return ""
    if ref.endswith(".md") or "/" in ref:
        d = engine.store.get_doc_by_path(ref if ref.endswith(".md") else ref + ".md")
        if d is not None:
            return d.title
        return Path(ref).stem
    return ref


def file_note(engine, path: str, folder: str, title: str = "", tags=None,
              links=None, client: str = "", expect_mtime: float | None = None) -> dict:
    rel = _require_inbox_note(engine, path)
    inbox = inbox_folder(engine)
    dest_folder = safe_folder(folder or "")
    if under(dest_folder, inbox) or dest_folder == inbox:
        raise BrainError("받은함이 아닌 다른 폴더를 골라 주세요")
    src = engine.safe_path(rel)
    stem = safe_filename(title, fallback=src.stem) if (title or "").strip() else src.stem
    dst_rel = f"{dest_folder}/{stem}.md" if dest_folder else f"{stem}.md"
    if engine.safe_path(dst_rel).exists():
        raise Conflict(f"이미 같은 이름의 노트가 있습니다: {dst_rel}")
    raw = read_text_any(src)
    mtime0 = src.stat().st_mtime
    if expect_mtime is not None and abs(mtime0 - float(expect_mtime)) > 0.001:
        raise Conflict("conflict: 노트가 열린 뒤 디스크에서 바뀌었습니다 · 새로고침 후 다시 시도하세요")
    fm, body = split_frontmatter(raw)
    merged = _norm_tags(fm.get("tags")) + [t for t in _norm_tags(tags)
                                           if t not in _norm_tags(fm.get("tags"))]
    drop = ["lemory_generated"]
    if str(fm.get("status", "")).strip().lower() == "inbox":
        drop.append("status")
    sets = {"tags": merged} if merged and merged != _norm_tags(fm.get("tags")) else {}
    content = fm_update(raw, set_keys=sets, drop_keys=drop)
    titles = []
    for ref in links or []:
        t = _link_title(engine, str(ref))
        if t and f"[[{t}]]" not in content and t not in titles and t != stem:
            titles.append(t)
    if titles:
        bullets = "\n".join(f"- [[{t}]]" for t in titles)
        if re.search(r"(?m)^## 관련\s*$", content) and \
                not re.search(r"(?ms)^## 관련\s*$.*^#{1,2} ", content):
            content = content.rstrip() + "\n" + bullets + "\n"
        else:
            content = content.rstrip() + "\n\n## 관련\n\n" + bullets + "\n"
    # move first (it can fail cleanly on a clash), then write with the
    # optimistic-concurrency token so a concurrent edit is never clobbered
    new_rel = engine.rename_note(rel, dst_rel, client=client or "console")
    if content != raw:
        engine.write_note(new_rel, content, client=client or "console",
                          expect_mtime=mtime0)
    return {"path": new_rel}


def discard(engine, path: str, client: str = "") -> dict:
    rel = _require_inbox_note(engine, path)
    dest = engine.trash_note(rel, client=client or "console", human=True)
    return {"trashed": rel, "moved_to": dest}


# ------------------------------------------------------------ file import

def import_file(engine, name: str, data: bytes, client: str = "") -> dict:
    from ..ingestion.hwp import hwp5_to_markdown, hwpx_to_markdown
    from ..ingestion.kakao import decode_bytes

    base = Path(str(name or "").replace("\\", "/")).name.strip()
    if not base:
        raise BrainError("name(파일 이름)이 필요합니다")
    if not data:
        raise BrainError("빈 파일입니다")
    ext = Path(base).suffix.lower()
    stem_raw = Path(base).stem
    if ext == ".hwpx":
        kind = "hwpx"
        doc_title, md = hwpx_to_markdown(bytes(data))
    elif ext == ".hwp":
        kind = "hwp"
        doc_title, md = hwp5_to_markdown(bytes(data))
    elif ext in (".txt", ".text"):
        kind = "txt"
        doc_title, md = "", decode_bytes(bytes(data)).replace("\r\n", "\n").strip()
    elif ext in (".md", ".markdown"):
        kind = "md"
        doc_title, md = "", decode_bytes(bytes(data)).replace("\r\n", "\n")
    else:
        raise Unsupported("지원하지 않는 파일 형식입니다 (.hwpx, .hwp, .txt, .md 가능)")
    if not md.strip():
        raise BrainError("문서에서 본문을 찾지 못했습니다")
    title = (doc_title or stem_raw).strip() or "가져온 문서"
    ts = now(engine)
    inbox_dir = _inbox_dir(engine)
    original_rel = None
    if kind != "md":
        # the original is kept next to the inbox (not indexed: not .md)
        orig = create_exclusive(inbox_dir / ATTACH, safe_filename(stem_raw, "원본"),
                                ext, bytes(data))
        original_rel = rel_path(engine, orig)
    meta = {"status": "inbox", "captured_at": _iso(ts), "source": "import",
            "kind": kind}
    if original_rel:
        meta["original"] = original_rel
    if client and client not in ("console", "http"):
        meta["captured_by"] = client
    meta["lemory_generated"] = True
    if kind == "md":
        content = fm_update(md, set_keys=meta)
        body = split_frontmatter(content)[1]
    else:
        body = md
        if original_rel:
            body = f"{md}\n\n> 원본 파일: `{original_rel}`"
        content = dump_frontmatter(meta) + "\n" + body.rstrip() + "\n"
    target = create_exclusive(inbox_dir, safe_filename(title, "가져온 문서"), ".md", content)
    rel = rel_path(engine, target)
    index_paths(engine, {rel})
    if getattr(engine.cfg, "event_log", False):
        engine.store.log_event("import", client=client or "console", path=rel,
                               detail={"kind": kind, "chars": len(md)})
    return {"path": rel, "title": target.stem, "kind": kind,
            "chars": len(md.strip()), "original": original_rel}
