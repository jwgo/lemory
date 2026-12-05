"""Daemon lifecycle: run the Lemory server as a managed background process.

`lemory serve` is the foreground server. This module is the layer around it
that a shipped product needs: start it detached, know whether it is alive,
stop it cleanly, read its logs · without the user learning nohup/pkill.

    lemory daemon start [--port 8377]
    lemory daemon status
    lemory daemon logs [-n 50]
    lemory daemon stop

State lives next to the index (data_dir): `daemon.pid`, `daemon.log`,
`daemon.json` (port + started_at). The pidfile is authoritative only
together with a liveness check · a stale pidfile after a crash or reboot is
detected (the pid is gone, or belongs to a different process) and cleaned
up rather than trusted.
"""

from __future__ import annotations
from .textio import read_text_any

import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


def _paths(data_dir: Path) -> tuple[Path, Path, Path]:
    return data_dir / "daemon.pid", data_dir / "daemon.log", data_dir / "daemon.json"


_WINDOWS = os.name == "nt"


def _pid_alive_windows(pid: int) -> bool:
    """Windows has no signal 0: `os.kill(pid, 0)` there is TerminateProcess,
    so a liveness *probe* would kill the daemon it is asking about. Ask the
    kernel instead · a process whose handle still opens but has an exit code
    (a just-terminated child the parent hasn't reaped) counts as dead."""
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def _pid_alive(pid: int) -> bool:
    """Is this pid a live process we may signal? (kill 0 probes without
    sending). EPERM would mean "alive but not ours" · treat as not-ours-dead
    since we only ever manage daemons we spawned as the same user."""
    if pid <= 0 or pid > 0x7FFFFFFF:
        return False
    if _WINDOWS:
        return _pid_alive_windows(pid)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    except OverflowError:
        return False


@dataclass
class DaemonStatus:
    running: bool
    pid: int | None = None
    port: int | None = None
    started_at: float | None = None
    stale_pidfile: bool = False   # a pidfile existed but the process is gone
    healthy: bool | None = None   # /status probe result (None = not probed)


def read_status(data_dir: Path, probe: bool = True) -> DaemonStatus:
    pidfile, _, metafile = _paths(data_dir)
    if not pidfile.is_file():
        return DaemonStatus(running=False)
    try:
        pid = int(pidfile.read_text(encoding="utf-8", errors="replace").strip())
    except (ValueError, OSError):
        return DaemonStatus(running=False, stale_pidfile=True)
    if not _pid_alive(pid):
        return DaemonStatus(running=False, pid=pid, stale_pidfile=True)
    meta: dict = {}
    if metafile.is_file():
        try:
            meta = json.loads(metafile.read_text(encoding="utf-8", errors="replace"))
        except (json.JSONDecodeError, OSError):
            pass
    st = DaemonStatus(running=True, pid=pid, port=meta.get("port"),
                      started_at=meta.get("started_at"))
    if probe and st.port:
        st.healthy = _probe(st.port)
    return st


def _probe_pid(port: int, timeout: float = 2.0) -> "tuple[int, int] | None":
    """(pid, parent pid) the /health responder reports, or None when
    unreachable. Lets start() distinguish 'our server came up' from 'a
    stranger already owns this port' · found live: a stale daemon on the port
    made start() report success while the new process had died on bind.

    The parent pid matters on Windows: a venv's Scripts\\python.exe is a
    launcher that runs the real interpreter as a child, so the pid Popen
    gave us is the responder's *parent* · found live: every `daemon start`
    from a venv/uv/pipx install was rejected as a stranger."""
    import json as _json
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=timeout) as r:
            body = _json.loads(r.read().decode())
        return int(body.get("pid", -1)), int(body.get("ppid", -1))
    except Exception:
        return None


def _probe(port: int, timeout: float = 2.0) -> bool:
    import urllib.request

    # ProxyHandler({}) bypasses HTTP(S)_PROXY env vars: this is a loopback
    # probe, and corporate/proxy environments would otherwise route
    # 127.0.0.1 through a proxy that can't reach it · found live, not in
    # theory: the daemon looked dead while uvicorn was up.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def clean_stale(data_dir: Path) -> None:
    pidfile, _, metafile = _paths(data_dir)
    pidfile.unlink(missing_ok=True)
    metafile.unlink(missing_ok=True)


def start(data_dir: Path, vault: Path | None, port: int = 8377,
          wait_seconds: float = 30.0) -> DaemonStatus:
    """Spawn `lemory serve` detached, logging to daemon.log, and wait until
    /health answers (or the process dies · in which case the log tail is in
    the raised error, because "it didn't start, go find the log yourself" is
    not a product)."""
    st = read_status(data_dir, probe=False)
    if st.running:
        raise RuntimeError(f"already running (pid {st.pid})")
    if st.stale_pidfile:
        clean_stale(data_dir)

    data_dir.mkdir(parents=True, exist_ok=True)
    pidfile, logfile, metafile = _paths(data_dir)

    cmd = [sys.executable, "-m", "lemory", "serve", "--port", str(port)]
    if vault:
        cmd += ["--vault", str(vault)]
    with open(logfile, "ab") as lf:
        lf.write(f"\n--- daemon start {time.strftime('%F %T')} ---\n".encode())
        # detach so the server survives the CLI's terminal closing: a new
        # session on POSIX; on Windows a new process group with no console
        # (start_new_session is a no-op there and Ctrl+C would still reach it)
        detach: dict = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
            if _WINDOWS else {"start_new_session": True}
        )
        proc = subprocess.Popen(
            cmd, stdout=lf, stderr=lf, stdin=subprocess.DEVNULL, **detach,
        )
    pidfile.write_text(str(proc.pid), encoding="utf-8")
    metafile.write_text(json.dumps(
        {"port": port, "started_at": time.time(), "vault": str(vault or "")}), encoding="utf-8")

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if proc.poll() is not None:  # died during startup
            tail = _tail(logfile, 12)
            clean_stale(data_dir)
            raise RuntimeError(
                f"server exited during startup (code {proc.returncode}).\n{tail}")
        probed = _probe_pid(port)
        if probed is not None:
            got, got_parent = probed
            if proc.pid not in (got, got_parent):
                # someone else answers on this port · our process is (or will
                # be) dead on bind. Fail loudly instead of adopting a stranger.
                try:
                    proc.terminate()
                except OSError:
                    pass
                clean_stale(data_dir)
                raise RuntimeError(
                    f"port {port} is already in use by another process "
                    f"(pid {got}). Stop it or pick another port "
                    f"(lemory daemon start --port <n>).")
            return DaemonStatus(running=True, pid=proc.pid, port=port,
                                started_at=time.time(), healthy=True)
        time.sleep(0.5)
    # alive but not answering yet (huge first index): report, don't kill
    return DaemonStatus(running=True, pid=proc.pid, port=port,
                        started_at=time.time(), healthy=False)


def stop(data_dir: Path, wait_seconds: float = 15.0) -> bool:
    """SIGTERM, wait for exit, escalate to SIGKILL only past the deadline.
    Returns True if a process was stopped."""
    st = read_status(data_dir, probe=False)
    if not st.running:
        if st.stale_pidfile:
            clean_stale(data_dir)
        return False
    assert st.pid is not None
    # On Windows SIGTERM is TerminateProcess (there is no graceful signal for
    # a console-less process and no SIGKILL to escalate to) · the WAL journal
    # is what makes an abrupt stop safe on either OS.
    try:
        os.kill(st.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass  # raced with its own exit
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if not _pid_alive(st.pid):
            clean_stale(data_dir)
            return True
        time.sleep(0.3)
    try:  # last resort · WAL keeps the DB safe
        os.kill(st.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except (ProcessLookupError, PermissionError, OSError):
        pass
    clean_stale(data_dir)
    return True


def _tail(logfile: Path, n: int) -> str:
    try:
        lines = read_text_any(logfile).splitlines()
        return "\n".join(lines[-n:])
    except OSError:
        return "(no log)"


def logs(data_dir: Path, n: int = 50) -> str:
    _, logfile, _ = _paths(data_dir)
    return _tail(logfile, n)
