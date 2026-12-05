"""OpenAI provider (LLM + embeddings) with the same interface as GeminiClient.

Lemory is provider-agnostic: set `provider = "openai"` (or just have only
OPENAI_API_KEY in the environment) and everything · indexing, retrieval,
ask() · runs on OpenAI models instead of Gemini.

The same client speaks to any OpenAI-compatible server · the no-compiler path
to a local answer model:

    [lemory]
    openai_base_url = "http://localhost:11434/v1"   # Ollama
    # LM Studio: http://localhost:1234/v1 · llama-server: http://localhost:8080/v1
    openai_llm_model = "qwen3:8b"   # optional: the server's first model is used

Note: switching embedding providers changes the vector space; run
`lemory index --full` afterwards (cached embeddings are keyed by model,
so nothing is silently mixed).
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from typing import Any, Iterator

import httpx
import numpy as np

from .base import RateLimiter, normalize_embeddings, parse_json_loose

log = logging.getLogger("lemory.openai")

BASE = "https://api.openai.com/v1"

# Doc-verified 2026-12-04 (developers.openai.com models + deprecations pages):
# gpt-4o-mini shuts down 2027-01-14 with gpt-6-luna as the named replacement.
# The old ID stays as the fallback until then.
DEFAULT_LLM_MODEL = "gpt-6-luna"
LEGACY_FALLBACKS = ("gpt-4o-mini",)

# official reasoning models that accept reasoning_effort "none" (which is what
# lets temperature through); others get neither field.
_EFFORT_NONE_OK = re.compile(r"^gpt-(?:5\.[1-9]|6)")


def _parse_retry_after(value: str | None) -> float | None:
    """Retry-After may be seconds ('37') or an HTTP-date · only trust seconds."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def probe_server(base_url: str, timeout: float = 4.0, transport: Any = None) -> dict[str, Any]:
    """Is an OpenAI-compatible answer server (Ollama, LM Studio,
    llama-server) reachable at `base_url`, and which chat models does it
    serve? Lists models only (GET /models): never generates, so a probe
    costs nothing. {"ok", "models", "error"}; never raises."""
    base = (base_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return {"ok": False, "models": [], "error": "http(s):// 로 시작하는 주소를 넣어 주세요"}
    kw: dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        kw["transport"] = transport
    try:
        with httpx.Client(**kw) as http:
            r = http.get(f"{base}/models")
    except httpx.HTTPError as e:
        return {"ok": False, "models": [],
                "error": f"연결하지 못했어요 · 서버가 켜져 있는지 확인하세요 ({type(e).__name__})"}
    if r.status_code != 200:
        return {"ok": False, "models": [], "error": f"서버가 {r.status_code} 로 답했어요 · 주소 끝이 /v1 인지 확인하세요"}
    try:
        data = r.json().get("data") or []
        ids = [str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id")]
    except (ValueError, AttributeError):
        return {"ok": False, "models": [], "error": "OpenAI 호환 서버의 응답이 아니에요"}
    chat = [i for i in ids if "embed" not in i.lower()][:50]
    if not chat:
        return {"ok": False, "models": [],
                "error": "서버는 켜져 있지만 받아 둔 대화 모델이 없어요 (예: ollama pull qwen3:4b)"}
    return {"ok": True, "models": chat, "error": None}


class _BadParam(RuntimeError):
    def __init__(self, param: str, body: str):
        super().__init__(f"OpenAI error 400: {body}")
        self.param = param


class OpenAIClient:
    def __init__(
        self,
        api_key: str,
        llm_model: str = DEFAULT_LLM_MODEL,
        llm_rpm: int = 60,
        embed_model: str = "text-embedding-3-small",
        embed_dim: int = 768,
        embed_rpm: int = 300,
        max_output_tokens: int = 2048,
        timeout: float = 120.0,
        base_url: str | None = None,
        transport: Any = None,
    ):
        self.api_key = api_key
        self.base = (base_url or BASE).rstrip("/")
        self.compat = bool(base_url) and self.base != BASE
        # a local server never knows OpenAI's model names: use the server's own
        self._auto_model = self.compat and llm_model in (DEFAULT_LLM_MODEL, *LEGACY_FALLBACKS)
        self.llm_model = llm_model
        self.embed_model = embed_model
        self.embed_dim = embed_dim
        self.max_output_tokens = max_output_tokens
        self._llm_limiter = RateLimiter(llm_rpm)
        self._embed_limiter = RateLimiter(embed_rpm)
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        kw: dict[str, Any] = {"timeout": timeout, "headers": headers}
        if transport is not None:
            kw["transport"] = transport
        self._http = httpx.Client(**kw)
        self._dropped: set[str] = set()  # params this server rejected once

    # ------------------------------------------------------------------ http
    def _post(
        self, url: str, payload: dict, limiter,
        max_tries: int = 6, max_rate_limit_tries: int = 20,
    ) -> dict:
        """POST with retries. Like the Gemini client, 429s get their own more
        patient budget · sitting at a rate ceiling is not a real failure."""
        last_err: Exception | None = None
        attempt = 0
        rate_limited = 0
        tries = 2 if self.compat else max_tries  # a local server is up or it isn't
        while attempt < tries and rate_limited < max_rate_limit_tries:
            limiter.acquire()
            try:
                r = self._http.post(url, json=payload)
            except httpx.HTTPError as e:
                last_err = e
                attempt += 1
                if attempt < tries:
                    time.sleep(min(2**attempt, 20) + random.random())
                continue
            if r.status_code == 200:
                return r.json()
            body = r.text[:1000]
            if r.status_code == 429:
                rate_limited += 1
                delay = _parse_retry_after(r.headers.get("retry-after")) or min(
                    15 * rate_limited, 60)
                last_err = RuntimeError(f"429: {body[:200]}")
                time.sleep(delay + random.random())
                continue
            if r.status_code >= 500:
                attempt += 1
                last_err = RuntimeError(f"{r.status_code}: {body[:200]}")
                time.sleep(min(2**attempt * 2, 30) + random.random())
                continue
            if r.status_code == 400:
                bad = _rejected_param(body, payload)
                if bad:
                    raise _BadParam(bad, body)
            raise RuntimeError(f"OpenAI error {r.status_code}: {body}")
        raise RuntimeError(f"OpenAI request failed after {tries} tries: {last_err}")

    # ------------------------------------------------------------------- llm
    def can_generate(self) -> bool:
        return bool(self.api_key) or self.compat

    def _resolve_model(self) -> str:
        if self._auto_model:
            self._auto_model = False
            try:
                r = self._http.get(f"{self.base}/models", timeout=5.0)
                ids = [m.get("id") for m in (r.json().get("data") or []) if m.get("id")]
                chat = [i for i in ids if "embed" not in i.lower()]
                if chat:
                    self.llm_model = chat[0]
            except Exception as e:
                log.warning("could not list models at %s (%s)", self.base, e)
        return self.llm_model

    def _models(self, model: str | None) -> list[str]:
        if model:
            return [model]
        first = self._resolve_model()
        if self.compat:
            return [first]
        return list(dict.fromkeys([first, *LEGACY_FALLBACKS]))

    def _payload(self, m: str, prompt: str, system: str | None, history: list[dict] | None,
                 temperature: float, max_tokens: int, json_mode: bool) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        if system:
            messages.append({"role": "system", "content": system})
        for h in history or []:
            role = h.get("role") if isinstance(h, dict) else None
            text = str(h.get("content", "")).strip() if role else ""
            if role in ("user", "assistant") and text:
                messages.append({"role": role, "content": text})
        messages.append({"role": "user", "content": prompt})
        payload: dict[str, Any] = {"model": m, "messages": messages,
                                   "temperature": temperature}
        if self.compat:
            payload["max_tokens"] = max_tokens  # what every local server knows
        else:
            payload["max_completion_tokens"] = max_tokens
            if _EFFORT_NONE_OK.match(m):
                payload["reasoning_effort"] = "none"  # keeps temperature legal
            elif m.startswith(("gpt-5", "o1", "o3", "o4")):
                payload.pop("temperature")  # reasoning model without "none"
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        for p in self._dropped:
            payload.pop(p, None)
        if ("max_completion_tokens" in self._dropped and "max_tokens" not in self._dropped
                and "max_tokens" not in payload):
            payload["max_tokens"] = max_tokens
        return payload

    def _post_llm(self, payload: dict) -> dict:
        """POST a chat completion, dropping any parameter the server rejects
        (e.g. an older server without max_completion_tokens) and retrying."""
        for _ in range(4):
            try:
                return self._post(f"{self.base}/chat/completions", payload, self._llm_limiter)
            except _BadParam as e:
                self._dropped.add(e.param)
                val = payload.pop(e.param, None)
                if e.param == "max_completion_tokens" and val is not None:
                    payload["max_tokens"] = val
        return self._post(f"{self.base}/chat/completions", payload, self._llm_limiter)

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        json_mode: bool = False,
        temperature: float = 0.2,
        model: str | None = None,
        thinking_budget: int = 0,  # accepted for interface parity; unused
        max_output_tokens: int | None = None,
        history: list[dict] | None = None,
    ) -> str:
        models = self._models(model)
        last: Exception | None = None
        for i, m in enumerate(models):
            payload = self._payload(m, prompt, system, history, temperature,
                                    max_output_tokens or self.max_output_tokens, json_mode)
            try:
                data = self._post_llm(payload)
                return data["choices"][0]["message"]["content"] or ""
            except Exception as e:
                last = e
                if i == len(models) - 1:
                    raise
                log.warning("model %s failed (%s), trying fallback", m, e)
        raise RuntimeError(f"all models failed: {last}")

    def generate_json(self, prompt: str, system: str | None = None, **kw) -> Any:
        text = self.generate(prompt, system=system, json_mode=True, **kw)
        return parse_json_loose(text)

    def generate_stream(self, prompt: str, system: str | None = None,
                        temperature: float = 0.2, history: list[dict] | None = None,
                        max_output_tokens: int | None = None,
                        model: str | None = None) -> Iterator[str]:
        """Yield text deltas from a streamed chat completion (SSE)."""
        models = self._models(model)
        for i, m in enumerate(models):
            payload = self._payload(m, prompt, system, history, temperature,
                                    max_output_tokens or self.max_output_tokens, False)
            payload["stream"] = True
            emitted = False
            try:
                for _attempt in range(3):
                    self._llm_limiter.acquire()
                    with self._http.stream("POST", f"{self.base}/chat/completions",
                                           json=payload) as r:
                        if r.status_code == 400:
                            body = r.read().decode("utf-8", "replace")[:1000]
                            bad = _rejected_param(body, payload)
                            if bad and not emitted:
                                self._dropped.add(bad)
                                val = payload.pop(bad, None)
                                if bad == "max_completion_tokens" and val is not None:
                                    payload["max_tokens"] = val
                                continue
                            raise RuntimeError(f"OpenAI error 400: {body}")
                        if r.status_code != 200:
                            body = r.read().decode("utf-8", "replace")[:600]
                            raise RuntimeError(f"OpenAI error {r.status_code}: {body}")
                        for line in r.iter_lines():
                            if not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if raw == "[DONE]":
                                break
                            try:
                                data = json.loads(raw)
                            except json.JSONDecodeError:
                                continue
                            for ch in data.get("choices") or []:
                                t = (ch.get("delta") or {}).get("content")
                                if t:
                                    emitted = True
                                    yield t
                        return
                raise RuntimeError("OpenAI request kept rejecting parameters")
            except (httpx.HTTPError, RuntimeError) as e:
                if emitted or i == len(models) - 1:
                    if isinstance(e, httpx.HTTPError):
                        raise RuntimeError(f"OpenAI connect error: {e}") from e
                    raise
                log.warning("model %s stream failed (%s), trying fallback", m, e)

    # ------------------------------------------------------------- embeddings
    def embed(self, texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> np.ndarray:
        out = np.zeros((len(texts), self.embed_dim), dtype=np.float32)
        B = 256
        for i in range(0, len(texts), B):
            batch = [t[:8000] if t.strip() else " " for t in texts[i : i + B]]
            body: dict[str, Any] = {"model": self.embed_model, "input": batch}
            if not self.compat:
                body["dimensions"] = self.embed_dim  # compatible servers often reject it
            data = self._post(f"{self.base}/embeddings", body, self._embed_limiter)
            for j, item in enumerate(data["data"]):
                out[i + j] = np.asarray(item["embedding"], dtype=np.float32)[: self.embed_dim]
        return normalize_embeddings(out)

    def close(self) -> None:
        self._http.close()


def _rejected_param(body: str, payload: dict) -> str | None:
    """Which optional parameter a 400 complains about, if any we can drop."""
    try:
        err = json.loads(body).get("error") or {}
    except (ValueError, AttributeError):
        err = {}
    param = err.get("param") if isinstance(err, dict) else None
    droppable = ("max_completion_tokens", "max_tokens", "reasoning_effort",
                 "temperature", "response_format")
    if param in droppable and param in payload:
        return param
    low = body.lower()
    for p in droppable:
        if p in low and p in payload and ("unsupported" in low or "unrecognized" in low
                                          or "not supported" in low or "unknown" in low
                                          or "invalid" in low):
            return p
    return None
