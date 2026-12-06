"""Hybrid retrieval: dense vectors + BM25 fused with RRF, then knowledge-graph
expansion over note links (wikilinks / unlinked mentions / entities).

Everything here is local and LLM-free, so search is fast (<50ms after the
query embedding) and costs one embedding call per query (cached).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..storage import ChunkHit, Store
from .temporal import end_of_day, parse_temporal, recency_weight, reference_time

if TYPE_CHECKING:
    from ..config import LemoryConfig
    from ..engine import Engine

_WORD_RE = re.compile(r"[a-z0-9가-힣]+")

# generic words that shouldn't count as title evidence
_STOP = {
    "the", "a", "an", "of", "and", "or", "in", "on", "for", "to", "is", "are",
    "was", "were", "what", "which", "who", "whom", "whose", "when", "where",
    "why", "how", "did", "do", "does", "many", "much", "with", "from", "by",
    "at", "as", "that", "this", "it", "its", "be", "been", "not", "no",
}


def _tokens(s: str) -> set[str]:
    return {t for t in _WORD_RE.findall(s.lower()) if t not in _STOP and len(t) > 1}


def _covers(title_tokens: set[str], q_tokens: set[str]) -> bool:
    """Every title token appears in the query · allowing a short trailing
    suffix on the query side so Korean 조사 ('김지수가') still matches the
    title token ('김지수')."""
    return all(
        any(qt == tt or (qt.startswith(tt) and len(qt) <= len(tt) + 2) for qt in q_tokens)
        for tt in title_tokens
    )


@dataclass
class SearchResult:
    hits: list[ChunkHit]
    # debug/eval details
    fused: dict[int, float] = field(default_factory=dict)
    expanded_docs: list[int] = field(default_factory=list)
    # per-chunk provenance (canonical chunk id -> legs that surfaced or
    # boosted it: vector / bm25 / morph / temporal / graph / rerank / title)
    # · read-only bookkeeping, ranking never looks at it
    signals: dict[int, set[str]] = field(default_factory=dict)
    # the typo-repaired lexical query, when repair changed anything
    corrected: str | None = None


# khoj-style scoping operators: `tag:프로젝트 folder:회의록 예산 결정` restricts
# retrieval before ranking. Values with spaces are quoted: tag:"프로젝트 A".
#
# `type:`/`case:`/`status:`/`topic:` scope on frontmatter instead of the path ·
# the agent-memory axis (typed fragments, work threads). They are ordinary
# operators, so the same scoping works in the CLI, the web search box and MCP
# recall() without a second retrieval path.
FIELD_OPS = ("type", "case", "status", "topic")
# explicit time-range scoping (Hindsight's temporal retrieval strategy as an
# operator): after:/before: (since:/until: synonyms) accept YYYY, YYYY-MM or
# YYYY-MM-DD and filter on doc_date — frontmatter date, filename date, or
# mtime, same priority the recency machinery already uses
DATE_OPS = ("after", "before", "since", "until")
_OPERATOR_RE = re.compile(
    r'(?:^|\s)(tag|folder|path|type|case|status|topic|after|before|since|until)'
    r'\s*:\s*(?:"([^"]+)"|(\S+))',
    re.IGNORECASE,
)
# escape hatch from cfg.default_scope for a single query: `scope:all 질문`
# (or 전체: prefix) searches the whole vault without touching settings
_SCOPE_ALL_RE = re.compile(r"(?:^|\s)(?:scope\s*:\s*all|전체\s*:)(?=\s|$)",
                           re.IGNORECASE)


def parse_operators(query: str) -> tuple[str, list[str], list[str], dict[str, list[str]]]:
    """Split scoping operators out of a query.

    Returns (clean_query, tags, folders, fields). Multiple tags AND together;
    multiple folders OR together (two disjoint folders can never AND). `path:`
    is a synonym for `folder:`. `fields` maps a frontmatter key to its accepted
    values (values within a key OR, keys AND)."""
    tags: list[str] = []
    folders: list[str] = []
    fields: dict[str, list[str]] = {}

    def _grab(m: re.Match) -> str:
        op = m.group(1).lower()
        val = (m.group(2) or m.group(3)).strip()
        if op == "tag":
            val = val.lstrip("#")
        if val:
            if op in FIELD_OPS or op in DATE_OPS:
                fields.setdefault(op, []).append(val)
            elif op == "tag":
                tags.append(val)
            else:
                folders.append(val)
        return " "

    clean = _OPERATOR_RE.sub(_grab, query).strip()
    return clean, tags, folders, fields


_DATE_FMT_RE = re.compile(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$")


def _parse_op_date(val: str, roll_end: bool = False) -> float | None:
    """YYYY / YYYY-MM / YYYY-MM-DD → epoch. With roll_end, the timestamp of
    the NEXT unit start · bounds are period-inclusive, so `before:2026-07`
    keeps July and drops August onward, and `after:2026-07 before:2026-07`
    selects exactly July."""
    m = _DATE_FMT_RE.match(val.strip().replace(".", "-").replace("/", "-"))
    if not m:
        return None
    from datetime import datetime as _dt
    y, mo, d = int(m.group(1)), m.group(2), m.group(3)
    try:
        if d is not None:
            t = _dt(y, int(mo), int(d))
            if roll_end:
                from datetime import timedelta
                t += timedelta(days=1)
        elif mo is not None:
            mi = int(mo)
            t = (_dt(y + 1, 1, 1) if roll_end and mi == 12
                 else _dt(y, mi + 1, 1) if roll_end else _dt(y, mi, 1))
        else:
            t = _dt(y + 1, 1, 1) if roll_end else _dt(y, 1, 1)
    except ValueError:
        return None
    return t.timestamp()


def _pop_date_range(fields: dict[str, list[str]]) -> tuple[float | None, float | None] | None:
    """Extract after/before (since/until) from parsed fields. Returns
    (start_ts, end_ts) — either side may be None — or None when absent.
    Multiple bounds tighten (latest start, earliest end)."""
    start = end = None
    for key in ("after", "since"):
        for v in fields.pop(key, []):
            ts = _parse_op_date(v)
            if ts is not None:
                start = ts if start is None else max(start, ts)
    for key in ("before", "until"):
        for v in fields.pop(key, []):
            ts = _parse_op_date(v, roll_end=True)
            if ts is not None:
                end = ts if end is None else min(end, ts)
    return (start, end) if (start is not None or end is not None) else None


def rrf_fuse(
    ranked_lists: list[tuple], rrf_k: int
) -> dict[int, float]:
    """Weighted reciprocal-rank fusion. ranked_lists: [(hits, weight)] or
    [(hits, weight, group)]. Lists that share a non-None `group` are ONE
    ballot: a chunk takes its best contribution among them, not the sum ·
    two phrasings of the same lexical query (the typo-repaired variant) are
    the same evidence and must not vote twice."""
    scores: dict[int, float] = {}
    grouped: dict[object, dict[int, float]] = {}
    for entry in ranked_lists:
        hits, weight = entry[0], entry[1]
        group = entry[2] if len(entry) > 2 else None
        if group is None:
            for rank, (cid, _score) in enumerate(hits):
                scores[cid] = scores.get(cid, 0.0) + weight / (rrf_k + rank + 1)
            continue
        best = grouped.setdefault(group, {})
        for rank, (cid, _score) in enumerate(hits):
            c = weight / (rrf_k + rank + 1)
            if c > best.get(cid, 0.0):
                best[cid] = c
    for best in grouped.values():
        for cid, c in best.items():
            scores[cid] = scores.get(cid, 0.0) + c
    return scores


_ASCII_WORD_RE = re.compile(r"[A-Za-z]{4,}")
_HANGUL_WORD_RE = re.compile(r"[가-힣]{3,}")


def _edit_distance_capped(a: str, b: str, cap: int) -> int:
    """Levenshtein with early exit once the distance must exceed cap."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
            best = min(best, cur[-1])
        if best > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _dl_distance_capped(a: str, b: str, cap: int) -> int:
    """Damerau-Levenshtein (adjacent transposition = 1 op) with cap exit.

    For Hangul the unit is the SYLLABLE · a fat-finger swap ('메이플' →
    '메플이') is one operation, matching how Korean typos actually happen;
    plain Levenshtein would charge 2 and push real typos past the cap."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev2: list[int] | None = None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            d = min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb))
            if (prev2 is not None and i > 1 and j > 1
                    and ca == b[j - 2] and a[i - 2] == cb):
                d = min(d, prev2[j - 2] + 1)
            cur.append(d)
            best = min(best, d)
        if best > cap:
            return cap + 1
        prev2, prev = prev, cur
    return prev[-1]


# first syllables of Korean particles (조사) and verb/adjective endings (어미):
# an unknown surface word = known stem + a 1-3 syllable tail starting with one
# of these is an INFLECTED word, not a typo ('침대의', '도입했을',
# '원산지인가요'). Without this guard the corrector rewrote most Korean
# questions toward a near-spelled indexed word ('침대의' -> '현대의'),
# measured on 229/296 Ko-StrategyQA and 68/120 lme_ko dev queries.
_KO_TAIL_START = set("은는이가을를의에와과도만로으랑하했한할해된되됐돼인일였었까부보처께서야요나지고며면던든게기니냐죠습입적들시셨세")


def lexical_len_scale(n_tokens: int, ref: float) -> float:
    """Lexical-ballot multiplier for a query of `n_tokens` content tokens:
    n_tokens / ref clamped to [0.5, 2] (1.0 when ref <= 0 or no tokens)."""
    if ref <= 0 or n_tokens <= 0:
        return 1.0
    return min(2.0, max(0.5, n_tokens / ref))


def _inflected_known(store: Store, word: str) -> bool:
    for cut in (1, 2, 3):
        stem = word[:-cut]
        if len(stem) < 2:
            break
        if word[-cut] in _KO_TAIL_START and store.token_known(stem):
            return True
    return False


def correct_typos(store: Store, query: str, stem_guard: bool = False) -> str:
    """Local did-you-mean: replace query words that match nothing in the index
    with the closest indexed term. Purely lexical and offline · the vector leg
    is left on the raw query, which embeddings already handle; this repairs
    the BM25/title-boost legs.

    ASCII words: Levenshtein (distance 1, or 2 for longer words).
    Hangul words: syllable-level Damerau-Levenshtein · an adjacent-syllable
    swap ('메이플스토리' 오타 '메이플스퇴리/메이플스토리' 류) is 1 op · over
    the indexed Hangul vocabulary. Both paths only ever touch words the index
    has never seen, so correct queries are never rewritten.

    Replacements are collected as (start, end) spans over the ORIGINAL query
    and applied once, so a correction can never land inside a different word
    that merely shares a substring (an unbounded str.replace would rewrite
    the first occurrence anywhere, corrupting a longer indexed run)."""
    buckets = store.lexicon_buckets()
    repls: list[tuple[int, int, str]] = []

    for m in _ASCII_WORD_RE.finditer(query):
        word = m.group(0)
        lower = word.lower()
        if store.token_known(lower):
            continue
        cap = 1 if len(lower) <= 5 else 2
        best, best_key = None, (cap + 1, 0)
        # first-char bucket, not the full mixed vocabulary: on a Korean vault
        # the lexicon holds ~350k Hangul terms too, and a linear scan per
        # unknown ASCII word would walk all of them
        for term, doc_count in buckets.get(lower[0], ()):
            if abs(len(term) - len(lower)) > cap or not term[0].isascii():
                continue
            d = _edit_distance_capped(lower, term, cap)
            if d <= cap and (d, -doc_count) < (best_key[0], -best_key[1]):
                best, best_key = term, (d, doc_count)
        if best:
            repls.append((m.start(), m.end(), best))

    for m in _HANGUL_WORD_RE.finditer(query):
        word = m.group(0)
        if store.token_known(word):
            continue
        if stem_guard and _inflected_known(store, word):
            continue
        if stem_guard and m.start() > 0 and query[m.start() - 1].isascii() \
                and query[m.start() - 1].isalnum():
            # the Hangul run glued to a Latin word or number ('Tom이었어',
            # 'GPT였습니다', '3시였어') is that word's 조사/어미, not a word of
            # its own: repairing it rewrote 'Tom이었어' to 'Tom이어'
            continue
        cap = 1 if len(word) <= 4 else 2
        best, best_key = None, (cap + 1, 0)
        # candidates: same first char (full cap), or same SECOND char for
        # first-syllable typos — those are single-character events, so the
        # wider bucket is held to distance 1 (letting it use the full cap
        # rewrote valid-but-unindexed words and cost KorQuAD precision)
        seen: set[str] = set()
        pools = [(buckets.get(word[0], ()), cap)]
        if len(word) >= 2:
            pools.append((buckets.get("\x02" + word[1], ()), 1))
        for pool, pool_cap in pools:
            for term, doc_count in pool:
                if term in seen:
                    continue
                seen.add(term)
                if abs(len(term) - len(word)) > pool_cap or not _HANGUL_RE.search(term):
                    continue
                d = _dl_distance_capped(word, term, pool_cap)
                if d <= pool_cap and (d, -doc_count) < (best_key[0], -best_key[1]):
                    best, best_key = term, (d, doc_count)
        if best and best != word:
            repls.append((m.start(), m.end(), best))

    if not repls:
        return query
    repls.sort()
    out: list[str] = []
    i = 0
    for start, end, replacement in repls:
        if start < i:  # overlapping span (shouldn't happen across disjoint
            continue    # char classes) — keep the earlier correction
        out.append(query[i:start])
        out.append(replacement)
        i = end
    out.append(query[i:])
    return "".join(out)


def hybrid_search(
    engine: "Engine",
    query: str,
    k: int = 8,
    graph: bool | None = None,
    mode: str = "hybrid",  # 'hybrid' | 'fast' | 'vector' | 'bm25'
    expand: bool | None = None,
    rerank: bool | None = None,
    fields: dict[str, list[str]] | None = None,
    tags: list[str] | None = None,
    folders: list[str] | None = None,
    now: float | None = None,
    heads: int | None = None,
) -> SearchResult:
    """Hybrid retrieval (see _search_once for the single-query pipeline).

    RETRIEVAL-3, hybrid mode only: a question with aggregate / ordering /
    comparison intent ('몇 번', '총', 'which came first', 'A보다 B',
    intent.aggregate_intent) has its evidence spread over several notes.
    * breadth (cfg.aggregate_note_cap): such a question spends its k slots on
      more distinct notes (per-note cap lowered, no chat-size scaling);
    * multi-query (cfg.multi_query): deterministic sub-queries (both sides
      of 'A or B' / 'A보다 B' / 'A와 B 중', each item of an inline list,
      quoted names; intent.sub_queries) are searched too and fused with the
      original by RRF · the original keeps the larger weight, so a
      sub-query only ADDS candidates it ranks highly.
    `heads` (breadth only): how many leading slots are note-diverse; the
    rest go to further chunks of the notes found (ask() widens k for this).
    Single-fact questions take the unchanged path."""
    cfg = engine.cfg
    intent = None
    if mode == "hybrid" and (getattr(cfg, "multi_query", False)
                             or int(getattr(cfg, "aggregate_note_cap", 0) or 0) > 0):
        from .intent import aggregate_intent

        intent = aggregate_intent(parse_operators(query)[0])
    if intent is None:
        return _search_once(engine, query, k=k, graph=graph, mode=mode, expand=expand,
                            rerank=rerank, fields=fields, tags=tags, folders=folders,
                            now=now)
    note_cap = int(getattr(cfg, "aggregate_note_cap", 0) or 0) or None
    if heads is None and note_cap:
        # search results: most slots note-diverse, the tail left to further
        # turns of the notes found so the evidence turn itself stays in view
        frac = float(getattr(cfg, "aggregate_search_heads", 1.0) or 0.0)
        if 0.0 < frac < 1.0:
            heads = max(1, math.ceil(k * frac))
    subs: list[str] = []
    if getattr(cfg, "multi_query", False):
        from .intent import sub_queries

        clean, *_ = parse_operators(query)
        ops = query[len(clean):] if query.startswith(clean) else ""
        subs = [sq + ops for sq in
                sub_queries(clean, int(getattr(cfg, "multi_query_max", 3) or 3))]
    kw = dict(graph=graph, mode=mode, expand=expand, rerank=rerank, fields=fields,
              tags=tags, folders=folders, now=now, note_cap=note_cap)
    if not subs:
        return _search_once(engine, query, k=k, heads=heads, **kw)
    depth = max(2 * k, 20)
    # the fused runs are deeper than k: keep the same note-diverse share
    deep_heads = None if heads is None else math.ceil(heads * depth / max(1, k))
    runs = [(_search_once(engine, query, k=depth, heads=deep_heads, **kw), 1.0)]
    w_sub = float(getattr(cfg, "multi_query_weight", 0.6))
    for sq in subs:
        runs.append((_search_once(engine, sq, k=depth, heads=deep_heads, **kw), w_sub))
    return _fuse_runs(engine, runs, k, note_cap, heads)


def _fuse_runs(engine: "Engine", runs: list[tuple["SearchResult", float]], k: int,
               note_cap: int | None, heads: int | None = None) -> SearchResult:
    """RRF over complete hybrid rankings (original + sub-queries), then the
    per-note cap again (note_cap for the first `heads` slots, the normal cap
    after). Hits keep their ChunkHit objects; score = fused."""
    cfg = engine.cfg
    score: dict[int, float] = {}
    meta: dict[int, ChunkHit] = {}
    signals: dict[int, set[str]] = {}
    for i, (res, w) in enumerate(runs):
        for r, h in enumerate(res.hits):
            score[h.chunk_id] = score.get(h.chunk_id, 0.0) + w / (cfg.rrf_k + r + 1)
            meta.setdefault(h.chunk_id, h)
            signals.setdefault(h.chunk_id, set()).update(res.signals.get(h.chunk_id, set()))
            if i > 0:  # runs[0] is the original query
                signals[h.chunk_id].add("subquery")
    hits: list[ChunkHit] = []
    per_doc: dict[int, int] = {}
    ranked = sorted(score.items(), key=lambda x: -x[1])
    n_heads = k if (note_cap is None or heads is None) else max(0, min(k, heads))
    phases = [(n_heads, note_cap or cfg.per_doc_cap), (k, max(cfg.per_doc_cap, note_cap or 0))]
    taken: set[int] = set()
    for limit, cap in phases:
        for cid, sc in ranked:
            if len(hits) >= limit:
                break
            h = meta[cid]
            if cid in taken or per_doc.get(h.doc_id, 0) >= cap:
                continue
            taken.add(cid)
            per_doc[h.doc_id] = per_doc.get(h.doc_id, 0) + 1
            h.score = sc
            hits.append(h)
    base = runs[0][0]
    return SearchResult(hits=hits, fused=score, expanded_docs=base.expanded_docs,
                        signals=signals, corrected=base.corrected)


def _search_once(
    engine: "Engine",
    query: str,
    k: int = 8,
    graph: bool | None = None,
    mode: str = "hybrid",  # 'hybrid' | 'fast' | 'vector' | 'bm25'
    expand: bool | None = None,
    rerank: bool | None = None,
    fields: dict[str, list[str]] | None = None,
    tags: list[str] | None = None,
    folders: list[str] | None = None,
    now: float | None = None,
    note_cap: int | None = None,
    heads: int | None = None,
) -> SearchResult:
    """`note_cap` (breadth, aggregate questions): the first `heads` result
    slots (None = all k) hold at most note_cap chunks per note, without the
    chat-size cap scaling; any slots after them are filled in fused order
    under the normal cap (depth inside the notes already found).

    `now` is the reference time (epoch seconds) relative dates and recency
    resolve against; None = temporal.reference_time(engine) (an Engine.as_of
    block, the engine's `now` hook, else the wall clock).

    `tags`/`folders`/`fields` are structured scope (same semantics as the
    `tag:`/`folder:`/`type:`/`after:` operators, merged with any parsed from
    the query text) · callers with user-typed folder names never have to
    round-trip them through query syntax.

    mode='fast' is the production lexical path (EchoVault-class latency):
    every zero-cost ranking signal · operators, typo repair, Hangul-bigram
    BM25, recency, title boost, usage prior, per-doc diversity · but no query
    embedding, no graph walk, no reranker. Sub-millisecond, for as-you-type
    search surfaces. 'vector'/'bm25' remain pure single-leg ablations."""
    cfg: "LemoryConfig" = engine.cfg
    store: Store = engine.store
    use_graph = cfg.graph_expansion if graph is None else graph
    use_expand = (cfg.query_expansion if expand is None else expand) and mode == "hybrid"
    use_rerank = (cfg.rerank if rerank is None else rerank) and mode == "hybrid"

    # scoping operators (`tag:x folder:y ...`) restrict retrieval to a doc
    # subset. Parsed in every mode so `tag:회의록 예산` behaves the same in
    # vector/bm25 ablations as in hybrid. Caller-supplied `fields` (MCP
    # recall's explicit arguments) merge with any parsed from the query text ·
    # a case id with spaces never has to survive a round trip through a query
    # string.
    allowed_docs: set[int] | None = None
    from .hangul import is_chosung_query, nfc

    query = nfc(query)  # NFD input (macOS) must match NFC-normalized index text
    clean, op_tags, op_folders, op_fields = parse_operators(query)
    for key, vals in (fields or {}).items():
        op_fields.setdefault(key, []).extend(vals)
    op_tags.extend(t for t in (tags or []) if t and t.strip())
    op_folders.extend(f for f in (folders or []) if f and f.strip())
    date_range = _pop_date_range(op_fields)
    if not (op_tags or op_folders or op_fields or date_range) and cfg.default_scope:
        # Cerebras-projects-style default scope: cfg.default_scope (same
        # operator syntax) applies when the query itself is unscoped.
        # Explicit operators in the query always win; `scope:all` (or 전체:)
        # searches the whole vault for one query without touching config.
        if _SCOPE_ALL_RE.search(query):
            query = _SCOPE_ALL_RE.sub(" ", query).strip()
        else:
            _, op_tags, op_folders, op_fields = parse_operators(cfg.default_scope)
            date_range = _pop_date_range(op_fields)
    now_ts = float(now) if now is not None else reference_time(engine)
    if getattr(cfg, "asof_cutoff", False):
        # as-of cut-off (off by default: real vaults hold future-dated plans
        # and calendar entries): notes dated after the reference DAY are
        # invisible, as if the question were asked back then. Only narrows
        # the scope when it actually excludes something, so a live vault
        # keeps the unscoped retrieval depth.
        cut = end_of_day(now_ts)
        dates_all = store.doc_dates()
        late = {d for d, ts in dates_all.items() if ts >= cut}
        if late:
            asof_docs = set(dates_all) - late
            if not asof_docs:
                return SearchResult(hits=[])
            date_range = date_range or (None, None)
            _asof_allowed = asof_docs
        else:
            _asof_allowed = None
    else:
        _asof_allowed = None
    if op_tags or op_folders or op_fields or date_range:
        if op_tags or op_folders or op_fields:
            allowed_docs = store.docs_matching(op_tags, op_folders, op_fields)
            if not allowed_docs:
                return SearchResult(hits=[])
        if date_range is not None:
            # time-range leg: filter on doc_date (frontmatter date > filename
            # date > mtime — the recency machinery's own priority order)
            lo, hi = date_range
            dates_all = store.doc_dates()
            in_range = {d for d, ts in dates_all.items()
                        if (lo is None or ts >= lo) and (hi is None or ts < hi)}
            if _asof_allowed is not None:
                in_range &= _asof_allowed
            allowed_docs = in_range if allowed_docs is None else (allowed_docs & in_range)
            if not allowed_docs:
                return SearchResult(hits=[])
        if clean != query:  # operators came from the query text · strip them
            query = clean
        if not query:
            # bare filter ("tag:회의록" · "after:2026-07") = scoped listing
            return _filtered_listing(store, allowed_docs, k)

    if _asof_allowed is not None and allowed_docs is None:
        allowed_docs = _asof_allowed

    # chosung-only query ('ㅎㅇㄹ'): nobody writes initial consonants in note
    # text, so the lexical/vector legs can only return noise · resolve it
    # against note titles (and aliases) by initial consonants instead
    if is_chosung_query(query):
        return _chosung_title_hits(store, query, k, allowed_docs)

    # local typo repair: the lexical legs (BM25, title boost) die on typos the
    # embedding leg shrugs off; correcting only unknown words is safe because
    # a word that matches the index is never touched
    lex_query = query
    if mode in ("hybrid", "fast") and cfg.typo_correction:
        lex_query = correct_typos(store, query,
                                  stem_guard=bool(getattr(cfg, "typo_stem_guard", False)))

    corrected = lex_query if lex_query != query else None

    # qmd-style query expansion: search each LLM-generated variant too, and
    # fuse everything — variants recover vocabulary the note uses but the
    # user's phrasing doesn't. Variants get lower fusion weight than the
    # original query.
    queries = [(query, 1.0, "both")]
    if lex_query != query:
        # corrected text repairs the lexical leg only — no extra embedding call
        queries.append((lex_query, 0.9, "bm25"))
    if mode in ("hybrid", "fast") and getattr(cfg, "rename_aliases", False):
        # a renamed thing: notes written before the rename use the old name
        # (retrieval/renames.py · stated renames only, zero LLM)
        from .renames import alias_variants, rename_pairs

        for variant in alias_variants(lex_query, rename_pairs(store)):
            queries.append((variant, float(cfg.rename_alias_weight), "both"))
    if use_expand:
        for variant in expand_query(engine, query, cfg.expansion_variants):
            queries.append((variant, 0.6, "both"))

    # two boilerplate gates, computed once. all_common (strict: every token
    # indexed AND common) drives the BM25 damp below. The informativeness
    # re-rank of the vector leg uses the looser gate (unindexed paraphrase
    # tokens allowed), since it only breaks near-ties by rare content and a
    # missing-from-index token can't discriminate the vector leg either way.
    all_common = mode == "hybrid" and _all_tokens_common(store, lex_query)
    info_gate = mode == "hybrid" and (
        all_common or _no_discriminative_indexed_token(store, lex_query))
    info_prior = cfg.informativeness_prior if info_gate else 0.0
    info_term_doc = store.chunk_doc_freq() if info_prior > 0 else {}
    # rare = a term in at most ~0.8% of chunks (a specific event, not a topic);
    # floor 2 keeps tiny vaults from calling everything rare.
    info_ceiling = max(2.0, 0.008 * max(1, store.chunk_count()))

    qv = None
    # (kind, hits, weight, ballot group or None)
    tagged_lists: list[tuple[str, list[tuple[int, float]], float, str | None]] = []
    vec_hits: list[tuple[int, float]] = []
    bm25_hits: list[tuple[int, float]] = []
    nested_alias: dict[int, int] = {}
    for q_text, weight, legs in queries:
        v_hits: list[tuple[int, float]] = []
        b_hits: list[tuple[int, float]] = []
        # scoped queries over-fetch: the filter discards candidates, so the
        # legs must dig deeper to keep k results inside the scope
        depth = 4 if allowed_docs is not None else 1
        if mode in ("hybrid", "vector") and legs != "bm25":
            try:
                v = engine.embed_query_cached(q_text)
            except RuntimeError:
                # keyless: no embedding provider — the lexical leg carries the
                # search (BM25 + typo repair + boosts + operators still work)
                v = None
            if v is not None:
                if q_text == query:
                    qv = v
                v_hits = store.vector_search(v, cfg.k_vector * depth)
        if mode in ("hybrid", "fast", "bm25"):
            b_hits = store.bm25_search(q_text, cfg.k_bm25 * depth)
        m_hits: list[tuple[int, float]] = []
        if mode in ("hybrid", "fast") and legs != "vector" and cfg.w_morph > 0:
            from . import morph as _morph

            m_terms = _morph.query_terms(engine, q_text)
            if m_terms:
                m_hits = store.morph_search(m_terms, cfg.k_bm25 * depth)
        # informativeness re-rank runs on the RAW vector leg (before burst
        # chunks are aliased away), so a fact-bearing burst rises and carries
        # its packed sibling up through canonicalization.
        if info_prior > 0 and v_hits:
            v_hits = _apply_informativeness(
                store, v_hits, info_prior, info_term_doc, info_ceiling)
        # multi-granularity: focused burst chunks act as rank boosters for
        # their packed sibling, never as extra fusion tickets — see
        # _canonicalize_nested_leg for the measured failure modes of the
        # alternatives. One alias cache per search: legs and query variants
        # agree on canonical ids by construction.
        v_hits = _canonicalize_nested_leg(store, v_hits, nested_alias)
        b_hits = _canonicalize_nested_leg(store, b_hits, nested_alias)
        m_hits = _canonicalize_nested_leg(store, m_hits, nested_alias)
        if m_hits and b_hits:
            # strictly additive: the morpheme leg only RECALLS chunks the
            # bigram leg missed · it never re-ranks the bigram leg's own finds,
            # so a wrong split ('전세계약' → 전/세계/약) cannot displace a hit
            b_ids = {c for c, _ in b_hits}
            m_hits = [(c, s) for c, s in m_hits if c not in b_ids]
        if q_text == query:
            vec_hits, bm25_hits = v_hits, b_hits
        # the typo-repaired text is the SAME lexical question re-spelled: with
        # cfg.lexical_variant_ballot it shares the original's BM25 ballot
        # (best rank wins) instead of casting a second one. Summed, the
        # lexical side voted ~1.7x on most Korean queries (inflected words
        # read as 'unknown' and trigger repair), burying confident dense hits.
        lex_group = ("lex" if (cfg.lexical_variant_ballot
                               and q_text in (query, lex_query)) else None)
        tagged_lists.append(("vec", v_hits, cfg.w_vector * weight, None))
        tagged_lists.append(("bm25", b_hits, cfg.w_bm25 * weight, lex_group))
        if m_hits:
            tagged_lists.append(("morph", m_hits, cfg.w_morph * weight, None))

    # temporal intent is parsed once, up front: vague recency ("요즘/최근")
    # steers the verbatim-pin CHOICE below, not just the post-fusion boost —
    # "요즘 X는 뭐야?"의 답은 정의상 최신 언급이므로, 커버리지가 비슷한
    # 후보끼리는 최신 세션이 핀을 가져가야 한다 (RoleMemQA update-type:
    # 옛 선호를 축자로 되풀이하는 함정 세션이 핀을 훔치는 실패를 고침).
    rec_ctx = None
    intent = None
    nominal_end = None  # the asked window's own end (before the record-lag extension)
    if mode in ("hybrid", "fast") and cfg.recency_boost > 0:
        intent = parse_temporal(query, now=now_ts)
        if intent.active and intent.range_start is None:
            dates_all = store.doc_dates()
            if dates_all:
                # the memory's present = its newest note (never later than the
                # wall clock): archival/resumed vaults keep timeline order
                anchor = min(now_ts, max(dates_all.values()))
                rec_ctx = (dates_all, anchor, cfg.recency_half_life_days,
                           cfg.recency_boost)
        # 4th retrieval leg (Hindsight's temporal arm, vault-sized): an
        # EXPLICIT window ("지난주에 뭐 했지", "5월 회의") generates its own
        # candidates · without this, a window note that neither the lexical
        # nor the semantic leg surfaced can never be recalled, no matter how
        # hard recency boosts what WAS found. Vague recency ("요즘") stays a
        # boost-only signal — every note would be a "candidate" for it.
        if intent.active and intent.range_start is not None and getattr(
                cfg, "temporal_open_end", False):
            # record lag: a note can only record an event at or AFTER it
            # happened, and conversation notes usually do so days later
            # ("지난달에 신발 닦았어" is said in THIS month's session). The
            # notes that can answer "what happened in W" are those dated from
            # W's start up to the moment of asking, not only those inside W.
            # The named window itself stays the stronger evidence on a tie:
            # its notes keep the full in-window boost, the lag part
            # [window end, today] gets half (measured: lag at full boost
            # lets today's note outrank yesterday's on '어제 ...'; ordering
            # the leg window-first instead lost dev recall).
            nominal_end = intent.range_end or now_ts
            intent.range_end = max(nominal_end, end_of_day(now_ts))
        if (cfg.w_temporal > 0 and intent.active
                and intent.range_start is not None):
            rank_by = str(getattr(cfg, "temporal_leg_rank", "recency"))
            by_relevance = rank_by == "relevance"
            if rank_by == "aggregate":
                from .intent import aggregate_intent as _agg

                by_relevance = _agg(query) is not None
            t_leg = _temporal_leg(store, intent.range_start,
                                  intent.range_end or now_ts, k, allowed=allowed_docs,
                                  qv=qv if by_relevance else None)
            if t_leg:
                tagged_lists.append(("temporal", t_leg, cfg.w_temporal, None))

    if mode == "vector":
        fused = {cid: 1.0 / (cfg.rrf_k + r + 1) for r, (cid, _) in enumerate(vec_hits)}
    elif mode == "bm25":
        fused = {cid: 1.0 / (cfg.rrf_k + r + 1) for r, (cid, _) in enumerate(bm25_hits)}
    elif mode == "fast":
        # lexical legs only (original + typo-corrected variant), pre-weighted;
        # the temporal leg costs no embedding, so fast mode keeps it too
        fused = rrf_fuse(
            [(hits, w, g) for kind, hits, w, g in tagged_lists
             if kind in ("bm25", "morph", "temporal")], cfg.rrf_k
        )
    else:
        # adaptive fusion: short keyword-ish queries (a name, a code, a couple
        # of nouns — no question words) are exact-match lookups where the
        # lexical leg is the reliable signal; full questions lean semantic.
        kw_boost = cfg.keyword_bm25_boost if _is_keyword_query(query) else 1.0
        # verbatim questions (phrased with the note's own words — reference-QA
        # style) also deserve a lexical lean: detected per query by how much of
        # the query's vocabulary the top BM25 chunks already cover. Paraphrased,
        # cross-lingual, or typo'd queries have low coverage and are unaffected.
        cov, cov_cid = 0.0, None
        bm25_damp = 1.0
        if kw_boost == 1.0 and bm25_hits:
            cov, cov_cid = _bm25_coverage(
                store, lex_query, bm25_hits, rec=rec_ctx, pin_gate=cfg.verbatim_pin_gate,
                min_tokens_ko=int(getattr(cfg, "verbatim_min_tokens_ko", 2)))
            if cov >= cfg.verbatim_gate:
                kw_boost = cfg.keyword_bm25_boost
            elif vec_hits and all_common:
                # every content token is corpus-boilerplate: the lexical
                # ranking is small-talk noise (measured on RoleMemQA chat
                # logs), so fusion leans on the semantic leg. Only when a
                # vector leg exists — keyless BM25-only installs unaffected.
                bm25_damp = cfg.common_bm25_damp
        # query-length-aware lexical weight: BM25's ranking is a sum of
        # per-term evidence, so a short question gives it one or two words to
        # rank on (term-frequency noise among every note on the topic) while
        # a long specific one gives it many independent matches; dense
        # similarity does not change character with length. The lexical
        # ballot is scaled by (content tokens / lexical_len_ref), clamped to
        # [0.5, 2]. Keyword lookups keep their own lean (exact-match intent).
        len_scale = 1.0
        if not _is_keyword_query(query):
            len_scale = lexical_len_scale(len(_coverage_tokens(lex_query)),
                                          float(getattr(cfg, "lexical_len_ref", 0) or 0))
        # the morpheme leg is lexical evidence too: it leans with BM25 on
        # keyword/verbatim queries and is damped with it on boilerplate ones
        lex_mult = kw_boost * bm25_damp * len_scale
        fused = rrf_fuse(
            [(hits, w * (lex_mult if kind in ("bm25", "morph") else 1.0), g)
             for kind, hits, w, g in tagged_lists],
            cfg.rrf_k,
        )
        if cov >= cfg.verbatim_pin_gate and bm25_hits:
            # the query recites a note nearly token-for-token: BM25's own
            # ordering is authoritative, and rank-interleaved fusion can only
            # corrupt it (a chunk that is mediocre in BOTH legs outscores a
            # decisive lexical top-1 under RRF, because RRF sees ranks, not
            # margins). Keep every dense candidate — but strictly below the
            # lexical list, as gap-fillers.
            for r, (cid, _) in enumerate(bm25_hits[: cfg.verbatim_pin_head or None]):
                fused[cid] = 2.0 + 1.0 / (1 + r)
            # ...and the chunk that actually COVERS the query outranks even
            # that head: a masked-entity identifier often lives at BM25 rank
            # 4-8 (common tokens outscore it), yet it is the one chunk the
            # query is quoting — pin it first, wherever BM25 ranked it
            if cov_cid is not None:
                fused[cov_cid] = 3.5

    if not fused:
        return SearchResult(hits=[])

    chunk_meta = store.get_chunks(fused.keys())

    # --- recency: "요새 내가 하던 그거 뭐였지?" — when the query signals time
    # (vague recency or an explicit window), newer notes get boosted and notes
    # inside the asked window get boosted hardest. MULTIPLICATIVE on the fused
    # score, so recency amplifies relevance instead of replacing it: a fresh
    # but irrelevant note stays below an on-topic one. Rule-based, zero API.
    # vague recency ("요즘/최근") is measured from the MEMORY's present, not
    # the wall clock: in an archival or resumed vault (chat imports, roleplay
    # logs) every note is months old, so wall-clock decay flattens to ~0 for
    # all of them and an OLD stale fact ties a NEWER update. Anchoring at the
    # newest note keeps the timeline's internal order; a live vault (newest
    # note ≈ today) is unchanged. Explicit windows ("지난주", "5월에") stay
    # wall-clock — they name absolute time. Measured on RoleMemQA update-type.
    if mode in ("hybrid", "fast") and intent is not None and intent.active:
        dates = rec_ctx[0] if rec_ctx else store.doc_dates()
        anchor = rec_ctx[1] if rec_ctx else now_ts
        doc_of = {cid: m.doc_id for cid, m in chunk_meta.items()}
        for cid in fused:  # values mutated in place; no keys added/removed
            ts = dates.get(doc_of.get(cid, -1), 0.0)
            if ts <= 0:
                continue
            if intent.range_start is not None:
                in_window = intent.range_start <= ts < (intent.range_end or now_ts)
                lag = nominal_end is not None and ts >= nominal_end
                factor = 1.0 + cfg.recency_boost * (
                    (1.25 if lag else 2.5) if in_window else 0.0)
            else:
                # gentler than the pin-choice weighting on purpose: the
                # corpus-wide multiplier rides on DIFFUSE relevance (every
                # session of a project matches its name), where a full-
                # strength 2x ceiling let brand-new small talk outrank a
                # 4-week-old decision whose relevance edge was 1.5x
                # (AgentMemQA decision-type). The PIN keeps full strength —
                # there recency chooses between candidates that all quote
                # the fact, which is exactly where it should be decisive.
                w = 0.6 * recency_weight(ts, anchor, cfg.recency_half_life_days)
                factor = 1.0 + cfg.recency_boost * w
            fused[cid] *= factor

    # --- title boost: a chunk from a note whose title matches query terms is
    # more likely the canonical source (Obsidian notes are entity-titled).
    # uses the typo-corrected text so a misspelled title still gets its boost
    q_tokens = _tokens(lex_query)
    # title_boost is additive, in units of the rrf_k=60 fusion scale it was
    # tuned on: keep its weight relative to a rank-1 ballot when rrf_k moves
    rrf_scale = 61.0 / (cfg.rrf_k + 1)
    if mode in ("hybrid", "fast") and q_tokens and cfg.title_boost > 0:
        for cid, meta in chunk_meta.items():
            t_tokens = _tokens(meta.title)
            # date-stamped titles ("2023-09-12 Meeting with Steph" — the
            # Obsidian daily-note pattern) should match on their WORDS: the
            # numeric stamp tokens are never in a natural question, and
            # requiring them silently exempted every dated note from the
            # boost. Numeric tokens still help when the query has them.
            word_tokens = {t for t in t_tokens if not t.isdigit()}
            check = word_tokens or t_tokens
            if check and _covers(check, q_tokens):
                fused[cid] += (cfg.title_boost * rrf_scale
                               * (len(check) / max(1, len(q_tokens))))

    # role prior (human–AI chats only): the user's own turn is where personal
    # facts, updates and decisions are stated; an assistant reply restating
    # them is longer and wins on similarity alone. A modest multiplicative
    # lift for 👤/📌 chunks, switched off when the question asks what the
    # assistant said ('you recommended…', '추천해 주셨죠?'). Human–human chats
    # and documents carry no role and are never touched.
    role_prior = float(getattr(cfg, "turn_role_prior", 0.0))
    if (mode in ("hybrid", "fast") and role_prior > 0
            and not asks_about_assistant(query)):
        for cid, meta in chunk_meta.items():
            if cid in fused and store.role_of(meta) in ("user", "pin"):
                fused[cid] *= 1.0 + role_prior

    # usage prior (opt-in, cfg.usage_prior=0 by default — see config.py for
    # why): multiplicative like recency, so it amplifies relevance only
    if mode in ("hybrid", "fast") and cfg.usage_prior > 0:
        stats = store.hit_stats()
        if stats:
            import math

            mx = math.log1p(max(h for h, _ in stats.values()))
            if mx > 0:
                for cid, meta in chunk_meta.items():
                    s = stats.get(meta.doc_id)
                    if s and cid in fused:
                        fused[cid] *= 1.0 + cfg.usage_prior * math.log1p(s[0]) / mx

    expanded_docs: list[int] = []
    if use_graph and mode == "hybrid" and qv is not None:
        # lexical evidence for expansion: a neighbor chunk that already ranks
        # in the BM25 list is query-relevant no matter what the (possibly
        # weak) embedder thinks of it — carries "적정 레벨"-style residual
        # keywords to the linked doc that holds the answer
        bm25_rank = {cid: r for r, (cid, _) in enumerate(bm25_hits)}
        expanded_docs = _graph_expand(engine, fused, chunk_meta, qv, bm25_rank)
        new_ids = [cid for cid in fused if cid not in chunk_meta]
        if new_ids:  # only fetch what expansion added, not everything again
            chunk_meta.update(store.get_chunks(new_ids))

    # reranking: a dedicated cross-encoder reranker (Qwen3-Reranker) when
    # configured — purpose-built relevance judgment, unlike generic-LLM
    # self-scoring which a small model does badly. Falls back to the
    # generic LLM rerank when only `rerank` is set.
    use_reranker = cfg.reranker and mode == "hybrid"
    if use_reranker and fused:
        _dedicated_rerank(engine, query, fused, chunk_meta)
    elif use_rerank and fused:
        _llm_rerank(engine, query, fused, chunk_meta)

    if allowed_docs is not None:
        fused = {
            cid: s for cid, s in fused.items()
            if (m := chunk_meta.get(cid)) is not None and m.doc_id in allowed_docs
        }

    signals: dict[int, set[str]] = {}
    leg_name = {"vec": "vector", "bm25": "bm25", "morph": "bm25", "temporal": "temporal"}
    for kind, hits_, _w, _g in tagged_lists:
        name = leg_name.get(kind, kind)
        if mode == "vector" and name != "vector":
            continue
        if mode in ("bm25", "fast") and name == "vector":
            continue
        for cid, _s in hits_:
            signals.setdefault(cid, set()).add(name)
            if kind == "morph":
                signals[cid].add("morph")
    if expanded_docs:
        exp = set(expanded_docs)
        for cid, meta in chunk_meta.items():
            if meta.doc_id in exp:
                signals.setdefault(cid, set()).add("graph")
    if (use_reranker or use_rerank) and fused:
        for cid, _ in sorted(fused.items(), key=lambda x: -x[1])[: cfg.rerank_top]:
            signals.setdefault(cid, set()).add("rerank")

    ranked = sorted(fused.items(), key=lambda x: -x[1])

    # per-doc cap keeps the context diverse (supermemory-style); baselines
    # ('vector'/'bm25' modes) stay pure rankings for honest comparison
    cap = cfg.per_doc_cap if mode in ("hybrid", "fast") else 10**9
    hits: list[ChunkHit] = []
    per_doc: dict[int, int] = {}
    # a long conversation note is many 'notes' worth of turns (a 100k-char
    # assistant session): its cap grows with its turn-chunk count
    scale = int(getattr(cfg, "chat_cap_scale", 0) or 0)
    n_chunks = store.doc_chunk_counts() if scale > 0 and cap < 10**9 else {}

    def _cap(meta: ChunkHit) -> int:
        if not n_chunks or not store.role_of(meta):
            return cap
        return cap + n_chunks.get(meta.doc_id, 0) // scale

    def _squash(t: str) -> str:
        return "".join(t.split())

    # breadth (aggregate questions): the first `heads` slots (all k when
    # None) take at most note_cap chunks per note · more distinct notes;
    # the remaining slots are filled in fused order under the normal cap
    phases: list[tuple[int, object]] = [(k, _cap)]
    if note_cap is not None and cap < 10**9:
        n_heads = k if heads is None else max(0, min(k, heads))
        phases = [(n_heads, lambda meta: note_cap), (k, _cap)]
    chosen: set[int] = set()
    for limit, cap_of in phases:
        if len(hits) >= limit:
            continue
        _select(ranked, chunk_meta, hits, per_doc, chosen, limit, cap_of,
                cap < 10**9, _squash)
    _focus_sections(store, query, hits, signals)
    return SearchResult(hits=hits, fused=fused, expanded_docs=expanded_docs,
                        signals=signals, corrected=corrected)


def _select(ranked, chunk_meta, hits, per_doc, chosen, limit, cap_of,  # noqa: ANN001
            capped: bool, _squash) -> None:  # noqa: ANN001
    """Append fused-order chunks to `hits` until `limit`, under the per-note
    cap `cap_of(meta)` (in-place; `chosen` = chunk ids already taken)."""
    for cid, score in ranked:
        if len(hits) >= limit:
            break
        if cid in chosen:
            continue
        meta = chunk_meta.get(cid)
        if meta is None:
            continue
        if not capped:
            chosen.add(cid)
            meta.score = score
            hits.append(meta)
            continue
        # multi-granularity notes index a focused burst chunk INSIDE a packed
        # chunk; spending two result slots on nested text starves other docs
        # (measured: two-hop full-support dropped when both granularities of
        # one note made top-8). Same-doc containment → one slot: a subset
        # adds nothing (skip), a superset replaces the subset at its rank.
        # Leg aliasing already collapses most burst pairs upstream — this is
        # the safety net for the un-aliasable ones (hard-split bursts) — and
        # it applies ONLY when a burst chunk is involved: incidental
        # overlap-suffix containment between ordinary chunks predates burst
        # chunking and merging it changed KorQuAD results.
        nested = False
        mt = _squash(meta.text)
        for i, h in enumerate(hits):
            if h.doc_id != meta.doc_id:
                continue
            if Store.BURST_HEADING not in (meta.heading, h.heading):
                continue
            ht = _squash(h.text)
            if mt in ht:
                nested = True
                break
            if ht in mt:
                meta.score = h.score
                chosen.discard(h.chunk_id)
                hits[i] = meta
                chosen.add(cid)
                nested = True
                break
        if nested:
            chosen.add(cid)
            continue
        if per_doc.get(meta.doc_id, 0) >= cap_of(meta):
            continue
        per_doc[meta.doc_id] = per_doc.get(meta.doc_id, 0) + 1
        chosen.add(cid)
        meta.score = score
        hits.append(meta)


# questions about what the ASSISTANT said: the evidence is an AI turn, so the
# human-turn role prior must stand down (LongMemEval single-session-assistant)
_ASKS_AI_EN = re.compile(
    r"\b(?:you|your)\b[^.?!]{0,80}?\b(?:said|told|tell me about|mentioned|recommended|"
    r"suggested|gave|provided|listed|explained|wrote|shared|proposed|advised|answered)\b"
    r"|\bremind me\b|\b(?:our|the|that) (?:previous|last|earlier|prior) "
    r"(?:chat|conversation|discussion|exchange)\b|\bwhat did you\b", re.I)
_ASKS_AI_KO = re.compile(
    r"(?:추천해\s?주셨|추천해\s?줬|추천해\s?준|추천했|알려\s?주셨|알려\s?줬|알려\s?준|"
    r"말씀하셨|말씀해\s?주셨|하셨죠|하셨는데|하셨던|라고\s?하셨|이전\s?대화|지난번\s?대화|"
    r"지난\s?대화|전에\s?나눈|이전에\s?나눈|전에\s?나눴|네가\s?말한|니가\s?말한|너가\s?말한|"
    r"네가\s?추천|AI가\s?(?:말|추천|알려))")


def asks_about_assistant(query: str) -> bool:
    return bool(_ASKS_AI_EN.search(query) or _ASKS_AI_KO.search(query))


# section intents in work notes (meeting minutes, project pages): a query that
# names the section it wants ("결정 사항", "담당자 누구야") should get THAT
# section of the note it ranked, not the note's first matching chunk
_SECTION_INTENTS = (
    (re.compile(r"결정|decision", re.I), ("결정", "decision", "합의")),
    (re.compile(r"할\s?일|담당|액션|action\s?item|todo|누가\s?언제까지", re.I),
     ("할 일", "할일", "담당", "액션", "action", "todo", "to-do")),
    (re.compile(r"안건|agenda", re.I), ("안건", "agenda")),
)


def _focus_sections(store: Store, query: str, hits: list[ChunkHit],
                    signals: dict[int, set[str]]) -> None:
    """Swap a hit for its sibling chunk whose heading names the section the
    query asks for. Rank, score and the set of notes are unchanged (one
    representative per note swaps for another), so doc-level retrieval is
    untouched · only which part of the note is shown and fed to answers."""
    wanted = [heads for rx, heads in _SECTION_INTENTS if rx.search(query)]
    if not wanted or not hits:
        return
    shown = {h.chunk_id for h in hits}

    def matches(heading: str, heads) -> bool:
        sub = heading.rsplit(">", 1)[-1].strip().lower()
        return any(x in sub for x in heads)

    for i, h in enumerate(hits):
        if h.heading in (Store.BURST_HEADING, Store.ENRICH_HEADING):
            continue
        if any(matches(h.heading or "", heads) for heads in wanted):
            continue
        # the wanted section of this note may already be listed further down
        # (per-note cap > 1): promote it into this slot instead
        later = next((j for j in range(i + 1, len(hits)) if hits[j].doc_id == h.doc_id
                      and any(matches(hits[j].heading or "", hd) for hd in wanted)), None)
        if later is not None:
            hits[i], hits[later] = hits[later], hits[i]
            hits[i].score, hits[later].score = hits[later].score, hits[i].score
            continue
        ids = store.doc_chunk_ids(h.doc_id)
        if len(ids) < 2:
            continue
        metas = store.get_chunks(ids)
        for heads in wanted:
            alt = next((metas[c] for c in ids if c in metas and c not in shown
                        and matches(metas[c].heading or "", heads)), None)
            if alt is not None:
                alt.score = h.score
                signals[alt.chunk_id] = set(signals.get(h.chunk_id, set()))
                shown.add(alt.chunk_id)
                hits[i] = alt
                break


def _chosung_title_hits(store: Store, query: str, k: int,
                        allowed: set[int] | None) -> SearchResult:
    """Titles matching a chosung-only query, best first · one representative
    (first non-enrichment) chunk per note, score = title-match score."""
    from .hangul import suggest_titles

    matches = suggest_titles(store, query, k=k * 3 if allowed else k)
    hits: list[ChunkHit] = []
    signals: dict[int, set[str]] = {}
    for m in matches:
        if allowed is not None and m.doc_id not in allowed:
            continue
        ids = store.doc_chunk_ids(m.doc_id)
        if not ids:
            continue
        metas = store.get_chunks(ids)
        meta = next((metas[i] for i in ids if i in metas
                     and metas[i].heading not in (Store.ENRICH_HEADING,
                                                  Store.BURST_HEADING)),
                    metas.get(ids[0]))
        if meta is None:
            continue
        meta.score = m.score
        hits.append(meta)
        signals[meta.chunk_id] = {"title"}
        if len(hits) >= k:
            break
    return SearchResult(hits=hits, signals=signals)


def related_notes(engine: "Engine", path: str, k: int = 8) -> list[dict]:
    """reor-style related notes: the note itself is the query · zero LLM calls,
    zero embedding calls (its chunk vectors are already in the index).

    Score = best chunk-to-chunk cosine against the target note's centroid,
    with a small bonus for notes already link-connected to it (they're related
    by declaration, not just by wording)."""
    store = engine.store
    doc = store.get_doc_by_path(path)
    if doc is None:
        return []
    ids = store.doc_chunk_ids(doc.id)
    vecs = store.chunk_vectors(ids)
    if not vecs:
        return []
    import numpy as np

    centroid = np.mean(list(vecs.values()), axis=0)
    norm = np.linalg.norm(centroid)
    if norm < 1e-9:
        return []
    centroid /= norm

    linked = {n_id for n_id, _kind, _w in store.neighbors([doc.id]).get(doc.id, [])}
    cand = store.vector_search(centroid, max(48, k * 6))
    metas = store.get_chunks([cid for cid, _ in cand])  # one query, not N
    best: dict[int, float] = {}
    for cid, sim in cand:
        meta = metas.get(cid)
        if meta is None or meta.doc_id == doc.id:
            continue
        score = sim + (0.05 if meta.doc_id in linked else 0.0)
        if score > best.get(meta.doc_id, -1.0):
            best[meta.doc_id] = score

    docs = {d.id: d for d in store.all_docs()}
    out = []
    for did, score in sorted(best.items(), key=lambda x: -x[1])[:k]:
        d = docs.get(did)
        if d:
            out.append({"path": d.path, "title": d.title, "score": round(float(score), 4)})
    return out


# window notes the relevance-ordered temporal leg scores at most (newest first)
_TEMPORAL_LEG_DOCS = 400


def _temporal_leg(store: Store, lo: float, hi: float, k: int,
                  allowed: set[int] | None = None, qv=None) -> list[tuple[int, float]]:
    """Candidates for the temporal fusion leg: docs whose doc_date falls in
    the asked window (and inside the scope / as-of cut-off), one chunk each.

    With a query vector the window is searched, not listed: each note is
    represented by its chunk closest to the question and the notes are
    ordered by that closeness ("지난 한 달 동안 참여한 스포츠 행사" must reach
    the three sports notes among the month's thirty, wherever they fall in
    date order). Without one (keyless / fast mode) the order is newest
    first, first chunk each. RRF only reads the order."""
    dates = store.doc_dates()
    in_win = sorted(((d, ts) for d, ts in dates.items() if lo <= ts < hi
                     and (allowed is None or d in allowed)),
                    key=lambda x: -x[1])
    if qv is not None and in_win:
        docs = [d for d, _ in in_win[:_TEMPORAL_LEG_DOCS]]
        by_doc = store.doc_chunk_ids_many(docs)
        sims = store.chunk_similarities(qv, [c for d in docs for c in by_doc.get(d, [])])
        best: list[tuple[int, float]] = []
        for d in docs:
            scored = [(sims[c], c) for c in by_doc.get(d, []) if c in sims]
            if scored:
                s, c = max(scored)
                best.append((c, s))
        if best:
            best.sort(key=lambda x: -x[1])
            return best[: max(8, k * 2)]
    in_win = in_win[: max(8, k * 2)]
    leg: list[tuple[int, float]] = []
    for did, _ts in in_win:
        ids = store.doc_chunk_ids(did)
        if ids:
            leg.append((ids[0], 1.0 / (1 + len(leg))))
    return leg


def _filtered_listing(store: Store, allowed: set[int], k: int) -> SearchResult:
    """A bare scope filter with no residual query ('tag:회의록') lists the
    scope's notes newest-first · one representative chunk per note."""
    dates = store.doc_dates()
    hits: list[ChunkHit] = []
    for did in sorted(allowed, key=lambda d: -dates.get(d, 0.0))[:k]:
        ids = store.doc_chunk_ids(did)
        if not ids:
            continue
        meta = store.get_chunks([ids[0]])[ids[0]]
        meta.score = 0.0
        hits.append(meta)
    return SearchResult(hits=hits)


_QUESTION_WORDS = {
    "what", "which", "who", "when", "where", "why", "how", "did", "does", "do",
    "is", "are", "was", "were",
    "뭐", "뭔가", "무엇", "누구", "언제", "어디", "어디서", "어떻게", "왜", "몇",
}


_HANGUL_RE = re.compile(r"[가-힣]")

# Korean interrogatives — they never appear in note text, so counting them in
# coverage deflates the score of genuinely verbatim Korean questions
# ("~의 본명은 무엇인가?" quotes the note in every token but the last)
_KR_QWORD_PREFIXES = ("무엇", "뭐", "뭔", "무슨", "누구", "누가", "언제", "어디",
                      "어떻", "어떤", "어느", "얼마", "왜")

# Korean glue adverbs/deverbals that paraphrase freely between question and
# note ("함께 만든" vs "같이 만들었다") — noise for coverage, like _STOP
_KR_GLUE = {"함께", "같이", "위해", "위한", "대한", "대해", "있는", "있던",
            "되는", "이후", "당시", "때문"}


def _coverage_tokens(query: str) -> list[str]:
    toks = [t for t in _tokens(query)
            if not (_HANGUL_RE.search(t)
                    and (t.startswith(_KR_QWORD_PREFIXES) or t in _KR_GLUE))]
    # Korean questions name the ANSWER CATEGORY as their final topic-marked
    # noun — "~을 일으킨 인물은?", "~의 이름은?" — the Korean "who/what".
    # The note states the answer, not its category, so the focus word is
    # question furniture, not quotable content. Only for explicit questions:
    # in a declarative search ("프로젝트 예산은") the topic noun IS content.
    if query.rstrip().endswith("?"):
        words = query.rstrip().rstrip("?").split()
        if words:
            last_words = _WORD_RE.findall(words[-1].lower())
            if (last_words and _HANGUL_RE.search(last_words[-1])
                    and len(last_words[-1]) >= 2
                    and last_words[-1].endswith(("은", "는"))):
                toks = [t for t in toks if t != last_words[-1]]
    return toks


_JAMO_L = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JAMO_V = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JAMO_T = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ",
           "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ",
           "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]


def _to_jamo(s: str, drop_last_tail: bool = False) -> str:
    """Decompose Hangul syllables to jamo so conjugation survives matching:
    '만든' vs '만들었다' differ at the syllable level (ㄹ-drop) but share the
    jamo prefix ㅁㅏㄴㄷㅡ. Whitespace is dropped so 띄어쓰기 variation
    ('이루어져있는가' vs '이루어져 있다') can't break containment; other
    non-Hangul characters pass through."""
    out = []
    for i, ch in enumerate(s):
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            code -= 0xAC00
            l, v, t = code // 588, (code % 588) // 28, code % 28
            out.append(_JAMO_L[l])
            out.append(_JAMO_V[v])
            if t and not (drop_last_tail and i == len(s) - 1):
                out.append(_JAMO_T[t])
        elif not ch.isspace():
            out.append(ch)
    return "".join(out)


def _token_in_text(t: str, text: str, text_jamo: str = "", stem: str = "") -> bool:
    if t in text:
        return True
    # agglutinative Hangul: the query token carries 조사/어미 the note won't
    # repeat ("본명은" vs "본명이") — accept a stem match, mirroring the
    # query-side suffix tolerance _covers() already gives titles
    if _HANGUL_RE.search(t):
        if len(t) >= 3 and t[:-1] in text:
            return True
        if len(t) >= 5 and t[:-2] in text:
            return True
        # conjugation-proof fallback: '만든'/'만들었다', '넣은'/'넣었다' — match
        # at the jamo level with the final consonant (받침) dropped, which is
        # where Korean verb endings mutate. `stem` is precomputed by the caller
        # (it depends only on the token, not the chunk) to avoid recomputing it
        # per (token x chunk).
        if text_jamo and len(t) >= 2:
            if not stem:
                stem = _to_jamo(t, drop_last_tail=True)
            if len(stem) >= 4 and stem in text_jamo:
                return True
    return False


# a term occurring more often than once per _COMMON_RATE chunks is corpus
# boilerplate: sits between measured "quoted term" rates (<0.03/chunk) and
# chat-filler rates (0.2+/chunk) with ~6x margin to each side
_COMMON_RATE = 0.05


def _all_tokens_common(store: Store, query: str) -> bool:
    """True when every content token of the query is corpus-boilerplate ·
    present in more than _COMMON_RATE of all chunks (true chunk-level
    document frequency via FTS, so a rare entity repeated many times inside
    its one home note still counts as discriminative). Such a query carries
    no lexically discriminative evidence · its BM25 ranking is driven by
    repeated small talk (chat greetings/reactions), so verbatim machinery
    abstains and fusion leans on the semantic leg."""
    q_tokens = _coverage_tokens(query)
    if not q_tokens:
        return False
    n_chunks = max(1, store.chunk_count())
    # df floor: spread across at least _COMMON_RATE of chunks AND at least a
    # handful of distinct chunks — tiny vaults have no rate resolution
    floor = max(_COMMON_RATE * n_chunks, 4.0)

    def _df(t: str) -> int:
        df = store.token_chunk_df(t)
        if len(t) >= 3:  # 조사-glued surface: the stem's spread is what counts
            df = max(df, store.token_chunk_df(t[:-1]))
        return df

    return all(_df(t) > floor for t in q_tokens)


def _no_discriminative_indexed_token(store: Store, query: str) -> bool:
    """Looser cousin of _all_tokens_common used only to gate the vector-leg
    informativeness prior. True when the query has no INDEXED discriminative
    token: every content token is either corpus-common OR absent from the index
    (a paraphrase the notes phrase differently, e.g. the query says '지어준'
    where the note says '정했어'). Unlike the BM25-damp gate, an unindexed
    token does NOT keep the query out — it can't discriminate the vector leg's
    near-ties either way, so the rare-content tie-break still applies. Two-char
    조사 stripping folds '지훈에게'→'지훈', '리안이랑'→'리안' before the lookup."""
    q_tokens = _coverage_tokens(query)
    if not q_tokens:
        return False
    n_chunks = max(1, store.chunk_count())
    floor = max(_COMMON_RATE * n_chunks, 4.0)

    def _df(t: str) -> int:
        df = store.token_chunk_df(t)
        if len(t) >= 3:
            df = max(df, store.token_chunk_df(t[:-1]))
        if len(t) >= 4:
            df = max(df, store.token_chunk_df(t[:-2]))
        return df

    dfs = [d for d in (_df(t) for t in q_tokens) if d > 0]
    if not dfs:
        return False  # nothing indexed at all: not a boilerplate-recall case
    return all(d > floor for d in dfs)


def _rare_content_frac(text: str, term_doc: dict[str, int], ceiling: float) -> float:
    """Fraction of a chunk's distinct content words that are rare in the corpus
    (chunk-df <= ceiling). A real fact line ("장마 끝나면 자전거 여행 가기")
    scores high; pure chat filler ("기억해 둘게, 약속!") scores 0. Used only to
    break ties on all-boilerplate queries, where the semantic leg alone can't
    separate the fact from the filler that quotes the query's own words."""
    toks = {t for t in _WORD_RE.findall(text.lower()) if len(t) > 1 and not t.isdigit()}
    if not toks:
        return 0.0
    rare = sum(1 for t in toks if term_doc.get(t, 0) <= ceiling)
    return rare / len(toks)


def _apply_informativeness(
    store: Store, hits: list[tuple[int, float]], prior: float,
    term_doc: dict[str, int], ceiling: float,
) -> list[tuple[int, float]]:
    """Re-rank one retrieval leg by rare-content informativeness. Multiplicative
    on the leg's own score (cosine), so it re-orders near-ties without letting a
    high-content but off-topic chunk leap a decisively closer one. Applied to the
    RAW leg (burst chunks still present) so a fact-bearing burst rises and lifts
    its packed sibling through canonicalization."""
    if not hits:
        return hits
    metas = store.get_chunks([cid for cid, _ in hits])
    rescored = [
        (cid, s * (1.0 + prior * _rare_content_frac(
            metas[cid].text if cid in metas else "", term_doc, ceiling)))
        for cid, s in hits
    ]
    rescored.sort(key=lambda x: -x[1])
    return rescored


def _idf_weight(lex: dict, token: str) -> float:
    """Rarity weight for coverage: a quoted identifier ('문브릿지') should
    dominate the gate while question furniture ('보스', 'mp') barely counts.
    Uses the typo lexicon's surface-form counts; unseen surfaces (numbers,
    mixed-script runs the lexicon regex skips) are treated as rare · they
    are discriminative exactly because the vocabulary never saw them."""
    import math

    c = lex.get(token)
    if c is None and len(token) >= 3:
        c = lex.get(token[:-1])  # 조사-stripped surface ('문브릿지의'→'문브릿지')
    if c is None:
        c = 3
    return 1.0 / (1.0 + math.log1p(c))


def _canonicalize_nested_leg(
    store: Store, hits: list[tuple[int, float]],
    alias_cache: dict[int, int] | None = None,
) -> list[tuple[int, float]]:
    """Rewrite focused burst chunks to their packed superset chunk within a
    retrieval leg, keeping each canonical chunk's best rank.

    Why aliasing and not dropping: two earlier designs measurably failed.
    Leaving both granularities in a leg double-counts the doc in RRF and
    flips razor-thin fusion margins (clean-RoleMemQA long-type, 0.0404 vs
    0.0398). Per-leg dropping picks DIFFERENT survivors per leg (vector
    keeps the focused chunk, BM25 the packed one), splitting one doc's
    fusion mass across two chunk ids · doc@8 collapsed across every chat
    bench. Aliasing makes fusion run on exactly the pre-burst chunk set:
    a focused chunk that out-ranks its sibling IMPROVES the sibling's rank,
    and nothing else changes. No-op unless burst chunks are in the list."""
    if not hits:
        return hits
    metas = store.get_chunks([cid for cid, _ in hits])
    bursts = [cid for cid, m in metas.items()
              if m.heading == Store.BURST_HEADING]
    if not bursts:
        return hits
    alias = alias_cache if alias_cache is not None else {}
    by_doc: dict[int, list[int]] = {}
    for cid in bursts:
        if cid not in alias:
            by_doc.setdefault(metas[cid].doc_id, []).append(cid)
    for doc_id, cids in by_doc.items():
        dmeta = store.get_chunks(store.doc_chunk_ids(doc_id))
        packed = [(pid, "".join(m.text.split())) for pid, m in dmeta.items()
                  if m.heading not in (Store.BURST_HEADING, Store.ENRICH_HEADING)]
        for cid in cids:
            sq = "".join(metas[cid].text.split())
            # a hard-split long burst can span two packed chunks — then no
            # superset exists and the chunk stays its own canonical id
            alias[cid] = next((pid for pid, pt in packed if sq in pt), cid)
    out: list[tuple[int, float]] = []
    seen: set[int] = set()
    for cid, s in hits:  # rank order — best rank per canonical id wins
        c = alias.get(cid, cid)
        if c in seen:
            continue
        seen.add(c)
        out.append((c, s))
    return out


def _bm25_coverage(store: Store, query: str,
                   bm25_hits: list[tuple[int, float]],
                   rec: tuple | None = None,
                   pin_gate: float = 0.65,
                   min_tokens_ko: int = 2) -> tuple[float, int | None]:
    """(coverage, best_covering_chunk_id): the IDF-weighted fraction of the
    query's content tokens present in the best-covering top-8 BM25 chunk
    (title included), and that chunk's id.

    `rec` = (doc_dates, anchor_ts, half_life_days, boost) when the query has
    vague-recency intent ("요즘"): the returned COVERAGE stays pure (gates
    must not open on recency alone), but the CHOICE of best chunk is weighted
    by recency · among comparably-covering candidates the newest note wins,
    while a decisively better-covering old note still takes the pin.

    Count-based coverage under-fired on entity-masked questions: "위치가
    '문브릿지 : 공허의 눈'인 보스의 MP는?" quotes a unique identifier, but
    rare tokens were outvoted by unmatched common ones and the pin never
    fired · measured as hybrid 0.461 vs its own BM25 leg 0.735 on KorMapleQA
    masked. Weighting by rarity lets the identifier carry the gate while
    paraphrases (which avoid rare exact tokens by construction) stay below."""
    q_tokens = _coverage_tokens(query)
    # Hangul packs more content per token (조사 glue words instead of separate
    # prepositions, question furniture already stripped), so 2 Korean content
    # tokens carry what ~4+ English tokens do: "이충우의 본명은 무엇인가?"
    # leaves exactly {이충우의, 본명은} and IS a verbatim lookup
    has_hangul = any(_HANGUL_RE.search(t) for t in q_tokens)
    min_tokens = min_tokens_ko if has_hangul else 4
    if len(q_tokens) < min_tokens:
        return 0.0, None
    # specificity gate: a genuine recitation quotes at least one term that is
    # discriminative in THIS corpus ("유노랑 한 약속이" is all-boilerplate →
    # abstain; see _all_tokens_common)
    if _all_tokens_common(store, query):
        return 0.0, None
    lex = store.lexicon()  # one cached-dict fetch, not one per token
    weights = {t: _idf_weight(lex, t) for t in q_tokens}
    total = sum(weights.values()) or 1.0
    # token stems depend only on the token, so precompute them once instead of
    # per (token x chunk) inside the loop below
    stems = {t: (_to_jamo(t, drop_last_tail=True)
                 if has_hangul and _HANGUL_RE.search(t) and len(t) >= 2 else "")
             for t in q_tokens}
    # AUTHORITY window: the first 8 candidates in BM25 order, counted after
    # same-doc nested dedupe — the pin gate opens only on evidence near the
    # top (a masked-entity identifier often sits at rank 4..8; that is the
    # problem the pin exists to fix). On single-granularity corpora nothing
    # nests, so this is byte-for-byte the old top-8-chunks window (verified:
    # widening it to 8 distinct docs cost KorQuAD r@1 0.94 → 0.9325).
    # Multi-granularity chat notes put a focused burst chunk inside its
    # packed sibling; counting both wastes window slots on one note.
    # CHOICE window: under vague-recency intent ONLY, floor-passing
    # candidates are scanned deeper (top-24) — template-heavy chat corpora
    # put eight near-identical OLD statements of a fact ahead of the newest
    # one, and the recency-weighted choice must be able to see it (measured:
    # clean-RoleMemQA update doc@1 1.0 → 0.0 when the gold update sat at
    # rank 8 behind eight template twins). The gate ('best', what callers
    # compare to verbatim thresholds) still comes from the authority window.
    scan_n = 24 if rec is not None else 8
    chunk_doc = store.get_chunks([cid for cid, _ in bm25_hits[:max(scan_n, 16)]])
    auth_ids: set[int] = set()
    doc_texts: dict[int, list[tuple[str, bool]]] = {}
    for cid, _ in bm25_hits[:16]:
        m = chunk_doc.get(cid)
        if m is None or len(auth_ids) >= 8:
            continue
        burst = m.heading == Store.BURST_HEADING
        sq = "".join(m.text.split())
        seen = doc_texts.setdefault(m.doc_id, [])
        # nested-twin skip applies only to burst-involved pairs — incidental
        # overlap-suffix containment between ordinary chunks predates burst
        # chunking and must not change the window on classic corpora
        if any((burst or b) and (sq in t or t in sq) for t, b in seen):
            continue
        seen.append((sq, burst))
        auth_ids.add(cid)
    scored: list[tuple[float, float, int]] = []  # (cover, recency_weighted, cid)
    for cid, _ in bm25_hits[:scan_n]:
        m = chunk_doc.get(cid)
        if m is None:
            continue
        text = (m.text + " " + m.title).lower()
        text_jamo = _to_jamo(text) if has_hangul else ""
        hit = sum(w for t, w in weights.items()
                  if _token_in_text(t, text, text_jamo, stems[t]))
        cover = hit / total
        weighted = cover
        if rec is not None:
            dates, anchor, hl, boost = rec
            ts = dates.get(m.doc_id, 0.0)
            if ts > 0:
                weighted = cover * (1.0 + boost * recency_weight(ts, anchor, hl))
        scored.append((cover, weighted, cid))
    if not scored:
        return 0.0, None
    best = max((c for c, _, cid in scored if cid in auth_ids), default=0.0)
    if best <= 0:
        return 0.0, None
    # recency may only choose among AUTHORITATIVE candidates: anything at or
    # above the pin gate is, by the pin's own definition, verbatim enough to
    # be pinned — among those, the newest statement of the fact wins (a
    # superseded decision is often MORE verbatim than its paraphrased
    # correction: "캐시는 X로 가기로 했어" vs "뒤집는다, Y로 최종 확정" —
    # measured on AgentMemQA decision-type). A sub-gate chunk can never
    # steal the pin from a decisive verbatim match no matter how fresh
    # (review finding: 0.55-cover fresh vs 1.00-cover old).
    floor = min(0.8 * best, pin_gate)
    best_cid, best_w = None, 0.0
    for cover, weighted, cid in scored:  # first-wins on ties, like before
        if cover >= floor and weighted > best_w:
            best_w, best_cid = weighted, cid
    return best, best_cid


def _is_keyword_query(query: str) -> bool:
    """True for short lookup-style queries (names/codes/nouns, no question
    words) where exact lexical matching should dominate fusion."""
    words = query.split()
    if len(words) > 4:
        return False
    ql = query.lower()
    return not any(w in ql for w in _QUESTION_WORDS)


def expand_query(engine: "Engine", query: str, n: int) -> list[str]:
    """LLM query expansion (qmd-style). Returns up to n alternative phrasings;
    failures degrade gracefully to no expansion."""
    try:
        data = engine.llm.generate_json(
            "Rewrite this search query for a personal notes database into "
            f"{n} alternative phrasings that use different vocabulary but seek "
            'the same information. Return JSON: {"queries": ["..."]}\n\n'
            f"QUERY: {query}",
            temperature=0.4,
            max_output_tokens=256,
        )
        variants = [v.strip() for v in data.get("queries", []) if isinstance(v, str)]
        return [v for v in variants if v and v.lower() != query.lower()][:n]
    except Exception:
        return []


def _llm_rerank(
    engine: "Engine", query: str, fused: dict[int, float], chunk_meta: dict[int, ChunkHit]
) -> None:
    """Blend LLM relevance scores (0-10) into the fusion scores of the top
    candidates. One LLM call; failures leave the fusion ranking untouched."""
    cfg = engine.cfg
    top = sorted(fused.items(), key=lambda x: -x[1])[: cfg.rerank_top]
    numbered = []
    for i, (cid, _) in enumerate(top, 1):
        meta = chunk_meta.get(cid)
        if meta is None:
            continue
        numbered.append((i, cid, f"[{i}] {meta.title}: {meta.text[:300]}"))
    if not numbered:
        return
    try:
        data = engine.llm.generate_json(
            "Score each passage 0-10 for how well it answers the query. "
            'Return JSON: {"scores": {"1": 7, "2": 0, ...}} covering every number.\n\n'
            f"QUERY: {query}\n\n" + "\n\n".join(t for _, _, t in numbered),
            temperature=0.0,
            max_output_tokens=512,
        )
        scores = data.get("scores", {})
        max_fused = max(fused[cid] for _, cid, _ in numbered) or 1.0
        for i, cid, _ in numbered:
            raw = scores.get(str(i))
            if isinstance(raw, (int, float)):
                llm_score = max(0.0, min(10.0, float(raw))) / 10.0
                fused[cid] = (
                    (1 - cfg.rerank_blend) * fused[cid]
                    + cfg.rerank_blend * llm_score * max_fused
                )
    except Exception:
        pass  # keep fusion ranking


def _dedicated_rerank(
    engine: "Engine", query: str, fused: dict[int, float],
    chunk_meta: dict[int, ChunkHit]
) -> None:
    """Reorder the top candidates with a dedicated cross-encoder reranker.

    The in-process Qwen3-Reranker-0.6B (llama.cpp) returns a continuous
    relevance score P("yes") per candidate. We reorder the top `rerank_top`
    fused candidates by that score, all lifted above the fused range (best
    first), so the reranker only reorders what retrieval already surfaced ·
    it never invents a ranking for chunks retrieval missed."""
    cfg = engine.cfg
    top = sorted(fused.items(), key=lambda x: -x[1])[: cfg.rerank_top]
    docs, cids = [], []
    for cid, _ in top:
        m = chunk_meta.get(cid)
        if m is None:
            continue
        cids.append(cid)
        # a cross-encoder's relevance signal lives in the title + lead; capping
        # the passage keeps that signal while bounding the reranker's prefill
        # cost (each candidate is a separate llama.cpp forward pass).
        docs.append((m.title + ". " + m.text)[:512])
    if not cids:
        return
    scores = _reranker_scores(engine, query, docs)
    if scores is None or len(scores) != len(cids):
        return  # keep fusion ranking on any reranker failure
    top_fused = max(fused.values(), default=1.0) or 1.0
    # cross-encoder continuous scores: reorder the candidates by relevance, all
    # lifted above the fused range (best first), so the reranker only reorders
    # what retrieval already surfaced
    order = sorted(range(len(cids)), key=lambda i: -scores[i])
    n = len(order)
    for rank, i in enumerate(order):
        fused[cids[i]] = top_fused + (n - rank)


def _reranker_scores(engine: "Engine", query: str, docs: list[str]) -> "list[float] | None":
    cfg = engine.cfg
    from ..providers import reranker
    try:
        if reranker.backend(cfg) == "onnx":
            return reranker.rerank_scores_onnx(
                query, docs, model=getattr(cfg, "reranker_onnx_model", "")
                or reranker.DEFAULT_ONNX_MODEL)
        return reranker.rerank_scores(query, docs, repo=cfg.reranker_gguf_repo,
                                      file=cfg.reranker_gguf_file)
    except Exception:
        return None


def _graph_expand(
    engine: "Engine",
    fused: dict[int, float],
    chunk_meta: dict[int, ChunkHit],
    qv,
    bm25_rank: dict[int, int] | None = None,
) -> list[int]:
    """1-hop expansion: pull in the best chunks of notes linked to top hits.

    This is what answers multi-hop questions: the seed hit finds the bridge
    note, the link graph carries the score to the note holding the answer.
    """
    cfg = engine.cfg
    store = engine.store

    doc_best: dict[int, float] = {}
    for cid, s in fused.items():
        meta = chunk_meta.get(cid)
        if meta:
            doc_best[meta.doc_id] = max(doc_best.get(meta.doc_id, 0.0), s)
    top_docs = sorted(doc_best, key=lambda d: -doc_best[d])[: cfg.graph_top_docs]

    # HippoRAG-style multi-hop propagation (bounded personalized-PageRank
    # walk): score mass flows outward from the seed notes along link edges,
    # decaying by graph_alpha per hop. graph_hops=1 is the classic 1-hop
    # expansion; 2 lets "A links B links C" carry evidence from A to C —
    # what real chains ("project → person → tool") need on real vaults.
    neighbor_gain: dict[int, float] = {}
    frontier = {src: doc_best[src] for src in top_docs}
    visited = set(top_docs)
    for _hop in range(max(1, cfg.graph_hops)):
        if not frontier:
            break
        all_nbrs = store.neighbors(list(frontier))
        nxt: dict[int, float] = {}
        for src, src_gain in frontier.items():
            nbrs = all_nbrs.get(src, [])
            # PPR-style degree normalization, hubs only: a note with dozens
            # of links diffuses its mass (measured on the obsidian-help vault:
            # unnormalized expansion floods top-k and LOSES to no-graph), while
            # curated personal linking (2-8 links) keeps full strength.
            norm = max(1.0, len(nbrs) / 8.0) ** 0.5
            for dst, _kind, w in nbrs:
                if dst == src:
                    continue
                g = cfg.graph_alpha * src_gain * w / norm
                # every dst may RECEIVE a boost — including another seed
                # (a weakly-fused gold note linked from the bridge is the
                # classic 2-hop case; excluding seeds broke it, measured)
                if g > neighbor_gain.get(dst, 0.0):
                    neighbor_gain[dst] = g
                # but the WALK only advances to unvisited notes (no cycles)
                if dst not in visited and g > nxt.get(dst, 0.0):
                    nxt[dst] = g
        visited |= set(nxt)
        frontier = nxt
    # workload ceiling before the (costly) chunk-similarity pass; the real
    # budget is applied AFTER sim-weighting so query relevance breaks ties —
    # link graphs have uniform edge weights, and cutting on gain alone would
    # drop gold neighbors arbitrarily. Neighbors holding a chunk that already
    # ranks in the BM25 list carry query keywords — they must survive the
    # ceiling ahead of gain-ties (a hub's 100+ equal-gain neighbors would
    # otherwise be cut in arbitrary insertion order).
    bm25_docs: set[int] = set()
    if bm25_rank:
        for cid in bm25_rank:
            m = chunk_meta.get(cid)
            if m is not None:
                bm25_docs.add(m.doc_id)
    if len(neighbor_gain) > 48:
        keep = sorted(neighbor_gain,
                      key=lambda d: (d not in bm25_docs, -neighbor_gain[d]))[:48]
        neighbor_gain = {d: neighbor_gain[d] for d in keep}

    chunk_ids_by_doc = store.doc_chunk_ids_many(list(neighbor_gain))
    all_sims = store.chunk_sims(qv, [c for ids in chunk_ids_by_doc.values() for c in ids])

    # expansion may fill ranks 2..k but must never displace the best direct
    # hit: multi-hop only needs the neighbor IN the top-k, while single-hop
    # precision depends on rank-1 staying with the direct evidence
    top_direct = max(fused.values(), default=0.0)
    cap = top_direct * 0.98

    # score every candidate by relevance-gated add, THEN apply the budget —
    # only the graph_expand_budget most query-relevant neighbors claim slots
    candidates = []
    for dst, gain in neighbor_gain.items():
        sims = {c: all_sims[c] for c in chunk_ids_by_doc.get(dst, []) if c in all_sims}
        if not sims:
            continue
        best_cid = max(sims, key=sims.get)
        sim = max(sims[best_cid], 0.0)
        # lexical relevance: best BM25 rank among this neighbor's chunks
        lex_rel = 0.0
        if bm25_rank:
            ranks = [bm25_rank[c] for c in chunk_ids_by_doc.get(dst, ())
                     if c in bm25_rank]
            if ranks:
                r = min(ranks)
                lex_rel = 1.0 - r / max(48, len(bm25_rank))
                # a lexically-matching chunk is the better boost target than
                # the (weak-embedder) cosine pick — redirect the boost to it
                if lex_rel >= sim:
                    best_cid = min((c for c in chunk_ids_by_doc.get(dst, ())
                                    if c in bm25_rank), key=bm25_rank.get)
        # relevance floor, applied to the STRONGER of the two signals: a
        # neighbor needs real cosine OR a real BM25 rank to clear it. A tail
        # hit at rank ~47 gives lex_rel ~0.02, which no longer sneaks a
        # semantically-unrelated linked note past the floor (single-hop safety)
        if max(sim, lex_rel) < cfg.graph_sim_floor:
            continue
        add = gain * (0.35 + 0.65 * max(sim, lex_rel))  # relevance-gated
        if add > 0:
            candidates.append((add, dst, best_cid, sims))

    expanded = []
    for add, dst, best_cid, sims in sorted(candidates, reverse=True)[: cfg.graph_expand_budget]:
        # a boost may never LOWER a chunk: a direct hit already scoring above
        # the cap must keep its own score (min() alone clamped it DOWN when
        # the neighbor's best chunk was itself a strong direct hit)
        cur = fused.get(best_cid, 0.0)
        fused[best_cid] = max(cur, min(cur + add, cap))
        # runner-up chunk at half strength (long notes may hold the fact deeper)
        rest = {c: s for c, s in sims.items() if c != best_cid}
        if rest:
            second = max(rest, key=rest.get)
            cur2 = fused.get(second, 0.0)
            fused[second] = max(cur2, min(cur2 + add * 0.5, cap))
        expanded.append(dst)
    return expanded
