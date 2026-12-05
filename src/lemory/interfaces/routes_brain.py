"""Second-brain HTTP routes: today, capture/inbox, review, memory inspector,
graph, importers.

Mounted by `http.build_app`. Handlers stay thin: parse, call an `Engine`
facade verb, serialize. No domain logic lives here. Engine verbs raise
ValueError subclasses carrying `.status` (400/404/409/413/415); plain
ValueErrors from older verbs are mapped by message.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..engine import Engine
from .http import body_limit_for, client_name


class OpenDailyBody(BaseModel):
    date: str | None = None


class CaptureBody(BaseModel):
    text: str | None = None
    url: str | None = None
    title: str | None = None
    tags: list[str] | None = None
    source: str | None = None


class FileBody(BaseModel):
    path: str
    folder: str = ""
    title: str | None = None
    tags: list[str] | None = None
    links: list[str] | None = None
    expect_mtime: float | None = None


class PathBody(BaseModel):
    path: str


class GradeBody(BaseModel):
    path: str
    grade: str


class TrackBody(BaseModel):
    path: str
    on: bool = True


def _http_error(e: Exception) -> HTTPException:
    msg = str(e) or e.__class__.__name__
    status = getattr(e, "status", None)
    if not isinstance(status, int):
        low = msg.lower()
        if "no such" in low or "not found" in low:
            status = 404
        elif "already exists" in low or low.startswith("conflict"):
            status = 409
        else:
            status = 400
    return HTTPException(status, msg)


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as e:
        raise _http_error(e)


async def _read_body(request: Request) -> bytes:
    """Stream the raw body with the path's cap enforced as it arrives (the
    BodyLimit middleware enforces it too; this keeps the handler honest even
    if mounted elsewhere)."""
    limit = body_limit_for(request.url.path) or 50 * 1024 * 1024
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > limit:
            raise HTTPException(413, f"파일이 너무 큽니다 (최대 {limit // (1024 * 1024)}MB)")
    return bytes(buf)


def _flag(v: Any) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def register(app: FastAPI, engine: Engine, state: dict[str, Any]) -> None:
    """Attach the second-brain route group to the app."""

    # ------------------------------------------------------------ system
    @app.get("/api/system")
    def api_system():
        info = engine.system_info()
        # transport-level fact the engine can't know: is MCP mounted here?
        mounted = any(str(getattr(r, "path", "")).startswith("/mcp") for r in app.routes)
        info["features"]["mcp_http"] = bool(info["features"].get("mcp_http") and mounted)
        return info

    # ------------------------------------------------------------- today
    @app.get("/api/today")
    def api_today(date: str | None = None):
        return _call(engine.today, date=date)

    @app.post("/api/today/open")
    def api_today_open(request: Request, body: OpenDailyBody | None = None):
        return _call(engine.open_daily, date=(body.date if body else None),
                     client=client_name(request))

    # ----------------------------------------------------- capture/inbox
    @app.post("/api/capture")
    def api_capture(request: Request, body: CaptureBody):
        return _call(engine.capture, text=body.text or "", url=body.url or "",
                     title=body.title or "", tags=body.tags or [],
                     source=body.source or "", client=client_name(request))

    @app.get("/api/inbox")
    def api_inbox(limit: int = 50):
        return _call(engine.inbox, limit=max(0, min(limit, 200)))

    @app.post("/api/inbox/file")
    def api_inbox_file(request: Request, body: FileBody):
        return _call(engine.file_inbox, body.path, body.folder, title=body.title or "",
                     tags=body.tags or [], links=body.links or [],
                     client=client_name(request), expect_mtime=body.expect_mtime)

    @app.post("/api/inbox/discard")
    def api_inbox_discard(request: Request, body: PathBody):
        return _call(engine.discard_inbox, body.path, client=client_name(request))

    # ----------------------------------------------------------- imports
    @app.post("/api/import/kakao")
    async def api_import_kakao(request: Request, room: str = "", me: str = "",
                               dry_run: str = "0"):
        data = await _read_body(request)
        if not data:
            raise HTTPException(400, "본문이 비었습니다 · 내보낸 대화 파일을 그대로 보내 주세요")
        return await run_in_threadpool(
            _call, engine.import_kakao, data, room=room, me=me,
            dry_run=_flag(dry_run), client=client_name(request))

    @app.post("/api/import/file")
    async def api_import_file(request: Request, name: str = ""):
        data = await _read_body(request)
        if not name:
            raise HTTPException(400, "name(파일 이름) 쿼리가 필요합니다")
        return await run_in_threadpool(
            _call, engine.import_file, name, data, client=client_name(request))

    # ------------------------------------------------------------ review
    @app.get("/api/review")
    def api_review(limit: int = 20):
        return _call(engine.review, limit=max(0, min(limit, 100)))

    @app.post("/api/review/grade")
    def api_review_grade(request: Request, body: GradeBody):
        return _call(engine.review_grade, body.path, body.grade,
                     client=client_name(request))

    @app.post("/api/review/track")
    def api_review_track(request: Request, body: TrackBody):
        return _call(engine.review_track, body.path, on=body.on,
                     client=client_name(request))

    # ---------------------------------------------------- memory inspector
    @app.get("/api/memories")
    def api_memories(type: str = "", q: str = "", client: str = "",
                     limit: int = 100, offset: int = 0):
        return _call(engine.memories, type=type, q=q, client=client,
                     limit=max(0, min(limit, 500)), offset=max(0, offset))

    @app.get("/api/memory")
    def api_memory(path: str):
        return _call(engine.memory_detail, path)

    # ----------------------------------------------- graph / mentions / view
    @app.get("/api/graph")
    def api_graph(focus: str = "", depth: int = 1, limit: int = 400):
        return _call(engine.graph, focus=focus, depth=depth, limit=limit)

    @app.get("/api/mentions")
    def api_mentions(path: str):
        return _call(engine.mentions, path)

    @app.get("/api/note_view")
    def api_note_view(path: str):
        return _call(engine.note_levels, path)
