"""ANSWER-3: provider-aware budget + the grep/read/deep surfaces (MCP, HTTP,
CLI). Interfaces stay thin adapters over Engine verbs."""
from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from lemory.config import LemoryConfig, load_config
from lemory.engine import Engine
from lemory.retrieval.answer import CLOUD_BUDGET, LOCAL_BUDGET, ask_budget, wants_verbatim


# ------------------------------------------------------------------ budget
def _cfg(tmp_path, **kw):
    return LemoryConfig(vault=tmp_path, data_dir=tmp_path / ".d", **kw)


def test_auto_budget_follows_the_answer_model(tmp_path, monkeypatch):
    for v in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(v, raising=False)

    def budget(**kw):
        return ask_budget(Engine(_cfg(tmp_path, **kw), llm=object()), "회의 요약")

    assert budget(anthropic_api_key="x", provider="local") == CLOUD_BUDGET
    assert budget(gemini_api_key="x") == CLOUD_BUDGET
    assert budget(openai_api_key="x", provider="openai") == CLOUD_BUDGET
    # an OpenAI-compatible LOCAL server (Ollama, LM Studio) is a local model
    assert budget(provider="local", openai_base_url="http://127.0.0.1:11434/v1",
                  llm_provider="openai") == LOCAL_BUDGET
    assert budget(provider="local", llm_provider="local") == LOCAL_BUDGET
    assert budget(provider="local", llm_provider="none") == LOCAL_BUDGET
    # explicit settings win over auto; an explicit k wins over everything
    assert budget(gemini_api_key="x", ask_k=12, ask_context_chars=30000) == (12, 30000)
    eng = Engine(_cfg(tmp_path, gemini_api_key="x"), llm=object())
    assert ask_budget(eng, "q", k=5) == (5, CLOUD_BUDGET[1])
    assert eng.ask_budget("q")["cloud"] is True


@pytest.mark.parametrize("q,tight", [
    ("Quote it verbatim: what did I write about the launch?", True),
    ("What were my exact words about pricing?", True),
    ("회의록 원문 그대로 보여 줘", True),
    ("그 문단을 글자 그대로 옮겨 줘", True),
    ("What price was quoted to the customer?", False),
    ("회의에서 뭐라고 했지?", False),
    ("Which company reported the bug?", False),
])
def test_verbatim_requests_keep_the_tight_budget(tmp_path, q, tight):
    assert wants_verbatim(q) is tight
    eng = Engine(_cfg(tmp_path, gemini_api_key="x"), llm=object())
    assert ask_budget(eng, q) == (LOCAL_BUDGET if tight else CLOUD_BUDGET)


def test_budget_reaches_build_context(engine):
    engine.index()
    seen = {}
    import sys

    ans_mod = sys.modules["lemory.retrieval.answer"]  # the package re-exports answer()

    orig = ans_mod.build_context

    def spy(hits, max_chars=14000, **kw):
        seen.setdefault("max_chars", max_chars)
        return orig(hits, max_chars=max_chars, **kw)

    with patch.object(ans_mod, "build_context", spy):
        engine.ask("what is atlas?")
    assert seen["max_chars"] == CLOUD_BUDGET[1]


# --------------------------------------------------------------------- MCP
mcp_sdk = pytest.importorskip("mcp", reason="pip install 'lemory[mcp]'")


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture
def mcp_app(engine):
    from mcp.server.fastmcp import FastMCP

    captured = {}
    with patch.object(FastMCP, "run", lambda self: captured.setdefault("app", self)):
        from lemory.interfaces.mcp import run_mcp

        run_mcp(engine)
    return captured["app"]


def _call(app, name, args):
    _c, meta = _run(app.call_tool(name, args))
    return meta["result"]


def test_mcp_search_notes_formats_and_empty_hint(mcp_app):
    concise = json.loads(_call(mcp_app, "search_notes", {"query": "Mercury pricing", "k": 3}))
    assert concise and {"note", "path", "heading", "text", "score"} <= set(concise[0])
    assert all(len(h["text"]) <= 300 for h in concise)
    detailed = json.loads(_call(mcp_app, "search_notes",
                                {"query": "Mercury pricing", "k": 3,
                                 "response_format": "detailed"}))
    assert max(len(h["text"]) for h in detailed) >= max(len(h["text"]) for h in concise)
    empty = json.loads(_call(mcp_app, "search_notes", {"query": "zzqx", "k": 3,
                                                        "response_format": "concise"}))
    if isinstance(empty, dict):  # nothing matched at all
        assert empty["hits"] == [] and "grep_notes" in empty["hint"]


def test_mcp_grep_notes_then_read_note(mcp_app):
    txt = _call(mcp_app, "grep_notes", {"pattern": "FoundationDB"})
    assert "matches in" in txt and "Dana Petrov.md" in txt
    det = json.loads(_call(mcp_app, "grep_notes", {"pattern": "foundationdb",
                                                   "response_format": "detailed"}))
    hit = next(n for n in det["notes"] if n["path"] == "Dana Petrov.md")
    line = hit["lines"][0]["line"]
    read = json.loads(_call(mcp_app, "read_note", {"path": "Dana Petrov.md",
                                                   "offset": line - 1, "limit": 1}))
    assert read["first_line"] == line and read["content"] == hit["lines"][0]["text"]
    bad = json.loads(_call(mcp_app, "grep_notes", {"pattern": "(a+)+", "regex": True}))
    assert "error" in bad


def test_mcp_read_note_refuses_private_notes(mcp_app, vault):
    (vault / "secret.md").write_text("---\nlemory: false\n---\nsecret\n", encoding="utf-8")
    out = json.loads(_call(mcp_app, "read_note", {"path": "secret.md"}))
    assert "private" in out["error"]


def test_mcp_ask_notes_deep_reports_steps(mcp_app):
    out = json.loads(_call(mcp_app, "ask_notes", {"question": "Mercury pricing?",
                                                  "deep": True}))
    assert out["answer"] and out["outcome"] == "fallback" and out["steps"] == []
    assert out["sources"][0]["n"] == 1


# -------------------------------------------------------------------- HTTP
def test_http_grep_read_and_config(client, engine):
    engine.index()
    r = client.get("/api/grep", params={"q": "FoundationDB"})
    assert r.status_code == 200
    body = r.json()
    assert body["total_matches"] >= 2 and body["notes"][0]["lines"][0]["line"] >= 1
    nt = body["notes"][0]
    ln = nt["lines"][0]["line"]
    rr = client.get("/api/read", params={"path": nt["path"], "start": ln, "end": ln})
    assert rr.status_code == 200 and rr.json()["lines"] == [nt["lines"][0]["text"]]
    assert client.get("/api/grep", params={"q": "FoundationDB", "format": "text"}) \
        .text.startswith("grep 'FoundationDB'")
    assert client.get("/api/grep", params={"q": ""}).status_code == 400
    bad = client.get("/api/grep", params={"q": "(a+)+", "regex": "true"})
    assert bad.status_code == 400 and "반복" in bad.json()["detail"]
    assert client.get("/api/read", params={"path": "nope.md"}).status_code == 404

    assert client.patch("/api/config", json={"ask_k": "auto"}).json()["changed"] == {"ask_k": 0}
    assert client.patch("/api/config", json={"ask_k": 12}).status_code == 200
    assert engine.cfg.ask_k == 12
    assert client.patch("/api/config", json={"ask_k": 99}).status_code == 400
    assert client.patch("/api/config", json={"ask_context_chars": 500}).status_code == 400
    assert client.patch("/api/config", json={"entity_cards": True}).status_code == 200
    tun = client.get("/api/config").json()["tunable"]
    assert tun["ask_k"] == 12 and tun["entity_cards"] is True
    sysinfo = client.get("/api/system").json()
    assert sysinfo["answer"]["k"] == 12 and sysinfo["answer"]["entity_cards"] is True


def test_http_ask_deep_and_default_budget(client, engine):
    engine.index()
    r = client.post("/ask", json={"question": "Mercury pricing?"})
    assert r.status_code == 200 and "steps" not in r.json()
    r = client.post("/ask", json={"question": "Mercury pricing?", "deep": True})
    assert r.status_code == 200 and r.json()["outcome"] == "fallback"
    with client.stream("POST", "/api/ask/stream",
                       json={"question": "Mercury pricing?", "deep": True}) as s:
        frames = [json.loads(line[6:]) for line in s.iter_lines()
                  if line.startswith("data: ")]
    kinds = [next(iter(f)) for f in frames]
    first = kinds.index("sources")
    assert all(k == "step" for k in kinds[:first]) and frames[-1]["done"]
    assert frames[-1]["deep"]["outcome"] == "fallback"


# --------------------------------------------------------------------- CLI
@pytest.fixture
def cli_env(tmp_path, monkeypatch, fakes, vault):
    import lemory.interfaces.cli as cli

    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "LEMORY_VAULT",
                "LEMORY_DATA_DIR", "LEMORY_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    dim, fake = fakes

    def make_engine(**kw):
        cfg = load_config(**kw).model_copy(update={"gemini_api_key": "test",
                                                   "embed_dim": dim, "provider": "gemini",
                                                   "data_dir": tmp_path / "clidata"})
        return Engine(cfg, llm=fake())
    monkeypatch.setattr(cli, "create_engine", make_engine)
    eng = make_engine(vault=vault)
    eng.index()
    eng.close()
    return cli.app


def test_cli_grep_read_search_json(cli_env, vault):
    runner = CliRunner()
    v = ["--vault", str(vault)]
    r = runner.invoke(cli_env, ["grep", "FoundationDB", "--json", *v])
    assert r.exit_code == 0, r.output
    res = json.loads(r.output)
    nt = next(n for n in res["notes"] if n["path"] == "Dana Petrov.md")
    ln = nt["lines"][0]["line"]
    r = runner.invoke(cli_env, ["read", "Dana Petrov.md", "--start", str(ln),
                                "--end", str(ln), "--json", *v])
    assert r.exit_code == 0 and json.loads(r.output)["lines"] == [nt["lines"][0]["text"]]
    r = runner.invoke(cli_env, ["read", "Dana Petrov.md", "--start", str(ln), *v])
    assert f"{ln:>5}  " in r.output
    r = runner.invoke(cli_env, ["grep", "zzz-nothing-zzz", *v])
    assert r.exit_code == 1 and "search_notes" in r.output
    r = runner.invoke(cli_env, ["grep", "(a+)+", "--regex", "--json", *v])
    assert r.exit_code == 2 and "error" in json.loads(r.output)
    r = runner.invoke(cli_env, ["read", "nope.md", "--json", *v])
    assert r.exit_code == 2
    r = runner.invoke(cli_env, ["search", "Mercury pricing", "--json", "--k", "3", *v])
    assert r.exit_code == 0
    hits = json.loads(r.output)["hits"]
    assert hits and {"n", "path", "title", "score", "text"} <= set(hits[0])
    r = runner.invoke(cli_env, ["ask", "Mercury pricing?", "--json", *v])
    assert r.exit_code == 0 and json.loads(r.output)["answer"]


def test_agents_guidance_names_the_three_tools(tmp_path):
    from lemory.interfaces.agents import install_guidance

    install_guidance(tmp_path)
    text = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    for needle in ("What this memory is for", "grep_notes", "search_notes",
                   "read_note", "lemory grep"):
        assert needle in text


# ------------------------------------------------------- answer instruction
def test_ask_sends_the_tailoring_instruction(engine):
    """An advice question is answered from the user's own notes: the clause is
    part of the one system prompt every answer surface shares."""
    from lemory.retrieval.answer import SYSTEM, TAILOR_CLAUSE

    assert TAILOR_CLAUSE in SYSTEM and "rather than giving generic tips" in TAILOR_CLAUSE
    engine.index()
    seen = {}
    orig = engine.llm.generate

    def spy(prompt, system=None, **kw):
        seen["system"] = system
        return orig(prompt, system=system, **kw)

    with patch.object(engine.llm, "generate", spy):
        engine.ask("what is atlas?")
    assert TAILOR_CLAUSE in (seen["system"] or "")


def test_mcp_search_and_ask_take_a_reference_day(mcp_app, engine, vault):
    """as_of reaches the engine as the moment of asking; an unreadable date is
    an error message, never an exception."""
    seen = []
    orig_search, orig_ask = engine.search, engine.ask

    def search(*a, **kw):
        seen.append(("search", kw.get("now")))
        return orig_search(*a, **kw)

    def ask(*a, **kw):
        seen.append(("ask", kw.get("now")))
        return orig_ask(*a, **kw)

    with patch.object(engine, "search", search), patch.object(engine, "ask", ask):
        _call(mcp_app, "search_notes", {"query": "지난주 pricing", "as_of": "2024-04-01"})
        _call(mcp_app, "ask_notes", {"question": "what is atlas?", "as_of": "2024-04-01"})
        _call(mcp_app, "search_notes", {"query": "pricing"})
        bad = json.loads(_call(mcp_app, "search_notes", {"query": "pricing", "as_of": "soon"}))
        bad_ask = json.loads(_call(mcp_app, "ask_notes", {"question": "x", "as_of": "soon"}))
    assert ("search", "2024-04-01") in seen and ("ask", "2024-04-01") in seen
    assert ("search", None) in seen
    assert "error" in bad and "YYYY-MM-DD" in bad["hint"] and "error" in bad_ask
