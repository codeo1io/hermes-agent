"""Roadmap time-truth guard (rm-090): the rendered roadmap's adoption pins and
tracked-path citations must match tree truth.

Render-agnostic on purpose — this reads the tracked ``ROADMAP.md`` and git only,
never the external renderer, so steering-surface staleness (an adoption item
still pinning a version the tree has already adopted past, without a supersede
annotation; a signal citing a path that is neither tracked nor historically
tracked) is a red test instead of a discovered embarrassment. Extends rm-081's
tracked-signal contract from the markdown source side.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ROADMAP_PATH = REPO_ROOT / "ROADMAP.md"

_VERSION_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
# A cited value is path-like when it spans directories or carries a file extension;
# bare words ("git-tags", "v0.23.3->v0.23.5") are not citations and are skipped.
_PATH_EXT_RE = re.compile(r"\.(?:py|rs|ts|tsx|js|mjs|cjs|json|md|ya?ml|toml|sh|txt|cfg|ini|html|css|sql)$")
_LINE_SUFFIX_RE = re.compile(r"(?:::L\d+|:L\d+|:\d+)$")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args], capture_output=True, text=True, check=False,
    ).stdout


def _adopted_upstream_version() -> tuple[int, int, int] | None:
    """Highest upstream version this tree has adopted (merge subjects), if any."""
    versions: list[tuple[int, ...]] = []
    for subject in _git("log", "--grep=^Adopt upstream", "--format=%s").splitlines():
        if match := _VERSION_RE.search(subject):
            versions.append(tuple(int(g) for g in match.groups()))
    return max(versions) if versions else None  # type: ignore[return-value]


def _parse_items(text: str) -> list[tuple[str, str, bool]]:
    """Yield (title, block_text, is_open) for every ``###`` item heading.

    Items after a ``## Closed items`` heading are closed and exempt from the
    guard: their citations are the historical record, not live steering.
    """
    items: list[tuple[str, str, bool]] = []
    closed = False
    title = ""
    block: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            closed = closed or "closed" in line.lower()
            if title:
                items.append((title, "\n".join(block), not closed))
                title, block = "", []
            continue
        if line.startswith("### "):
            if title:
                items.append((title, "\n".join(block), not closed))
            title, block = line[4:].strip(), [line]
            continue
        if title:
            block.append(line)
    if title:
        items.append((title, "\n".join(block), not closed))
    return items


def _signal_path_tokens(block: str) -> list[str]:
    """Extract cited paths from the item's ``signals:`` line.

    Parentheticals are stripped before comma-splitting (they contain commas);
    ``::L1390`` / ``:27`` line suffixes are stripped after.
    """
    paths: list[str] = []
    for raw_line in block.splitlines():
        line = raw_line.strip().lstrip("-").strip()
        if not line.startswith("signals:"):
            continue
        cleaned = re.sub(r"\([^)]*\)", "", line[len("signals:"):])
        for token in (t.strip() for t in cleaned.split(",")):
            if not token:
                continue
            value = token.split(":", 1)[1].strip() if ":" in token else token
            value = _LINE_SUFFIX_RE.sub("", value.strip().strip("`"))
            if value and ("/" in value or _PATH_EXT_RE.search(value)):
                paths.append(value)
    return paths


def _path_is_real(path: str) -> bool:
    """Tracked now (file or directory), or tracked in history (a since-deleted
    module a dead-module signal legitimately cites)."""
    tracked = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "--error-unmatch", path],
        capture_output=True, check=False,
    )
    if tracked.returncode == 0:
        return True
    return bool(_git("log", "-1", "--format=%h", "--", path).strip())


def stale_adoption_pins(text: str, adopted: tuple[int, ...] | None) -> list[str]:
    """Open 'Adopt upstream' items pinning a version the tree already adopted
    past, without a supersede annotation in their block."""
    stale: list[str] = []
    for title, block, is_open in _parse_items(text):
        if not is_open or "Adopt upstream" not in title or adopted is None:
            continue
        pins = [tuple(int(g) for g in m.groups()) for m in _VERSION_RE.finditer(title)]
        if any(pin < adopted for pin in pins) and "supersede" not in block.lower():
            stale.append(title)
    return stale


def untracked_signal_paths(text: str) -> list[str]:
    """Open items whose signals cite a path that is neither tracked nor
    historically tracked."""
    bad: list[str] = []
    for title, block, is_open in _parse_items(text):
        if not is_open:
            continue
        for path in _signal_path_tokens(block):
            if not _path_is_real(path):
                bad.append(f"{title}: {path}")
    return bad


def test_live_roadmap_has_no_stale_adoption_pins():
    """The rm-079 class: an open adoption item pinned below the adopted version
    must carry its supersede annotation — the annotation the roadmap phase added
    is what makes this green today (it was the standing counterexample)."""
    text = ROADMAP_PATH.read_text(encoding="utf-8")
    assert stale_adoption_pins(text, _adopted_upstream_version()) == []


def test_live_roadmap_signal_paths_are_tracked_or_historical():
    """Every path cited by an open item's signals must exist in tree truth,
    including dead-module citations of files this cycle deleted."""
    text = ROADMAP_PATH.read_text(encoding="utf-8")
    assert untracked_signal_paths(text) == []


def test_stale_pin_without_annotation_is_flagged():
    """Red-class proof: the pre-annotation rm-079 shape must fail the guard."""
    text = (
        "## Open items\n"
        "### Adopt upstream v0.22.2 (never v0.22.1)\n"
        "- id: `rm-XXX` | track: reliability | status: candidate\n"
        "- signals: upstream.behind:v0.22.2->v0.23.3\n"
    )
    assert stale_adoption_pins(text, (0, 23, 3)) == [
        "Adopt upstream v0.22.2 (never v0.22.1)",
    ]


def test_stale_pin_with_supersede_annotation_passes():
    text = (
        "## Open items\n"
        "### Adopt upstream v0.22.2 (never v0.22.1)\n"
        "- cycle extension: version target superseded — re-target via rm-089.\n"
    )
    assert stale_adoption_pins(text, (0, 23, 3)) == []


def test_future_pin_above_adopted_is_not_stale():
    text = "## Open items\n### Adopt upstream v0.23.4 + v0.23.5 in risk waves\n- id: `rm-YYY`\n"
    assert stale_adoption_pins(text, (0, 23, 3)) == []


def test_untracked_signal_path_is_flagged():
    text = (
        "## Open items\n"
        "### Guard the roadmap render to tracked signals\n"
        "- signals: reliability.phantom:does/not/exist_anywhere.py, reliability.dead:gone_module.py\n"
    )
    flagged = untracked_signal_paths(text)
    assert "Guard the roadmap render to tracked signals: does/not/exist_anywhere.py" in flagged
    assert "Guard the roadmap render to tracked signals: gone_module.py" in flagged


def test_historically_tracked_citation_passes_after_deletion():
    """A dead-module signal cites the module this cycle deleted (rm-094 /
    hermes_state_compression.py): tracked-in-history is real enough — the
    citation names a real repo artifact, not a fabrication."""
    text = (
        "## Open items\n"
        "### Sweep superseded maintenance cohort\n"
        "- signals: reliability.dead_module:hermes_state_compression.py\n"
    )
    assert untracked_signal_paths(text) == []


def test_closed_items_are_exempt_and_parenthetical_commas_survive():
    """Closed-section citations are history; comma-laden parentheticals must
    not be split into phantom path tokens."""
    text = (
        "## Open items\n"
        "### Adopt upstream v0.23.4\n"
        "- signals: upstream.behind:v0.23.3->v0.23.5 (v0.23.4 released 2026-11-23, v0.23.5 released 2026-11-28)\n"
        "## Closed items\n"
        "### Adopt upstream v0.20.9\n"
        "- signals: reliability.old:hermes_state_compression.py:12 (deleted history, cited closed)\n"
    )
    assert untracked_signal_paths(text) == []
    assert stale_adoption_pins(text, (0, 23, 3)) == []
