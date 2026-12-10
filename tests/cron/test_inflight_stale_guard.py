"""RED-first regression test for the cron in-flight claim leak (t_27b59583).

The leak
--------
``cron/scheduler.py`` tracks in-flight cron jobs in the module-level
``_running_job_ids`` set. ``_submit_with_guard`` adds a job id BEFORE the
future that owns its release exists: everything between the add and
``pool.submit`` — ``create_execution``, ``contextvars.copy_context()``, and
once running, the whole pre-future body of ``run_one_job`` (SessionDB
construction around L3150-3161, agent import/build, config load) — has no
``finally`` that discards the id. If any of it throws or hangs, the release
path in ``_run_and_release``'s ``finally`` never runs. Every later tick then
short-circuits with ``cron.scheduler: Job '<x>' already running — skipping``
with no ``last_error``, no failure counter, and no alert, until the whole
gateway process restarts (incident: jarvis ``board-pm-triage-*`` jobs,
2026-08-02).

This file is committed BEFORE the fix (red-first). Against the unfixed
scheduler these tests MUST FAIL: the stale id is never released, so the
primary assertion (``job_id not in get_running_job_ids()`` after a tick)
fails. The implementation task (t_3778a491) makes them pass by adding the
bounded stale-entry guard: on each tick, a claim older than
``max(2 * interval, floor)`` with no live future is force-released, logged
with a countable ``cron.inflight.forced_release`` signal, and surfaced via
``mark_job_run(..., success=False, error=...)`` as ``last_error``.

Design notes
------------
- The job store persists ``schedule`` as an already-parsed DICT
  (``{"kind": "interval", "minutes": N}``), not the string form
  ``parse_schedule`` consumes — the fixtures use the persisted dict shape.
- The guard's age bookkeeping (``_running_since`` / ``_running_futures`` /
  ``get_inflight_guard_stats``) does not exist yet on the unfixed scheduler.
  The helpers reference it defensively (``getattr``/``hasattr``) so the SAME
  file runs cleanly against both the red (unfixed) and the green (fixed)
  implementation; the leak simulation is identical either way — an id in
  ``_running_job_ids`` with no future ever installed.
"""

import concurrent.futures
import time
from datetime import datetime, timezone, UTC
from unittest.mock import patch

import pytest

import cron.scheduler as sched


@pytest.fixture(autouse=True)
def _clean_inflight():
    """Reset the in-memory running set so tests are isolated.

    Clears the guard bookkeeping defensively: on the unfixed scheduler only
    ``_running_job_ids`` exists; the age/future dicts and counters appear
    with the fix, and clearing them keeps the same file hermetic on both.
    """
    sched._running_job_ids.clear()
    for attr in ("_running_since", "_running_futures", "_forced_releases"):
        obj = getattr(sched, attr, None)
        if obj is not None:
            obj.clear()
    if hasattr(sched, "_forced_release_count"):
        sched._forced_release_count = 0
    yield
    sched._running_job_ids.clear()
    for attr in ("_running_since", "_running_futures", "_forced_releases"):
        obj = getattr(sched, attr, None)
        if obj is not None:
            obj.clear()


def _job(job_id="wedged", minutes=60, kind="interval", cron_expr=None,
         repeat=None):
    """Build a job row using the PERSISTED schedule dict shape."""
    if kind == "interval":
        schedule = {
            "kind": "interval",
            "minutes": minutes,
            "display": f"every {minutes}m",
        }
    elif kind == "cron":
        expr = cron_expr or "0 9 * * 1"
        schedule = {"kind": "cron", "expr": expr, "display": expr}
    else:
        schedule = {
            "kind": "once",
            "run_at": "2030-01-01T00:00:00",
            "display": "once at 2030-01-01 00:00",
        }
    job = {
        "id": job_id,
        "name": f"board-pm-triage-{job_id}",
        "schedule": schedule,
    }
    if repeat is not None:
        job["repeat"] = repeat
    return job


def _inject_stale_claim(job_id: str, home) -> None:
    """Simulate the leak exactly as the incident left it: the job id is in
    the running set but no future was ever installed, so the release path in
    the worker's ``finally`` can never run.

    On the unfixed scheduler ``_running_job_ids`` is the only bookkeeping, so
    this is precisely the shape of the real wedge. Once the bounded guard
    lands it also records an old start time — 6h ago, far past
    ``max(2 * 60m interval, 30m floor)`` — so the claim is past its
    allowance on the first sweep.
    """
    sched._running_job_ids.add(sched._inflight_key(job_id, home))
    running_since = getattr(sched, "_running_since", None)
    if running_since is not None:
        running_since[sched._inflight_key(job_id, home)] = time.time() - 6 * 60 * 60  # 6h old


class TestStaleInflightLeak:
    def test_stale_claim_is_force_released_and_reported_after_tick(
        self, tmp_path, caplog
    ):
        """The regression: a leaked in-flight claim must be force-released by
        the next tick, surface as ``last_error``, and emit a countable
        signal — instead of silently skipping every fire until the gateway
        process restarts."""
        job = _job(job_id="board-pm-triage-wedged", minutes=60)
        job_id = job["id"]
        _inject_stale_claim(job_id, tmp_path)

        with caplog.at_level("WARNING"), \
             patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.jobs.load_jobs", return_value=[job]), \
             patch.object(sched, "get_due_jobs", return_value=[]), \
             patch.object(sched, "mark_job_run") as mark:
            sched.tick(verbose=False)

        # RED: on the unfixed scheduler the tick never releases the id — it
        # short-circuits with "already running — skipping" and the id stays
        # in the set forever, so this assertion FAILS and proves the leak.
        assert job_id not in sched.get_running_job_ids()

        # GREEN (after the bounded guard): the release surfaces as a failure
        # on the job row instead of silence…
        assert mark.call_count == 1
        args = mark.call_args.args
        assert args[0] == job_id
        assert args[1] is False
        assert "in-flight" in args[2]

        # …and emits the countable forced-release signal (log + probe stats).
        assert any(
            "cron.inflight.forced_release" in r.message for r in caplog.records
        )
        stats = sched.get_inflight_guard_stats()
        assert stats["forced_releases"] == 1

    def test_young_inflight_claim_is_not_force_released(self, tmp_path):
        """Bound the guard: a claim younger than its allowance (and with no
        future) is left alone — the sweep must not double-dispatch healthy
        long-running jobs. Passes on both the red and the fixed code."""
        job = _job(job_id="young", minutes=60)
        job_id = job["id"]
        sched._running_job_ids.add(sched._inflight_key(job_id, tmp_path))
        running_since = getattr(sched, "_running_since", None)
        if running_since is not None:
            running_since[job_id] = time.time() - 60  # 1 minute old

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.jobs.load_jobs", return_value=[job]), \
             patch.object(sched, "get_due_jobs", return_value=[]), \
             patch.object(sched, "mark_job_run") as mark:
            sched.tick(verbose=False)

        assert job_id in sched.get_running_job_ids()
        mark.assert_not_called()


class TestJobIntervalMinutes:
    """Allowance inputs come from the PERSISTED dict schedule shape, not the
    string form parse_schedule consumes (review Blocker 1)."""

    def test_reads_persisted_interval_dict(self):
        job = _job(minutes=4320)
        assert sched._job_interval_minutes(job) == 4320.0

    def test_reads_persisted_cron_dict(self):
        # */15 every 15 minutes → cadence 15m.
        job = _job(kind="cron", cron_expr="*/15 * * * *")
        assert sched._job_interval_minutes(job) == 15.0

    def test_reads_persisted_weekly_cron_dict(self):
        # 0 9 * * 1 fires weekly → cadence 7*24*60 = 10080m.
        job = _job(kind="cron", cron_expr="0 9 * * 1")
        assert sched._job_interval_minutes(job) == 7 * 24 * 60

    def test_string_fallback_still_works(self):
        # Defensive fallback for programmatic callers.
        job = {"id": "x", "schedule": "every 60m"}
        assert sched._job_interval_minutes(job) == 60.0

    def test_oneshot_has_no_interval(self):
        job = _job(kind="once")
        assert sched._job_interval_minutes(job) is None

    def test_garbage_returns_none(self):
        job = {"id": "x", "schedule": {"kind": "bogus"}}
        assert sched._job_interval_minutes(job) is None


class TestStaleInflightSweep:
    """Unit-level bound checks on sweep_stale_inflight itself."""

    def test_allowance_is_at_least_two_intervals(self, tmp_path):
        """A slow-but-healthy 6h job is not clipped by the 30m floor."""
        job = _job(minutes=360)
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 4 * 60 * 60  # 4h < 12h

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()

    def test_allowance_honors_persisted_4320m_row(self, tmp_path):
        """The real guide-curator row (4320m) gets a 144h allowance, not the
        30m floor — the Blocker-1 regression against the live store shape."""
        job = _job(job_id="guide-curator", minutes=4320)
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 4 * 60 * 60  # 4h ≪ 144h

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()

    def test_cron_allowance_not_clipped_to_floor(self, tmp_path):
        """A weekly cron job (cadence 10080m) is not clipped at 30m: a 24h
        claim is still healthy (allowance 20160m)."""
        job = _job(job_id="weekly", kind="cron", cron_expr="0 9 * * 1")
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 24 * 60 * 60

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()

    def test_live_future_is_never_released_before_its_allowance(self, tmp_path):
        """A claim with a genuinely executing future is left alone while it is
        still inside its execution allowance — the sweep must not double-
        dispatch healthy long-running jobs. (Past the allowance with a
        still-live future is item 548's bound — covered by
        ``test_live_future_past_allowance_is_released_latch_only``.)"""
        job = _job()
        fut: concurrent.futures.Future = concurrent.futures.Future()
        key = sched._inflight_key(job["id"], tmp_path)
        sched._running_job_ids.add(key)
        sched._running_since[key] = time.time() - 60
        sched._running_futures[key] = fut

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()

        # Once the future is done AND the claim is past its allowance, it IS
        # stale: age is set past max(2 * 60m interval, 30m floor) = 2h.
        sched._running_since[key] = time.time() - 10 * 60 * 60
        fut.set_result(True)
        with patch.object(sched, "mark_job_run"), \
             patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == [job["id"]]

    def test_live_future_past_allowance_is_released_latch_only(self, tmp_path):
        """RED-first (item 548): a claim whose future exists but NEVER COMPLETES
        (worker hung inside the agent turn, e.g. the 2026-12-10 shepherd-1210
        wedge: pid alive 1h53m at 7s CPU sleeping in ep_poll) used to be exempt
        from the age allowance forever — ``sweep_stale_inflight`` skipped it via
        ``not fut.done()`` and every later fire was rejected with 'already
        running'. The allowance must bound not-done futures too: the LATCH is
        force-released (the next fire dedupe-supersedes) while the worker
        thread is untouched and keeps running."""
        import threading

        job = _job()
        fut: concurrent.futures.Future = concurrent.futures.Future()
        worker_started = threading.Event()
        worker_may_finish = threading.Event()
        worker_finished = threading.Event()

        def _hung_worker():
            worker_started.set()
            worker_may_finish.wait(30)
            worker_finished.set()

        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 6 * 60 * 60  # 6h old
        sched._running_futures[sched._inflight_key(job["id"], tmp_path)] = fut

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "mark_job_run") as mark:
            assert sched.sweep_stale_inflight([job]) == [job["id"]]

        # LATCH released: the next fire can register a new claim…
        assert job["id"] not in sched.get_running_job_ids()
        # …with the usual forced-release receipt shape.
        assert mark.call_count == 1
        assert sched.get_inflight_guard_stats()["forced_releases"] == 1
        # WORKER THREAD UNTOUCHED: the real future never completes; nothing
        # cancelled or resolved it out from under the hung worker.
        assert not fut.done()
        # The real worker keeps running past the latch release (slow-model
        # safety: the release lets the next fire supersede, it never kills).
        t = threading.Thread(target=_hung_worker, daemon=True)
        t.start()
        assert worker_started.wait(5)
        worker_may_finish.set()
        t.join(5)
        assert worker_finished.is_set()
        assert not fut.done()

    def test_execution_timeout_knob_extends_allowance(self, tmp_path):
        """A per-job ``execution_timeout_minutes`` knob widens the not-done
        bound: a 2h-old claim on a job that declares a 4h execution timeout is
        healthy (4h >= the 30m floor), while the same claim without the knob is
        past the 30m floor and released."""
        job = _job(job_id="knobbed", minutes=1)
        job["execution_timeout_minutes"] = 240
        key = sched._inflight_key(job["id"], tmp_path)
        sched._running_job_ids.add(key)
        sched._running_since[key] = time.time() - 2 * 60 * 60
        sched._running_futures[key] = sched._FUTURE_PENDING

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "mark_job_run"):
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()

        # Without the knob the same 2h claim is past the 30m floor: released.
        del job["execution_timeout_minutes"]
        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "mark_job_run") as mark:
            assert sched.sweep_stale_inflight([job]) == [job["id"]]
        assert job["id"] not in sched.get_running_job_ids()
        assert mark.call_count == 1

    def test_execution_timeout_knob_cannot_narrow_below_the_formula(self, tmp_path):
        """The knob only WIDENS the allowance: max(2*interval, floor, knob) —
        a 5m knob on a 60m-interval job cannot clip the 2h allowance: a 90m-old
        run stays protected from double-dispatch (it would be released if the
        knob narrowed the bound to 5m), and the formula still binds at 3h."""
        job = _job(job_id="tiny-knob", minutes=60)
        job["execution_timeout_minutes"] = 5
        key = sched._inflight_key(job["id"], tmp_path)
        sched._running_job_ids.add(key)
        sched._running_since[key] = time.time() - 90 * 60  # 90m < 2h formula, > 5m knob
        sched._running_futures[key] = concurrent.futures.Future()

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "mark_job_run"):
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()

        # The formula allowance still binds past 2h even with the knob present.
        sched._running_since[key] = time.time() - 3 * 60 * 60
        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "mark_job_run") as mark:
            assert sched.sweep_stale_inflight([job]) == [job["id"]]
        assert job["id"] not in sched.get_running_job_ids()
        assert mark.call_count == 1

    def test_pending_sentinel_released_when_submit_hung(self, tmp_path):
        """A claim whose submit path hung stays _FUTURE_PENDING past its
        allowance (the SessionDB-init wedge class) and must be released."""
        job = _job()
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 5 * 60 * 60
        sched._running_futures[sched._inflight_key(job["id"], tmp_path)] = sched._FUTURE_PENDING

        with patch.object(sched, "mark_job_run") as mark, \
             patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == [job["id"]]
        assert mark.call_count == 1

    def test_pending_sentinel_young_claim_is_not_released(self, tmp_path):
        """A young pending claim (submit still in flight) is safe."""
        job = _job()
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 60  # 1 minute
        sched._running_futures[sched._inflight_key(job["id"], tmp_path)] = sched._FUTURE_PENDING

        with patch.object(sched, "mark_job_run") as mark, \
             patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()
        mark.assert_not_called()

    def test_finite_repeat_job_released_without_mark_job_run(self, tmp_path):
        """A forced release must not consume a finite repeat budget or
        auto-delete the row; the claim is released, the row untouched."""
        job = _job(repeat={"times": 1, "completed": 0})
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 5 * 60 * 60

        with patch.object(sched, "mark_job_run") as mark, \
             patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == [job["id"]]
        assert job["id"] not in sched.get_running_job_ids()
        mark.assert_not_called()
        assert sched.get_inflight_guard_stats()["forced_releases"] == 1

    def test_claim_without_timestamp_is_adopted_then_swept(self, tmp_path):
        """An id injected with no recorded start (pre-guard claim) must not be
        released immediately, but must become sweepable."""
        job = _job()
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path):
            assert sched.sweep_stale_inflight([job]) == []
            assert sched._inflight_key(job["id"], tmp_path) in sched._running_since
            sched._running_since[sched._inflight_key(job["id"], tmp_path)] -= 5 * 60 * 60
            with patch.object(sched, "mark_job_run"):
                assert sched.sweep_stale_inflight([job]) == [job["id"]]



class TestWedgedJobRefiresWithoutRestart:
    def test_tick_sweeps_then_dispatches_the_previously_wedged_job(self, tmp_path):
        """End-to-end symptom: before the fix, tick() returned 0 forever."""
        job = dict(_job(), enabled=True, next_run_at="2020-01-01T00:00:00",
                   deliver="local")
        sched._running_job_ids.add(sched._inflight_key(job["id"], tmp_path))
        sched._running_since[sched._inflight_key(job["id"], tmp_path)] = time.time() - 6 * 60 * 60

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "get_due_jobs", return_value=[job]), \
             patch("cron.jobs.load_jobs", return_value=[job]), \
             patch.object(sched, "advance_next_runs"), \
             patch.object(sched, "mark_job_run"), \
             patch.object(sched, "create_execution", return_value={"id": "exec-1"}), \
             patch.object(sched, "finish_execution"), \
             patch.object(sched, "run_one_job", return_value=True):
            n = sched.tick(verbose=False)

        assert n == 1, "wedged job must fire again without a gateway restart"
        assert job["id"] not in sched.get_running_job_ids()
        assert sched.get_inflight_guard_stats()["forced_releases"] == 1


class TestExecutionTimeoutLatchBound:
    """Item 548: the not-done-future exemption made the latch unbounded for
    hung WORKERS (as opposed to hung SUBMITS)."""

    def test_hung_worker_in_process_job_releases_latch_and_tick_refires(self, tmp_path):
        """End-to-end wedge symptom (shepherd-1210, 2026-12-10): the worker hung
        inside ``process_job`` — its future exists but never completes — so
        every subsequent fire was rejected 'already running' for ~2h until a
        manual cancel. The tick must force-release the latch past the
        allowance and dispatch the job again on the same tick, without
        touching the hung worker."""
        import threading

        job = dict(_job(), enabled=True, next_run_at="2020-01-01T00:00:00",
                   deliver="local")
        fut: concurrent.futures.Future = concurrent.futures.Future()  # never completes
        key = sched._inflight_key(job["id"], tmp_path)
        sched._running_job_ids.add(key)
        sched._running_since[key] = time.time() - 6 * 60 * 60
        sched._running_futures[key] = fut

        release_seen = threading.Event()
        real_release = sched.release_running_job

        def _spy_release(job_id, home=None, *, owner=None):
            release_seen.set()
            return real_release(job_id, home=home, owner=owner)

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "get_due_jobs", return_value=[job]), \
             patch("cron.jobs.load_jobs", return_value=[job]), \
             patch.object(sched, "advance_next_runs"), \
             patch.object(sched, "mark_job_run") as mark, \
             patch.object(sched, "create_execution", return_value={"id": "exec-1"}), \
             patch.object(sched, "finish_execution"), \
             patch.object(sched, "run_one_job", return_value=True), \
             patch.object(sched, "release_running_job", side_effect=_spy_release):
            n = sched.tick(verbose=False)

        assert n == 1, "wedged job must fire again without a gateway restart"
        assert job["id"] not in sched.get_running_job_ids()
        assert sched.get_inflight_guard_stats()["forced_releases"] == 1
        assert mark.call_count == 1
        assert release_seen.is_set()
        assert not fut.done()

    def test_young_hung_worker_is_not_released(self, tmp_path):
        """A claim with a live future still inside its allowance is protected
        from double-dispatch even though its future is not done."""
        job = _job(job_id="young-worker", minutes=60)
        key = sched._inflight_key(job["id"], tmp_path)
        sched._running_job_ids.add(key)
        sched._running_since[key] = time.time() - 10 * 60  # 10m < 30m floor
        sched._running_futures[key] = concurrent.futures.Future()

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "mark_job_run") as mark:
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()
        mark.assert_not_called()

    def test_healthy_long_run_inside_allowance_is_untouched(self, tmp_path):
        """A healthy long run (future not done, age inside max(2*interval,
        floor, knob)) is never released — the bound must not clip genuinely
        slow jobs."""
        job = _job(job_id="slow-healthy", minutes=360)  # allowance 12h
        key = sched._inflight_key(job["id"], tmp_path)
        sched._running_job_ids.add(key)
        sched._running_since[key] = time.time() - 11 * 60 * 60  # 11h < 12h
        sched._running_futures[key] = concurrent.futures.Future()

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch.object(sched, "mark_job_run") as mark:
            assert sched.sweep_stale_inflight([job]) == []
        assert job["id"] in sched.get_running_job_ids()
        mark.assert_not_called()


class TestLedgerTerminalReconciliation:
    """Persisted-state recovery path (t_8b5480b3).

    The age-only sweep released claims older than ``max(2 * interval, floor)``,
    but a leaked claim could be YOUNG (inside its allowance) while the durable
    executions ledger already proved the last run ended — e.g. the 2026-08-14
    recurring-router wedge, which survived a gateway restart because the age
    bound alone could not see a run the ledger had already finished.  This
    class tests the ledger reconciliation: an in-memory claim whose job's
    MOST RECENT execution row is terminal (completed/failed/unknown) is stale
    by construction and is force-released regardless of in-memory age, so the
    recurring job re-dispatches on the next tick without force-run/resume.

    RED first: on the age-only sweep (main before this change) a young leaked
    claim with a terminal ledger row is NOT released — it stays wedged.  With
    the ledger reconciliation it IS released (and, because a terminal ledger
    row is authoritative, WITHOUT a synthetic mark_job_run failure).

    Race guard (salvage follow-up): the terminal row must belong to THIS
    claim — ``claimed_at >= _running_since[job_id]``.  A terminal row OLDER
    than the in-memory claim is the PREVIOUS run's outcome (the normal state
    for a recurring job between try_register_running_job and
    create_execution, or while the worker's finally block hasn't released
    yet) and must never force-release a healthy fresh claim.
    """

    @staticmethod
    def _row_at(offset_seconds: float) -> str:
        """ISO claimed_at at now+offset (aware, local tz)."""
        return datetime.fromtimestamp(
            time.time() + offset_seconds, tz=UTC
        ).isoformat()

    def _inject_young_claim(self, job_id: str, home) -> None:
        """Claim is YOUNG (inside the 30m floor) so only the ledger-terminal
        path, never the age path, can release it."""
        sched._running_job_ids.add(sched._inflight_key(job_id, home))
        if hasattr(sched, "_running_since"):
            sched._running_since[sched._inflight_key(job_id, home)] = time.time() - 60  # 1 minute old

    def test_young_claim_with_terminal_ledger_row_is_released(self, tmp_path):
        """RED/GREEN: a terminal ledger row from THIS claim's run proves the
        run ended, so a young leaked claim must be force-released even though
        its in-memory age is inside the allowance (the age-only sweep alone
        would leave it)."""
        job = _job(job_id="ledger-terminal", minutes=10)
        job_id = job["id"]
        self._inject_young_claim(job_id, tmp_path)

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.executions.latest_executions", return_value={
                 job_id: {"status": "failed", "id": "exec-x",
                          "claimed_at": self._row_at(-30)},  # after claim (-60)
             }), \
             patch.object(sched, "mark_job_run") as mark:
            released = sched.sweep_stale_inflight([job])

        # RED on the age-only sweep: the young claim is NOT released.  GREEN
        # with the ledger reconciliation: it IS released.
        assert job_id in released, "terminal ledger row must force-release the claim"
        assert job_id not in sched.get_running_job_ids()
        # Ledger-terminal is authoritative: no synthetic failure written.
        mark.assert_not_called()

    def test_terminal_row_from_previous_run_does_not_release_fresh_claim(self, tmp_path):
        """RACE GUARD: a terminal row OLDER than the in-memory claim is the
        PREVIOUS run's outcome — the fresh claim (e.g. in the window between
        try_register_running_job and create_execution, or a finished run whose
        worker finally hasn't run) must NOT be force-released; releasing it
        would double-dispatch the job."""
        job = _job(job_id="prev-run-terminal", minutes=10)
        job_id = job["id"]
        self._inject_young_claim(job_id, tmp_path)

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.executions.latest_executions", return_value={
                 job_id: {"status": "completed", "id": "exec-prev",
                          "claimed_at": self._row_at(-600)},  # before claim (-60)
             }), \
             patch.object(sched, "mark_job_run"):
            released = sched.sweep_stale_inflight([job])

        assert job_id not in released, (
            "previous run's terminal row must not release a fresh claim"
        )
        assert job_id in sched.get_running_job_ids()

    def test_terminal_row_without_claimed_at_fails_closed(self, tmp_path):
        """A terminal row with no parseable claimed_at cannot be attributed to
        this claim — the ledger path must fail closed and leave the claim to
        the age bound."""
        job = _job(job_id="no-claimed-at", minutes=10)
        job_id = job["id"]
        self._inject_young_claim(job_id, tmp_path)

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.executions.latest_executions", return_value={
                 job_id: {"status": "failed", "id": "exec-x"},
             }), \
             patch.object(sched, "mark_job_run"):
            released = sched.sweep_stale_inflight([job])

        assert job_id not in released
        assert job_id in sched.get_running_job_ids()

    def test_young_claim_without_ledger_row_is_not_released(self, tmp_path):
        """A young claim whose job has NO execution row at all (the claim was
        taken but create_execution never ran) is left to the age bound — the
        ledger reconciliation must not release claims it cannot prove ended."""
        job = _job(job_id="no-ledger-row", minutes=10)
        job_id = job["id"]
        self._inject_young_claim(job_id, tmp_path)

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.executions.latest_executions", return_value={}), \
             patch.object(sched, "mark_job_run"):
            released = sched.sweep_stale_inflight([job])

        assert job_id not in released
        assert job_id in sched.get_running_job_ids()

    def test_young_claim_with_running_ledger_row_is_not_released(self, tmp_path):
        """A young claim whose job is genuinely still running per the ledger
        ('claimed'/'running' row) is never released — reconciliation must not
        double-dispatch a healthy long-running job."""
        job = _job(job_id="still-running", minutes=10)
        job_id = job["id"]
        self._inject_young_claim(job_id, tmp_path)

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.executions.latest_executions", return_value={
                 job_id: {"status": "running", "id": "exec-y"},
             }), \
             patch.object(sched, "mark_job_run"):
            released = sched.sweep_stale_inflight([job])

        assert job_id not in released
        assert job_id in sched.get_running_job_ids()

    def test_old_claim_with_terminal_ledger_row_still_released_once(self, tmp_path):
        """An old claim with a terminal ledger row is released by the ledger
        path (one release) — it must not double-release or double-count."""
        job = _job(job_id="old-terminal", minutes=10)
        job_id = job["id"]
        sched._running_job_ids.add(sched._inflight_key(job_id, tmp_path))
        if hasattr(sched, "_running_since"):
            sched._running_since[sched._inflight_key(job_id, tmp_path)] = time.time() - 6 * 60 * 60  # 6h old

        with patch.object(sched, "_get_hermes_home", return_value=tmp_path), \
             patch("cron.executions.latest_executions", return_value={
                 job_id: {"status": "completed", "id": "exec-z",
                          "claimed_at": self._row_at(-3 * 60 * 60)},  # after claim (-6h)
             }), \
             patch.object(sched, "mark_job_run") as mark:
            released = sched.sweep_stale_inflight([job])

        assert job_id in released
        assert job_id not in sched.get_running_job_ids()
        assert sched.get_inflight_guard_stats()["forced_releases"] == 1
        mark.assert_not_called()  # authoritative ledger row, no synthetic failure
