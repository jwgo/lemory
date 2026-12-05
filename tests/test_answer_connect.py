"""Keyless answers: connect an Ollama / LM Studio server from the console
(settings › 모델 › 답변 연결) instead of hand-editing lemory.toml, and the
change applies without a restart."""
from __future__ import annotations

import httpx

from lemory.providers.openai import probe_server


def _transport(status=200, payload=None, boom=False):
    def handler(request: httpx.Request) -> httpx.Response:
        if boom:
            raise httpx.ConnectError("refused", request=request)
        assert request.method == "GET" and request.url.path.endswith("/models")
        return httpx.Response(status, json=payload if payload is not None else {})
    return httpx.MockTransport(handler)


def test_probe_lists_chat_models_only_and_never_generates():
    t = _transport(payload={"data": [{"id": "qwen3:4b"}, {"id": "nomic-embed-text"},
                                     {"id": "gemma3:4b"}]})
    r = probe_server("http://127.0.0.1:11434/v1/", transport=t)
    assert r == {"ok": True, "models": ["qwen3:4b", "gemma3:4b"], "error": None}


def test_probe_explains_each_failure_in_korean():
    assert not probe_server("127.0.0.1:11434")["ok"]                       # no scheme
    down = probe_server("http://127.0.0.1:1/v1", transport=_transport(boom=True))
    assert not down["ok"] and "서버가 켜져" in down["error"]
    wrong = probe_server("http://127.0.0.1:11434", transport=_transport(status=404))
    assert not wrong["ok"] and "/v1" in wrong["error"]
    empty = probe_server("http://127.0.0.1:11434/v1",
                         transport=_transport(payload={"data": [{"id": "bge-embed"}]}))
    assert not empty["ok"] and "ollama pull" in empty["error"]


def test_probe_route_and_live_answer_reload(client, engine, monkeypatch):
    import lemory.providers.openai as oai

    monkeypatch.setattr(oai, "probe_server",
                        lambda url, **kw: {"ok": True, "models": ["qwen3:4b"], "error": None})
    r = client.post("/api/answer/probe", json={"base_url": "http://127.0.0.1:11434/v1"})
    assert r.status_code == 200 and r.json()["models"] == ["qwen3:4b"]

    class _Client:  # a local client with an answer slot (LocalClient's shape)
        _generator = None
        _answers = False
        llm_model = "none (local search-only)"

        def close(self):
            if self._generator is not None:
                self._generator.close()

    engine._llm = _Client()
    r = client.patch("/api/config", json={"llm_provider": "openai",
                                           "openai_base_url": "http://127.0.0.1:11434/v1",
                                           "openai_llm_model": "qwen3:4b"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"]["openai_llm_model"] == "qwen3:4b"
    assert body["llm"]["available"] is True and body["llm"]["provider"] == "openai"
    gen = engine._llm._generator          # swapped in place: embedder untouched
    assert gen is not None and gen.base == "http://127.0.0.1:11434/v1"
    assert engine._llm.llm_model == "qwen3:4b" and engine._llm._answers is True


def test_blank_model_means_the_servers_first_model(client, engine):
    r = client.patch("/api/config", json={"openai_llm_model": "  "})
    assert r.status_code == 200
    assert engine.cfg.openai_llm_model == "gpt-6-luna"  # compat client auto-picks
    assert client.patch("/api/config", json={"openai_llm_model": "a b"}).status_code == 400
