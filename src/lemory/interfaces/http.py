"""FastAPI server: point it at a vault and it keeps itself indexed.

    lemory serve --vault ~/Obsidian/MyVault

Public API:
    GET  /status
    POST /index          {"full": false}
    GET  /search?q=...&k=8&mode=hybrid
    POST /ask            {"question": "...", "k": 8}

Console API (backs the web UI at /):
    GET   /api/overview      stats, models, storage, watcher, recent activity
    GET   /api/notes         per-note rows for the knowledge explorer
    GET   /api/note?path=    full note detail: chunks, links in/out, tags
    GET   /api/tags          tag histogram
    GET   /api/config        runtime-tunable settings
    PATCH /api/config        update settings (persisted to <vault>/lemory.toml)
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from ..engine import Engine
from ..storage.sqlite_store import FtsQueryError

log = logging.getLogger("lemory.server")

# settings the console may read AND write. Everything else is visible via
# /status or requires a restart (models, vault path) — keeping the writable
# surface small makes PATCH safe.
TUNABLE_FIELDS: dict[str, type] = {
    # embedding backend selection. Unlike the live knobs below, changing these
    # only takes effect on the next start and needs a full re-index (the vector
    # space changes); the UI labels them accordingly and persists to lemory.toml.
    "provider": str,             # auto | gemini | openai | local
    "local_embed_backend": str,  # auto | llamacpp | fastembed
    "event_log": bool,
    "memory_approval": bool,
    "auto_consolidate": bool,
    "proxy_capture": bool,
    "semantic_links": bool,
    "context_neighbors": bool,
    "usage_prior": float,
    "assistant_log_sessions": bool,
    "graph_expansion": bool,
    "mention_links": bool,
    "typo_correction": bool,
    "query_expansion": bool,
    "rerank": bool,
    "enrich_entities": bool,
    "context_style": str,       # "full" | "compact"
    "context_order": str,       # "curriculum" | "rank"
    "title_boost": float,
    "recency_boost": float,
    "recency_half_life_days": float,
    "graph_alpha": float,
    "graph_sim_floor": float,
    "per_doc_cap": int,
    "k_vector": int,
    "k_bm25": int,
    "chunk_chars": int,
    "chunk_overlap": int,
    "chat_burst_chunking": bool,
    "informativeness_prior": float,
    "default_scope": str,
    "git_autocommit": bool,
    "answer_n_ctx": int,
    "answer_gpu_layers": int,
    # second brain (BRAIN 0.4)
    "daily_folder": str,
    "daily_format": str,
    "inbox_folder": str,
    # answer model + local model selection (0.4). Like `provider`, these are
    # read when a client is built, so they take effect on the next start;
    # API keys are never accepted here (env / ~/.lemory/env only).
    "llm_provider": str,         # auto | anthropic | gemini | openai | local | none
    "anthropic_llm_model": str,
    "openai_base_url": str,      # Ollama / LM Studio / any OpenAI-compatible server
    "openai_llm_model": str,     # that server's model ('' or the default = its first)
    "local_embed_model": str,    # changing it needs a full re-index
    "reranker": bool,
    "reranker_backend": str,     # auto | llamacpp | onnx
    # answer-context assembly (ANSWER-3 0.4): 0 = auto (cloud 20 / 40,000,
    # local 8 / 14,000); entity cards = the one-hop ID/name → note join
    "ask_k": int,
    "ask_context_chars": int,
    "entity_cards": bool,
    "entity_cards_cloud": bool,
    "deep_rounds": int,
}

# settings that change who answers: PATCHing one rebuilds the answer client
_ANSWER_FIELDS = {"llm_provider", "anthropic_llm_model", "openai_base_url", "openai_llm_model"}

# state-changing methods the CSRF guard inspects
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Vite dev server (the WEB console in development) + the Obsidian desktop app
_DEV_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}
_APP_ORIGINS = {"app://obsidian.md", "capacitor://localhost",
                "http://localhost", "http://127.0.0.1"}
# streaming request-body caps per path prefix (longest prefix wins); routes
# not listed are uncapped here (the proxy and MCP own their own limits)
BODY_LIMITS: dict[str, int] = {
    "/api/import/": 50 * 1024 * 1024,
    "/api/assistant/stt": 25 * 1024 * 1024,
    "/api/": 8 * 1024 * 1024,
    "/memory": 8 * 1024 * 1024,
    "/append": 8 * 1024 * 1024,
}
# console static files: extension → media type. Hardcoded on purpose: on
# Windows `mimetypes` reads the registry and can answer text/plain for .js,
# which makes browsers refuse Vite's module scripts.
_MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".json": "application/json", ".map": "application/json",
    ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".ico": "image/x-icon",
    ".avif": "image/avif", ".woff": "font/woff", ".woff2": "font/woff2",
    ".ttf": "font/ttf", ".otf": "font/otf", ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm", ".xml": "application/xml",
}
_TOP_LEVEL_STATIC = {".svg", ".ico", ".png", ".jpg", ".jpeg", ".webp", ".gif",
                     ".webmanifest", ".json", ".txt", ".woff", ".woff2", ".ttf",
                     ".otf", ".js", ".css", ".map", ".xml", ".avif"}
# Vite's content-hashed output names ("index-BxY12aZ3.js")
_HASHED_NAME = re.compile(r"[-.][A-Za-z0-9_-]{8,}\.[A-Za-z0-9]+$")
_IMMUTABLE = "public, max-age=31536000, immutable"

def _version() -> str:
    try:
        from importlib.metadata import version

        return version("lemory")
    except Exception:
        return "unknown"


def _build_commit() -> str | None:
    """Return the exact VCS commit recorded by a direct-url installation."""
    try:
        from importlib.metadata import distribution

        raw = distribution("lemory").read_text("direct_url.json")
        if not raw:
            return None
        data = json.loads(raw)
        vcs = data.get("vcs_info") if isinstance(data, dict) else None
        if not isinstance(vcs, dict) or vcs.get("vcs") != "git":
            return None
        commit = vcs.get("commit_id")
        if not isinstance(commit, str):
            return None
        commit = commit.strip().lower()
        if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
            return None
        return commit
    except Exception:
        return None


ACTIVITY_KEY = "console_activity"
ACTIVITY_MAX = 60


class AskBody(BaseModel):
    question: str
    k: int | None = None    # None = the provider-aware budget (cfg.ask_k, 0 = auto)
    deep: bool = False      # multi-step evidence loop before answering


class ChatBody(BaseModel):
    messages: list[dict]  # [{"role": "user"|"assistant", "content": str}, ...]
    session: str = ""  # client-generated id so same-day conversations don't merge


class IndexBody(BaseModel):
    full: bool = False


class MemoryBody(BaseModel):
    content: str
    title: str = ""
    folder: str = "memories"
    tags: list[str] = []


class FragmentBody(BaseModel):
    content: str
    type: str = "fact"
    topic: str = ""
    case: str = ""
    phase: str = ""
    status: str = ""
    anchor: bool = False
    title: str = ""
    tags: list[str] = []
    confidence: float | None = None


class AnchorBody(BaseModel):
    path: str
    pinned: bool = True


class AppendBody(BaseModel):
    path: str
    content: str


class TrashBody(BaseModel):
    path: str


class NoteWriteBody(BaseModel):
    path: str
    content: str
    expect_mtime: float | None = None


class RenameBody(BaseModel):
    src: str
    dst: str


class TrashEntryBody(BaseModel):
    name: str


def remote_auth_error(client_host: str, auth_header: str,
                      api_token: str) -> tuple[str, int] | None:
    """Remote access (the mobile story): non-localhost CLIENTS must present
    the configured Bearer token. Localhost stays tokenless so the desktop
    dashboard/plugin work with zero setup; with no token configured,
    non-localhost requests are refused outright (never silently open).
    ('testclient' is starlette's TestClient pseudo-host · local by
    definition, never seen by a real socket.)"""
    if client_host in ("127.0.0.1", "::1", "localhost", "testclient", ""):
        return None
    if not api_token:
        return ("remote access disabled: set api_token in lemory.toml "
                "and send 'Authorization: Bearer <token>'", 403)
    if auth_header != f"Bearer {api_token}":
        return ("invalid token", 401)
    return None


def _client(request: "Request") -> str:
    """Client attribution for the middleware timeline. Callers self-identify
    with the X-Lemory-Client header (the Obsidian plugin, scripts, agents);
    anonymous callers show up as plain 'http'."""
    return (request.headers.get("x-lemory-client") or "http").strip()[:40]


def client_name(request: "Request") -> str:
    """Public alias of the client-attribution helper (route modules use it;
    importing an underscore name across modules is forbidden by the
    architecture tests)."""
    return _client(request)


def console_dir() -> Path:
    """THE console location. Everything static resolves through here, so
    tests can point it at a temp dir (monkeypatch http.console_dir)."""
    return Path(str(resources.files("lemory.interfaces").joinpath("console")))


def _console_file(name: str) -> Path:
    return console_dir() / name


def safe_static_file(base: Path, rel: str) -> Path | None:
    """Resolve `rel` under `base` or return None. Rejects traversal segments,
    backslashes, drive letters/colons, NULs and dotfiles before even touching
    the filesystem, then re-checks containment after resolving."""
    if not rel or "\\" in rel or ":" in rel or "\x00" in rel or rel.startswith("/"):
        return None
    parts = rel.split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return None
    try:
        root = base.resolve()
        target = (root / rel).resolve()
    except (OSError, ValueError):
        return None
    if not target.is_relative_to(root) or not target.is_file():
        return None
    return target


def _static_response(path: Path, immutable: bool):
    media = _MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media,
                        headers={"Cache-Control": _IMMUTABLE if immutable else "no-cache",
                                 "X-Content-Type-Options": "nosniff"})


def allowed_origin(origin: str, scheme: str, host: str, extra: set[str]) -> bool:
    """CSRF verdict for a state-changing request that carries an Origin."""
    o = (origin or "").strip().lower().rstrip("/")
    if not o or o == "null":
        return False
    if host and o == f"{scheme}://{host}".lower():
        return True
    return o in _DEV_ORIGINS or o in _APP_ORIGINS or o in extra


class CSRFGuard:
    """Reject POST/PUT/PATCH/DELETE whose Origin is foreign (403). Requests
    without an Origin header (CLI, scripts, MCP clients, curl) pass: browsers
    always send Origin on cross-origin state-changing requests."""

    def __init__(self, app, extra_origins: set[str]):
        self.app = app
        self.extra = {o.strip().lower().rstrip("/") for o in extra_origins if o.strip()}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("method", "GET").upper() in _UNSAFE_METHODS:
            headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                       for k, v in scope.get("headers", [])}
            origin = headers.get("origin")
            if origin is not None and not allowed_origin(
                    origin, scope.get("scheme", "http"), headers.get("host", ""), self.extra):
                body = json.dumps({"detail": "다른 사이트에서 온 요청은 허용되지 않습니다 "
                                             "(CSRF 보호 · allowed_origins 설정 참고)"},
                                  ensure_ascii=False).encode("utf-8")
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"application/json; charset=utf-8"),
                                        (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def body_limit_for(path: str) -> int | None:
    best = None
    for prefix, limit in BODY_LIMITS.items():
        if path.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, limit)
    return best[1] if best else None


class BodyLimit:
    """Cap request bodies WHILE they stream in: a declared Content-Length over
    the cap is refused before reading anything, and a chunked/lying body is
    cut off the moment the running total passes the cap (413)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = body_limit_for(scope.get("path", ""))
        if limit is None:
            return await self.app(scope, receive, send)
        from starlette.exceptions import HTTPException as _HTTPExc

        mb = limit // (1024 * 1024)
        msg = f"요청 본문이 너무 큽니다 (최대 {mb}MB)"
        for k, v in scope.get("headers", []):
            if k.lower() == b"content-length":
                try:
                    if int(v) > limit:
                        return await _send_json(send, 413, {"detail": msg})
                except ValueError:
                    return await _send_json(send, 400, {"detail": "잘못된 Content-Length"})
        seen = 0
        started = False

        async def limited_receive():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    # an HTTPException so FastAPI's body parsing re-raises it
                    # as-is (→ 413) instead of wrapping it into a 400
                    raise _HTTPExc(413, msg)
            return message

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _HTTPExc as e:
            if e.status_code != 413 or started:
                raise
            await _send_json(send, 413, {"detail": msg})


async def _send_json(send, status: int, obj: dict) -> None:
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def _log_activity(engine: Engine, kind: str, rep) -> None:
    """Append a sync report to the ring buffer shown on the console overview."""
    try:
        raw = engine.store.get_meta(ACTIVITY_KEY)
        items = json.loads(raw) if raw else []
        items.append({
            "ts": time.time(), "kind": kind,
            "added": rep.added, "updated": rep.updated, "removed": rep.removed,
            "chunks": rep.chunks, "embedded": rep.embedded,
            "seconds": round(rep.seconds, 2),
        })
        engine.store.set_meta(ACTIVITY_KEY, json.dumps(items[-ACTIVITY_MAX:]))
    except Exception:  # activity log must never break indexing
        log.exception("failed to record activity")





def build_app(engine: Engine, watch: bool = True,
              background_index: bool | None = None) -> FastAPI:
    """`background_index` (default: same as `watch`, i.e. on for `lemory
    serve`) makes the server answer immediately while the first index runs
    in a background thread, observable at GET /api/index/progress. With it
    off (tests, embedding), startup indexes synchronously as before."""
    state = {"watcher_alive": False, "started_at": time.time()}
    bg = watch if background_index is None else background_index

    from contextlib import asynccontextmanager

    def _startup_index():
        try:
            # searchable at once (lexical); vectors are back-filled once a
            # still-downloading model is ready · an offline machine must not
            # hold startup for the model wait (minutes)
            rep = engine.index_tracked(embed_wait=0)
            _log_activity(engine, "startup", rep)
        except Exception:
            # never fatal: the server keeps answering (partial data) and the
            # progress endpoint reports the error
            log.exception("startup index failed")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not bg:
            _startup_index()
        else:
            engine.index_announce()
        if watch or bg:
            def _watch():
                if bg:
                    _startup_index()
                if not watch:
                    return
                state["watcher_alive"] = True
                try:
                    engine.watch(on_sync=lambda r: _log_activity(engine, "watch", r)
                                 if r.changed else None)
                except Exception:
                    # a dead watcher means silently-stale search results —
                    # make the failure loud in the server log
                    log.exception(
                        "vault watcher crashed; the index will no longer "
                        "auto-update (POST /index still works)"
                    )
                finally:
                    state["watcher_alive"] = False
            threading.Thread(target=_watch, daemon=True, name="lemory-watcher").start()

        def _auto_consolidate():
            """Background pyramid promotion (opt-in, cfg.auto_consolidate):
            poll every minute; when new atoms have been idle for a few
            minutes, run one consolidate pass. The toggle is read each tick,
            so flipping it in 설정 takes effect without a restart."""
            while not state.get("shutdown"):
                time.sleep(60)
                if not getattr(engine.cfg, "auto_consolidate", False):
                    continue
                try:
                    if engine.consolidate_due():
                        rep = engine.consolidate()
                        if rep.atoms:
                            log.info("auto-consolidate: %d atoms → %d scene(s)%s",
                                     rep.atoms,
                                     len(rep.scenes_created) + len(rep.scenes_updated),
                                     ", persona" if rep.persona else "")
                except Exception:
                    # a failed pass must never kill the loop · atoms stay
                    # pending and the next tick retries
                    log.exception("auto-consolidate pass failed")

        threading.Thread(target=_auto_consolidate, daemon=True,
                         name="lemory-consolidate").start()
        yield
        state["shutdown"] = True

    app = FastAPI(title="Lemory", version=_version(), lifespan=lifespan)
    # Streaming request-body caps. Registered FIRST so it is the innermost
    # user middleware: the 413 raised from `receive` then travels the route's
    # own call stack into Starlette's exception handler, instead of crossing
    # the BaseHTTPMiddleware task group of the host guard below.
    app.add_middleware(BodyLimit)

    # DNS-rebinding defense. This server has no auth and exposes write/delete
    # endpoints (/memory, /append, /memory/trash, /index). It binds 127.0.0.1,
    # but a malicious web page can rebind its own hostname to 127.0.0.1 and
    # POST to it from the victim's browser — CORS doesn't stop that, because
    # after rebinding the request is same-origin. The rebound request still
    # carries the attacker's Host header, so a hostname allowlist blocks it
    # while letting real localhost clients (browser console, Obsidian) through.
    from starlette.responses import PlainTextResponse

    _ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1", ""} | {
        h.strip().lower() for h in engine.cfg.allowed_hosts if h.strip()
    }

    @app.middleware("http")
    async def _host_guard(request, call_next):
        host = request.headers.get("host", "")
        # strip port: "127.0.0.1:8377" -> "127.0.0.1", "[::1]:8377" -> "::1"
        hostname = host.rsplit(":", 1)[0] if ":" in host and not host.endswith("]") \
            else host
        hostname = hostname.strip("[]").lower()
        if hostname not in _ALLOWED_HOSTS:
            return PlainTextResponse(
                "host not allowed (DNS-rebinding guard)", status_code=421)
        client_host = request.client.host if request.client else ""
        err = remote_auth_error(client_host, request.headers.get("authorization", ""),
                                engine.cfg.api_token)
        if err:
            return PlainTextResponse(err[0], status_code=err[1])
        return await call_next(request)

    # allow the Obsidian app (and local tools) to call this API directly
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["app://obsidian.md", "http://localhost", "http://127.0.0.1"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # CSRF: a foreign-Origin POST/PUT/PATCH/DELETE never reaches a handler.
    # (The streaming body cap is registered first, i.e. innermost · see above.)
    app.add_middleware(CSRFGuard, extra_origins=set(
        getattr(engine.cfg, "allowed_origins", None) or []))

    # ------------------------------------------------------------ console UI
    # The built SPA (console/dist, owned by the WEB build) wins; the legacy
    # single-file console keeps working while dist/ doesn't exist.
    @app.get("/", include_in_schema=False)
    def home():
        d = console_dir()
        for idx in (d / "dist" / "index.html", d / "index.html"):
            if idx.is_file():
                return _static_response(idx, immutable=False)
        raise HTTPException(404, "콘솔 파일이 없습니다")

    @app.get("/assets/{path:path}", include_in_schema=False)
    def assets(path: str):
        d = console_dir()
        f = safe_static_file(d / "dist" / "assets", path)
        if f is not None:
            return _static_response(f, immutable=bool(_HASHED_NAME.search(f.name)))
        if path in ("app.css", "app.js"):
            legacy = safe_static_file(d, path)
            if legacy is not None:
                return _static_response(legacy, immutable=False)
        raise HTTPException(404, "not found")

    # ------------------------------------------------------------ public API
    def _refresh():
        """Freshness top-up for read handlers · skipped while the tracked
        (first-run / full) index runs, so reads answer instead of waiting
        minutes on the index lock. Never waits on a downloading/unavailable
        embedding model (vectors are back-filled once it loads)."""
        if engine.index_progress().get("state") == "indexing":
            return
        idle = getattr(engine, "sync_if_idle", None)
        if callable(idle):
            # never waits: a sync already running (watcher, CLI) is fresh enough
            idle()
            return
        engine.index(embed_wait=0)

    @app.get("/api/index/progress")
    def index_progress():
        return engine.index_progress()

    @app.get("/status")
    def status():
        return engine.status()

    @app.get("/health")
    def health():
        """Liveness + readiness in one cheap call (the daemon's probe target).
        Always 200 once the app is up; `ok` is the readiness verdict."""
        st = engine.status()
        import os as _os

        return {
            "ok": True,
            "pid": _os.getpid(),   # lets `daemon start` verify the port answers as OUR process
            # on Windows a venv's Scripts\python.exe is a launcher that runs the
            # real interpreter as a CHILD: Popen sees the launcher's pid, so the
            # daemon must also accept a responder whose parent is its process
            "ppid": _os.getppid(),
            "version": _version(),
            "build_commit": _build_commit(),
            "services": {
                "watcher": state["watcher_alive"],
                "auto_consolidate": bool(getattr(engine.cfg, "auto_consolidate", False)),
                "proxy": bool(engine.cfg.resolved_openai_key()
                              or getattr(engine.cfg, "proxy_upstream_key", "")),
            },
            "index": {"documents": st["documents"], "chunks": st["chunks"],
                      "last_sync": st["last_sync"]},
            "uptime_seconds": int(time.time() - state["started_at"]),
        }

    @app.post("/index")
    def index(body: IndexBody):
        # blocking shape kept, but never on a model download (offline = hang)
        rep = engine.index_tracked(full=body.full, embed_wait=0)
        _log_activity(engine, "manual", rep)
        return {
            "added": rep.added, "updated": rep.updated, "removed": rep.removed,
            "unchanged": rep.unchanged, "chunks": rep.chunks,
            "embedded": rep.embedded, "seconds": rep.seconds,
            "error_count": len(rep.errors),
            "errors": [str(error)[:500] for error in rep.errors[:20]],
        }

    @app.get("/search")
    def search(request: Request, q: str, k: int = 8, mode: str = "hybrid",
               graph: bool | None = None,
               expand: bool | None = None, rerank: bool | None = None):
        if not q.strip():
            raise HTTPException(400, "empty query")
        try:
            hits = engine.search(q, k=k, mode=mode, graph=graph, expand=expand,
                                 rerank=rerank, record=True, client=_client(request))
        except FtsQueryError as exc:
            raise HTTPException(
                503,
                detail={
                    "code": "search_execution_failed",
                    "message": "FTS query execution failed",
                },
            ) from exc
        return [_hit_json(h, text=True) for h in hits]

    @app.post("/ask")
    def ask(request: Request, body: AskBody):
        k = max(1, min(int(body.k), 50)) if body.k else None
        ans = engine.ask(body.question, k=k, record=True, client=_client(request),
                         deep=body.deep)
        out = {
            "answer": ans.text,
            "sources": [_hit_json(h, text=True) for h in ans.sources],
        }
        if body.deep:
            out["steps"] = ans.steps
            out["outcome"] = ans.outcome
        return out

    # ------------------------------------------------- assistant (console chat)
    @app.get("/api/assistant/status")
    def assistant_status():
        """Is the on-device assistant brain ready? Default is Gemma 4 E4B on
        llama.cpp (Q4_K_M GGUF); the console gates 'assistant mode' on this."""
        cfg = engine.cfg
        from ..providers import gemma, supertonic_tts, whisper_stt
        ok, reason = gemma.available()
        size = next((k for k, (r, f) in gemma.MODELS.items()
                     if f == cfg.assistant_gguf_file), "E4B")
        return {"available": ok, "model": cfg.assistant_gguf_file, "reason": reason,
                "size": size, "sizes": list(gemma.MODELS),
                "voices": list(supertonic_tts.VOICES), "tts_voice": cfg.assistant_tts_voice,
                "tts": supertonic_tts.available()[0], "stt": whisper_stt.available()[0]}

    @app.post("/api/assistant/model")
    def assistant_model(body: dict[str, Any]):
        """Switch the on-device brain size (E2B fast / E4B quality); persisted."""
        from ..providers import gemma
        size = str(body.get("size", "")).upper()
        if size not in gemma.MODELS:
            raise HTTPException(400, f"size must be one of {list(gemma.MODELS)}")
        repo, file = gemma.MODELS[size]
        engine.cfg.assistant_gguf_repo = repo
        engine.cfg.assistant_gguf_file = file
        _persist_config(engine, {"assistant_gguf_repo": repo, "assistant_gguf_file": file})
        return {"size": size, "model": file}

    @app.post("/api/assistant/tts")
    def assistant_tts(body: dict[str, Any]):
        """On-device neural TTS (Supertonic): text -> WAV. The assistant's
        spoken answers come from here (Korean and 30 other languages, local)."""
        from ..providers import supertonic_tts as tts
        from fastapi import Response
        ok, reason = tts.available()
        if not ok:
            raise HTTPException(501, reason)
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "text가 필요합니다")
        voice = str(body.get("voice") or engine.cfg.assistant_tts_voice)
        if voice not in tts.VOICES:
            voice = engine.cfg.assistant_tts_voice
        try:
            pitch = float(body.get("pitch", engine.cfg.assistant_tts_pitch))
            wav = tts.synth_wav(text[:1200], voice=voice, pitch=pitch)
        except Exception as e:
            raise HTTPException(500, f"TTS 실패: {str(e)[:160]}")
        return Response(content=wav, media_type="audio/wav")

    @app.get("/api/assistant/warmup")
    def assistant_warmup():
        """Preload the on-device models and stream progress, so the first turn
        is not a silent multi-second (first-run: multi-GB download) hang."""
        cfg = engine.cfg
        stages = [
            ("brain", f"답변 모델 준비 중… ({cfg.assistant_gguf_file})", lambda: __import__(
                "lemory.providers.gemma", fromlist=["_model"])._model(
                cfg.assistant_gguf_repo, cfg.assistant_gguf_file,
                cfg.answer_n_ctx, cfg.answer_gpu_layers)),
            ("stt", "음성 인식(Whisper) 준비 중…", lambda: __import__(
                "lemory.providers.whisper_stt", fromlist=["_model"])._model(
                __import__("lemory.providers.whisper_stt", fromlist=["DEFAULT_SIZE"]).DEFAULT_SIZE)),
            ("tts", "음성 합성(Supertonic) 준비 중…", lambda: __import__(
                "lemory.providers.supertonic_tts", fromlist=["_tts"])._tts()),
        ]

        def gen():
            for key, msg, load in stages:
                yield "data: " + json.dumps({"stage": key, "status": "loading", "msg": msg}, ensure_ascii=False) + "\n\n"
                try:
                    load()
                    yield "data: " + json.dumps({"stage": key, "status": "ready"}, ensure_ascii=False) + "\n\n"
                except Exception as e:
                    yield "data: " + json.dumps({"stage": key, "status": "skip", "msg": str(e)[:140]}, ensure_ascii=False) + "\n\n"
            yield "data: " + json.dumps({"stage": "done"}) + "\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.post("/api/assistant/stt")
    async def assistant_stt(request: Request):
        """On-device speech-to-text (faster-whisper): the mic clip is
        transcribed locally, never sent to a cloud speech service."""
        from ..providers import whisper_stt
        ok, reason = whisper_stt.available()
        if not ok:
            raise HTTPException(501, reason)
        if int(request.headers.get("content-length", 0)) > 25_000_000:
            raise HTTPException(413, "오디오가 너무 큽니다 (최대 25MB)")
        audio = await request.body()
        if not audio:
            raise HTTPException(400, "audio가 필요합니다")
        try:
            text = whisper_stt.transcribe(audio, lang="ko")
        except Exception as e:
            raise HTTPException(500, f"STT 실패: {str(e)[:160]}")
        return {"text": text}

    @app.post("/api/assistant/chat")
    def assistant_chat(request: Request, body: ChatBody):
        """Grounded, streaming chat over the vault · transport only, the
        conversation logic lives in lemory.assistant."""
        from .. import assistant as asst

        cfg = engine.cfg
        msgs = [m for m in body.messages
                if m.get("role") in ("user", "assistant") and str(m.get("content", "")).strip()]
        if not msgs or msgs[-1]["role"] != "user":
            raise HTTPException(400, "마지막 메시지는 사용자 메시지여야 합니다")
        question = str(msgs[-1]["content"])

        mem = asst.remember_intent(question)
        if mem is not None:
            confirm = asst.save_from_chat(engine, mem,
                                          client=_client(request) or "assistant")

            def gen_mem():
                yield "data: " + json.dumps({"sources": []}, ensure_ascii=False) + "\n\n"
                yield "data: " + json.dumps({"delta": confirm}, ensure_ascii=False) + "\n\n"
                yield "data: " + json.dumps({"done": True}, ensure_ascii=False) + "\n\n"

            return StreamingResponse(gen_mem(), media_type="text/event-stream")

        turn = asst.prepare_chat_turn(engine, msgs, client=_client(request))

        def deltas():
            from ..providers import gemma
            yield from gemma.chat_stream(
                turn.system, turn.history, turn.question,
                repo=cfg.assistant_gguf_repo, file=cfg.assistant_gguf_file,
                n_ctx=cfg.answer_n_ctx, gpu_layers=cfg.answer_gpu_layers)

        def gen():
            try:
                yield "data: " + json.dumps({"sources": turn.sources}, ensure_ascii=False) + "\n\n"
                parts: list[str] = []
                for delta in deltas():
                    parts.append(delta)
                    yield "data: " + json.dumps({"delta": delta}, ensure_ascii=False) + "\n\n"
                logged = None
                try:  # capture never breaks the stream
                    logged = engine.log_session(msgs, "".join(parts), session=body.session)
                except Exception:
                    log.warning("assistant session logging failed", exc_info=True)
                yield "data: " + json.dumps({"done": True, "logged": logged},
                                            ensure_ascii=False) + "\n\n"
            except Exception as e:  # surface a friendly error into the stream
                yield "data: " + json.dumps({"error": str(e)[:200]}, ensure_ascii=False) + "\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/context")
    def context(max_chars: int = 2400):
        """Pre-assembled vault context (Zep-style): stats, recent activity,
        frequently referenced notes, hubs, tags · one cheap local call."""
        return {"context": engine.context(max_chars=max_chars)}

    @app.post("/memory")
    def memory(request: Request, body: MemoryBody):
        """Write path: persist a memory as a new Markdown note in the vault."""
        try:
            path = engine.remember_note(body.content, title=body.title,
                                        folder=body.folder, tags=body.tags,
                                        client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"saved": str(path), "related": getattr(path, "related", [])}

    # ---- agent working memory -------------------------------------------

    @app.post("/memory/fragment")
    def memory_fragment(request: Request, body: FragmentBody):
        """Write a typed fragment (fact/decision/error/preference/procedure/
        relation/episode), optionally tied to a work thread."""
        try:
            path = engine.remember(body.content, type=body.type, topic=body.topic,
                                   case=body.case, phase=body.phase, status=body.status,
                                   anchor=body.anchor, title=body.title, tags=body.tags, confidence=body.confidence,
                                   client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"saved": str(path), "type": body.type,
                "related": getattr(path, "related", [])}

    @app.get("/api/recall")
    def api_recall(q: str = "", type: str = "", case: str = "", topic: str = "",
                   status: str = "", since_days: int = 0, k: int = 8):
        """Scoped fragment recall, ranked by the hybrid retriever."""
        _refresh()
        return {"results": engine.recall(query=q, type=type, case=case,
                                         topic=topic, status=status,
                                         since_days=since_days, k=k)}

    @app.get("/api/cases")
    def api_cases(limit: int = 20):
        """Work threads, most recently touched first, with unresolved counts."""
        _refresh()
        return {"cases": engine.open_cases(limit=limit)}

    @app.get("/api/case")
    def api_case(case: str):
        """One work thread, reconstructed: next steps, unresolved items,
        decisions, timeline."""
        _refresh()
        try:
            return engine.resume_case(case)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/memory/anchor")
    def memory_anchor(request: Request, body: AnchorBody):
        """Pin/unpin a note as core memory (injected into /context)."""
        try:
            rel = engine.set_anchor(body.path, on=body.pinned,
                                    client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"path": rel, "anchor": body.pinned}

    @app.get("/api/anchors")
    def api_anchors(limit: int = 12):
        """The pinned core memory set."""
        _refresh()
        return {"anchors": engine.anchors(limit=limit)}

    # ---- memory pyramid (L2 scenes + L3 persona) ------------------------

    @app.get("/api/persona")
    def api_persona():
        """The L3 persona note: body + whether it exists."""
        _refresh()
        body = engine.persona(max_chars=4000)
        return {"path": engine.cfg.persona_note, "body": body,
                "exists": bool(body)}

    @app.get("/api/scenes")
    def api_scenes(limit: int = 24):
        """The L2 scene map, hottest first."""
        _refresh()
        return {"scenes": engine.scene_map(limit=limit)}

    @app.post("/memory/consolidate")
    def memory_consolidate(request: Request):
        """Run one pyramid promotion pass (L1 atoms → scenes → persona).
        Incremental; returns what happened. Uses the LLM when available,
        deterministic fallback otherwise."""
        _refresh()
        try:
            rep = engine.consolidate()
        except Exception as e:
            raise HTTPException(500, f"consolidate failed: {e}")
        return {"atoms": rep.atoms, "scenes_updated": rep.scenes_updated,
                "scenes_created": rep.scenes_created,
                "absorbed_into_existing": rep.scenes_absorbed,
                "persona": rep.persona or None, "used_llm": rep.llm}

    @app.get("/api/skills")
    def api_skills():
        """Reusable skill notes extracted from finished work threads."""
        _refresh()
        return {"skills": engine.skills()}

    @app.post("/memory/skills-extract")
    def memory_skills_extract(request: Request):
        """Run the skill gate over finished cases; writes 스킬/*.md for the
        few that pass. Empty result is the normal outcome."""
        _refresh()
        try:
            written = engine.extract_skills()
        except Exception as e:
            raise HTTPException(500, f"skill extraction failed: {e}")
        return {"skills_written": written}

    @app.post("/append")
    def append(request: Request, body: AppendBody):
        """Append-only write to an existing note (creates it if missing)."""
        try:
            rel = engine.append_note(body.path, body.content,
                                     client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"appended": rel}

    @app.post("/memory/trash")
    def memory_trash(request: Request, body: TrashBody):
        """Undo an AI write: move the note to <vault>/.trash. Refuses notes
        without `source:` frontmatter, so human-authored files are untouchable."""
        try:
            dest = engine.trash_note(body.path, client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"trashed": body.path, "moved_to": dest}

    @app.get("/api/pending")
    def api_pending():
        """AI writes awaiting approval (memory_approval mode)."""
        return engine.pending_notes()

    @app.get("/api/drift")
    def api_drift():
        """Memory-vs-reality scan: broken wikilinks, dead file links,
        unresolved duplicate flags (same engine as `lemory drift`)."""
        return engine.find_drift()

    @app.get("/api/suggest_links")
    def api_suggest_links(path: str = "", k: int = 12):
        """Unlinked mentions as [[link]] proposals with sentence evidence."""
        return engine.link_suggestions(path=path or None, k=k)

    @app.post("/memory/approve")
    def memory_approve(request: Request, body: TrashBody):
        """Approve a pending AI-written note so it enters the index.
        (Reject = the existing /memory/trash undo.)"""
        try:
            rel = engine.approve_note(body.path, client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"approved": rel}

    @app.get("/api/events")
    def api_events(kinds: str = "", limit: int = 60):
        """The middleware timeline: queries, AI writes, undos · newest first."""
        kind_list = [k for k in (s.strip() for s in kinds.split(",")) if k] or None
        return engine.store.events(kinds=kind_list, limit=min(limit, 200))

    @app.get("/api/clients")
    def api_clients(days: float = 7.0):
        """Per-client usage in the window · who is reading/writing this memory."""
        return engine.store.client_stats(days=days)

    # ----------------------------------------------------------- console API
    @app.get("/api/overview")
    def overview():
        st = engine.status()
        db_bytes = engine.store.db_path.stat().st_size if engine.store.db_path.exists() else 0
        raw = engine.store.get_meta(ACTIVITY_KEY)
        activity = list(reversed(json.loads(raw)))[:20] if raw else []
        cfg = engine.cfg
        return {
            **st,
            "tags": len(engine.store.tag_counts()),
            "cached_embeddings": engine.store.embed_cache_count(),
            "db_bytes": db_bytes,
            "watcher_alive": state["watcher_alive"],
            "uptime_s": round(time.time() - state["started_at"]),
            "provider": _safe(cfg.resolved_provider) if hasattr(cfg, "resolved_provider") else None,
            "graph_expansion": cfg.graph_expansion,
            "activity": activity,
        }

    @app.get("/api/index_plan")
    def index_plan(full: bool = False):
        p = engine.index_plan(full=full)
        return {
            "files_total": p.files_total, "to_process": p.to_process,
            "to_remove": p.to_remove, "chunks_total": p.chunks_total,
            "embeds_needed": p.embeds_needed,
            "est_seconds": round(p.est_seconds, 1), "eta": p.human_eta(),
            "rate_chunks_per_s": round(p.rate_chunks_per_s, 1),
            "rate_measured": p.rate_measured,
            # an index run holds the lock: the plan is a placeholder, ask again
            "busy": bool(getattr(p, "busy", False)),
        }

    @app.get("/api/notes")
    def notes():
        return engine.store.doc_overview_rows()

    @app.get("/api/note")
    def note(path: str):
        d = engine.store.doc_detail(path)
        if d is None:
            raise HTTPException(404, f"note not found: {path}")
        d = dict(d)
        # recall-queue membership, so the note view can show the 복습 toggle
        # state without a second request
        state = {"tracked": False, "due": None}
        fn = getattr(engine, "review_state", None)
        if callable(fn):
            try:
                state = fn(path)
            except Exception:
                pass
        d["tracked"] = bool(state.get("tracked"))
        d["due"] = state.get("due") if d["tracked"] else None
        return d

    @app.get("/api/raw")
    def raw_note(path: str, level: str = "full"):
        """Note content + mtime · what the console editor opens. The mtime
        travels back on save as the optimistic-concurrency token. `level`
        selects a loading tier (abstract | overview | full) · tiers are
        derived from the file at read time, LLM-free."""
        try:
            content = engine.note_view(path, level=level)
        except ValueError as e:
            raise HTTPException(404 if "no such" in str(e) else 400, str(e))
        return {"path": path, "content": content, "level": level,
                "mtime": engine.safe_path(path).stat().st_mtime}

    @app.get("/api/tree")
    def api_tree(folder: str = "", depth: int = 2, per: int = 6):
        """The vault as a context tree (folders + per-note L0 lines)."""
        return {"tree": engine.context_tree(folder=folder, depth=depth, per=per)}

    @app.put("/api/note")
    def save_note(request: Request, body: NoteWriteBody):
        """Save a note from the console editor (human edit surface): path
        guard, conflict check, git checkpoint, instant reindex."""
        try:
            rel = engine.write_note(body.path, body.content,
                                    client=_client(request),
                                    expect_mtime=body.expect_mtime)
        except ValueError as e:
            code = 409 if str(e).startswith("conflict") else 400
            raise HTTPException(code, str(e))
        return {"saved": rel,
                "mtime": engine.safe_path(rel).stat().st_mtime}

    @app.post("/api/note/rename")
    def rename_note(request: Request, body: RenameBody):
        """Move/rename a note within the vault (the editor's rename affordance)."""
        try:
            rel = engine.rename_note(body.src, body.dst, client=_client(request))
        except ValueError as e:
            code = 409 if "already exists" in str(e) else 400
            raise HTTPException(code, str(e))
        return {"renamed": rel}

    @app.post("/api/note/delete")
    def delete_note(request: Request, body: TrashBody):
        """Move a note to the vault's .trash (recoverable). Console edit
        surface: unlike the AI-write trash guard, a human deleting their own
        note through their own console is allowed on any note."""
        try:
            dest = engine.trash_note(body.path, client=_client(request),
                                     human=True)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"trashed": body.path, "moved_to": dest}

    @app.get("/api/trash")
    def trash_list():
        """The recoverable-delete bin: name, original folder, when, size."""
        return engine.list_trash()

    @app.post("/api/trash/restore")
    def trash_restore(request: Request, body: TrashEntryBody):
        try:
            rel = engine.restore_note(body.name, client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"restored": rel}

    @app.post("/api/trash/purge")
    def trash_purge(request: Request, body: TrashEntryBody):
        """Permanent delete of ONE trash entry · the only destructive verb,
        and it cannot reach outside <vault>/.trash."""
        try:
            engine.purge_note(body.name, client=_client(request))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"purged": body.name}

    @app.get("/api/titles")
    def titles():
        """Note titles + paths for the editor's [[wikilink]] autocomplete.
        Cheap: one column scan, no chunks."""
        return {"titles": [{"title": d.title, "path": d.path}
                           for d in engine.store.all_docs()]}

    @app.get("/graph", include_in_schema=False)
    def graph_page():
        """The whole-vault interactive graph (the `lemory graph` HTML),
        served for the console's 그래프 view."""
        from .graph_html import render_graph_html

        _refresh()
        return HTMLResponse(render_graph_html(engine))

    @app.get("/api/conflicts")
    def conflicts(threshold: float = 0.80, limit: int = 30):
        """Cross-note disagreements (number/negation) + duplicate candidates."""
        return [
            {
                "kind": c.kind, "similarity": round(c.similarity, 3),
                "detail": c.detail,
                "a": {"path": c.a.path, "title": c.a.title, "text": c.a.text[:240]},
                "b": {"path": c.b.path, "title": c.b.title, "text": c.b.text[:240]},
            }
            for c in engine.conflicts(threshold=threshold, limit=limit)
        ]

    @app.get("/api/related")
    def related(path: str, k: int = 8):
        """Related notes by content similarity (the note itself is the query ·
        no LLM, no new embeddings)."""
        return engine.related(path, k=k)

    @app.get("/api/tags")
    def tags():
        return engine.store.tag_counts()

    @app.get("/api/config")
    def get_config():
        cfg = engine.cfg
        values = {k: getattr(cfg, k) for k in TUNABLE_FIELDS}
        readonly = {
            "vault": str(cfg.vault) if cfg.vault else None,
            "provider": _safe(cfg.resolved_provider) if hasattr(cfg, "resolved_provider") else None,
            "llm_model": _safe(cfg.active_llm_model) if hasattr(cfg, "active_llm_model") else cfg.llm_model,
            "embed_model": _safe(cfg.active_embed_model) if hasattr(cfg, "active_embed_model") else cfg.embed_model,
            "embed_dim": _safe(cfg.active_embed_dim) if hasattr(cfg, "active_embed_dim") else cfg.embed_dim,
            "reranker": bool(getattr(cfg, "reranker", False)),
        }
        return {"tunable": values, "readonly": readonly}

    @app.patch("/api/config")
    def patch_config(body: dict[str, Any]):
        changed: dict[str, Any] = {}
        for key, value in body.items():
            if key not in TUNABLE_FIELDS:
                raise HTTPException(400, f"not a tunable setting: {key}")
            typ = TUNABLE_FIELDS[key]
            if key in ("ask_k", "ask_context_chars") and str(value).strip().lower() == "auto":
                value = 0
            try:
                if typ is bool:
                    coerced = value if isinstance(value, bool) else str(value).lower() in ("1", "true", "on")
                else:
                    coerced = typ(value)
            except (TypeError, ValueError):
                raise HTTPException(400, f"bad value for {key}: {value!r}")
            if key == "provider" and coerced not in ("auto", "gemini", "openai", "local"):
                raise HTTPException(400, "provider must be auto|gemini|openai|local")
            if key == "local_embed_backend" and coerced not in ("auto", "llamacpp", "fastembed"):
                raise HTTPException(400, "local_embed_backend must be auto|llamacpp|fastembed")
            if key == "context_style" and coerced not in ("full", "compact"):
                raise HTTPException(400, "context_style must be 'full' or 'compact'")
            if key == "context_order" and coerced not in ("curriculum", "rank"):
                raise HTTPException(400, "context_order must be 'curriculum' or 'rank'")
            if key == "llm_provider":
                coerced = coerced.strip().lower()
                if coerced not in ("auto", "anthropic", "gemini", "openai", "local", "none"):
                    raise HTTPException(
                        400, "llm_provider: auto·anthropic·gemini·openai·local·none 중 하나여야 합니다")
            if key == "reranker_backend":
                coerced = coerced.strip().lower()
                if coerced not in ("auto", "llamacpp", "onnx"):
                    raise HTTPException(
                        400, "reranker_backend: auto·llamacpp·onnx 중 하나여야 합니다")
            if key == "openai_base_url":
                coerced = coerced.strip().rstrip("/")
                if coerced:
                    from urllib.parse import urlsplit
                    u = urlsplit(coerced)
                    if u.scheme not in ("http", "https") or not u.hostname or u.username:
                        raise HTTPException(
                            400, "openai_base_url: http(s):// 로 시작하는 서버 주소여야 합니다 "
                                 "(예: http://127.0.0.1:11434/v1)")
            if key == "openai_llm_model":
                coerced = coerced.strip() or "gpt-6-luna"  # '' = the server's first model
            if key in ("anthropic_llm_model", "local_embed_model", "openai_llm_model"):
                coerced = coerced.strip()
                if not coerced or len(coerced) > 200 or any(c.isspace() for c in coerced):
                    raise HTTPException(400, f"{key}: 모델 이름이 올바르지 않습니다")
            if key in ("daily_folder", "inbox_folder"):
                coerced = coerced.strip().strip("/")
                if not coerced or ".." in coerced.replace("\\", "/").split("/") \
                        or ":" in coerced or coerced.startswith((".", "/", "\\")):
                    raise HTTPException(400, f"{key}: 볼트 안의 폴더 이름이어야 합니다")
            if key == "ask_k" and not 0 <= coerced <= 50:
                raise HTTPException(400, "ask_k: 0(자동) 또는 1~50 사이 숫자여야 합니다")
            if key == "ask_context_chars" and not (coerced == 0 or 2000 <= coerced <= 200000):
                raise HTTPException(
                    400, "ask_context_chars: 0(자동) 또는 2000~200000 사이 숫자여야 합니다")
            if key == "deep_rounds" and not 0 <= coerced <= 6:
                raise HTTPException(400, "deep_rounds: 0~6 사이 숫자여야 합니다")
            if key == "daily_format":
                from datetime import date as _date
                try:
                    probe = _date(2026, 12, 4).strftime(coerced)
                except (ValueError, TypeError):
                    raise HTTPException(400, "daily_format: 올바른 strftime 형식이 아닙니다")
                if not coerced.strip() or not probe.strip() or ".." in probe:
                    raise HTTPException(400, "daily_format: 빈 이름이 됩니다")
            setattr(engine.cfg, key, coerced)
            changed[key] = coerced
        if changed:
            _persist_config(engine, changed)
        out: dict[str, Any] = {"changed": changed}
        if changed.keys() & _ANSWER_FIELDS:
            # answer settings apply now (the embedder stays loaded)
            try:
                out["llm"] = engine.reload_answer_model()
            except Exception as e:
                log.warning("answer model reload failed", exc_info=True)
                out["llm"] = {"available": False, "detail": str(e)[:200]}
        return out

    @app.post("/api/answer/probe")
    def answer_probe(body: dict[str, Any]):
        """Is an Ollama / LM Studio server reachable, and which chat models
        does it have? Lists models only; nothing is generated or saved."""
        return engine.probe_answer_server(str(body.get("base_url") or ""))

    # OpenAI-compatible memory proxy: /v1/chat/completions + /v1/models ·
    # any client that can change a baseURL gets read+write memory
    from .proxy import mount_proxy

    mount_proxy(app, engine)

    # Route groups that live in their own modules (same rule as everything
    # above: parse → Engine facade verb → serialize). `state` is the shared
    # lifespan dict (watcher_alive, started_at).
    from .routes_brain import register as register_brain
    from .routes_search import register as register_search

    register_search(app, engine, state)
    register_brain(app, engine, state)

    # top-level files of the built console (favicon.svg, manifest, robots…).
    # Registered LAST and single-segment + extension-whitelisted, so it can
    # never shadow an API route.
    @app.get("/{name}", include_in_schema=False)
    def console_top_file(name: str):
        ext = Path(name).suffix.lower()
        if ext not in _TOP_LEVEL_STATIC or name.lower() == "index.html":
            raise HTTPException(404, "not found")
        f = safe_static_file(console_dir() / "dist", name)
        if f is None:
            raise HTTPException(404, "not found")
        return _static_response(f, immutable=bool(_HASHED_NAME.search(f.name)))

    return app


def _safe(fn):
    try:
        return fn()
    except Exception:
        return None


def _persist_config(engine: Engine, changed: dict[str, Any]) -> None:
    """Merge changed keys into <vault>/lemory.toml so they survive restarts."""
    try:
        vault = engine.cfg.resolved_vault()
    except RuntimeError:
        return
    path = vault / "lemory.toml"
    existing: dict[str, Any] = {}
    if path.is_file():
        from ..config import tomllib  # 3.10-safe (tomli fallback)
        try:
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
            existing = data.get("lemory", data)
        except tomllib.TOMLDecodeError:
            log.warning("could not parse %s; not persisting settings", path)
            return
    existing.update(changed)
    # the file must stay self-sufficient: without the vault key, running the
    # CLI next to this toml would lose track of which vault it belongs to
    existing.setdefault("vault", str(vault))
    lines = ["[lemory]"]
    for k, v in existing.items():
        if isinstance(v, bool):
            lines.append(f"{k} = {'true' if v else 'false'}")
        elif isinstance(v, (int, float)):
            lines.append(f"{k} = {v}")
        else:
            # json string/array syntax is valid TOML and escapes quotes,
            # backslashes (Windows paths), and serializes list values
            # (include_globs / exclude_dirs) as real arrays, not a repr string.
            lines.append(f"{k} = {json.dumps(v, ensure_ascii=False)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _hit_json(h, text: bool = False) -> dict:
    from datetime import datetime

    out = {
        "path": h.path, "title": h.title, "heading": h.heading, "score": h.score,
        "date": datetime.fromtimestamp(h.doc_date).date().isoformat() if h.doc_date > 0 else None,
    }
    if text:
        out["text"] = h.text
    return out
