"""Engine: the object that owns config, storage, and the LLM provider client."""

from __future__ import annotations
from .textio import read_text_any

import threading
from typing import Any, Optional

import numpy as np

from .config import LemoryConfig, load_config
from .providers import LLMClient, create_client
from .storage import ChunkHit, Store


class Engine:
    def __init__(self, cfg: LemoryConfig, llm=None, store: Optional[Store] = None):
        self.cfg = cfg
        self.store = store or Store(
            cfg.resolved_data_dir() / "lemory.db",
            ann_threshold=cfg.ann_threshold if cfg.ann_threshold > 0 else 2**62,
            ann_nprobe=cfg.ann_nprobe,
        )
        self._llm = llm
        self._indexer = None
        # serializes sync runs: the server's watcher thread and POST /index
        # (or any two callers) must never interleave chunk/link mutations
        self._index_lock = threading.Lock()
        # targeted re-indexes that found the index busy (see index())
        self._pending_paths: set = set()
        self._pending_mx = threading.Lock()
        # local embedder lifecycle (first-run download resilience): see
        # embedder_state(). The model loads on a background thread; until it
        # is ready, indexing stores NULL vectors and search runs lexical-only.
        self._emb_ready = threading.Event()
        self._emb_lock = threading.Lock()
        self._emb_thread: Optional[threading.Thread] = None
        self._emb_info: dict[str, Any] = {"state": None, "detail": None,
                                          "attempts": 0, "since": None}
        self._emb_retry_now = threading.Event()
        self._closed = False

    @property
    def llm(self) -> LLMClient:
        if self._llm is None:
            self._llm = create_client(self.cfg)
        return self._llm

    # ------------------------------------------------------------ embeddings
    def embed_documents_cached(self, texts: list[str]) -> tuple[np.ndarray, int]:
        """Embed with content-hash cache. Returns (vectors, api_misses)."""
        model, dim = self.cfg.active_embed_model(), self.cfg.active_embed_dim()
        keys = [Store.cache_key(model, dim, "doc", t) for t in texts]
        cached = self.store.cache_get_many(keys)
        out = np.zeros((len(texts), dim), dtype=np.float32)
        missing_idx = []
        for i, k in enumerate(keys):
            if k in cached and cached[k].shape[0] == dim:
                out[i] = cached[k]
            else:
                missing_idx.append(i)
        if missing_idx:
            import time as _time

            if not self._embedder_ready(self._index_embed_wait):
                raise EmbedderNotReady(self.embedder_state()["detail"] or "embedder not ready")
            t0 = _time.monotonic()
            fresh = self.llm.embed([texts[i] for i in missing_idx], task_type="RETRIEVAL_DOCUMENT")
            elapsed = _time.monotonic() - t0
            put = {}
            for j, i in enumerate(missing_idx):
                out[i] = fresh[j]
                put[keys[i]] = fresh[j]
            self.store.cache_put_many(put)
            # remember observed embed throughput → index-time estimates (EMA)
            if elapsed > 0.05 and len(missing_idx) >= 8:
                rate = len(missing_idx) / elapsed
                old = self.store.get_meta("embed_rate_ema")
                ema = rate if old is None else 0.7 * float(old) + 0.3 * rate
                self.store.set_meta("embed_rate_ema", f"{ema:.2f}")
        return out, len(missing_idx)

    def embed_query_cached(self, query: str) -> np.ndarray:
        key = Store.cache_key(self.cfg.active_embed_model(), self.cfg.active_embed_dim(), "query", query)
        cached = self.store.cache_get_many([key])
        if key in cached and cached[key].shape[0] == self.cfg.active_embed_dim():
            return cached[key]
        # a search never waits on a download in progress: it answers from the
        # lexical legs now. Only the very first use (nothing started yet, e.g.
        # a one-shot CLI search with the model already on disk) waits briefly.
        started = self._emb_thread is not None
        wait = 0.0 if started else float(getattr(self.cfg, "embed_query_wait", 15.0))
        if not self._embedder_ready(wait):
            raise EmbedderNotReady(self.embedder_state()["detail"] or "embedder not ready")
        vec = self.llm.embed([query], task_type="RETRIEVAL_QUERY")[0]
        self.store.cache_put_many({key: vec})
        return vec

    # ----------------------------------------------------------------- verbs
    def index_plan(self, full: bool = False, timeout: float = 1.0):
        """Dry-run: what would index() process, and roughly how long?
        Never blocks behind a running index: if one holds the index for
        `timeout` s, returns an empty plan with `busy=True` (the running
        sync's progress is in index_progress())."""
        from .ingestion import Indexer
        from .ingestion.indexer import IndexPlan

        if not self._index_lock.acquire(timeout=max(0.0, timeout)):
            return IndexPlan(busy=True)
        try:
            if self._indexer is None:
                self._indexer = Indexer(self)
            return self._indexer.plan(full=full)
        finally:
            self._index_lock.release()
            self._drain_pending()  # a save queued behind this plan

    @property
    def keyless(self) -> bool:
        """True when no embedding provider is available · Lemory still runs
        (BM25 + typo repair + boosts + operators), just without the vector leg.
        Adding a key later upgrades in place: the next index embeds everything."""
        try:
            self.cfg.resolved_provider()
            return False
        except RuntimeError:
            return True

    # ------------------------------------------------- embedder lifecycle
    _index_embed_wait: float = 600.0

    def embed_signature(self) -> str:
        """What the stored vectors were embedded WITH. Any change forces a
        full re-embed on the next index (never mixed vector spaces): model,
        dimension, and the embedded-text shape (cfg.embed_context)."""
        sig = f"{self.cfg.active_embed_model()}|{self.cfg.active_embed_dim()}"
        ctx = str(getattr(self.cfg, "embed_context", "title") or "title")
        return sig if ctx == "title" else f"{sig}|ctx={ctx}"

    def _gated_llm(self):
        """The client if its embedder needs a (possibly slow) local load,
        else None. Injected test clients and cloud clients are never gated."""
        try:
            llm = self.llm
        except RuntimeError:
            return None
        return llm if callable(getattr(llm, "load_embedder", None)) else None

    def _embedder_ready(self, wait: float) -> bool:
        """Wait up to `wait` s for the model · but only while a load is
        genuinely in progress: once the loader has failed (offline, repo
        gone), give up at once so callers go lexical-only without stalling."""
        llm = self._gated_llm()
        if llm is None or self._emb_ready.is_set():
            return True
        if self._emb_info.get("state") == "unavailable":
            self._start_embedder_load()
            return False
        self._start_embedder_load()
        import time as _t

        deadline = _t.monotonic() + max(0.0, wait)
        while not self._emb_ready.wait(min(0.05, max(0.0, deadline - _t.monotonic()))):
            if self._emb_info.get("state") == "unavailable" or _t.monotonic() >= deadline:
                return self._emb_ready.is_set()
        return True

    def _start_embedder_load(self) -> None:
        with self._emb_lock:
            if self._emb_thread is not None and self._emb_thread.is_alive():
                return
            import time as _t

            self._emb_info.update(state="downloading", since=_t.time(),
                                  detail="검색 모델을 불러오는 중입니다 (처음 한 번은 내려받습니다)")
            self._emb_thread = threading.Thread(
                target=self._embedder_loader, daemon=True, name="lemory-embedder")
            self._emb_thread.start()

    def _embedder_loader(self) -> None:
        import logging
        import time as _t

        log = logging.getLogger("lemory.engine")
        base = float(getattr(self.cfg, "embed_retry_seconds", 30.0))
        while not self._closed:
            llm = self._gated_llm()
            if llm is None:
                self._emb_ready.set()
                return
            self._emb_info["attempts"] += 1
            try:
                llm.load_embedder()
            except BaseException as e:  # never let the loader die silently
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
                n = self._emb_info["attempts"]
                delay = min(base * (2 ** (n - 1)), 900.0)
                self._emb_info.update(
                    state="unavailable",
                    detail=f"{_embed_failure_ko(e)} · {int(delay)}초 후 다시 시도합니다")
                log.warning("embedding model unavailable (attempt %d): %s · "
                            "lexical search keeps working; retrying in %.0fs", n, e, delay)
                self._emb_retry_now.clear()
                self._emb_retry_now.wait(delay)
                if not self._closed:
                    self._emb_info.update(state="downloading",
                                          detail="검색 모델을 다시 불러오는 중입니다")
                continue
            self._emb_info.update(state="ready", detail=None)
            self._emb_ready.set()
            log.info("embedding model ready")
            # back-fill vectors for chunks indexed lexical-only meanwhile
            try:
                if not self._closed and self.store.unembedded_chunk_count() > 0:
                    self.index()
            except Exception as e:
                # one line, not a traceback: this runs on a background thread
                # of CLI commands too (e.g. the DB is locked by a running
                # server), and the next index back-fills anyway
                log.warning("vector back-fill after model load failed (%s: %s) · "
                            "the next index fills the vectors", type(e).__name__, e)
                log.debug("back-fill failure", exc_info=True)
            return

    def retry_embedder(self) -> None:
        """Retry a failed model load now instead of waiting for the backoff."""
        self._emb_retry_now.set()
        self._start_embedder_load()

    def embedder_state(self) -> dict[str, Any]:
        """First-run status of the embedding model, for onboarding surfaces.

        {"state": "ready"|"downloading"|"unavailable"|"disabled",
         "detail": Korean text or None, "model": str or None}

        `disabled` = no embedding provider at all (lexical-only by design).
        Asking also starts the background load if nothing started it yet ·
        it never blocks."""
        try:
            model = self.cfg.active_embed_model()
        except RuntimeError:
            return {"state": "disabled", "model": None,
                    "detail": "임베딩 모델이 없어 키워드 검색만 사용합니다"}
        if self._gated_llm() is None or self._emb_ready.is_set():
            return {"state": "ready", "detail": None, "model": model}
        self._start_embedder_load()
        if self._emb_ready.is_set():
            return {"state": "ready", "detail": None, "model": model}
        info = dict(self._emb_info)
        detail = info.get("detail")
        if info.get("state") == "downloading" and info.get("since"):
            import time as _t

            detail = f"{detail} · {int(_t.time() - info['since'])}초 경과"
        return {"state": info.get("state") or "downloading", "detail": detail,
                "model": model}

    def index(self, full: bool = False, progress=None, paths: Optional[set] = None,
              embed_wait: Optional[float] = None):
        """Sync the index with the vault. `embed_wait` bounds how long this
        call waits for a local embedding model that is still loading or
        downloading (default cfg.embed_load_wait); past it, notes are indexed
        lexical-only and vectors are back-filled once the model is ready.
        Long-running servers should pass embed_wait=0 so the first run is
        searchable within seconds.

        A targeted call (`paths=`: an editor save, an inbox filing, an MCP
        write) never waits for the model (its vectors are back-filled by the
        loader) and never blocks behind a long sync: if another sync holds the
        index for more than a second, the paths are queued and that sync
        indexes them when it finishes (the returned report is then empty)."""
        if paths is not None:
            wait = 0.0 if embed_wait is None else float(embed_wait)
            if not self._index_lock.acquire(timeout=self._PATH_LOCK_WAIT):
                with self._pending_mx:
                    self._pending_paths |= set(paths)
                self._drain_pending()  # the holder may have just finished
                from .ingestion.indexer import SyncReport

                return SyncReport()
        else:
            wait = float(getattr(self.cfg, "embed_load_wait", 600.0)) if embed_wait is None \
                else float(embed_wait)
            self._index_lock.acquire()
        try:
            return self._index_locked(full, progress, paths, wait)
        finally:
            self._index_lock.release()
            self._drain_pending()

    _PATH_LOCK_WAIT = 1.0

    def _drain_pending(self) -> None:
        """Index paths queued by targeted calls that found the index busy.
        Non-blocking: if someone holds the lock, they drain after release."""
        while True:
            with self._pending_mx:
                if not self._pending_paths or not self._index_lock.acquire(blocking=False):
                    return
                batch, self._pending_paths = self._pending_paths, set()
            try:
                self._index_locked(False, None, batch, 0.0)
            except Exception:
                import logging

                logging.getLogger("lemory.engine").warning(
                    "queued re-index of %d path(s) failed", len(batch), exc_info=True)
            finally:
                self._index_lock.release()

    def sync_if_idle(self):
        """Incremental sync for READ paths (MCP tools, the proxy): never waits
        for the embedding model and never queues behind a running sync · if
        one is running, the caller reads the index as it stands. Returns the
        SyncReport, or None when skipped."""
        if not self._index_lock.acquire(blocking=False):
            return None
        try:
            return self._index_locked(False, None, None, 0.0)
        finally:
            self._index_lock.release()
            self._drain_pending()

    def _index_locked(self, full: bool, progress, paths: Optional[set], wait: float):
        from .ingestion import Indexer

        self._index_embed_wait = wait
        # vectors from different embedding models live in different spaces —
        # comparing them silently returns garbage. Detect a model/dim switch
        # and force a full re-embed (old cache entries are keyed by model,
        # so switching BACK later is free).
        if not self.keyless:
            sig = self.embed_signature()
            stored = self.store.get_meta("embed_signature")
            import logging

            _log = logging.getLogger("lemory.engine")
            if stored is not None and stored != sig and self.store.chunk_count() > 0:
                _log.warning(
                    "embedding model changed (%s -> %s): re-embedding the whole "
                    "vault so search stays correct", stored, sig,
                )
                full = True
                paths = None
            elif (self.store.unembedded_chunk_count() > 0
                  and self._embedder_ready(wait)):
                # keyless→keyed upgrade (or a model that was still
                # downloading at the last sync): notes indexed without a provider have
                # NULL vectors. An incremental sync would only touch changed
                # files, leaving old notes permanently invisible to vector
                # search. Force a full pass so every note gets embedded.
                _log.info("provider now available: embedding %d chunks left "
                          "from a keyless index",
                          self.store.unembedded_chunk_count())
                full = True
                paths = None
        else:
            sig = None
            stored = self.store.get_meta("embed_signature")
            if stored is not None and self.store.chunk_count() > 0:
                # a key existed before and is gone now: keep the old vectors,
                # they are still valid — just don't claim a fresh signature
                sig = stored

        if self._indexer is None:
            self._indexer = Indexer(self)
        rep = self._indexer.sync(full=full, progress=progress, paths=paths)
        if sig is not None:
            self.store.set_meta("embed_signature", sig)
        if self.cfg.enrich_entities and not self.keyless:
            self._indexer.enrich_entities()
        # warm the query-path lexical structures (typo lexicon + first/
        # second-char buckets) in the background: on a large vault the
        # first search would otherwise pay a full-vocabulary scan inline
        # (~1-2s on 30k+ chunks). Writes invalidate them, so re-warm after
        # each sync. Daemon thread, errors swallowed — purely a cache.
        if self.store.chunk_count() > 5000:
            import threading

            threading.Thread(target=self._warm_lexicon, daemon=True).start()
        # same for the title matcher behind suggest/[[ completion: a cold
        # rebuild on 10k notes is ~40 ms (+~120 ms for the typo index)
        if rep.changed and self.store.doc_count() > 1000:
            import threading

            threading.Thread(target=self._warm_titles, daemon=True).start()
        return rep

    def _warm_lexicon(self) -> None:
        try:
            self.store.lexicon_buckets()
        except Exception:
            pass

    def _warm_titles(self) -> None:
        try:
            from .retrieval.hangul import TitleMatcher

            m = self.store.cached("hangul_title_matcher",
                                  lambda: TitleMatcher(self.store.title_rows()))
            m._ensure_tri()
        except Exception:
            pass

    def watch(self, on_sync=None, ready=None, stop=None) -> None:
        """Index, then follow the vault. The observer is armed before that
        index runs (catch_up), so an edit saved in between is never lost."""
        from .ingestion import watch as _watch

        _watch(self, on_sync=on_sync, ready=ready, stop=stop, catch_up=True)

    @staticmethod
    def as_of(when):
        """Context manager: searches and answers inside the block resolve
        relative dates ('지난 화요일', 'two weeks ago'), recency and the
        optional cfg.asof_cutoff against `when` (epoch seconds, a date /
        datetime, or 'YYYY-MM-DD[ HH:MM]') instead of the wall clock.
        Per-context (contextvars), so concurrent requests never share it."""
        from .retrieval.temporal import as_of, parse_reference

        ts = parse_reference(when)
        if when not in (None, "") and ts is None:
            raise ValueError(f"unreadable reference time: {when!r} (use YYYY-MM-DD)")
        return as_of(ts)

    def search(
        self, query: str, k: int = 8, graph: bool | None = None, mode: str = "hybrid",
        expand: bool | None = None, rerank: bool | None = None, record: bool = False,
        client: str = "", fields: dict[str, list[str]] | None = None,
        now=None, heads: int | None = None,
    ) -> list[ChunkHit]:
        """`now` = the moment of asking (see as_of); None = wall clock.
        `heads` = note-diverse leading slots on a breadth question (ask()
        sets it; None = cfg.aggregate_search_heads)."""
        from .retrieval import hybrid_search

        with self.as_of(now):
            hits = hybrid_search(
                self, query, k=k, graph=graph, mode=mode, expand=expand, rerank=rerank,
                fields=fields, heads=heads,
            ).hits
        # hit stats are opt-in per call site: the server and CLI record real
        # usage; library calls, tests and benchmarks stay invisible
        if record and hits:
            self.store.record_hits([h.doc_id for h in hits])
        if record and self.cfg.event_log:
            self.store.log_event("search", client=client, query=query,
                                 detail={"top": [h.path for h in hits[:3]]})
        return hits

    def ask(self, question: str, k: int | None = None, record: bool = False,
            client: str = "", deep: bool = False, on_step=None, now=None) -> "Answer":
        """Grounded answer with [n] citations. k=None → the configured /
        provider-aware budget (ask_budget). deep=True → multi-step evidence
        loop (search/grep/read/links, cfg.deep_rounds); `on_step(step)` is
        called per action (Korean `label`). `now` = the moment of asking
        (see as_of); None = wall clock."""
        from .retrieval.answer import answer

        with self.as_of(now):
            ans = answer(self, question, k=k, deep=deep, on_step=on_step)
        if record and ans.sources:
            self.store.record_hits([h.doc_id for h in ans.sources if h.doc_id > 0])
        if record and self.cfg.event_log:
            self.store.log_event("ask", client=client, query=question,
                                 detail={"top": [h.path for h in ans.sources[:3]]})
        return ans

    def ask_budget(self, question: str = "", k: int | None = None) -> dict[str, Any]:
        """The evidence budget ask() uses for `question`: {"k", "context_chars",
        "cloud", "verbatim"} (cfg.ask_k / ask_context_chars, 0 = auto)."""
        from .retrieval.answer import ask_budget, cloud_answerer, wants_verbatim

        kk, chars = ask_budget(self, question, k)
        return {"k": kk, "context_chars": chars, "cloud": cloud_answerer(self),
                "verbatim": wants_verbatim(question)}

    # ---- exact match + line ranges (agent tools: grep → read)
    def grep(self, pattern: str, *, regex: bool = False, ignore_case: bool = True,
             folder: str | None = None, limit: int = 20, context_lines: int = 0,
             lines_per_note: int = 5, max_chars: int | None = None) -> dict[str, Any]:
        """Literal (default) or safe-subset regex match over the raw text of
        indexed notes, NFC on both sides. Notes ranked by match count, each
        with title/path/date and matched lines (1-based, + context lines);
        total counts, `truncated` + a Korean `hint`. Raises ValueError (with
        `.status` 400) for a refused pattern. No embedder, no LLM."""
        from .retrieval.grep import grep

        return grep(self, pattern, regex=regex, ignore_case=ignore_case, folder=folder,
                    limit=limit, context_lines=context_lines,
                    lines_per_note=lines_per_note, max_chars=max_chars)

    def grep_text(self, result: dict[str, Any]) -> str:
        """Compact inline rendering of a grep() result (agents, CLI)."""
        from .retrieval.grep import render_text

        return render_text(result)

    def read_lines(self, path: str, start: int = 1, end: int | None = None,
                   max_lines: int = 400) -> dict[str, Any]:
        """Lines [start, end] (1-based, inclusive) of an INDEXED note's raw
        file, numbered like grep(). {"path", "title", "total_lines", "start",
        "end", "lines", "truncated", "hint"?}. ValueError (.status 404) for a
        note the index does not hold (private / excluded / unknown)."""
        from .retrieval.grep import read_lines

        return read_lines(self, path, start=start, end=end, max_lines=max_lines)

    def note_private(self, rel: str) -> bool:
        """True for a file the index never exposes (excluded folder, or
        `lemory: false` frontmatter) · read surfaces refuse it."""
        from .retrieval.grep import note_private

        return note_private(self, rel)

    def split_lines(self, text: str) -> list[str]:
        """The line splitter grep()/read_lines() number lines with."""
        from .retrieval.grep import split_lines

        return split_lines(text)

    def note_links(self, path: str) -> dict[str, Any]:
        """{"path", "title", "out": [{path, title, kind}], "in": [...]}."""
        from .retrieval.grep import note_links

        return note_links(self, path)

    def answer_llm(self):
        """The client that answers (generate/generate_stream), or None when
        no answer model is configured. Never raises."""
        if self.cfg.resolved_llm_provider() == "none" and self._llm is None:
            return None
        try:
            return self.llm
        except RuntimeError:
            return None

    def reload_answer_model(self) -> dict[str, Any]:
        """Apply changed answer settings (llm_provider, openai_base_url,
        openai_llm_model, anthropic_llm_model) now, without a restart: only
        the answer half of the client is rebuilt, so the loaded embedder
        stays. Returns llm_status()."""
        from .providers import create_generator

        c = self._llm
        if c is not None:
            lp = self.cfg.resolved_llm_provider()
            gen = create_generator(self.cfg) if lp in ("anthropic", "gemini", "openai") else None
            if hasattr(c, "_generator") and gen is not None:
                old, c._generator = c._generator, gen
                c.llm_model = gen.llm_model
                if hasattr(c, "_answers"):
                    c._answers = True
                if old is not None:
                    try:
                        old.close()
                    except Exception:
                        pass
            else:
                self._llm = None  # rebuilt lazily from the new settings
        return self.llm_status()

    def probe_answer_server(self, base_url: str) -> dict[str, Any]:
        """Reachability + chat models of an OpenAI-compatible local server
        (Ollama / LM Studio). Lists models only; never generates."""
        from .providers.openai import probe_server

        return probe_server(base_url)

    def llm_status(self) -> dict[str, Any]:
        """Who answers, for status surfaces (/api/system features.llm, CLI
        doctor, console): {"available", "provider", "model", "detail"}.
        provider ∈ anthropic|gemini|openai|local|none; detail is Korean
        guidance when unavailable. Never raises, never calls a model."""
        from .retrieval.views import llm_status

        ok, hint = llm_status(self)
        try:
            provider = self.cfg.resolved_llm_provider()
            model = self.cfg.active_llm_model() if ok else None
        except Exception:
            provider, model = "none", None
        return {"available": ok, "provider": provider, "model": model, "detail": hint}

    def suggest(self, q: str, k: int = 8) -> list[dict[str, Any]]:
        """Title autocomplete (prefix · substring · 초성 · typo-tolerant), no
        embedder needed. Items: {path, title, match, score}."""
        from .retrieval.hangul import suggest_titles

        return [{"path": m.path, "title": m.title, "match": m.match,
                 "score": round(float(m.score), 4)}
                for m in suggest_titles(self.store, q, k=k)]

    def followup_query(self, question: str,
                       history: list[dict] | None = None) -> tuple[str, list[str]]:
        """(retrieval query, carried terms) for a possibly context-dependent
        turn. Self-contained questions come back unchanged with []."""
        from .retrieval.followup import resolve_query

        return resolve_query(self, question, history)

    def search_view(self, q: str, k: int = 10, mode: str = "hybrid",
                    scope: dict[str, Any] | None = None, rerank: bool | None = None,
                    history: list[dict] | None = None, record: bool = False,
                    client: str = "", now=None) -> dict[str, Any]:
        """GET /api/search payload: highlighted snippets (U+E000/U+E001),
        per-hit signals, `corrected`, `took_ms`; scope = folder/tag/type/
        after/before; history = prior chat turns for follow-up queries;
        `now` = the moment of asking (see as_of)."""
        from .retrieval.views import search_view

        with self.as_of(now):
            return search_view(self, q, k=k, mode=mode, scope=scope, rerank=rerank,
                               history=history, record=record, client=client)

    def ask_stream(self, question: str, k: int | None = None,
                   scope: dict[str, Any] | None = None,
                   history: list[dict] | None = None, record: bool = False,
                   client: str = "", deep: bool = False):
        """Frames for POST /api/ask/stream: {"sources"} → {"delta"}* →
        {"done", "answer", "cited", ...} or {"error"}; {"no_llm": true} on
        the done frame when no answer model is configured. deep=True adds
        {"step": {...}} progress frames before the sources frame."""
        from .retrieval.views import ask_stream

        return ask_stream(self, question, k=k, scope=scope, history=history,
                          record=record, client=client, deep=deep)

    def conflicts(self, threshold: float = 0.80, limit: int = 30):
        """Cross-note disagreement scan (numbers/negation/duplicates). Local."""
        from .retrieval import find_conflicts

        return find_conflicts(self, threshold=threshold, limit=limit)

    def status(self) -> dict[str, Any]:
        # status is a purely local verb — it must work without any API key
        try:
            embed_model = f"{self.cfg.active_embed_model()} ({self.cfg.active_embed_dim()}d)"
            llm_model = self.cfg.active_llm_model()
        except RuntimeError:
            embed_model = llm_model = "unconfigured (no API key)"
        return {
            "vault": str(self.cfg.vault) if self.cfg.vault else None,
            "db": str(self.store.db_path),
            "documents": self.store.doc_count(),
            "chunks": self.store.chunk_count(),
            "links": self.store.link_count(),
            "vector_index": self.store.vector_index_kind(),
            "embed_model": embed_model,
            "llm_model": llm_model,
            "last_sync": self.store.get_meta("last_sync"),
        }

    def close(self) -> None:
        self._closed = True
        self._emb_retry_now.set()
        self.store.close()
        if self._llm is not None:
            self._llm.close()

    # ------------------------------------------------------------- the facade
    # Interfaces (CLI/HTTP/MCP/proxy/hooks) call THESE, never the ingestion/
    # retrieval modules directly · enforced by tests/test_architecture.py.
    # Each verb is a thin delegation; the point is a single, stable surface:
    # the engine is the product, the interfaces are adapters around it.

    # ---- notes: write / undo / approve
    def remember_note(self, content: str, **kw):
        from .ingestion.memory import save_memory

        return save_memory(self, content, **kw)

    def append_note(self, path: str, content: str, client: str = "") -> str:
        from .ingestion.memory import append_to_note

        return append_to_note(self, path, content, client=client)

    def trash_note(self, path: str, client: str = "", human: bool = False) -> str:
        from .ingestion.memory import trash_ai_note

        return trash_ai_note(self, path, client=client, human=human)

    def list_trash(self) -> list[dict]:
        from .ingestion.memory import list_trash

        return list_trash(self)

    def restore_note(self, name: str, client: str = "") -> str:
        from .ingestion.memory import restore_note

        return restore_note(self, name, client=client)

    def purge_note(self, name: str, client: str = "") -> str:
        from .ingestion.memory import purge_note

        return purge_note(self, name, client=client)

    def pending_notes(self) -> list[dict]:
        from .ingestion.memory import list_pending

        return list_pending(self)

    def approve_note(self, path: str, client: str = "") -> str:
        from .ingestion.memory import approve_memory

        return approve_memory(self, path, client=client)

    def read_note(self, rel: str) -> str:
        """Full markdown of a vault note (path-guarded)."""
        target = self.safe_path(rel)
        if not target.is_file():
            raise ValueError(f"no such note: {rel}")
        return read_text_any(target)

    def note_view(self, rel: str, level: str = "full") -> str:
        """Tiered read: L0 abstract / L1 overview / L2 full — derived
        deterministically at read time (no LLM, never drifts from the file)."""
        from .retrieval.context_views import note_view

        return note_view(self, rel, level=level)

    def context_tree(self, folder: str = "", depth: int = 2, per: int = 6) -> str:
        """The vault as a browsable tree with per-note L0 lines."""
        from .retrieval.context_views import context_tree

        return context_tree(self, folder=folder, depth=depth, per=per)

    def write_note(self, rel: str, content: str, client: str = "",
                   expect_mtime: float | None = None) -> str:
        """Full-content save of a note · the console editor's verb.

        This is a HUMAN edit surface (the console is the user's own tool),
        so unlike AI writes it may modify existing notes · but with the same
        professionalism a desktop editor ships: path guard, optimistic
        concurrency (`expect_mtime` rejects overwriting a note that changed
        under the editor), git checkpoint when enabled, immediate reindex,
        and an event-log entry so the timeline shows the edit."""
        rel = rel if rel.endswith(".md") else rel + ".md"
        # macOS stores Korean filenames as NFD; a vault synced across OSes
        # ends up with two byte-different spellings of the same 한글 name.
        # New files are born NFC; an existing NFD note stays reachable.
        import unicodedata
        nrel = unicodedata.normalize("NFC", rel)
        if nrel != rel and not self.safe_path(rel).is_file():
            rel = nrel
        target = self.safe_path(rel)
        if expect_mtime is not None and target.is_file():
            if abs(target.stat().st_mtime - expect_mtime) > 0.001:
                raise ValueError(
                    "conflict: the note changed on disk since it was opened · "
                    "reload before saving")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        rel = target.relative_to(self.cfg.resolved_vault()).as_posix()
        from .ingestion.memory import _git_checkpoint

        _git_checkpoint(self, rel, client or "console", "edit")
        self.index(paths={rel})
        if self.cfg.event_log:
            self.store.log_event("append", client=client or "console", path=rel,
                                 detail={"edit": True, "chars": len(content)})
        return rel

    def rename_note(self, src: str, dst: str, client: str = "") -> str:
        """Move/rename a note within the vault, keeping its history. Both ends
        are path-guarded; the destination must not already exist (no silent
        clobber). Reindexes both paths so search and the graph follow the move.

        Wikilinks that point at the old TITLE keep resolving · they target the
        title, not the path, and only the filename changed. A path-based link
        (rare in Obsidian) would need a vault-wide rewrite, which we
        deliberately don't do here (surprising, destructive); the drift
        scanner surfaces any broken path link afterward."""
        src = src if src.endswith(".md") else src + ".md"
        dst = dst if dst.endswith(".md") else dst + ".md"
        import unicodedata
        dst = unicodedata.normalize("NFC", dst)  # destinations are born NFC
        s_target = self.safe_path(src)
        d_target = self.safe_path(dst)
        if not s_target.is_file():
            raise ValueError(f"no such note: {src}")
        if d_target.exists():
            raise ValueError(f"already exists: {dst}")
        d_target.parent.mkdir(parents=True, exist_ok=True)
        s_target.rename(d_target)
        vault = self.cfg.resolved_vault()
        s_rel, d_rel = s_target.relative_to(vault).as_posix(), d_target.relative_to(vault).as_posix()
        # drop the old path from the index, add the new one
        self.store.delete_document(s_rel)
        self.index(paths={d_rel})
        if self.cfg.event_log:
            self.store.log_event("append", client=client or "console", path=d_rel,
                                 detail={"renamed_from": s_rel})
        return d_rel

    def safe_path(self, rel: str) -> "Path":
        """Resolve a vault-relative path, rejecting traversal out of the
        vault. THE path guard · every interface resolves user paths here."""
        from pathlib import Path as _P

        from .ingestion.memory import _safe_target

        return _P(_safe_target(self.cfg.resolved_vault(), rel))

    # ---- agent working memory (typed fragments / threads / anchors)
    def remember(self, content: str, **kw):
        from .ingestion.fragments import remember

        return remember(self, content, **kw)

    def reflect(self, summary: str, **kw):
        from .ingestion.fragments import reflect

        return reflect(self, summary, **kw)

    def set_anchor(self, path: str, on: bool = True, client: str = "") -> str:
        from .ingestion.fragments import set_anchor

        return set_anchor(self, path, on=on, client=client)

    def anchors(self, limit: int = 12) -> list[dict]:
        from .ingestion.fragments import anchored

        return anchored(self, limit=limit)

    def recall(self, query: str = "", **kw) -> list[dict]:
        from .retrieval.recall import recall

        return recall(self, query=query, **kw)

    def resume_case(self, case: str, **kw) -> dict:
        from .retrieval.recall import resume_case

        return resume_case(self, case, **kw)

    def open_cases(self, limit: int = 20) -> list[dict]:
        from .retrieval.recall import open_cases

        return open_cases(self, limit=limit)

    # ---- memory pyramid (L1 → L2 scenes → L3 persona) and skills
    def consolidate(self, use_llm: bool | None = None):
        from .ingestion.pyramid import consolidate

        return consolidate(self, use_llm=use_llm)

    def consolidate_due(self, now: float | None = None) -> bool:
        from .ingestion.pyramid import auto_consolidate_due

        return auto_consolidate_due(self, now=now)

    def scene_map(self, limit: int = 10) -> list[dict]:
        from .ingestion.pyramid import scene_index

        return scene_index(self, limit=limit)

    def persona(self, max_chars: int = 1200) -> str:
        from .ingestion.pyramid import persona_block

        return persona_block(self, max_chars=max_chars)

    def distill(self, **kw) -> list[str]:
        from .ingestion.distill import distill

        return distill(self, **kw)

    def extract_skills(self, cases: "list[str] | None" = None) -> list[str]:
        from .ingestion.skill_extract import extract_skills

        return extract_skills(self, cases=cases)

    def skills(self) -> list[dict]:
        from .ingestion.skill_extract import list_skills

        return list_skills(self)

    # ---- context assembly / discovery
    def context(self, max_chars: int = 2400) -> str:
        from .ingestion.memory import context_block

        return context_block(self, max_chars=max_chars)

    def related(self, path: str, k: int = 8) -> list[dict]:
        from .retrieval.search import related_notes

        return related_notes(self, path, k=k)

    def link_suggestions(self, path: "str | None" = None, k: int = 12) -> list[dict]:
        from .retrieval.links import suggest_links

        return suggest_links(self, path=path, k=k)

    def find_drift(self, **kw):
        from .retrieval.drift import detect_drift

        return detect_drift(self, **kw)

    def drift_repair_prompt(self, findings) -> str:
        from .retrieval.drift import render_repair_prompt

        return render_repair_prompt(findings, str(self.cfg.resolved_vault()))

    def run_connector(self, script, folder: str = ""):
        from .ingestion.connectors import run_connector

        return run_connector(self, script, folder=folder)

    def enrich_entities(self, max_docs: int = 50) -> int:
        from .ingestion import Indexer

        return Indexer(self).enrich_entities(max_docs=max_docs)

    # ---- sessions (chat capture / import)
    def log_session(self, messages: list[dict], answer: str, **kw) -> "str | None":
        from .ingestion.chat_import import log_assistant_session

        return log_assistant_session(self, messages, answer, **kw)

    def log_ask(self, session: str, question: str, answer: str,
                sources: "list[dict] | None" = None) -> "str | None":
        """Append an answered 묻기 exchange to its thread's session note
        (cfg.assistant_log_sessions). Returns the note path or None."""
        from .ingestion.chat_import import log_ask_turn

        return log_ask_turn(self, session, question, answer, sources)

    def import_chats(self, file, folder: str = "chats", limit: "int | None" = None) -> list[str]:
        from .ingestion.chat_import import import_conversations

        return import_conversations(self, file, folder=folder, limit=limit)

    # ---- second brain (BRAIN 0.4: lemory.brain + Korean importers)
    # Errors are ValueError subclasses carrying an HTTP-ish `.status`
    # (400/404/409/413/415) so adapters map them without knowing the brain package.
    def system_info(self) -> dict:
        from .brain.system import system_info

        return system_info(self)

    def today(self, date: "str | None" = None) -> dict:
        from .brain.today import today

        return today(self, date=date)

    def open_daily(self, date: "str | None" = None, client: str = "") -> dict:
        from .brain.today import open_daily

        return open_daily(self, date=date, client=client)

    def capture(self, text: str = "", url: str = "", title: str = "",
                tags: "list[str] | None" = None, source: str = "",
                client: str = "") -> dict:
        from .brain.inbox import capture

        return capture(self, text=text, url=url, title=title, tags=tags,
                       source=source, client=client)

    def inbox(self, limit: int = 50) -> dict:
        from .brain.inbox import list_inbox

        return list_inbox(self, limit=limit)

    def file_inbox(self, path: str, folder: str, title: str = "",
                   tags: "list[str] | None" = None, links: "list[str] | None" = None,
                   client: str = "", expect_mtime: "float | None" = None) -> dict:
        from .brain.inbox import file_note

        return file_note(self, path, folder, title=title, tags=tags, links=links,
                         client=client, expect_mtime=expect_mtime)

    def discard_inbox(self, path: str, client: str = "") -> dict:
        from .brain.inbox import discard

        return discard(self, path, client=client)

    def import_file(self, name: str, data: bytes, client: str = "") -> dict:
        from .brain.inbox import import_file

        return import_file(self, name, data, client=client)

    def import_kakao(self, data: bytes, room: str = "", me: str = "",
                     dry_run: bool = False, client: str = "") -> dict:
        from .brain.progress import index_paths
        from .ingestion.kakao import import_kakao

        return import_kakao(self, data, room=room, me=me, dry_run=dry_run, client=client,
                            index=lambda ps: index_paths(self, ps))

    def index_tracked(self, full: bool = False, embed_wait: Optional[float] = None):
        """`index()` that drives the pollable progress state (first run,
        POST /index). Same SyncReport return as index(). Servers pass
        embed_wait=0 (searchable at once; vectors back-filled later)."""
        from .brain.progress import run_index

        return run_index(self, full=full, embed_wait=embed_wait)

    def index_announce(self) -> None:
        """Flag a tracked index as starting (before its thread is spawned)."""
        from .brain.progress import announce

        announce(self)

    def index_progress(self) -> dict:
        from .brain.progress import tracker

        return tracker(self).snapshot(self)

    def review(self, limit: int = 20) -> dict:
        from .brain.review import review

        return review(self, limit=limit)

    def review_grade(self, path: str, grade: str, client: str = "") -> dict:
        from .brain.review import grade as _grade

        return _grade(self, path, grade, client=client)

    def review_track(self, path: str, on: bool = True, client: str = "") -> dict:
        from .brain.review import track

        return track(self, path, on=on, client=client)

    def review_state(self, path: str) -> dict:
        """{"tracked": bool, "due": float|None} for one note. Never raises."""
        from .brain.review import track_state

        return track_state(self, path)

    def memories(self, type: str = "", q: str = "", client: str = "",
                 limit: int = 100, offset: int = 0) -> dict:
        from .brain.memories import list_memories

        return list_memories(self, type=type, q=q, client=client, limit=limit,
                             offset=offset)

    def memory_detail(self, path: str) -> dict:
        from .brain.memories import memory_detail

        return memory_detail(self, path)

    def graph(self, focus: str = "", depth: int = 1, limit: int = 400) -> dict:
        from .brain.graphdata import graph

        return graph(self, focus=focus, depth=depth, limit=limit)

    def mentions(self, path: str) -> dict:
        from .brain.mentions import mentions

        return mentions(self, path)

    def note_levels(self, path: str) -> dict:
        from .brain.mentions import note_levels

        return note_levels(self, path)


class EmbedderNotReady(RuntimeError):
    """The local embedding model is still loading/downloading or failed to
    load · callers fall back to lexical-only behaviour (RuntimeError keeps
    every existing keyless code path working unchanged)."""


def _embed_failure_ko(e: BaseException) -> str:
    msg = str(e).lower()
    if isinstance(e, MemoryError) or "no space" in msg or "disk full" in msg or "errno 28" in msg:
        return "디스크 공간이 부족해 검색 모델을 저장하지 못했습니다"
    if "permission" in msg or "access is denied" in msg or "being used by another process" in msg \
            or isinstance(e, PermissionError):
        return "검색 모델 파일에 접근할 수 없습니다 (백신·다른 프로그램이 파일을 잠갔을 수 있습니다)"
    if "proxy" in msg or "ssl" in msg or "certificate" in msg:
        return "프록시/보안 설정 때문에 검색 모델을 내려받지 못했습니다"
    if any(w in msg for w in ("connect", "resolve", "timed out", "timeout", "network",
                              "offline", "huggingface", "unreachable", "max retries")):
        return "인터넷에 연결할 수 없어 검색 모델을 내려받지 못했습니다"
    return f"검색 모델을 불러오지 못했습니다 ({str(e)[:120]})"


def create_engine(**overrides) -> Engine:
    return Engine(load_config(**overrides))
