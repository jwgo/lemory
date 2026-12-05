"""CORE: first-run resilience of the embedding model (contract §5) and
never-mixed vector spaces across a dimension change."""

from __future__ import annotations

import time

import numpy as np

from lemory.config import LemoryConfig
from lemory.engine import Engine


class _LoadingFake:
    """FakeGemini whose model 'download' can fail, like LocalClient."""

    def __init__(self, base, fail=True):
        self._base = base
        self.fail = fail
        self.loads = 0

    def __getattr__(self, name):
        return getattr(self._base, name)

    def load_embedder(self):
        self.loads += 1
        if self.fail:
            raise OSError("[Errno 11001] getaddrinfo failed: huggingface.co")


class _DimFake:
    def __init__(self, base, dim):
        self._base, self.dim = base, dim

    def __getattr__(self, name):
        return getattr(self._base, name)

    def embed(self, texts, task_type="RETRIEVAL_DOCUMENT"):
        v = self._base.embed(texts, task_type)
        return np.ascontiguousarray(v[:, : self.dim])

    def embed_query(self, text):
        return self.embed([text], "RETRIEVAL_QUERY")[0]


def _wait(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def _vec_lengths(store) -> set:
    return {r[0] for r in store.conn().execute(
        "SELECT length(vec) FROM chunks WHERE vec IS NOT NULL")}


def test_model_download_failure_never_breaks_index_or_search(vault, tmp_path, fakes):
    dim, Fake = fakes
    llm = _LoadingFake(Fake())
    cfg = LemoryConfig(vault=vault, data_dir=tmp_path / "d", embed_dim=dim,
                       gemini_api_key="t", embed_retry_seconds=0.2, embed_query_wait=0.0)
    eng = Engine(cfg, llm=llm)
    try:
        rep = eng.index(embed_wait=0)  # must not raise
        assert rep.chunks > 0 and eng.store.unembedded_chunk_count() > 0
        hits = eng.search("Mercury pricing", k=3)  # lexical legs answer
        assert any(h.title == "Mercury Initiative" for h in hits)
        view = eng.search_view("Mercury pricing", k=3)
        assert view["hits"] and not any(h["signals"]["vector"] for h in view["hits"])
        assert _wait(lambda: eng.embedder_state()["state"] == "unavailable")
        st = eng.embedder_state()
        assert st["model"] and "인터넷" in st["detail"]  # Korean, actionable
        # the network comes back: next retry loads, then vectors back-fill
        llm.fail = False
        eng.retry_embedder()
        assert _wait(lambda: eng.embedder_state()["state"] == "ready")
        assert _wait(lambda: eng.store.unembedded_chunk_count() == 0)
        assert _vec_lengths(eng.store) == {dim * 4}
    finally:
        eng.close()


def test_server_startup_survives_failed_model(vault, tmp_path, fakes):
    from fastapi.testclient import TestClient

    from lemory.interfaces.http import build_app

    dim, Fake = fakes
    cfg = LemoryConfig(vault=vault, data_dir=tmp_path / "d", embed_dim=dim,
                       gemini_api_key="t", embed_retry_seconds=60, embed_query_wait=0.0)
    eng = Engine(cfg, llm=_LoadingFake(Fake()))
    try:
        app = build_app(eng, watch=False, background_index=True)
        with TestClient(app, base_url="http://127.0.0.1") as c:
            assert _wait(lambda: eng.store.chunk_count() > 0)
            r = c.get("/api/search", params={"q": "Mercury"})
            assert r.status_code == 200 and r.json()["hits"]
    finally:
        eng.close()


def test_dimension_change_never_mixes_vectors(vault, tmp_path, fakes):
    dim, Fake = fakes
    base = Fake()
    data = tmp_path / "d"
    eng = Engine(LemoryConfig(vault=vault, data_dir=data, embed_dim=dim,
                              gemini_api_key="t"), llm=_DimFake(base, dim))
    try:
        eng.index()
        assert _vec_lengths(eng.store) == {dim * 4}
    finally:
        eng.close()
    # the user switches to a smaller model: model loading fails first
    small = dim // 2
    pending = _LoadingFake(_DimFake(base, small))
    cfg = LemoryConfig(vault=vault, data_dir=data, embed_dim=small, gemini_api_key="t",
                       embed_retry_seconds=60, embed_query_wait=0.0)
    eng = Engine(cfg, llm=pending)
    try:
        eng.index(embed_wait=0)
        # old 64-d vectors are gone, nothing 32-d yet: never a mixed space
        assert _vec_lengths(eng.store) in (set(), {small * 4})
        assert eng.search("Mercury pricing", k=3)  # lexical keeps working
        pending.fail = False
        eng.retry_embedder()
        assert _wait(lambda: eng.store.unembedded_chunk_count() == 0)
        assert _vec_lengths(eng.store) == {small * 4}
        assert eng.store.get_meta("embed_signature").endswith(f"|{small}")
    finally:
        eng.close()


def test_quality_tier_model_switch_is_one_setting_and_changes_signature(tmp_path):
    """local_embed_model = "nlpai-lab/KURE-v1" is the whole switch: 1024d is
    known without loading the model, and the signature differs from the
    default's, so the vault re-embeds instead of mixing 384d and 1024d."""
    from lemory.providers.local import CUSTOM_MODELS, LocalClient, local_embed_dim

    base = LemoryConfig(vault=tmp_path, data_dir=tmp_path / "d", provider="local")
    kure = LemoryConfig(vault=tmp_path, data_dir=tmp_path / "d", provider="local",
                        local_embed_model="nlpai-lab/KURE-v1")
    assert base.active_embed_dim() == 384 and kure.active_embed_dim() == 1024
    assert LocalClient("nlpai-lab/KURE-v1").embed_dim == 1024  # no download needed
    assert local_embed_dim("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2") == 384
    sig = lambda c: f"{c.active_embed_model()}|{c.active_embed_dim()}"  # noqa: E731
    assert sig(base) != sig(kure)
    assert all(pool in ("cls", "mean") for _, _, pool, _ in CUSTOM_MODELS.values())


def test_onnx_reranker_backend_routing(tmp_path, monkeypatch):
    """reranker_backend=auto falls back to the torch-free ONNX cross-encoder
    when llama.cpp is absent; a reranker failure keeps the fused ranking."""
    from lemory.providers import reranker
    from lemory.retrieval import search as S

    cfg = LemoryConfig(vault=tmp_path, data_dir=tmp_path / "d", provider="local")
    monkeypatch.setattr(reranker, "available", lambda: False)
    assert reranker.backend(cfg) == "onnx"
    cfg.reranker_backend = "llamacpp"
    assert reranker.backend(cfg) == "llamacpp"
    cfg.reranker_backend = "auto"
    seen = {}

    def fake(q, docs, model):
        seen["model"] = model
        return [0.1 * i for i in range(len(docs))]

    monkeypatch.setattr(reranker, "rerank_scores_onnx", fake)
    eng = type("E", (), {"cfg": cfg})()
    assert S._reranker_scores(eng, "q", ["a", "b"]) == [0.0, 0.1]
    assert seen["model"] == "BAAI/bge-reranker-v2-m3-int8"
    monkeypatch.setattr(reranker, "rerank_scores_onnx",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert S._reranker_scores(eng, "q", ["a"]) is None
