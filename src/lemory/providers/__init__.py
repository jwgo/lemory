"""LLM/embedding providers. `create_client(cfg)` is the single seam the
engine uses · provider choice lives in config, construction lives here.

Two independent choices: `cfg.resolved_provider()` picks the EMBEDDER (and
with it the vector space), `cfg.resolved_llm_provider()` picks who ANSWERS.
When they differ, the answer client rides along as a generator: LocalClient
already takes one, and keyed embedders are wrapped in `SplitClient`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .base import LLMClient, RateLimiter, parse_json_loose

if TYPE_CHECKING:
    from ..config import LemoryConfig

__all__ = ["LLMClient", "RateLimiter", "parse_json_loose", "create_client",
           "create_generator", "SplitClient"]


def create_generator(cfg: "LemoryConfig") -> Any | None:
    """The answer-only client for cfg.resolved_llm_provider(), or None for
    'local' (on-device Gemma) / 'none'."""
    lp = cfg.resolved_llm_provider()
    if lp == "anthropic":
        from .claude import AnthropicClient

        return AnthropicClient(api_key=cfg.resolved_anthropic_key(),
                               llm_model=cfg.anthropic_llm_model,
                               llm_rpm=cfg.anthropic_llm_rpm,
                               max_output_tokens=cfg.llm_max_output_tokens)
    if lp == "gemini" and cfg.resolved_gemini_key():
        from .gemini import GeminiClient

        return GeminiClient(
            api_key=cfg.resolved_gemini_key(), llm_model=cfg.llm_model,
            llm_fallback_model=cfg.llm_fallback_model, llm_rpm=cfg.llm_rpm,
            max_output_tokens=cfg.llm_max_output_tokens)
    if lp == "openai" and (cfg.openai_base_url or cfg.resolved_openai_key()):
        from .openai import OpenAIClient

        return OpenAIClient(
            api_key=cfg.resolved_openai_key(), llm_model=cfg.openai_llm_model,
            llm_rpm=cfg.openai_llm_rpm, max_output_tokens=cfg.llm_max_output_tokens,
            base_url=cfg.openai_base_url or None)
    return None


class SplitClient:
    """Keyed embedder + a different answer client (e.g. Gemini embeddings,
    Claude answers). Embedding calls go to `embedder`, generation to
    `generator`; `generator=None` means answers are off."""

    def __init__(self, embedder: Any, generator: Any | None):
        self._embedder_client = embedder
        self._generator = generator
        self.embed_model = embedder.embed_model
        self.embed_dim = embedder.embed_dim
        self.llm_model = generator.llm_model if generator else "none · search-only"

    def __getattr__(self, name: str) -> Any:  # embed_query, load_embedder, ...
        if name.startswith("__") or name == "_embedder_client":
            raise AttributeError(name)
        return getattr(self._embedder_client, name)

    def embed(self, texts, task_type: str = "RETRIEVAL_DOCUMENT"):
        return self._embedder_client.embed(texts, task_type=task_type)

    def _gen(self):
        if self._generator is None:
            raise RuntimeError("답변 모델이 꺼져 있습니다(llm_provider = \"none\").")
        return self._generator

    def can_generate(self) -> bool:
        g = self._generator
        if g is None:
            return False
        can = getattr(g, "can_generate", None)
        return bool(can()) if callable(can) else True

    def generate(self, prompt: str, system: str | None = None, **kw) -> str:
        return self._gen().generate(prompt, system=system, **kw)

    def generate_json(self, prompt: str, system: str | None = None, **kw):
        return self._gen().generate_json(prompt, system=system, **kw)

    def generate_stream(self, prompt: str, system: str | None = None, **kw):
        g = self._gen()
        stream = getattr(g, "generate_stream", None)
        if callable(stream):
            yield from stream(prompt, system=system, **kw)
        else:
            yield g.generate(prompt, system=system)

    def close(self) -> None:
        for c in (self._generator, self._embedder_client):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass


def create_client(cfg: "LemoryConfig") -> LLMClient:
    provider = cfg.resolved_provider()
    lp = cfg.resolved_llm_provider()
    if provider == "local":
        generator = create_generator(cfg) if lp in ("anthropic", "gemini", "openai") else None
        if cfg.resolved_local_backend() == "llamacpp":
            from .llamacpp import LlamaCppLocalClient

            return LlamaCppLocalClient(
                gguf_repo=cfg.local_embed_gguf_repo,
                gguf_file=cfg.local_embed_gguf_file,
                embed_dim=cfg.local_embed_gguf_dim, generator=generator,
                answer_repo=cfg.assistant_gguf_repo,
                answer_file=cfg.assistant_gguf_file,
                answer_n_ctx=cfg.answer_n_ctx, answer_gpu_layers=cfg.answer_gpu_layers)
        from .local import LocalClient

        return LocalClient(embed_model=cfg.local_embed_model, generator=generator,
                           answer_repo=cfg.assistant_gguf_repo,
                           answer_file=cfg.assistant_gguf_file,
                           answer_n_ctx=cfg.answer_n_ctx,
                           answer_gpu_layers=cfg.answer_gpu_layers,
                           answers=lp != "none")
    if provider == "openai":
        from .openai import OpenAIClient

        base: Any = OpenAIClient(
            api_key=cfg.resolved_openai_key(),
            llm_model=cfg.openai_llm_model,
            llm_rpm=cfg.openai_llm_rpm,
            embed_model=cfg.openai_embed_model,
            embed_dim=cfg.embed_dim,
            embed_rpm=cfg.openai_embed_rpm,
            max_output_tokens=cfg.llm_max_output_tokens,
        )
    else:
        from .gemini import GeminiClient

        base = GeminiClient(
            api_key=cfg.resolved_gemini_key(),
            llm_model=cfg.llm_model,
            llm_fallback_model=cfg.llm_fallback_model,
            llm_rpm=cfg.llm_rpm,
            embed_model=cfg.embed_model,
            embed_dim=cfg.embed_dim,
            embed_rpm=cfg.embed_rpm,
            embed_batch=cfg.embed_batch,
            max_output_tokens=cfg.llm_max_output_tokens,
        )
    same = lp == provider and not (lp == "openai" and cfg.openai_base_url)
    if same:
        return base
    return SplitClient(base, None if lp in ("none", "local") else create_generator(cfg))
