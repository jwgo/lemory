"""Hangul-native lexical layer: normalization, jamo/chosung, title matching.

Pure Python, no dependencies. What a Korean note-taker types into a command
palette or a `[[` box is rarely the exact title:

* chosung only      ``ㅎㅇㄹ``      → 회의록
* mixed             ``회ㅇㄹ``      → 회의록
* mid-syllable      ``회의로``      → 회의록   (last syllable still being typed)
* spacing           ``회의록2026``  → 회의록 2026-11
* typo              ``회으록``      → 회의록   (jamo-level edit distance)
* English case      ``MEETING``    → Meeting notes

`TitleMatcher` compiles the query into ONE regular expression (a lone
consonant becomes the syllable range it can start, ㅎ → [하-힣]) and runs it
over all titles joined into a single string, so the cheap tiers (prefix,
substring, chosung, mixed) run at C speed even on 10k+ titles. The jamo edit
distance tier only runs when those return too few results, on candidates
pre-filtered through a jamo-trigram index.
"""

from __future__ import annotations

import bisect
import functools
import re
import unicodedata
from dataclasses import dataclass

_SBASE, _SEND = 0xAC00, 0xD7A3
_NV, _NT = 21, 28
_NVT = _NV * _NT  # 588 syllables per initial consonant

# compatibility jamo (what a keyboard produces for a lone consonant/vowel)
CHOSUNG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNGSUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONGSUNG = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ",
            "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ",
            "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]
_CHO_INDEX = {c: i for i, c in enumerate(CHOSUNG)}


def nfc(s: str) -> str:
    """NFC-normalize (macOS stores Hangul filenames decomposed, NFD)."""
    if not s:
        return s or ""
    return s if unicodedata.is_normalized("NFC", s) else unicodedata.normalize("NFC", s)


def is_syllable(ch: str) -> bool:
    return _SBASE <= ord(ch) <= _SEND


def is_chosung(ch: str) -> bool:
    return ch in _CHO_INDEX


def decompose(s: str) -> str:
    """Hangul syllables → compatibility jamo ('회의록' → 'ㅎㅚㅇㅢㄹㅗㄱ');
    other characters pass through unchanged."""
    out: list[str] = []
    for ch in s:
        code = ord(ch)
        if _SBASE <= code <= _SEND:
            code -= _SBASE
            out.append(CHOSUNG[code // _NVT])
            out.append(JUNGSUNG[(code % _NVT) // _NT])
            t = code % _NT
            if t:
                out.append(JONGSUNG[t])
        else:
            out.append(ch)
    return "".join(out)


def chosung(s: str) -> str:
    """Initial consonants of every syllable ('회의록' → 'ㅎㅇㄹ'); other
    characters pass through."""
    return "".join(CHOSUNG[(ord(ch) - _SBASE) // _NVT] if is_syllable(ch) else ch
                   for ch in s)


def is_chosung_query(q: str, min_len: int = 2) -> bool:
    """True when the query is only initial consonants (spaces allowed),
    at least `min_len` of them: 'ㅎㅇㄹ', 'ㅈㅅ ㄱ'."""
    chars = [c for c in q if not c.isspace()]
    return len(chars) >= min_len and all(c in _CHO_INDEX for c in chars)


def squash(s: str) -> str:
    """Match key: NFC, lowercase, whitespace removed (spacing-insensitive)."""
    return "".join(nfc(s).lower().split())


def _syllable_class(cho: int, vowel: int | None = None) -> str:
    if vowel is None:
        lo = _SBASE + cho * _NVT
        hi = lo + _NVT - 1
    else:
        lo = _SBASE + cho * _NVT + vowel * _NT
        hi = lo + _NT - 1
    return f"{chr(lo)}-{chr(hi)}"


def query_pattern(q: str) -> str:
    """Regex source for a squashed query. Lone consonants expand to their
    syllable range (plus the literal jamo); the LAST syllable, if it has no
    final consonant yet, also accepts any final (as-you-type: '회의로' finds
    '회의록')."""
    parts: list[str] = []
    n = len(q)
    for i, ch in enumerate(q):
        if ch in _CHO_INDEX:
            parts.append(f"[{_syllable_class(_CHO_INDEX[ch])}{ch}]")
        elif is_syllable(ch) and i == n - 1 and (ord(ch) - _SBASE) % _NT == 0:
            code = ord(ch) - _SBASE
            parts.append(f"[{_syllable_class(code // _NVT, (code % _NVT) // _NT)}]")
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def _semi_global_distance(q: str, t: str, cap: int) -> int:
    """Edit distance of q against the best-matching SUBSTRING of t: the query
    must be fully consumed, the title may have any prefix/suffix. Myers'
    bit-parallel algorithm (one pass over t, the DP column packed in an int)
    · ~4x faster than the cell-by-cell DP below, same result."""
    m = len(q)
    if m == 0:
        return 0
    peq: dict[str, int] = {}
    for i, c in enumerate(q):
        peq[c] = peq.get(c, 0) | (1 << i)
    mask = (1 << m) - 1
    high = 1 << (m - 1)
    pv, mv, score, best = mask, 0, m, m
    for c in t:
        eq = peq.get(c, 0)
        xv = eq | mv
        xh = ((((eq & pv) + pv) & mask) ^ pv) | eq
        ph = (mv | ~(xh | pv)) & mask
        mh = pv & xh
        if ph & high:
            score += 1
        elif mh & high:
            score -= 1
        ph = (ph << 1) & mask  # no carry-in: the match may start anywhere in t
        mh = (mh << 1) & mask
        pv = (mh | ~(xv | ph)) & mask
        mv = ph & xv
        if score < best:
            best = score
    return best


def _semi_global_distance_dp(q: str, t: str, cap: int) -> int:
    """Reference Sellers DP (kept for tests); early exit past cap."""
    prev = [0] * (len(t) + 1)
    for i, cq in enumerate(q, 1):
        cur = [i] + [0] * len(t)
        best = i
        for j, ct in enumerate(t, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (cq != ct))
            cur[j] = v
            if v < best:
                best = v
        if best > cap:
            return cap + 1
        prev = cur
    return min(prev)


@dataclass
class TitleMatch:
    doc_id: int
    path: str
    title: str
    match: str      # prefix | substring | chosung | fuzzy
    score: float
    matched: str    # the title or alias string that matched


class TitleMatcher:
    """Precomputed title table for completion/suggest. Build once per index
    generation (cheap: one pass), query many times."""

    def __init__(self, rows):
        # rows: iterable of (doc_id, path, title, aliases)
        self._entries: list[tuple[int, str, str, str]] = []  # doc, path, title, surface
        keys: list[str] = []
        for doc_id, path, title, aliases in rows:
            for surface in [title, *(aliases or [])]:
                key = squash(surface)
                if not key:
                    continue
                self._entries.append((doc_id, path, nfc(title), nfc(surface)))
                keys.append(key)
        self._keys = keys
        # one joined haystack: regex runs over it in C; \n never occurs in a
        # squashed key and no pattern part can match it
        self._hay = "\n".join(keys)
        self._starts: list[int] = []
        pos = 0
        for k in keys:
            self._starts.append(pos)
            pos += len(k) + 1
        self._jamo: list[str] | None = None
        self._tri: dict[str, list[int]] | None = None

    def __len__(self) -> int:
        return len(self._entries)

    # ------------------------------------------------------------ fuzzy tier
    def _ensure_tri(self) -> None:
        if self._tri is not None:
            return
        jamo = [decompose(k) for k in self._keys]
        tri: dict[str, list[int]] = {}
        for i, j in enumerate(jamo):
            for g in {j[p:p + 3] for p in range(max(1, len(j) - 2))}:
                tri.setdefault(g, []).append(i)
        self._jamo, self._tri = jamo, tri

    def _fuzzy(self, q: str, exclude: set[int], limit: int) -> list[tuple[int, int]]:
        qj = decompose(q)
        if len(qj) < 4:
            return []
        cap = 1 if len(qj) <= 7 else 2 if len(qj) <= 14 else 3
        self._ensure_tri()
        assert self._tri is not None and self._jamo is not None
        grams = {qj[p:p + 3] for p in range(len(qj) - 2)}
        counts: dict[int, int] = {}
        for g in grams:
            for i in self._tri.get(g, ()):
                counts[i] = counts.get(i, 0) + 1
        # an edit touches at most 3 trigrams: candidates must keep the rest
        need = max(1, len(grams) - 3 * cap)
        cands = sorted((i for i, c in counts.items() if c >= need and i not in exclude),
                       key=lambda i: -counts[i])[:400]
        out: list[tuple[int, int]] = []
        for i in cands:
            d = _semi_global_distance(qj, self._jamo[i], cap)
            if d <= cap:
                out.append((i, d))
        out.sort(key=lambda x: (x[1], len(self._keys[x[0]])))
        return out[:limit]

    # ----------------------------------------------------------------- query
    def search(self, query: str, k: int = 8) -> list[TitleMatch]:
        q = squash(query)
        if not q:
            return []
        has_cho = any(c in _CHO_INDEX for c in q)
        try:
            rx = re.compile(query_pattern(q))
        except re.error:
            rx = re.compile(re.escape(q))
        best: dict[int, tuple[float, str, int]] = {}  # entry idx -> (score, kind, start)
        for m in rx.finditer(self._hay):
            i = bisect.bisect_right(self._starts, m.start()) - 1
            if i in best:
                continue
            key = self._keys[i]
            off = m.start() - self._starts[i]
            cover = len(q) / max(1, len(key))
            if has_cho:
                kind, base = "chosung", 0.80
            elif off == 0:
                kind, base = "prefix", 0.85
            else:
                kind, base = "substring", 0.65
            score = base + 0.15 * cover - (0.0 if off == 0 else min(0.05, 0.005 * off))
            if off == 0 and len(q) == len(key):
                score = 1.0 if not has_cho else 0.97
            best[i] = (round(min(score, 1.0), 4), kind, off)
        found = len({self._entries[i][0] for i in best})
        if found < k:
            for i, d in self._fuzzy(q, set(best), k - found + 4):
                key_len = max(1, len(decompose(self._keys[i])))
                best[i] = (round(max(0.3, 0.6 - 0.12 * d - 0.002 * key_len), 4),
                           "fuzzy", -1)
        # one row per note: the best-scoring surface (title or alias) wins
        per_doc: dict[int, tuple[float, int]] = {}
        for i, (score, _kind, _off) in best.items():
            doc = self._entries[i][0]
            if doc not in per_doc or score > per_doc[doc][0]:
                per_doc[doc] = (score, i)
        ranked = sorted(per_doc.values(),
                        key=lambda x: (-x[0], len(self._keys[x[1]]), self._keys[x[1]]))
        out: list[TitleMatch] = []
        for score, i in ranked[:k]:
            doc_id, path, title, surface = self._entries[i]
            out.append(TitleMatch(doc_id, path, title, best[i][1], score, surface))
        return out


def suggest_titles(store, query: str, k: int = 8) -> list[TitleMatch]:
    """Title/alias completion against the store's (cached) title table."""
    matcher = store.cached("hangul_title_matcher",
                           lambda: TitleMatcher(store.title_rows()))
    return matcher.search(query, k=k)


# ------------------------------------------------------------- highlighting
HL_START, HL_END = "", ""

# 조사 / short 어미 stripped from QUERY tokens before highlighting, longest
# first, so '보증금을' highlights '보증금' inside '보증금의'
_JOSA = sorted({
    "은", "는", "이", "가", "을", "를", "의", "에", "에서", "에게", "께", "한테",
    "으로", "로", "와", "과", "도", "만", "까지", "부터", "처럼", "보다", "이랑",
    "랑", "하고", "이나", "나", "요", "이란", "란", "이라", "라", "에는", "에서는",
    "으로는", "로는", "은요", "는요", "이요", "인가", "인가요", "이야", "야",
}, key=len, reverse=True)
_TOKEN_RE = re.compile(r"[0-9A-Za-z가-힣]+")


# verb/adjective endings stripped from a query token to get a stem that also
# matches other inflections ('돌려받으면' → '돌려받'); the whole token stays too
_EOMI = sorted({
    "으면", "면서", "어서", "아서", "는데", "지만", "니까", "으니까", "어요", "아요",
    "었어", "았어", "했어", "였어", "해요", "하면", "해야", "어야", "아야", "었다",
    "았다", "한다", "는다", "을까", "을지", "려고", "으려고", "다고", "냐고", "으면은",
}, key=len, reverse=True)
# question furniture and function words: never highlighted on their own
_HL_STOP = {
    "어떻게", "어떡해", "어떻게든", "해야", "해야지", "해야해", "하면", "했어", "했지", "해요",
    "있어", "있나", "없어", "없나", "뭐야", "뭐지", "뭐였지", "무엇", "누구", "누가", "언제",
    "어디", "어디서", "어느", "어떤", "얼마", "얼마나", "그리고", "그런데", "근데", "그래서",
    "그럼", "그러면", "알려줘", "말해줘", "해줘", "좀", "정말", "진짜", "혹시", "이거", "그거",
    "저거", "이건", "그건", "the", "and", "for", "what", "how", "who", "when", "where", "why",
}
_KIWI_HL = None  # lazily built plain Kiwi (no user dictionary) · False if absent


def _kiwi_terms(query: str) -> list[str]:
    """Content morphemes of the query (nouns, roots, foreign words, numbers,
    verb stems) when Kiwi is installed; [] otherwise."""
    global _KIWI_HL
    if _KIWI_HL is None:
        try:
            from . import morph

            _KIWI_HL = morph._analyzer([]) if morph.available() else False
        except Exception:
            _KIWI_HL = False
    if not _KIWI_HL:
        return []
    try:  # nominal / foreign / number morphemes only: verb stems ('어떻',
        # '돌리') are endings' hosts, and whole tokens already cover verbs
        return [t.form for t in _KIWI_HL.kiwi.tokenize(query)
                if t.tag.split("-", 1)[0] in ("NNG", "NNP", "NR", "SL", "SH", "SN", "XR")]
    except Exception:
        return []


def highlight_terms(query: str) -> list[str]:
    return list(_highlight_terms(query or ""))


@functools.lru_cache(maxsize=256)
def _highlight_terms(query: str) -> tuple[str, ...]:
    """Meaningful terms to highlight for a query, longest first: whole
    whitespace tokens of 2+ chars with their 조사/어미-stripped stems, plus
    Kiwi's content morphemes when installed. Never a lone syllable, never a
    function word or question ending ('못', '해', '어떻게')."""
    q = nfc(query or "")
    terms: set[str] = set()

    def add(t: str) -> None:
        t = t.lower()
        if t in _HL_STOP or (len(t) < 2 and not t.isdigit()):
            return
        terms.add(t)

    for tok in _TOKEN_RE.findall(q):
        add(tok)
        if re.search(r"[가-힣]$", tok):
            for suf in (_JOSA, _EOMI):
                for j in suf:
                    if tok.endswith(j) and len(tok) - len(j) >= 2:
                        add(tok[: -len(j)])
                        break
    for t in _kiwi_terms(q):
        add(t)
    return tuple(sorted(terms, key=len, reverse=True))


# ---- Markdown → plain text for snippets (marks are added on the plain text)
_MD_LINE = [
    (re.compile(r"^\s{0,3}#{1,6}\s+"), ""),                 # heading marker
    (re.compile(r"^\s*>\s?"), ""),                          # blockquote
    (re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?"), ""),  # list / task
]
_MD_INLINE = [
    (re.compile(r"!?\[\[([^\]|#]*)(?:#[^\]|]*)?\|([^\]]+)\]\]"), r"\2"),  # [[t|label]]
    (re.compile(r"!?\[\[([^\]|#]+)(?:#[^\]]*)?\]\]"), r"\1"),             # [[t]] / [[t#h]]
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),                       # image
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),                        # link
    (re.compile(r"==([^=\n]+)=="), r"\1"),                                # ==highlight==
    (re.compile(r"\*\*\*([^*\n]+)\*\*\*"), r"\1"),
    (re.compile(r"\*\*([^*\n]+)\*\*"), r"\1"),
    (re.compile(r"~~([^~\n]+)~~"), r"\1"),
    # '*강조*는': the closing '*' may touch a 조사; the opening must not
    # follow a word char, so 'a*b*c' stays
    (re.compile(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)"), r"\1"),
    (re.compile(r"`([^`\n]+)`"), r"\1"),
    # inline #tags (Obsidian: at least one non-digit · '#121212' stays)
    (re.compile(r"(?<![\w&/#])#(?=[^\s#]*[A-Za-z가-힣_/-])[^\s#,.!?;:()\[\]]+"), ""),
]
_MD_ANY = re.compile(r"[\[=*_~`#]")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def plain_text(text: str) -> str:
    """Markdown body → one plain line: markers, emphasis, wikilink brackets
    (label kept), inline tags and table pipes removed; list items, table rows
    and headings separated by ' · ', wrapped prose joined by a space."""
    out: list[str] = []
    for raw in nfc(text or "").splitlines():
        line = raw
        block = False
        lead = raw.lstrip()[:1]
        if lead and (lead in "#>-*+|" or lead.isdigit()):
            if _TABLE_SEP.match(raw):
                continue
            for rx, rep in _MD_LINE:
                line, n = rx.subn(rep, line, count=1)
                block = block or bool(n)
            if line.strip().startswith("|"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                line, block = " · ".join(c for c in cells if c), True
        if _MD_ANY.search(line):  # fast path: most prose lines have no syntax
            for rx, rep in _MD_INLINE:
                line = rx.sub(rep, line)
        line = " ".join(line.split())
        if not line:
            continue
        if out and (block or out[-1][1]):
            out.append((" · ", False))
        elif out:
            out.append((" ", False))
        out.append((line, block))
    return "".join(s for s, _b in out)


_SPEAKER_MD = re.compile(r"\*\*([^*\s][^*]{0,23})\*\*\s*:")
_SPEAKER = re.compile(r"(?:(?<=\s)|(?<=^))[^\s:*…]{1,24}: ")


def _term_rx(terms: list[str]) -> "re.Pattern[str]":
    # longest alternative first, so '보증금' wins over a shorter prefix
    return re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)))


def _merged_spans(rx, low: str) -> list[tuple[int, int, str]]:
    """Match spans with directly adjacent ones fused: '전세보증금' is one
    mark, not 전세 + 보증금."""
    spans: list[tuple[int, int, str]] = []
    for m in rx.finditer(low):
        if spans and spans[-1][1] == m.start():
            s, _e, t = spans[-1]
            spans[-1] = (s, m.end(), t + m.group(0))
        else:
            spans.append((m.start(), m.end(), m.group(0)))
    return spans


def snippet(text: str, query: str, width: int = 240, context: str = "") -> str:
    """Best ≤`width`-char window of `text` for `query`, with every matched
    term wrapped in U+E000…U+E001. The window maximizes distinct terms hit,
    then total hits; falls back to the text head.

    `context` (the section heading or note title) is shown, marked, in front
    of the window only when the match is there and not in the text, so a
    hit always shows WHY it matched ('결정 사항 · - PG사는 토스로 교체')."""
    # chat-layout notes ('**민수**: …'): show speakers plainly ('민수: …')
    raw, n_speakers = _SPEAKER_MD.subn(r"\1:", nfc(text or ""))
    flat = plain_text(raw)  # snippets are plain text: no Markdown syntax
    if not flat:
        return ""
    terms = highlight_terms(query)
    low = flat.lower()
    spans: list[tuple[int, int, str]] = []
    rx = _term_rx(terms) if terms else None
    if rx is not None:
        spans = _merged_spans(rx, low)
    ctx = plain_text(context or "")
    if not spans and ctx and rx is not None and rx.search(ctx.lower()):
        parts, pos = [], 0
        for s, e, _t in _merged_spans(rx, ctx.lower()):  # offsets map 1:1 onto ctx
            parts += [ctx[pos:s], HL_START + ctx[s:e] + HL_END]
            pos = e
        body = flat[:max(width - len(ctx) - 3, 40)]
        return ("".join(parts) + ctx[pos:] + " · " + body
                + ("…" if len(body) < len(flat) else ""))
    if len(flat) <= width:
        start, end = 0, len(flat)
    elif not spans:
        start, end = 0, width
    else:
        best_key, start = (-1, -1), 0
        for s, _e, _t in spans:
            lo = max(0, s - width // 4)
            hi = lo + width
            inside = [t for ss, ee, t in spans if ss >= lo and ee <= hi]
            key = (len(set(inside)), len(inside))
            if key > best_key:
                best_key, start = key, lo
        start = min(start, max(0, len(flat) - width))
        # a chat snippet that starts mid-message hides WHO said it: snap back
        # to the speaker label when it is close enough to keep the hit inside
        first = next((s for s, e, _t in spans if s >= start), start)
        spk = [m.start() for m in _SPEAKER.finditer(
            flat, max(0, start - width // 3), first)] if n_speakers else []
        if spk and first - spk[-1] < width - 20:
            start = spk[-1]
        elif start > 0:
            # don't cut a word in half at the left edge
            sp = flat.find(" ", start, start + 20)
            if sp != -1:
                start = sp + 1
        end = min(len(flat), start + width)
    out: list[str] = []
    pos = start
    for s, e, _t in spans:
        if s < pos or e > end:
            continue
        out.append(flat[pos:s])
        out.append(HL_START + flat[s:e] + HL_END)
        pos = e
    out.append(flat[pos:end])
    body = "".join(out)
    return ("…" if start > 0 else "") + body + ("…" if end < len(flat) else "")
