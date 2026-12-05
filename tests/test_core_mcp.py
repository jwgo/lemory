"""CORE: MCP over Streamable HTTP at /mcp (same app, same host guard)."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("mcp", reason="pip install 'lemory[mcp]'")

_H = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def _rpc(c, method, params=None, id_=1):
    body = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        body["params"] = params
    r = c.post("/mcp", headers=_H, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _init(c):
    return _rpc(c, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "t", "version": "0"}})


def test_mcp_http_lists_tools_in_fixed_order_and_calls(client, engine):
    engine.index()
    assert _init(client)["result"]["serverInfo"]["name"] == "lemory"
    names = [t["name"] for t in _rpc(client, "tools/list", {}, 2)["result"]["tools"]]
    assert names[0] == "search_notes" and names[-2:] == ["capture", "today"]
    assert names == [t["name"] for t in _rpc(client, "tools/list", {}, 3)["result"]["tools"]]
    res = _rpc(client, "tools/call", {"name": "search_notes",
                                      "arguments": {"query": "Mercury pricing", "k": 3}}, 4)
    hits = json.loads(res["result"]["content"][0]["text"])
    assert hits and hits[0]["path"].endswith(".md")
    bad = _rpc(client, "tools/call", {"name": "capture",
                                      "arguments": {"url": "file:///etc/passwd"}}, 5)
    assert bad["result"]["structuredContent"] == {"error": "url은 http(s)만 지원합니다"}


def test_mcp_http_respects_host_guard(engine):
    from fastapi.testclient import TestClient

    from lemory.interfaces.http import build_app

    with TestClient(build_app(engine, watch=False), base_url="http://evil.example") as c:
        r = c.post("/mcp", headers=_H, json={"jsonrpc": "2.0", "id": 1,
                                             "method": "tools/list"})
        assert r.status_code == 421


def test_mcp_http_write_is_searchable_at_once(client, engine):
    """Over HTTP the per-call read syncs are no-ops (the watcher owns
    freshness), but a WRITE tool still indexes its own note immediately."""
    engine.index()
    _init(client)
    _rpc(client, "tools/call", {"name": "remember", "arguments": {
        "content": "스테이징 DB 포트는 5544 로 바뀌었다", "type": "fact", "title": "스테이징 포트"}}, 2)
    res = _rpc(client, "tools/call", {"name": "search_notes",
                                      "arguments": {"query": "스테이징 DB 포트 5544", "k": 3}}, 3)
    hits = json.loads(res["result"]["content"][0]["text"])
    assert any("5544" in json.dumps(h, ensure_ascii=False) or "스테이징" in h["note"]
               for h in hits), hits
