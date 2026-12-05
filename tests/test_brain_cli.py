"""First-run onboarding never dead-ends (`up` / `init` / `serve` / `daemon
start`), and the second-brain CLI verbs (today / capture / import / review).
Server start is mocked; one test runs a real uvicorn server to prove that
`lemory up` twice detects the running instance."""
from __future__ import annotations

import io
import socket
import sqlite3
import threading
import time
import zipfile

import pytest
from typer.testing import CliRunner

import lemory.interfaces.cli as cli
from lemory.config import load_config, tomllib
from lemory.engine import Engine

app = cli.app


@pytest.fixture(autouse=True)
def _clean_env(tmp_path, monkeypatch, fakes):
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "LEMORY_VAULT",
                "LEMORY_DATA_DIR", "LEMORY_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    dim, fake = fakes

    def make_engine(**kw):  # real config resolution, fake (offline) embedder
        cfg = load_config(**kw).model_copy(update={"gemini_api_key": "test",
                                                   "embed_dim": dim, "provider": "gemini"})
        return Engine(cfg, llm=fake())
    monkeypatch.setattr(cli, "create_engine", make_engine)
    monkeypatch.setattr(Engine, "embedder_state",
                        lambda self: {"state": "ready", "detail": None, "model": "fake"})


@pytest.fixture
def served(monkeypatch):
    calls = []
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    return calls


def run(*args, input=None):
    return CliRunner().invoke(app, list(args), input=input)


def _vault(tmp_path, name="vault", notes=True):
    v = tmp_path / name
    v.mkdir()
    if notes:
        (v / "전세.md").write_text("# 전세\n- [ ] 확정일자 받기\n보증금 3억\n", encoding="utf-8")
    return v


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ------------------------------------------------------------ onboarding

def test_no_vault_and_no_config(tmp_path, served):
    r = run("up")                                  # nothing typed (EOF)
    assert r.exit_code == 1 and "Traceback" not in r.output
    assert "볼트 경로를 받지 못했습니다" in r.output and "lemory up <볼트 경로>" in r.output
    for cmd in (["serve"], ["daemon", "start"], ["today"], ["status"]):
        r = run(*cmd)
        assert r.exit_code == 1, cmd
        assert "볼트가 설정되지 않았습니다" in r.output and "lemory up" in r.output
        assert r.exception is None or isinstance(r.exception, SystemExit)
    assert not served


def test_bare_up_offers_configured_vault_as_default(tmp_path, monkeypatch):
    v = _vault(tmp_path)
    (tmp_path / "cwd" / "lemory.toml").write_text(f'[lemory]\nvault = "{v.as_posix()}"\n',
                                                 encoding="utf-8")
    r = run("up", "--no-serve", "--no-index", input="\n")   # just press Enter
    assert r.exit_code == 0, r.output
    assert (v / "lemory.toml").exists()


def test_missing_vault_offers_to_create(tmp_path, served):
    target = tmp_path / "새 볼트"
    r = run("up", str(target), "--no-serve")          # EOF → declined
    assert r.exit_code == 1 and "--create" in r.output and not target.exists()
    r = run("up", str(target), "--no-serve", input="n\n")
    assert r.exit_code == 1 and not target.exists()
    r = run("up", str(target), "--no-serve", input="y\n")
    assert r.exit_code == 0, r.output
    assert target.is_dir() and "새 볼트 폴더를 만들었습니다" in r.output
    other = tmp_path / "deep" / "er"
    r = run("up", str(other), "--create", "--no-serve", "--no-index")
    assert r.exit_code == 0 and other.is_dir()
    f = tmp_path / "file.md"
    f.write_text("x", encoding="utf-8")
    r = run("up", str(f), "--no-serve")
    assert r.exit_code == 1 and "파일입니다" in r.output
    r = run("serve", "--vault", str(tmp_path / "없는곳"))
    assert r.exit_code == 1 and "볼트 폴더가 없습니다" in r.output
    assert not (tmp_path / "없는곳").exists()       # never silently created


def test_empty_vault_keyless_index(tmp_path, served):
    v = _vault(tmp_path, notes=False)
    r = run("up", str(v), "--no-serve")
    assert r.exit_code == 0, r.output
    assert "아직 노트가 없어요" in r.output
    assert "API 키 없이 시작합니다" in r.output
    assert "색인 완료" in r.output and "lemory serve --vault" in r.output


def test_path_with_spaces_and_korean(tmp_path, served):
    v = _vault(tmp_path, name="내 볼트 (2026)")
    r = run("up", str(v), "--no-serve")
    assert r.exit_code == 0, r.output
    cfg = tomllib.loads((v / "lemory.toml").read_text(encoding="utf-8"))
    assert cfg["lemory"]["vault"] == str(v)
    quoted = cli._q(v)
    assert quoted != str(v) and str(v) in quoted     # copy-paste safe
    assert f"--vault {quoted}" in r.output
    # and the server path works from that config
    port = _free_port()
    r = run("serve", "--vault", str(v), "--port", str(port))
    assert r.exit_code == 0, r.output
    (srv, kw), = served
    assert kw == {"host": "127.0.0.1", "port": port}
    assert r.output.strip().splitlines()[-1].startswith("🍋 콘솔 열기 → ")
    assert f"http://127.0.0.1:{port}/" in r.output.strip().splitlines()[-1]


def test_up_serves_with_background_index_and_url_last(tmp_path, served):
    v = _vault(tmp_path)
    port = _free_port()
    r = run("up", str(v), "--port", str(port))
    assert r.exit_code == 0, r.output
    assert "백그라운드에서 진행" in r.output and "색인 완료" not in r.output
    (srv, kw), = served
    assert kw["port"] == port
    last = r.output.strip().splitlines()[-1]
    assert f"http://127.0.0.1:{port}/" in last


def test_read_only_folder(tmp_path, monkeypatch, served):
    v = _vault(tmp_path)

    def denied(*a, **kw):
        raise PermissionError(13, "Permission denied")
    import tempfile
    monkeypatch.setattr(tempfile, "mkstemp", denied)
    r = run("up", str(v))
    assert r.exit_code == 1
    assert "쓸 수 없습니다" in r.output and "Permission denied" in r.output
    assert not (v / "lemory.toml").exists() and not served


def test_port_taken_by_stranger(tmp_path, served):
    v = _vault(tmp_path)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    try:
        r = run("up", str(v), "--port", str(port))
        assert r.exit_code == 1, r.output
        assert f"포트 {port}를 다른 프로그램이 쓰고 있습니다" in r.output
        assert "--port " in r.output and not served
        r = run("serve", "--vault", str(v), "--port", str(port))
        assert r.exit_code == 1 and "--port" in r.output
    finally:
        s.close()


def test_port_taken_by_other_lemory(tmp_path, monkeypatch, served):
    v = _vault(tmp_path)
    monkeypatch.setattr(cli, "_port_busy", lambda port, host="127.0.0.1": port == 8377)
    monkeypatch.setattr(cli, "_lemory_on", lambda port: {"pid": 4242, "version": "x",
                                                          "vault": str(tmp_path / "다른볼트")})
    r = run("up", str(v))
    assert r.exit_code == 1
    assert "다른 Lemory 서버" in r.output and "pid 4242" in r.output
    assert "--port 8378" in r.output


def test_up_twice_detects_running_server(tmp_path, served):
    """A REAL uvicorn server on the port; the second `up` must say 'already
    running' with the right URL, not crash on bind."""
    import uvicorn

    from lemory.interfaces.http import build_app

    v = _vault(tmp_path)
    r = run("up", str(v), "--no-serve")
    assert r.exit_code == 0, r.output
    eng = cli._engine(v)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(build_app(eng, watch=False), host="127.0.0.1",
                                           port=port, log_level="error"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        r = run("up", str(v), "--port", str(port))
        assert r.exit_code == 0, r.output
        assert "이미 실행 중입니다" in r.output
        assert f"http://127.0.0.1:{port}/" in r.output and not served
    finally:
        server.should_exit = True
        th.join(5)
        eng.close()


def test_embedding_model_unavailable(tmp_path, monkeypatch, served):
    v = _vault(tmp_path)
    monkeypatch.setattr(Engine, "embedder_state", lambda self: {
        "state": "unavailable", "detail": "모델을 내려받지 못했습니다", "model": "e5"})
    seen = {}
    real_index = Engine.index

    def spy(self, *a, **kw):
        seen.update(kw)
        return real_index(self, *a, **kw)
    monkeypatch.setattr(Engine, "index", spy)
    r = run("up", str(v), "--no-serve")
    assert r.exit_code == 0, r.output
    assert "키워드(BM25)" in r.output and "색인 완료" in r.output
    assert seen.get("embed_wait") == 0.0             # never blocks on a download


def test_cached_model_settles_to_ready_without_false_notice(tmp_path, monkeypatch, served):
    """A cached model reads 'downloading' for a moment after the load starts:
    `up` waits briefly, prints no download notice and indexes WITH vectors."""
    v = _vault(tmp_path)
    states = iter(["downloading", "downloading"])
    monkeypatch.setattr(Engine, "embedder_state", lambda self: {
        "state": next(states, "ready"), "detail": None, "model": "e5"})
    seen = {}
    real_index = Engine.index

    def spy(self, *a, **kw):
        seen.update(kw, called=True)
        return real_index(self, *a, **kw)
    monkeypatch.setattr(Engine, "index", spy)
    r = run("up", str(v), "--no-serve")
    assert r.exit_code == 0, r.output
    assert "검색 모델 준비 중" not in r.output and seen.get("called")
    assert "embed_wait" not in seen                  # normal wait: vectors now


def test_corrupt_index_db_is_quarantined_with_message(tmp_path, served):
    v = _vault(tmp_path)
    (v / ".lemory").mkdir()
    (v / ".lemory" / "lemory.db").write_bytes(b"this is not a sqlite database" * 100)
    r = run("up", str(v), "--no-serve")
    assert r.exit_code == 0, r.output
    assert "손상" in r.output and "lemory.corrupt" in r.output
    assert (v / ".lemory" / "lemory.corrupt").exists()
    assert "색인 완료" in r.output


def test_older_index_db_is_migrated_with_message(tmp_path, served):
    v = _vault(tmp_path)
    assert run("up", str(v), "--no-serve").exit_code == 0
    db = v / ".lemory" / "lemory.db"
    c = sqlite3.connect(db)
    c.execute("PRAGMA user_version=0")
    c.commit()
    c.close()
    r = run("up", str(v), "--no-serve")
    assert r.exit_code == 0, r.output
    assert "이전 버전 색인(v0)" in r.output


def test_init_alias_still_config_only(tmp_path):
    v = _vault(tmp_path)
    r = run("init", str(v))
    assert r.exit_code == 0 and (v / "lemory.toml").exists()
    r = run("init", str(tmp_path / "nope"))
    assert r.exit_code == 1 and "Traceback" not in r.output


def test_daemon_start_messages(tmp_path, monkeypatch):
    import lemory.daemon as dmn

    v = _vault(tmp_path)
    monkeypatch.setattr(cli, "_port_busy", lambda port, host="127.0.0.1": False)

    def boom(msg):
        def start(*a, **kw):
            raise RuntimeError(msg)
        return start
    monkeypatch.setattr(dmn, "start", boom(
        "port 8377 is already in use by another process (pid 99). Stop it or pick another port"))
    # port free again afterwards → a transient holder: retry, no blame on a launcher
    r = run("daemon", "start", "--vault", str(v))
    assert r.exit_code == 1 and "지금은 비었습니다" in r.output and "런처" not in r.output
    assert "다시 시도하세요: lemory daemon start --vault" in r.output
    assert "lemory serve --vault" in r.output
    # a real stranger still holds the port → pick another port
    monkeypatch.setattr(cli, "_ensure_port", lambda *a, **kw: None)
    monkeypatch.setattr(cli, "_port_busy", lambda port, host="127.0.0.1": port == 8377)
    r = run("daemon", "start", "--vault", str(v))
    assert r.exit_code == 1 and "pid 99" in r.output and "--port 8378" in r.output
    monkeypatch.setattr(cli, "_port_busy", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(dmn, "start", boom("already running (pid 7)"))
    r = run("daemon", "start", "--vault", str(v))
    assert r.exit_code == 0 and "이미 실행 중" in r.output and "http://127.0.0.1:8377/" in r.output
    monkeypatch.setattr(dmn, "start", boom(
        "server exited during startup (code 1).\nOSError: something broke"))
    r = run("daemon", "start", "--vault", str(v))
    assert r.exit_code == 1 and "시작하다 멈췄습니다" in r.output
    assert "something broke" in r.output and "lemory daemon logs" in r.output
    monkeypatch.setattr(dmn, "start", lambda *a, **kw: dmn.DaemonStatus(
        running=True, pid=5, port=8377, healthy=True))
    r = run("daemon", "start", "--vault", str(v))
    assert r.exit_code == 0 and "데몬 시작" in r.output
    lines = r.output.strip().splitlines()
    assert lines[-2].startswith("🍋 콘솔 열기 → http://127.0.0.1:8377/")
    assert "Ctrl+C" not in lines[-2] and "lemory daemon stop" in lines[-1]
    r = run("daemon", "jump", "--vault", str(v))
    assert r.exit_code == 1 and "알 수 없는 동작" in r.output


def test_piped_output_in_legacy_codepage_never_crashes(tmp_path):
    """The daemon runs `serve` with stdout → a log file; on Korean Windows
    that stream is cp949 and ✔/🍋 raised UnicodeEncodeError (found live)."""
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8",)}
    env["PYTHONIOENCODING"] = "cp949"
    r = subprocess.run([sys.executable, "-m", "lemory", "capture"], env=env,
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=120,
                       cwd=str(tmp_path))
    err = r.stderr.decode("utf-8", "replace")
    assert "UnicodeEncodeError" not in err and "Traceback" not in err, err[-500:]
    assert r.returncode == 1
    assert "✘ 기록할 내용이 없습니다" in r.stdout.decode("utf-8")


def test_quote_helper():
    assert cli._q("C:/plain/path") == "C:/plain/path"
    assert cli._q("C:/내 볼트") in ('"C:/내 볼트"', "'C:/내 볼트'")
    assert cli._console_url("0.0.0.0", 9000) == "http://127.0.0.1:9000/"
    assert cli._console_url("::1", 9000) == "http://[::1]:9000/"


# ---------------------------------------------------- second-brain verbs

KAKAO = """테스트방 님과 카카오톡 대화
저장한 날짜 : 2024년 3월 10일 오후 3:22

2024년 3월 5일 화요일
2024년 3월 5일 오후 2:14, 김가상 : 회의록 정리했어
2024년 3월 5일 오후 2:16, 이샘플 : 고마워
"""


def test_capture_today_review_import(tmp_path):
    v = _vault(tmp_path)
    vv = ["--vault", str(v)]
    r = run("capture", "전세 보증보험 알아보기", "--tag", "전세", *vv)
    assert r.exit_code == 0, r.output
    assert "받은함에 저장: 받은함/전세 보증보험 알아보기.md" in r.output
    assert "status: inbox" in (v / "받은함" / "전세 보증보험 알아보기.md").read_text(encoding="utf-8")
    r = run("capture", *vv)
    assert r.exit_code == 1 and "기록할 내용이 없습니다" in r.output
    r = run("capture", "--url", "ftp://x", *vv)
    assert r.exit_code == 1 and "http/https" in r.output

    r = run("today", *vv)
    assert r.exit_code == 0, r.output
    assert "받은함 1" in r.output and "확정일자 받기" in r.output
    r = run("today", "--open", *vv)
    assert r.exit_code == 0 and "일지 만들었습니다" in r.output
    r = run("today", "--open", *vv)
    assert "이미 있습니다" in r.output
    r = run("today", "--date", "어제", *vv)
    assert r.exit_code == 1 and "Traceback" not in r.output

    kfile = tmp_path / "카톡 내보내기.txt"
    kfile.write_bytes(KAKAO.encode("utf-16"))
    r = run("import", "kakao", str(kfile), "--me", "김가상", "--dry-run", *vv)
    assert r.exit_code == 0 and "미리보기" in r.output
    assert not (v / "가져옴").exists()
    r = run("import", "kakao", str(kfile), "--me", "김가상", *vv)
    assert r.exit_code == 0 and "새로 쓰거나 갱신한 노트 1개" in r.output
    note = v / "가져옴" / "카카오톡" / "테스트방" / "2024-03-05.md"
    assert "**나**: 회의록 정리했어" in note.read_text(encoding="utf-8")
    r = run("import", "kakao", str(kfile), *vv)
    assert r.exit_code == 0 and "변경 없음 1" in r.output
    r = run("import", "kakao", str(tmp_path / "없음.txt"), *vv)
    assert r.exit_code == 1 and "파일이 없습니다" in r.output

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Contents/section0.xml",
                    '<hs:sec xmlns:hs="s" xmlns:hp="p"><hp:p><hp:run><hp:t>한글 문서 본문'
                    '</hp:t></hp:run></hp:p></hs:sec>')
    hf = tmp_path / "보고서.hwpx"
    hf.write_bytes(buf.getvalue())
    r = run("import", "file", str(hf), *vv)
    assert r.exit_code == 0, r.output
    assert "받은함/보고서.md" in r.output and "원본 보관: 받은함/첨부/보고서.hwpx" in r.output
    bad = tmp_path / "a.pdf"
    bad.write_bytes(b"%PDF")
    r = run("import", "file", str(bad), *vv)
    assert r.exit_code == 1 and "지원하지 않는 파일 형식" in r.output

    r = run("review", "--track", "전세.md", *vv)
    assert r.exit_code == 0 and "복습에 추가" in r.output
    r = run("review", "--grade", "전세.md=good", *vv)
    assert r.exit_code == 0 and "다음 복습" in r.output
    r = run("review", "--grade", "전세.md=meh", *vv)
    assert r.exit_code == 1
    r = run("review", *vv)
    assert r.exit_code == 0 and "회상" in r.output
