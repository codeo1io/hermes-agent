"""Cron home-target resolution: env mirrors, config fallbacks, platform registry lookups.

Split out of ``cron/scheduler_delivery.py`` (code-health FILE_LINES): these helpers
resolve WHERE a cron delivery goes (the platform's home channel); the delivery flow
itself stays in the parent module. Moved code keeps its lint caps (root AGENTS.md).
"""

from __future__ import annotations

import contextlib
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_KNOWN_DELIVERY_PLATFORMS = frozenset({"webhook", "api_server"})

_HOME_TARGET_PRIORITY = (
    "matrix", "telegram", "discord", "slack", "signal", "mattermost", "sms", "email", "dingtalk",
    "feishu", "wecom", "weixin", "bluebubbles", "qqbot", "whatsapp", "whatsapp_cloud",
)

# Back-compat: primary env var -> previous name, consulted when the primary is unset.
_LEGACY_HOME_TARGET_ENV_VARS = {"QQBOT_HOME_CHANNEL": "QQ_HOME_CHANNEL"}


def _plugin_cron_env_var(platform_name: str) -> str:
    """Cron home-channel env var registered by a plugin ``PlatformEntry.cron_deliver_env_var``."""
    return getattr(_registry_entry(platform_name), "cron_deliver_env_var", None) or ""

def _is_known_delivery_platform(platform_name: str) -> bool:
    """Valid cron delivery platform: built-in, a plugin with a ``cron_deliver_env_var`` (read via the primary's
    registration for a moved platform), or a registered plugin platform (its home target then comes from
    config.yaml only)."""
    name = platform_name.lower()
    return (name in _KNOWN_DELIVERY_PLATFORMS or bool(_resolve_home_env_var(name))
            or getattr(_registry_entry(platform_name), "source", None) == "plugin")

def _resolve_home_env_var(platform_name: str) -> str:
    """Env var name for a platform's cron home channel (``PlatformEntry.cron_deliver_env_var``). A moved
    platform whose plugin is not loaded here takes the name from the primary's registration, else from what core
    read (a managed worker has no registration), so its home address resolves like an explicit chat and
    ``resolve_cron_destination`` sends it only where a route serves it."""
    name = platform_name.lower()
    env_var = _plugin_cron_env_var(name)
    if env_var or not _unloaded.moved_platform_hint(name):
        return env_var
    from hermes_cli.left_core_migration import platform_home_env_var
    return getattr(_unloaded._primary_registration(name), "cron_deliver_env_var", None) or platform_home_env_var(name)

def _get_config_home_channel(platform_name: str):
    """Persisted ``HomeChannel`` from gateway config — the canonical store ``/sethome`` writes.
    The ``<PLATFORM>_HOME_CHANNEL`` env var is only a best-effort mirror; relay-fronted platforms
    may exist solely in config.yaml, so reading only the env mirror would drop their delivery."""
    try:
        from gateway.config import load_gateway_config, Platform
        return load_gateway_config().get_home_channel(Platform(platform_name.lower()))
    except Exception:
        logger.debug(
            "config home_channel lookup failed for platform %r", platform_name, exc_info=True)
        return None


def _home_env_lookup(env_var: str, suffix: str = "", *, strip: bool = False) -> str:
    """Value of ``<env_var><suffix>``, falling back to the legacy name (same suffix) when unset.
    Reads via ``get_secret``, not ``os.getenv``: in a multiplex gateway the tick runs with the
    job-owning profile's secret scope (run_one_job sets it), so this resolves the OWNING profile's
    value, not the host environ. ``os.getenv`` only if the scope module is missing."""
    try:
        from agent.secret_scope import get_secret
    except Exception:
        get_secret = None  # type: ignore

    def read(name: str) -> str:
        value = (get_secret(name, "") or "") if get_secret is not None else os.getenv(name, "")
        return value.strip() if strip else value

    value = read(env_var + suffix)
    legacy = _LEGACY_HOME_TARGET_ENV_VARS.get(env_var)
    if not value and legacy:
        value = read(legacy + suffix)
    return value


def _env_home_target_chat_id(platform_name: str) -> str:
    """Home chat id from the env mirror only (no config).

    Reads through ``get_secret`` (not raw ``os.getenv``) so a profile-scoped secret scope wins in a
    multiplex gateway. ``DISCORD_HOME_CHANNEL`` lives in each profile's ``.env``; in a multiplex process the
    winning cron tick runs with the job-owning profile's scope installed (run_one_job sets it), so reading
    via ``get_secret`` resolves the OWNING profile's chat id rather than the host process's ``os.environ``
    (#83182, chat-id leg — the token leg was fixed earlier; chat id / thread id resolve through the same
    leak).
    """
    env_var = _resolve_home_env_var(platform_name)
    return _home_env_lookup(env_var) if env_var else ""


def _get_home_target_chat_id(platform_name: str) -> str:
    """Home target chat id: env var (first, so operator overrides win) → legacy env var →
    config.yaml ``home_channel`` → a moved platform's saved home."""
    value = _env_home_target_chat_id(platform_name)
    if value:
        return value
    home = _get_config_home_channel(platform_name)
    if home is None and _unloaded.moved_platform_hint(platform_name):
        return str(_unloaded._saved_home_channel(platform_name).get("chat_id") or "")
    return str(home.chat_id) if home is not None and home.chat_id else ""

def _get_home_target_thread_id(platform_name: str) -> Optional[str]:
    """Optional thread/topic id for a platform home target. Telegram: ``TELEGRAM_CRON_THREAD_ID``
    overrides ``TELEGRAM_HOME_CHANNEL_THREAD_ID`` — in topic mode a root-DM delivery lands in the
    system-only lobby where the user cannot reply.

    When topic mode is enabled, deliveries that land in the root DM (thread_id unset) end up in the
    system-only lobby where the user cannot reply — the gateway returns the lobby reminder and drops
    ``reply_to_message_id`` (#24409). Pointing cron at a dedicated topic via this env var lets replies work
    as expected without changing the lobby invariant.
    """
    if platform_name.lower() == "telegram":
        cron_thread = _home_env_lookup("TELEGRAM_CRON_THREAD_ID", strip=True)
        if cron_thread:
            return cron_thread
    env_var = _resolve_home_env_var(platform_name)
    value = _home_env_lookup(env_var, "_THREAD_ID", strip=True) if env_var else ""
    if value:
        return value
    # config.yaml fallback only when the chat id also came from config (an env-provided chat id
    # keeps its env-provided thread semantics).
    if not _env_home_target_chat_id(platform_name):
        home = _get_config_home_channel(platform_name)
        if home is None and _unloaded.moved_platform_hint(platform_name):
            return str(_unloaded._saved_home_channel(platform_name).get("thread_id") or "") or None
        if home is not None and home.thread_id:
            return str(home.thread_id)
    return None

def _iter_home_target_platforms():
    """Iterate plugin platform names that expose a home channel, ``_HOME_TARGET_PRIORITY`` first."""
    with contextlib.suppress(Exception):
        from hermes_cli.plugins import discover_plugins
        discover_plugins()  # idempotent
        from gateway.platform_registry import platform_registry
        yield from _home_target_order([e.name for e in platform_registry.plugin_entries() if e.cron_deliver_env_var])


def _registry_entry(platform_name: str):
    """The ``PlatformEntry`` registered for *platform_name* (plugins discovered first), else ``None``."""
    with contextlib.suppress(Exception):
        from hermes_cli.plugins import discover_plugins
        discover_plugins()  # idempotent
        from gateway.platform_registry import platform_registry
        return platform_registry.get(platform_name.lower())
    return None


def _home_target_order(named: list) -> list:
    """*named* with ``_HOME_TARGET_PRIORITY`` members first, the rest in their given order."""
    return [n for n in _HOME_TARGET_PRIORITY if n in named] + [n for n in named if n not in _HOME_TARGET_PRIORITY]


def resolve_cron_destination(
    job: dict, deliver_value: str, *, from_broadcast: bool = False, skipped: Optional[list] = None
) -> tuple[Optional[dict], Optional[str]]:
    """``(target, error)`` for one destination: delivery's resolver, and preflight's dry run of it.
    A platform that left core and whose plugin is not loaded here is served only by the primary's
    bot through an exact route on the parsed chat; when none serves it the error names the install.
    A bare token for such a platform whose home is saved in config.yaml is that saved home, so its error
    is the skipped-home one ``all``/``origin`` add to *skipped* (:func:`_note_unloaded_homes`): one per home."""
    target = sd._resolve_single_delivery_target(job, deliver_value, from_broadcast=from_broadcast, skipped=skipped)
    platform_name = str(target["platform"] if target else deliver_value.split(":", 1)[0]).strip()
    if not _unloaded.moved_platform_hint(platform_name) or (target and _preflight.shared_route_serves(target)):
        return target, None
    if ":" not in deliver_value and platform_name.lower() in _unloaded._unloaded_home_platforms():
        return None, _unloaded._unloaded_home_error(platform_name.lower())
    return None, unknown_platform_error(platform_name)


# Late-bound namespaces (bottom-of-module by design, mirroring the split-module pattern):
# ``sd`` for the parent resolver, ``_unloaded`` for moved-platform state, ``_preflight`` for
# shared-route checks, and the outbound error helper used by ``resolve_cron_destination``.
from cron import scheduler_delivery as sd
from cron import scheduler_delivery_unloaded as _unloaded
from cron import scheduler_preflight as _preflight
from gateway.outbound.targets import unknown_platform_error
