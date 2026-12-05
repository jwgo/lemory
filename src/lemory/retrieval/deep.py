"""Multi-step answering ('깊이 묻기', ask --deep).

One retrieval pass answers most questions. Some need a second look: an ID
the first pass mentions but never explains, a list spread over many notes, a
note whose relevant part sits further down. Here the answer model is shown
the question and the first-pass evidence and may ask for up to
cfg.deep_rounds rounds of actions from a CLOSED set, by a strict JSON
protocol:

    search(query)          ranked hybrid search (the normal ask() retriever)
    grep(pattern)          exact, case-insensitive literal match over notes
    read(path, start, end) a line range of one indexed note
    links(path)            notes linked to / from a note

Each result is appended inline to the evidence (capped per result and in
total), numbered on from the first pass, so the final answer cites it like
any other source. The loop is provider-agnostic (plain generate() calls)
and fails safe: malformed JSON → answer from the evidence at hand; an
unknown action is skipped; rounds and characters are hard-capped; the model
can stop with {"answer": true} or exit with {"insufficient": true}.

Every action goes through Engine verbs, so the model can only see what the
index holds (privacy opt-outs and excluded folders stay invisible).
Answer QUALITY of this loop is unmeasured without an API key · tests drive
it with scripted fake LLMs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Generator

from ..storage import ChunkHit

if TYPE_CHECKING:
    from ..engine import Engine

ACTIONS = ("search", "grep", "read", "links")
LABELS = {
    "search": "검색 중",
    "grep": "정확 일치 찾는 중",
    "read": "노트 읽는 중",
    "links": "연결 따라가는 중",
    "plan": "근거 살피는 중",
    "answer": "답변 쓰는 중",
}
MAX_ROUNDS = 6
MAX_ACTIONS_PER_ROUND = 3
RESULT_CHARS = 3000
DEEP_HEADING = "🔎 추가 근거"

PLAN_SYSTEM = (
    "You gather evidence from the user's personal notes so that a question can be "
    "answered correctly. You never answer the question yourself here. You reply "
    "with exactly one JSON object and no other text."
)

PROTOCOL = """Decide whether the numbered evidence above is enough to answer the QUESTION.
Reply with ONE JSON object and nothing else:
- enough evidence:            {"answer": true}
- the notes cannot answer it: {"insufficient": true, "reason": "<one sentence>"}
- otherwise, up to 3 actions: {"actions": [
    {"action": "search", "query": "<words to search for>"},
    {"action": "grep", "pattern": "<exact text, ID or name>"},
    {"action": "read", "path": "<note path as shown>", "start": 1, "end": 80},
    {"action": "links", "path": "<note path as shown>"}]}
search: ranked meaning+keyword search. grep: exact case-insensitive text match over all
notes, best for IDs, names, numbers and quoted phrases. read: lines of one note (1-based).
links: notes linked to or from a note. Do not repeat an action already taken."""

_NO_EVIDENCE = {
    "ko": "노트에서 이 질문에 답할 근거를 찾지 못했습니다.",
    "en": "I couldn't find evidence in the notes to answer this.",
}


@dataclass
class DeepState:
    hits: list[ChunkHit] = field(default_factory=list)    # first pass
    extra: list[ChunkHit] = field(default_factory=list)   # added by actions
    steps: list[dict] = field(default_factory=list)
    outcome: str = ""      # answer | cap | fallback | insufficient | stalled | budget | empty
    reason: str = ""


def _lang(question: str) -> str:
    return "ko" if re.search(r"[가-힣]", question or "") else "en"


def insufficient_text(question: str, reason: str = "") -> str:
    base = _NO_EVIDENCE[_lang(question)]
    return f"{base} ({reason.strip()[:200]})" if reason and reason.strip() else base


def parse_plan(text: str) -> dict[str, Any] | None:
    """The model's JSON reply, or None when it is not one JSON object."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S).strip()
    try:
        data = json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, flags=re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


class _Ids:
    """Negative chunk ids for synthetic evidence (never collide with real
    chunks, nor with entity cards, which use -doc_id)."""

    def __init__(self) -> None:
        self.n = 10_000_000

    def next(self) -> int:
        self.n += 1
        return -self.n


def _cap(text: str, n: int = RESULT_CHARS) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _doc_meta(engine: "Engine", path: str) -> tuple[int, float]:
    d = engine.store.get_doc_by_path(path)
    if d is None:
        return 0, 0.0
    return d.id, engine.store.doc_dates().get(d.id, 0.0)


def _run_action(engine: "Engine", act: dict[str, Any], seen_chunks: set[int],
                ids: _Ids, k: int) -> tuple[list[ChunkHit], dict[str, Any]]:
    """Execute one action → (new evidence, step record). Never raises."""
    name = str(act.get("action", "")).strip().lower()
    step: dict[str, Any] = {"action": name, "label": LABELS.get(name, name)}
    try:
        if name == "search":
            q = str(act.get("query", "")).strip()[:300]
            step["arg"] = q
            if not q:
                step["error"] = "empty query"
                return [], step
            new = [h for h in engine.search(q, k=max(3, min(k, 8)))
                   if h.chunk_id not in seen_chunks]
            step["found"] = len(new)
            return new, step
        if name == "grep":
            pat = str(act.get("pattern", "")).strip()[:200]
            step["arg"] = pat
            res = engine.grep(pat, limit=6, lines_per_note=4, context_lines=1,
                              max_chars=RESULT_CHARS)
            out = []
            for nt in res["notes"]:
                lines = []
                for row in nt["lines"]:
                    lines += [f"{b['line']}: {b['text']}" for b in row.get("before", [])]
                    lines.append(f"{row['line']}: {row['text']}")
                    lines += [f"{a['line']}: {a['text']}" for a in row.get("after", [])]
                doc_id, date = _doc_meta(engine, nt["path"])
                out.append(ChunkHit(
                    chunk_id=ids.next(), doc_id=doc_id, path=nt["path"], title=nt["title"],
                    heading=f"{DEEP_HEADING} · grep '{pat}' ({nt['matches']} matches)",
                    text=_cap("\n".join(lines)), score=0.0, doc_date=date))
            step["found"] = res["total_matches"]
            if not res["notes"] and res.get("hint"):
                step["hint"] = res["hint"]
            return out, step
        if name == "read":
            path = str(act.get("path", "")).strip()
            step["arg"] = path
            start = int(act.get("start") or 1)
            end = act.get("end")
            end = int(end) if end not in (None, "") else start + 79
            res = engine.read_lines(path, start=start, end=end, max_lines=120)
            body = "\n".join(f"{res['start'] + i}: {ln}" for i, ln in enumerate(res["lines"]))
            step["found"] = len(res["lines"])
            if not res["lines"]:
                return [], step
            doc_id, date = _doc_meta(engine, res["path"])
            return [ChunkHit(chunk_id=ids.next(), doc_id=doc_id, path=res["path"],
                             title=res["title"],
                             heading=f"{DEEP_HEADING} · 줄 {res['start']}–{res['end']}",
                             text=_cap(body), score=0.0, doc_date=date)], step
        if name == "links":
            path = str(act.get("path", "")).strip()
            step["arg"] = path
            res = engine.note_links(path)
            rows = [f"→ {x['title']} ({x['path']}) [{x['kind']}]" for x in res["out"][:20]]
            rows += [f"← {x['title']} ({x['path']}) [{x['kind']}]" for x in res["in"][:20]]
            step["found"] = len(res["out"]) + len(res["in"])
            if not rows:
                return [], step
            doc_id, date = _doc_meta(engine, res["path"])
            return [ChunkHit(chunk_id=ids.next(), doc_id=doc_id, path=res["path"],
                             title=res["title"], heading=f"{DEEP_HEADING} · 연결 (links)",
                             text=_cap("\n".join(rows)), score=0.0, doc_date=date)], step
        step["error"] = f"unknown action (allowed: {', '.join(ACTIONS)})"
        return [], step
    except (ValueError, TypeError) as e:  # GrepError and bad ints are ValueErrors
        step["error"] = str(e)[:200]
        return [], step
    except Exception as e:  # an action must never sink the answer
        step["error"] = f"failed: {str(e)[:160]}"
        return [], step


def _log_line(step: dict[str, Any]) -> str:
    s = f"- {step.get('action')}({step.get('arg', '')!r})"
    if "error" in step:
        return s + f" → error: {step['error']}"
    return s + f" → {step.get('found', 0)} found"


def deep_steps(engine: "Engine", question: str, k: int, max_chars: int,
               hits: list[ChunkHit] | None = None
               ) -> Generator[dict[str, Any], None, DeepState]:
    """The loop as a generator: yields one step record per action (and a
    final {"action": "answer"}), returns the DeepState. `hits` = first-pass
    evidence (gathered here when None)."""
    from .answer import build_context, gather

    cfg = engine.cfg
    rounds = max(0, min(int(getattr(cfg, "deep_rounds", 3) or 0), MAX_ROUNDS))
    budget = max(0, int(getattr(cfg, "deep_max_chars", 16000) or 0))
    st = DeepState(hits=list(hits) if hits is not None else gather(engine, question, k=k))
    seen = {h.chunk_id for h in st.hits}
    done: set[tuple[str, str]] = set()
    ids = _Ids()
    used = 0
    log: list[str] = []
    llm = engine.llm
    st.outcome = "cap"
    for rnd in range(1, rounds + 1):
        ctx = build_context(st.hits + st.extra, max_chars=max_chars + budget)
        prompt = (f"QUESTION: {question}\n\nEVIDENCE SO FAR:\n{ctx or '(nothing found yet)'}\n\n"
                  f"ROUND {rnd} of {rounds}. Actions already taken:\n"
                  f"{chr(10).join(log) or '(none)'}\n\n{PROTOCOL}")
        try:
            raw = llm.generate(prompt, system=PLAN_SYSTEM, temperature=0.0,
                               max_output_tokens=500)
        except Exception as e:
            st.outcome, st.reason = "fallback", f"planner failed: {str(e)[:120]}"
            break
        plan = parse_plan(raw)
        if plan is None:
            st.outcome, st.reason = "fallback", "planner reply was not JSON"
            break
        if plan.get("insufficient") is True:
            st.outcome, st.reason = "insufficient", str(plan.get("reason", ""))[:300]
            break
        acts = plan.get("actions")
        if plan.get("answer") is True or not acts:
            st.outcome = "answer" if plan.get("answer") is True else "stalled"
            break
        if not isinstance(acts, list):
            st.outcome, st.reason = "fallback", "actions was not a list"
            break
        for act in acts[:MAX_ACTIONS_PER_ROUND]:
            if not isinstance(act, dict):
                continue
            key = (str(act.get("action", "")).lower(),
                   json.dumps({k2: v for k2, v in act.items() if k2 != "action"},
                              sort_keys=True, ensure_ascii=False))
            if key in done:
                step = {"action": key[0], "label": LABELS.get(key[0], key[0]),
                        "error": "already done"}
                new = []
            else:
                done.add(key)
                new, step = _run_action(engine, act, seen, ids, k)
            step["round"] = rnd
            kept = []
            for h in new:
                size = len(h.text) + len(h.title) + len(h.heading) + 24
                if used + size > budget:
                    step["capped"] = True
                    break
                used += size
                kept.append(h)
                seen.add(h.chunk_id)
            st.extra += kept
            st.steps.append(step)
            log.append(_log_line(step))
            yield step
        if used >= budget or any(s.get("capped") for s in st.steps if s.get("round") == rnd):
            st.outcome = "budget"  # the evidence budget is spent: answer now
            break
        # a round that added nothing still continues: the model sees the
        # errors/empty results in the action log and may correct itself;
        # the round cap bounds it either way
    final = {"action": "answer", "label": LABELS["answer"], "round": None}
    yield final
    return st


def drain(gen: Generator[dict[str, Any], None, DeepState], on_step=None) -> DeepState:
    while True:
        try:
            step = next(gen)
        except StopIteration as stop:
            return stop.value
        if on_step is not None:
            try:
                on_step(step)
            except Exception:
                pass


def deep_answer(engine: "Engine", question: str, k: int, max_chars: int,
                on_step=None):
    """ask(deep=True): first pass → evidence loop → one grounded answer."""
    from .answer import SYSTEM, Answer, compose

    st = drain(deep_steps(engine, question, k, max_chars), on_step)
    if not st.hits and not st.extra:
        if st.outcome == "insufficient":
            return Answer(text=insufficient_text(question, st.reason), sources=[],
                          steps=st.steps, outcome=st.outcome)
        return Answer(text="I couldn't find anything relevant in the vault.", sources=[],
                      steps=st.steps, outcome=st.outcome or "empty")
    if st.outcome == "insufficient":
        hits, _ = compose(engine, question, st.hits, max_chars=max_chars, extra=st.extra)
        return Answer(text=insufficient_text(question, st.reason), sources=hits,
                      steps=st.steps, outcome=st.outcome)
    hits, prompt = compose(engine, question, st.hits, max_chars=max_chars, extra=st.extra)
    text = engine.llm.generate(prompt, system=SYSTEM, temperature=0.1)
    return Answer(text=text.strip(), sources=hits, steps=st.steps, outcome=st.outcome)
