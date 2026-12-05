"""Multi-turn retrieval: turn a context-dependent follow-up into a query that
carries the conversation's subject, without an LLM.

"그럼 그 사람은 언제 왔어?" retrieves nothing useful on its own · the subject
lives in an earlier turn ("김지수 면접 결과 알려줘") or in what the previous
answer cited (the note '김지수 면접'). This module:

1. decides whether the current turn is context-dependent (short, led by a
   demonstrative/pronoun/connective, or English it/that/they) · a
   self-contained new question is returned untouched (topic switch);
2. if so, appends salient terms carried over from recent USER turns and from
   the titles the previous answer cited, with recency decay, skipping terms
   the question already has and corpus-boilerplate words.

Optional: `cfg.followup_rewrite` lets one LLM call rewrite the turn into a
standalone query instead (off by default · latency); any failure falls back
to the heuristic.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .hangul import nfc

if TYPE_CHECKING:
    from ..engine import Engine

_TOKEN = re.compile(r"[0-9A-Za-z가-힣][0-9A-Za-z가-힣\-_.]*")
# context-dependence cues (Korean demonstratives/connectives, English pronouns)
_KO_LEAD = ("그럼", "그러면", "그래서", "그런데", "근데", "그건", "그거", "그게", "그걸",
            "그때", "그날", "그 날", "그분", "그 사람", "그사람", "걔", "쟤", "얘", "거기", "저기", "여기",
            "이건", "이거", "이게", "저건", "저거", "아까", "방금", "그쪽", "그중", "그 중",
            "그 ", "이 ", "저 ", "또", "그리고", "그 다음", "다음엔", "그 후")
_KO_ANYWHERE = ("그 사람", "그사람", "그분", "그때", "그날", "그 날", "거기", "그거", "그건", "그게", "그걸",
                "걔", "그 회의", "그 노트", "그 문서", "그 프로젝트", "그 일", "그 얘기",
                "그 내용", "그 건")
_EN_PRON = re.compile(r"\b(it|that|this|they|them|those|these|he|she|him|her|there|then)\b",
                      re.IGNORECASE)
# question furniture / function words never worth carrying
_STOP = {
    "뭐", "뭐야", "뭐지", "뭐였지", "무엇", "언제", "어디", "어디서", "누구", "누가", "어떻게",
    "왜", "몇", "얼마", "어느", "어떤", "그럼", "그러면", "그래서", "그런데", "근데", "그리고",
    "그건", "그거", "그게", "그걸", "그때", "그날", "그분", "사람", "뭐라고", "최종적으로", "이건", "이거", "저건", "아까", "방금",
    "알려줘", "알려", "줘", "해줘", "말해줘", "있어", "있었어", "했어", "했지", "였지", "이야",
    "인가", "정리", "요약", "내용", "관련", "대해", "대한", "좀", "다시", "혹시", "지금",
    "what", "when", "where", "who", "why", "how", "which", "the", "and", "for", "was",
    "were", "did", "does", "about", "tell", "with", "that", "this", "they", "them",
}
_JOSA = ("에서는", "으로는", "에서", "에게", "한테", "까지", "부터", "처럼", "보다", "이랑",
         "으로", "하고", "이나", "은요", "는요", "이요", "에는", "은", "는", "이", "가", "을",
         "를", "에", "로", "와", "과", "도", "만", "랑", "요")
# "의" is deliberately absent: 회의/주의/동의 end in it, and a possessive
# left on (김지수의) still matches through the bigram index.
# predicate forms carry no subject: '제안한', '다뤘습니다', '정했어'
_PREDICATE = re.compile(r"(습니다|니다|했어|했지|했다|한다|해요|어요|아요|였어|었어|겠어|"
                        r"는데|지만|어서|아서|으면|하자|자고|라고|해서|하는|하던|했던|제안한|결정한)$")


_DATEWORD = re.compile(r"^(\d+(년|월|일|시|분|주|주일)|[월화수목금토일]요일|오전|오후|"
                       r"\d{1,2}/\d{1,2})$")


# copula / sentence endings glued to a noun ("김지수입니다", "누구야")
_ENDINGS = ("이었습니다", "였습니다", "입니다", "이에요", "이었어", "이었다", "였어요", "였어",
            "였다", "였지", "예요", "이야", "이다", "이지", "야")


def _stem(tok: str) -> str:
    tok = tok.rstrip(".-_")
    if re.search(r"[가-힣]$", tok):
        for e in _ENDINGS:
            if tok.endswith(e) and len(tok) - len(e) >= 2:
                tok = tok[: -len(e)]
                break
        for j in _JOSA:
            if tok.endswith(j) and len(tok) - len(j) >= 2:
                return tok[: -len(j)]
    return tok


def content_terms(text: str) -> list[str]:
    out: list[str] = []
    for tok in _TOKEN.findall(nfc(text or "")):
        s = _stem(tok)
        low = s.lower()
        if len(s) < 2 or low in _STOP or s.isdigit() and len(s) < 4:
            continue
        if re.search(r"[가-힣]$", s) and _PREDICATE.search(s):
            continue
        if low not in (t.lower() for t in out):
            out.append(s)
    return out


def is_context_dependent(question: str) -> bool:
    q = nfc(question).strip()
    if not q:
        return False
    if any(q.startswith(c) for c in _KO_LEAD):
        return True
    if any(c in q for c in _KO_ANYWHERE):
        return True
    if _EN_PRON.search(q) and len(q.split()) <= 8:
        return True
    # very short turn with at most one content word ("보증금은?", "날짜는?")
    terms = content_terms(q)
    compact = len(re.sub(r"\s+", "", q))
    return compact <= 8 and len(terms) <= 1


def _cited_titles(turn: dict) -> list[str]:
    out: list[str] = []
    for key in ("sources", "cited_sources"):
        for s in turn.get(key) or []:
            if isinstance(s, dict) and s.get("title"):
                if "cited" in turn and isinstance(turn.get("cited"), list) and s.get("n") \
                        and s["n"] not in turn["cited"]:
                    continue
                out.append(str(s["title"]))
    for t in turn.get("cited_titles") or []:
        out.append(str(t))
    return out


def followup_query(question: str, history: list[dict[str, Any]] | None,
                   store=None, max_terms: int = 6) -> tuple[str, list[str]]:
    """(retrieval query, carried terms). Unchanged question and [] when the
    turn is self-contained or there is no usable history."""
    history = [h for h in (history or []) if isinstance(h, dict)
               and h.get("role") in ("user", "assistant")]
    if not history or not is_context_dependent(question):
        return question, []
    have = {t.lower() for t in content_terms(question)}
    scored: dict[str, float] = {}
    order: list[str] = []
    weight = 1.0
    user_turns = 0
    for turn in reversed(history):
        if turn["role"] == "assistant":
            # the previous answer's cited notes name the entity a pronoun
            # points at; its free text is a weaker (often verbose) signal
            for t in _cited_titles(turn):
                for term in content_terms(t):
                    k = term.lower()
                    if k not in have:
                        scored[k] = scored.get(k, 0.0) + 1.2 * weight
                        order.append(term)
            for term in content_terms(str(turn.get("content", "")))[:12]:
                k = term.lower()
                # a date in the answer is the answer ("12월 3일입니다"), not
                # the subject · carrying it would turn on the temporal filter
                if _DATEWORD.match(term):
                    continue
                if k not in have:
                    scored[k] = scored.get(k, 0.0) + 0.35 * weight
                    order.append(term)
        else:
            user_turns += 1
            for term in content_terms(str(turn.get("content", ""))):
                k = term.lower()
                if k not in have:
                    scored[k] = scored.get(k, 0.0) + 1.0 * weight
                    order.append(term)
            weight *= 0.5  # decay per user turn going back
            if user_turns >= 3:
                break
    if not scored:
        return question, []
    # corpus-boilerplate terms carry no subject (present in >5% of chunks)
    if store is not None:
        try:
            n = max(1, store.chunk_count())
            floor = max(0.05 * n, 4.0)
            for k in list(scored):
                if store.token_chunk_df(k) > floor:
                    scored[k] *= 0.3
        except Exception:
            pass
    surface: dict[str, str] = {}
    for term in order:
        surface.setdefault(term.lower(), term)
    best = sorted(scored, key=lambda k: -scored[k])[:max_terms]
    carried = [surface[k] for k in best if scored[k] >= 0.2]
    if not carried:
        return question, []
    return f"{question} {' '.join(carried)}", carried


def rewrite_with_llm(engine: "Engine", question: str, history: list[dict]) -> str | None:
    """One-call LLM rewrite into a standalone query (cfg.followup_rewrite)."""
    turns = "\n".join(f"{h.get('role')}: {str(h.get('content', ''))[:300]}"
                      for h in history[-6:])
    try:
        out = engine.llm.generate(
            "대화의 마지막 질문을 앞선 대화 없이도 이해되는 하나의 검색 질의로 다시 써라. "
            "질의만 출력하라.\n\n" + turns + f"\nuser: {question}\n\n검색 질의:",
            temperature=0.0, max_output_tokens=96)
    except Exception:
        return None
    out = (out or "").strip().splitlines()[0].strip() if out else ""
    return out or None


def resolve_query(engine: "Engine", question: str,
                  history: list[dict] | None) -> tuple[str, list[str]]:
    """The query to retrieve with for this turn (heuristic, or LLM rewrite
    when cfg.followup_rewrite is on and the turn is context-dependent)."""
    q, carried = followup_query(question, history, store=engine.store)
    if carried and getattr(engine.cfg, "followup_rewrite", False):
        rewritten = rewrite_with_llm(engine, question, history or [])
        if rewritten:
            return rewritten, carried
    return q, carried
