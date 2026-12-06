"""Retrieval-facing HTTP routes: search view, streamed answers, title suggest,
MCP-over-HTTP.

Mounted by `http.build_app` (after the host guard / CSRF middleware, so
every route here inherits them). Handlers stay thin: parse, call an `Engine`
facade verb, serialize. No retrieval logic lives here.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..engine import Engine

log = logging.getLogger("lemory.http")


class AskStreamBody(BaseModel):
    question: str
    # None = the provider-aware budget (cfg.ask_k; 0/auto → cloud 20, local 8)
    k: int | None = Field(default=None, ge=1, le=50)
    scope: dict[str, Any] | None = None
    history: list[dict[str, Any]] | None = None
    deep: bool = False  # '깊이 묻기': {"step"} progress frames, then the usual frames
    # the console's thread id: an answered turn is appended to that thread's
    # session note (assistant_log_sessions); None = not logged (API callers)
    session: str | None = Field(default=None, max_length=64)


def _frame(obj: dict[str, Any]) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def _client(request: Request) -> str:
    return (request.headers.get("x-lemory-client") or "http").strip()[:40]


def _history_param(raw: str | None) -> list[dict] | None:
    if not raw:
        return None
    try:
        val = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "history는 JSON 배열이어야 합니다") from None
    if not isinstance(val, list):
        raise HTTPException(400, "history는 JSON 배열이어야 합니다")
    return [h for h in val if isinstance(h, dict)]


def register(app: FastAPI, engine: Engine, state: dict[str, Any]) -> None:
    """Attach the retrieval route group to the app."""

    @app.get("/api/search")
    def api_search(request: Request, q: str = "", k: int = 10, mode: str = "hybrid",
                   folder: str | None = None, tag: str | None = None,
                   type: str | None = None, after: str | None = None,
                   before: str | None = None, rerank: bool | None = None,
                   history: str | None = None):
        if not q.strip():
            raise HTTPException(400, "검색어가 비어 있습니다")
        if mode not in ("hybrid", "fast", "vector", "bm25"):
            raise HTTPException(400, "mode는 hybrid|fast|vector|bm25 중 하나입니다")
        scope = {"folder": folder, "tag": tag, "type": type, "after": after, "before": before}
        try:
            return engine.search_view(q, k=max(1, min(k, 100)), mode=mode, scope=scope,
                                      rerank=rerank, history=_history_param(history),
                                      record=True, client=_client(request))
        except HTTPException:
            raise
        except Exception as e:
            log.warning("api/search failed", exc_info=True)
            raise HTTPException(503, f"검색에 실패했습니다: {str(e)[:160]}") from e

    @app.get("/api/grep")
    def api_grep(q: str = "", regex: bool = False, ignore_case: bool = True,
                 folder: str | None = None, limit: int = 20, context: int = 0,
                 lines: int = 5, format: str = "json"):
        """Exact-match search over the raw text of indexed notes (see
        Engine.grep). `format=text` returns the compact agent rendering."""
        if not q.strip():
            raise HTTPException(400, "찾을 문자열(q)이 비어 있습니다")
        try:
            res = engine.grep(q, regex=regex, ignore_case=ignore_case, folder=folder,
                              limit=max(1, min(limit, 200)), context_lines=context,
                              lines_per_note=lines)
        except ValueError as e:
            raise HTTPException(int(getattr(e, "status", 400)), str(e)) from None
        if format == "text":
            from fastapi.responses import PlainTextResponse

            return PlainTextResponse(engine.grep_text(res))
        return res

    @app.get("/api/read")
    def api_read(path: str = "", start: int = 1, end: int | None = None,
                 max_lines: int = 400):
        """Lines [start, end] (1-based) of an indexed note · pairs with
        /api/grep line numbers."""
        if not path.strip():
            raise HTTPException(400, "path가 비어 있습니다")
        try:
            return engine.read_lines(path, start=start, end=end, max_lines=max_lines)
        except ValueError as e:
            raise HTTPException(int(getattr(e, "status", 400)), str(e)) from None

    @app.get("/api/suggest")
    def api_suggest(q: str = "", k: int = 8):
        if not q.strip():
            return {"items": []}
        return {"items": engine.suggest(q, k=max(1, min(k, 50)))}

    @app.post("/api/ask/stream")
    def api_ask_stream(request: Request, body: AskStreamBody):
        if not body.question.strip():
            raise HTTPException(400, "질문이 비어 있습니다")
        frames = engine.ask_stream(body.question, k=body.k, scope=body.scope,
                                   history=body.history, record=True,
                                   client=_client(request), deep=body.deep)

        def gen():
            sources: list[dict] = []
            try:
                for f in frames:
                    if "sources" in f:
                        sources = f["sources"]
                    if f.get("done") and body.session and not f.get("no_llm") and f.get("answer"):
                        try:  # capture never breaks the stream
                            f = {**f, "logged": engine.log_ask(body.session, body.question,
                                                               f["answer"], sources)}
                        except Exception:
                            log.warning("ask session logging failed", exc_info=True)
                    yield _frame(f)
            except GeneratorExit:  # client went away: stop generating
                frames.close()
                raise
            except Exception as e:
                log.warning("ask/stream failed", exc_info=True)
                yield _frame({"error": f"답변 중 오류가 발생했습니다: {str(e)[:160]}"})

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-Accel-Buffering": "no"})

    _mount_mcp(app, engine, state)


def _mount_mcp(app: FastAPI, engine: Engine, state: dict[str, Any]) -> None:
    """MCP Streamable HTTP at /mcp (same app → same host guard and auth).
    Optional: a missing/old `mcp` package leaves stdio as the only transport."""
    try:
        from .mcp import mount_http
    except Exception:
        return
    try:
        mount_http(app, engine, state)
    except Exception:
        log.warning("MCP over HTTP unavailable", exc_info=True)
