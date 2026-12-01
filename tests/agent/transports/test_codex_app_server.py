"""Invariants for CodexAppServerClient's transport-loss contract (#87433, #83127).

Bare clients are built via ``object.__new__`` with a mocked, inert subprocess:
pure in-memory queue/pipe logic, no real process.
"""

from __future__ import annotations

import io
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from agent.transports.codex_app_server import (
    CodexAppServerClient, CodexAppServerError, CodexAppServerTransportError,
)


def _bare_client() -> CodexAppServerClient:
    client = object.__new__(CodexAppServerClient)
    client._closed = False
    client._pending = {}
    client._pending_lock = threading.Lock()
    client._next_id = 1
    client._proc = Mock(stdin=None, terminate=Mock(), kill=Mock(), wait=Mock(return_value=0))
    return client


def test_close_fails_in_flight_request_immediately():
    """#87433: close() on another thread must unblock request() with a transport error,
    not leave it riding out its own per-call timeout."""
    client = _bare_client()
    client._send = Mock()
    outcome: dict = {}

    def blocked():
        start = time.monotonic()
        with pytest.raises(CodexAppServerTransportError) as info:
            client.request("turn/start", {}, timeout=10.0)
        outcome["elapsed"] = time.monotonic() - start
        outcome["err"] = info.value

    t = threading.Thread(target=blocked)
    t.start()
    time.sleep(0.05)
    client.close()
    t.join(timeout=5)
    assert not t.is_alive()
    assert outcome["elapsed"] < 2.0
    assert "clos" in str(outcome["err"])
    assert client._pending == {}


def test_write_failure_raises_transport_error_and_drops_pending():
    """#83127: a torn-down stdin surfaces as CodexAppServerTransportError (a CodexAppServerError,
    never a bare RuntimeError) and leaves no orphaned pending slot behind."""
    client = _bare_client()
    client._proc = Mock()
    client._proc.stdin.write.side_effect = BrokenPipeError(32, "Broken pipe")
    with pytest.raises(CodexAppServerTransportError) as info:
        client.request("turn/start", {}, timeout=1.0)
    assert isinstance(info.value, CodexAppServerError)
    assert client._pending == {}


def test_stdout_eof_fails_in_flight_request_promptly():
    """Losing the app-server (stdout EOF) must fail a blocked request() with a transport
    error right away rather than letting it ride out its per-call timeout; the later
    close() -> _fail_pending_requests must stay a harmless no-op."""
    client = _bare_client()
    client._send = Mock()
    read_end, write_end = os.pipe()
    client._proc.stdout = os.fdopen(read_end, "rb")
    outcome: dict = {}

    def blocked():
        start = time.monotonic()
        with pytest.raises(CodexAppServerTransportError) as info:
            client.request("turn/start", {}, timeout=10.0)
        outcome["elapsed"] = time.monotonic() - start
        outcome["err"] = info.value

    reader = threading.Thread(target=client._read_stdout)
    reader.start()
    t = threading.Thread(target=blocked)
    t.start()
    time.sleep(0.05)
    os.close(write_end)  # codex died: stdout hits EOF mid-request
    t.join(timeout=5)
    reader.join(timeout=5)
    assert not t.is_alive() and not reader.is_alive()
    assert outcome["elapsed"] < 2.0
    assert "stdout closed" in str(outcome["err"])
    assert client._pending == {}
    client._fail_pending_requests("codex app-server client is closing")  # idempotent
    client._proc.stdout.close()


# --- Kanban sandbox default writable root (rm-091: profile-aware, HX001 seam) ---

class _FakeProc:
    stdin = io.BytesIO()
    stdout = io.BytesIO()  # empty stream: reader threads terminate immediately
    stderr = io.BytesIO()
    pid = 424242

    def poll(self) -> int | None:
        return None

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> int:
        return 0


def _spawn_client_capturing_cmd(monkeypatch, spawn_env: dict[str, str]) -> list[str]:
    """Run CodexAppServerClient.__init__ for a dispatcher-owned kanban worker with
    Popen patched out; return the argv the codex binary would have received."""
    from agent.transports import codex_app_server as mod

    monkeypatch.setattr(mod, "hermes_subprocess_env", lambda *a, **k: dict(spawn_env))
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.delenv("HERMES_KANBAN_DB", raising=False)
    monkeypatch.delenv("HERMES_KANBAN_ROOT", raising=False)
    monkeypatch.delenv("HERMES_DELEGATED_CHILD_CONTEXT", raising=False)
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t-rm091")
    captured: dict[str, Any] = {}

    def _fake_popen(cmd, **kwargs):
        captured["cmd"] = list(cmd)
        return _FakeProc()

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    CodexAppServerClient(codex_bin="codex")
    return captured["cmd"]


def test_kanban_default_root_is_profile_aware_when_spawn_env_lacks_hermes_home(monkeypatch, tmp_path):
    """Without HERMES_HOME in the child env, the sandbox writable root must follow the
    owning profile's bound home (get_hermes_home()), never the literal ~/.hermes —
    otherwise a profile-scoped worker gets workspace-write on the launch profile's
    kanban board (HX001 cross-profile leak; rm-091)."""
    profile_home = tmp_path / "profile-A"
    monkeypatch.setattr("hermes_constants.get_hermes_home", lambda: profile_home)
    cmd = _spawn_client_capturing_cmd(monkeypatch, {"PATH": "/usr/bin"})
    joined = " ".join(cmd)
    assert f'sandbox_workspace_write.writable_roots=["{profile_home}/kanban"]' in joined
    assert "~/.hermes" not in joined


def test_kanban_default_root_prefers_spawn_env_hermes_home(monkeypatch, tmp_path):
    """An explicit HERMES_HOME in the child env wins over the parent's profile binding:
    a worker re-homed by its dispatcher must fence onto its own board (pin the
    pre-existing fencing semantics so the rm-091 fix cannot regress them)."""
    child_home = tmp_path / "child-home"
    monkeypatch.setattr("hermes_constants.get_hermes_home", lambda: tmp_path / "elsewhere")
    cmd = _spawn_client_capturing_cmd(monkeypatch, {"HERMES_HOME": str(child_home)})
    joined = " ".join(cmd)
    assert f'sandbox_workspace_write.writable_roots=["{child_home}/kanban"]' in joined
