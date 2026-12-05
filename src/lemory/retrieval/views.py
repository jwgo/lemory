"""Surface-shaped retrieval results: the JSON the console and clients render.

`search_view` is what GET /api/search returns (highlighted snippets, per-hit
signals, typo correction, timing); `ask_stream` yields the frames of
POST /api/ask/stream. Both stay transport-free · interfaces only serialize.
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any, Iterator

from .hangul import snippet as make_snippet

if TYPE_CHECKING:
    from ..engine import Engine
    from ..storage import ChunkHit

_SIGNAL_KEYS = ("vector", "bm25", "graph", "temporal", "rerank")


def scope_kwargs(scope: dict[str, Any] | None) -> dict[str, Any]:
    """{"folder","tag","type","after","before"} → hybrid_search kwargs."""
    scope = scope or {}
    fields: dict[str, list[str]] = {}
    for key in ("type", "after", "before"):
        v = scope.get(key)
        if v not in (None, ""):
            fields.setdefault(key, []).extend([str(x) for x in v] if isinstance(v, list)
                                              else [str(v)])
    def _lst(v):
        if v in (None, ""):
            return []
        return [str(x) for x in v] if isinstance(v, list) else [str(v)]
    return {"fields": fields or None, "tags": _lst(scope.get("tag")) or None,
            "folders": _lst(scope.get("folder")) or None}


def _date(h: "ChunkHit") -> str | None:
    return datetime.fromtimestamp(h.doc_date).date().isoformat() if h.doc_date > 0 else None


def hit_signals(res, h: "ChunkHit") -> dict[str, bool]:
    s = res.signals.get(h.chunk_id, set())
    out = {k: k in s for k in _SIGNAL_KEYS}
    if "morph" in s:
        out["bm25"] = True
    if "title" in s:
        out["title"] = True
    return out


def hit_snippet(engine: "Engine", h: "ChunkHit", hl_query: str) -> str:
    """The marked snippet for a hit, from note BODY text only. A stub note's
    enrichment pseudo-chunk (flattened frontmatter + backlink sentences) is
    retrieval-only: its snippet comes from the note's own body, so
    'status: inbox · captured_at …' never shows as content. The section
    heading (or title) is the context shown when only it matched."""
    from ..storage import Store

    text = h.text
    ctx = (h.heading or "").strip()
    if h.heading == Store.ENRICH_HEADING:
        text, ctx = "", ""
        try:
            ids = engine.store.doc_chunk_ids(h.doc_id)
            metas = engine.store.get_chunks(ids)
            body = next((metas[c] for c in ids if c in metas and metas[c].heading
                         not in (Store.ENRICH_HEADING, Store.BURST_HEADING)), None)
            if body is not None:
                text, ctx = body.text, (body.heading or "").strip()
        except Exception:
            pass
        if not text:  # frontmatter-only note: backlink sentences, never props
            text = "\n".join(ln for ln in (h.text or "").split("\n") if ln.startswith("("))
    if ctx in (Store.ENRICH_HEADING, Store.BURST_HEADING):
        ctx = ""
    # the heading PATH ('주간회의 › 결정 사항'), so a title-only match shows too
    ctx = " › ".join(x.strip() for x in ctx.split(">") if x.strip())
    if h.title and not ctx.startswith(h.title):
        ctx = f"{h.title} › {ctx}" if ctx else h.title
    return make_snippet(text, hl_query, context=ctx)


def _snippet_query(query: str) -> str:
    from .search import parse_operators

    return parse_operators(query)[0]


def search_view(engine: "Engine", q: str, k: int = 10, mode: str = "hybrid",
                scope: dict[str, Any] | None = None, rerank: bool | None = None,
                history: list[dict] | None = None, record: bool = False,
                client: str = "") -> dict[str, Any]:
    from .followup import resolve_query
    from .search import hybrid_search

    t0 = time.perf_counter()
    query, carried = resolve_query(engine, q, history)
    res = hybrid_search(engine, query, k=k, mode=mode, rerank=rerank,
                        **scope_kwargs(scope))
    tags_of: dict[int, list[str]] = {}
    for h in res.hits:
        if h.doc_id not in tags_of:
            d = engine.store.get_doc_by_path(h.path)
            tags_of[h.doc_id] = list(d.tags) if d else []
    hl_query = _snippet_query(res.corrected or query)
    hits = []
    for h in res.hits:
        hits.append({
            "path": h.path, "title": h.title, "heading": h.subheading() or h.heading,
            "score": round(float(h.score), 4), "date": _date(h),
            "tags": tags_of.get(h.doc_id, []),
            "snippet": hit_snippet(engine, h, hl_query),
            "signals": hit_signals(res, h),
        })
    if record and res.hits:
        engine.store.record_hits([h.doc_id for h in res.hits])
    if record and engine.cfg.event_log:
        engine.store.log_event("search", client=client, query=q,
                               detail={"top": [h.path for h in res.hits[:3]]})
    out: dict[str, Any] = {
        "query": q, "corrected": res.corrected, "took_ms": round(
            (time.perf_counter() - t0) * 1000, 1), "mode": mode, "hits": hits,
    }
    if carried:
        out["context_terms"] = carried
    return out


_CITE_RE = re.compile(r"\[(\d{1,3})\]")


def cited_numbers(text: str, n_sources: int) -> list[int]:
    seen: list[int] = []
    for m in _CITE_RE.finditer(text or ""):
        n = int(m.group(1))
        if 1 <= n <= n_sources and n not in seen:
            seen.append(n)
    return seen


def llm_status(engine: "Engine") -> tuple[bool, str | None]:
    """(can generate answers, Korean hint when not). Never raises."""
    try:
        llm = engine.answer_llm()
    except Exception as e:
        return False, _no_llm_hint(str(e))
    if llm is None:
        return False, _no_llm_hint("")
    can = getattr(llm, "can_generate", None)
    if callable(can):
        try:
            ok = bool(can())
        except Exception:
            ok = False
        if not ok:
            return False, _no_llm_hint("")
    return True, None


def _no_llm_hint(_reason: str) -> str:
    from ..config import answer_setup_hint

    return answer_setup_hint()


def _source_kind(h: "ChunkHit") -> str | None:
    from .deep import DEEP_HEADING
    from .entity_cards import CARD_HEADING

    if h.heading == CARD_HEADING:
        return "card"
    if (h.heading or "").startswith(DEEP_HEADING):
        return "deep"
    return None


def _source_frame(engine: "Engine", res, h: "ChunkHit", n: int, hl: str) -> dict[str, Any]:
    kind = _source_kind(h)
    row = {"n": n, "path": h.path, "title": h.title, "heading": h.subheading() or h.heading,
           "snippet": hit_snippet(engine, h, hl) if kind is None else h.text[:300],
           "score": round(float(h.score), 4), "signals": hit_signals(res, h)}
    if kind:
        row["kind"] = kind  # additive: entity card / deep-mode evidence
    return row


def ask_stream(engine: "Engine", question: str, k: int | None = None,
               scope: dict[str, Any] | None = None,
               history: list[dict] | None = None, record: bool = False,
               client: str = "", deep: bool = False) -> Iterator[dict[str, Any]]:
    """Frames: sources → delta* → done (or error). See contract §3.

    deep=True (and an answer model available): zero or more
    {"step": {"round", "action", "label", "arg"?, "found"?, "error"?}}
    frames come FIRST, while the evidence loop runs (Korean labels such as
    '검색 중', '정확 일치 찾는 중'); the sources frame then lists every
    source the answer may cite, loop evidence included (kind="deep")."""
    from .answer import SYSTEM, ask_budget, compose
    from .followup import resolve_query
    from .intent import adaptive_k
    from .search import hybrid_search

    t0 = time.monotonic()
    try:
        query, _carried = resolve_query(engine, question, history)
        kk, chars = ask_budget(engine, question, k)
        kk = adaptive_k(question, kk, engine.cfg.adaptive_list_k)
        res = hybrid_search(engine, query, k=kk, **scope_kwargs(scope))
        hits = res.hits
    except Exception as e:
        yield {"error": f"검색 중 오류가 발생했습니다: {str(e)[:160]}"}
        return
    ok, _hint = llm_status(engine)
    extra: list = []
    deep_state = None
    if deep and ok:
        from .deep import deep_steps

        gen = deep_steps(engine, question, kk, chars, hits=hits)
        try:
            while True:
                try:
                    step = next(gen)
                except StopIteration as stop:
                    deep_state = stop.value
                    break
                yield {"step": step}
        except GeneratorExit:
            gen.close()
            raise
        except Exception as e:
            yield {"error": f"깊이 묻기 중 오류가 발생했습니다: {str(e)[:160]}"}
            return
        hits, extra = deep_state.hits, deep_state.extra
    prompt = ""
    try:
        if hits or extra:
            # compose may reorder (curriculum); [n] numbers follow ITS order
            hits, prompt = compose(engine, question, hits, max_chars=chars, extra=extra)
    except Exception as e:
        yield {"error": f"검색 중 오류가 발생했습니다: {str(e)[:160]}"}
        return
    hl = _snippet_query(res.corrected or query)
    yield {"sources": [_source_frame(engine, res, h, i, hl) for i, h in enumerate(hits, 1)]}
    if record and hits:
        try:
            engine.store.record_hits([h.doc_id for h in hits if h.doc_id > 0])
            if engine.cfg.event_log:
                engine.store.log_event("ask", client=client, query=question,
                                       detail={"top": [h.path for h in hits[:3]]})
        except Exception:
            pass
    if not ok:
        yield {"done": True, "answer": "", "cited": [], "no_llm": True}
        return
    deep_info = None
    if deep_state is not None:
        deep_info = {"steps": len(deep_state.steps), "outcome": deep_state.outcome}
    if deep_state is not None and deep_state.outcome == "insufficient":
        from .deep import insufficient_text

        text = insufficient_text(question, deep_state.reason)
        yield {"delta": text}
        yield {"done": True, "answer": text, "cited": [], "model": None,
               "seconds": round(time.monotonic() - t0, 2), "deep": deep_info}
        return
    if not hits:
        text = "볼트에서 관련 내용을 찾지 못했습니다."
        yield {"delta": text}
        yield {"done": True, "answer": text, "cited": [], "model": None,
               "seconds": round(time.monotonic() - t0, 2)}
        return
    llm = engine.answer_llm()
    hist = [{"role": h["role"], "content": str(h.get("content", ""))}
            for h in (history or []) if isinstance(h, dict)
            and h.get("role") in ("user", "assistant") and str(h.get("content", "")).strip()][-6:]
    parts: list[str] = []
    try:
        stream = getattr(llm, "generate_stream", None)
        if callable(stream):
            gen = stream(prompt, system=SYSTEM, temperature=0.1, history=hist)
            try:
                for delta in gen:
                    if delta:
                        parts.append(delta)
                        yield {"delta": delta}
            finally:
                close = getattr(gen, "close", None)
                if callable(close):
                    close()
        else:
            text = llm.generate(prompt, system=SYSTEM, temperature=0.1)
            if text:
                parts.append(text)
                yield {"delta": text}
    except GeneratorExit:
        raise
    except Exception as e:
        yield {"error": _ko_llm_error(e)}
        return
    answer = "".join(parts).strip()
    done = {"done": True, "answer": answer, "cited": cited_numbers(answer, len(hits)),
            "model": getattr(llm, "llm_model", None),
            "seconds": round(time.monotonic() - t0, 2)}
    if deep_info is not None:
        done["deep"] = deep_info
    yield done


def _ko_llm_error(e: Exception) -> str:
    msg = str(e)
    low = msg.lower()
    if "429" in low or "rate" in low or "quota" in low:
        return "답변 모델 사용량 한도에 걸렸습니다. 잠시 후 다시 시도해 주세요."
    if "401" in low or "403" in low or "api key" in low or "unauthorized" in low:
        return "답변 모델 API 키가 올바르지 않습니다. 설정에서 키를 확인해 주세요."
    if any(w in low for w in ("connect", "timeout", "timed out", "network", "resolve")):
        return "답변 모델 서버에 연결하지 못했습니다. 네트워크를 확인해 주세요."
    return f"답변 생성 중 오류가 발생했습니다: {msg[:160]}"
