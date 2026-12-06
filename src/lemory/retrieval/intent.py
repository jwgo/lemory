"""Query-intent heuristics (rule-based, KR/EN, zero API).

`is_enumeration_query` detects questions whose answer is a LIST or COUNT
scattered across notes ("What books has Melanie read?", "어떤 활동들을 했지?",
"How many times..."). Such questions need wider retrieval than a single-fact
lookup: the evidence is several separate mentions, each individually a weak
match. ask() doubles its retrieval depth for them.
"""

from __future__ import annotations

import re

_EN_LIST_RE = re.compile(
    r"\b(all|every|each|list|besides|apart from|other than|how many|how often|"
    r"how much|what (?:are|were)|which (?:are|were))\b",
    re.IGNORECASE,
)
# "What books has ...", "Which cities does ..." — interrogative + plural noun
# (auxiliaries like does/has/is are excluded so "What does X mean?" stays single)
_EN_PLURAL_RE = re.compile(
    r"^\s*(what|which)\s+"
    r"(?:(?!does\b|has\b|is\b|was\b|kind\b|sort\b)\w+\s+){0,2}"
    r"(?!does\b|has\b|is\b|was\b|kind\b|sort\b)(\w{3,}(?<!s)(?<!')s)\b",
    re.IGNORECASE,
)
_KR_LIST_RE = re.compile(
    r"모두|전부|몇\s*(개|번|명|권|가지)|얼마나\s*(자주|많이)|어떤\s*것들|뭐들|"
    r"들(?:을|이|은|도)?\s*(있|했|말했|언급|뭐|무엇)"
)


def is_enumeration_query(query: str) -> bool:
    q = query.strip()
    return bool(_EN_LIST_RE.search(q) or _EN_PLURAL_RE.match(q) or _KR_LIST_RE.search(q))


def adaptive_k(query: str, k: int, multiplier: float = 2.0, cap: int = 24) -> int:
    """Retrieval depth for a query: widened for enumeration/count questions,
    up to `cap`. Widening never narrows: a base depth already above the cap
    is kept as is (a list question must not see fewer chunks than a lookup)."""
    if multiplier > 1.0 and is_enumeration_query(query):
        return max(k, min(cap, int(round(k * multiplier))))
    return k


# --------------------------------------------------------------------------
# RETRIEVAL-3: aggregate / ordering / comparison intent and sub-queries.
# A question whose evidence is spread over several notes ("몇 번", "총",
# "which came first", "A보다 B") cannot be answered by one query's top hits:
# the sessions share a topic, not the question's words. These helpers are
# rule-based (KR/EN), zero-LLM, and only ever ADD candidates.

_KO_COUNT_RE = re.compile(
    r"몇\s*(?:개|번|명|권|가지|편|벌|점|마리|살|시간|분|일|주|달|개월|년|페이지|종목|대|곳|회|군데|잔|병|켤레|장)"
    r"|며칠|(?<![가-힣])총(?=\s|\d|합|액|계|몇|비용|금액|인원|지출|매출)|모두|전부|합쳐|통틀어|지금까지|얼마나\s*(?:자주|많이|더|오래|걸)|얼마를|얼마였|얼마야|얼마인")
_KO_ORDER_RE = re.compile(
    r"먼저|순서|나중에|가장\s*(?:최근|먼저|처음|마지막|늦)|어느\s*(?:것|쪽|게)|어떤\s*(?:걸|것|게)\s*먼저"
    r"|사이에|보다\s|차이|아니면|중에|중\s")
_EN_COUNT_RE = re.compile(
    r"\b(?:how\s+many|how\s+much|how\s+often|how\s+long|in\s+total|total|altogether|"
    r"all\s+the|list|so\s+far)\b", re.IGNORECASE)
_EN_ORDER_RE = re.compile(
    r"\b(?:first|order|earlier|later|most\s+recently|compared|than|between|before|after|"
    r"difference|or)\b", re.IGNORECASE)


_KO_SUMMARY_RE = re.compile(r"요약|총정리|정리해\s*줘|전반적|종합")
_EN_SUMMARY_RE = re.compile(
    r"\b(?:summari[sz]e|summary|recap|overview|combined|across\s+(?:all|my))\b",
    re.IGNORECASE)


def aggregate_intent(query: str) -> str | None:
    """'order' (which came first / compare two things), 'count' (how many /
    total / list), 'summary' (summarize / recap / the combined picture, or a
    question naming 3+ things in an inline list), or None for a single-fact
    question."""
    q = query.strip()
    if _KO_ORDER_RE.search(q) or _EN_ORDER_RE.search(q):
        return "order"
    if _KO_COUNT_RE.search(q) or _EN_COUNT_RE.search(q) or is_enumeration_query(q):
        return "count"
    if _KO_SUMMARY_RE.search(q) or _EN_SUMMARY_RE.search(q) or _inline_list(q):
        return "summary"
    return None


_LIST_TAIL_RE = re.compile(r"^(?:and|or|as\s+well\s+as|및|그리고|또)\s", re.IGNORECASE)


def _inline_list(query: str) -> bool:
    """3+ comma-separated items closed by a conjunction ('my A, B, C, and
    D' / 'A, B, 그리고 C'): every middle segment a short phrase (1-6 words)."""
    parts = re.split(r"[,，、]\s*", query.strip())
    for j in range(2, len(parts)):
        if _LIST_TAIL_RE.match(parts[j]):
            return all(1 <= len(x.split()) <= 6 for x in parts[1:j])
    return False


_WORD_RE = re.compile(r"\S+")
_CONTENT_RE = re.compile(r"[0-9A-Za-z가-힣]{2,}")


def _n_content(s: str) -> int:
    return len(_CONTENT_RE.findall(s))


# split points between two alternatives / two events, tried in order
_SPLITS = [
    re.compile(r",?\s*아니면\s+"),
    re.compile(r",?\s+or\s+(?:the\s+|my\s+|a\s+)?", re.IGNORECASE),
    re.compile(r"(?<=[가-힣A-Za-z0-9'\"])보다\s+"),
    re.compile(r"\s+(?:compared\s+to|compared\s+with|than)\s+(?:the\s+|my\s+)?", re.IGNORECASE),
    # 'X 며칠 전에 Y', 'How many days before I X did I Y'
    re.compile(r"\s*(?:며칠|몇\s*주|몇\s*달|몇\s*개월|몇\s*년)\s*(?:전에|후에|뒤에)\s+"),
    re.compile(r"\s+did\s+I\s+", re.IGNORECASE),
    re.compile(r"\s+and\s+(?:the\s+day\s+|my\s+|the\s+)?", re.IGNORECASE),
]
# Korean conjunction particles at a word end, followed later by a cue that
# the two conjuncts are being combined / compared ('A와 B 중', 'A과 B 사이',
# 'A와 B에서 총'). The LAST such conjunction before the cue is the split.
_KO_CONJ_RE = re.compile(r"(?<=[가-힣A-Za-z0-9'\"])(?:이랑|랑|하고|와|과)\s+")
_KO_CONJ_CUE_RE = re.compile(r"중|사이|총|모두|둘|두\s|합|각각|보다|차이")


def _halves(query: str) -> tuple[str, str] | None:
    q = query.strip()
    for rx in _SPLITS:
        m = rx.search(q)
        if m and m.start() > 0:
            return q[:m.start()], q[m.end():]
    cue = _KO_CONJ_CUE_RE.search(q)
    if cue:
        last = None
        for m in _KO_CONJ_RE.finditer(q[:cue.start()]):
            last = m
        if last is not None and last.start() > 0:
            return q[:last.start()], q[last.end():]
    return None


def _list_items(query: str) -> list[str]:
    """'워크숍, 강연, 컨퍼런스에 참석' / 'workshops, lectures, and conferences'
    -> one query per item with the list replaced by that item."""
    m = re.search(r"((?:[^\s,]+,\s+){1,6}(?:(?:and|or|및|그리고)\s+)?[^\s,?]+)", query)
    if not m:
        return []
    run = m.group(1)
    items = [x.strip() for x in re.split(r",\s+(?:(?:and|or|및|그리고)\s+)?|\s+(?:and|or|및)\s+",
                                         run) if x.strip()]
    if len(items) < 3:
        return []
    return [query[:m.start()] + it + query[m.end():] for it in items[:4]]


def sub_queries(query: str, max_n: int = 3) -> list[str]:
    """Deterministic sub-queries for an aggregate / comparison question: the
    two sides of an 'A or B' / 'A보다 B' / 'A와 B 중' / 'between A and B'
    split (a side too short to stand alone borrows the other side's frame),
    each item of an inline list, and each quoted name. Never includes the
    original query; [] when nothing splits."""
    out: list[str] = []
    items = _list_items(query)
    out.extend(items)
    h = _halves(query)
    if h and not items:
        left, right = h
        lw, rw = _WORD_RE.findall(left), _WORD_RE.findall(right)
        if _n_content(left) < 3 and len(rw) > 1:
            # 'A랑 | B 중에 뭘 먼저 샀지?' -> 'A 중에 뭘 먼저 샀지?'
            left = left + " " + " ".join(rw[1:])
        if _n_content(right) < 3 and len(lw) > 1:
            # 'Which did I visit first, the museum | zoo?' -> the frame in
            # front of the item: 'Which did I visit first, the zoo'
            right = " ".join(lw[:-1]) + " " + right.strip(" ?.!,")
        out.extend([left.strip(" ,?"), right.strip(" ,?")])
    for qm in re.finditer(r"['\"“‘]([^'\"”’]{3,80})['\"”’]", query):
        out.append(qm.group(1))
    seen: set[str] = set()
    res: list[str] = []
    base = query.strip().lower()
    for x in out:
        k = x.strip().lower()
        if k and k != base and k not in seen and _n_content(x) >= 1:
            seen.add(k)
            res.append(x.strip())
    return res[:max_n]
