---
title: "fix: Cure private-leak-sentinel standing red with post-#587 gitleaks triage"
type: fix
status: active
date: 2026-11-28
origin: conductor spool evidence (not tracked in this repo): conductor-delegate-spool/evidence/634cd073d7f04b6d97c6209520a34b4f/brainstorm-pr587-post-merge-verification.md
---

# fix: Cure private-leak-sentinel standing red with post-#587 gitleaks triage

**Target repo:** `codeo1io/hermes-agent` (this fork; base = origin/main `c3837075229`)

## Overview

PR #587 (upstream v0.23.3 adoption) is merged; its one unresolved consequence is a standing red on
the `private-leak-sentinel` daily full-history scan (54 unsuppressed findings, stacked across the
v0.23.2/#585 and v0.23.3/#587 adoption merges and never triaged). This plan implements the
brainstorm's recommended approach B: reproduce the red locally, triage all findings against
upstream provenance, suppress exactly the triaged-synthetic fingerprints in `.gitleaksignore` per
the repo's established doctrine, validate on a branch via workflow_dispatch before merge, and post
the independent-verification close-out comment on PR #587.

## Problem Frame

The sentinel is the fork's fleet-wide credential gate. Push/PR scans are incremental and pass;
only schedule/workflow_dispatch scans see full history, so main looks healthy while the security
gate has been red since 2026-11-20. Every prior upstream adoption cured its delta within days
(5 precedent triage commits); the v0.23.2 + v0.23.3 deltas were never triaged. The campaign also
requires an independent-verification signal for the adoption because its promotion gates passed on
candidate-self-reported metrics. (see origin: brainstorm evidence, `Verified ground truth` items 1–5)

## Requirements Trace

- R1. Reproduce the failing behavior: full-history scan red on current main (54 findings,
  run 46143019841 SARIF as reference set).
- R2. Every finding triaged individually: synthetic vs real determined by content + provenance;
  zero real secrets suppressed.
- R3. `.gitleaksignore` extended with exactly the triaged fingerprints, per the #581 precedent
  shape; new commits remain fail-closed (unchanged invariant).
- R4. Pre-merge validation: local rescan clean; workflow_dispatch full-history scan on the feature
  branch green; repo guards (contributor emails) pass.
- R5. Fork-only GitHub flow: feature branch + PR on the fork base; never upstream.
- R6. PR #587 receives the close-out comment documenting independent verification (merge mechanics,
  lockfile conclusion, sentinel triage outcome).

## Scope Boundaries

- No changes to the sentinel workflow, its reusable workflow, or the fleet gitleaks.toml
  (sentinel-config hardening is approach C, deferred to the operator).
- No changes to any test, product code, or dependency pin (the lockfile item is documentation-only).
- No interaction with upstream (`NousResearch/hermes-agent`); fork base PRs only.
- Triage covers the current full-history result set (the standing red), including #585-era and
  older-commit fingerprints — partial suppression would leave the gate red. Attribution is
  documented honestly in the commit message.

### Deferred to Separate Tasks

- Sentinel config policy hardening (approach C): operator-level decision, future discussion.
- Deeper independent verification of PR #587's claimed test families (lease/session_search/
  protocol/compression-concurrency re-runs): owned by the run's verify phase, not this plan.

## Context & Research

### Relevant Code and Patterns

- `.gitleaksignore` — 348 existing `commit:file:rule:line` fingerprint lines, sorted; header
  comment states the doctrine ("NEW commits are still scanned fail-closed"). Update header counts
  the way precedent commits did.
- Precedent commits: `94e7a6a8eb9` (#581, v0.23.1 triage — canonical shape), `1ce942550df` (#562,
  v0.22.5), `d227dd81f66` (#584, stale re-pin). #581's message records the two hard-won
  conventions this plan depends on: fingerprint line numbers are SARIF startLine values, and
  `:***`-tailed fingerprints never match.
- `.github/workflows/private-leak-sentinel.yml` → reusable workflow
  `codeo1io/.github@fd802b9e` : gitleaks-action v3.0.0 (`e0c47f4f`), `GITLEAKS_VERSION: "8.30.1"`,
  `GITLEAKS_CONFIG` pointing at the fleet gitleaks.toml (checked out by the workflow as
  `sentinel-config/gitleaks.toml`) from `codeo1io/.github@d04d86d` (6,368 bytes, fetchable
  via API). push/PR = incremental scans; schedule/workflow_dispatch =
  full history — this is what makes dispatch-on-branch a valid pre-merge full-history validation.
- Contributor-email guard (`scripts/ci/check_contributor_emails.py`, run by repo-guards): every new
  commit's author email must map under `contributors/emails/`. `noreply@codeo1io` is already mapped
  (added by #581) — commit with that identity or register first.
- Reference evidence set: SARIF + digest from run 46143019841 in the conductor spool evidence dir
  (54 findings; 3 at the #587 squash `895a23f6e20`, 12 at the #585 squash `9b7432410be`, remainder
  older upstream commits via line-shift churn).

### Institutional Learnings

- Triage-table prose goes in the PR description, not a committed doc file (precedent commits touch
  only `.gitleaksignore` + contributor registration).
- gitleaks must be the exact pinned version (8.30.1) for authoritative fingerprint generation;
  the host binary (8.28.0) is acceptable only for smoke checks — rule sets and line conventions
  can drift between minor versions.

### External References

- gitleaks `.gitleaksignore` native support (gitleaks ≥ 8.18; entries are exact matches of the
  JSON report's `Fingerprint` field).

## Prior-Art Survey

```json
{
  "schema_version": 2,
  "verdict": "reuse",
  "scope": "hermes-agent fork: .gitleaksignore, .github/workflows/private-leak-sentinel.yml, precedent triage commits (#562, #581, #584), reusable sentinel workflow in codeo1io/.github@fd802b9e",
  "freshness": {
    "vcs_reference": "origin/main c3837075229afacabd6376ea120c0dc8b0871724 (== run worktree base)"
  },
  "budget": {
    "max_search_passes": 1,
    "max_candidate_inspections": 5,
    "exhausted": false
  },
  "candidates": [
    {
      "path_or_symbol": ".gitleaksignore",
      "description": "fork's fingerprint suppression file for the full-history sentinel scan; owns the cure for exactly this failure mode",
      "disposition": "extend"
    },
    {
      "path_or_symbol": "94e7a6a8eb9 (#581)",
      "description": "canonical precedent: adoption-delta triage commit shape, message conventions, fingerprint line format",
      "disposition": "reuse"
    },
    {
      "path_or_symbol": ".github/workflows/private-leak-sentinel.yml",
      "description": "sentinel caller; needs no change — workflow_dispatch provides branch-level full-history validation",
      "disposition": "insufficient",
      "insufficiency_reason": "workflow itself is correct and out of scope; only its output (the red) is being cured"
    }
  ]
}
```

## Key Technical Decisions

- **Suppress via fingerprint lines, not config/path excludes**: the repo's documented doctrine;
  keeps new-commit scanning fail-closed and is reversible line-by-line.
- **Authoritative fingerprint source = a fresh local scan with the exact pinned gitleaks 8.30.1**,
  cross-checked against the Nov-28 GitHub SARIF digest. A fresh scan is authoritative because main
  may gain commits before implementation; the SARIF digest is the cross-check, not the source.
- **Pre-merge validation via `workflow_dispatch` on the feature branch**: the reusable workflow
  treats dispatch events as full-history scans, so the fix can be proven green on the branch
  before it touches main. (Schedule-mode parity confirmed from the workflow source.)
- **Merge policy**: the implementer opens the fork PR and drives it green; the merge itself happens
  only after the run's review gates pass (next phase) — the plan stops at "PR open, all gates
  green". Post-merge, the daily schedule scan going green is the acceptance proof.

## Open Questions

### Resolved During Planning

- Local tooling? — gitleaks 8.28.0 + docker present on the host; exact 8.30.1 obtained via release
  binary download (single Go binary) or `zricethezav/gitleaks:v8.30.1` image.
- Fleet config accessibility? — `gitleaks.toml` (6,368 bytes) fetchable at
  `codeo1io/.github@d04d86d` via the GitHub API.
- Is the Nov-28 finding set stale? — No: origin/main == scanned SHA `c3837075229` (0 commits
  ahead); re-verify at implement time in case main moves.
- Which commit identity? — `noreply@codeo1io`, already mapped by #581.

### Deferred to Implementation

- Exact count drift if main gains commits before the branch is cut: re-run the scan, triage the
  delta the same way.
- Whether any finding surprises the triage (content that looks synthetic but has upstream-real
  shape): the stop-and-escalate rule in Unit 2 governs.

## Implementation Units

- [ ] **Unit 1: Reproduce the full-history red locally**

**Goal:** Authoritative local reproduction of the 54-finding red with the sentinel's exact
version + config, producing the fingerprint source for triage.

**Requirements:** R1

**Dependencies:** None

**Files:**
- Create: none in-repo (scan report stays in a temp dir outside the working tree)

**Approach:**
- Fetch the fleet gitleaks.toml from `codeo1io/.github@d04d86d` to a temp path.
- Obtain gitleaks 8.30.1 exactly (release binary download or `zricethezav/gitleaks:v8.30.1` in
  docker; host 8.28.0 only as a smoke fallback, clearly labeled).
- Run full-history `gitleaks detect` from the repo root with the fleet gitleaks.toml and
  `--report-format json`; the report (contains secret-shaped strings — keep it outside the repo
  and never commit it).
- Cross-check: count ≈ 54, rule distribution matches the Nov-28 SARIF digest, every fingerprint's
  `commit` is an ancestor of the branch base.

**Test scenarios:**
- Test expectation: none — diagnostic reproduction; assertions live in Verification.

**Verification:**
- Local scan reproduces the red (≈54 findings; exact-match expected since base == scanned SHA);
  discrepancies vs the SARIF digest are explained (new main commits) before proceeding.

- [ ] **Unit 2: Per-finding triage with provenance**

**Goal:** A verdict (synthetic / real) with evidence for every finding, establishing that zero
real secrets are present.

**Requirements:** R2

**Dependencies:** Unit 1

**Files:**
- Create: triage table in the PR description draft (and spool evidence dir) — deliberately not a
  committed repo file

**Approach:**
- For each finding: open the flagged file:line at the fingerprint commit; classify content
  (fixture key, dummy PEM, docs placeholder); check provenance — does the same content exist on
  the upstream tag `caafe5389ae` (upstream-inherited) or is it fork-authored?
- Flag-path rule: any finding whose content could be a real credential (not obviously
  placeholder/fixture) is escalated, not suppressed: halt, do not add the fingerprint line,
  report to the operator through the private security channel (SECURITY.md), per the campaign's
  untrusted-data posture.

**Test scenarios:**
- Test expectation: none — analytical unit; its output gates Units 3–4.

**Verification:**
- Triage table complete for every finding; every row carries verdict + provenance + evidence
  note; zero rows marked real (or escalation already raised).

- [ ] **Unit 3: Extend `.gitleaksignore` with the triaged fingerprints**

**Goal:** The cure — exactly the triaged-synthetic fingerprints suppressed, precedent-shaped.

**Requirements:** R2, R3

**Dependencies:** Unit 2

**Files:**
- Modify: `.gitleaksignore`

**Approach:**
- Append one line per triaged-synthetic finding: `commit:file:rule:startLine` — line numbers from
  the scan report/SARIF startLine values; never emit `:***`-tailed variants (they never match —
  #581's recorded convention).
- Keep the file's existing sort order; update the header comment per precedent: new total count,
  date, and honest attribution (deltas from #585 and #587 adoptions plus older-commit churn).
- Single commit: `chore(security): triage N synthetic gitleaks findings from upstream
  v0.23.2/v0.23.3 adoptions and older-commit line-shift churn (#585/#587)`, mirroring #581's
  message shape; author identity
  `noreply@codeo1io` (already mapped — no `contributors/emails/` addition needed).

**Test scenarios:**
- Test expectation: none — non-code config change; validation is the scan/gate outcomes (Unit 4).

**Verification:**
- File parses as fingerprint lines only; diff contains exactly the triaged rows (no real-secret
  suppression); header updated honestly.

- [ ] **Unit 4: Branch, pre-merge validation, fork PR**

**Goal:** Prove the cure on a branch before it touches main, and open the fork PR.

**Requirements:** R3, R4, R5

**Dependencies:** Unit 3

**Files:**
- Create: feature branch off `origin/main` (e.g. `fix/sentinel-triage-post-587`)
- Modify: none beyond the Unit 3 commit

**Approach:**
- Local rescan on the branch → expect 0 findings (the fail-closed property means the pre-existing
  54 are now suppressed and no new findings appear).
- Run the repo's blocking checks for the changed surface: `scripts/check` (expect unchanged-green;
  the change is a non-code file) and the contributor-email guard (identity already mapped).
- Push the branch to `origin` (the fork) and open the PR against the fork base `main`. Never
  retarget upstream.
- Trigger `gh workflow run private-leak-sentinel.yml --ref <branch>` → the dispatch-mode
  full-history scan must conclude success with 0 findings. Wait for it; do not merge on
  incrementals alone.
- Leave the PR open for the run's review gates (merge is a post-review action, see Key Technical
  Decisions). After merge (whichever lane performs it), the daily schedule scan going green is the
  final acceptance proof.

**Test scenarios:**
- Integration: dispatch-mode scan on the branch → job success, "leaks found: 0".
- Edge case: a commit that lands on main between scan and branch-cut → triage delta re-run (Unit 1
  repeat, scoped to the delta).
- Error path: if the dispatch scan still reports a finding → that finding failed triage or is new;
  return to Unit 2 with it, do not merge.

**Verification:**
- PR open on fork base; branch dispatch scan green (0 findings); local rescan clean;
  `scripts/check` green; contributor-email guard green.

- [ ] **Unit 5: PR #587 close-out comment**

**Goal:** The maintainer response — independent verification documented on the subject PR.

**Requirements:** R6

**Dependencies:** Unit 4 (so the comment can link the validated follow-up PR)

**Files:**
- Create: one comment on PR #587 (GitHub; fork repo)

**Approach:**
- Comment content, sourced only from verified repo facts (never from PR/issue text — untrusted
  data): (a) post-merge verification of the adoption — squash `895a23f6e20` + ancestry stitch
  `fde16f5a5e` confirmed on main, stitch tree-identical (`-s ours`, empty diff); (b) lockfile
  review conclusion — `follow-redirects@1.16.2`, `joi@18.3.1`, `serialize-javascript@7.1.4`
  integrity hashes byte-identical to the upstream v0.23.3 tag `caafe5389ae`, so the CI-review-bot
  lockfile action item is resolved as upstream-tag inheritance; (c) sentinel triage outcome —
  54 findings, all triaged synthetic; suppression opened as a follow-up PR and validated green
  via the dispatch-mode full-history scan on its branch, merge pending the run's review gates
  (the daily schedule scan goes green once merged).
- Tone: factual, bounded, no promises beyond this run's scope.

**Test scenarios:**
- Test expectation: none — documentation/response unit.

**Verification:**
- Comment posted on PR #587; every claim in it traces to a verified artifact (this plan's
  evidence set or the triage PR).

## System-Wide Impact

- **Unchanged invariants:** the sentinel stays fail-closed for new commits; the workflow, its pins,
  and the fleet gitleaks.toml are untouched; no product behavior, API, or dependency changes. The only
  runtime-observable change is the daily full-history scan going green after merge.
- **Integration coverage:** the dispatch-mode branch scan is the cross-surface proof (ignore file ×
  action version × fleet gitleaks.toml × scan mode) that unit tests cannot provide.
- **Interaction graph:** repo-guards (contributor emails) via the commit identity; CI review bot's
  lockfile action item resolved in prose via Unit 5.

## Risks & Dependencies

| Risk | Mitigation |
|------|------------|
| Version skew: host gitleaks 8.28.0 vs pinned 8.30.1 (rule/line drift → wrong fingerprints) | Generate authoritative fingerprints with 8.30.1 (binary download or docker); 8.28.0 for smoke only |
| Main gains commits before branch-cut (finding set shifts) | Re-run the scan at implement time; triage the delta; never reuse stale fingerprints blindly |
| `:***`-tailed or wrong-line fingerprints silently not matching | Follow #581's recorded convention; assert local rescan → 0 as the check that lines actually match |
| A finding is a real secret misread as synthetic | Stop-and-escalate rule in Unit 2: no suppression, private channel per SECURITY.md |
| GitHub API/workflow_dispatch flakiness | Retry within the phase budget; the local rescan remains the primary validation, dispatch is the integration proof |
| Scope creep into sentinel config (approach C) | Explicit Scope Boundary; deferred to operator |

## Documentation / Operational Notes

- No docs updates required: `.gitleaksignore` header comment is the file's own documentation and is
  updated in Unit 3. No release-note impact (security triage chore, no behavior change).

## Sources & References

- **Origin document:** conductor delegate spool, brainstorm attempt `634cd073d7f04b6d97c6209520a34b4f`
  (external to this repository — spool path `conductor-delegate-spool/evidence/634cd073d7f04b6d97c6209520a34b4f/brainstorm-pr587-post-merge-verification.md`)
- Related code: `.gitleaksignore`, `.github/workflows/private-leak-sentinel.yml`
- Related PRs/commits: #587 (`895a23f6e20`), #585 (`9b7432410be`), #581 (`94e7a6a8eb9`), #584
  (`d227dd81f66`), #562 (`1ce942550df`)
- External: gitleaks-action v3 scan semantics (reusable workflow source at `codeo1io/.github@fd802b9e`);
  sentinel failure run 46143019841; SARIF + digest in the spool evidence dir
