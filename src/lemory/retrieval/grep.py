"""Exact-match search (grep) over the raw text of indexed notes.

Semantic + keyword ranking (hybrid_search) answers "what is this about";
grep answers "where does this exact string occur" · IDs (CUST-0088,
eid_13fdff84), numbers, names, quoted phrases. An agent that iterates
(grep → read a line range → grep again) gets exact recall the ranked search
cannot promise, so this is a TOOL next to hybrid search, never a replacement.

The file set is the index's own document table: whatever the indexer
accepted (include globs, exclude_dirs, root agent files, `lemory: false`
privacy opt-outs, pending approvals) is exactly what grep can see, and it
never reads outside the vault. Lines are the raw file's lines (frontmatter
included), 1-based, split the same way `read_lines` splits them, so a grep
hit's line number reads back verbatim.

Regex mode is opt-in and limited to a safe subset (no nested or
alternation-bearing unbounded repeats, no backreferences, bounded pattern
and scanned-line length): Python's `re` cannot be interrupted mid-match, so
catastrophic patterns are rejected up front instead of timed out.
"""

from __future__ import annotations
from ..textio import read_text_any

import re
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .hangul import nfc

if TYPE_CHECKING:
    from ..engine import Engine

MAX_PATTERN_CHARS = 200
# regex mode matches at most this many chars of one line (literal mode scans
# whole lines · re.escape'd literals are linear). Backtracking cost grows
# ~n^(r+1) with r unbounded repeats: measured worst cases on this machine,
# r=1 at 4000 chars ~0.06 s, r=2 at 600 chars ~0.3 s (r=2 at 2000 chars
# would be ~10 s), so r=2 patterns scan a shorter prefix and r>=3 is refused.
MAX_REGEX_LINE_CHARS = 4000
MAX_REGEX_LINE_CHARS_R2 = 600
MAX_UNBOUNDED_REPEATS = 2
DEFAULT_LIMIT = 20
MAX_LIMIT = 200
DEFAULT_LINES_PER_NOTE = 5
MAX_LINES_PER_NOTE = 50
MAX_CONTEXT_LINES = 5
LINE_SHOW_CHARS = 240
# output budget in characters of shown text: the default keeps one call to a
# few thousand tokens; the hard cap stays under ~25k tokens even for Korean
# (~1.7 chars/token)
DEFAULT_MAX_CHARS = 8000
HARD_MAX_CHARS = 40000
TIME_BUDGET_S = 4.0


class GrepError(ValueError):
    """A pattern grep refuses (empty, too long, unsafe, invalid). `.status`
    lets adapters map it to HTTP 400 without knowing this module."""

    status = 400


def split_lines(text: str) -> list[str]:
    """THE line splitter for grep and read_lines (and MCP read_note), so a
    line number from one is the same line in the other."""
    return text.splitlines()


# ------------------------------------------------------------ regex safety
def _sre():
    try:
        import re._parser as sp  # Python 3.11+
        import re._constants as sc
    except ImportError:  # pragma: no cover - older Pythons
        import sre_constants as sc  # type: ignore[no-redef]
        import sre_parse as sp  # type: ignore[no-redef]
    return sp, sc


def _children(op, av, sc) -> list:
    """Sub-pattern lists nested in one parsed node."""
    if op in (sc.MAX_REPEAT, sc.MIN_REPEAT) or op is getattr(sc, "POSSESSIVE_REPEAT", None):
        return [av[2]]
    if op is sc.SUBPATTERN:
        return [av[-1]]
    if op is sc.BRANCH:
        return list(av[1])
    if op in (sc.ASSERT, sc.ASSERT_NOT):
        return [av[1]]
    if op is getattr(sc, "ATOMIC_GROUP", None):
        return [av]
    return []


def _risky_inside_repeat(sub, sc) -> bool:
    """True if a repeated sub-pattern holds an unbounded repeat or an
    alternation · the shapes behind exponential backtracking ((a+)+, (a|a)*)."""
    for op, av in sub:
        if op in (sc.MAX_REPEAT, sc.MIN_REPEAT) and av[1] > 1:
            return True
        if op is sc.BRANCH:
            return True
        if any(_risky_inside_repeat(ch, sc) for ch in _children(op, av, sc)):
            return True
    return False


def check_regex(pattern: str, flags: int = 0) -> "re.Pattern[str]":
    """Compile `pattern` if it is in the safe subset, else raise GrepError
    with a Korean next step. The returned pattern's number of unbounded
    repeats is in `unbounded_repeats(pattern)`."""
    return _check_regex(pattern, flags)[0]


def unbounded_repeats(pattern: str, flags: int = 0) -> int:
    return _check_regex(pattern, flags)[1]


def _check_regex(pattern: str, flags: int = 0) -> "tuple[re.Pattern[str], int]":
    sp, sc = _sre()
    try:
        compiled = re.compile(pattern, flags)
        tree = sp.parse(pattern, flags)
    except re.error as e:
        raise GrepError(f"정규식 문법 오류: {e} · 정규식 없이(기본: 그대로 찾기) 다시 찾아 보세요") from None
    unbounded = 0

    def walk(sub) -> None:
        nonlocal unbounded
        for op, av in sub:
            if op in (sc.GROUPREF, sc.GROUPREF_EXISTS):
                raise GrepError("역참조(\\1 등)는 지원하지 않습니다 · 패턴을 단순하게 바꿔 주세요")
            if op in (sc.MAX_REPEAT, sc.MIN_REPEAT) or op is getattr(sc, "POSSESSIVE_REPEAT", None):
                lo, hi, inner = av
                if hi > 1 and _risky_inside_repeat(inner, sc):
                    raise GrepError(
                        "반복 안에 반복·선택(|)이 든 패턴은 느려질 수 있어 거절합니다 "
                        "(예: (a+)+, (x|y)*) · 반복을 하나로 줄이거나 그대로 찾기를 쓰세요")
                if hi == sc.MAXREPEAT or hi > 1000:
                    unbounded += 1
            for ch in _children(op, av, sc):
                walk(ch)

    walk(tree)
    if unbounded > MAX_UNBOUNDED_REPEATS:
        raise GrepError(f"무한 반복(*, +)은 패턴당 {MAX_UNBOUNDED_REPEATS}개까지입니다 · 패턴을 줄여 주세요")
    if compiled.search("") is not None:
        raise GrepError("빈 문자열과도 일치하는 패턴입니다 (예: a*, ^) · 찾을 글자를 하나 이상 넣어 주세요")
    return compiled, unbounded


def compile_pattern(pattern: str, regex: bool = False,
                    ignore_case: bool = True) -> "tuple[re.Pattern[str], int | None]":
    """(compiled pattern, chars of a line to scan · None = whole line)."""
    p = nfc(pattern or "")
    if not p.strip():
        raise GrepError("찾을 문자열이 비어 있습니다")
    if len(p) > MAX_PATTERN_CHARS:
        raise GrepError(f"패턴이 너무 깁니다 ({len(p)}자, 최대 {MAX_PATTERN_CHARS}자) · 핵심 문구만 넣어 주세요")
    flags = re.IGNORECASE if ignore_case else 0
    if not regex:
        return re.compile(re.escape(p), flags), None
    rx, r = _check_regex(p, flags)
    return rx, (MAX_REGEX_LINE_CHARS if r <= 1 else MAX_REGEX_LINE_CHARS_R2)


# -------------------------------------------------------------- the verb
class _VaultPaths:
    """The path guard for a scan over many indexed notes · the same containment
    rule as Engine.safe_path, with each DIRECTORY resolved once instead of each
    note (measured on a 960-note vault: resolve() per note was ~75% of a
    vault-wide grep and pushed a cold scan past the time budget, so the verb
    answered from the first folder only). A note that is itself a symlink is
    still resolved and checked on its own."""

    def __init__(self, engine: "Engine") -> None:
        self.root = Path(engine.cfg.resolved_vault()).resolve()
        self._dirs: dict[str, Path | None] = {}

    def target(self, rel: str) -> Path | None:
        head, _, name = rel.replace("\\", "/").rpartition("/")
        if not name or name in (".", ".."):
            return None
        if head not in self._dirs:
            d: Path | None
            try:
                d = (self.root / head).resolve() if head else self.root
                if not d.is_relative_to(self.root):
                    d = None
            except (OSError, ValueError):
                d = None
            self._dirs[head] = d
        d = self._dirs[head]
        if d is None:
            return None
        t = d / name
        try:
            if t.is_symlink():
                t = t.resolve()
                if not t.is_relative_to(self.root):
                    return None
        except (OSError, ValueError):
            return None
        return t


def _read_raw(engine: "Engine", rel: str, paths: "_VaultPaths | None" = None) -> str | None:
    """Raw text of an indexed note, NFC. None when unreadable/missing."""
    if paths is not None:
        target = paths.target(rel)
        if target is None:
            return None
    else:
        try:
            target = engine.safe_path(rel)
        except ValueError:
            return None
    if not target.is_file():
        return None
    suffix = target.suffix.lower()
    try:
        if suffix in (".pdf", ".docx"):
            from ..ingestion.indexer import read_note_text

            raw = read_note_text(target)
        else:
            raw = read_text_any(target)
    except OSError:
        return None
    return nfc(raw)


def _clip(line: str, m: "re.Match[str] | None", width: int = LINE_SHOW_CHARS) -> str:
    """The line, or a window of it centred on the first match."""
    line = line.rstrip()
    if len(line) <= width:
        return line
    if m is None:
        return line[:width] + "…"
    start = max(0, m.start() - width // 3)
    end = min(len(line), start + width)
    start = max(0, end - width)
    return ("…" if start else "") + line[start:end] + ("…" if end < len(line) else "")


def _date(ts: float) -> str | None:
    try:
        return datetime.fromtimestamp(ts).date().isoformat() if ts and ts > 0 else None
    except (OverflowError, OSError, ValueError):
        return None


def grep(engine: "Engine", pattern: str, *, regex: bool = False,
         ignore_case: bool = True, folder: str | None = None,
         limit: int = DEFAULT_LIMIT, context_lines: int = 0,
         lines_per_note: int = DEFAULT_LINES_PER_NOTE,
         max_chars: int | None = None) -> dict[str, Any]:
    """Notes containing `pattern`, ranked by match count (then newest).

    Returns {"pattern", "regex", "ignore_case", "folder", "total_notes",
    "total_matches", "shown_notes", "notes": [{"path", "title", "date",
    "matches", "lines": [{"line", "text", "before"?, "after"?}],
    "more_lines"}], "truncated", "hint", "took_ms"}. Raises GrepError for
    a pattern it refuses."""
    t0 = time.perf_counter()
    rx, scan_cap = compile_pattern(pattern, regex=regex, ignore_case=ignore_case)
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    context_lines = max(0, min(int(context_lines or 0), MAX_CONTEXT_LINES))
    lines_per_note = max(1, min(int(lines_per_note or DEFAULT_LINES_PER_NOTE), MAX_LINES_PER_NOTE))
    budget = max(500, min(int(max_chars or DEFAULT_MAX_CHARS), HARD_MAX_CHARS))
    store = engine.store
    docs = store.all_docs()
    if folder and folder.strip():
        allowed = store.docs_matching(folders=[nfc(folder.strip().replace("\\", "/"))])
        docs = [d for d in docs if d.id in allowed]
    docs.sort(key=lambda d: d.path)
    # a plain-text pattern: notes the index already knows contain it go first,
    # so the time budget is spent on real matches (the rest are still scanned)
    n_first = 0
    if scan_cap is None:
        try:
            indexed = store.docs_containing(nfc(pattern), ignore_case=ignore_case)
        except Exception:  # noqa: BLE001 · an ordering hint must never fail the verb
            indexed = set()
        if indexed:
            docs.sort(key=lambda d: (d.id not in indexed, d.path))
            n_first = sum(1 for d in docs if d.id in indexed)
    dates = store.doc_dates()
    found: list[dict[str, Any]] = []
    total_matches = 0
    timed_out = False
    paths = _VaultPaths(engine)
    scanned = 0
    for d in docs:
        if time.perf_counter() - t0 > TIME_BUDGET_S:
            timed_out = True
            break
        scanned += 1
        raw = _read_raw(engine, d.path, paths)
        if raw is None:
            continue
        # a plain-text pattern that is nowhere in the note: skip before the
        # per-line pass (regex patterns keep their per-line length cap, so
        # they are never run over the whole text)
        if scan_cap is None and rx.search(raw) is None:
            continue
        if _opted_out(raw[:8192]):  # opted out since the last index
            continue
        lines = split_lines(raw)
        hits: list[tuple[int, int, "re.Match[str]"]] = []  # (idx, count, first match)
        n = 0
        for i, line in enumerate(lines):
            if scan_cap is not None and time.perf_counter() - t0 > TIME_BUDGET_S:
                timed_out = True
                break
            scan = line[:scan_cap] if scan_cap is not None else line
            first = None
            c = 0
            for m in rx.finditer(scan):
                if first is None:
                    first = m
                c += 1
            if c:
                hits.append((i, c, first))
                n += c
        if not n:
            if timed_out:
                break
            continue
        total_matches += n
        found.append({"doc": d, "lines": lines, "hits": hits, "n": n,
                      "date": dates.get(d.id, 0.0)})
    found.sort(key=lambda r: (-r["n"], -r["date"], r["doc"].path))
    notes: list[dict[str, Any]] = []
    used = 0
    truncated = timed_out
    for r in found:
        if len(notes) >= limit:
            truncated = True
            break
        d, lines = r["doc"], r["lines"]
        shown = []
        cost = len(d.path) + len(d.title) + 40
        for i, _c, m in r["hits"][:lines_per_note]:
            row: dict[str, Any] = {"line": i + 1, "text": _clip(lines[i], m)}
            cost += len(row["text"]) + 12
            if context_lines:
                lo, hi = max(0, i - context_lines), min(len(lines), i + 1 + context_lines)
                row["before"] = [{"line": j + 1, "text": _clip(lines[j], None)} for j in range(lo, i)]
                row["after"] = [{"line": j + 1, "text": _clip(lines[j], None)}
                                for j in range(i + 1, hi)]
                cost += sum(len(x["text"]) + 12 for x in row["before"] + row["after"])
            shown.append(row)
        if notes and used + cost > budget:
            truncated = True
            break
        used += cost
        notes.append({"path": d.path, "title": d.title, "date": _date(r["date"]),
                      "matches": r["n"], "lines": shown,
                      "more_lines": max(0, len(r["hits"]) - len(shown))})
    hint = None
    if not found and not timed_out:
        hint = ("일치하는 줄이 없습니다 · 더 짧은 문구나 다른 표기(띄어쓰기, 대소문자, 숫자 형식)로 "
                "다시 찾거나, 의미로 찾는 search_notes / lemory search 를 쓰세요. "
                "(no match: try a shorter literal, another spelling, or semantic search)")
    elif timed_out and n_first and scanned >= n_first:
        hint = (f"색인에서 이 문구가 확인된 노트 {n_first}개는 모두 찾았습니다 · 나머지 노트의 원문 확인은 "
                "시간 제한으로 일부만 했습니다(색인에 없는 표기만 빠질 수 있음). folder로 좁히면 끝까지 "
                "확인합니다. (every indexed match is included; the raw-text sweep of the other notes hit "
                "the time budget)")
    elif timed_out:
        hint = ("시간 제한에 걸려 볼트 일부만 찾았습니다 · folder로 범위를 좁히거나 더 구체적인 "
                "문구로 다시 찾으세요. (time budget hit: narrow with folder or a longer literal)")
    elif truncated:
        hint = (f"결과가 많아 {len(found)}개 노트 중 {len(notes)}개만 보여 줍니다 · folder로 범위를 "
                "좁히거나 더 긴 문구로 다시 찾으세요. 특정 노트는 read로 줄 범위를 읽으세요. "
                "(truncated: narrow with folder or a longer literal; read a line range for detail)")
    return {"pattern": pattern, "regex": bool(regex), "ignore_case": bool(ignore_case),
            "folder": folder or None, "total_notes": len(found),
            "total_matches": total_matches, "shown_notes": len(notes), "notes": notes,
            "truncated": truncated, "hint": hint,
            "scan": {"notes": scanned, "of": len(docs), "indexed_first": n_first},
            "took_ms": round((time.perf_counter() - t0) * 1000, 1)}


def render_text(res: dict[str, Any]) -> str:
    """Compact inline text for agents (MCP grep_notes, CLI default view)."""
    head = (f"grep {res['pattern']!r}: {res['total_matches']} matches in "
            f"{res['total_notes']} notes")
    if res["shown_notes"] < res["total_notes"]:
        head += f" (showing {res['shown_notes']})"
    out = [head]
    for nt in res["notes"]:
        date = f" ({nt['date']})" if nt.get("date") else ""
        out.append(f"\n## {nt['title']}{date} · {nt['path']} · {nt['matches']} matches")
        for row in nt["lines"]:
            for b in row.get("before", []):
                out.append(f"  {b['line']}- {b['text']}")
            out.append(f"  {row['line']}: {row['text']}")
            for a in row.get("after", []):
                out.append(f"  {a['line']}- {a['text']}")
        if nt.get("more_lines"):
            out.append(f"  … +{nt['more_lines']} more matching lines (read the note for all)")
    if res.get("hint"):
        out.append(f"\n{res['hint']}")
    return "\n".join(out)


# ------------------------------------------------------------- read range
def note_rel(engine: "Engine", path: str) -> str:
    """Normalize a user/agent-supplied note path to the indexed POSIX form
    (NFC, forward slashes, '.md' optional)."""
    p = nfc((path or "").strip().replace("\\", "/")).lstrip("/")
    if not p:
        raise GrepError("노트 경로가 비어 있습니다")
    if engine.store.get_doc_by_path(p) is None and engine.store.get_doc_by_path(p + ".md"):
        p = p + ".md"
    return p


def read_lines(engine: "Engine", path: str, start: int = 1, end: int | None = None,
               max_lines: int = 400, indexed_only: bool = True) -> dict[str, Any]:
    """Lines [start, end] (1-based, inclusive) of a note's raw text.

    `indexed_only` (default) refuses notes the index does not hold · the
    privacy opt-out (`lemory: false`), excluded folders and files outside the
    include globs stay unreadable through this verb, exactly as for grep."""
    rel = note_rel(engine, path)
    doc = engine.store.get_doc_by_path(rel)
    if doc is None and indexed_only:
        err = GrepError(f"색인된 노트가 아닙니다: {path} · 경로를 grep/search 결과에서 그대로 쓰거나, "
                        "새 노트라면 lemory index 후 다시 읽으세요")
        err.status = 404
        raise err
    raw = _read_raw(engine, rel)
    # opted out (`lemory: false`) since the last index: refuse exactly as grep
    # skips it · this verb feeds the deep-ask loop, whose text goes to a model
    if raw is None or _opted_out(raw[:8192]):
        err = GrepError(f"노트를 읽을 수 없습니다: {path}")
        err.status = 404
        raise err
    lines = split_lines(raw)
    total = len(lines)
    start = max(1, int(start or 1))
    max_lines = max(1, min(int(max_lines or 400), 2000))
    last = total if end is None else max(start, min(int(end), total))
    truncated = False
    if last - start + 1 > max_lines:
        last = start + max_lines - 1
        truncated = True
    body = lines[start - 1:last] if start <= total else []
    out: dict[str, Any] = {
        "path": rel, "title": doc.title if doc else rel.rsplit("/", 1)[-1].removesuffix(".md"),
        "total_lines": total, "start": start, "end": start + len(body) - 1 if body else start - 1,
        "lines": body, "truncated": truncated,
    }
    if truncated:
        out["hint"] = (f"{max_lines}줄까지만 보여 줍니다 · start={last + 1}부터 이어 읽으세요 "
                       f"(continue with start={last + 1})")
    elif start > total:
        out["hint"] = f"노트는 {total}줄입니다 · start를 {max(1, total)} 이하로 주세요"
    return out


_PRIVATE_RE = re.compile(r"^lemory\s*:\s*[\"']?(false|no|off)[\"']?\s*$", re.IGNORECASE | re.MULTILINE)


def _opted_out(head: str) -> bool:
    """`lemory: false` (or no/off) in the frontmatter block of `head`."""
    head = head.lstrip("﻿")
    if not head.startswith("---"):
        return False
    end = head.find("\n---", 3)
    fm = head[3:end] if end > 0 else head[:4096]
    return bool(_PRIVATE_RE.search(fm))


def note_private(engine: "Engine", rel: str) -> bool:
    """True for a vault file the indexer would never expose: under an
    excluded folder (.obsidian, .lemory, …) or carrying `lemory: false` in
    its frontmatter. Cheap (reads the frontmatter block only)."""
    parts = nfc(rel.replace("\\", "/")).split("/")
    if any(p in engine.cfg.exclude_dirs for p in parts[:-1]):
        return True
    try:
        target = engine.safe_path(rel)
        with open(target, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except (OSError, ValueError):
        return False
    return _opted_out(head)


def note_links(engine: "Engine", path: str) -> dict[str, Any]:
    """Outgoing and incoming links of an indexed note (wiki / mention /
    entity / sem), strongest first."""
    rel = note_rel(engine, path)
    det = engine.store.doc_detail(rel)
    if det is None:
        err = GrepError(f"색인된 노트가 아닙니다: {path}")
        err.status = 404
        raise err

    def rows(xs):
        return [{"path": x["path"], "title": x["title"], "kind": x["kind"]} for x in xs]

    return {"path": rel, "title": det["title"], "out": rows(det["links_out"]),
            "in": rows(det["links_in"])}
