"""Daemon lifecycle: pidfile hygiene, status, stop semantics (offline)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from lemory import daemon as dmn


def test_no_pidfile_means_not_running(tmp_path):
    st = dmn.read_status(tmp_path, probe=False)
    assert not st.running and not st.stale_pidfile


def test_stale_pidfile_is_detected_not_trusted(tmp_path):
    """A pidfile surviving a crash/reboot must read as stale, never as
    running · trusting it would make `daemon start` refuse forever."""
    (tmp_path / "daemon.pid").write_text("999999999")
    st = dmn.read_status(tmp_path, probe=False)
    assert not st.running and st.stale_pidfile

    (tmp_path / "daemon.pid").write_text("not-a-pid")
    st = dmn.read_status(tmp_path, probe=False)
    assert not st.running and st.stale_pidfile

    dmn.clean_stale(tmp_path)
    assert not (tmp_path / "daemon.pid").exists()


def test_live_pid_reads_as_running(tmp_path):
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        (tmp_path / "daemon.pid").write_text(str(proc.pid))
        (tmp_path / "daemon.json").write_text(json.dumps({"port": 1}))
        st = dmn.read_status(tmp_path, probe=False)
        assert st.running and st.pid == proc.pid and st.port == 1
    finally:
        proc.kill()
        proc.wait()


def test_stop_terminates_and_cleans(tmp_path):
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (tmp_path / "daemon.pid").write_text(str(proc.pid))
    assert dmn.stop(tmp_path) is True
    proc.wait(timeout=5)
    assert not (tmp_path / "daemon.pid").exists()
    assert dmn.stop(tmp_path) is False          # second stop: nothing to do


def test_start_surfaces_startup_failure_with_log_tail(tmp_path, monkeypatch):
    """A server that dies during startup must raise with the log tail in the
    message · 'go find the log yourself' is not a product."""
    real_popen = subprocess.Popen

    def fake_popen(cmd, **kw):
        return real_popen([sys.executable, "-c",
                           "import sys; print('boom: vault missing'); sys.exit(3)"],
                          **kw)

    monkeypatch.setattr(dmn.subprocess, "Popen", fake_popen)
    with pytest.raises(RuntimeError) as e:
        dmn.start(tmp_path, vault=None, port=59999, wait_seconds=10)
    assert "boom: vault missing" in str(e.value)
    assert not (tmp_path / "daemon.pid").exists()   # no corpse left behind


def _sleeper(real_popen):
    def fake_popen(cmd, **kw):
        return real_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kw)
    return fake_popen


def test_start_adopts_server_behind_a_launcher(tmp_path, monkeypatch):
    """On Windows a venv's python.exe is a launcher whose *child* serves, so
    /health reports another pid with our Popen pid as its parent. That is our
    server, not a stranger · found live: every venv `daemon start` failed."""
    spawned = []
    real_popen = subprocess.Popen

    def fake_popen(cmd, **kw):
        spawned.append(_sleeper(real_popen)(cmd, **kw))
        return spawned[-1]

    monkeypatch.setattr(dmn.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(dmn, "_probe_pid", lambda port: (424242, spawned[-1].pid))
    try:
        st = dmn.start(tmp_path, vault=None, port=59998, wait_seconds=10)
        assert st.running and st.healthy and st.pid == spawned[-1].pid
        assert (tmp_path / "daemon.pid").read_text() == str(spawned[-1].pid)
    finally:
        for p in spawned:
            p.kill()
            p.wait()


def test_start_still_rejects_a_stranger_on_the_port(tmp_path, monkeypatch):
    spawned = []
    real_popen = subprocess.Popen

    def fake_popen(cmd, **kw):
        spawned.append(_sleeper(real_popen)(cmd, **kw))
        return spawned[-1]

    monkeypatch.setattr(dmn.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(dmn, "_probe_pid", lambda port: (424242, 424241))
    try:
        with pytest.raises(RuntimeError) as e:
            dmn.start(tmp_path, vault=None, port=59997, wait_seconds=10)
        assert "already in use" in str(e.value) and "424242" in str(e.value)
        assert not (tmp_path / "daemon.pid").exists()
    finally:
        for p in spawned:
            p.kill()
            p.wait()
