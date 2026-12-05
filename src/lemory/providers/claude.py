"""Anthropic (Claude) answer provider · generation only, embeddings stay local.

    ANTHROPIC_API_KEY=...        # or LEMORY_ANTHROPIC_API_KEY, or ~/.lemory/env
    [lemory]
    llm_provider = "anthropic"   # "auto" already picks it when the key exists
    anthropic_llm_model = "claude-haiku-5-5"   # or "claude-sonnet-5-5"

Uses the official `anthropic` SDK (Messages API, streaming via
`messages.stream(...).text_stream`). Current models reject `temperature` and
take `output_config.effort` instead, so answers run at effort "low" (chat-
shaped, latency-sensitive) and the temperature argument is accepted for
interface parity only.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterator

from .base import RateLimiter, parse_json_loose

log = logging.getLogger("lemory.claude")

DEFAULT_MODEL = "claude-haiku-5-5"
SELECTABLE_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")

# generations that take output_config.effort (Haiku/Sonnet 4.5 reject it)
_EFFORT_OK = re.compile(r"^claude-(?:opus-4-[5-9]|(?:opus|sonnet|haiku|fable|mythos)-[5-9])")


def _messages(prompt: str, history: list[dict] | None) -> list[dict[str, str]]:
    """Prior turns + this prompt as Messages-API turns (first must be user)."""
    msgs: list[dict[str, str]] = []
    for h in history or []:
        role = h.get("role") if isinstance(h, dict) else None
        content = str(h.get("content", "")).strip() if role else ""
        if role not in ("user", "assistant") or not content:
            continue
        if not msgs and role == "assistant":
            continue
        msgs.append({"role": role, "content": content})
    msgs.append({"role": "user", "content": prompt})
    return msgs


class AnthropicClient:
    """LLMClient for answers. `embed` is unsupported by design (Anthropic has
    no embedding endpoint) · the factory pairs this with a local embedder."""

    embed_model = ""
    embed_dim = 0

    def __init__(self, api_key: str, llm_model: str = DEFAULT_MODEL,
                 llm_fallback_model: str = "", llm_rpm: int = 50,
                 max_output_tokens: int = 2048, timeout: float = 120.0,
                 effort: str = "low", http_client: Any = None):
        import anthropic

        self.llm_model = llm_model or DEFAULT_MODEL
        self.llm_fallback_model = llm_fallback_model
        self.max_output_tokens = max_output_tokens
        self.effort = effort
        self._limiter = RateLimiter(llm_rpm)
        kw: dict[str, Any] = {"api_key": api_key, "timeout": timeout, "max_retries": 2}
        if http_client is not None:
            kw["http_client"] = http_client
        self._client = anthropic.Anthropic(**kw)

    def can_generate(self) -> bool:
        return True

    def _params(self, prompt: str, system: str | None, history: list[dict] | None,
                model: str, max_output_tokens: int | None) -> dict[str, Any]:
        # adaptive thinking shares max_tokens with the answer: leave headroom
        p: dict[str, Any] = {
            "model": model,
            "max_tokens": max(4096, 2 * (max_output_tokens or self.max_output_tokens)),
            "messages": _messages(prompt, history),
        }
        if system:
            p["system"] = system
        if self.effort and _EFFORT_OK.match(model):
            p["output_config"] = {"effort": self.effort}
        return p

    def _models(self, model: str | None) -> list[str]:
        if model:
            return [model]
        return list(dict.fromkeys(m for m in (self.llm_model, self.llm_fallback_model) if m))

    @staticmethod
    def _wrap(e: Exception) -> RuntimeError:
        status = getattr(e, "status_code", None)
        msg = getattr(e, "message", None) or str(e)
        return RuntimeError(f"Anthropic error {status or ''}: {msg}"[:600])

    @staticmethod
    def _fallback_worthy(e: Exception) -> bool:
        import anthropic

        if isinstance(e, anthropic.NotFoundError):
            return True
        return isinstance(e, anthropic.APIStatusError) and e.status_code in (529, 503)

    # ------------------------------------------------------------------- llm
    def generate(self, prompt: str, system: str | None = None, json_mode: bool = False,
                 temperature: float = 0.2, model: str | None = None,
                 thinking_budget: int = 0, max_output_tokens: int | None = None,
                 history: list[dict] | None = None) -> str:
        import anthropic

        if json_mode:
            system = ((system or "") + "\n\nRespond with a single JSON value only, "
                      "no prose and no code fences.").strip()
        last: Exception | None = None
        models = self._models(model)
        for i, m in enumerate(models):
            self._limiter.acquire()
            try:
                # streamed + accumulated: no HTTP-timeout guard on long answers
                with self._client.messages.stream(
                        **self._params(prompt, system, history, m, max_output_tokens)) as s:
                    msg = s.get_final_message()
                if msg.stop_reason == "refusal":
                    raise RuntimeError("Anthropic refusal: 모델이 이 요청에 답하지 않았습니다.")
                return "".join(b.text for b in msg.content if b.type == "text")
            except anthropic.APIError as e:
                last = e
                if i < len(models) - 1 and self._fallback_worthy(e):
                    log.warning("model %s failed (%s), trying fallback", m, e)
                    continue
                raise self._wrap(e) from e
        raise self._wrap(last or RuntimeError("no model"))

    def generate_json(self, prompt: str, system: str | None = None, **kw) -> Any:
        return parse_json_loose(self.generate(prompt, system=system, json_mode=True, **kw))

    def generate_stream(self, prompt: str, system: str | None = None,
                        temperature: float = 0.2, history: list[dict] | None = None,
                        max_output_tokens: int | None = None,
                        model: str | None = None) -> Iterator[str]:
        """Yield answer text deltas (thinking blocks are not surfaced)."""
        import anthropic

        models = self._models(model)
        for i, m in enumerate(models):
            self._limiter.acquire()
            emitted = False
            try:
                with self._client.messages.stream(
                        **self._params(prompt, system, history, m, max_output_tokens)) as s:
                    for text in s.text_stream:
                        if text:
                            emitted = True
                            yield text
                    if s.get_final_message().stop_reason == "refusal" and not emitted:
                        raise RuntimeError(
                            "Anthropic refusal: 모델이 이 요청에 답하지 않았습니다.")
                return
            except anthropic.APIError as e:
                if not emitted and i < len(models) - 1 and self._fallback_worthy(e):
                    log.warning("model %s failed (%s), trying fallback", m, e)
                    continue
                raise self._wrap(e) from e

    def embed(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT"):
        raise RuntimeError("Anthropic has no embedding endpoint; embeddings stay local")

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
