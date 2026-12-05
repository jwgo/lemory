"""CORE: nothing interactive stalls when the embedding model cannot load
(offline first run, repo gone). Defaults are kept (embed_load_wait 600 s,
embed_query_wait) so a regression to "wait for the model" shows up as a
multi-second call, not a pass."""

from __future__ import annotations

import asyncio
import threading
import time
from unittest.mock import patch

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine

FAST = 5.0  # seconds: "well under" the 8 s query wait and the 600 s index wait


class _FailingLoad:
    """Wraps the test fake; its model 'download' fails like an offline
    LocalClient (optionally after a delay, like a DNS timeout)."""

    def __init__(self, base, delay=0.0):
        self._base, self.delay = base, delay

    def __getattr__(self, name):
        return getattr(self._base, name)

    def load_embedder(self):
        if self.delay:
            time.sleep(self.delay)
        raise OSError("[Errno 11001] getaddrinfo failed: huggingface.co")


def _cfg(vault, tmp_path, dim):
    return LemoryConfig(vault=vault, data_dir=tmp_path / "d", embed_dim=dim,
                        gemini_api_key="t", embed_retry_seconds=60)


def _timed(fn, *a, **k):
    t = time.monotonic()
    out = fn(*a, **k)
    return out, time.monotonic() - t


def test_write_note_and_rename_never_wait_for_the_model(vault, tmp_path, fakes):
    dim, Fake = fakes
    eng = Engine(_cfg(vault, tmp_path, dim), llm=_FailingLoad(Fake(), delay=0.3))
    try:
        eng.index(embed_wait=0)
        rel, dt = _timed(eng.write_note, "새 메모.md", "# 새 메모\n\n오프라인 저장 테스트 퀘이사\n")
        assert dt < FAST, dt
        assert any(h.path == rel for h in eng.search("퀘이사", k=3))
        _, dt = _timed(eng.rename_note, rel, "옮긴 메모.md")
        assert dt < FAST, dt
    finally:
        eng.close()


def test_one_shot_search_skips_the_wait_once_the_load_failed(vault, tmp_path, fakes):
    dim, Fake = fakes
    first = Engine(_cfg(vault, tmp_path, dim), llm=_FailingLoad(Fake()))
    first.index(embed_wait=0)
    first.close()
    # a fresh process-like engine (no loader started yet), as `lemory search`
    eng = Engine(_cfg(vault, tmp_path, dim), llm=_FailingLoad(Fake(), delay=0.5))
    try:
        hits, dt = _timed(eng.search, "Mercury pricing", k=3)
        assert hits and dt < FAST, dt  # was: the full embed_query_wait
        assert eng.embedder_state()["state"] == "unavailable"
        hits, dt = _timed(eng.search, "Mercury", k=3)
        assert hits and dt < 1.0, dt  # known-failed: no wait at all
    finally:
        eng.close()


def test_targeted_index_queues_behind_a_running_sync(vault, tmp_path, fakes):
    dim, Fake = fakes
    eng = Engine(_cfg(vault, tmp_path, dim), llm=_FailingLoad(Fake()))
    try:
        eng.index(embed_wait=0)
        release = threading.Event()

        def long_sync():  # stands in for a first full index on a big vault
            with eng._index_lock:
                release.wait(10)

        t = threading.Thread(target=long_sync)
        t.start()
        time.sleep(0.05)
        rel, dt = _timed(eng.write_note, "대기열.md", "# 대기열\n\n블레이저 항목\n")
        assert dt < 2.5, dt  # ~1 s lock wait, then queued
        assert not any(h.path == rel for h in eng.search("블레이저", k=3))
        assert eng.sync_if_idle() is None  # read paths skip, never block
        release.set()
        t.join()
        eng._drain_pending()  # the holder's release drains (here: a raw lock)
        assert any(h.path == rel for h in eng.search("블레이저", k=3))
    finally:
        release.set()
        eng.close()


def test_mcp_remember_and_search_never_wait_for_the_model(vault, tmp_path, fakes):
    pytest.importorskip("mcp")
    from mcp.server.fastmcp import FastMCP

    dim, Fake = fakes
    eng = Engine(_cfg(vault, tmp_path, dim), llm=_FailingLoad(Fake(), delay=0.3))
    try:
        captured = {}
        with patch.object(FastMCP, "run", lambda self: captured.setdefault("app", self)):
            from lemory.interfaces.mcp import run_mcp

            _, dt = _timed(run_mcp, eng)  # stdio startup syncs the vault
        assert dt < FAST, dt
        app = captured["app"]
        loop = asyncio.new_event_loop()
        try:
            _, dt = _timed(loop.run_until_complete, app.call_tool(
                "remember", {"content": "배포 서버 포트는 8443 이다", "type": "fact",
                             "title": "배포 포트"}))
            assert dt < FAST, dt
            out, dt = _timed(loop.run_until_complete,
                             app.call_tool("search_notes", {"query": "배포 포트 8443"}))
            assert dt < FAST, dt
            assert "8443" in str(out)
        finally:
            loop.close()
    finally:
        eng.close()


def test_memory_frontmatter_names_the_client(vault, tmp_path, fakes):
    from lemory.ingestion.memory import save_memory

    dim, Fake = fakes
    eng = Engine(_cfg(vault, tmp_path, dim), llm=Fake())
    try:
        rel = save_memory(eng, "선호: 다크 모드", title="다크 모드", client="claude-desktop",
                          meta={"client": "spoofed"})
        text = (vault / rel).read_text(encoding="utf-8")
        assert 'client: "claude-desktop"' in text and "spoofed" not in text
        rel2 = save_memory(eng, "익명 메모", title="익명")
        assert "client:" not in (vault / rel2).read_text(encoding="utf-8")
    finally:
        eng.close()
