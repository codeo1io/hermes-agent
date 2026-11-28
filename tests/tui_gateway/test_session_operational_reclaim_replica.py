"""Seeded-store scan replica — the D-level contract of finding 34ce45cd2093.

One store, every violation shape the deployed maestro session-state probe counts, plus live
negatives, then ONE tick of both reclaim passes and the probe's own counter arithmetic over what
remains. The probe's counters are transcribed verbatim from the deployed collector
(``/work/projects/maestro/src/maestro/context.py::ContextCollectors.session``, source
``hermes-session-db``; engineering context
``~/.local/state/maestro/engineering-context/17c8f831989d3466b4f2c563.json``):

* ``expired_turn_leases`` = ``COUNT(*) FROM session_turn_leases WHERE expires_at < now`` —
  ANY expired row, no grace (freshness of the SCAN is 180 s; the DB state itself is counted
  as-is);
* ``stale_gateway_heartbeats`` = every ``gateway_heartbeats`` row with
  ``last_heartbeat < now - 180``;
* ``failures = expired_turn_leases + len(stale_gateway_heartbeats) + ...`` (the delegation and
  delivery terms are outside this store's seed — nothing else writes them here, so they stay 0
  by construction).

The violation shapes seeded (finding 34ce45cd2093 lineage, live observations 2026-11-24..28):

* the 2026-11-28 cron-lease residue (R6/D3): an expired ``session_turn_leases`` row whose
  holder names THIS process's pid — a turn thread that died/wedged without releasing, invisible
  to the kernel pid proof, retired by the registry predicate;
* the dead-holder lease: expired mid-grace, holder pid genuinely reaped — the kernel rule;
* the dead-gateway heartbeat row (the Nov-27 shape): a RECENT ``last_heartbeat`` on a dead pid
  — the pid fence reclaims it at any freshness, the staleness counter never even sees it;
* live negatives that must survive: a fresh own-shaped heartbeat row (this process's pid,
  alive-and-owner-shaped) and an unexpired lease row of this process (outside every rule —
  ``expires_at >= now``, so the sweep's candidate pass never even selects it).

Asserted per-call, never wall-clock: one reclaim pass + one sweep call retire exactly the three
bad rows; the probe-replica counters then read zero; a second tick of both passes is idempotent
(still zero, survivors intact)."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time

import psutil
import pytest


def _reaped_pid() -> int:
    """A genuinely dead, already-reaped local PID."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=30)
    assert not psutil.pid_exists(proc.pid), "reaped pid unexpectedly reused"
    return proc.pid


@pytest.fixture
def store(tmp_path):
    """A Persistence handle on a temp home's store — the same handle shape the gateway's
    ``_get_db()`` opens, so both ``.coordination`` (the sweep) and ``.maintenance`` (the
    heartbeat verbs) ride it. The store file is ``<tmp_path>/state.db``."""
    from persistence_assembly import open_persistence, profile_scope

    handle = open_persistence(profile_scope(home=tmp_path), eager=True)
    try:
        yield handle
    finally:
        handle.close()


@pytest.fixture
def seeded_store(store, tmp_path):
    """The store plus every violation shape and both live negatives; returns the store."""
    from process_identity import holder_namespace_token

    from tui_gateway import server

    now = time.time()
    host = server._reaper_hostname()
    dead = _reaped_pid()
    token = holder_namespace_token()
    raw = sqlite3.connect(tmp_path / "state.db")
    with raw:
        # (a) R6/D3 — today's cron-lease residue: expired, holder names THIS live pid,
        # nothing registered. The registry predicate retires it (D2's per-call discipline).
        raw.execute(
            "INSERT INTO session_turn_leases (conversation_id, holder, acquired_at, expires_at)"
            " VALUES ('incident-cron', ?, ?, ?)",
            (f"pid={os.getpid()}:turn=cron:35978cccc04f", now - 3600, now - 10))
        # (b) the dead-holder lease: expired within the sweep grace, pid reaped — the kernel
        # pid-death rule takes it (the stamp names the LOCAL namespace so the probe applies).
        raw.execute(
            "INSERT INTO session_turn_leases (conversation_id, holder, acquired_at, expires_at)"
            " VALUES ('lease-crashed', ?, ?, ?)",
            (f"pid={dead}{token}:turn=crashed", now - 60, now - 10))
        # (d1) live negative — unexpired lease of this process: outside every rule (the sweep's
        # candidate pass selects only ``expires_at < now`` rows).
        raw.execute(
            "INSERT INTO session_turn_leases (conversation_id, holder, acquired_at, expires_at)"
            " VALUES ('lease-live', ?, ?, ?)",
            (f"pid={os.getpid()}:turn=running", now - 60, now + 300))
        # (c) the Nov-27 dead-gateway heartbeat shape: RECENT heartbeat, dead pid — reclaimed
        # by the pid fence at any freshness (R1's crash window).
        raw.execute(
            "INSERT INTO gateway_heartbeats (backend_id, pid, started_at, last_heartbeat, profile, host)"
            " VALUES (?, ?, ?, ?, 'default', ?)",
            (f"default@{host}:{dead}:dead", dead, now - 600.0, now - 5.0, host))
        # (d2) live negative — a fresh own-shaped heartbeat row (alive pid, owner-shaped
        # started_at — at or after the pid's birth, exactly as the real refresher stamps it —
        # and a fresh heartbeat): the fence spares it and the stale counter never sees it.
        raw.execute(
            "INSERT INTO gateway_heartbeats (backend_id, pid, started_at, last_heartbeat, profile, host)"
            " VALUES (?, ?, ?, ?, 'default', ?)",
            (f"default@{host}:{os.getpid()}:sibling", os.getpid(), now, now - 5.0, host))
    raw.close()
    return store


def _probe_counters(path) -> dict:
    """The deployed probe's violation counters, transcribed verbatim (see module docstring)."""
    now = time.time()
    raw = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        expired_turn_leases = raw.execute(
            "SELECT COUNT(*) FROM session_turn_leases WHERE expires_at < ?", (now,)).fetchone()[0]
        stale_gateway_heartbeats = [
            row[0] for row in raw.execute(
                "SELECT backend_id FROM gateway_heartbeats WHERE last_heartbeat < ?", (now - 180.0,))
        ]
    finally:
        raw.close()
    return {
        "expired_turn_leases": expired_turn_leases,
        "stale_gateway_heartbeats": stale_gateway_heartbeats,
        "failures": expired_turn_leases + len(stale_gateway_heartbeats),
    }


def test_one_tick_of_both_reclaim_passes_clears_every_seeded_violation(
    seeded_store, tmp_path, monkeypatch
):
    """The remediation end-to-end against the probe's own arithmetic: seed the three violation
    shapes + two live negatives, drive ONE reclaim pass and ONE sweep call, then the probe's
    counters read zero with both live rows intact (R1-R6, KTD9)."""
    from agent.turn_facade_lease import turn_lease_holder_is_orphaned
    from tui_gateway import server

    store = seeded_store
    state_db = tmp_path / "state.db"
    monkeypatch.setattr(server, "_get_db", lambda: store)
    monkeypatch.setattr(server, "_HEARTBEAT_REFRESH_S", 60.0)

    # ── one tick of both passes ───────────────────────────────────────────
    removed = server._reclaim_dead_backend_heartbeat_rows()
    assert len(removed) == 1 and removed[0].endswith(":dead")  # the dead-gateway row, fresh stamp
    lease_removed = store.coordination.sweep_expired_turn_leases(
        extra_dead_holder=turn_lease_holder_is_orphaned)

    raw = sqlite3.connect(state_db)
    kept_leases = dict(raw.execute(
        "SELECT conversation_id, holder FROM session_turn_leases").fetchall())
    kept_heartbeats = [row[0] for row in raw.execute(
        "SELECT backend_id FROM gateway_heartbeats ORDER BY backend_id")]
    raw.close()

    # The three violation shapes are gone; the two live negatives survive.
    assert set(kept_leases) == {"lease-live"}
    assert kept_heartbeats == [
        f"default@{server._reaper_hostname()}:{os.getpid()}:sibling"]
    assert lease_removed == 2, (
        "the live-pid unregistered lease (registry predicate) and the reaped-pid lease "
        "(kernel proof) retire in the SAME call")

    # The probe's own arithmetic over the reclaimed store: zero violations.
    counters = _probe_counters(state_db)
    assert counters["expired_turn_leases"] == 0
    assert counters["stale_gateway_heartbeats"] == []
    assert counters["failures"] == 0

    # A second tick of both passes is idempotent: nothing further to reclaim, survivors intact.
    assert server._reclaim_dead_backend_heartbeat_rows() == []
    assert store.coordination.sweep_expired_turn_leases(
        extra_dead_holder=turn_lease_holder_is_orphaned) == 0
    assert _probe_counters(state_db)["failures"] == 0


def test_replica_retires_awaiting_deploy_shapes_with_recent_stamps(
    seeded_store, tmp_path, monkeypatch
):
    """R6's visible proof: the two shapes awaiting the deploy — the dead-pid heartbeat row with
    a RECENT timestamp and the live-pid unregistered expired lease row — are retired by exactly
    one tick of each pass (the counters that failed the scan for days, closed per-call)."""
    from agent.turn_facade_lease import turn_lease_holder_is_orphaned
    from tui_gateway import server

    store = seeded_store
    state_db = tmp_path / "state.db"
    monkeypatch.setattr(server, "_get_db", lambda: store)
    monkeypatch.setattr(server, "_HEARTBEAT_REFRESH_S", 60.0)

    raw = sqlite3.connect(state_db)
    dead_pid = next(
        pid for backend_id, pid in raw.execute(
            "SELECT backend_id, pid FROM gateway_heartbeats")
        if backend_id.endswith(":dead"))
    raw.close()

    # The probe sees the two EXPIRED leases (any expiry, no pid liveness) but NOT the dead-pid
    # heartbeat row (its stamp is recent — the exact blind spot the pid fence closes).
    before = _probe_counters(state_db)
    assert before["expired_turn_leases"] == 2
    assert before["stale_gateway_heartbeats"] == []
    assert before["failures"] == 2

    heartbeat_removed = server._reclaim_dead_backend_heartbeat_rows()
    assert heartbeat_removed == [f"default@{server._reaper_hostname()}:{dead_pid}:dead"]

    removed = store.coordination.sweep_expired_turn_leases(
        extra_dead_holder=turn_lease_holder_is_orphaned)
    assert removed == 2, (
        "both the live-pid unregistered lease (registry predicate) and the reaped-pid lease "
        "(kernel proof) retire in the SAME call")

    after = _probe_counters(state_db)
    assert after["failures"] == 0
