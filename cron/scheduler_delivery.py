"""Cron delivery: target resolution (origin/home/explicit/bot-chat/room), transcript mirroring and
session seeding, live-adapter / relay / standalone send lanes, and ``_deliver_result``.

Split out of ``cron.scheduler``. Import names from this module directly (``cron.scheduler`` only
imports the few it calls itself). Origin-resident helpers and sibling split modules are reached
late-bound (``_sched`` / module refs at the bottom) so monkeypatching the defining module works.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, List, Optional

from gateway.inbound_reply_context import record_cron_delivery, recording_cron_delivery
from gateway.outbound.targets import unknown_platform_error
from cron import inbox as _inbox


# Log-record parity with the origin module.
logger = logging.getLogger("cron.scheduler")


# Validates user-supplied delivery platform names, preventing env-var enumeration via crafted names.
# Plugin platforms are known through ``PlatformEntry.cron_deliver_env_var``; these rows have none:
# ``webhook`` is core-only and ``wecom_callback`` (a ``wecom`` plugin sibling) delivers only to its
# config.yaml ``home_channel``.
# Fork addition (F56b lane, #54 lineage): ``api_server`` is a stateful transcript surface, not a
# push channel — it delivers by appending to the target session's transcript
# (``_deliver_to_api_server_transcript``), like the kanban wake lane. It needs no gateway
# credentials (same-process SQLite), so the credential gate must not block it.

# Gateway platforms whose adapter declares ``supports_async_delivery = False`` (request/response
# only, ``send()`` is a stub) — a cron report can never reach them, so they are never a
# deliver=origin destination.
_NON_PUSH_ORIGIN_PLATFORMS = frozenset({"api_server"})



def _resolve_cron_surface_mode(pconfig, logical_platform_name: str) -> str:
    """Return ``"in_channel"`` or ``"thread"`` (default) for a platform config.

    Native: flat ``platforms.<p>.extra.cron_continuable_surface``. Relay-fronted:
    ``platforms.relay.extra.<logical>.cron_continuable_surface`` (same sub-block as the relay's
    Slack knobs); the sub-block wins and is scoped to its logical platform. Unlike
    _relay_slack_extra, a sub-block that omits the knob falls back to the flat key (deliberate —
    the flat key must keep working), so a flat value applies to EVERY platform the relay fronts.
    """
    with contextlib.suppress(Exception):
        extra = getattr(pconfig, "extra", None) or {}
        sub = extra.get(str(logical_platform_name or "").lower())
        raw = sub.get("cron_continuable_surface") if isinstance(sub, dict) else None
        if raw is None:
            raw = extra.get("cron_continuable_surface")
        if raw is not None and str(raw).strip().lower() == "in_channel":
            return "in_channel"
    return "thread"


def _fresh_thread_overrides_origin_topic(pconfig) -> bool:
    """``platforms.<p>.extra.cron_fresh_thread_per_run: true``: a continuable job created inside a
    topic/thread opens a fresh thread per run instead of delivering back to its origin topic
    (#76548). Off by default; any value but a boolean ``true`` keeps the origin topic and warns."""
    extra = getattr(pconfig, "extra", None) or {}
    raw = extra.get("cron_fresh_thread_per_run", False) if isinstance(extra, dict) else False
    if isinstance(raw, bool):
        return raw
    logger.warning("cron_fresh_thread_per_run must be true or false, got %r; keeping the origin topic", raw)
    return False


def _origin_thread_is(job: dict, thread_id) -> bool:
    """Whether ``thread_id`` is the thread/topic recorded on the job's own origin."""
    origin_thread = (_resolve_origin(job) or {}).get("thread_id")
    return origin_thread is not None and str(origin_thread) == str(thread_id)


def _resolve_origin(job: dict) -> Optional[dict]:
    """Extract origin info from a job. Non-dict origins (provenance strings, hand-edited
    jobs.json) are treated as missing — otherwise every fire crashed on ``origin.get``.

    Without this guard, a job tagged with e.g. ``"combined-digest-replaces-x-and-y"`` crashed every fire
    attempt with ``'str' object has no attribute 'get'`` — ``mark_job_run`` recorded the failure, but the
    next tick re-loaded the same poisoned origin and crashed identically until the field was patched
    manually (#18722).
    """
    origin = job.get("origin")
    if isinstance(origin, dict) and origin.get("platform") and origin.get("chat_id"):
        # Jobs stamped before non-push origins stopped being captured (#69304): the api_server
        # adapter's send() is a stub, so honouring this origin fails every fire with
        # last_status=ok. Treat it as missing so deliver=origin takes the home-channel fallback.
        if str(origin["platform"]).lower() in _NON_PUSH_ORIGIN_PLATFORMS:
            return None
        return origin
    return None


def _cron_mirror_delivery_enabled(job: dict, cfg: Optional[dict] = None) -> bool:
    """Whether a cron delivery is also mirrored into the target chat's session transcript.

    Default OFF. Precedence: per-job ``attach_to_session`` (bool) → global
    ``cron.mirror_delivery`` → False. CARVE-OUT: the ``in_channel`` surface seeds its session
    independently of this knob (the seed IS that feature) — this governs only the thread-surface
    mirror. ``mirror_to_session`` runs at a turn boundary, so it is alternation- and cache-safe.
    """
    per_job = job.get("attach_to_session")
    if isinstance(per_job, bool):
        return per_job
    try:
        if cfg is None:
            cfg = _sched.load_config() or {}
        return bool((cfg.get("cron", {}) or {}).get("mirror_delivery", False))
    except Exception:
        return False


def _target_matches_origin(origin: dict, platform_name: str, chat_id: str,
                           thread_id: Optional[str]) -> bool:
    """True when a delivery target is the job's own origin conversation. A pinned origin
    thread_id must match — a target without it is a different lane. Mirror eligibility for
    non-origin targets is decided by ``_target_mirror_eligible``."""
    if (
        not origin
        or str(origin.get("platform", "")).lower() != str(platform_name).lower()
        or str(origin.get("chat_id", "")) != str(chat_id)
    ):
        return False
    origin_thread = origin.get("thread_id")
    return origin_thread is None or str(origin_thread) == str(thread_id or "")


# Provenance rank for the dedup OR-merge in _resolve_delivery_targets (higher = stronger mirror
# claim). Broadcasts rank 0 so "origin,all"/"all,origin" keep the origin tag regardless of order.
_MIRROR_PROVENANCE_RANK = {"origin": 3, "origin_fallback": 2, "home": 2, "explicit": 1}


def _target_mirror_eligible(
    job: dict, target: dict, *, global_mirror: bool, origin_match: Optional[bool] = None) -> bool:
    """Whether a resolved delivery target may receive the transcript mirror. Origin targets:
    always. ``origin_fallback`` (deliver=origin with no captured origin → home channel, standing
    in for the primary conversation) and ``home`` (user-written bare-platform token, e.g.
    ``deliver: slack`` — deliberately addresses that platform's home channel): same flags as a
    true origin. ``explicit`` ``platform:chat_id``: ONLY with per-job ``attach_to_session: true``
    — the global flag must never write transcripts into arbitrary explicitly-addressed chats.
    Untagged broadcast expansions (``all``) are never eligible. ``origin_match`` may be
    precomputed."""
    if origin_match is None:
        origin = _resolve_origin(job) or {}
        origin_match = _target_matches_origin(
            origin, target.get("platform", ""), target.get("chat_id", ""), target.get("thread_id"))
    if origin_match:
        return True
    resolved_from = target.get("_resolved_from")
    if resolved_from in ("origin_fallback", "home"):
        # Same precedence as _cron_mirror_delivery_enabled (keep in sync): a per-job False must
        # beat a global True even for callers that don't pre-merge `global_mirror`.
        per_job = job.get("attach_to_session")
        return per_job if isinstance(per_job, bool) else bool(global_mirror)
    if resolved_from == "explicit":
        return job.get("attach_to_session") is True
    return False


def _inchannel_seed_allowed(*, is_dm: bool, user_id: Optional[str]) -> bool:
    """Whether the flat in_channel seed may run. Group keys are user-isolated
    (``…:group:<chat_id>:<user_id>``): seeding without a real user_id creates an orphan session no
    reply resolves to — worse than no seed. DM keys omit user_id, so DMs are always seedable."""
    return bool(is_dm or user_id)


def _redact_cron_payload(text: str, what: str) -> str:
    """Fail-closed secret redaction for anything a cron job emits outward.

    Every outward lane — chat message, session mirror, bot-chat turn — must apply the same policy,
    so the policy lives in one place. ``force=True`` because this is a safety boundary, not
    logging: the ``security.redact_secrets`` preference governs how much is scrubbed from the
    user's own logs and must not be able to turn scrubbing off on the way out to a chat (same
    reasoning as ``agent/subagents/live_log.py``). Empty input is returned as-is; any failure
    inside the redactor replaces the payload entirely rather than letting an unscanned value out.
    """
    if not text:
        return text
    try:
        from agent.redact import redact_sensitive_text
        return redact_sensitive_text(text, force=True)
    except Exception as e:
        logger.warning("Failed to redact secrets from cron %s: %s", what, e)
        return "[REDACTED - redaction failed]"


def _cron_display_name(job: dict) -> str:
    """Job name/id as it appears in outward-facing text. The mirror sinks and the thread title
    splice the job *name* around the redacted payload, and the name is user-controlled config — a
    name embedding a credential would re-leak it next to the scrubbed body."""
    return _redact_cron_payload(job.get("name") or job.get("id", "cron"), "job name")


def _cron_mirror_message(job: dict, text: str) -> str:
    return f"[Cron delivery: {_cron_display_name(job)}]\n{text}"


def _maybe_mirror_cron_delivery(
    job: dict, platform_name: str, chat_id: str, mirror_text: str, thread_id: Optional[str] = None,
    user_id: Optional[str] = None, *, enabled: bool = False,
) -> None:
    """Best-effort mirror of a cron delivery into the origin chat's session. No-op unless
    ``enabled`` (caller resolves it, scoped to the origin target). Rides the same
    ``mirror_to_session`` path as ``send_message``, passing ``user_id`` so user-isolated group
    chats resolve to the scheduling member. All failures swallowed — a successful delivery must
    never be reported failed because the mirror broke."""
    if not enabled:
        return
    text = (mirror_text or "").strip()
    if not text:
        return
    try:
        from gateway.mirror import mirror_to_session
        # The brief is not the agent speaking; an assistant-role mirror lands as assistant→assistant after
        # the agent's last turn and breaks strict alternation (issue #2221, the exact failure #2313
        # removed). A user-role turn collapses safely via repair_message_sequence's consecutive-user merge
        # on every provider, and the prefix preserves the "this came from cron" context that the dropped
        # SQLite mirror metadata would otherwise lose on replay.
        ok = mirror_to_session(
            platform_name, str(chat_id), _cron_mirror_message(job, text),
            source_label="cron", thread_id=thread_id, user_id=user_id, role="user")
        if ok:
            logger.info(
                "Job '%s': mirrored delivery into %s:%s session transcript",
                job.get("id", "?"), platform_name, chat_id)
        else:
            logger.debug(
                "Job '%s': delivery mirror skipped for %s:%s "
                "(no matching gateway session — cold start)",
                job.get("id", "?"), platform_name, chat_id)
    except Exception as e:
        logger.debug(
            "Job '%s': delivery mirror failed for %s:%s: %s", job.get("id", "?"), platform_name,
            chat_id, e,
        )


# chat_type slot a platform's adapter puts on a NON-DM in-thread reply. Discord (and the default)
# key the shared "thread" lane; Slack, Matrix and Telegram (forum topics: ``_build_message_event``
# types every supergroup "group") keep the parent channel/room's "group" — a seed on the wrong slot
# is a row no reply ever resolves to (#111896, #112918).
_THREAD_REPLY_CHAT_TYPE = {"slack": "group", "matrix": "group", "telegram": "group"}


def _open_continuable_cron_thread(job: dict, adapter, chat_id: str, loop) -> Optional[str]:
    """Open a thread for a continuable cron job via ``adapter.create_handoff_thread``. Returns the
    thread_id, or ``None`` (no thread primitive / failed) = caller falls back to the DM mirror."""
    create_thread = getattr(adapter, "create_handoff_thread", None)
    if not callable(create_thread) or loop is None:
        return None
    thread_name = f"Hermes — {_cron_display_name(job)}"
    try:
        from agent.async_utils import safe_schedule_threadsafe
        coro = create_thread(str(chat_id), thread_name)
        future = safe_schedule_threadsafe(coro, loop)  # type: ignore[arg-type]
        if future is None:
            return None
        new_thread_id = future.result(timeout=30)
        return str(new_thread_id) if new_thread_id else None
    except Exception as e:
        logger.debug(
            "Job '%s': create_handoff_thread failed on %s — falling back to "
            "DM-session mirror: %s",
            job.get("id", "?"), getattr(adapter, "name", "?"), e)
        return None


def _seed_cron_session(
    job: dict, adapter, platform_name: str, chat_id: str, text: str, *, thread_id: Optional[str],
    chat_type: str, user_id: Optional[str], user_name: Optional[str] = None,
    chat_name: Optional[str], scope_id: Optional[str], discord_keys_on_thread: bool = False,
) -> bool:
    """Create the session row (so the mirror has a target) and mirror the brief as a USER turn.
    The seeded key must equal the reply's ``build_session_key``: chat_type, user_id, thread_id and
    scope_id (Slack team id) are all part of it, so callers pass exactly what the reply carries."""
    from gateway.config import Platform
    from gateway.session import SessionSource
    from gateway.mirror import mirror_to_session
    seeded_session_id: Optional[str] = None
    session_store = getattr(adapter, "_session_store", None)
    if session_store is not None:
        try:
            platform_enum = Platform(platform_name.lower())
        except (ValueError, KeyError):
            platform_enum = None
        if platform_enum is not None:
            # Discord keys in-thread messages with chat_id == thread_id; Slack/Telegram use the
            # parent channel.
            seed_chat_id = (
                str(thread_id)
                if discord_keys_on_thread and platform_enum == Platform.DISCORD
                else str(chat_id)
            )
            dest_source = SessionSource(
                platform=platform_enum, chat_id=seed_chat_id, chat_name=chat_name,
                chat_type=chat_type,
                user_id=user_id, user_name=user_name, thread_id=thread_id,
                scope_id=str(scope_id) if scope_id else None)
            # Create the row and pass its exact id to the mirror — origin-heuristic rediscovery
            # bails on populated chats.
            _entry = session_store.get_or_create_session(dest_source)
            seeded_session_id = getattr(_entry, "session_id", None)
    return mirror_to_session(
        platform_name, str(chat_id), _cron_mirror_message(job, text),
        source_label="cron", thread_id=thread_id, user_id=user_id, role="user",
        session_id=seeded_session_id,
    )


def _seed_cron_thread_session(
    job: dict, adapter, platform_name: str, chat_id: str, thread_id: str, mirror_text: str,
    chat_name: Optional[str] = None, is_dm: bool = False, scope_id: Optional[str] = None,
) -> None:
    """Seed the freshly-opened cron thread's session with the brief (never raises), else the
    user's in-thread reply resolves to a transcript without it. Threads are participant-shared
    (no real user_id); a DM thread must seed ``chat_type="dm"`` — DM-thread replies route through
    the DM arm (``…:dm:<chat>:<thread>``), so a "thread"-typed seed is a row no DM reply hits.
    Non-DM threads seed the slot the platform's adapter puts on an in-thread reply
    (``_THREAD_REPLY_CHAT_TYPE``)."""
    text = (mirror_text or "").strip()
    if not text:
        return
    try:
        ok = _seed_cron_session(
            job, adapter, platform_name, chat_id, text,
            thread_id=str(thread_id),
            chat_type="dm" if is_dm else _THREAD_REPLY_CHAT_TYPE.get(platform_name.lower(), "thread"),
            user_id="system:cron", user_name="Cron", chat_name=chat_name, scope_id=scope_id,
            discord_keys_on_thread=True)
        if ok:
            logger.info(
                "Job '%s': opened continuable thread %s on %s:%s and seeded the brief",
                job.get("id", "?"), thread_id, platform_name, chat_id)
        else:
            logger.warning(
                "Job '%s': thread seed did NOT land on %s:%s thread=%s — an "
                "in-thread reply will not see this brief",
                job.get("id", "?"), platform_name, chat_id, thread_id)
    except Exception as e:
        # WARNING, not debug: a silent seed failure IS the continuation-amnesia bug.
        logger.warning(
            "Job '%s': seeding cron thread session failed for %s:%s:%s: %s",
            job.get("id", "?"), platform_name, chat_id, thread_id, e)


def _seed_cron_channel_session(
    job: dict, adapter, platform_name: str, chat_id: str, mirror_text: str, *, is_dm: bool,
    user_id: Optional[str], chat_name: Optional[str] = None, scope_id: Optional[str] = None,
) -> bool:
    """Seed the FLAT (thread_id=None) session for an ``in_channel`` delivery; True on success.
    ``mirror_to_session`` only APPENDS to an existing session and the flat row is only created by
    an inbound human message, so create the row first or the brief is silently dropped. Group keys
    are user-isolated (``…:group:<chat_id>:<user_id>``): the seed MUST carry the origin's real
    user_id, not ``system:cron``; DM keys omit user_id. chat_type mirrors the inbound handler."""
    text = (mirror_text or "").strip()
    if not text:
        return False
    try:
        chat_type = "dm" if is_dm else "group"
        ok = _seed_cron_session(
            job, adapter, platform_name, chat_id, text,
            thread_id=None,  # flat — the whole-channel/DM session
            chat_type=chat_type, user_id=str(user_id) if user_id else None,
            chat_name=chat_name, scope_id=scope_id,
        )
        if ok:
            logger.info(
                "Job '%s': seeded flat in_channel session on %s:%s (chat_type=%s)",
                job.get("id", "?"), platform_name, chat_id, chat_type)
        return bool(ok)
    except Exception as e:
        # WARNING, not debug: a silent seed failure IS the continuation-amnesia bug.
        logger.warning(
            "Job '%s': seeding in_channel session failed for %s:%s: %s",
            job.get("id", "?"), platform_name, chat_id, e)
        return False


def _cron_job_origin_log_suffix(job: dict) -> str:
    """Secret-free provenance suffix (origin platform/chat/source-IP fields) for security warnings
    about a bad stored ``context_from`` reference, where no live request object exists."""
    origin = job.get("origin")
    if not isinstance(origin, dict):
        return ""
    fields = []
    for key in ("platform", "chat_id", "thread_id", "source_ip", "remote", "forwarded_for"):
        value = origin.get(key)
        if value is None:
            continue
        text = str(value).replace("\r", " ").replace("\n", " ").strip()
        if text:
            fields.append(f"origin_{key}={text[:200]!r}")
    return " " + " ".join(fields) if fields else ""


def _relay_fronted_delivery_platforms(connected: set) -> set:
    """Logical platforms deliverable through a connected relay. ``get_connected_platforms()`` only
    sees native platforms; fronted ones come from the same ``GATEWAY_RELAY_PLATFORMS`` stamp
    fire-time routing uses (validation symmetric with routing). No relay -> empty set."""
    if "relay" not in connected:
        return set()
    try:
        from gateway.relay import relay_fronted_platforms
        return relay_fronted_platforms()
    except Exception:
        logger.debug("relay fronted-platform lookup failed", exc_info=True)
        return set()


def cron_delivery_targets() -> list[dict]:
    """Platforms a cron job can auto-deliver to (single source of truth for UIs): valid delivery
    platform AND gateway-configured; ``home_target_set`` flags whether the home channel exists.
    ``{"id", "name", "home_target_set", "home_env_var"}`` dicts in canonical order; callers
    prepend the implicit ``local`` option themselves."""
    targets: list[dict] = []
    try:
        from gateway.config import load_gateway_config
        connected = {p.value for p in load_gateway_config().get_connected_platforms()}
        connected |= _relay_fronted_delivery_platforms(connected)
    except Exception:
        logger.debug("cron_delivery_targets: gateway config unavailable", exc_info=True)
        connected = set()

    for name in _iter_home_target_platforms():
        if name not in connected or not _is_known_delivery_platform(name):
            continue
        targets.append({
            "id": name,
            "name": name.replace("_", " ").title(),
            "home_target_set": bool(_get_home_target_chat_id(name)),
            "home_env_var": _resolve_home_env_var(name) or None})

    # Bot Chat targets: one per local profile (machine-local; no gateway config or home channel).
    try:
        from hermes_cli.profiles import list_profile_names
        for profile_name in list_profile_names():
            targets.append({
                "id": f"{BOT_CHAT_PLATFORM}:{profile_name}",
                "name": f"Bot Chat ({profile_name})",
                "home_target_set": True,
                "home_env_var": None})
    except Exception:
        logger.debug("cron_delivery_targets: profile listing unavailable", exc_info=True)
    return targets


def _origin_thread_is_stale(origin: dict) -> bool:
    """True when a Slack origin's thread is a stale creation-turn artifact. Thread-per-message
    Slack stamps each top-level message id as the session thread (a KEY, not a location); old jobs
    carry it as ``origin.thread_id``. Heuristic: if the origin chat IS the Slack home chat, the
    pinned thread is that artifact and delivery goes top-level (or to the home target's thread)."""
    if str(origin.get("platform") or "").lower() != "slack" or not origin.get("thread_id"):
        return False
    home_chat = _get_home_target_chat_id("slack")
    return bool(home_chat) and str(origin.get("chat_id")) == str(home_chat)


def _origin_delivery_thread(origin: dict):
    """The thread a deliver=origin job should use, stale stamps dropped."""
    if _origin_thread_is_stale(origin):
        return _get_home_target_thread_id("slack") or None
    return origin.get("thread_id")


def _home_target(platform_name: str, chat_id: str, resolved_from: Optional[str] = None) -> dict:
    """Target dict for a platform's configured home channel (+ optional mirror provenance)."""
    target = {
        "platform": platform_name,
        "chat_id": chat_id,
        "thread_id": _get_home_target_thread_id(platform_name)}
    if resolved_from:
        target["_resolved_from"] = resolved_from
    return target


# v0.23.6 adoption merge: both parents diverged this function (fork 16, upstream 20 at
# the tag) and the conflicted resolution is their union (87 shared + 16 fork + 25 upstream
# branches); a decomposition into topic helpers is the post-adoption follow-up.
# health: allow CC -- adoption union resolution; decomposition is the follow-up
def _resolve_single_delivery_target(
    job: dict, deliver_value: str, *, from_broadcast: bool = False, skipped: Optional[list] = None
) -> Optional[dict]:
    """Resolve one concrete auto-delivery target for a cron job.

    ``from_broadcast`` marks a bare-platform token that was produced by expanding a broadcast
    token (``all``) rather than written by the user; broadcast expansions carry no mirror
    provenance (fan-out is never continuable), while a user-written bare platform token is a
    deliberate home-channel address and gets the ``home`` tag. ``skipped`` collects the error of
    each saved home the origin fallback passed over because its platform plugin is not loaded."""
    origin = _resolve_origin(job)
    if deliver_value == "local":
        return None
    if _inbox.is_inbox_token(deliver_value):
        return _inbox.target_for(job, lambda: _resolve_single_delivery_target(job, "origin", skipped=skipped))
    room_address = parse_room_deliver_token(deliver_value)
    if room_address is not None:
        return resolve_room_target(job, room_address)
    # Must precede the generic platform:chat_id split so the profile name isn't parsed as chat_id.
    bot_chat_profile = parse_bot_chat_deliver_token(deliver_value)
    if bot_chat_profile is not None:
        return _resolve_bot_chat_target(job, bot_chat_profile)

    if deliver_value == "origin":
        if origin:
            return {
                "platform": origin["platform"],
                "chat_id": str(origin["chat_id"]),
                "thread_id": _origin_delivery_thread(origin),
                "_resolved_from": "origin",  # provenance for _target_mirror_eligible
            }
        # No origin (API/script job): fall back to a home channel instead of silently dropping. A saved
        # home ranked ahead of the one chosen but whose plugin is not loaded is reported, not skipped silently.
        deliverable = list(_iter_home_target_platforms())
        unloaded = [n for n in _unloaded._unloaded_home_platforms() if n not in deliverable]
        for platform_name in _home_target_order(deliverable + unloaded):
            if platform_name in unloaded:
                _unloaded._note_unloaded_homes([platform_name], skipped)
                continue
            chat_id = _get_home_target_chat_id(platform_name)
            if chat_id:
                logger.info(
                    "Job '%s' has deliver=origin but no origin; falling back to %s home channel",
                    job.get("name", job.get("id", "?")), platform_name)
                # Stands in for the primary conversation (NOT a broadcast): mirror-eligible.
                return _home_target(platform_name, chat_id, "origin_fallback")
        return None

    if ":" in deliver_value:
        platform_name, rest = deliver_value.split(":", 1)
        platform_key = platform_name.lower()
        from gateway.outbound.send import prepare_send_message_platforms, resolve_send_target
        prepare_send_message_platforms()
        # pass_unresolved_references: no model in the loop to react; an unknown-to-directory target
        # must reach the adapter as written or the job's output is silently lost.
        chat_id, thread_id, resolution_error = resolve_send_target(
            platform_key, rest, pass_unresolved_references=True)
        if resolution_error and _unloaded.moved_platform_hint(platform_key):
            # No plugin here to parse it; resolve_cron_destination sends it only where a route serves it.
            chat_id, thread_id, resolution_error = _unloaded._moved_platform_ref(platform_key, rest)
        if resolution_error:
            # Recorded in the run result, not only logged: another target reaching its chat must not
            # hide this one (a saved route to a platform that left core carries its install command).
            logger.warning("Invalid cron delivery target '%s': %s", deliver_value, resolution_error)
            if skipped is not None:
                skipped.append(f"delivery target '{deliver_value}' skipped: {resolution_error}")
            return None
        # Chat-only target on the origin chat adopts the origin lane where it is a durable place
        # (Telegram topic, Slack thread); Matrix/Mattermost threads are per-message ids -> top-level.
        if (
            thread_id is None and platform_key in ("telegram", "slack")
            and origin
            and str(origin.get("platform") or "").lower() == platform_key
            and str(origin.get("chat_id")) == str(chat_id)
            and origin.get("thread_id")
            and not _origin_thread_is_stale(origin)
        ):
            thread_id = origin.get("thread_id")
        return {
            "platform": platform_name,
            "chat_id": chat_id,
            "thread_id": thread_id,
            "_resolved_from": "explicit",  # mirror-eligible only under attach_to_session opt-in
        }
    platform_name = deliver_value
    # Bare "api_server" is a transcript address, not a home-channel platform: the
    # target is the ORIGIN session id (chat_id IS the session id for this
    # surface; _deliver_to_api_server_transcript appends there). No env/home
    # fallback exists — with no origin the target does not resolve.
    # NOTE: read the RAW origin, not the push-filtered one — _resolve_origin drops
    # api_server origins (d5d653c2f0) for the deliver=origin home-channel fallback,
    # but THIS lane is exactly what makes an api_server origin deliverable again.
    if platform_name.lower() == "api_server":
        raw_origin = job.get("origin")
        if (
            isinstance(raw_origin, dict)
            and str(raw_origin.get("platform") or "").lower() == "api_server"
            and raw_origin.get("chat_id")
        ):
            return {
                "platform": platform_name,
                "chat_id": str(raw_origin["chat_id"]),
                "thread_id": None,
                "_resolved_from": "home",  # mirror-eligible primary conversation
            }
        return None
    home_provenance = None if from_broadcast else "home"
    if origin and origin.get("platform") == platform_name:
        chat_id = _get_home_target_chat_id(platform_name)
        if chat_id:
            return _home_target(platform_name, chat_id, home_provenance)
        # No home configured: falls back to the origin chat. No tag needed — the
        # origin-match check in _target_mirror_eligible already covers this target.
        return {
            "platform": platform_name,
            "chat_id": str(origin["chat_id"]),
            "thread_id": origin.get("thread_id"),
        }
    if not _is_known_delivery_platform(platform_name):
        if saved := [n for n in _unloaded._unloaded_home_platforms() if n == platform_name.lower()]:
            _unloaded._note_unloaded_homes(saved, skipped)
        elif (hint := _unloaded.moved_platform_hint(platform_name)) and skipped is not None:
            # A bare route to a moved platform (home in its *_HOME_CHANNEL env) is reported, never dropped.
            skipped.append(f"delivery target '{deliver_value}' skipped: no loaded plugin provides it{hint}")
        return None
    chat_id = _get_home_target_chat_id(platform_name)
    return _home_target(platform_name, chat_id, home_provenance) if chat_id else None


def _deliver_to_api_server_transcript(
    job: dict, chat_id: str, content: str
) -> Optional[str]:
    """Deliver job output into an api_server session's transcript.

    The API server is a stateless request/response surface: there is no push
    lane and ``send()`` is a permanent stub ("API server uses HTTP
    request/response, not send()"), so BOTH the live-adapter and standalone
    lanes dead-end for it. The one delivery primitive that works is the
    transcript itself — the same visibility model gateway/wake.py documents
    for this platform (the output is visible the next time the client polls
    or reopens the conversation, and a later turn in that session sees it in
    history). The target chat_id for an api_server origin IS the raw session
    id.

    Written as a user-role message with a ``[Cron delivery]`` prefix (role
    parity with ``_maybe_mirror_cron_delivery`` — an assistant-role splice
    after the agent's last turn breaks strict alternation on replay).

    Returns None on success, or an error string for ``last_delivery_error``
    that names the ACTUAL failure (missing session) instead of the dead
    send() stub's message.
    """
    text = (content or "").strip()
    if not text:
        return None
    job_label = job.get("name") or job.get("id") or "cron"
    try:
        from hermes_state import SessionDB

        db = SessionDB()
    except Exception as e:
        return f"api_server transcript delivery failed (session db): {e}"
    try:
        try:
            session_row = db.get_session(chat_id)
        except Exception as e:
            return f"api_server transcript delivery failed (session lookup): {e}"
        if session_row is None:
            # Resolve compression lineage: an origin chat_id may be a rotated
            # parent whose live tip moved on. State.db's own resolve handles it.
            try:
                latest = db.resolve_resume_session_id(chat_id)
            except Exception:
                latest = None
            if latest and latest != chat_id:
                chat_id = latest
            else:
                return (
                    f"api_server target session {chat_id} does not exist; "
                    "deliver to an explicit platform, or re-create the job "
                    "from a live session"
                )
        try:
            db.append_message(
                session_id=chat_id,
                role="user",
                content=f"[Cron delivery: {job_label}]\n{text}",
            )
        except Exception as e:
            return f"api_server transcript delivery failed (append): {e}"
        logger.info(
            "Job '%s': delivered to api_server session %s transcript",
            job.get("id", "?"), chat_id,
        )
        return None
    finally:
        try:
            db.close()
        except Exception:
            pass
def _get_standalone_send_timeout() -> int:
    """Wall-clock bound for one standalone-lane send (#115469).

    ``_send_to_platform``'s gateway-loop dispatch deliberately awaits its future with no
    timeout ("the adapter and outer run_async bound the wait") — but on this lane the
    outer runner is a bare ``asyncio.run``, not ``tools.context.run_async``, so without a
    bound here a reconnecting transport pins the run (and the restart drain behind it)
    indefinitely. Mirrors the sibling lanes: live dispatch ``future.result(timeout=60)``,
    thread fallback ``result(timeout=30)``. ``cron.standalone_send_timeout_seconds``;
    default 60."""
    try:
        cfg = _sched.load_config()
        value = int(cfg.get("cron", {}).get("standalone_send_timeout_seconds", 60))
        return value if value > 0 else 60
    except Exception:
        return 60


def bot_chat_message(job: dict, content: str) -> str:
    """The inbound Bot Chat turn text for one cron output.

    Outward lane: this text becomes an inbound turn in another profile's Bot Chat through the
    live owner's durable admission record, so it gets the same fail-closed scrub as the chat
    message and the session mirror; the admitted record carries the scrubbed copy, never the raw
    output.
    """
    content = _redact_cron_payload(content, "bot-chat payload")
    job_name = _redact_cron_payload(job.get("name", job.get("id", "?")), "job name")
    return (
        f'[Cronjob "{job_name}" output — '
        f"scheduled job, not the user. Review it, act on anything that needs action, and "
        f"summarize for the chat.]\n\n{content}"
    )


def _deliver_to_bot_chat(job: dict, content: str, profile: str, *,
                         for_failure: bool = False) -> Optional[str]:
    """Admit job output to the target profile's authority as a real inbound Bot Chat turn.

    None means the target's durable receipt is settled (or a failure notice was recorded as
    ``suppressed`` — a durable disposition, never a send — and flagged on the job); anything
    else is an explicit unverified status string so Optional[str] callers cannot misreport
    admission as delivery. ``profile`` is ``""`` for the job's own profile. There is no
    second-writer fallback: a target whose authority is not ready gets the payload parked under
    the same delivery id (``cron.bot_chat_legacy.defer``) and admitted by a later tick.
    """
    import hashlib
    import json
    import uuid
    from hermes_constants import get_hermes_home
    from hermes_cli.profiles import get_profile_dir
    from bots.live_delivery import (
        deliver_to_live_owner, find_canonical_live_owner, read_delivery_result,
    )

    job_id = job.get("id", "?")
    profile_label = profile or "(own)"
    message = bot_chat_message(job, content)
    try:
        source_home = get_hermes_home().resolve()
        home = (get_profile_dir(profile) if profile else source_home).resolve()
        from gateway.warning_notifications import warning_notifications_enabled
        from hermes_cli.config_effective import load_user_config_effective
        suppress_notification = for_failure and not warning_notifications_enabled(
            BOT_CHAT_POLICY_PLATFORM, load_user_config_effective(home / "config.yaml"))
        # run_one_job/claim_fire attach the durable execution id before delivery. The
        # transient fallback supports direct helper callers, never deduping recurring
        # runs by their (potentially identical) output or previous last_run timestamp.
        run_id = job.get("execution_id")
        if not run_id:
            run_id = job.setdefault("_bot_chat_run_id", uuid.uuid4().hex)
        key = hashlib.sha256(json.dumps(
            [str(source_home), job_id, str(run_id), str(home)],
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        # Read BEFORE discovery: the previous owner may have exited after accepting.
        receipt = read_delivery_result(home, key)
        target = f"bot-chat:{profile_label}"
        if receipt is None and suppress_notification:
            # Suppression is a durable disposition, not a send: the failure notice is booked
            # against the job and never handed to the owner (the target profile hides
            # warning notifications).
            job.setdefault("_bot_chat_delivery_receipts", {})[target] = {
                "status": "suppressed", "delivery_id": key}
            job["_notification_all_targets_suppressed"] = True
            return None
        if receipt is None:
            try:
                owner = find_canonical_live_owner(home)
            except ValueError:  # the target's gateway is down or starting: not a disposition
                from cron.bot_chat_legacy import defer
                defer(key, job, content, home, for_failure=for_failure)
                job.setdefault("_bot_chat_delivery_receipts", {})[target] = {"status": "queued", "delivery_id": key}
                return f"{target} queued (receipt {key}): target profile not running; admitted once it is"
            if owner is None:
                return f"bot-chat delivery to profile '{profile_label}' unverified: no canonical Bot Chat"
            # A failure notice rides as ``diagnostic`` so the target's reply stays muted.
            receipt = deliver_to_live_owner(home, owner, message, delivery_id=key,
                **({"notification_category": "diagnostic"} if for_failure else {}))
        if (receipt["message"] != message
                or receipt.get("notification_category", "result") != ("diagnostic" if for_failure else "result")):
            raise ValueError("delivery id already belongs to a different payload")
        status = receipt["status"]
        receipts = job.setdefault("_bot_chat_delivery_receipts", {})
        receipts[target] = {"status": status, "delivery_id": key}
        logger.info("Job '%s': Bot Chat %s receipt=%s status=%s",
                    job_id, profile_label, key, status)
        if status == "settled":
            return None
        detail = ("completion unverified; do not resend" if status in ("queued", "claimed")
                  else receipt.get("error") or receipt.get("reason") or "not completed")
        return f"{target} {status} (receipt {key}): {detail}"
    except Exception as exc:
        return f"bot-chat delivery to profile '{profile_label}' unverified: {exc}"


def _normalize_deliver_value(deliver) -> str:
    """Normalize ``deliver`` to its canonical comma-separated string; ``"local"`` when falsy.
    Lists/tuples (MCP clients, hand-edited jobs.json) are flattened — ``str(["telegram"])`` would
    yield ``"['telegram']"`` and fail resolution silently."""
    if deliver is None or deliver == "":
        return "local"
    if isinstance(deliver, (list, tuple)):
        parts = [str(p).strip() for p in deliver if str(p).strip()]
        return ",".join(parts) if parts else "local"
    return str(deliver)


# Routing tokens resolve at fire time (a job outlives platform wiring). ``all`` = platforms with a
# configured home chat_id (_expand_routing_tokens); ``bot-chat`` is NOT in ``all`` (costs a turn).
_ROUTING_TOKENS = frozenset({"all"})

# Pseudo-platform: deliver output as a real inbound turn into a profile's "Bot Chat" (not a mirror).
# ``bot-chat`` = own profile; ``bot-chat:<name>`` = named profile on THIS machine.
BOT_CHAT_PLATFORM = "bot-chat"
# Bot Chat is the TUI/Desktop transcript, so its warning policy is display.platforms.tui.
BOT_CHAT_POLICY_PLATFORM = "tui"


def parse_bot_chat_deliver_token(part: str) -> Optional[str]:
    """``bot-chat[:<name>]`` → ``""`` (own profile), the name, or ``None`` if not a bot-chat
    token. Token is case-insensitive; the name is normalized later by the profile layer."""
    raw = (part or "").strip()
    lowered = raw.lower()
    if lowered == BOT_CHAT_PLATFORM:
        return ""
    prefix = BOT_CHAT_PLATFORM + ":"
    if lowered.startswith(prefix):
        return raw[len(prefix):].strip()
    return None


def _resolve_bot_chat_target(job: dict, profile_arg: str) -> Optional[dict]:
    """Resolve a bot-chat token to a delivery target. ``""`` = own profile (no ``-p`` needed);
    otherwise the profile must exist locally — cross-machine delivery is intentionally unsupported
    so same-named profiles on other gateways can never be targeted by accident."""
    if not profile_arg:
        return {"platform": BOT_CHAT_PLATFORM, "chat_id": "", "thread_id": None}
    try:
        from hermes_cli.profiles import normalize_profile_name, profile_exists
        canon = normalize_profile_name(profile_arg)
        if not profile_exists(canon):
            logger.warning(
                "Job '%s': bot-chat delivery profile '%s' not found on this "
                "machine — skipping target",
                job.get("id", "?"), profile_arg)
            return None
        return {"platform": BOT_CHAT_PLATFORM, "chat_id": canon, "thread_id": None}
    except Exception:
        logger.warning(
            "Job '%s': failed to resolve bot-chat profile '%s'", job.get("id", "?"), profile_arg,
            exc_info=True,
        )
        return None


def _expand_routing_tokens(part: str) -> list[str]:
    """Expand ``all`` to every home-target platform with a configured chat_id; non-tokens pass
    through as a single-element list."""
    if part.lower() not in _ROUTING_TOKENS:
        return [part]
    return [p for p in _iter_home_target_platforms() if _get_home_target_chat_id(p)]


def _delivery_lane_value(job: dict, *, for_failure: bool = False):
    """Raw deliver-lane value for a run outcome: the failure lane when ``for_failure`` and the job
    overrides it, else ``deliver``. Bookkeeping (outcome classification, unresolved-origin, incident
    'alerted' marking) must read the SAME lane the notice was routed through (NS-788)."""
    if for_failure:
        failure_deliver = job.get("failure_deliver")
        if failure_deliver is not None and str(failure_deliver).strip():
            return failure_deliver
    return job.get("deliver", "local")


def _snapshot_delivery_job(job: Mapping[str, Any]) -> dict[str, Any]:
    """Capture the fields used by normal target resolution so mid-run edits do not affect hooks."""
    snapshot: dict[str, Any] = {
        "id": str(job["id"]),
        "name": str(job.get("name") or job["id"]),
    }
    if "deliver" in job:
        deliver = job["deliver"]
        snapshot["deliver"] = list(deliver) if isinstance(deliver, (list, tuple)) else deliver
    if "origin" in job:
        origin = job["origin"]
        snapshot["origin"] = dict(origin) if isinstance(origin, Mapping) else origin
    return snapshot


def _resolve_delivery_targets(
    job: dict, *, for_failure: bool = False, skipped: Optional[list] = None
) -> list[dict]:
    """Resolve auto-delivery targets from comma-separated ``deliver``; ``all`` expands to every
    platform with a home channel and combines with explicit targets. Dedup by (platform, chat_id,
    thread_id). ``for_failure=True`` (failure summaries, interrupted-run notices, drift/preflight
    alerts) resolves from ``failure_deliver`` INSTEAD when the job carries one —
    ``failure_deliver: local`` is the structural opt-out; absent, failures follow ``deliver``.
    ``skipped`` collects, once each, the error of every destination its platform plugin not being loaded
    left unreached: a saved home channel ``all``/``origin`` could not reach, and a destination whose platform
    left core with no route serving it (it names the install), so a run that reached the others reports it."""
    deliver = _normalize_deliver_value(_delivery_lane_value(job, for_failure=for_failure))
    if deliver == "local":
        return []

    seen = {}
    targets = []
    for raw in deliver.split(","):
        raw = raw.strip()
        if not raw:
            continue
        from_broadcast = raw.lower() in _ROUTING_TOKENS
        if from_broadcast:
            _unloaded._note_unloaded_homes(_unloaded._unloaded_home_platforms(), skipped)
        for part in _expand_routing_tokens(raw):
            target, error = resolve_cron_destination(job, part, from_broadcast=from_broadcast, skipped=skipped)
            if error and skipped is not None and error not in skipped:
                skipped.append(error)
            if not target:
                continue
            key = (target["platform"].lower(), str(target["chat_id"]), target.get("thread_id"))
            kept = seen.get(key)
            if kept is None:
                seen[key] = target
                targets.append(target)
            elif (
                # Keep origin/origin_fallback/home provenance regardless of broadcast token order.
                _MIRROR_PROVENANCE_RANK.get(str(target.get("_resolved_from") or ""), 0)
                > _MIRROR_PROVENANCE_RANK.get(str(kept.get("_resolved_from") or ""), 0)
            ):
                kept["_resolved_from"] = target.get("_resolved_from")
    return targets


def _origin_unresolved(job: dict, *, for_failure: bool = False) -> bool:
    """``deliver: origin`` with nothing to deliver to (no origin, no home): not a failure. An origin
    ``resolve_cron_destination`` refused (its platform left core, no route serves it) is not this
    case, nor a saved home skipped because its platform plugin is not loaded; the run still reports it."""
    skipped: list = []
    return (_normalize_deliver_value(_delivery_lane_value(job, for_failure=for_failure)) == "origin"
            and not _resolve_delivery_targets(job, for_failure=for_failure, skipped=skipped)
            and not skipped)


def _resolve_delivery_target(job: dict) -> Optional[dict]:
    """Resolve the concrete auto-delivery target for a cron job, if any."""
    targets = _resolve_delivery_targets(job)
    return targets[0] if targets else None


def _result_field(send_result, key: str, default=None):
    """Read ``key`` from a SendResult-like object or the plain dict the silence filter returns."""
    if isinstance(send_result, dict):
        return send_result.get(key, default)
    return getattr(send_result, key, default)


def _confirm_adapter_delivery(
    send_result, job_id: str = "?", unverified: Optional[list] = None) -> bool:
    """Return True only if ``send_result`` unambiguously confirms delivery. ``None`` or no
    ``success`` attr/key is NOT success (would log "delivered" while nothing was sent).
    ``delivered is False`` REJECTS even with truthy ``success`` (the silence-narration filter
    returns ``{"success": True, "delivered": False}``). No ``message_id``/``raw_response`` is still
    accepted (some adapters return a bare success) but logged at WARNING as UNVERIFIED.

    A live adapter that returns ``None`` (e.g. a swallowed exception, a busy platform, or a code path that
    returns early without producing a ``SendResult``) must NOT be treated as success — doing so causes the
    scheduler to log ``"delivered to <chat> via live adapter"`` while the gateway never actually sees the
    message (#47056).
    * No ``message_id`` and no ``raw_response`` means we have no positive evidence of a send. Telegram
    ``SendResult`` objects carry ``message_id``; the dict-filter shape does not. See #77763.
    """
    if send_result is None:
        return False
    if isinstance(send_result, dict):
        has_success = "success" in send_result
    else:
        has_success = hasattr(send_result, "success")
    if not has_success or not bool(_result_field(send_result, "success")):
        return False
    if _result_field(send_result, "delivered") is False:
        return False
    if (
        _result_field(send_result, "message_id") is None
        and not _result_field(send_result, "raw_response")
    ):
        logger.warning(
            "Job '%s': live adapter reported success with no delivery evidence "
            "(no message_id, no raw_response) — treating as delivered but "
            "UNVERIFIED",
            job_id)
        if unverified is not None:
            unverified.append(True)
    return True


def _is_channel_dm_topic(runtime_adapter: Any, chat_id: Any, loop: Any, job_id: str) -> bool:
    """Is an ambiguous ``telegram:<positive_chat_id>:<numeric_thread_id>`` target a channel
    Direct-Messages topic (``direct_messages_topic_id``) rather than a private-chat forum topic
    (``message_thread_id``)? Shape cannot decide; signal is ``get_chat_info`` type == ``channel``.
    Fails SAFE to False (thread routing) without a probe or on any probe error/timeout.

    Callers gate this on the ambiguous shape first (``telegram:<positive_chat_id>:<numeric_thread_id>``) —
    that shape is identical for both cases, so shape alone cannot decide (this was the #52060 regression).
    Probe the live adapter's ``get_chat_info`` once and only return True when the chat is a channel.
    See #22773.
    """
    # Resolve on the CLASS, not the instance: a MagicMock instance auto-creates a truthy
    # ``get_chat_info``, so an instance-level probe would misclassify test doubles.
    get_chat_info = getattr(type(runtime_adapter), "get_chat_info", None)
    if not callable(get_chat_info):
        return False
    try:
        from agent.async_utils import safe_schedule_threadsafe
        coro = get_chat_info(runtime_adapter, str(chat_id))
        future = safe_schedule_threadsafe(coro, loop)  # type: ignore[arg-type]
        if future is None:
            return False
        # Metadata-only call, so a shorter bound than the send waits is intentional.
        info = future.result(timeout=10)
    except Exception:
        logger.debug(
            "Job '%s': get_chat_info probe failed for chat=%s — "
            "defaulting to message_thread_id routing",
            job_id, chat_id, exc_info=True)
        return False
    is_channel = isinstance(info, dict) and str(info.get("type") or "").lower() == "channel"
    if is_channel:
        logger.info(
            "Job '%s': chat=%s is a channel — routing via direct_messages_topic_id",
            job_id, chat_id)
    return is_channel


def _cron_delivery_notify_enabled(cfg: Optional[dict]) -> bool:
    """Resolve ``cron.delivery.notify`` (default True). Only an explicit ``False`` disables; a
    missing/malformed section keeps the default so a typo cannot silently mute briefs."""
    try:
        cron_cfg = (cfg or {}).get("cron")
        delivery_cfg = cron_cfg.get("delivery") if isinstance(cron_cfg, dict) else None
        return not isinstance(delivery_cfg, dict) or delivery_cfg.get("notify", True) is not False
    except Exception:
        return True


def _record_delivery_verification(job: dict, unverified_targets: list) -> None:
    """Persist ``last_delivery_unverified``: list of ``platform:chat_id[:thread_id]`` targets acked with no
    evidence, or None, alongside queued Bot Chat receipts and ``last_delivery_reached_none`` (from the
    transient ``_delivery_reached_none``: no target received a failed delivery). Never raises."""
    new_value = list(unverified_targets) or None
    queued = {target: receipt for target, receipt in
              job.get("_bot_chat_delivery_receipts", {}).items()
              if receipt["status"] in ("queued", "claimed")} or None
    values = {key: value for key, value in {
        "last_delivery_unverified": new_value, "last_delivery_queued": queued,
        "last_delivery_reached_none": job.pop("_delivery_reached_none", None) or None,
    }.items() if (job.get(key) or None) != value}
    if not values:
        return
    job.update(values)
    try:
        from cron.jobs import update_job
        update_job(job["id"], values)
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("Job '%s': could not record delivery verification: %s", job.get("id"), exc)


@dataclass
class _TargetDelivery:
    """Per-target delivery state shared by the live-adapter and standalone lanes."""

    job: dict
    platform: Any
    platform_name: str
    chat_id: str
    thread_id: Optional[str]
    transport: Any
    pconfig: Any
    runtime_adapter: Any
    target_adapters: Any
    config: Any
    loop: Any
    notify_delivery: bool
    origin: dict
    origin_target: bool
    origin_user_id: Optional[str]
    is_dm_target: bool
    mirror_text: str
    mirror_this_target: bool
    in_channel_surface: bool
    inchannel_continuable: bool
    opened_thread_id: Optional[str]
    live_adapter_ready: bool = False
    force_document: bool = False  # [[as_document]]: images go unrecompressed
    live_error: Optional[str] = None  # the live lane's own rejection string, e.g. "send_path_degraded"
    # The adapter's SendResult.retryable verdict for live_error (carried by DeliverySendError on the
    # exception arm, read off the SendResult on the unconfirmed arm). The string alone is ambiguous —
    # Telegram's "Not connected" is retryable while the bot client rebuilds, permanent when the fatal
    # is not — so the queue gate keys on this flag, not on widening a string set.
    live_retryable: Optional[bool] = None
    standalone_in_flight: bool = False  # the standalone send may have delivered (timeout, lost answer, partial)

    @property
    def is_relay(self) -> bool:
        return self.transport is not None and self.transport.is_relay

    @property
    def where(self) -> str:
        # A topic-routed target without its thread id names the wrong lane in failure reports.
        base = f"{self.platform_name}:{self.chat_id}"
        return f"{base}:{self.thread_id}" if self.thread_id else base


def _note_target_error(job: dict, msg: str, errors: list) -> None:
    """Log a per-target delivery failure as a WARNING and record it in ``errors``."""
    logger.warning("Job '%s': %s", job["id"], msg)
    errors.append(msg)


def _warn_live_lane_failure(job: dict, msg: str, is_relay: bool) -> None:
    """Relay targets have no standalone fallback, so the log line must not promise one."""
    if is_relay:
        logger.warning("Job '%s': %s", job["id"], msg)
    else:
        logger.warning("Job '%s': %s, falling back to standalone", job["id"], msg)


def _prepare_target_delivery(
    job: dict, target: dict, *, adapters, loop, config, notify_delivery: bool, mirror_enabled: bool,
    mirror_text: str, delivery_errors: list,
) -> Optional[_TargetDelivery]:
    """Per-target prologue of ``_deliver_result``: origin/mirror/in_channel gates, transport
    resolution, continuable-thread open. None (error noted in ``delivery_errors``) if unservable."""
    from gateway.config import Platform
    platform_name = target["platform"]
    chat_id = target["chat_id"]
    thread_id = target.get("thread_id")

    origin = _resolve_origin(job) or {}
    origin_thread = origin.get("thread_id")
    if origin_thread and not thread_id:
        logger.warning(
            "Job '%s': origin has thread_id=%s but delivery target lost it (deliver=%s, target=%s)",
            job["id"], origin_thread, job.get("deliver", "local"), target)
    elif thread_id:
        logger.debug(
            "Job '%s': delivering to %s:%s thread_id=%s",
            job["id"], platform_name, chat_id, thread_id)

    # Mirror: origin, origin-less home fallback, user-written home, or explicit-target opt-in.
    origin_target = _target_matches_origin(origin, platform_name, chat_id, thread_id)
    mirror_this_target = mirror_enabled and _target_mirror_eligible(
        job, target, global_mirror=mirror_enabled, origin_match=origin_target)
    # Resolved for ANY origin match (not just mirror-enabled): the in_channel seed needs it too.
    origin_user_id = origin.get("user_id") if origin_target else None

    # DM shape for BOTH the flatten gate and seed chat_type (Slack DM ids start with "D").
    origin_chat_type = str(origin.get("chat_type") or "").lower()
    is_dm_target = origin_chat_type == "dm" or (
        not origin_chat_type and str(chat_id).startswith("D"))

    # in_channel gate shared by thread-flatten and flat seed — they MUST match or brief and
    # session land in different places. Origin qualifies unconditionally; others only when the
    # seed can create a resolvable session (_inchannel_seed_allowed).
    inchannel_continuable = origin_target or (
        mirror_this_target and _inchannel_seed_allowed(is_dm=is_dm_target, user_id=origin_user_id))

    # Plugin platform names create dynamic members via Platform._missing_().
    try:
        platform = Platform(platform_name.lower())
    except (ValueError, KeyError):
        from gateway.outbound.targets import unknown_platform_error
        _note_target_error(job, unknown_platform_error(platform_name), delivery_errors)
        return None

    resolved, resolve_err = _resolve_target_transport(
        job, platform, platform_name, target, adapters, config)
    if resolved is None:
        _note_target_error(job, resolve_err, delivery_errors)
        return None
    transport, pconfig, runtime_adapter, target_adapters = resolved

    # Live send needs a RUNNING loop, not just an adapter. Computed ONCE so the in_channel
    # thread_id clear below stays in lockstep with the seed (standalone cannot seed flat).
    live_adapter_ready = (
        runtime_adapter is not None
        and loop is not None
        and getattr(loop, "is_running", lambda: False)()
    )

    # Continuable surface (D1/D2/D6) from platform config ``extra``; default "thread".
    # ``in_channel`` delivers FLAT so a plain channel reply continues via the shared session
    # ``(platform, chat_id, None)``. Unsupported adapters fail SAFE to thread.
    in_channel_surface = _resolve_cron_surface_mode(pconfig, platform_name) == "in_channel"
    if (
        in_channel_surface
        and runtime_adapter is not None
        and not _inchannel_surface_supported(runtime_adapter, platform_name)
    ):
        logger.debug(
            "Job '%s': cron_continuable_surface=in_channel not supported on %s, using thread",
            job.get("id", "?"), platform_name)
        in_channel_surface = False
    if in_channel_surface and inchannel_continuable and live_adapter_ready:
        # Force flat (D2): an inherited thread_id would never match the flat seed (None). Gated
        # on `inchannel_continuable` (SAME gate as the seed) AND `live_adapter_ready` (fallback
        # never seeds). Stay AFTER mirror_this_target/origin_user_id (need ORIGINAL thread_id).
        thread_id = None

    # Thread-preferred continuable cron: open a DEDICATED thread; its session is seeded after a
    # successful send. DM-only platforms return None → mirror the origin DM. in_channel SKIPS
    # this: it posts flat and _seed_cron_channel_session CREATES the session.
    opened_thread_id: Optional[str] = None
    if (
        mirror_this_target
        and not in_channel_surface
        and runtime_adapter is not None
        and loop is not None
        # Never override a target thread/topic unless the platform opted in AND it is the job's own
        # origin topic (#76548): an origin without a thread matches any thread as a wildcard, so a
        # topic the user named explicitly must not count as the origin's.
        and (not thread_id or (
            origin_target and _origin_thread_is(job, thread_id) and _fresh_thread_overrides_origin_topic(pconfig)))
    ):
        opened_thread_id = _open_continuable_cron_thread(
            job, runtime_adapter, chat_id, loop) or None
        if opened_thread_id:
            thread_id = opened_thread_id
    return _TargetDelivery(
        job=job, platform=platform, platform_name=platform_name, chat_id=chat_id,
        thread_id=thread_id, transport=transport, pconfig=pconfig, runtime_adapter=runtime_adapter,
        target_adapters=target_adapters, config=config, loop=loop, notify_delivery=notify_delivery,
        origin=origin, origin_target=origin_target, origin_user_id=origin_user_id,
        is_dm_target=is_dm_target, mirror_text=mirror_text, mirror_this_target=mirror_this_target,
        in_channel_surface=in_channel_surface, inchannel_continuable=inchannel_continuable,
        opened_thread_id=opened_thread_id, live_adapter_ready=live_adapter_ready)


def _unresolved_delivery_outcome(job: dict, for_failure: bool, skipped: list) -> Optional[str]:
    """``_deliver_result`` outcome when no target resolved: None (not a failure) for ``local`` and
    origin-less ``origin`` (CLI jobs never capture an origin — a spurious error every run), else
    an error string carrying ``skipped`` (destinations whose platform plugin is not loaded)."""
    deliver_value = _normalize_deliver_value(_delivery_lane_value(job, for_failure=for_failure))
    if deliver_value == "local":
        return None
    if deliver_value == "origin" and not skipped:
        logger.info(
            # deliver=origin with no resolvable origin and no configured home channels: treat as local
            # rather than reporting an error. CLI-created jobs never capture a {platform, chat_id} origin,
            # so failing here would make every CLI `deliver=origin` (or auto-detect) job emit a spurious "no
            # delivery target resolved" error on every run (#43014). The output is still persisted in
            # last_output for `cron list`/resume.
            "Job '%s': deliver=origin but no origin or home channels — "
            "skipping delivery (output saved in last_output)",
            job.get("name", job.get("id", "?")))
        return None
    msg = "; ".join([f"no delivery target resolved for deliver={deliver_value}", *skipped])
    logger.warning("Job '%s': %s", job["id"], msg)
    return msg


def _dispatch_special_platform_target(
    job: dict, content: str, cleaned_delivery_content: str, target: dict, *, for_failure: bool,
    delivery_errors: list, unverified_targets: list, user_cfg,
) -> tuple[int, int]:
    """Handle one delivery target owned by a special platform (bot-chat, room, local,
    api_server). Returns ``(suppressed_delta, reached_delta)`` when the target was consumed
    here (the caller adds them to its counters and ``continue``s); ``(-1, -1)`` means an
    ordinary push platform — the caller proceeds to the live/standalone lanes. The reached
    half feeds ``last_delivery_reached_none`` (upstream v0.23.2 delivery verification).
    Extracted from ``_deliver_result`` (code-health CC ratchet: the v0.22.7 adoption
    grew the dispatch to 22 > 20)."""
    if target["platform"] == BOT_CHAT_PLATFORM:
        # Bot Chat owns admission; never concurrently resume a live owner's transcript.
        bot_chat_error = _deliver_to_bot_chat(job, content, target["chat_id"], for_failure=for_failure)
        suppressed = job.pop("_notification_all_targets_suppressed", False)
        receipt = None
        if bot_chat_error:
            receipt_target = f"bot-chat:{target['chat_id'] or '(own)'}"
            receipt = job.get("_bot_chat_delivery_receipts", {}).get(receipt_target)
            if not receipt or receipt["status"] not in ("queued", "claimed"):
                delivery_errors.append(bot_chat_error)
            if receipt and receipt["status"] == "ambiguous":
                unverified_targets.append(bot_chat_error)
        # A queued, claimed or ambiguous send may still arrive; anything else reached nobody.
        reached = int(
            not bot_chat_error
            or bool(receipt and receipt["status"] in ("queued", "claimed", "ambiguous"))
        )
        return (1 if suppressed else 0), reached
    if target["platform"] == ROOM_PLATFORM:
        room_error = deliver_to_room(job, content, target["chat_id"], for_failure=for_failure)
        if room_error:
            delivery_errors.append(room_error)
        return 0, int(not room_error)
    if target["platform"] == "local":
        from gateway.session_cron import deliver_to_local_chat
        from hermes_constants import get_hermes_home
        local_error = deliver_to_local_chat(get_hermes_home(), target["chat_id"],
                                            cleaned_delivery_content, diagnostic=for_failure)
        if local_error:
            delivery_errors.append(local_error)
        return 0, int(not local_error)
    # api_server targets are transcript conversations, not push channels:
    # send() is a permanent stub on this platform, so deliver by appending
    # to the target session's transcript — the same visibility model the
    # kanban wake lane uses. The output becomes visible when the client
    # next polls history. The target chat_id for an api_server origin IS
    # the raw session id.
    if target["platform"] == "api_server":
        api_err = _deliver_to_api_server_transcript(
            job, target.get("chat_id") or "", content)
        if api_err:
            delivery_errors.append(api_err)
        return 0, int(not api_err)
    return -1, -1


def _should_wrap_cron_response(job: dict, user_cfg: Any) -> bool:
    """Whether to wrap delivered output in the cron header/footer. A bool per-job
    ``wrap_response`` overrides the global ``cron.wrap_response`` (read from the active
    profile); an unreadable or malformed config falls back to the default (wrap)."""
    if isinstance(job.get("wrap_response"), bool):
        return job["wrap_response"]
    cron_cfg = user_cfg.get("cron") if isinstance(user_cfg, dict) else None
    if not isinstance(cron_cfg, dict):
        return True
    # Truthiness, as the inline check this replaces used; YAML yields real bools here.
    return bool(cron_cfg.get("wrap_response", True))


def _deliver_result(
    job: dict, content: str, adapters=None, loop=None, *, for_failure: bool = False
) -> Optional[str]:
    """Deliver job output to the configured target(s). With ``adapters``/``loop`` (gateway
    running) the live adapter is tried first (E2EE rooms can't use the standalone HTTP path), then
    standalone fallback. ``for_failure=True`` routes failure-category notices through the job's
    ``failure_deliver`` override when present (NS-788). Returns None on success, else an error."""
    job.pop("_bot_chat_delivery_receipts", None)
    job.pop("_notification_all_targets_suppressed", None)
    skipped: list = []
    targets = _resolve_delivery_targets(job, for_failure=for_failure, skipped=skipped)
    if not targets:
        job["_delivery_reached_none"] = (
            outcome := _unresolved_delivery_outcome(job, for_failure, skipped)) is not None
        _record_delivery_verification(job, [])
        return outcome

    # Restart-safe workers have no live gateway adapters: hand the send back through a durable
    # queue so the current or replacement gateway performs it with relay/E2EE parity. The execution
    # id is the idempotency key (the queue never retries an uncertain claimed send). Match on THIS
    # job's own attempt: a worker's script may dispatch another job in-process (`hermes cron run`),
    # and that nested delivery must not be keyed under the outer execution id.
    external_execution = os.environ.get("_HERMES_CRON_EXTERNAL_WORKER", "")
    if (external_execution and adapters is None
            and external_execution == str(job.get("execution_id") or "")
            and any(target["platform"] not in (BOT_CHAT_PLATFORM, ROOM_PLATFORM, _inbox.INBOX_PLATFORM) for target in targets)):
        from cron.delivery_queue import enqueue_and_wait, get_status
        _record_delivery_verification(job, [])
        error = enqueue_and_wait(external_execution, job, content, for_failure=for_failure)
        delivery_status = get_status(external_execution)
        if delivery_status and delivery_status["status"] == "suppressed":
            job["_notification_all_targets_suppressed"] = True
        from cron.jobs import get_job
        refreshed = get_job(job["id"]) or {}
        job["last_delivery_queued"] = refreshed.get("last_delivery_queued")
        return error

    from gateway.config import load_gateway_config

    # user_cfg is loaded either way: the wrap decision and the delivery settings below reuse it.
    user_cfg = None
    with contextlib.suppress(Exception):
        user_cfg = _sched.load_config()
    wrap_response = _should_wrap_cron_response(job, user_cfg)
    # Mark live sends FINAL so the platform pushes them (Telegram "important" mode mutes otherwise).
    notify_delivery = _cron_delivery_notify_enabled(user_cfg)
    # Targets acked with NO evidence (bare SendResult(success=True) — Slack/Matrix/Mattermost);
    # persisted as ``last_delivery_unverified`` so `hermes cron list` shows it.
    unverified_targets: list = []
    if wrap_response:
        task_name = job.get("name", job["id"])
        delivery_content = (
            f"Cronjob Response: {task_name}\n"
            f"(job_id: {job.get('id', '')})\n"
            f"-------------\n\n"
            f"{content}\n\n"
            "To stop or manage this job, send me a new message "
            f"(e.g. \"stop reminder {task_name}\")."
        )
    else:
        delivery_content = content

    from gateway.platforms.base import BasePlatformAdapter
    # Bridge media-policy config into the env vars the path validator reads. The gateway does this
    # at boot; standalone runs (`hermes cron run`) did not, silently dropping files. Idempotent.
    from gateway.media_policy import apply_media_policy_env
    apply_media_policy_env(user_cfg)
    media_files, cleaned_delivery_content = BasePlatformAdapter.extract_media(delivery_content)
    # Redact at this single chokepoint, BEFORE the live-adapter / standalone send lanes below.
    # Shell-job stdout/stderr is already redacted where it is captured, but an LLM cron job's
    # response text reaches delivery unscanned — so a job that surfaced a credential (echoed a
    # failing curl with an API key, summarised a config file) sent it verbatim to the chat.
    cleaned_delivery_content = _redact_cron_payload(cleaned_delivery_content, "delivery content")
    requested_media = len(media_files)
    media_files = BasePlatformAdapter.filter_media_delivery_paths(media_files)
    # Policy-dropped attachments will never be sent on ANY lane — record them in run status.
    _policy_dropped = requested_media - len(media_files)
    policy_drop_errors = [
        f"{_policy_dropped} media attachment(s) dropped by media path "
        "policy (missing file, denied prefix, or strict-mode miss); "
        "see gateway.strict / media_delivery_allow_dirs in config.yaml"
    ] if _policy_dropped > 0 else []

    # Resolve the mirror gate ONCE (default off): successful deliveries are appended to the target
    # chat's session transcript. Mirror the CLEAN, unwrapped output (not the header/footer).
    try:
        mirror_enabled = _cron_mirror_delivery_enabled(job, user_cfg)
    except Exception:
        mirror_enabled = False
    # Independent of the mirror knob: continuable surfaces (in_channel) must seed even when
    # attach_to_session=false and cron.mirror_delivery=false, else the seed gets "" and fails.
    _, mirror_text = BasePlatformAdapter.extract_media(content)
    # Derived from the raw `content`, so it does NOT inherit the redaction above. Without this,
    # enabling the mirror writes an unredacted credential into the session transcript even though
    # the chat message itself was clean — and a transcript outlives the message.
    mirror_text = _redact_cron_payload((mirror_text or "").strip(), "mirror payload")

    try:
        config = load_gateway_config()
    except Exception as e:
        msg = f"failed to load gateway config: {e}"
        logger.error("Job '%s': %s", job["id"], msg)
        return msg

    for error in skipped:
        logger.warning("Job '%s': %s", job["id"], error)
    delivery_errors = list(skipped)
    reached = 0  # targets that received the text (bot chat / room / local count when error-free)
    suppressed_targets = 0  # local: `job` is snapshotted into durable deferred records mid-loop
    for target in targets:
        # A failure notice for a platform that hides warning notifications is a suppressed
        # disposition, not a send; requested (non-failure) results are never gated.
        from gateway.warning_notifications import warning_notifications_enabled
        if (for_failure and target["platform"] != BOT_CHAT_PLATFORM
                and not warning_notifications_enabled(target["platform"], user_cfg)):
            suppressed_targets += 1
            continue
        # Special platforms (bot-chat admission, room delivery, local transcripts, api_server
        # transcripts) own their own lanes; the helper consumed the target or it is a push one.
        special, reached_here = _dispatch_special_platform_target(
            job, content, cleaned_delivery_content, target, for_failure=for_failure,
            delivery_errors=delivery_errors, unverified_targets=unverified_targets,
            user_cfg=user_cfg)
        if special >= 0:
            suppressed_targets += special
            reached += reached_here
            continue

        t = _prepare_target_delivery(
            job, target, adapters=adapters, loop=loop, config=config,
            notify_delivery=notify_delivery,
            mirror_enabled=mirror_enabled, mirror_text=mirror_text, delivery_errors=delivery_errors)
        if t is None:
            continue
        t.force_document = "[[as_document]]" in content  # the job output, never the wrapped job name
        target_errors: list = []
        delivered = t.live_adapter_ready and _deliver_via_live_adapter(
            t, cleaned_delivery_content, media_files,
            target_errors=target_errors, delivery_errors=delivery_errors,
            unverified_targets=unverified_targets,
        )
        reached += bool(delivered or _deliver_standalone(t, cleaned_delivery_content, media_files, target_errors, delivery_errors))

    # Filter-time drops apply to every target; report them once. A run whose every target was
    # suppressed sent nothing, so there is no drop to report.
    if suppressed_targets == len(targets):
        job["_notification_all_targets_suppressed"] = True
    else:
        delivery_errors.extend(policy_drop_errors)
    job["_delivery_reached_none"] = bool(delivery_errors) and not reached
    _record_delivery_verification(job, unverified_targets)
    return "; ".join(delivery_errors) if delivery_errors else None


# Late-bound origin namespace (see module docstring). Imported LAST so this module is fully
# populated before ``scheduler`` re-exports from it.
from cron import scheduler as _sched
from cron.scheduler_delivery_home_targets import (
    _KNOWN_DELIVERY_PLATFORMS,
    _home_target_order,
    resolve_cron_destination,
    _env_home_target_chat_id,
    _get_config_home_channel,
    _get_home_target_chat_id,
    _get_home_target_thread_id,
    _home_env_lookup,
    _HOME_TARGET_PRIORITY,
    _is_known_delivery_platform,
    _iter_home_target_platforms,
    _plugin_cron_env_var,
    _resolve_home_env_var,
)
from cron.scheduler_delivery_room import (
    ROOM_PLATFORM, deliver_to_room, parse_room_deliver_token, resolve_room_target)
from cron import scheduler_delivery_origin as _origin
from cron.scheduler_delivery_media import _send_media_via_adapter
from cron import scheduler_preflight as _preflight
from cron import scheduler_script as _script
# The live send-side lives in its topical sibling (FILE_LINES cap split); imported here
# at the bottom so the names above are defined when it binds them. Upstream v0.23.2 moved
# the standalone sender pair into its own module (#125363, #127187 ledger hand-off) — that
# module is canonical for the pair; the live sibling still re-exports them for old patches.
from cron.scheduler_delivery_live import (  # bottom-of-module by design
    _LIVE_SEND_CONFIRM_TIMEOUT_SECS,
    _resolve_target_transport,
    _inchannel_surface_supported,
    _named_dm_topic,
    _live_route_metadata,
    _live_send_text,
    _resolve_named_dm_topic,
    _live_send_media,
    _seed_live_delivery_sessions,
    _deliver_via_live_adapter,
    _deliver_standalone,
)
from cron.scheduler_delivery_standalone import (
    _queue_for_live_reconnect, _standalone_send)
from cron import scheduler_delivery_unloaded as _unloaded
