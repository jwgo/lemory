"""Lemory CLI: `lemory up | index | watch | search | ask | serve | status`."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from ..engine import create_engine

app = typer.Typer(
    help="Lemory · AI 에이전트의 컨텍스트 데이터베이스, 진짜 파일로 (the context database for AI agents, on real files).",
    invoke_without_command=True)
console = Console()
# typer >= 0.2x vendors click: its prompt raises typer.Abort, older ones
# click's Abort · catch both so a closed stdin never prints a bare 'Aborted.'
try:
    import click as _click

    _ABORT: tuple = (typer.Abort, _click.exceptions.Abort)
except ImportError:  # pragma: no cover
    _ABORT = (typer.Abort,)

# Output language for user-facing labels. Korean-first by default; set
# LEMORY_LANG=en for English chrome (used by English docs/screenshots and by
# English-speaking users). Only the small set of labels below is localized —
# note content is always shown verbatim.
_EN = os.environ.get("LEMORY_LANG", "").lower().startswith("en")


def _esc(text) -> str:
    """rich.markup.escape() that also keeps Windows paths intact: Rich drops
    the backslash before ANY '[' while rendering, but escape() only guards
    tag-like brackets, so C:\\vault\\[회사] 노트 printed as C:\\vault[회사] 노트."""
    return escape(_BS_BEFORE_PLAIN_BRACKET.sub(r"\\\\", str(text)))


# a backslash followed by a bracket that is NOT tag-like (escape() leaves
# those alone): doubled, so the render step's "\\[" -> "[" leaves one
_BS_BEFORE_PLAIN_BRACKET = re.compile(r"\\(?=\[(?![a-z#/@][^[]*?\]))")


def _t(ko: str, en: str) -> str:
    return en if _EN else ko


def _utf8_stdio() -> None:
    """Piped/redirected output (the daemon's log file, `> out.txt`, CI) uses
    the locale codec on Windows (cp949), which cannot encode ✔/🍋/— and made
    every command crash with UnicodeEncodeError before printing a word. A
    real console is fine (UTF-16 console API); only re-encode non-TTY
    streams, as UTF-8, never failing on a character."""
    import sys

    for s in (sys.stdout, sys.stderr):
        enc = str(getattr(s, "encoding", "") or "").lower().replace("-", "").replace("_", "")
        if enc == "utf8":
            continue
        try:
            if s.isatty():
                continue
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


# an Anthropic API key starts with this; `lemory up --key` uses it to tell the two apart
ANTHROPIC_KEY_PREFIX = "sk-ant-"


def main() -> None:
    """Console-script entry point (`lemory`, `python -m lemory`). Fixes the
    output encoding BEFORE click parses anything: the eager top-level
    `--help`, usage errors and completion output are printed before any
    callback runs, so on a piped cp949 stdout `lemory --help` crashed on the
    🍋 in the command list."""
    _utf8_stdio()
    try:
        app()
    except Exception as e:  # last resort: a first run must never end in a traceback
        if os.environ.get("LEMORY_DEBUG"):
            raise
        _report_crash(e)
        raise SystemExit(1)


def _report_crash(e: BaseException) -> None:
    """One Korean 'what happened → what next' block for an error no command
    handled itself (the full traceback stays available via LEMORY_DEBUG=1)."""
    import sqlite3

    msg = str(e).strip()
    low = msg.lower()
    if isinstance(e, sqlite3.OperationalError) and ("locked" in low or "busy" in low):
        problem = "색인 DB를 다른 Lemory 프로세스가 쓰고 있어 기다리다 멈췄습니다."
        step = ("잠시 뒤 다시 실행하거나, 실행 중인 Lemory(서버·데몬·다른 터미널)를 끈 뒤 "
                "다시 실행하세요 (lemory daemon stop)")
    elif isinstance(e, PermissionError) or (
            isinstance(e, sqlite3.OperationalError)
            and ("readonly" in low or "unable to open" in low or "disk i/o" in low)):
        problem = f"파일에 쓸 수 없습니다 (권한/읽기 전용/잠김): {msg}"
        step = "볼트 폴더 쓰기 권한을 확인하거나 LEMORY_DATA_DIR 로 색인 위치를 바꾸세요"
    elif isinstance(e, sqlite3.DatabaseError):
        problem = f"색인 DB 오류: {msg}"
        step = "lemory doctor 로 점검하세요 · 색인은 노트에서 언제든 다시 만들 수 있습니다 (lemory index --full)"
    else:
        problem = f"예상하지 못한 오류로 멈췄습니다: {type(e).__name__}: {msg}"
        step = "lemory doctor 로 점검하세요 · 버그 신고에는 LEMORY_DEBUG=1 을 붙여 다시 실행한 출력을 첨부해 주세요"
    try:
        console.print(f"[red]✘[/red] {_esc(problem)}", soft_wrap=True)
        console.print(f"  [bold]다음 단계[/bold] → {_esc(step)}", soft_wrap=True)
    except Exception:  # the console itself is broken: plain stderr, never raise
        import sys

        print(f"lemory: {problem}\n  -> {step}", file=sys.stderr)


@app.callback(invoke_without_command=True)
def _welcome(ctx: typer.Context):
    """Bare `lemory` shows a short 'do this next' quickstart instead of the
    full command dump, so a first run is never a guessing game."""
    _utf8_stdio()
    if ctx.invoked_subcommand is not None:
        return
    console.print("[bold]🍋 Lemory[/bold] · AI 에이전트의 컨텍스트 데이터베이스\n")
    if (Path.cwd() / "lemory.toml").exists():
        console.print(
            "설정이 있습니다. 바로 쓰세요:\n"
            "  [bold]lemory serve[/bold]           웹 UI + Obsidian/Claude 백엔드 → http://127.0.0.1:8377\n"
            "  [bold]lemory ask \"질문\"[/bold]        터미널에서 바로 질문\n"
            "  [bold]lemory doctor[/bold]           상태 점검\n")
    else:
        console.print(
            "처음이세요? [bold]이 한 줄이면 설정·색인·서버까지 전부[/bold] 됩니다:\n\n"
            "  [bold cyan]lemory up[/bold cyan]              [dim]# 볼트를 물어봅니다[/dim]\n"
            "  [bold cyan]lemory up ~/내볼트경로[/bold cyan]   [dim]# 질문 없이 바로[/dim]\n\n"
            "  [dim]키 없이 온디바이스로 검색·답변까지 됩니다 (Gemma 4). Gemini를 쓰려면"
            " [bold]lemory up ~/볼트 --key <KEY>[/bold].[/dim]\n")
    console.print("[dim]전체 명령: [bold]lemory --help[/bold][/dim]")

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


def _fail(problem: str, next_step: str = "", code: int = 1):
    """End a command with a Korean 'what happened → what to do next' message
    instead of a traceback (first-run onboarding must never dead-end)."""
    console.print(f"[red]✘[/red] {_esc(problem)}", soft_wrap=True)
    if next_step:
        console.print(f"  [bold]다음 단계[/bold] → {_esc(next_step)}", soft_wrap=True)
    raise typer.Exit(code)


def _q(p) -> str:
    """A path quoted for copy-pasting into this OS's shell."""
    import re

    s = str(p)
    if os.name == "nt":
        return f'"{s}"' if re.search(r"[\s&()\[\]{}^=;!'+,`~$#@%]", s) else s
    import shlex

    return shlex.quote(s)


def _console_url(host: str, port: int) -> str:
    h = "127.0.0.1" if host in ("", "0.0.0.0", "::", "localhost") else host
    if ":" in h:
        h = f"[{h}]"
    return f"http://{h}:{port}/"


def _print_console_url(host: str, port: int, foreground: bool = True) -> None:
    url = _console_url(host, port)
    tail = "   [dim](끄려면 Ctrl+C)[/dim]" if foreground else ""
    console.print(f"\n[bold]🍋 콘솔 열기 →[/bold] [link={url}]{url}[/link]{tail}",
                  soft_wrap=True)


def _db_path(cfg) -> Path:
    if cfg.data_dir is not None:
        return cfg.data_dir.expanduser().resolve() / "lemory.db"
    return cfg.vault.expanduser().resolve() / ".lemory" / "lemory.db"


def _db_version(db: Path) -> Optional[int]:
    """user_version of an existing index DB; -1 = unreadable (corrupt);
    None = no DB yet (or busy · can't tell)."""
    import sqlite3

    try:
        if not db.is_file() or db.stat().st_size == 0:
            return None
    except OSError:
        return None
    try:
        c = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1.0)
        try:
            return int(c.execute("PRAGMA user_version").fetchone()[0])
        finally:
            c.close()
    except sqlite3.OperationalError:
        return None
    except sqlite3.DatabaseError:
        return -1


def _db_notices(eng, db: Path, before: Optional[int]) -> None:
    if before == -1:
        if db.with_suffix(".corrupt").exists():
            console.print("[yellow]![/yellow] 색인 DB가 손상돼 있어 옆으로 치워 두고"
                          f"({_esc(db.with_suffix('.corrupt').name)}) 새로 만들었습니다 · "
                          "노트 파일은 그대로이고 색인만 다시 합니다.")
        return
    if before is None:
        return
    try:
        after = int(eng.store.schema_version())
    except Exception:
        return
    if before < after:
        console.print(f"[green]✔[/green] 이전 버전 색인(v{before})을 새 형식(v{after})으로 "
                      "올렸습니다 · 노트 파일은 그대로입니다.")


def _engine(vault: Optional[Path], notices: bool = False):
    """Open the engine, or end with a Korean next step: no vault configured,
    a vault path that doesn't exist (never silently created here), an index
    DB that can't be opened or is held by another process."""
    import sqlite3

    from ..config import load_config

    try:
        cfg = load_config(vault=vault)
    except Exception as e:
        _fail(f"설정(lemory.toml)을 읽지 못했습니다: {e}",
              "lemory.toml 문법을 확인하거나 지우고 lemory up <볼트 경로> 로 다시 만드세요")
    if cfg.vault is None:
        _fail("볼트가 설정되지 않았습니다.",
              "처음이면 lemory up <볼트 경로>  ·  이미 설정했다면 --vault <경로>를 붙이거나 "
              "볼트 폴더 안에서 실행하세요")
    vp = cfg.vault.expanduser()
    if not vp.is_dir():
        _fail(f"볼트 폴더가 없습니다: {vp}",
              f"경로를 확인하세요 · 새 볼트로 시작하려면 lemory up {_q(vp)} --create")
    db = _db_path(cfg)
    before = _db_version(db) if notices else None
    try:
        eng = create_engine(vault=vault)
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower():
            _fail("색인 DB를 다른 Lemory 프로세스가 쓰고 있습니다.",
                  "이미 실행 중인 Lemory를 그대로 쓰거나, 끈 뒤 다시 실행하세요 "
                  "(lemory daemon stop)")
        _fail(f"색인 DB를 열 수 없습니다: {db} ({e})",
              "폴더 쓰기 권한을 확인하거나 LEMORY_DATA_DIR 로 다른 위치를 지정하세요")
    except (OSError, sqlite3.Error) as e:
        _fail(f"색인 DB를 열 수 없습니다: {db} ({e})",
              "폴더 쓰기 권한을 확인하거나 LEMORY_DATA_DIR 로 다른 위치를 지정하세요")
    if notices:
        _db_notices(eng, db, before)
    return eng


def _write_problem(folder: Path) -> Optional[str]:
    """None when we can create files in `folder`, else the OS reason."""
    import tempfile

    try:
        fd, name = tempfile.mkstemp(prefix=".lemory-write-test-", dir=folder)
        os.close(fd)
        os.unlink(name)
        return None
    except OSError as e:
        return e.strerror or str(e)


def _count_notes(v: Path) -> int:
    n = 0
    try:
        for root, dirs, files in os.walk(v):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
            n += sum(1 for f in files if f.lower().endswith(".md"))
    except OSError:
        pass
    return n


def _port_busy(port: int, host: str = "127.0.0.1") -> bool:
    import socket

    probe = "127.0.0.1" if host in ("", "0.0.0.0", "localhost") else host
    try:
        with socket.create_connection((probe, port), timeout=0.5):
            return True
    except OSError:
        pass
    fam = socket.AF_INET6 if ":" in probe else socket.AF_INET
    s = socket.socket(fam, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind((probe, port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def _lemory_on(port: int) -> Optional[dict]:
    """{"pid", "version", "vault"} when a Lemory server answers on the port."""
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=1.5) as r:
            h = json.loads(r.read().decode("utf-8", "replace"))
        if not isinstance(h, dict) or "pid" not in h:
            return None
    except Exception:
        return None
    info = {"pid": h.get("pid"), "version": h.get("version"), "vault": None}
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/system", timeout=2.0) as r:
            info["vault"] = json.loads(r.read().decode("utf-8", "replace")).get("vault")
    except Exception:
        pass
    return info


def _free_port(start: int) -> int:
    for p in range(start + 1, start + 50):
        if not _port_busy(p):
            return p
    return start + 1


def _same_path(a, b) -> bool:
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return False


def _ensure_port(port: int, vault: Path, again: str, host: str = "127.0.0.1") -> None:
    """Port free → return. Lemory for this vault already there → say so,
    print its URL and exit 0 (running `lemory up` twice is fine). Anything
    else → a Korean message with a concrete free --port."""
    if not _port_busy(port, host):
        return
    info = _lemory_on(port)
    alt = _free_port(port)
    if info:
        if info.get("vault") and _same_path(info["vault"], vault):
            console.print(f"[green]✔ 이미 실행 중입니다[/green] · 프로세스 {info.get('pid')}이(가) "
                          "이 볼트를 서비스하고 있어요 (새로 띄우지 않습니다)", soft_wrap=True)
            _print_console_url("127.0.0.1", port, foreground=False)
            raise typer.Exit(0)
        other = f" · 볼트 {info['vault']}" if info.get("vault") else ""
        _fail(f"포트 {port}를 다른 Lemory 서버가 쓰고 있습니다 (pid {info.get('pid')}{other}).",
              f"{again} --port {alt}")
    _fail(f"포트 {port}를 다른 프로그램이 쓰고 있습니다.",
          f"{again} --port {alt}   (또는 그 프로그램을 끄고 다시)")


def _embed_state(eng) -> dict:
    fn = getattr(eng, "embedder_state", None)
    if not callable(fn):
        return {"state": "unknown", "detail": None}
    try:
        return fn() or {"state": "unknown", "detail": None}
    except Exception as e:
        return {"state": "unknown", "detail": type(e).__name__}


def _settle_embed(eng, seconds: float) -> dict:
    """embedder_state() reads 'downloading' right after the background load
    starts even when the model is cached on disk (it loads in ~1-3 s). Poll
    briefly so the notice and the index wait reflect what is really going on."""
    st = _embed_state(eng)
    if st.get("state") != "downloading" or seconds <= 0:
        return st
    deadline = time.time() + seconds
    with console.status("검색 모델 준비 확인 중..."):
        while time.time() < deadline:
            time.sleep(0.25)
            st = _embed_state(eng)
            if st.get("state") != "downloading":
                break
    return st


def _embed_notice(st: dict) -> None:
    s, d = st.get("state"), st.get("detail")
    if s == "downloading":
        console.print("[yellow]…[/yellow] 검색 모델 준비 중 · 기다리지 않고 키워드 검색으로 "
                      "먼저 시작합니다 (준비되면 의미 검색이 자동으로 켜져요)"
                      + (f" [dim]{_esc(str(d))}[/dim]" if d else ""))
    elif s in ("unavailable", "disabled"):
        console.print("[yellow]![/yellow] 임베딩 모델을 쓸 수 없어 키워드(BM25)+링크 검색으로 "
                      "동작합니다 · 검색·기록·가져오기는 그대로 됩니다"
                      + (f" [dim]({_esc(str(d))})[/dim]" if d else ""))


@app.command(hidden=True)
def init(vault: Path = typer.Argument(..., help="Obsidian 볼트 경로")):
    """(deprecated) `lemory init`은 `lemory up`으로 통합됐습니다."""
    console.print("[yellow]ℹ[/yellow]  `lemory init`은 [bold]`lemory up`[/bold]으로 통합됐어요 "
                  "· config만 쓰고 넘어갑니다.\n")
    _start(vault, serve_after=False, index_now=False)


@app.command()
def up(
    vault: Optional[Path] = typer.Argument(None, help="Obsidian 볼트 경로 (생략하면 물어봅니다)"),
    key: Optional[str] = typer.Option(
        None, "--key", help="API 키 (선택) · Anthropic 키(sk-ant-…)면 Claude 답변, 그 외는 Gemini 키로 저장"),
    port: int = typer.Option(8377),
    serve_after: bool = typer.Option(True, "--serve/--no-serve", help="색인 후 웹 서버 실행"),
    index_now: bool = typer.Option(True, "--index/--no-index", help="첫 색인 실행"),
    create: bool = typer.Option(False, "--create", help="볼트 폴더가 없으면 묻지 않고 새로 만듭니다"),
):
    """🍋 Lemory 시작 · 이 명령 하나면 됩니다.

    볼트를 가리키면 최적 모드를 자동으로 잡고(키 있으면 클라우드, 없으면 온디바이스
    e5-small-ko-v2 임베딩 + Gemma 4 답변), 첫 색인 후 대시보드까지 띄웁니다. 모델·검색
    설정은 이후 대시보드의 '설정'에서 바꿉니다.

      lemory up                       대화형 · 볼트를 물어봅니다
      lemory up ~/Obsidian/Vault      질문 없이 진행 (스크립트/CI)
      lemory up ~/Vault --key <KEY>   Gemini 클라우드 모드
    """
    _start(vault, key=key, port=port, serve_after=serve_after, index_now=index_now,
           create=create)


def _start(vault: Optional[Path], key: Optional[str] = None, port: int = 8377,
           serve_after: bool = True, index_now: bool = True, create: bool = False) -> None:
    """Shared onboarding flow behind `up` (and the deprecated setup/init aliases).
    A plain function, not a command, so the aliases can call it without typer's
    OptionInfo defaults leaking through.

    Every first-run failure ends in a Korean message + next step (never a
    traceback): no vault, missing folder (offer to create), a file instead of
    a folder, read-only folder, port taken (by us → 'already running'),
    unreadable/locked index DB. When serving, the first index runs in the
    server's background so the console opens at once."""
    from ..config import has_module, load_config, save_global_env

    # 1) vault — argument, or prompt when run bare
    interactive = vault is None
    if interactive:
        console.print("[bold]🍋 Lemory[/bold] · 볼트만 있으면 바로 시작합니다.\n")
        try:
            configured = load_config().vault
        except Exception:
            configured = None
        try:
            answer = typer.prompt("Obsidian 볼트 경로 (예: ~/Obsidian/MyVault)",
                                  default=str(configured) if configured else None)
        except _ABORT:
            console.print()
            _fail("볼트 경로를 받지 못했습니다.",
                  "lemory up <볼트 경로>   예: lemory up ~/Obsidian/MyVault")
        answer = str(answer).strip().strip('"').strip("'").strip()
        if not answer:
            _fail("볼트 경로가 비어 있습니다.", "lemory up <볼트 경로>")
        vault = Path(answer)
    try:
        v = vault.expanduser().resolve()
    except (OSError, RuntimeError) as e:
        _fail(f"경로를 해석할 수 없습니다: {vault} ({e})", "볼트 폴더의 전체 경로를 넣어 주세요")
    if v.exists() and not v.is_dir():
        _fail(f"폴더가 아니라 파일입니다: {v}", "볼트 '폴더' 경로를 넣어 주세요")
    if not v.exists():
        if not create:
            console.print(f"[yellow]![/yellow] 폴더가 없습니다: {_esc(str(v))}")
            try:
                create = typer.confirm("여기에 새 볼트(빈 폴더)를 만들까요?", default=True)
            except _ABORT:
                console.print()
                create = False
            if not create:
                _fail("볼트 폴더가 없어 멈췄습니다.",
                      f"경로를 확인하세요 · 새로 만들려면 lemory up {_q(v)} --create")
        try:
            v.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            _fail(f"폴더를 만들 수 없습니다: {v} ({e.strerror or e})",
                  "쓰기 권한이 있는 위치(예: 문서 폴더 아래)를 고르세요")
        console.print(f"[green]✔[/green] 새 볼트 폴더를 만들었습니다: {_esc(str(v))}")
    why = _write_problem(v)
    if why:
        _fail(f"볼트 폴더에 쓸 수 없습니다 (읽기 전용?): {v} · {why}",
              "폴더 권한을 확인하거나(읽기 전용 해제) 쓰기 가능한 위치의 볼트로 "
              f"다시: lemory up <경로>")
    n_md = _count_notes(v)

    # 2) optional key (opt-in cloud): an Anthropic key answers with Claude,
    # anything else is stored as the Gemini key (the option's old meaning)
    claude_key = bool(key and key.strip().startswith(ANTHROPIC_KEY_PREFIX))
    if key:
        name, label = (("ANTHROPIC_API_KEY", "Anthropic") if claude_key
                       else ("GEMINI_API_KEY", "Gemini"))
        env_file = save_global_env({name: key.strip()})
        console.print(f"[green]✔[/green] {label} 키 저장: {_esc(str(env_file))} (권한 600)")

    # 2b) a server already on the port? (running `lemory up` twice is fine)
    if serve_after:
        _ensure_port(port, v, again=f"lemory up {_q(v)}")

    # 3) pick the best available mode — no menu, just detect
    extra = ""
    try:
        base_cfg = load_config(vault=v)
        has_gemini = bool((key and not claude_key) or base_cfg.resolved_gemini_key())
        has_openai = bool(base_cfg.resolved_openai_key())
        has_claude = bool(claude_key or base_cfg.resolved_anthropic_key())
    except Exception:
        has_gemini, has_openai, has_claude = bool(key and not claude_key), False, claude_key
    # Claude answers but does not embed: search stays on this computer
    claude_answers = has_claude and not (has_gemini or has_openai)
    keyless = not (has_gemini or has_openai or has_claude)
    if has_gemini:
        mode_desc = "Gemini (키 감지 · 답변·클라우드 임베딩)"
    elif has_openai:
        mode_desc = "OpenAI (키 감지 · 답변·클라우드 임베딩)"
    elif has_module("llama_cpp"):
        extra = 'provider = "local"\n'
        mode_desc = "온디바이스 e5-small-ko-v2 임베딩 + Gemma 4 답변 (키 0)"
        ram = _machine_ram_gb()
        if 0 < ram < 8:
            console.print(f"[yellow]![/yellow] RAM {ram:.0f}GB · Gemma 4 E4B는 8GB+ 권장. "
                          "대시보드 '설정 › 모델'에서 E2B로 낮출 수 있어요.")
    elif has_module("fastembed"):
        extra = 'provider = "local"\n'
        # fastembed ships as a base dep, so local search always works; offer to
        # add on-device answers (Gemma via llama.cpp) — but only when interactive.
        # Default NO: a llama-cpp build can take minutes or fail without a
        # compiler, and nothing on the first run needs it.
        try:
            want_llama = interactive and not claude_answers and typer.confirm(
                "\n온디바이스 답변(Gemma 4)까지 켤까요? lemory[llama] 설치 · 검색·기록은 없이도 됩니다",
                default=False)
        except _ABORT:
            want_llama = False
        if want_llama:
            import importlib
            import subprocess
            import sys
            with console.status("설치 중... (llama-cpp-python 빌드에 몇 분 걸릴 수 있어요)"):
                r = subprocess.run([sys.executable, "-m", "pip", "install", "lemory[llama]"])
            importlib.invalidate_caches()  # let find_spec see the just-installed package
            if r.returncode == 0 and has_module("llama_cpp"):
                mode_desc = "온디바이스 e5-small-ko-v2 임베딩 + Gemma 4 답변 (키 0)"
            else:
                console.print('[yellow]![/yellow] 설치 실패 · 수동: pip install "lemory\\[llama]"')
                mode_desc = "온디바이스 e5-small-ko-v2 임베딩 (384d, 키 0 · 답변은 lemory[llama])"
        else:
            mode_desc = "온디바이스 e5-small-ko-v2 임베딩 (384d, 키 0 · 답변은 pip install \"lemory[llama]\")"
    else:
        mode_desc = "키 0 · BM25+링크 그래프 (pip install \"lemory[local]\"로 시맨틱)"

    if claude_answers:
        local = ("온디바이스 e5-small-ko-v2 임베딩" if has_module("fastembed") or has_module("llama_cpp")
                 else "BM25+링크 그래프")
        mode_desc = f"{local} + Claude 답변 (Anthropic 키 감지 · 검색은 이 컴퓨터 안에서)"

    # 4) write config (an existing lemory.toml is the user's · never rewritten)
    cfg_file = v / "lemory.toml"
    if not cfg_file.exists():
        try:
            # json.dumps escapes non-ASCII and backslashes → valid TOML basic
            # string for any path (spaces, 한글, Windows drive letters)
            cfg_file.write_text(f"[lemory]\nvault = {json.dumps(str(v))}\n{extra}",
                                encoding="utf-8")
        except OSError as e:
            _fail(f"설정 파일을 쓸 수 없습니다: {cfg_file} ({e.strerror or e})",
                  "볼트 폴더의 쓰기 권한을 확인하세요")
    console.print(f"[green]✔[/green] {_esc(str(v))} ({n_md}개 노트) · 모드: {_esc(mode_desc)}")
    if keyless:
        console.print("[green]✔[/green] API 키 없이 시작합니다 · 검색·기록·가져오기는 전부 이 "
                      "컴퓨터 안에서 됩니다 [dim](답변 기능은 나중에 콘솔 '설정'에서 키를 넣거나 "
                      "lemory\\[llama] 설치)[/dim]")
    if n_md == 0:
        console.print("[cyan]ℹ[/cyan] 아직 노트가 없어요 · 괜찮습니다. 콘솔의 '빠른 기록'이나 "
                      "[bold]lemory capture \"첫 메모\"[/bold]로 시작하거나, .md 파일을 넣으면 "
                      "자동으로 색인됩니다.")

    # 5) engine + first index. Serving → the server indexes in the
    # background (console answers at once, progress in /api/index/progress);
    # CLI-only → index here, never blocking on a model download.
    eng = _engine(v, notices=True) if (index_now or serve_after) else None
    st = _settle_embed(eng, 3.0 if serve_after else 20.0) if eng is not None else {}
    if eng is not None:
        _embed_notice(st)
    if index_now and not serve_after:
        # model ready (or no model by design) → normal index with vectors;
        # still downloading / failed → lexical now, never block on it
        wait = 0.0 if st.get("state") in ("downloading", "unavailable", "unknown") else None
        try:
            plan = eng.index_plan()
            if plan.embeds_needed:
                console.print(f"  첫 색인: 청크 {plan.chunks_total}개 · 예상 {plan.human_eta()}")
        except Exception:
            pass
        try:
            with console.status("색인 중..."):
                rep = eng.index(embed_wait=wait) if wait is not None else eng.index()
        except Exception as e:
            _fail(f"첫 색인 중 오류가 났습니다: {type(e).__name__}: {e}",
                  "lemory doctor 로 점검한 뒤 lemory up 을 다시 실행하세요 (이어서 색인합니다)")
        console.print(f"[green]✔[/green] 색인 완료: 노트 {rep.added + rep.updated}개, "
                      f"청크 {rep.chunks}개 ({rep.seconds:.0f}s)"
                      + (f" · 건너뛴 파일 {len(rep.errors)}개" if rep.errors else ""))
    elif serve_after:
        console.print(f"  첫 색인은 서버가 뜬 뒤 백그라운드에서 진행합니다 (노트 {n_md}개) · "
                      "콘솔에서 진행률을 볼 수 있어요")

    # 6) next steps + serve (the console URL is the LAST line printed)
    console.print(
        f"\n  Claude 연결  →  claude mcp add lemory -- lemory mcp --vault {_esc(_q(v))}\n"
        f"  빠른 기록    →  lemory capture \"떠오른 생각\"\n"
        f"  오늘         →  lemory today", soft_wrap=True)
    if serve_after:
        import uvicorn

        from .http import build_app

        _print_console_url("127.0.0.1", port)
        uvicorn.run(build_app(eng, watch=True), host="127.0.0.1", port=port)
    else:
        console.print(f"\n  서버 실행    →  lemory serve --vault {_esc(_q(v))}  "
                      f"[dim](콘솔: {_console_url('127.0.0.1', port)})[/dim]", soft_wrap=True)


@app.command(hidden=True)
def setup(
    vault: Optional[Path] = typer.Option(None, help="Obsidian 볼트 경로"),
    key: Optional[str] = typer.Option(None, help="Gemini API 키"),
    index_now: bool = typer.Option(True),
):
    """(deprecated) `lemory setup`은 `lemory up`으로 통합됐습니다."""
    console.print("[yellow]ℹ[/yellow]  `lemory setup`은 이제 [bold]`lemory up`[/bold] 하나로 통합됐어요 "
                  "· 그걸 실행합니다.\n")
    _start(vault, key=key, serve_after=False, index_now=index_now)


def _machine_ram_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3
    except (ValueError, OSError, AttributeError):
        return 0.0  # unknown (e.g. Windows) — skip the warning


@app.command()
def doctor(vault: Optional[Path] = typer.Option(None, help="Vault path to check")):
    """Diagnose your setup in one command: key, vault, database, search."""
    from ..config import load_config

    ok = True

    def check(label: str, passed: bool, detail: str = "") -> bool:
        mark = "[green]✔[/green]" if passed else "[red]✘[/red]"
        console.print(f" {mark} {label}" + (f" · {detail}" if detail else ""))
        return passed

    cfg = load_config(vault=vault)

    # 1. vault
    try:
        v = cfg.resolved_vault()
        n_md = sum(1 for _ in v.rglob("*.md"))
        ok &= check("vault", v.is_dir(), f"{v} ({n_md} .md files)")
    except Exception as e:
        ok = check("vault", False, str(e))
        v = None

    # 2. provider + live round-trip. Keyless is a supported tier, not a
    # failure: lexical search (BM25 + link graph) works without any key.
    try:
        provider = cfg.resolved_provider()
        model = cfg.active_embed_model()
        tier = ("Harrier 1024d · 로컬 고품질" if "harrier" in model.lower()
                else "e5-small-ko 384d · 로컬 경량" if "e5" in model.lower() or "minilm" in model.lower() or "multilingual" in model.lower()
                else f"{model} · 클라우드" if provider in ("gemini", "openai")
                else model)
        check("provider", True, f"{provider}  ({tier})")
        try:
            eng = _engine(vault)
            vec = eng.llm.embed(["lemory doctor ping"])
            ok &= check("시맨틱 임베딩", vec.shape[-1] == cfg.active_embed_dim(),
                        f"@{vec.shape[-1]}d 동작 확인")
        except Exception as e:
            ok = check("시맨틱 임베딩", False, str(e)[:120])
        # answers (ask) need a generator: a cloud key, or on-device Gemma 4
        # (llama.cpp) in the local tier — embeddings alone do not answer
        from ..providers import gemma
        local_brain = provider == "local" and gemma.available()[0]
        cloud_answers = bool(cfg.resolved_anthropic_key() or cfg.resolved_gemini_key()
                             or cfg.resolved_openai_key())
        ask_ok = provider in ("gemini", "openai") or local_brain or cloud_answers
        if ask_ok:
            detail = ("Gemma 4 온디바이스" if local_brain and not cloud_answers
                      else "Claude (Anthropic 키)" if cfg.resolved_llm_provider() == "anthropic"
                      else "사용 가능")
            check("답변 생성 (ask)", True, detail)
        else:
            console.print(' [yellow]⚠[/yellow] 답변 생성 (ask) · 검색은 되지만 ask는 답변 모델이 필요합니다: '
                          '온디바이스 Gemma 4(pip install "lemory\\[llama]") 또는 ANTHROPIC_API_KEY / GEMINI_API_KEY')
        # upgrade hint: on the light local tier, Harrier is a keyless win
        if "e5" in model.lower() or "minilm" in model.lower() or "multilingual" in model.lower():
            console.print(" [dim]↑ 한국어 검색 품질을 더 올리려면: pip install \"lemory\\[llama]\" "
                          "(Harrier 1024d, 데몬 없음) 후 lemory index[/dim]")
    except RuntimeError:
        console.print(
            " [yellow]⚠[/yellow] provider · 로컬 임베더 없음(희귀): 렉시컬 모드로 동작 중 "
            "(BM25+링크 그래프). 시맨틱 검색을 켜려면 [bold]pip install \"lemory\\[local]\"[/bold] "
            "(또는 [bold]lemory\\[llama][/bold]) 후 다음 색인에서 자동 활성화")

    # 3. sqlite features
    import sqlite3
    try:
        c = sqlite3.connect(":memory:")
        c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        ok &= check("sqlite FTS5", True, sqlite3.sqlite_version)
    except Exception as e:
        ok = check("sqlite FTS5", False, str(e))

    # 4. index state (empty is a to-do, not a failure)
    if v is not None:
        try:
            eng = _engine(vault)
            st = eng.status()
            if st["documents"] > 0:
                check("index", True,
                      f"{st['documents']} docs / {st['chunks']} chunks / {st['links']} links")
                # probe with the vault's own top note title, so a healthy
                # index can't return 0 and pass anyway
                docs = eng.store.all_docs()
                probe = docs[0].title if docs else "test"
                hits = eng.search(probe, k=1)
                ok &= check("search", bool(hits), f"returned {len(hits)} hit(s) for '{probe}'")
            else:
                console.print(" [yellow]⚠[/yellow] index · empty, run [bold]lemory index[/bold] to build it")
        except Exception as e:
            ok = check("index", False, str(e)[:120])

    console.print()
    if ok:
        console.print("[green]all good[/green] · try: [bold]lemory ask \"요새 내가 뭐 했지?\"[/bold]")
    else:
        console.print("[yellow]fix the ✘ items above and re-run[/yellow] [bold]lemory doctor[/bold]")
        raise typer.Exit(1)


@app.command()
def recent(
    vault: Optional[Path] = typer.Option(None),
    days: int = typer.Option(7, help="Look-back window in days"),
    limit: int = typer.Option(20, help="Max notes to list"),
):
    """What did I touch lately? Notes from the last N days, newest first."""
    from datetime import datetime

    eng = _engine(vault)
    rows = eng.store.recent_docs(days, limit)
    if not rows:
        console.print(f"no notes in the last {days} days")
        return
    table = Table(show_header=True)
    table.add_column("date", width=12)
    table.add_column("note")
    for ts, doc in rows:
        table.add_row(datetime.fromtimestamp(ts).date().isoformat(), _esc(doc.path))
    console.print(table)


@app.command()
def tree(
    folder: str = typer.Argument("", help="Vault subfolder to scope to"),
    depth: int = typer.Option(2, help="Folder nesting depth"),
    per: int = typer.Option(6, "--per", help="Notes shown per folder"),
    vault: Optional[Path] = typer.Option(None),
):
    """The vault as a context tree: folders + one-line L0 abstracts per note.
    What an agent sees through the context_tree MCP tool · LLM 0회."""
    eng = _engine(vault)
    eng.index()
    from rich.markup import escape
    console.print(_esc(eng.context_tree(folder=folder, depth=depth, per=per)))


@app.command()
def context(
    vault: Optional[Path] = typer.Option(None),
    max_chars: int = typer.Option(2400, help="Budget for the context block"),
):
    """Pre-assembled vault context (stats, recent, hot, hubs, tags) · pipe
    this into any agent for instant situational awareness."""
    eng = _engine(vault)
    eng.index()
    print(eng.context(max_chars=max_chars))


@app.command()
def remember(
    content: str = typer.Argument(..., help="What to remember"),
    type: str = typer.Option("fact", "--type", "-t",
                             help="fact|decision|error|preference|procedure|"
                                  "relation|episode|belief"),
    topic: str = typer.Option("", help="Subject line for the fragment"),
    case: str = typer.Option("", "--case", "-c", help="Work thread id"),
    phase: str = typer.Option("", help="Where in the case this happened"),
    status: str = typer.Option("", help="open|resolved|blocked (errors default to open)"),
    anchor: bool = typer.Option(False, "--anchor", help="Pin into every session's context"),
    title: str = typer.Option("", help="Note title (default: first line)"),
    folder: str = typer.Option("memories", help="Vault folder for the note"),
    tags: str = typer.Option("", help="Comma-separated tags"),
    confidence: Optional[float] = typer.Option(
        None, "--confidence", min=0.0, max=1.0,
        help="belief 확신도 0-1 (같은 제목으로 다시 remember하면 개정)"),
    vault: Optional[Path] = typer.Option(None),
):
    """Save a typed memory fragment as a new Markdown note (indexed instantly)."""
    eng = _engine(vault)
    tag_list = [t for t in (s.strip() for s in tags.split(",")) if t]
    path = eng.remember(content, type=type, topic=topic, case=case, phase=phase,
                     status=status, anchor=anchor, title=title, folder=folder,
                     tags=tag_list, client="cli", confidence=confidence)
    console.print(f"[green]saved[/green] {_esc(str(path))} [dim]({_esc(type)})[/dim]")
    for r in getattr(path, "related", []):
        flag = (" [yellow]" + _t("(중복일 수 있음)", "(possible duplicate)")
                + "[/yellow]") if r["near_duplicate"] else ""
        console.print("  [dim]" + _t("관련 기억:", "related:") + f"[/dim] {_esc('[[' + str(r['title']) + ']]')} sim={r['sim']}{flag}")


@app.command()
def recall(
    query: str = typer.Argument("", help="What to recall (empty = list the scope)"),
    type: str = typer.Option("", "--type", "-t", help="Only this fragment type"),
    case: str = typer.Option("", "--case", "-c", help="Only this work thread"),
    topic: str = typer.Option("", help="Only this topic"),
    status: str = typer.Option("", help="Only this status"),
    since: int = typer.Option(0, help="Only fragments touched in the last N days"),
    k: int = typer.Option(8, help="How many"),
    vault: Optional[Path] = typer.Option(None),
):
    """Recall memory fragments, scoped by type/case/topic/status/recency."""
    eng = _engine(vault)
    eng.index()
    rows = eng.recall(query=query, type=type, case=case, topic=topic,
                   status=status, since_days=since, k=k)
    if not rows:
        console.print("[yellow]해당하는 기억 없음[/yellow]")
        return
    table = Table(show_lines=False)
    table.add_column("type", style="cyan")
    table.add_column("note")
    table.add_column("case", style="dim")
    table.add_column("status", style="dim")
    for r in rows:
        pin = "📌 " if r["anchor"] else ""
        # note titles are user data — "[WIP] 설계" must not be read as markup
        table.add_row(r["type"] or "-", f"{pin}{_esc(r['note'])}",
                      _esc(r["case"]) or "-", r["status"] or "-")
    console.print(table)


@app.command("case")
def case_cmd(
    case: str = typer.Argument(..., help="Work thread id"),
    vault: Optional[Path] = typer.Option(None),
):
    """Resume a work thread: next steps, unresolved items, decisions, timeline."""
    eng = _engine(vault)
    eng.index()
    try:
        # markup off: the brief carries literal `[open]` status markers and
        # [[wikilinks]], which Rich would otherwise swallow as style tags
        console.print(eng.resume_case(case)["brief"], markup=False)
    except ValueError as e:
        console.print(f"[red]{_esc(str(e))}[/red]")
        raise typer.Exit(1)


@app.command("cases")
def cases_cmd(
    limit: int = typer.Option(20, help="How many"),
    vault: Optional[Path] = typer.Option(None),
):
    """Work threads, most recently touched first — what was I in the middle of?"""
    eng = _engine(vault)
    eng.index()
    rows = eng.open_cases(limit=limit)
    if not rows:
        console.print("[yellow]케이스 없음 — lemory remember --case <id> 로 시작[/yellow]")
        return
    table = Table()
    table.add_column("case")
    table.add_column("기록", justify="right")
    table.add_column("미해결", justify="right", style="yellow")
    table.add_column("단계", style="dim")
    table.add_column("최근", style="dim")
    for r in rows:
        table.add_row(_esc(r["case"]), str(r["fragments"]),
                      str(r["open"]) if r["open"] else "-",
                      _esc(r["phase"]) or "-", r["last_touched"])
    console.print(table)


@app.command()
def anchor(
    path: str = typer.Argument(..., help="Vault-relative note path"),
    off: bool = typer.Option(False, "--off", help="Unpin instead"),
    vault: Optional[Path] = typer.Option(None),
):
    """Pin a note as core memory — injected into every session's context."""
    eng = _engine(vault)
    try:
        rel = eng.set_anchor(path, on=not off, client="cli")
    except ValueError as e:
        console.print(f"[red]{_esc(str(e))}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]{'unpinned' if off else 'pinned'}[/green] {_esc(str(rel))}")


@app.command("pending")
def pending_cmd(vault: Optional[Path] = typer.Option(None)):
    """승인 대기 중인 AI 메모리 목록 (memory_approval 모드).

    승인: lemory approve <path> · 거절: 대시보드 undo 또는 파일 삭제."""
    eng = _engine(vault)
    rows = eng.pending_notes()
    if not rows:
        console.print(_t("[green]승인 대기 없음[/green]", "[green]nothing pending[/green]"))
        return
    table = Table()
    table.add_column("path")
    table.add_column("title")
    for r in rows:
        table.add_row(r["path"], _esc(r["title"]))
    console.print(table)
    console.print("[dim]" + _t(f"{len(rows)}건 대기 · lemory approve <path> 로 승인",
                               f"{len(rows)} pending · approve with lemory approve <path>") + "[/dim]")


@app.command("approve")
def approve_cmd(
    path: str = typer.Argument(..., help="Vault-relative path of the pending note"),
    vault: Optional[Path] = typer.Option(None),
):
    """대기 중인 AI 메모리를 승인해 인덱스에 편입."""
    eng = _engine(vault)
    rel = eng.approve_note(path, client="cli")
    console.print(f"[green]approved[/green] {_esc(str(rel))} · 검색 가능해졌습니다")


@app.command("suggest-links")
def suggest_links_cmd(
    note: Optional[str] = typer.Argument(None, help="Vault-relative note path (omit for vault-wide top suggestions)"),
    k: int = typer.Option(12, help="Max suggestions"),
    vault: Optional[Path] = typer.Option(None),
):
    """Unlinked mentions as [[link]] suggestions · notes that reference each
    other in text but were never linked. Zero LLM; reads the existing graph."""
    eng = _engine(vault)
    eng.index()
    try:
        rows = eng.link_suggestions(path=note, k=k)
    except ValueError as e:
        console.print(f"[red]{_esc(str(e))}[/red]")
        raise typer.Exit(1)
    if not rows:
        console.print("[dim]제안할 링크가 없습니다 · 언급되지만 연결 안 된 노트가 없어요.[/dim]")
        return
    table = Table(title=f"link suggestions ({len(rows)})")
    table.add_column("from")
    table.add_column("add link")
    table.add_column("mention context")
    for r in rows:
        table.add_row(_esc(r["from_title"]), _esc(r["suggestion"]), _esc(r["snippet"][:80]))
    console.print(table)


@app.command("graph")
def graph_cmd(
    out: Path = typer.Option(Path("graph.html"), help="Output HTML file"),
    vault: Optional[Path] = typer.Option(None),
    open_after: bool = typer.Option(False, "--open", help="Open in the default browser"),
):
    """볼트 지식그래프를 자체완결 인터랙티브 HTML 한 파일로 내보낸다.

    LLM 0회 · 위키링크·멘션 그래프는 인덱스에 이미 있다. Graphify류가
    LLM 파이프라인으로 몇 분 걸려 만드는 graph.html을 밀리초에 만든다."""
    from .graph_html import render_graph_html

    eng = _engine(vault)
    eng.index()
    html = render_graph_html(eng)
    out = out.expanduser()
    out.write_text(html, encoding="utf-8")
    st = eng.status()
    console.print(f"[green]✔[/green] {_esc(str(out))}  ({st['documents']} notes, {st['links']} links)")
    if open_after:
        import webbrowser

        webbrowser.open(out.resolve().as_uri())


@app.command("skill")
def skill_cmd(
    action: str = typer.Argument(..., help="install | show"),
    assistant: str = typer.Argument("claude-code", help="claude-code | codex | cursor"),
    vault: Optional[Path] = typer.Option(None),
    global_install: bool = typer.Option(False, "--global", help="Install to the user-level skills dir"),
):
    """AI 어시스턴트에 Lemory 스킬을 설치한다 (Graphify/qmd 스타일 원커맨드).

    스킬은 어시스턴트에게 lemory CLI/MCP 사용법(검색 연산자, 기억 저장
    에티켓, 링크 제안)을 가르치는 마크다운 · 설치 후 어시스턴트가 볼트를
    기억처럼 다룬다."""
    from .skills import render_skill, skill_target

    if action not in ("install", "show"):
        console.print(f"[red]알 수 없는 동작:[/red] {action} (install | show)")
        raise typer.Exit(2)
    eng = _engine(vault)
    v = str(eng.cfg.resolved_vault())
    content = render_skill(assistant, v)
    if action == "show":
        console.print(content)
        return
    target = skill_target(assistant, Path.cwd(), global_install)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    console.print(f"[green]✔[/green] skill installed: {_esc(str(target))}")
    if assistant == "claude-code":
        console.print("  Claude Code가 다음 세션부터 자동으로 로드합니다.")


@app.command("agents")
def agents_cmd(
    action: str = typer.Argument("status", help="status | install | refresh"),
    vault: Optional[Path] = typer.Option(None),
):
    """어떤 AI 에이전트든 이 볼트를 기억으로 쓰게 만듭니다.

    `install`은 볼트 루트에 표준 AGENTS.md(+ CLAUDE.md/GEMINI.md 심)를
    생성합니다 · Codex, Copilot, OpenCode, Gemini CLI 등 2026 에이전트
    물결이 읽는 파일이라, 설치만 하면 에이전트가 검색부터 하고 기억을
    저장합니다. 사용자가 직접 작성한 파일(custom)은 절대 건드리지 않고,
    빠졌거나 깨진 관리 파일만 복구합니다. `status`는 감지된 에이전트
    CLI와 각각의 MCP 연결 한 줄 명령도 보여줍니다."""
    from .agents import detect_agents, guidance_status, install_guidance

    if action not in ("status", "install", "refresh"):
        console.print(f"[red]알 수 없는 동작:[/red] {action} (status | install | refresh)")
        raise typer.Exit(2)
    eng = _engine(vault)
    v = eng.cfg.resolved_vault()

    if action in ("install", "refresh"):
        acts = install_guidance(v, refresh=(action == "refresh"))
        icon = {"written": "[green]✔ 생성[/green]", "refreshed": "[green]⟳ 갱신[/green]",
                "current": "[dim]· 최신[/dim]", "kept": "[yellow]∙ 사용자 파일 · 그대로 둠[/yellow]"}
        for name, a in acts.items():
            console.print(f"  {icon[a]}  {name}")
        console.print()

    st = guidance_status(v)
    icon = {"managed": "[green]managed[/green]", "missing": "[red]missing[/red]",
            "broken": "[red]broken[/red]", "custom": "[yellow]custom[/yellow]"}
    console.print("[bold]가이던스 파일[/bold] (볼트 루트)")
    for name, s in st.items():
        console.print(f"  {icon[s]:<10}  {name}")
    if any(s in ("missing", "broken") for s in st.values()) and action == "status":
        console.print("[dim]  → lemory agents install 로 생성/복구[/dim]")

    console.print("\n[bold]감지된 에이전트 CLI[/bold]")
    found = 0
    for a in detect_agents(v):
        if a.installed:
            found += 1
            console.print(f"  [green]✔[/green] {a.label}")
            console.print(f"     [dim]{a.hookup}[/dim]")
    if not found:
        console.print("  [dim](설치된 에이전트 CLI를 찾지 못했습니다)[/dim]")


@app.command("drift")
def drift_cmd(
    vault: Optional[Path] = typer.Option(None),
    as_prompt: bool = typer.Option(False, "--prompt", help="에이전트용 수리 프롬프트로 출력"),
):
    """볼트의 기억이 현실과 어긋난 곳을 찾는다 (드리프트 감지, LLM 0회).

    깨진 [[위키링크]], 존재하지 않는 파일로 가는 링크, 해소되지 않은
    중복 플래그. --prompt는 발견 사항을 그대로 고치라는 에이전트용
    프롬프트로 렌더링한다 (mex 스타일 sync, 볼트 판)."""
    eng = _engine(vault)
    eng.index()
    findings = eng.find_drift()
    if as_prompt:
        console.print(eng.drift_repair_prompt(findings), markup=False)
        return
    total = sum(len(v) for k, v in findings.items() if isinstance(v, list))
    if total == 0:
        console.print(_t(f"[green]✔ 드리프트 없음[/green] · 노트 {findings['notes_scanned']}개 검사",
                         f"[green]✔ no drift[/green] · {findings['notes_scanned']} notes scanned"))
        return
    for kind, label in (("broken_wikilinks", _t("깨진 위키링크", "broken wikilinks")),
                        ("missing_file_links", _t("없는 파일로 가는 링크", "links to missing files")),
                        ("unresolved_duplicates", _t("미해소 중복 플래그", "unresolved duplicate flags"))):
        rows = findings[kind]
        if not rows:
            continue
        table = Table(title=f"{label} ({len(rows)})")
        table.add_column("note")
        table.add_column("target")
        for r in rows[:20]:
            table.add_row(_esc(r["note"]), _esc(r.get("target", r.get("duplicate_of", ""))))
        console.print(table)
    console.print("[dim]" + _t("고치려면: lemory drift --prompt | (에이전트에 전달)",
                               "to fix: lemory drift --prompt | (pipe to your agent)") + "[/dim]")


@app.command("conflicts")
def conflicts_cmd(
    vault: Optional[Path] = typer.Option(None),
    threshold: float = typer.Option(0.80, help="후보 쌍의 코사인 하한"),
    limit: int = typer.Option(30, help="최대 발견 수"),
):
    """볼트가 스스로와 모순되는 곳을 찾는다 (모순 감지, LLM 0회).

    서로 다른 노트가 거의 같은 말을 하는데 숫자가 다르거나, 한쪽이
    부정하거나, 아예 중복인 쌍. 드리프트가 '기억 vs 현실'이라면
    이것은 '기억 vs 기억'이다."""
    eng = _engine(vault)
    eng.index()
    found = eng.conflicts(threshold=threshold, limit=limit)
    if not found:
        console.print(_t("[green]✔ 모순 없음[/green] · 충돌하는 노트 쌍이 없습니다",
                         "[green]✔ no conflicts[/green] · no disagreeing note pairs"))
        return
    labels = {"number": _t("숫자 불일치", "number"),
              "negation": _t("부정 충돌", "negation"),
              "duplicate": _t("중복 후보", "duplicate")}
    table = Table(show_lines=True)
    table.add_column(_t("종류", "kind"), width=10)
    table.add_column("sim", width=5)
    table.add_column(_t("노트 A / 노트 B", "note A / note B"))
    table.add_column(_t("내용", "detail"))
    for c in found:
        table.add_row(
            labels[c.kind],
            f"{c.similarity:.2f}",
            f"{c.a.title}\n{c.b.title}",
            f"{c.detail}\n[dim]{c.a.text[:80]}…[/dim]\n[dim]{c.b.text[:80]}…[/dim]",
        )
    console.print(table)


@app.command("import-chats")
def import_chats(
    file: Path = typer.Argument(..., help="ChatGPT/Claude export conversations.json"),
    folder: str = typer.Option("chats", help="Vault folder for imported notes"),
    limit: Optional[int] = typer.Option(None, help="Import only the first N conversations"),
    vault: Optional[Path] = typer.Option(None),
):
    """Import a ChatGPT/Claude conversation export as vault notes (searchable,
    dated, idempotent · re-running on a newer export only adds new chats)."""
    eng = _engine(vault)
    written = eng.import_chats(file, folder=folder, limit=limit)
    if written:
        console.print(f"[green]{len(written)}개 대화[/green]를 {_esc(str(folder))}/ 에 저장하고 색인했습니다.")
    else:
        console.print("새로 추가된 대화가 없습니다 (이미 가져왔거나 빈 내보내기).")


@app.command("connect")
def connect_cmd(
    script: Path = typer.Argument(..., help="커넥터 파이썬 파일 (pull(state) 또는 fetch() 정의)"),
    folder: str = typer.Option("", help="노트를 쓸 볼트 폴더 (기본: 가져옴/<이름>)"),
    vault: Optional[Path] = typer.Option(None),
):
    """커넥터 스크립트를 실행해 외부 소스를 볼트 노트로 가져옵니다.

    커넥터는 사용자가 소유한 파이썬 파일이며 결과물은 평범한 마크다운
    노트입니다 · 검색·수정·삭제 모두 다른 노트와 동일. pull(state)를
    정의하면 커서가 저장돼 증분 수집이 됩니다. 재실행은 멱등(같은 id는
    같은 파일을 덮어씀)이고 삭제는 절대 하지 않습니다."""
    if not script.is_file():
        console.print(f"[red]파일이 없습니다:[/red] {_esc(str(script))}")
        raise typer.Exit(1)
    eng = _engine(vault)
    rep = eng.run_connector(script, folder=folder)
    if rep.written:
        console.print(f"[green]{len(rep.written)}개 노트[/green]를 가져와 색인했습니다:")
        for rel in rep.written[:10]:
            console.print(f"  {_esc(str(rel))}")
        if len(rep.written) > 10:
            console.print(f"  … +{len(rep.written) - 10}")
    else:
        console.print("가져올 항목이 없습니다.")
    if rep.skipped:
        console.print(f"[yellow]{rep.skipped}개 항목 건너뜀[/yellow] (title/body 누락 또는 경로 이탈)")


@app.command()
def hook(
    agent: str = typer.Argument(..., help="Hook source: claude-code"),
    vault: Optional[Path] = typer.Option(None),
):
    """(internal) Lifecycle hook entry · reads the hook event JSON from stdin.
    Registered automatically by `lemory hooks install`."""
    from .hooks import run_hook

    if agent != "claude-code":
        raise typer.Exit(0)  # never break the host session
    raise typer.Exit(run_hook(_engine(vault)))


@app.command()
def hooks(
    action: str = typer.Argument(..., help="install | remove"),
    agent: str = typer.Argument("claude-code"),
    vault: Optional[Path] = typer.Option(None, help="Vault the captured memories go to"),
):
    """Automatic session memory: capture every Claude Code session's
    decisions/facts into the vault on SessionEnd (undo in the dashboard)."""
    from .hooks import install_claude_code, uninstall_claude_code

    if agent != "claude-code":
        console.print(f"[red]지원하지 않는 에이전트:[/red] {agent} (현재: claude-code)")
        raise typer.Exit(1)
    if action == "install":
        eng = _engine(vault)
        v = eng.cfg.resolved_vault()
        path = install_claude_code(v)
        console.print(f"[green]✔[/green] SessionEnd 훅 등록: {_esc(str(path))}\n"
                      f"  이제 Claude Code 세션이 끝날 때마다 기억할 것들이 {_esc(str(v))}/memories/sessions/ 에 저장됩니다.\n"
                      f"  대시보드 AI 메모리 피드에서 확인·되돌리기 가능합니다.")
    elif action == "remove":
        removed = uninstall_claude_code()
        console.print("[green]✔[/green] 훅 제거됨" if removed else "등록된 훅이 없습니다")
    else:
        console.print("[red]action은 install 또는 remove[/red]")
        raise typer.Exit(1)


@app.command()
def index(
    vault: Optional[Path] = typer.Option(None, help="Vault path (else lemory.toml / LEMORY_VAULT)"),
    full: bool = typer.Option(False, help="Re-chunk everything (embeddings still cached)"),
):
    """Index the vault incrementally."""
    eng = _engine(vault)
    plan = eng.index_plan(full=full)
    if plan.to_process or plan.to_remove:
        src = "실측 속도" if plan.rate_measured else "예상 속도"
        console.print(
            f"노트 {plan.to_process}개 처리 예정"
            + (f", {plan.to_remove}개 삭제" if plan.to_remove else "")
            + f" · 청크 {plan.chunks_total}개 (임베딩 필요 {plan.embeds_needed}개)"
            f" · 예상 시간: [bold]{plan.human_eta()}[/bold] ({src} {plan.rate_chunks_per_s:.0f}청크/s)"
        )
    else:
        console.print("변경 없음 · 색인이 이미 최신입니다.")
    with console.status("indexing..."):
        rep = eng.index(full=full, progress=lambda m: console.log(m, markup=False))
    console.print(
        f"[green]done[/green] +{rep.added} added, ~{rep.updated} updated, -{rep.removed} removed, "
        f"{rep.unchanged} unchanged · {rep.chunks} chunks ({rep.embedded} embedded) · {rep.seconds:.1f}s"
    )
    for e in rep.errors:
        console.print(f"[yellow]warn[/yellow] {_esc(str(e))}")


@app.command()
def watch(vault: Optional[Path] = typer.Option(None)):
    """Index, then keep syncing as the vault changes (Ctrl-C to stop)."""
    eng = _engine(vault)
    console.print("[green]watching[/green] · edit your vault, Lemory keeps up. Ctrl-C to stop.")
    eng.watch()


def _as_of_arg(value: Optional[str]) -> Optional[str]:
    """--as-of value, validated through the engine facade (None when absent);
    exits on a date it cannot read."""
    if not value:
        return None
    from ..engine import Engine

    try:
        with Engine.as_of(value):  # parse only; nothing is searched
            pass
    except ValueError:
        console.print(f"[red]--as-of: 날짜를 읽을 수 없습니다: {_esc(value)} (YYYY-MM-DD)[/red]")
        raise typer.Exit(2)
    return value


@app.command()
def search(
    query: str,
    k: int = typer.Option(8, help="Number of results"),
    vault: Optional[Path] = typer.Option(None),
    mode: str = typer.Option("hybrid", help="hybrid | fast | vector | bm25"),
    fast: bool = typer.Option(False, "--fast", help="즉답 검색: 임베딩 없이 어휘 신호만 (sub-ms)"),
    expand: bool = typer.Option(False, help="LLM query expansion (qmd-style, 1 extra call)"),
    rerank: bool = typer.Option(False, help="LLM rerank of top candidates (1 extra call)"),
    as_json: bool = typer.Option(False, "--json", help="결과를 JSON 한 덩어리로 출력 (스크립트·에이전트용)"),
    as_of: Optional[str] = typer.Option(None, "--as-of", help="기준 시점 YYYY-MM-DD[ HH:MM]: '지난 화요일' 같은 상대 날짜를 이 날 기준으로 해석"),
):
    """Hybrid search over the indexed vault."""
    eng = _engine(vault)
    if fast:
        mode = "fast"
    hits = eng.search(query, k=k, mode=mode, expand=expand or None, rerank=rerank or None,
                      record=True, client="cli", now=_as_of_arg(as_of))
    if as_json:
        from datetime import datetime

        print(json.dumps({"query": query, "hits": [
            {"n": i, "path": h.path, "title": h.title, "heading": h.subheading() or h.heading,
             "date": datetime.fromtimestamp(h.doc_date).date().isoformat()
             if h.doc_date > 0 else None,
             "score": round(float(h.score), 4), "text": h.text}
            for i, h in enumerate(hits, 1)]}, ensure_ascii=False))
        return
    table = Table(show_lines=True)
    table.add_column("#", width=3)
    table.add_column("note")
    table.add_column("score", width=8)
    table.add_column("excerpt")
    for i, h in enumerate(hits, 1):
        sub = h.subheading()
        loc = h.title + (f" › {sub}" if sub else "")
        table.add_row(str(i), _esc(loc), f"{h.score:.4f}", _esc(h.text[:180].replace("\n", " ")))
    console.print(table)


@app.command()
def ask(
    question: str,
    k: Optional[int] = typer.Option(None, help="근거 청크 수 (기본: 답변 모델에 맞춰 자동 · 클라우드 20, 로컬 8)"),
    vault: Optional[Path] = typer.Option(None),
    deep: bool = typer.Option(False, "--deep", help="깊이 묻기: 답변 모델이 검색·정확 일치·줄 읽기·연결을 몇 차례 더 요청한 뒤 답합니다 (LLM 호출 추가)"),
    as_json: bool = typer.Option(False, "--json", help="답변·출처를 JSON으로 출력"),
    as_of: Optional[str] = typer.Option(None, "--as-of", help="기준 시점 YYYY-MM-DD[ HH:MM]: 상대 날짜를 이 날 기준으로 해석"),
):
    """Ask a question; the answer is grounded in your notes with citations."""
    eng = _engine(vault)
    ref = _as_of_arg(as_of)

    def _step(s: dict) -> None:
        if not as_json and s.get("action") != "answer":
            arg = f" · {s['arg']}" if s.get("arg") else ""
            res = f" → {s['error']}" if s.get("error") else f" → {s.get('found', 0)}"
            console.print(f"[dim]{_esc(s.get('label', ''))}{_esc(arg)}{_esc(res)}[/dim]")

    try:
        ans = eng.ask(question, k=k, record=True, client="cli", deep=deep, on_step=_step,
                      now=ref)
    except RuntimeError as e:
        # keyless / local search-only mode: no generator. Degrade to search
        # instead of dumping a traceback — the evidence is still useful.
        if as_json:
            print(json.dumps({"error": str(e)}, ensure_ascii=False))
            raise typer.Exit(1)
        console.print(f"[yellow]{_esc(str(e))}[/yellow]\n")
        hits = eng.search(question, k=k or 8)
        if hits:
            console.print("[bold]대신 가장 관련있는 노트를 보여드립니다 "
                          "(best-matching notes instead):[/bold]")
            for i, h in enumerate(hits, 1):
                sub = h.subheading()
                loc = h.title + (f" › {sub}" if sub else "")
                console.print(f"  {i}. [cyan]{_esc(loc)}[/cyan] · "
                              + _esc(h.text[:140].replace("\n", " ")))
        raise typer.Exit(1)
    if as_json:
        out = {"answer": ans.text, "sources": [
            {"n": i, "path": h.path, "title": h.title, "heading": h.subheading() or h.heading}
            for i, h in enumerate(ans.sources, 1)]}
        if deep:
            out["steps"], out["outcome"] = ans.steps, ans.outcome
        print(json.dumps(out, ensure_ascii=False))
        return
    console.print(ans.text, markup=False)
    console.print("\n[dim]" + _esc(ans.render_sources()) + "[/dim]")


@app.command("grep")
def grep_cmd(
    pattern: str = typer.Argument(..., help="찾을 문자열 (기본: 그대로·대소문자 무시)"),
    regex: bool = typer.Option(False, "--regex", help="정규식으로 찾기 (안전한 부분집합만)"),
    folder: Optional[str] = typer.Option(None, "--folder", help="이 폴더 안에서만"),
    case_sensitive: bool = typer.Option(False, "--case-sensitive", help="대소문자 구분"),
    limit: int = typer.Option(20, help="보여 줄 노트 수 (최대 200)"),
    context_lines: int = typer.Option(0, "--context", "-C", help="일치한 줄 앞뒤로 보여 줄 줄 수 (0~5)"),
    lines: int = typer.Option(5, "--lines", help="노트당 보여 줄 일치 줄 수"),
    as_json: bool = typer.Option(False, "--json", help="JSON으로 출력"),
    vault: Optional[Path] = typer.Option(None),
):
    """정확 일치 검색: 색인된 노트 원문에서 문자열(ID·이름·숫자·문구)을 찾아
    일치한 줄과 줄 번호를 보여 줍니다. 이어서 `lemory read 경로 --start N`."""
    eng = _engine(vault)
    try:
        res = eng.grep(pattern, regex=regex, ignore_case=not case_sensitive,
                       folder=folder, limit=limit, context_lines=context_lines,
                       lines_per_note=lines)
    except ValueError as e:
        if as_json:
            print(json.dumps({"error": str(e)}, ensure_ascii=False))
            raise typer.Exit(2)
        _fail(str(e), code=2)
    if as_json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print(eng.grep_text(res))
    if not res["total_matches"]:
        raise typer.Exit(1)  # grep convention: 1 = no match


@app.command("read")
def read_cmd(
    path: str = typer.Argument(..., help="노트 경로 (검색·grep 결과 그대로, 볼트 기준)"),
    start: int = typer.Option(1, "--start", help="첫 줄 번호 (1부터)"),
    end: Optional[int] = typer.Option(None, "--end", help="마지막 줄 번호 (포함)"),
    max_lines: int = typer.Option(400, "--max-lines", help="한 번에 읽을 최대 줄 수"),
    as_json: bool = typer.Option(False, "--json", help="JSON으로 출력"),
    vault: Optional[Path] = typer.Option(None),
):
    """노트의 줄 범위를 읽습니다 (줄 번호는 grep과 같은 기준, 1부터)."""
    eng = _engine(vault)
    try:
        res = eng.read_lines(path, start=start, end=end, max_lines=max_lines)
    except ValueError as e:
        if as_json:
            print(json.dumps({"error": str(e)}, ensure_ascii=False))
            raise typer.Exit(2)
        _fail(str(e), code=2)
    if as_json:
        print(json.dumps(res, ensure_ascii=False))
        return
    print(f"# {res['title']} · {res['path']} · 줄 {res['start']}–{res['end']} / {res['total_lines']}")
    for i, ln in enumerate(res["lines"], res["start"]):
        print(f"{i:>5}  {ln}")
    if res.get("hint"):
        print(f"\n{res['hint']}")


@app.command("doctor")
def doctor_cmd(vault: Optional[Path] = typer.Option(None)):
    """설치 진단: 뭔가 이상할 때 제일 먼저 돌려볼 명령.

    볼트/인덱스/임베더/생성기/FTS5를 점검하고 각 항목을 ✔/✘로 보고합니다.
    이슈를 열 때 이 출력이 있으면 재현 문답이 절반으로 줄어듭니다."""
    import sqlite3
    import time as _time

    rows: list[tuple[bool, str]] = []

    def check(ok: bool, label: str):
        rows.append((ok, label))

    from ..config import load_config

    try:
        cfg = load_config(vault=vault)
    except Exception as e:
        _fail(f"설정(lemory.toml)을 읽지 못했습니다: {e}",
              "lemory.toml 문법을 확인하거나 지우고 lemory up <볼트 경로> 로 다시 만드세요")
    try:
        v = cfg.resolved_vault()
        if v.is_dir():
            n_md = sum(1 for _ in v.rglob("*.md"))
            check(True, f"vault: {v} ({n_md} .md)")
        else:
            check(False, f"vault: 폴더가 없습니다 · {v} (경로 확인, 새 볼트는 lemory up {_q(v)} --create)")
            v = None
    except Exception as e:
        check(False, f"vault: {e}")
        v = None

    try:
        # path only: resolved_data_dir() would mkdir, and a diagnosis must
        # never create a vault folder for a mistyped --vault
        db = None if v is None and cfg.data_dir is None else _db_path(cfg)
        if db is None:
            check(False, "index: 볼트가 없어 확인할 수 없습니다")
        elif db.exists():
            c = sqlite3.connect(db)
            integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
            n_docs = c.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            c.close()
            check(integrity == "ok",
                  f"index: {db} ({n_docs} docs, integrity={integrity}, "
                  f"{db.stat().st_size // 1024 // 1024}MB)")
        else:
            check(True, f"index: not built yet ({db}) · run `lemory index`")
    except Exception as e:
        check(False, f"index: {e}")

    try:
        c = sqlite3.connect(":memory:")
        c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        c.close()
        check(True, "sqlite FTS5 available")
    except Exception as e:
        check(False, f"sqlite FTS5 missing: {e}")

    try:
        from ..providers import create_client

        client = create_client(cfg)
        t0 = _time.monotonic()
        vec = client.embed(["doctor smoke test"])
        ms = (_time.monotonic() - t0) * 1000
        check(vec.shape[-1] == cfg.active_embed_dim(),
              f"embedder: {cfg.active_embed_model()} ({vec.shape[-1]}d, first embed {ms:.0f}ms)")
        try:
            client.generate("ping", max_output_tokens=1)
            check(True, f"generator: {cfg.active_llm_model()}")
        except Exception as e:
            check(True, f"generator: 없음 (검색은 됨, ask는 불가) · {str(e)[:60]}")
        client.close()
    except Exception as e:
        check(False, f"embedder: {e} · 의미 검색만 꺼진 상태이고 키워드(BM25)+링크 검색·"
                     "기록은 그대로 됩니다 (인터넷 연결 후 lemory index 하면 자동으로 켜짐)")

    ok_all = True
    for ok, label in rows:
        console.print(("[green]✔[/green] " if ok else "[red]✘[/red] ") + _esc(label))
        ok_all = ok_all and ok
    if not ok_all:
        raise typer.Exit(1)


@app.command("backup")
def backup_cmd(
    out: Optional[Path] = typer.Argument(None, help="Output .tar.gz (default: lemory-backup-<date>.tar.gz)"),
    vault: Optional[Path] = typer.Option(None),
):
    """인덱스·설정·사용기록 백업 (.tar.gz).

    노트 자체는 이미 당신의 파일이니 여기 안 담습니다 · 담는 것은 노트가
    아닌 상태들: 검색 인덱스(임베딩 캐시 포함), lemory.toml, note_hits,
    이벤트 타임라인. SQLite 온라인 백업 API로 서버가 켜져 있어도 안전."""
    import sqlite3
    import tarfile
    import tempfile
    from datetime import datetime

    eng = _engine(vault)
    data_dir = eng.cfg.resolved_data_dir()
    out = out or Path(f"lemory-backup-{datetime.now().date().isoformat()}.tar.gz")
    with tempfile.TemporaryDirectory() as td:
        snap = Path(td) / "lemory.db"
        src = sqlite3.connect(eng.store.db_path)
        dst = sqlite3.connect(snap)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
        with tarfile.open(out, "w:gz") as tar:
            tar.add(snap, arcname="lemory.db")
            for extra in data_dir.glob("*.toml"):
                tar.add(extra, arcname=extra.name)
            vault_toml = eng.cfg.resolved_vault() / "lemory.toml"
            if vault_toml.exists():
                tar.add(vault_toml, arcname="vault-lemory.toml")
    console.print(f"[green]backed up[/green] {_esc(str(out))} ({out.stat().st_size//1024} KB)")


@app.command("restore")
def restore_cmd(
    archive: Path = typer.Argument(..., help="Backup .tar.gz from `lemory backup`"),
    vault: Optional[Path] = typer.Option(None),
    force: bool = typer.Option(False, "--force", help="기존 인덱스 덮어쓰기"),
):
    """백업 복원. 기존 lemory.db가 있으면 --force 필요."""
    import tarfile

    from ..config import load_config

    # config-only path resolution: instantiating the engine would CREATE an
    # empty lemory.db and defeat the pre-existing-index check below
    try:
        cfg = load_config(vault=vault)
    except Exception as e:
        _fail(f"설정(lemory.toml)을 읽지 못했습니다: {e}",
              "lemory.toml 문법을 확인하거나 지우고 lemory up <볼트 경로> 로 다시 만드세요")
    if not archive.is_file():
        _fail(f"백업 파일이 없습니다: {archive}", "lemory backup 으로 만든 .tar.gz 경로를 넣으세요")
    if cfg.data_dir is None:
        if cfg.vault is None:
            _fail("볼트가 설정되지 않았습니다.", "lemory restore <백업> --vault <볼트 경로>")
        if not cfg.vault.expanduser().is_dir():
            # never create a vault folder for a mistyped --vault
            _fail(f"볼트 폴더가 없습니다: {cfg.vault.expanduser()}", "경로를 확인하세요")
    data_dir = cfg.resolved_data_dir()
    db = data_dir / "lemory.db"
    if db.exists() and not force:
        console.print("[red]기존 인덱스가 있습니다[/red] · 덮어쓰려면 --force")
        raise typer.Exit(1)
    try:
        tar = tarfile.open(archive, "r:gz")
    except (tarfile.TarError, OSError) as e:
        _fail(f"백업 파일을 열 수 없습니다: {archive} ({e})",
              "lemory backup 으로 만든 .tar.gz 파일인지 확인하세요")
    with tar:
        names = tar.getnames()
        if "lemory.db" not in names:
            console.print("[red]잘못된 백업 파일[/red] (lemory.db 없음)")
            raise typer.Exit(1)
        for m in tar.getmembers():
            # flat archive only — refuse traversal
            if "/" in m.name or m.name.startswith("."):
                continue
            if m.name == "vault-lemory.toml":
                continue  # vault config is the user's file; never clobber silently
            if hasattr(tarfile, "data_filter"):
                # 3.12+ (and patched 3.10/3.11): refuse links/devices/abs paths
                tar.extract(m, data_dir, filter="data")
            else:
                tar.extract(m, data_dir)
    console.print(f"[green]restored[/green] → {_esc(str(data_dir))} (노트 파일은 건드리지 않음)")


@app.command()
def status(vault: Optional[Path] = typer.Option(None)):
    """Show index statistics."""
    from datetime import datetime

    eng = _engine(vault)
    st = eng.status()
    if st.get("last_sync"):
        try:
            st["last_sync"] = datetime.fromtimestamp(float(st["last_sync"])).strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            pass
    console.print_json(json.dumps(st))


@app.command()
def serve(
    vault: Optional[Path] = typer.Option(None),
    host: str = typer.Option("127.0.0.1", help="Bind address. The API has NO auth; "
                             "anything other than 127.0.0.1 exposes read+write to the network."),
    port: int = typer.Option(8377),
    watch: bool = typer.Option(True, help="Keep the index live while serving"),
):
    """서버만 실행 (웹 UI + Obsidian/Claude 백엔드). 이미 색인돼 있을 때 씀 ·
    처음이면 대신 `lemory up`. Run the HTTP API + vault watcher."""
    import uvicorn

    from .http import build_app

    eng = _engine(vault, notices=True)
    v = eng.cfg.resolved_vault()
    again = "lemory serve" + (f" --vault {_q(vault)}" if vault else "")
    if host in ("127.0.0.1", "localhost", "::1", "0.0.0.0", ""):
        _ensure_port(port, v, again=again, host=host)
    _embed_notice(_settle_embed(eng, 3.0))
    if _count_notes(v) == 0:
        console.print("[cyan]ℹ[/cyan] 볼트에 아직 노트가 없어요 · 콘솔의 '빠른 기록'으로 첫 노트를 "
                      "쓰거나 .md 파일을 넣으면 자동으로 색인됩니다.")
    if host not in ("127.0.0.1", "localhost", "::1"):
        if eng.cfg.api_token:
            console.print(f"[yellow]![/yellow] {host} 바인딩 · 원격 요청은 "
                          "Authorization: Bearer <api_token> 필요 (모바일 셋업: docs/GUIDE)")
        else:
            console.print(f"[yellow]![/yellow] {host} 바인딩인데 api_token이 없습니다 · "
                          "원격 요청은 전부 403으로 거부됩니다. lemory.toml에 "
                          "api_token = \"...\" 을 설정하세요.")
    _print_console_url(host, port)
    uvicorn.run(build_app(eng, watch=watch, background_index=True), host=host, port=port)


@app.command()
def mcp(vault: Optional[Path] = typer.Option(None),
        client: str = typer.Option("mcp", help="Name shown in the dashboard timeline (set per app: claude-desktop, cursor, ...)")):
    """Run as an MCP server (stdio) for Claude Desktop / Claude Code."""
    from .mcp import run_mcp

    run_mcp(_engine(vault), client=client)


@app.command()
def enrich(
    vault: Optional[Path] = typer.Option(None),
    max_docs: int = typer.Option(50, help="Notes to enrich in this pass"),
):
    """Optional: LLM entity extraction to densify the graph (uses quota)."""
    eng = _engine(vault)
    eng.index()
    n = eng.enrich_entities(max_docs=max_docs)
    console.print(f"[green]enriched[/green] {n} notes, links now: {eng.store.link_count()}")


@app.command()
def distill(
    vault: Optional[Path] = typer.Option(None),
    folder: str = typer.Option("", help="이 폴더의 세션 노트만 (기본: 전체 chat-import)"),
    out: str = typer.Option("기억요약", help="증류 노트를 쓸 폴더"),
):
    """대화 세션 노트를 팩트시트 노트로 증류합니다 (옵트인, 사후 배치).

    출력은 볼트 안의 평범한 마크다운 노트 · 다른 노트처럼 검색되고, 열어보고,
    지울 수 있습니다. 원본 세션은 절대 수정하지 않으며 출처를 [[위키링크]]로
    남깁니다. 키가 없으면 온디바이스 Gemma로 돕니다."""
    eng = _engine(vault)
    eng.index()
    written = eng.distill(folder=folder, out_folder=out)
    if written:
        console.print(f"[green]distilled[/green] {len(written)} digest note(s):")
        for rel in written[:10]:
            console.print(f"  {rel}")
        if len(written) > 10:
            console.print(f"  … +{len(written) - 10}")
    else:
        console.print("증류할 chat-import 세션 노트가 없습니다.")


@app.command()
def consolidate(
    vault: Optional[Path] = typer.Option(None),
    no_llm: bool = typer.Option(False, "--no-llm",
                                help="LLM 없이 결정적 폴백으로만 (구조는 유지, 서사는 생략)"),
):
    """기억 피라미드 승격: L1 아톰 → L2 장면 노트 → L3 페르소나 노트.

    새 기억(기억요약 팩트·타입 있는 파편)을 장면 노트에 녹이고 페르소나를
    점진 갱신합니다. 커서 기반 증분이라 세션 끝날 때마다 돌려도 됩니다.
    장면 수는 상한(scene_cap)이 있어 새 파일 대신 통합이 기본입니다."""
    eng = _engine(vault)
    eng.index()
    rep = eng.consolidate(use_llm=None if not no_llm else False)
    if rep.atoms == 0:
        console.print("승격할 새 기억 없음 (커서 이후 변경분 0)")
        return
    mode = "LLM" if rep.llm else "결정적 폴백"
    console.print(f"[green]consolidated[/green] 아톰 {rep.atoms}건 ({mode})")
    for rel in rep.scenes_created:
        console.print(f"  [cyan]장면 생성[/cyan] {rel}")
    for rel in rep.scenes_updated:
        console.print(f"  장면 갱신 {rel}")
    if rep.scenes_absorbed:
        console.print(f"  [yellow]상한 도달: {rep.scenes_absorbed}건은 기존 장면에 흡수[/yellow]")
    if rep.persona:
        console.print(f"  [cyan]페르소나 갱신[/cyan] {rep.persona}")


@app.command("skills")
def skills_cmd(
    action: str = typer.Argument("list", help="list | extract"),
    case: str = typer.Option("", "--case", "-c",
                             help="extract: 이 케이스만 (기본: 미해결 0인 모든 케이스)"),
    vault: Optional[Path] = typer.Option(None),
):
    """재사용 스킬 노트(스킬/*.md): 끝난 작업 스레드에서 SKILL 문서를 추출.

    게이트가 핵심이다: 반복되는 작업 클래스가 아니거나, 이 대화를 못 본
    에이전트가 실행할 수 없으면 아무것도 쓰지 않는다 (안 쓰는 게 정답인
    경우가 대부분). LLM 필수 · 판정 없는 추출은 케이스 덤프일 뿐이다."""
    eng = _engine(vault)
    eng.index()
    if action == "extract":
        written = eng.extract_skills(cases=[case] if case else None)
        if not written:
            console.print("추출된 스킬 없음 (게이트 통과 실패 또는 완결된 케이스 없음)")
            return
        for rel in written:
            console.print(f"[green]skill[/green] {rel}")
        return
    rows = eng.skills()
    if not rows:
        console.print("스킬 없음 · lemory skills extract 로 완결된 케이스에서 추출")
        return
    table = Table()
    table.add_column("name")
    table.add_column("case", style="dim")
    table.add_column("path", style="dim")
    for r in rows:
        table.add_row(_esc(r["name"]), _esc(r["case"]) or "-", r["path"])
    console.print(table)


@app.command("daemon")
def daemon_cmd(
    action: str = typer.Argument(..., help="start | stop | status | logs"),
    vault: Optional[Path] = typer.Option(None),
    port: int = typer.Option(8377),
    n: int = typer.Option(50, "--lines", "-n", help="logs: 마지막 몇 줄"),
):
    """서버를 백그라운드 데몬으로 관리합니다 (pidfile·로그·헬스체크 포함).

    `lemory serve`는 포그라운드, `lemory daemon start`는 터미널을 닫아도
    살아 있는 관리형 프로세스입니다. 상태 파일은 데이터 폴더(daemon.pid /
    daemon.log)에 있고, 재부팅 뒤 남은 낡은 pidfile은 자동 정리됩니다."""
    from .. import daemon as dmn

    if action not in ("start", "stop", "status", "logs"):
        _fail(f"알 수 없는 동작: {action}", "lemory daemon start | stop | status | logs")
    eng_cfg = _engine(vault, notices=action == "start").cfg
    data_dir = eng_cfg.resolved_data_dir()

    if action == "start":
        import re

        again = "lemory daemon start" + (f" --vault {_q(vault)}" if vault else "")
        cur = dmn.read_status(data_dir, probe=False)
        if cur.running:
            console.print(f"[green]✔ 데몬이 이미 실행 중입니다[/green] · pid {cur.pid} "
                          "(상태: lemory daemon status)")
            _print_console_url("127.0.0.1", cur.port or port, foreground=False)
            return
        _ensure_port(port, eng_cfg.resolved_vault(), again=again)
        try:
            st = dmn.start(data_dir, eng_cfg.vault, port=port)
        except RuntimeError as e:
            msg = str(e)
            m = re.search(r"already running \(pid (\d+)\)", msg)
            if m:
                console.print(f"[green]✔ 데몬이 이미 실행 중입니다[/green] · pid {m.group(1)}")
                _print_console_url("127.0.0.1", port, foreground=False)
                return
            m = re.search(r"port (\d+) is already in use by another process \(pid (-?\d+)\)", msg)
            if m:
                settle = time.time() + 4.0   # the terminated child needs a moment
                while _port_busy(port) and time.time() < settle:
                    time.sleep(0.25)
                if not _port_busy(port):
                    # free before, briefly taken, free again: a transient
                    # holder (daemon.py now adopts its own launcher child by
                    # pid/ppid, so this is no longer the venv-launcher case)
                    _fail(f"포트 {port}를 잠시 다른 프로세스가 쓰고 있었는데 지금은 비었습니다.",
                          f"다시 시도하세요: {again} (계속되면 포그라운드로: lemory serve"
                          + (f" --vault {_q(vault)}" if vault else "") + f" --port {port})")
                _fail(f"포트 {m.group(1)}를 다른 프로세스(pid {m.group(2)})가 쓰고 있습니다.",
                      f"{again} --port {_free_port(port)}")
            m = re.search(r"server exited during startup \(code (-?\d+)\)\.?\n?(.*)", msg, re.S)
            if m:
                console.print(f"[red]✘[/red] 서버가 시작하다 멈췄습니다 (종료 코드 {m.group(1)}). "
                              "로그 끝부분:")
                console.print(m.group(2).strip(), markup=False)
                _fail("데몬을 시작하지 못했습니다.",
                      "위 로그를 확인하세요 · 전체 로그: lemory daemon logs")
            _fail(f"데몬을 시작하지 못했습니다: {msg}", "lemory daemon logs 로 로그를 확인하세요")
        if st.healthy:
            console.print(f"[green]✔ 데몬 시작[/green] pid {st.pid} · 콘솔·MCP·프록시 준비됨")
        else:
            console.print(f"[yellow]시작됨(pid {st.pid})[/yellow] · 아직 준비 중일 수 "
                          f"있어요. `lemory daemon status`로 확인하세요")
        _print_console_url("127.0.0.1", st.port or port, foreground=False)
        console.print("  [dim]끄기: lemory daemon stop[/dim]")
        return
    if action == "stop":
        stopped = dmn.stop(data_dir)
        console.print("[green]✔ 데몬 종료[/green]" if stopped
                      else "실행 중인 데몬 없음")
        return
    if action == "status":
        st = dmn.read_status(data_dir)
        if st.running:
            health = ("[green]healthy[/green]" if st.healthy
                      else "[yellow]응답 없음 (색인 중?)[/yellow]")
            up = f" · {int(time.time() - st.started_at)}s up" if st.started_at else ""
            console.print(f"[green]●[/green] pid {st.pid} · port {st.port} · {health}{up}")
        elif st.stale_pidfile:
            dmn.clean_stale(data_dir)
            console.print("[yellow]○ 죽은 pidfile 정리함[/yellow] · 실행 중 아님")
        else:
            console.print("○ 실행 중 아님 · lemory daemon start")
        return
    if action == "logs":
        console.print(dmn.logs(data_dir, n=n), markup=False)
        return
    console.print(f"[red]알 수 없는 동작:[/red] {action} (start | stop | status | logs)")
    raise typer.Exit(1)


@app.command()
def persona(vault: Optional[Path] = typer.Option(None)):
    """현재 페르소나 노트(L3)를 출력합니다."""
    eng = _engine(vault)
    body = eng.persona(max_chars=4000)
    if body:
        console.print(body, markup=False)
    else:
        console.print("페르소나 노트 없음 · lemory consolidate 로 생성됩니다")


# ---- second brain: today / capture / import / review --------------------

def _fresh(eng) -> None:
    """Incremental sync before a one-shot read · never waits on a model
    download and never aborts the command (stale beats nothing)."""
    try:
        with console.status("색인 확인 중..."):
            eng.index(embed_wait=0)
    except Exception as e:
        console.print(f"[yellow]![/yellow] 색인 갱신 실패 ({_esc(type(e).__name__)}) · "
                      "마지막 색인 기준으로 보여줍니다")


def _brain_call(fn, *a, **kw):
    """Engine verb → result, or a Korean error line + exit code 1/2."""
    try:
        return fn(*a, **kw)
    except FileNotFoundError as e:
        _fail(f"찾을 수 없습니다: {e}")
    except ValueError as e:  # BrainError / importer errors carry Korean text
        _fail(str(e))


@app.command("today")
def today_cmd(
    date: str = typer.Option("", "--date", "-d", help="YYYY-MM-DD (기본: 오늘)"),
    open_daily: bool = typer.Option(False, "--open", help="오늘 일지 노트를 만들고(있으면 그대로) 경로 출력"),
    vault: Optional[Path] = typer.Option(None),
):
    """오늘 브리핑: 열린 일, 지난 오늘, 다시 볼 노트, 최근 AI 기록, 처리할 것."""
    eng = _engine(vault)
    _fresh(eng)
    if open_daily:
        r = _brain_call(eng.open_daily, date or None, client="cli")
        verb = "만들었습니다" if r["created"] else "이미 있습니다"
        console.print(f"[green]✔[/green] 일지 {verb}: {_esc(r['path'])}")
        console.print(str(eng.safe_path(r["path"])), markup=False, soft_wrap=True)
        return
    t = _brain_call(eng.today, date or None)
    b = t["briefing"]
    c = b["counts"]
    console.print(f"[bold]📅 {t['date']} ({t['weekday']})[/bold]  "
                  f"[dim]받은함 {c['inbox']} · 복습 {c['review_due']} · 승인 대기 {c['pending']}"
                  f" · 충돌 {c['conflicts']}[/dim]")
    d = t["daily"]
    console.print(f"  일지: {_esc(d['path'])} " + ("" if d["exists"]
                  else "[dim](아직 없음 · lemory today --open)[/dim]"))

    def section(title: str, rows: list, fmt) -> None:
        if not rows:
            return
        console.print(f"\n[bold]{title}[/bold]")
        for r in rows:
            console.print("  " + fmt(r), soft_wrap=True)

    kinds = {"task": "☐", "error": "⚠", "case": "▸"}
    section("열린 일", b["open_loops"][:10],
            lambda r: f"{kinds.get(r['kind'], '·')} {_esc(r['text'])}  "
                      f"[dim]{_esc(r.get('title') or '')}[/dim]")
    section("지난 오늘", b["on_this_day"],
            lambda r: f"[cyan]{_esc(r['label'])}[/cyan] {_esc(r['title'])}  "
                      f"[dim]{_esc(r.get('snippet') or '')[:80]}[/dim]")
    section("다시 볼 만한 노트", b["resurfaced"],
            lambda r: f"{_esc(r['title'])}  [dim]{_esc(r.get('reason') or '')}[/dim]")
    section("최근 AI가 쓴 기록", b["recent_ai_writes"][:8],
            lambda r: f"{_esc(r['title'])}  [dim]{_esc(str(r.get('client') or ''))}[/dim]")
    if not any((b["open_loops"], b["on_this_day"], b["resurfaced"], b["recent_ai_writes"])):
        console.print("\n[dim]오늘은 조용하네요 · lemory capture \"떠오른 생각\"으로 시작해 보세요.[/dim]")


@app.command("capture")
def capture_cmd(
    text: str = typer.Argument("", help="기록할 내용 ('-'이면 표준입력)"),
    url: str = typer.Option("", "--url", "-u", help="웹 페이지를 본문째 받은함에 저장"),
    title: str = typer.Option("", "--title", "-t"),
    tag: list[str] = typer.Option([], "--tag", help="태그 (여러 번 가능)"),
    vault: Optional[Path] = typer.Option(None),
):
    """받은함에 빠르게 기록합니다 (텍스트 또는 --url 웹 클립)."""
    import sys

    if text == "-":
        text = sys.stdin.read()
    if not text.strip() and not url.strip():
        _fail("기록할 내용이 없습니다.", 'lemory capture "내용"  또는  lemory capture --url https://...')
    eng = _engine(vault)
    with console.status("저장 중..." if not url else "페이지 가져오는 중..."):
        r = _brain_call(eng.capture, text=text, url=url, title=title, tags=list(tag),
                        source="web" if url and not text else "quick", client="cli")
    console.print(f"[green]✔[/green] 받은함에 저장: {_esc(r['path'])}")
    if url and not r.get("fetched"):
        console.print(f"[yellow]![/yellow] 본문을 못 가져와 북마크로 저장했어요"
                      + (f" · {_esc(r['error'])}" if r.get("error") else ""))
    s = r.get("suggest") or {}
    hints = []
    if s.get("folder"):
        hints.append(f"폴더 → {_esc(s['folder'])}")
    if s.get("tags"):
        hints.append("태그 → " + ", ".join(_esc(x) for x in s["tags"][:5]))
    if s.get("links"):
        hints.append("관련 → " + ", ".join(_esc(x["title"]) for x in s["links"][:3]))
    if hints:
        console.print("  [dim]제안: " + " · ".join(hints) + "[/dim]", soft_wrap=True)
    for dup in (s.get("duplicates") or [])[:2]:
        console.print(f"  [yellow]비슷한 노트 있음:[/yellow] {_esc(dup['title'])} "
                      f"[dim]({_esc(dup['path'])})[/dim]", soft_wrap=True)


import_app = typer.Typer(help="외부 데이터 가져오기: 카카오톡 대화, 한글(HWPX) 문서, 텍스트 파일.",
                         no_args_is_help=True)
app.add_typer(import_app, name="import")

_MAX_IMPORT_BYTES = 200 * 1024 * 1024


def _read_input_file(path: Path) -> bytes:
    p = path.expanduser()
    if not p.is_file():
        _fail(f"파일이 없습니다: {p}", "경로를 확인하세요 (공백이 있으면 따옴표로 감싸기)")
    try:
        if p.stat().st_size > _MAX_IMPORT_BYTES:
            _fail(f"파일이 너무 큽니다 (최대 200MB): {p}")
        return p.read_bytes()
    except OSError as e:
        _fail(f"파일을 읽을 수 없습니다: {p} ({e.strerror or e})")


@import_app.command("kakao")
def import_kakao_cmd(
    file: Path = typer.Argument(..., help="카카오톡 '대화 내보내기' 파일 (.txt / .csv)"),
    room: str = typer.Option("", "--room", help="방 이름 (기본: 파일 머리말에서)"),
    me: str = typer.Option("", "--me", help="내 대화명 · '나'로 표시"),
    dry_run: bool = typer.Option(False, "--dry-run", help="쓰지 않고 미리보기만"),
    vault: Optional[Path] = typer.Option(None),
):
    """카카오톡 대화를 날짜별 노트로 가져옵니다 (다시 가져와도 중복 없음)."""
    data = _read_input_file(file)
    eng = _engine(vault)
    _fresh(eng)
    with console.status("대화 읽는 중..."):
        r = _brain_call(eng.import_kakao, data, room=room, me=me, dry_run=dry_run, client="cli")
    head = "[cyan]미리보기[/cyan]" if r["dry_run"] else "[green]✔ 가져옴[/green]"
    console.print(f"{head} {_esc(r['room'])} · 메시지 {r['messages']}개 · {r['days']}일 "
                  f"({r['date_from']} ~ {r['date_to']}) · 참여 {len(r['participants'])}명")
    table = Table(show_edge=False)
    table.add_column("날짜")
    table.add_column("메시지", justify="right")
    table.add_column("노트", style="dim")
    for n in r["notes"][:40]:
        table.add_row(n["date"], str(n["messages"]), _esc(n["path"]))
    console.print(table)
    if len(r["notes"]) > 40:
        console.print(f"  … +{len(r['notes']) - 40}일")
    if not r["dry_run"]:
        extra = []
        if r.get("unchanged"):
            extra.append(f"변경 없음 {r['unchanged']}")
        if r.get("skipped"):
            extra.append(f"직접 고친 노트라 건너뜀 {r['skipped']}")
        console.print(f"  새로 쓰거나 갱신한 노트 {r['written']}개"
                      + (" · " + " · ".join(extra) if extra else ""))


@import_app.command("file")
def import_file_cmd(
    file: Path = typer.Argument(..., help=".hwpx / .hwp / .txt / .md 파일"),
    vault: Optional[Path] = typer.Option(None),
):
    """문서를 받은함 노트로 가져옵니다 (원본은 받은함/첨부에 보관)."""
    data = _read_input_file(file)
    eng = _engine(vault)
    with console.status("문서 변환 중..."):
        r = _brain_call(eng.import_file, file.name, data, client="cli")
    console.print(f"[green]✔[/green] 받은함에 저장: {_esc(r['path'])} "
                  f"[dim]({r['kind']} · {r['chars']}자)[/dim]")
    if r.get("original"):
        console.print(f"  원본 보관: {_esc(r['original'])}", soft_wrap=True)


_GRADE_KEYS = {"1": "again", "2": "hard", "3": "good", "4": "easy",
               "again": "again", "hard": "hard", "good": "good", "easy": "easy"}


@app.command("review")
def review_cmd(
    limit: int = typer.Option(20, "--limit", "-n"),
    go: bool = typer.Option(False, "--go", "-g", help="카드를 하나씩 보며 바로 채점"),
    grade: str = typer.Option("", "--grade", help="PATH=again|hard|good|easy 로 한 장 채점"),
    track: str = typer.Option("", "--track", help="이 노트를 복습 카드로 추가"),
    untrack: str = typer.Option("", "--untrack", help="이 노트를 복습에서 빼기"),
    vault: Optional[Path] = typer.Option(None),
):
    """복습 대기열: 승인 대기 · 충돌 · 깨진 링크 · 간격 반복 회상 카드."""
    eng = _engine(vault)
    if track or untrack:
        r = _brain_call(eng.review_track, track or untrack, on=bool(track), client="cli")
        console.print(f"[green]✔[/green] {_esc(r['path'])} · "
                      + ("복습에 추가" if r["tracked"] else "복습에서 뺌"))
        return
    if grade:
        path, _, g = grade.rpartition("=")
        if not path or g.strip().lower() not in _GRADE_KEYS:
            _fail("형식: --grade \"노트경로.md=good\" (again|hard|good|easy)")
        r = _brain_call(eng.review_grade, path.strip(), _GRADE_KEYS[g.strip().lower()], client="cli")
        console.print(f"[green]✔[/green] {_esc(r['path'])} · 다음 복습 "
                      f"{r['interval_days']}일 뒤")
        return
    _fresh(eng)
    q = _brain_call(eng.review, limit=limit)
    c = q["counts"]
    console.print(f"[bold]복습[/bold]  회상 {c['recall']} · 승인 대기 {c['approvals']} · "
                  f"충돌 {c['conflicts']} · 깨진 링크 {c['broken_links']}")
    cards = q["recall"]
    if not cards:
        console.print("[dim]지금 복습할 카드가 없어요.[/dim]")
        return
    if not go:
        for r in cards:
            label = r.get("type") or ("기억" if r["kind"] == "memory" else "노트")
            console.print(f"  [cyan]{_esc(label)}[/cyan] {_esc(r['title'])}  "
                          f"[dim]{_esc(r['path'])}[/dim]", soft_wrap=True)
        console.print("\n[dim]하나씩 채점: lemory review --go[/dim]")
        return
    done = 0
    for r in cards:
        console.rule(_esc(r["title"]))
        console.print(r.get("snippet") or "", markup=False, soft_wrap=True)
        try:
            ans = typer.prompt("기억나나요? 1 다시 · 2 어려움 · 3 좋음 · 4 쉬움 · s 건너뛰기 · q 끝",
                               default="3")
        except _ABORT:
            break
        ans = ans.strip().lower()
        if ans in ("q", "quit"):
            break
        if ans not in _GRADE_KEYS:
            continue
        g = _brain_call(eng.review_grade, r["path"], _GRADE_KEYS[ans], client="cli")
        done += 1
        console.print(f"  [dim]→ {g['interval_days']}일 뒤 다시[/dim]")
    console.print(f"[green]✔[/green] {done}장 채점했습니다.")


if __name__ == "__main__":
    app()
