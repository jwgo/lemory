"""`/api/system`: what this install is and which optional features work.
Every probe is defensive · a missing optional module is `false`, never an
error, and nothing here loads a model or touches the network."""

from __future__ import annotations

import platform
import sys

from .util import safe_folder


def _has(name: str) -> bool:
    from ..config import has_module

    return has_module(name)


def _version() -> str:
    try:
        from importlib.metadata import version

        return version("lemory")
    except Exception:
        return "unknown"


_SKIP_DIRS = {".obsidian", ".trash", ".git", ".lemory", "node_modules"}


def _vault_has_notes(vault) -> bool:
    import os

    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        if any(f.lower().endswith(".md") for f in files):
            return True
    return False


# answer providers in the owner's preferred order (Claude first) → the env
# var that turns each on. Only those the installed config can actually
# resolve are mentioned, so the hint never names a provider that isn't there.
_KEY_PROVIDERS = (("anthropic", "ANTHROPIC_API_KEY"), ("gemini", "GEMINI_API_KEY"),
                  ("openai", "OPENAI_API_KEY"))


def _key_env_vars(cfg) -> list[str]:
    """CORE's answer-provider registry (config.ANSWER_KEY_ENV_VARS, Claude
    first) when readable; else the providers this config can resolve."""
    try:
        from ..config import ANSWER_KEY_ENV_VARS

        if ANSWER_KEY_ENV_VARS:
            return list(ANSWER_KEY_ENV_VARS)
    except Exception:
        pass
    keys = [env for name, env in _KEY_PROVIDERS
            if callable(getattr(cfg, f"resolved_{name}_key", None))]
    return keys or [env for _n, env in _KEY_PROVIDERS]


def llm_hint(cfg) -> str:
    """Two short Korean sentences: the exact next step to turn answers on.
    Keys are read from the environment or the machine env file (the console
    has no key field · /api/config does not take secrets), so the hint names
    the variable and the file. The keyless path is what truly works on this
    OS: llama-cpp-python has no Windows wheels on PyPI (needs a C++
    compiler), so Windows is pointed at Ollama/LM Studio via openai_base_url."""
    keys = _key_env_vars(cfg)
    first, rest = keys[0], keys[1:]
    others = f"(또는 {'·'.join(rest)})" if rest else ""
    env_file = r"%USERPROFILE%\.lemory\env" if sys.platform == "win32" else "~/.lemory/env"
    s1 = f"답변을 켜려면 {first}{others}를 환경 변수나 {env_file}에 넣고 서버를 다시 시작하세요."
    if hasattr(cfg, "openai_base_url"):
        if sys.platform == "win32":
            s2 = ("키 없이 쓰려면 Ollama나 LM Studio를 켜고 설정의 '모델 › 답변 연결'에 주소를 "
                  "넣으세요(lemory.toml의 openai_base_url). 재시작은 필요 없어요.")
        else:
            s2 = ("키 없이 쓰려면 Ollama·LM Studio를 설정의 '모델 › 답변 연결'에서 연결하거나 "
                  "pip install 'lemory[llama]'로 온디바이스 모델을 설치하세요.")
    else:
        s2 = "검색·기록·가져오기는 지금도 됩니다."
    return f"{s1} {s2}"


def onboarding(engine, llm: bool) -> dict:
    """First-run facts for the console's guided setup. Never raises."""
    from .progress import tracker

    cfg = engine.cfg
    try:
        vault = cfg.resolved_vault()
        vault_ok = vault.is_dir()
    except Exception:
        vault, vault_ok = None, False
    vault_empty = True
    if vault_ok:
        try:
            vault_empty = not _vault_has_notes(vault)
        except OSError:
            vault_empty = True
    try:
        indexed_once = not tracker(engine).snapshot(engine)["first_run"]
    except Exception:
        indexed_once = False
    emb, detail = "unknown", None
    fn = getattr(engine, "embedder_state", None)
    if callable(fn):
        try:
            st = fn() or {}
            emb = str(st.get("state") or "unknown")
            detail = st.get("detail") or None
        except Exception as e:
            emb, detail = "unknown", f"임베딩 상태 확인 실패: {type(e).__name__}"
    else:
        try:
            if getattr(engine, "keyless", False):
                emb, detail = "unavailable", "임베딩 모델이 없어 키워드 검색으로 동작합니다"
        except Exception:
            pass
    hint = None if llm else llm_hint(cfg)
    return {"vault_ok": vault_ok, "vault_empty": vault_empty,
            "indexed_once": indexed_once, "embeddings": emb,
            "embeddings_detail": detail,
            "llm": "ready" if llm else "none", "llm_hint": hint}


def system_info(engine) -> dict:
    cfg = engine.cfg
    try:
        vault = cfg.resolved_vault()
        # a DISPLAY path: OS-native like every other path the settings
        # screen shows (vault-relative note paths stay POSIX everywhere)
        vault_s, vault_name = str(vault), vault.name
    except RuntimeError:
        vault_s, vault_name = None, None
    try:
        provider = cfg.resolved_provider()
    except Exception:
        provider = None
    try:
        embed_model = cfg.active_embed_model() if provider else None
        embed_dim = int(cfg.active_embed_dim()) if provider else None
    except Exception:
        embed_model, embed_dim = None, None
    try:
        llm_model = cfg.active_llm_model() if provider else None
    except Exception:
        llm_model = None
    if llm_model and (llm_model.startswith("none") or "search-only" in llm_model):
        llm_model = None
    status = None
    fn = getattr(engine, "llm_status", None)
    if callable(fn):
        try:
            status = fn()
        except Exception:
            status = None
    if isinstance(status, dict):
        # CORE's truth: who answers (anthropic|gemini|openai|local|none)
        llm = bool(status.get("available"))
        llm_model = status.get("model") if llm else None
    else:
        llm = False
        if provider in ("gemini", "openai"):
            llm = True
        elif provider == "local":
            llm = bool(cfg.resolved_gemini_key() or cfg.resolved_openai_key()
                       or _has("llama_cpp"))
        elif _has("llama_cpp"):
            llm = True
    if not llm:
        llm_model = None
    return {
        "version": _version(),
        "python": platform.python_version(),
        "platform": sys.platform,
        "vault": vault_s, "vault_name": vault_name,
        "provider": provider, "llm_model": llm_model,
        "llm_provider": (status or {}).get("provider") if llm else None,
        "embed_model": embed_model, "embed_dim": embed_dim,
        "features": {
            "llm": llm,
            "kiwi": _has("kiwipiepy"),
            # the ONNX cross-encoder runs on fastembed alone; llama.cpp is optional
            "reranker": bool(getattr(cfg, "reranker", False))
                        and (_has("llama_cpp") or _has("fastembed")),
            "stt": _has("faster_whisper"),
            "tts": _has("supertonic"),
            "hwp": _has("olefile"),
            "mcp_http": _has("mcp"),
        },
        "onboarding": onboarding(engine, llm),
        "answer": _answer_settings(engine),
        "folders": {
            "daily": safe_folder(getattr(cfg, "daily_folder", "일지") or "") or "일지",
            "daily_format": getattr(cfg, "daily_format", "%Y-%m-%d") or "%Y-%m-%d",
            # today's daily note, resolved exactly as /api/today/open writes it
            "daily_today": _daily_today(engine),
            "inbox": safe_folder(getattr(cfg, "inbox_folder", "받은함") or "") or "받은함",
            "memories": "memories",
        },
    }


def _answer_settings(engine) -> dict:
    """Effective answer-context budget (additive block): what ask() will
    read for an ordinary question with the current answer model, plus the
    raw settings (0 = auto). Never raises."""
    cfg = engine.cfg
    out = {"ask_k": int(getattr(cfg, "ask_k", 0) or 0),
           "ask_context_chars": int(getattr(cfg, "ask_context_chars", 0) or 0),
           "entity_cards": bool(getattr(cfg, "entity_cards", False)),
           "entity_cards_cloud": bool(getattr(cfg, "entity_cards_cloud", False)),
           "deep_rounds": int(getattr(cfg, "deep_rounds", 3) or 0)}
    fn = getattr(engine, "ask_budget", None)
    if callable(fn):
        try:
            b = fn("")
            out.update({"k": b["k"], "context_chars": b["context_chars"],
                        "cloud": b["cloud"]})
        except Exception:
            pass
    return out


def _daily_today(engine) -> str | None:
    try:
        from .today import daily_rel, parse_day

        return daily_rel(engine, parse_day(None, engine))
    except Exception:
        return None
