"""Regressions from a clean-wheel first-run rehearsal (Windows, cp949,
offline, no API key): every failure must end in a message, never a
traceback, and guidance text must reach the user intact."""
from __future__ import annotations

import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

import lemory.interfaces.cli as cli
from lemory.config import load_config, tomllib
from lemory.engine import Engine

ROOT = Path(__file__).resolve().parents[1]


def _cp949_env() -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "PYTHONLEGACYWINDOWSSTDIO")}
    env["PYTHONIOENCODING"] = "cp949"  # a Korean Windows locale, piped
    return env


@pytest.mark.parametrize("argv", [
    ["-m", "lemory", "--help"],
    ["-c", "from lemory.interfaces.cli import main; main()", "--help"],
    ["-m", "lemory", "--no-such-option"],
])
def test_top_level_help_survives_a_cp949_pipe(argv):
    """`lemory --help | more` (or `> help.txt`) on a cp949 Windows console
    crashed with UnicodeEncodeError on the 🍋 in the command list: the eager
    group --help printed before the callback that fixes the encoding ran."""
    r = subprocess.run([sys.executable, *argv], env=_cp949_env(), cwd=ROOT,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    out = r.stdout.decode("utf-8", "replace")
    assert "Traceback" not in out and "UnicodeEncodeError" not in out, out[-2000:]
    if "--help" in argv:
        assert r.returncode == 0 and "up" in out
    else:
        assert r.returncode == 2  # a usage error, reported by click


def test_console_script_uses_the_encoding_safe_entry_point():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["lemory"] == "lemory.interfaces.cli:main"


# ------------------------------------------------------------------ CLI runs
class _KeylessLLM:
    """The fake offline embedder, but no answer model (a keyless install
    without lemory[llama]): generate raises the real Korean guidance."""

    def __init__(self, base):
        self._base = base

    def __getattr__(self, name):
        return getattr(self._base, name)

    def generate(self, prompt, system=None, **kw):
        from lemory.providers.local import _local_generate

        return _local_generate(prompt, system)


class _MarkupLLM:
    def __init__(self, base):
        self._base = base

    def __getattr__(self, name):
        return getattr(self._base, name)

    def generate(self, prompt, system=None, **kw):
        return "템플릿은 [INST] 질문 [/INST] 형식입니다 [bold]진짜[/bold] [1]"


@pytest.fixture
def cli_env(tmp_path, monkeypatch, fakes):
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "LEMORY_VAULT",
                "LEMORY_DATA_DIR", "LEMORY_PROVIDER", "LEMORY_DEBUG"):
        monkeypatch.delenv(var, raising=False)
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    dim, fake = fakes
    state = {"wrap": None}

    def make_engine(**kw):
        cfg = load_config(**kw).model_copy(update={"gemini_api_key": "test",
                                                   "embed_dim": dim, "provider": "gemini"})
        llm = fake()
        return Engine(cfg, llm=state["wrap"](llm) if state["wrap"] else llm)

    monkeypatch.setattr(cli, "create_engine", make_engine)
    monkeypatch.setattr(Engine, "embedder_state",
                        lambda self: {"state": "ready", "detail": None, "model": "fake"})
    v = tmp_path / "[내] 볼트"
    v.mkdir()
    (v / "[draft] 프롬프트 메모.md").write_text(
        "# [bold]프롬프트[/bold] 템플릿\n라마 템플릿은 [INST] 질문 [/INST] 형식이다. "
        "닫는 태그 [/red] 도 있다.\n", encoding="utf-8")
    (v / "평범한 노트.md").write_text("프롬프트 템플릿 정리.\n", encoding="utf-8")
    return v, state


def run(*args):
    return CliRunner().invoke(cli.app, [str(a) for a in args])


def test_keyless_ask_keeps_the_install_hint_and_survives_markup_like_notes(cli_env):
    """The keyless guidance said `pip install "lemory"` (Rich ate `[llama]`),
    and a note containing `[/INST]` crashed the fallback list with
    MarkupError."""
    v, state = cli_env
    state["wrap"] = _KeylessLLM
    assert run("index", "--vault", v).exit_code == 0
    r = run("ask", "프롬프트 템플릿은?", "--vault", v)
    assert not isinstance(r.exception, Exception) or isinstance(r.exception, SystemExit), r.output
    assert r.exit_code == 1
    assert 'lemory[llama]' in r.output
    assert "[/INST]" in r.output and "[draft] 프롬프트 메모" in r.output


def test_ask_prints_the_answer_verbatim(cli_env):
    v, state = cli_env
    state["wrap"] = _MarkupLLM
    run("index", "--vault", v)
    r = run("ask", "프롬프트 템플릿은?", "--vault", v)
    assert r.exit_code == 0, r.output
    assert "[INST] 질문 [/INST]" in r.output and "[bold]진짜[/bold]" in r.output


def test_index_progress_and_recent_show_bracketed_names(cli_env):
    v, _ = cli_env
    r = run("index", "--vault", v)
    assert r.exit_code == 0, r.output
    assert "[draft] 프롬프트 메모.md" in r.output
    r = run("recent", "--vault", v)
    assert r.exit_code == 0 and "[draft] 프롬프트 메모.md" in r.output


class _FakeClient:
    def embed(self, texts, task_type=None):
        import numpy as np

        return np.zeros((len(texts), 384), dtype="float32")

    def generate(self, *a, **kw):
        raise RuntimeError("no generator")

    def close(self):
        pass


def test_doctor_on_a_missing_vault_creates_nothing(cli_env, tmp_path, monkeypatch):
    """`lemory doctor --vault <typo>` silently created the folder (and its
    .lemory/), after which `serve` happily served an empty vault."""
    import lemory.providers as providers

    monkeypatch.setattr(providers, "create_client", lambda cfg: _FakeClient())
    missing = tmp_path / "오타 볼트"
    r = run("doctor", "--vault", missing)
    assert r.exit_code == 1
    assert not missing.exists()
    assert "폴더가 없습니다" in r.output


def test_doctor_shows_a_bracketed_vault_path_intact(cli_env, monkeypatch):
    import lemory.providers as providers

    monkeypatch.setattr(providers, "create_client", lambda cfg: _FakeClient())
    v, _ = cli_env
    r = run("doctor", "--vault", v)
    assert str(v) in r.output.replace("\n", ""), r.output


def test_doctor_is_one_command_and_never_calls_the_answer_model(cli_env, monkeypatch):
    """Two `doctor` commands were registered and the fuller one was never
    reached; the live one pinged the answer model (a billed call)."""
    import typer.main

    import lemory.providers as providers

    class _NoGenerate(_FakeClient):
        def generate(self, *a, **kw):
            raise AssertionError("doctor must not call the answer model")

    monkeypatch.setattr(providers, "create_client", lambda cfg: _NoGenerate())
    names = [c.name or c.callback.__name__ for c in cli.app.registered_commands]
    assert names.count("doctor") + names.count("doctor_cmd") == 1
    v, _ = cli_env
    assert run("index", "--vault", v).exit_code == 0
    r = run("doctor", "--vault", v)
    assert r.exit_code == 0, r.output
    assert "search:" in r.output and "답변 모델" in r.output
    assert typer.main.get_command(cli.app).commands["doctor"]


def test_malformed_config_is_a_message_for_doctor_and_restore(cli_env, tmp_path, monkeypatch):
    v, _ = cli_env
    (v / "lemory.toml").write_text('[lemory\nvault = "x\n', encoding="utf-8")
    monkeypatch.chdir(v)
    for args in (["doctor"], ["restore", tmp_path / "x.tar.gz"]):
        r = run(*args)
        assert r.exit_code == 1, (args, r.output)
        assert isinstance(r.exception, SystemExit), (args, r.exception)
        assert "lemory.toml" in r.output


def test_restore_never_creates_a_missing_vault_and_rejects_non_archives(cli_env, tmp_path):
    missing = tmp_path / "없는 볼트"
    bogus = tmp_path / "backup.tar.gz"
    bogus.write_bytes(b"not a tarball")
    r = run("restore", bogus, "--vault", missing)
    assert r.exit_code == 1 and not missing.exists()
    v, _ = cli_env
    r = run("restore", bogus, "--vault", v, "--force")
    assert r.exit_code == 1 and isinstance(r.exception, SystemExit)
    assert "백업 파일을 열 수 없습니다" in r.output


# ----------------------------------------------------------- last resort
def _boom(exc):
    def app():
        raise exc
    return app


@pytest.mark.parametrize("exc, expect", [
    (sqlite3.OperationalError("database is locked"), "다른 Lemory 프로세스"),
    (sqlite3.OperationalError("attempt to write a readonly database"), "쓸 수 없습니다"),
    (PermissionError(13, "Permission denied"), "쓸 수 없습니다"),
    (ValueError("something unforeseen"), "LEMORY_DEBUG=1"),
])
def test_main_turns_an_unhandled_error_into_a_message(exc, expect, monkeypatch, capsys):
    """A DB held by a running server made search/index/ask/capture end in
    a Rich traceback (OperationalError: database is locked) after the busy
    timeout; the entry point now reports what happened and what to do."""
    monkeypatch.delenv("LEMORY_DEBUG", raising=False)
    monkeypatch.setattr(cli, "app", _boom(exc))
    with pytest.raises(SystemExit) as ei:
        cli.main()
    assert ei.value.code == 1
    out = capsys.readouterr()
    text = out.out + out.err
    assert expect in text and "Traceback" not in text


def test_lemory_debug_keeps_the_traceback(monkeypatch):
    monkeypatch.setenv("LEMORY_DEBUG", "1")
    monkeypatch.setattr(cli, "app", _boom(ValueError("x")))
    with pytest.raises(ValueError):
        cli.main()


def test_vector_backfill_failure_logs_one_line_not_a_traceback(engine, monkeypatch, caplog):
    """The model-ready back-fill runs on a daemon thread of every CLI
    command; with the DB locked by a server it dumped a full traceback
    under the command's own clean error message."""
    class Gated:
        def __init__(self, base):
            self._base = base

        def __getattr__(self, name):
            return getattr(self._base, name)

        def load_embedder(self):
            return None

    engine._llm = Gated(engine._llm)
    monkeypatch.setattr(engine.store, "unembedded_chunk_count", lambda: 3)

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(engine, "index", locked)
    with caplog.at_level(logging.WARNING, logger="lemory.engine"):
        engine._embedder_loader()
    recs = [r for r in caplog.records if "back-fill" in r.getMessage()]
    assert recs and all(r.exc_info is None for r in recs if r.levelno >= logging.WARNING)
    assert "database is locked" in recs[0].getMessage()


# ------------------------------------------------------- Anthropic key on first run
def test_up_recognises_an_anthropic_key(cli_env, monkeypatch):
    """Claude is the default cloud answer model, yet with only an Anthropic
    key `lemory up` announced a keyless start: it looked at Gemini / OpenAI
    keys only."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", cli.ANTHROPIC_KEY_PREFIX + "test")
    v, _ = cli_env
    r = run("up", v, "--no-serve", "--no-index")
    assert r.exit_code == 0, r.output
    out = r.output.replace("\n", "")
    assert "Claude 답변" in out and "API 키 없이" not in out, r.output


def test_up_without_any_key_still_says_so(cli_env):
    v, _ = cli_env
    r = run("up", v, "--no-serve", "--no-index")
    assert r.exit_code == 0, r.output
    out = r.output.replace("\n", "")
    assert "API 키 없이" in out and "Claude 답변" not in out, r.output


def test_up_key_option_stores_an_anthropic_key_under_its_own_name(cli_env):
    import lemory.config as config_mod

    v, _ = cli_env
    key = cli.ANTHROPIC_KEY_PREFIX + "abc"
    r = run("up", v, "--no-serve", "--no-index", "--key", key)
    assert r.exit_code == 0, r.output
    saved = config_mod.GLOBAL_ENV_FILE.read_text(encoding="utf-8")
    assert f"ANTHROPIC_API_KEY={key}" in saved and "GEMINI_API_KEY" not in saved
    assert "Anthropic 키 저장" in r.output and "Claude 답변" in r.output.replace("\n", "")
