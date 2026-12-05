"""Fully-local provider: ONNX embeddings via fastembed, no API key at all.

    [lemory]
    provider = "local"          # or just have no API key set with
                                # fastembed installed (pip install lemory[local])

Search/index run entirely on this machine (dragonkue's Korean-tuned
multilingual-e5-small-ko-v2, 384d, via a community ONNX export downloaded once
from HuggingFace). ask() needs a generator LLM, so it raises with guidance
unless a Gemini/OpenAI key is also configured · in that mixed mode, embeddings
stay local and only answer generation uses the API.
"""

from __future__ import annotations

import threading
from typing import Any

import numpy as np

from .base import normalize_embeddings

LOCAL_EMBED_DIM = 384

# Default local embedder: dragonkue's Korean-tuned multilingual-e5-small
# (384d, ~9ms/embed). fastembed has no built-in entry for it, so we register a
# community ONNX export below. Measured dense doc@8 0.86 vs the old MiniLM's
# 0.14 on KorMapleQA Korean semantic retrieval — the reason it is the default.
DEFAULT_EMBED_MODEL = "dragonkue/multilingual-e5-small-ko-v2"
_ONNX_SOURCE = "pos090011/multilingual-e5-small-ko-v2-onnx"
# The e5-ko default rides a community ONNX export (downloaded once, then cached
# locally). If that repo is unreachable at first install, we FAIL LOUD with the
# remedy rather than silently swapping models: an auto-swap is invisible to the
# embed-signature/cache (which key off the config's model name), so it would
# cache MiniLM vectors under e5 keys and never re-embed. This bundled built-in
# (same 384d) is the manual fallback we point the user at.
_FALLBACK_EMBED_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# e5-family models are trained with task prefixes; other models take raw text
_TASK_PREFIX = {"RETRIEVAL_DOCUMENT": "passage: ", "RETRIEVAL_QUERY": "query: "}

_REGISTERED: set = set()
_EMBED_BATCH = 32

# ONE ONNX session per model per process, shared by every provider instance.
# An Engine is cheap to create and callers (server per-request engines, batch
# benchmarks over many vaults) legitimately create many; without this cache
# each one instantiated its own onnxruntime session (~hundreds of MB of
# arena), which is both slow and — across hundreds of engines — an OOM.
# Never freed on close(): the session is process-wide by design.
_SHARED_MODELS: dict = {}
_SHARED_MODELS_LOCK = threading.Lock()


# Korean embedders fastembed has no built-in entry for, all torch-free ONNX:
# config name -> (ONNX repo, model file, pooling, dim). Switching
# `local_embed_model` changes the embed signature, so the vault re-embeds
# safely (never mixes dimensions).
#   quality tier: KURE-v1 (Korea Univ., bge-m3 base, 1024d) as rokrokss's int8
#   export (721 MB; CLS pooling + L2 per the export's card).
CUSTOM_MODELS: dict[str, tuple[str, str, str, int]] = {
    DEFAULT_EMBED_MODEL: (_ONNX_SOURCE, "onnx/model.onnx", "mean", LOCAL_EMBED_DIM),
    "nlpai-lab/KURE-v1": ("rokrokss/KURE-v1-onnx", "onnx/model_quantized.onnx", "cls", 1024),
}


def local_embed_dim(model: str) -> int:
    """Output dimension of a fastembed-backed local model (custom table, then
    fastembed's own registry; 384 if unknown, the historical default)."""
    if model in CUSTOM_MODELS:
        return CUSTOM_MODELS[model][3]
    try:
        from fastembed import TextEmbedding

        for m in TextEmbedding.list_supported_models():
            if m.get("model") == model:
                return int(m["dim"])
    except Exception:
        pass
    return LOCAL_EMBED_DIM


def _register_custom(model: str) -> None:
    """Register models fastembed doesn't ship in its built-in registry (our
    Korean e5, KURE) so `TextEmbedding(model_name=...)` can load them. Idempotent."""
    if model not in CUSTOM_MODELS or model in _REGISTERED:
        return
    _REGISTERED.add(model)
    repo, file, pooling, dim = CUSTOM_MODELS[model]
    try:
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType

        TextEmbedding.add_custom_model(
            model=model, pooling=PoolingType.CLS if pooling == "cls" else PoolingType.MEAN,
            normalization=True, sources=ModelSource(hf=repo), dim=dim, model_file=file)
    except Exception:
        pass  # already registered in this process, or fastembed too old


def _local_generate(prompt: str, system: str | None,
                    repo: str | None = None, file: str | None = None,
                    n_ctx: int | None = None, gpu_layers: int | None = None) -> str:
    """On-device answer for a keyless local install: Gemma 4 on llama.cpp (the
    same engine as the embedder) when `lemory[llama]` is installed, else a
    helpful error. Lets ask() and the console search view answer with no key.

    repo/file/n_ctx/gpu_layers come from config (the model + runtime the console
    'Models' card selects) so the search/ask path answers with the SAME model
    and window as the assistant · not a separate hardcoded default."""
    from . import gemma

    ok, _ = gemma.available()
    if ok:
        kw = {}
        if repo and file:
            kw = {"repo": repo, "file": file}
        if n_ctx:
            kw["n_ctx"] = n_ctx
        if gpu_layers is not None:
            kw["gpu_layers"] = gpu_layers
        return gemma.generate(system or "", prompt, **kw)
    raise RuntimeError(
        "로컬 답변 생성기가 없습니다: 검색은 오프라인으로 되지만 ask(답변)는 LLM이 "
        ' 필요합니다. 온디바이스 답변은 pip install "lemory[llama]" (Gemma 4), '
        "또는 GEMINI_API_KEY(무료)로 켜집니다."
    )


_NO_ANSWERS = "답변 모델이 꺼져 있습니다(llm_provider = \"none\"). 검색 결과만 제공합니다."


def _keyless_llm_label(answer_file: str | None) -> str:
    """What answers ask() in keyless mode: on-device Gemma if llama.cpp is
    installed, otherwise nothing. status/doctor show this, so it must match
    what generate() will actually do (a stale 'none' here was a real bug)."""
    from ..config import _has_module
    if _has_module("llama_cpp"):
        from .gemma import DEFAULT_FILE
        return f"{answer_file or DEFAULT_FILE} (on-device)"
    return "none (local search-only)"


class LocalClient:
    """LLMClient implementation with local embeddings and no generator."""

    def __init__(self, embed_model: str = DEFAULT_EMBED_MODEL, generator=None,
                 answer_repo: str | None = None, answer_file: str | None = None,
                 answer_n_ctx: int | None = None, answer_gpu_layers: int | None = None,
                 answers: bool = True):
        self._answers = answers  # False: llm_provider = "none" (search-only)
        self.llm_model = (generator.llm_model if generator
                          else _keyless_llm_label(answer_file) if answers
                          else "none (local search-only)")
        self.embed_model = embed_model
        self.embed_dim = local_embed_dim(embed_model)
        self._model = None
        self._lock = threading.Lock()
        self._generator = generator  # optional API client for ask()
        # configured on-device answer model + runtime (shared with the
        # assistant), so search/ask uses the model the user actually selected
        self._answer_repo = answer_repo
        self._answer_file = answer_file
        self._answer_n_ctx = answer_n_ctx
        self._answer_gpu_layers = answer_gpu_layers

    def _embedder(self):
        with self._lock:
            if self._model is None:
                with _SHARED_MODELS_LOCK:
                    shared = _SHARED_MODELS.get(self.embed_model)
                if shared is not None:
                    self._model = shared
                    return self._model
                import warnings

                _register_custom(self.embed_model)
                from fastembed import TextEmbedding

                with warnings.catch_warnings():
                    # fastembed >=0.6 warns that this model now uses mean
                    # pooling — informational for retrainers, alarming noise
                    # in every CLI run for users; our index and queries use
                    # the same pooling either way, so relevance is unaffected.
                    # (message-level filter: the warning's stacklevel points
                    # at our call site, so a module= filter can't catch it)
                    warnings.simplefilter("ignore", UserWarning)
                    try:
                        self._model = TextEmbedding(model_name=self.embed_model)
                    except Exception as exc:  # community ONNX repo unreachable/removed
                        if self.embed_model != DEFAULT_EMBED_MODEL:
                            raise
                        raise RuntimeError(
                            f"Could not load the default embedder "
                            f"'{DEFAULT_EMBED_MODEL}' ({exc}). It downloads once from "
                            f"a community ONNX export; if that HuggingFace repo is "
                            f"unreachable, set local_embed_model = "
                            f'"{_FALLBACK_EMBED_MODEL}" (bundled, 384d) in lemory.toml '
                            f"and run `lemory index --full`."
                        ) from exc
                with _SHARED_MODELS_LOCK:
                    _SHARED_MODELS[self.embed_model] = self._model
            return self._model

    def load_embedder(self) -> None:
        """Load (downloading on first use) the embedding model. The engine
        calls this on a background thread so a slow/failed first download
        never blocks indexing or search (see Engine.embedder_state)."""
        self._embedder()

    def embed(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> np.ndarray:
        prefix = _TASK_PREFIX.get(task_type, "passage: ") if "e5" in self.embed_model.lower() else ""
        # batch 32, not fastembed's 256: onnxruntime's arena keeps the peak
        # of the largest batch, and 256 long chunks held ~10.8 GB private
        # (vs 2.5 GB) while also running slower on CPU · identical vectors
        vecs = list(self._embedder().embed([prefix + t[:4000] for t in texts],
                                           batch_size=_EMBED_BATCH))
        out = np.asarray(vecs, dtype=np.float32)
        return normalize_embeddings(out)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text], task_type="RETRIEVAL_QUERY")[0]

    # ------------------------------------------------------------- generation
    def generate(self, prompt: str, system: str | None = None, **kw) -> str:
        if self._generator is not None:
            return self._generator.generate(prompt, system=system, **kw)
        if not self._answers:
            raise RuntimeError(_NO_ANSWERS)
        return _local_generate(prompt, system, self._answer_repo, self._answer_file,
                               self._answer_n_ctx, self._answer_gpu_layers)

    def generate_json(self, prompt: str, system: str | None = None, **kw) -> Any:
        if self._generator is not None:
            return self._generator.generate_json(prompt, system=system, **kw)
        from .base import parse_json_loose
        return parse_json_loose(
            _local_generate(prompt, system, self._answer_repo, self._answer_file,
                            self._answer_n_ctx, self._answer_gpu_layers))

    def can_generate(self) -> bool:
        """Whether generate()/generate_stream() can answer at all."""
        if self._generator is not None:
            can = getattr(self._generator, "can_generate", None)
            return bool(can()) if callable(can) else True
        if not self._answers:
            return False
        from . import gemma
        return gemma.available()[0]

    def generate_stream(self, prompt: str, system: str | None = None,
                        temperature: float = 0.2, history: list[dict] | None = None,
                        max_output_tokens: int | None = None, **kw):
        """Text deltas: the API generator's stream, or on-device Gemma's."""
        if self._generator is not None:
            stream = getattr(self._generator, "generate_stream", None)
            if callable(stream):
                yield from stream(prompt, system=system, temperature=temperature,
                                  history=history, max_output_tokens=max_output_tokens)
            else:
                yield self._generator.generate(prompt, system=system,
                                               temperature=temperature)
            return
        from . import gemma

        if not self._answers:
            raise RuntimeError(_NO_ANSWERS)
        if not gemma.available()[0]:
            _local_generate(prompt, system)  # raises the Korean guidance
            return
        kw2: dict[str, Any] = {}
        if self._answer_repo and self._answer_file:
            kw2 = {"repo": self._answer_repo, "file": self._answer_file}
        if self._answer_n_ctx:
            kw2["n_ctx"] = self._answer_n_ctx
        if self._answer_gpu_layers is not None:
            kw2["gpu_layers"] = self._answer_gpu_layers
        yield from gemma.chat_stream(system or "", list(history or []), prompt,
                                     max_output_tokens=max_output_tokens or 1024, **kw2)

    def close(self) -> None:
        if self._generator is not None:
            self._generator.close()
