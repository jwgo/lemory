"""CORE: streamed answers, search view, suggest, and the answer providers
(OpenAI-compatible base_url, Anthropic over a mocked transport, llm_provider
resolution). No network: every provider talks to an in-process transport."""

from __future__ import annotations

import json

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.retrieval.hangul import HL_END, HL_START


def _frames(text: str) -> list[dict]:
    out = []
    for block in text.split("\n\n"):
        block = block.strip()
        if block.startswith("data:"):
            out.append(json.loads(block[5:].strip()))
    return out


class _StreamingFake:
    """FakeGemini + generate_stream (records what it was called with)."""

    def __init__(self, base, deltas=("머큐리는 ", "사용량 기반 [1]", " 요금제입니다 [2].")):
        self._base = base
        self.deltas = deltas
        self.seen: dict = {}
        self.llm_model = "fake-stream"

    def __getattr__(self, name):
        return getattr(self._base, name)

    def generate_stream(self, prompt, system=None, temperature=0.2, history=None, **kw):
        self.seen = {"prompt": prompt, "system": system, "history": history}
        yield from self.deltas


class _NoLLM:
    def __init__(self, base):
        self._base = base
        self.llm_model = "none"

    def __getattr__(self, name):
        return getattr(self._base, name)

    def can_generate(self):
        return False

    def generate(self, *a, **k):
        raise AssertionError("must not be called")


class _Failing(_StreamingFake):
    def generate_stream(self, prompt, system=None, **kw):
        yield "부분 "
        raise RuntimeError("429: Resource exhausted")


def _engine(vault, tmp_path, llm):
    cfg = LemoryConfig(vault=vault, data_dir=tmp_path / "d", embed_dim=64,
                       gemini_api_key="test", chunk_chars=400, chunk_overlap=60)
    eng = Engine(cfg, llm=llm)
    eng.index()
    return eng


# ---------------------------------------------------------------- ask_stream
def test_ask_stream_frames_and_citations(vault, tmp_path, fakes):
    _, Fake = fakes
    llm = _StreamingFake(Fake())
    eng = _engine(vault, tmp_path, llm)
    try:
        hist = [{"role": "user", "content": "Atlas가 뭐야?"},
                {"role": "assistant", "content": "분석 대시보드입니다 [1]."}]
        frames = list(eng.ask_stream("Mercury pricing plan", k=4, history=hist))
    finally:
        eng.close()
    assert "sources" in frames[0]
    src = frames[0]["sources"]
    assert src and [s["n"] for s in src] == list(range(1, len(src) + 1))
    assert {"path", "title", "heading", "snippet", "score", "signals"} <= set(src[0])
    assert [f["delta"] for f in frames[1:-1]] == list(llm.deltas)
    done = frames[-1]
    assert done["done"] is True and done["answer"].startswith("머큐리는")
    assert done["cited"] == [1, 2] and done["model"] == "fake-stream"
    # the prompt numbers notes in the same order as the sources frame
    assert f"[1] {src[0]['title']}" in llm.seen["prompt"]
    assert llm.seen["history"][-1]["role"] == "assistant"


def test_ask_stream_without_streaming_client_falls_back(engine):
    engine.index()
    frames = list(engine.ask_stream("Mercury pricing"))
    assert [k for k in frames[1]] == ["delta"] and frames[1]["delta"] == "fake answer [1]"
    assert frames[-1]["cited"] == [1]


def test_ask_stream_no_llm(vault, tmp_path, fakes):
    _, Fake = fakes
    eng = _engine(vault, tmp_path, _NoLLM(Fake()))
    try:
        frames = list(eng.ask_stream("Mercury pricing"))
    finally:
        eng.close()
    assert "sources" in frames[0] and frames[0]["sources"]
    assert frames[1] == {"done": True, "answer": "", "cited": [], "no_llm": True}
    assert len(frames) == 2


def test_ask_stream_error_frame_is_korean(vault, tmp_path, fakes):
    _, Fake = fakes
    eng = _engine(vault, tmp_path, _Failing(Fake()))
    try:
        frames = list(eng.ask_stream("Mercury pricing"))
    finally:
        eng.close()
    assert frames[1] == {"delta": "부분 "}
    assert "error" in frames[-1] and "한도" in frames[-1]["error"]
    assert not any(f.get("done") for f in frames)


# ------------------------------------------------------------------- routes
def test_api_search_shape(client, engine):
    engine.index()
    r = client.get("/api/search", params={"q": "Mercury pricing", "k": 5})
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"query", "corrected", "took_ms", "mode", "hits"}
    h = body["hits"][0]
    assert set(h) >= {"path", "title", "heading", "score", "date", "tags", "snippet", "signals"}
    assert set(h["signals"]) >= {"vector", "bm25", "graph", "temporal", "rerank"}
    assert len(h["snippet"]) <= 242
    assert any(HL_START in x["snippet"] and HL_END in x["snippet"] for x in body["hits"])
    assert client.get("/api/search", params={"q": " "}).status_code == 400
    assert "detail" in client.get("/api/search", params={"q": ""}).json()


def test_api_search_scope_tag(client, engine):
    engine.index()
    r = client.get("/api/search", params={"q": "dashboard", "tag": "project"}).json()
    assert r["hits"] and all("project" in h["tags"] for h in r["hits"])


def test_api_suggest_and_ask_stream(client, engine):
    engine.index()
    s = client.get("/api/suggest", params={"q": "merc"}).json()
    assert s["items"][0]["title"] == "Mercury Initiative"
    assert s["items"][0]["match"] in ("prefix", "substring", "chosung", "fuzzy")
    assert client.get("/api/suggest", params={"q": ""}).json() == {"items": []}
    r = client.post("/api/ask/stream", json={"question": "Mercury pricing", "k": 4})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    frames = _frames(r.text)
    assert "sources" in frames[0] and frames[-1]["done"] is True
    assert client.post("/api/ask/stream", json={"question": "  "}).status_code == 400


# ---------------------------------------------------------------- providers
def _mock_openai(handler):
    import httpx

    return httpx.MockTransport(handler)


def test_openai_compatible_base_url_request_shape():
    import httpx

    from lemory.providers.openai import OpenAIClient

    seen = []

    def handler(req: httpx.Request):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "nomic-embed"},
                                                      {"id": "qwen3:8b"}]})
        body = json.loads(req.content)
        seen.append((str(req.url), body, req.headers.get("authorization")))
        if body.get("stream"):
            sse = ('data: {"choices":[{"delta":{"content":"안"}}]}\n\n'
                   'data: {"choices":[{"delta":{"content":"녕"}}]}\n\ndata: [DONE]\n\n')
            return httpx.Response(200, text=sse,
                                  headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    c = OpenAIClient(api_key="", base_url="http://localhost:11434/v1",
                     transport=_mock_openai(handler))
    assert c.can_generate()
    assert c.generate("hi", system="sys") == "ok"
    url, body, auth = seen[0]
    assert url == "http://localhost:11434/v1/chat/completions"
    assert body["model"] == "qwen3:8b"  # the server's first chat model
    assert body["max_tokens"] == 2048 and "max_completion_tokens" not in body
    assert "reasoning_effort" not in body and auth is None
    assert "".join(c.generate_stream("hi")) == "안녕"
    c.close()


def test_openai_official_params_and_param_drop_retry():
    import httpx

    from lemory.providers.openai import OpenAIClient

    seen = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        seen.append(body)
        if "max_completion_tokens" in body:
            return httpx.Response(400, json={"error": {
                "message": "Unsupported parameter: 'max_completion_tokens'",
                "param": "max_completion_tokens"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    c = OpenAIClient(api_key="k", transport=_mock_openai(handler))
    assert c.llm_model == "gpt-6-luna"
    assert c.generate("hi", max_output_tokens=99) == "ok"
    first, second = seen[0], seen[1]
    assert first["model"] == "gpt-6-luna" and first["reasoning_effort"] == "none"
    assert first["max_completion_tokens"] == 99 and "temperature" in first
    assert second["max_tokens"] == 99 and "max_completion_tokens" not in second
    c.close()


_ANTHROPIC_SSE = [
    ("message_start", {"type": "message_start", "message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": [], "stop_reason": None, "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 1}}}),
    ("content_block_start", {"type": "content_block_start", "index": 0,
                             "content_block": {"type": "text", "text": ""}}),
    ("content_block_delta", {"type": "content_block_delta", "index": 0,
                             "delta": {"type": "text_delta", "text": "보증금은 "}}),
    ("content_block_delta", {"type": "content_block_delta", "index": 0,
                             "delta": {"type": "text_delta", "text": "5천만 원입니다 [1]."}}),
    ("content_block_stop", {"type": "content_block_stop", "index": 0}),
    ("message_delta", {"type": "message_delta",
                       "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                       "usage": {"output_tokens": 9}}),
    ("message_stop", {"type": "message_stop"}),
]


def _anthropic_client(seen: list, status: int = 200):
    anthropic = pytest.importorskip("anthropic")
    import httpx2

    from lemory.providers.claude import AnthropicClient

    def handler(req):
        seen.append((str(req.url), dict(req.headers), json.loads(req.content)))
        if status != 200:
            return httpx2.Response(status, json={"type": "error", "error": {
                "type": "rate_limit_error", "message": "rate limited"}})
        sse = "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in _ANTHROPIC_SSE)
        return httpx2.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return AnthropicClient(api_key="sk-test", http_client=http)


def test_anthropic_stream_mocked_transport():
    seen: list = []
    c = _anthropic_client(seen)
    hist = [{"role": "assistant", "content": "고아 턴은 버려진다"},
            {"role": "user", "content": "전세 계약 기억나?"},
            {"role": "assistant", "content": "네 [1]."}]
    out = list(c.generate_stream("보증금 얼마였지?", system="SYS", history=hist))
    assert "".join(out) == "보증금은 5천만 원입니다 [1]."
    url, headers, body = seen[0]
    assert url.endswith("/v1/messages")
    # SDK 2.x sends the key as a bearer token (1.x used x-api-key)
    assert "sk-test" in (headers.get("x-api-key", "") + headers.get("authorization", ""))
    assert "anthropic-version" in headers
    assert body["model"] == "claude-haiku-5-5" and body["stream"] is True
    assert body["system"] == "SYS" and "temperature" not in body
    assert body["output_config"] == {"effort": "low"}
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert c.generate("q") == "보증금은 5천만 원입니다 [1]."
    c.close()


def test_anthropic_error_maps_to_korean_frame():
    from lemory.retrieval.views import _ko_llm_error

    seen: list = []
    c = _anthropic_client(seen, status=429)
    c._client = c._client.with_options(max_retries=0)
    with pytest.raises(RuntimeError) as ei:
        list(c.generate_stream("q"))
    assert "429" in str(ei.value)
    assert "한도" in _ko_llm_error(ei.value)


# ------------------------------------------------------- llm_provider policy
@pytest.fixture
def _no_keys(monkeypatch):
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
              "LEMORY_ANTHROPIC_API_KEY", "LEMORY_OPENAI_BASE_URL", "LEMORY_LLM_PROVIDER",
              "LEMORY_PROVIDER"):
        monkeypatch.delenv(k, raising=False)


def test_llm_provider_auto_keeps_existing_setups(_no_keys, monkeypatch):
    assert LemoryConfig(gemini_api_key="g").resolved_llm_provider() == "gemini"
    assert LemoryConfig(openai_api_key="o").resolved_llm_provider() == "openai"
    assert LemoryConfig(provider="local").resolved_llm_provider() == "local"
    # pinned embed provider answers with itself even with an Anthropic key
    assert LemoryConfig(provider="gemini", gemini_api_key="g",
                        anthropic_api_key="a").resolved_llm_provider() == "gemini"


def test_llm_provider_anthropic_and_compat(_no_keys, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    cfg = LemoryConfig(provider="local")
    assert cfg.resolved_llm_provider() == "anthropic"
    assert cfg.active_llm_model() == "claude-haiku-5-5"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    cfg = LemoryConfig(provider="local", openai_base_url="http://localhost:1234/v1")
    assert cfg.resolved_llm_provider() == "openai"
    assert "localhost:1234" in cfg.active_llm_model()
    assert LemoryConfig(provider="local", llm_provider="none").resolved_llm_provider() == "none"


def test_create_client_wires_generator(_no_keys, monkeypatch):
    pytest.importorskip("anthropic")
    from lemory.providers import SplitClient, create_client
    from lemory.providers.claude import AnthropicClient
    from lemory.providers.local import LocalClient

    c = create_client(LemoryConfig(provider="local", anthropic_api_key="a"))
    assert isinstance(c, LocalClient) and isinstance(c._generator, AnthropicClient)
    assert c.llm_model == "claude-haiku-5-5" and c.can_generate()
    c = create_client(LemoryConfig(provider="gemini", gemini_api_key="g",
                                   llm_provider="anthropic", anthropic_api_key="a"))
    assert isinstance(c, SplitClient) and c.embed_model == "gemini-embedding-001"
    c = create_client(LemoryConfig(provider="local", llm_provider="none"))
    assert isinstance(c, LocalClient) and not c.can_generate()
    with pytest.raises(RuntimeError):
        c.generate("q")


def test_gemini_payload_per_generation():
    from lemory.providers.gemini import _payload

    p3 = _payload("gemini-3.6-flash", "q", "s", False, 0.1, 0, 512,
                  [{"role": "assistant", "content": "drop"}, {"role": "user", "content": "u"},
                   {"role": "assistant", "content": "a"}])
    g = p3["generationConfig"]
    assert g["thinkingConfig"] == {"thinkingLevel": "minimal"} and "temperature" not in g
    assert [c["role"] for c in p3["contents"]] == ["user", "model", "user"]
    p2 = _payload("gemini-2.5-flash-lite", "q", None, True, 0.1, 0, 512)
    g2 = p2["generationConfig"]
    assert g2["thinkingConfig"] == {"thinkingBudget": 0} and g2["temperature"] == 0.1
    assert g2["responseMimeType"] == "application/json"
    assert _payload("gemini-3.8-flash", "q", None, False, 0.1, 0, 9)[
        "generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
