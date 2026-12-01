# hermes-agent — Roadmap

> Autonomously maintained by the roadmap sync (reliability-first). Items cite reproducible codebase signals; acceptance is proven by cited evidence.

**Vision**: A reliable, customer-friendly repository advanced by evidence-cited roadmap cycles owned by the autonomy loop

**Pillars**: reliability work outranks customer-experience work; every roadmap item cites reproducible codebase signals; acceptance is proven by cited evidence, never claimed

## Fleet context

- upstreams (this repo builds on): .github, agent
- graph: evidence-derived (imports/refs/deploy surfaces); advisory

## Open items

> **cycle roadmap extension (2026-11-28, run 5f4631bf2d584df5817619c75f627583, attempt 1bd06d9ad2624a6791cfab4ae6fc3223):** minted rm-089..rm-098 from this run's assess ledger (delegate-spool `delegate/1f1b458d909a4fd2a0c883c408e0313d.json`, 11 verified findings) and research ledger (delegate-spool `delegate/515d84e2d93044078a9173d60777f5a6.json`, candidates RC1-RC7 distilled from 30 raw ideas with direct warrants). IDs minted past the rendered wall rm-088 (max id in ROADMAP.md verified this phase; no rm-089+ existed). rm-079's version target is superseded by rm-089 (annotated in place; original acceptance retained for its collision-documentation requirements). NOT minted (below the reliability-first pillar or covered elsewhere): local-model control room and YaRN auto-configure (upstream #161215/#161173) and mem0 ingestion gating (#161218) — route via the rm-086 post-adoption capability shortlist; upstreamability forward-port — rm-082 covers it; test-impact mapping — deferred to future research.

### Add test coverage for 20 untested module(s)
- id: `rm-002` | track: reliability | priority: 100.0 | status: candidate
- signals: reliability.no_tests:acp_adapter/__main__.py, reliability.no_tests:acp_adapter/elicitation.py, reliability.no_tests:acp_adapter/gateway_reply.py, reliability.no_tests:agent/agent_init_fallback.py, reliability.no_tests:agent/agent_init_ollama.py (+15 more)
- acceptance: Every module in ['acp_adapter/__main__.py', 'acp_adapter/elicitation.py', 'acp_adapter/gateway_reply.py', 'agent/agent_init_fallback.py', 'agent/agent_init_ollama.py', 'agent/agent_init_params.py', 'agent/api_request_hooks.py', 'agent/auxiliary_async_rebuild.py', 'agent/auxiliary_call_outcome.py', 'agent/auxiliary_codex_response.py', 'agent/auxiliary_custom_credentials.py', 'agent/auxiliary_fallback_recovery.py', 'agent/auxiliary_health.py', 'agent/auxiliary_local_runtime.py', 'agent/auxiliary_openai_url.py', 'agent/auxiliary_plugin_oauth.py', 'agent/auxiliary_profile_gates.py', 'agent/auxiliary_rate_limit_backoff.py', 'agent/bedrock_service_tiers.py', 'agent/cache_bounds.py'] has a corresponding test file with at least one passing test
- evidence: full suite green (python -m pytest -q) at HEAD; conductor validation digest validation:v1:<sha> recorded in the shipping PR

### Restore main's required CI checks to green
- id: `rm-078` | track: reliability | priority: 100.0 | status: candidate
- acceptance: (1) exactly one ruff config authority survives (ruff.toml XOR pyproject [tool.ruff]) and lint.yml's comment names the real one; (2) ruff check . and scripts/check-windows-footguns.py --all report zero findings on a clean checkout of main; (3) python scripts/check passes on clean main; (4) code-health ratchet covers the delegation stack (tools/delegate_session_tool.py, agent/opencode_client.py, agent/pi_rpc_client.py) so autonomy checkpoints cannot land red; (5) a push run on the landing commit shows both blocking lint lanes and the aggregate gate green
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Adopt upstream v0.22.2 (never v0.22.1)
- id: `rm-079` | track: reliability | priority: 98.0 | status: candidate
- acceptance: (1) v0.22.2 tag merged (never v0.22.1); (2) every collision has a documented resolution before merge: sessions.auto_prune default-on (90-day startup deletion) vs fork housekeeping/vacuum gates; session_reset idle/daily retirement; tool renames (todo->todo_list, cronjob->cronjob_manage, process->process_manage); plugin compat import layer removal; one-gateway-per-machine multiplex vs HX002 profile-binding seams; pm-owned envs; Python 3.14 runtime (KittenTTS unavailable); (3) fork features rebased and green: turn-lease focused battery + delegation-stack tests; (4) full_tests differential under the sanctioned CI A/B shape (patch-identical mirror PRs, census union; the v0.21.7 baseline of ~534 CI failures must not grow on the fork-delta leg)
- evidence: campaign-recorded in hermes-agent ROADMAP.md
- cycle extension (2026-11-28, run 5f4631bf2d58, rm-089): version target superseded — the tree already adopted v0.23.3 (commit 895a23f6e20) and upstream is at v0.23.5; re-target via rm-089's wave plan. Original acceptance retained for its collision-documentation requirements.

### Clear the two JS-lane blockers
- id: `rm-080` | track: reliability | priority: 95.0 | status: candidate
- acceptance: (1) the engines contract is re-pointed at pm's node provisioning (or install.sh regains gates for every engines arm) and tests-js/engines-satisfiable.test.ts passes from a clean checkout without network; (2) the JS & TS lane installs libx11-dev/libxi-dev (or otherwise compiles/skips the x11 monitor) and is green on a main push run
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Refactor 20 high-complexity function(s)
- id: `rm-001` | track: reliability | priority: 90.0 | status: candidate
- signals: reliability.complexity_hot:apps/desktop/electron/main.ts::L1390, reliability.complexity_hot:apps/desktop/electron/main.ts::L1390, reliability.complexity_hot:apps/desktop/electron/main.ts::L1443, reliability.complexity_hot:apps/desktop/electron/main.ts::L1457, reliability.complexity_hot:apps/desktop/electron/main.ts::L1479 (+15 more)
- acceptance: Each flagged function is decomposed below the branch threshold with behavior locked by characterization tests
- evidence: ast-based branch-count check passes at HEAD (full suite green; conductor validation digest validation:v1:<sha> recorded in the shipping PR)

### Guard the roadmap render to tracked signals
- id: `rm-081` | track: reliability | priority: 90.0 | status: candidate
- acceptance: (1) an in-repo guard test parses ROADMAP.md and fails when any signals/acceptance-cited path is untracked or nonexistent (proven red on the pre-fix render, green after); (2) ROADMAP carries tracked-only signals from here on; renderer-side ignore-respecting scan filed to the autonomy stack
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Forward-port gateway host-lock identity if adoption slips
- id: `rm-082` | track: reliability | priority: 88.0 | status: candidate
- acceptance: (1) liveness never infers identity from argv substrings; host-lock/boot-epoch decide; (2) invariant tests are red on base for the recycled-PID and post-reboot-refusal cases and green after; (3) gateway/AGENTS.md HX003 guidance is updated to the new doctrine
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Add real coverage for genuinely untested tracked modules
- id: `rm-083` | track: reliability | priority: 85.0 | status: candidate
- acceptance: a fresh tracked-tree scan produces the cohort of modules with no corresponding test file (listed in the PR); every cohort module gains a test file with at least one passing test run via scripts/run_tests.sh; suite delta green
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Decompose tracked complexity hots
- id: `rm-084` | track: reliability | priority: 80.0 | status: candidate
- acceptance: flagged functions decompose below the branch threshold with characterization tests locking behavior; auxiliary_client.py shrinks or carries an explicit per-unit offset plan under the code-health ratchet rules
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Move fork updates to upstream release channels
- id: `rm-085` | track: reliability | priority: 70.0 | status: candidate
- acceptance: fork update docs describe channel selection and rollback; an update dry-run follows the release tag without a stitch commit
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Post-adoption capability shortlist
- id: `rm-086` | track: reliability | priority: 60.0 | status: candidate
- acceptance: acp_adapter ImportErrors eliminated from the full-suite census; each capability decision recorded with its upstream issue ref and a fork-fit note
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Two low-severity cleanups
- id: `rm-087` | track: reliability | priority: 40.0 | status: candidate
- acceptance: the fallback names an uploadable artifact (or the handoff JSON provably exists at the tag path); the next AGENTS.md addition routes to an area file and the hub stays under cap
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Adopt upstream v0.23.4 + v0.23.5 in risk waves (supersedes rm-079's version target)
- id: `rm-089` | track: reliability | priority: 96.0 | status: candidate
- signals: roadmap.stale_version:ROADMAP.md:27, upstream.behind:v0.23.3->v0.23.5 (v0.23.4 released 2026-11-23, v0.23.5 released 2026-11-28)
- acceptance: (1) both tags merged in two waves ordered by this roadmap's reliability-first pillar — wave 1 correctness/safety (profile rename/move/remove plugin-binding correctness, bounded default-plugins preflight, plugin OAuth redirect-URI pinning, gateway client identity announcements), wave 2 UX (OSC 7577 program resume, background compaction of idle gateway chats, Desktop approval cards, read_file negative-offset tails + directory lists); (2) every collision documented before merge per rm-079's original criteria, including the standing list (sessions.auto_prune, tool renames, one-gateway multiplex vs HX002 profile-binding seams, pm-owned envs, Python 3.14 runtime); (3) fork features rebased and green (turn-lease focused battery + delegation-stack tests); (4) full_tests differential within the sanctioned CI A/B shape (census union must not grow on the fork-delta leg)
- evidence: adoption PR shows both tag merges with the two wave boundaries; collision ledger in the PR body; conductor validation digest validation:v1:<sha> recorded in the shipping PR

### Guard the roadmap render to time-truth, not just tracked paths
- id: `rm-090` | track: reliability | priority: 92.0 | status: candidate
- signals: roadmap.stale_version:ROADMAP.md:27 (rm-079 pinned at v0.22.2 while the tree adopted v0.23.3 and upstream released v0.23.5 — staleness demonstrably survives current rendering)
- acceptance: (1) an in-repo guard test parses ROADMAP.md and fails when an adoption item's version signal contradicts tree truth (git tags / 'Adopt upstream vX' merge commits) or a cited upstream issue id is resolvable-closed while the item still claims it open — proven red on the pre-fix render (the rm-079 staleness), green after; (2) extends rm-081's tracked-path guard rather than replacing it; (3) renderer-side freshness re-check filed to the autonomy stack
- evidence: red/green test transcripts at the pre-fix and post-fix states; render diff flagging the stale item

### Fix the P1 profile-scope leak: Codex kanban sandbox writable-root
- id: `rm-091` | track: reliability | priority: 90.0 | status: candidate
- signals: reliability.hx001_unwaved:agent/transports/codex_app_server.py:131 (hardcoded ~/.hermes fallback chosen even when HERMES_HOME is exported; HX001 root rule, warning-only in code_health)
- acceptance: (1) the default kanban writable root derives from get_hermes_home() via late import (sibling-seam rule) or carries an explicit `health: allow` waiver with why; (2) an invariant test pins the spawn-env-HERMES_HOME case to the profile-aware home — red on base (literal ~/.hermes currently chosen), green after; (3) python scripts/check green at the landing commit
- evidence: red-then-green test transcript; diff under 20 lines; conductor validation digest validation:v1:<sha> in the shipping PR

### Thread the session key into prompt-cache scope for stateless API clients (upstream #161197)
- id: `rm-092` | track: reliability | priority: 88.0 | status: candidate
- signals: reliability.invariant_prose_only:AGENTS.md (per-conversation prompt caching is declared sacred but no named test enforces it), doc_gap:website/docs/user-guide/features/api-server.md:762 (X-Hermes-Session-Key documented for long-term memory scoping only, never the cache scope)
- acceptance: (1) X-Hermes-Session-Key (and gateway session identity) reaches the per-conversation prompt-cache scope at the api_server/gateway boundary so stateless chat-completions clients join the existing conversation cache; (2) cache hit/miss telemetry per request (cached vs fresh tokens); (3) a behavior-contract test proves a stateless client reusing a session key gets a warm prefix — red on base, green after; (4) multi-tenant safety case covered (distinct keys never share a cache scope)
- evidence: red/green contract-test transcripts; telemetry sample in the PR; upstream issue #161197 ref + upstream-fix watch note (fork carries the fix until upstream lands one)

### Make the update/restart lifecycle fail-closed (upstream #161191, #161194)
- id: `rm-093` | track: reliability | priority: 86.0 | status: candidate
- signals: reliability.update_stamp_loop:hermes_cli/venv_sync.py:350 (_tree_matches_completed_stamp counts untracked files toward dirty; no-op updates stamp dirty and restart the gateway), reliability.restart_no_deadline:gateway (restart_requested stays true indefinitely, stale code served)
- acceptance: (1) a no-op update (HEAD unchanged) short-circuits without stamping dirty and without stopping the gateway — proven by a test that is red on base for the pointless-stop case; (2) genuine dirt refuses loudly with the remediation recipe (commit patches, quarantine untracked droppings with consent, restamp) — optionally automated as `hermes update --fix-dirty`; (3) restart_requested auto-clears when the served version matches and warns on TTL expiry — red on base; (4) the lane's timestamped .bak droppings (10 untracked files observed 2026-11-28 in this worktree) are traced to their producer and the producer is fixed or gated
- evidence: red/green transcripts for the stamp-loop and stale-restart cases; before/after `git status --porcelain` on a dirtied fixture tree; upstream #161191/#161194 refs

### Maintenance unblock campaign: dead module, scheduler split, HX001/HX003 blocking, churn-ROI facades
- id: `rm-094` | track: reliability | priority: 78.0 | status: candidate
- signals: reliability.dead_module:hermes_state_compression.py (1008 lines, zero live importers), reliability.over_cap:cron/scheduler.py (4627 lines, 2.3x the 2000-line ratchet, +96 in the last three fix commits), reliability.hx001_unwaved:agent/transports/codex_app_server.py:131, reliability.hx003_unwaved:plugins/platforms/whatsapp/adapter.py:102
- acceptance: (1) hermes_state_compression.py deleted and historical comment mentions reworded to name the persistence/sqlite/authority successor; (2) cron/scheduler.py shrinks to <= 4531 lines (the pre-window ratchet value) via scheduler_* siblings, behavior locked by the existing cron tests green; (3) HX001/HX003 promoted from warning-only to blocking in scripts/code_health with a codemod migrating current violations (census in the PR) or explicit `health: allow` waivers; (4) facade-split queue ordered by upstream-churn x fork-delta density with cli.py (1797) and run_agent.py (1621) as the first candidates, documented in the PR
- evidence: zero-importer grep census in the PR; wc -l before/after; code_health config diff; full-suite green digest recorded in the shipping PR

### Fix the Desktop hidden-window leak class with one rAF ownership helper (upstream #161224)
- id: `rm-095` | track: reliability | priority: 72.0 | status: candidate
- signals: reliability.raf_uncanceled:apps/desktop/src (67 files call requestAnimationFrame, 23 never cancel — upstream #161224's community heap-snapshot census)
- acceptance: (1) a shared rAF/transition ownership helper in apps/shared ties callbacks to component/window lifetimes and cancels them on unmount/hide; (2) the 67 call sites migrate mechanically; (3) a lint with the 23-uncanceled count as a ratcheted ceiling, heading to 0; (4) hidden-window heap growth measured bounded per #161224's methodology (detached-node count stable across 40 session switches in a hidden window)
- evidence: heap-snapshot before/after comparison in the PR; lint output at the ratcheted ceiling; tests-js lane green on a push run

### Retire cron-fired sessions with a TTL sweep and origin census (upstream #161189)
- id: `rm-096` | track: reliability | priority: 66.0 | status: candidate
- signals: reliability.session_leak:cron/scheduler.py (every cron fire leaves one live local session in authority.sessions, never retired)
- acceptance: (1) completed cron fires retire their local session and release the lease within a grace tick, bound to the owning profile scope (HX002); (2) sessions carry an origin tag (cron/gateway/CLI) and the sessions listing surfaces a per-origin census; (3) an invariant test proves N fires leave zero unretired sessions after the grace window — red on base
- evidence: red/green transcript; authority.sessions per-origin census before/after against a temp HERMES_HOME; upstream #161189 ref

### post_compaction hooks: dispatchability proof and loud non-dispatch (upstream #161238)
- id: `rm-097` | track: reliability | priority: 60.0 | status: candidate
- signals: reliability.silent_skip:agent/compaction_events.py:246 (dispatch gated on has_hook with no logging on any skip path; module docstring: publishing never raises into compaction, so failures cannot surface)
- acceptance: (1) hook approval verifies the hook can dispatch (target exists, entry point resolves) and refuses otherwise; (2) every skip or failure of an approved hook emits an explicit log/notification — silence is no longer an accepted outcome; (3) a contract test proves an approved, registered hook dispatches exactly once per committed compaction record — red on base
- evidence: red/green transcript; log sample showing the loud non-dispatch path; upstream #161238 ref

### Continuous classified adoption pipeline and adopt-surfaces policy
- id: `rm-098` | track: reliability | priority: 56.0 | status: candidate
- signals: roadmap.manual_collisions:ROADMAP.md:29 (rm-079's acceptance requires manual per-collision resolution documentation), roadmap.chronic_abandoned_rc:git-tags (abandoned-rc.1-v0.21.6..v0.22.5 pattern shows recurring adoption-train friction)
- acceptance: (1) a CLI command + skill + cron job (footprint ladder: edge, not core) watches upstream tags and emits a per-release adoption brief — diff vs the adopted base, collision list against the fork's owned-file map (turn-lease battery, delegation stack, host-lock identity), per-file conflict risk, cherry-pick candidates; (2) adoption lands as small classified batches with the brief attached to each PR; (3) each new upstream plugin API surface (v0.23.5: turn origin, session-created, cron scheduling, gateway silence helpers) is wired to existing edge assets with a fork-fit note recorded per rm-086's decision ledger
- evidence: a sample brief for v0.23.4/v0.23.5 attached to the first adoption PR; brief-generation run log; rm-086 ledger entries for each adopted surface

## Closed items

- `rm-007` Parameterize the native vision embed budget — superseded
- `rm-008` Refresh video generation model families — superseded
- `rm-009` Auto-install catalog-listed memory providers named in config — superseded
- `rm-010` Add the Blender MCP bridge and backend-local app discovery — superseded
- `rm-011` Decide gateway.multiplex_profiles default (upstream flipped to on) — superseded
- `rm-012` Port the upstream compression/loop hardening family — superseded
- `rm-013` Upgrade provider/protocol SDKs behind provider lanes — superseded
- `rm-014` Refresh CI supply-chain tooling (uv pylock, osv-scanner 2.6.0) — superseded
- `rm-015` Test the genuinely untested agent/ modules (supersedes rm-002's phantom list) — superseded
- `rm-016` Harden the roadmap sync against dirty scan environments — superseded
- `rm-017` Remove the dead _read_env_var and its dead-behavior test — superseded
- `rm-018` Make Windows venv holder detection token-exact — superseded
- `rm-019` Teach SHA pinning in the plugin-validate action snippet — superseded
- `rm-020` Port the upstream SSRF-guard routing for remote-party URL fetches — superseded
- `rm-021` Port the upstream security-fix family (lifecycle guard, api_server sanitize, keychain, oauth) — superseded
- `rm-023` Guard ROADMAP.md against sync-channel truncation (extends rm-016) — superseded
- `rm-024` Remove the dead as_exclusive_end parameter from _parse_iso_bound — superseded
- `rm-025` Document deliver:api_server in the cron user docs — superseded
- `rm-027` Triage the pristine-baseline full-suite failure and flake ledger — superseded
- `rm-088` Refresh stale top-level documentation — done

<!-- managed by hermes-roadmap render; do not edit by hand -->
