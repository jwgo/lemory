"""ask(): retrieve, then answer with citations grounded in the vault."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..storage import ChunkHit
from .entity_cards import CARD_HEADING

if TYPE_CHECKING:
    from ..engine import Engine

# A "what should I…" question is answered from the user's own situation, not
# with generic tips. Measured blind on 60 Korean dev questions (Haiku, same
# contexts): the preference questions went from 1/4 to 4/4 right and nothing
# else moved beyond grader noise. A second clause pushing the model to compute
# totals was measured alongside and dropped: it made answers more cautious.
TAILOR_CLAUSE = (
    "For a request for advice or suggestions, tailor the answer to what the notes "
    "say about the user's own situation, possessions, habits and preferences "
    "rather than giving generic tips."
)

SYSTEM = (
    "You answer questions using ONLY the provided notes from the user's personal "
    "knowledge base. Cite sources inline as [n] using the note numbers given. "
    "Each note shows its date; when notes disagree, the most recent note states "
    "the current fact · prefer it and treat older notes as superseded. "
    "A note labelled 'standing instruction' is something the user asked you to always "
    "do (or a preference they stated): follow it when it applies to the question. "
    "A note labelled 'entity card' describes a person, customer or thing that the "
    "other notes mention only by name or ID · use it to resolve who/what that is. "
    "If the notes do not contain the answer, say you don't know · do not invent facts. "
    + TAILOR_CLAUSE + " "
    "Be direct and concise. Answer in the user's language."
)


@dataclass
class Answer:
    text: str
    sources: list[ChunkHit] = field(default_factory=list)
    # deep mode: the evidence-gathering steps taken ({"round", "action",
    # "label", "arg", "found"}) and how the loop ended
    steps: list[dict] = field(default_factory=list)
    outcome: str = ""

    def render_sources(self) -> str:
        lines = []
        for i, h in enumerate(self.sources, 1):
            sub = h.subheading()
            lines.append(f"[{i}] {h.path}" + (f" › {sub}" if sub else ""))
        return "\n".join(lines)


def build_prompt(context: str, question: str, instruction: str = "ANSWER:") -> str:
    """The one prompt template for grounded answering · production ask() and
    the e2e benchmark must share it so benchmark numbers describe the real
    ask() path."""
    return f"NOTES:\n{context}\n\nQUESTION: {question}\n\n{instruction}"


def build_context(hits: list[ChunkHit], max_chars: int = 14000,
                  store=None, neighbor_chars: int = 0,
                  turn_neighbor_chars: int = 0, start: int = 1) -> str:
    """Numbered evidence blocks for the generator. With `store` and
    neighbor_chars > 0, each block is expanded with the tail of the previous
    chunk and the head of the next (Cerebras-style post-ranking expansion):
    ranking already decided WHAT to read; this restores the preconditions and
    caveats the chunk boundary cut away. Selection is unchanged.
    turn_neighbor_chars: the same expansion for speaker-turn chunks only (a
    user turn gets the reply it drew, a reply piece the question before it).
    start: the number of the first block (blocks appended after an earlier
    context keep one [n] sequence)."""
    from datetime import datetime

    parts = []
    used = 0
    for i, h in enumerate(hits, start):
        date_tag = ""
        if h.doc_date > 0:
            date_tag = f" ({datetime.fromtimestamp(h.doc_date).date().isoformat()})"
        head = f"[{i}] {h.title}{date_tag}" + (f" › {h.heading}" if h.heading else "")
        body = h.text
        n_chars = neighbor_chars
        if (not n_chars and turn_neighbor_chars and store is not None
                and store.role_of(h)):
            n_chars = turn_neighbor_chars
        if h.heading in (STANDING_LABEL, CARD_HEADING):
            n_chars = 0  # an instruction excerpt / entity card reads alone
        if store is not None and n_chars > 0:
            prev_t, next_t = store.adjacent_chunks(h.chunk_id)
            if prev_t:
                body = f"…{prev_t[-n_chars:]}\n{body}"
            if next_t:
                body = f"{body}\n{next_t[:n_chars]}…"
        block = f"{head}\n{body}\n"
        if used + len(block) > max_chars:
            break
        parts.append(block)
        used += len(block)
    return "\n".join(parts)


def _decompose(engine: "Engine", question: str, n: int = 3) -> list[str]:
    """Deep mode: LLM splits a hard question into the sub-facts it needs.
    One call; failures degrade to no decomposition."""
    try:
        data = engine.llm.generate_json(
            "Break this question about a personal notes vault into up to "
            f"{n} independent sub-questions, each asking for ONE fact needed "
            'to answer it. Return JSON: {"queries": ["..."]}\n\n'
            f"QUESTION: {question}",
            temperature=0.2, max_output_tokens=256,
        )
        subs = [q.strip() for q in data.get("queries", []) if isinstance(q, str)]
        return [q for q in subs if q and q.lower() != question.lower()][:n]
    except Exception:
        return []


def standing_hits(engine: "Engine", question: str) -> list[ChunkHit]:
    """The user's own standing instructions/preferences (📌 turns, detected at
    index time) that bear on this question: cosine to the question at or above
    cfg.standing_min_sim, best first, at most cfg.standing_max. Zero-LLM; no
    store of its own · they are ordinary chunks of the chat notes, so editing
    or deleting the note retracts them. Shown with an explicit label."""
    cfg = engine.cfg
    n = int(getattr(cfg, "standing_max", 0) or 0)
    if n <= 0:
        return []
    pins = engine.store.turn_index()["pins"]
    if not pins:
        return []
    try:
        qv = engine.embed_query_cached(question)
    except Exception:
        return []  # keyless / embedder not ready: precision first, inject nothing
    sims = engine.store.chunk_sims(qv, pins)
    floor = float(getattr(cfg, "standing_min_sim", 1.0))
    best = sorted((s, c) for c, s in sims.items() if s >= floor)[::-1][:n]
    if not best:
        return []
    from ..ingestion.markdown import standing_excerpt

    metas = engine.store.get_chunks([c for _, c in best])
    out: list[ChunkHit] = []
    for s, c in best:
        m = metas.get(c)
        if m is None:
            continue
        m.text = standing_excerpt(m.text)
        m.heading = STANDING_LABEL
        m.score = float(s)
        out.append(m)
    return out


# the heading a standing instruction is shown under in the context
STANDING_LABEL = "📌 사용자 지침 (standing instruction / preference the user stated)"


# --------------------------------------------------------- context budget
# auto budgets (cfg.ask_k / cfg.ask_context_chars = 0): a cloud answer model
# reads 40 chunks / 40k chars, a local or small model 8 / 14k (the old fixed
# default). Measured with a Haiku answerer (20-60 questions each, directional):
# 24 chunks instead of 8 moved HERB .24 → .33 and Korean multi-session 0/6 →
# 2/6, MEME flat, but verbatim-recitation questions went 2/2 → 0/2 · so a
# question that explicitly asks for exact wording keeps the tight budget.
# The cloud chunk cap then went 20 → 40: at 20 the chunk cap, not the 40k
# chars, ended the context (about half the chars used). Gold units in the
# answer context, dev split, zero LLM: EngramaBench .686 → .788, its Korean
# translation .622 → .724, HERB gold answer strings 88 → 119 of 155. Haiku
# answers (dev, paired): HERB .44 → .54 (n=51), Korean EngramaBench .75 →
# .77 (n=60, flat). About twice the input tokens per cloud answer; the
# first 20 chunks are unchanged.
CLOUD_BUDGET = (40, 40000)
LOCAL_BUDGET = (8, 14000)
_VERBATIM_RE = re.compile(
    r"verbatim|word[- ]for[- ]word|exact (?:words?|wording|phrasing)"
    r"|\bquote (?:it|them|that|this|exactly|directly|verbatim)\b|\brecite\b"
    r"|원문 ?그대로|원문을 (?:보여|알려|적어|옮겨)|글자 그대로|토씨|문구 ?그대로"
    r"|그대로 (?:인용|옮겨|적어|읊어)|인용해 ?(?:줘|주세요|줄래)",
    re.IGNORECASE)


def wants_verbatim(question: str) -> bool:
    """True only when the question explicitly asks for exact wording (quote /
    verbatim / 원문 / 글자 그대로 …). Deliberately narrow: precise by
    construction, it misses implicit recitation requests."""
    return bool(_VERBATIM_RE.search(question or ""))


def cloud_answerer(engine: "Engine") -> bool:
    """Does a cloud model answer? Anthropic / Gemini, or OpenAI's own API ·
    an OpenAI-compatible LOCAL server (openai_base_url: Ollama, LM Studio)
    and on-device models get the local budget."""
    cfg = engine.cfg
    try:
        lp = cfg.resolved_llm_provider()
    except Exception:
        return False
    if lp in ("anthropic", "gemini"):
        return True
    return lp == "openai" and not (getattr(cfg, "openai_base_url", "") or "").strip()


def cards_enabled(engine: "Engine") -> bool:
    """Entity cards for this answer: cfg.entity_cards forces them on;
    cfg.entity_cards_cloud turns them on when a cloud model answers."""
    cfg = engine.cfg
    if getattr(cfg, "entity_cards", False):
        return True
    return bool(getattr(cfg, "entity_cards_cloud", False)) and cloud_answerer(engine)


def ask_budget(engine: "Engine", question: str = "",
               k: int | None = None) -> tuple[int, int]:
    """(k, context chars) for one answer. An explicit k wins; then
    cfg.ask_k / cfg.ask_context_chars when > 0; else the auto budget for
    the answer model (tight for explicit verbatim requests)."""
    cfg = engine.cfg
    auto = LOCAL_BUDGET if (wants_verbatim(question) or not cloud_answerer(engine))         else CLOUD_BUDGET
    cfg_k = int(getattr(cfg, "ask_k", 0) or 0)
    cfg_chars = int(getattr(cfg, "ask_context_chars", 0) or 0)
    kk = int(k) if k else (cfg_k if cfg_k > 0 else auto[0])
    chars = cfg_chars if cfg_chars > 0 else auto[1]
    return max(1, kk), max(1000, chars)


def _breadth_heads(engine: "Engine", query: str, k: int) -> int | None:
    """Note-diverse slot count for ask()'s evidence, or None when breadth
    does not apply (off, or no aggregate intent): ceil(k * cfg.
    aggregate_ask_heads). An answer needs the answer-bearing turns inside
    the notes found as well as the notes themselves, and its context budget
    is fixed, so it keeps fewer note-diverse slots than a search result
    list does (cfg.aggregate_search_heads)."""
    import math

    cfg = engine.cfg
    frac = float(getattr(cfg, "aggregate_ask_heads", 1.0) or 0.0)
    if int(getattr(cfg, "aggregate_note_cap", 0) or 0) <= 0 or frac >= 1.0:
        return None
    from .intent import aggregate_intent
    from .search import parse_operators

    if aggregate_intent(parse_operators(query)[0]) is None:
        return None
    return max(1, math.ceil(k * max(0.0, frac)))


def gather(engine: "Engine", question: str, k: int | None = None, deep: bool = False,
           query: str | None = None, **search_kw) -> list[ChunkHit]:
    """Retrieval half of ask(): the evidence hits for `question` (searched as
    `query` when a follow-up rewrite applies; search_kw = scope filters)."""
    from .intent import adaptive_k
    from .search import hybrid_search

    if not k:
        k = ask_budget(engine, question)[0]
    # list/count questions have evidence scattered across many notes — widen
    # retrieval so the generator sees every mention, not just the strongest
    k = adaptive_k(question, k, engine.cfg.adaptive_list_k)
    scoped = {kk: v for kk, v in search_kw.items() if v}
    heads = _breadth_heads(engine, query or question, k)
    # heads: on an aggregate question under breadth (cfg.aggregate_note_cap)
    # the leading slots go to distinct notes, the rest to the best further
    # turns of the notes found (turn selection, cfg.aggregate_ask_heads)
    if scoped:
        hits = hybrid_search(engine, query or question, k=k, heads=heads, **scoped).hits
    elif heads is not None:
        hits = engine.search(query or question, k=k, heads=heads)
    else:
        hits = engine.search(query or question, k=k)
    if deep:
        # agentic round: retrieve each sub-question separately and merge —
        # multi-fact questions whose facts never co-occur in one chunk get
        # every leg of their evidence into the context. Costs one LLM call
        # plus a few lexical/vector searches; opt-in (`lemory ask --deep`).
        seen = {h.chunk_id for h in hits}
        for sub in _decompose(engine, question):
            for h in engine.search(sub, k=max(3, k // 2)):
                if h.chunk_id not in seen:
                    seen.add(h.chunk_id)
                    hits.append(h)
    return hits


def compose(engine: "Engine", question: str,
            hits: list[ChunkHit], max_chars: int | None = None,
            extra: list[ChunkHit] | None = None) -> tuple[list[ChunkHit], str]:
    """Prompt half of ask(): (hits in the order the prompt numbers them,
    prompt). Citations [n] index into the returned list. Standing
    instructions that bear on the question lead the list (standing_hits),
    labelled, and are not repeated further down. Entity cards (cfg.
    entity_cards) follow the primary hits under their own share of the
    budget; `extra` (deep-mode evidence) follows everything, numbered on."""
    if max_chars is None:
        max_chars = ask_budget(engine, question)[1]
    if getattr(engine.cfg, "ask_skip_ask_logs", True):
        # a logged 묻기 thread restates earlier AI answers: citing it would
        # let an answer vouch for itself (it stays findable by search)
        from ..ingestion.chat_import import is_ask_log

        hits = [h for h in hits if not is_ask_log(engine.cfg, h.path)]
    pins = standing_hits(engine, question)
    if pins:
        ids = {p.chunk_id for p in pins}
        hits = pins + [h for h in hits if h.chunk_id not in ids]
    if engine.cfg.context_order == "curriculum":
        # CDS-inspired (arXiv:2605.13511): present evidence as a smooth
        # embedding-space trajectory instead of fusion-rank order — selection
        # is unchanged, only the reading order of the context. The query
        # vector is already cached from the search above.
        from .curriculum import curriculum_order

        try:
            qv = engine.embed_query_cached(question)
        except Exception:
            qv = None
        hits = curriculum_order(engine, qv, hits)
    if engine.cfg.context_style == "compact":
        from .compact import build_compact_context

        context = build_compact_context(engine, question, hits)
    else:
        # speaker-turn chunks always read with their neighbouring turns: a
        # turn alone lacks the question/answer it belongs to. Measured at
        # 3000 tokens, off → on: BEAM beam01-05 n=90 ctx unit recall
        # .606 → .625; lme_ko n=120 unit recall .652 → .657, all-units
        # .538 → .563, but ctx note_all .683 → .650; MEME n=296 ctx note_all
        # .743 → .733. Keep-or-revert is open.
        context = build_context(
            hits, max_chars=max_chars, store=engine.store,
            neighbor_chars=engine.cfg.context_neighbor_chars
            if engine.cfg.context_neighbors else 0,
            turn_neighbor_chars=engine.cfg.context_neighbor_chars)
        if cards_enabled(engine):
            from .entity_cards import entity_cards

            share = float(getattr(engine.cfg, "entity_cards_share", 0.15) or 0.0)
            room = min(int(max_chars * share), max_chars - len(context))
            cards = entity_cards(engine, hits, room,
                                 int(getattr(engine.cfg, "entity_cards_max", 24) or 0))
            if cards:
                context = context + "\n" + build_context(
                    cards, max_chars=10**9, start=len(hits) + 1)
                hits = hits + cards
    if extra:
        context = context + "\n" + build_context(extra, max_chars=10**9,
                                                  start=len(hits) + 1)
        hits = hits + list(extra)
    return hits, build_prompt(context, question)


def answer(engine: "Engine", question: str, k: int | None = None,
           deep: bool = False, on_step=None) -> Answer:
    kk, chars = ask_budget(engine, question, k)
    if deep:
        from .deep import deep_answer

        return deep_answer(engine, question, k=kk, max_chars=chars, on_step=on_step)
    hits = gather(engine, question, k=kk)
    if not hits:
        return Answer(text="I couldn't find anything relevant in the vault.", sources=[])
    hits, prompt = compose(engine, question, hits, max_chars=chars)
    text = engine.llm.generate(prompt, system=SYSTEM, temperature=0.1)
    return Answer(text=text.strip(), sources=hits)
