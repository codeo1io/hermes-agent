# hermes-agent — Roadmap

> Autonomously maintained by the roadmap sync (reliability-first). Items cite reproducible codebase signals; acceptance is proven by cited evidence.

**Vision**: A reliable, customer-friendly repository advanced by evidence-cited roadmap cycles owned by the autonomy loop

**Pillars**: reliability work outranks customer-experience work; every roadmap item cites reproducible codebase signals; acceptance is proven by cited evidence, never claimed

## Fleet context

- upstreams (this repo builds on): none
- graph: evidence-derived (imports/refs/deploy surfaces); advisory

## Open items

### Reassess test coverage using tracked source paths
- id: `rm-002` | track: reliability | priority: 100.0 | status: candidate
- signals: reliability.no_tests:.github/scripts/run-workspace-checks.mjs
- acceptance: Recompute the untested-module cohort from git-tracked source on a clean checkout, excluding ignored worktrees and generated outputs; verify each candidate genuinely lacks coverage before adding tests. Never count scratch copies as independent untested modules.
- evidence: clean tracked-source inventory, reproducible test mapping and targeted test output

### Restore main's required CI checks to green
- id: `rm-078` | track: reliability | priority: 100.0 | status: candidate
- acceptance: (1) exactly one ruff config authority survives (ruff.toml XOR pyproject [tool.ruff]) and lint.yml's comment names the real one; (2) ruff check . and scripts/check-windows-footguns.py --all report zero findings on a clean checkout of main; (3) python scripts/check passes on clean main; (4) code-health ratchet covers the delegation stack (tools/delegate_session_tool.py, agent/opencode_client.py, agent/pi_rpc_client.py) so autonomy checkpoints cannot land red; (5) a push run on the landing commit shows both blocking lint lanes and the aggregate gate green
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Clear the two JS-lane blockers
- id: `rm-080` | track: reliability | priority: 95.0 | status: candidate
- acceptance: (1) the engines contract is re-pointed at pm's node provisioning (or install.sh regains gates for every engines arm) and tests-js/engines-satisfiable.test.ts passes from a clean checkout without network; (2) the JS & TS lane installs libx11-dev/libxi-dev (or otherwise compiles/skips the x11 monitor) and is green on a main push run
- evidence: campaign-recorded in hermes-agent ROADMAP.md

### Refactor verified tracked complexity hotspots
- id: `rm-001` | track: reliability | priority: 90.0 | status: candidate
- signals: reliability.complexity_hot:agent/auxiliary_client.py::L1
- acceptance: Recompute branch complexity from tracked source files only, exclude ignored web_dist bundles, then characterize and refactor a verified hotspot without changing behavior.
- evidence: clean tracked-source complexity report, characterization tests and focused validation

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

### Finish the upstream adoption train: v0.22.6 then a light v0.22.7 pass
- id: `rm-088` | track: reliability | priority: 98.0 | status: candidate
- acceptance: (1) PR #572 lands with the adopt/v0.22.6-20261103 stitch (merge b49317b4492 + 3c3465fe00e/a4225e72046/6a7019d05fc/a2a6734394f) green on both blocking lint lanes; (2) v0.22.7 merged as a second pass with a documented per-file conflict census (only 89 of its 589 commits touch fork-divergent dirs; catalog 79 / plugin-catalog 76 / pm 40); (3) upstream process_identity owner-death supervisor (d66b9cd9ced; hermes_cli/process_identity.py +501/-20) reconciled with the fork Pi-incarnation fix 103cff1419a BEFORE merge — study recorded, never a blind port; (4) fork posture on HERMES_CONFIG_BACKEND=remote (69d037b3497) recorded as explicit accept/deny against the env=secrets-only doctrine; (5) standing checks: upstream regression classes 148248/148606 (launch-profile reads, cross-profile creds) verified absent post-adoption
- evidence: git merge-base HEAD v0.22.6^{commit} = bf0203a794a (= v0.22.5 exactly); rev-list counts 3482 (v5..v6) / 589 (v6..v7); research run 70112009b8eb artifact research-b787c39e3c2d441ea28693e8e0b8e09b

### Align Pi process-incarnation persistence with upstream's process_identity contract
- id: `rm-089` | track: reliability | priority: 96.0 | status: candidate
- acceptance: (1) native_process schema carries pid + start_ticks + boot_id + capture_epoch (+NSpid where readable), matching upstream _same_incarnation semantics (verified symbols at v0.22.7^{commit}: _live_boot_id :136, _verified_boot_start :162, _same_incarnation :310); (2) persistence is atomic — O_EXCL temp + rename, 0600 (opencode-pty unix.rs:223-236 pattern) — closing the assess persist-tmp gap; (3) identity is re-verified on every use, never single-capture (closes the respawn re-laundering defect); (4) non-Linux fails explicitly, never silently null; (5) production wiring tested against a real PiRPCClient._proc (not FakePiClient._proc=None); invariant tests red on base for respawn-reuse, wrong-boot, and stale-ppid cases
- evidence: assess findings on PR #531 (13-on-delta); upstream hermes_cli/process_identity.py four-layer doctrine at v0.22.7^{commit}; man7 pidfd_open(2)/pidfd_send_signal(2); upstream issue #138939 (same hazard class)

### Advisory identity handshake instead of kill-by-stored-PID for the Pi supervisor lane
- id: `rm-090` | track: reliability | priority: 94.0 | status: candidate
- acceptance: (1) no lifecycle decision (kill/drain/sweep) signals a bare stored PID — every decision proves identity through a kernel-backed handshake (pidfd on Linux; ESRCH on dead target) or an endpoint-incarnation check (socket dev+ino pin per opencode-pty unix.rs:101-127); (2) supervisor restart uses a generation counter + single-claim handoff ticket (ownership.rs:59-80 pattern) so two owners cannot both act; (3) a recycled-PID kill is structurally impossible, proven by an invariant test red on base with a recycled-pid fixture
- evidence: tmux client.c:66-99/105-170 (flock+socket handshake; kill(getpid()) in cmd-kill-server.c:57-60 — never a remembered PID); opencode @opencode/pty sweep order endpoint->registration->lock-last (sweep.rs:13-100)

### Fail-closed reaper consumer for native_process
- id: `rm-091` | track: reliability | priority: 92.0 | status: candidate
- acceptance: (1) a reaper/drain path consumes native_process and refuses to act — never guesses — on unverifiable identity: missing/ambiguous tuple means no signal; (2) drain requires a full incarnation match (pid+start_ticks+boot_id) plus a reapable-purpose allowlist (upstream REAPABLE_PURPOSES pattern); (3) behavior-contract tests prove the consumer runs against real persisted records, closing the zero-consumer gap (grep-verifiable)
- evidence: PR #531 body defers reaper matching to a validated follow-up; assess finding: native_process persisted with zero consumers; upstream issue #138939

### Forward-port upstream delegation lease/transcript semantics into the fork-only delegate stack
- id: `rm-092` | track: reliability | priority: 88.0 | status: candidate
- acceptance: (1) upstream commits 6059d35108a, 13e0ce98012 (reserve child transcripts before publishing session IDs) and e48531be298 (completed async records stop pinning the dispatching turn's Context) are port-verified in the fork delegate stack — tools/delegate_session_tool.py is absent upstream at v0.22.7 (git cat-file -e fails), so parity is manual, never merge-carried; (2) reconciliation with upstream PR 148646 / issue 148644 and fork PRs #533/#538 recorded
- evidence: cited SHAs resolve in the v0.22.5..v0.22.7 range (git log --no-walk --oneline); fork PR queue #533/#534/#538; upstream watchlist 148646

### Port the browser raw-CDP SSRF guards and the approval de-obfuscation families
- id: `rm-093` | track: reliability | priority: 86.0 | status: candidate
- acceptance: (1) the raw-CDP guard family is present post-adoption and test-covered: 09d2e686f9b (host read after userinfo), e20007e4e7c (bracketed IPv6), 09660feb36d (cloud-metadata floor with private-URL guard off), f4aa77a4678 (floor in both branches); (2) the approval de-obfuscation family is ported with behavior-contract tests (tools/approval_detection.py +133/-13: 6b1a418d697, 74b2ed65e65, f62f42e4cf6, 3f5612cde62); (3) both families green on the fork lint lanes
- evidence: upstream SHAs verified in-range; browser scope = 105 commits in v0.22.5..v0.22.7

### Close the Node engines-field gaps
- id: `rm-094` | track: reliability | priority: 80.0 | status: candidate
- acceptance: ui-tui, ui-tui/hermes-ink, web and apps/shared carry engines fields matching the root floor (>=26; LTS 26.13.0), website's floor is raised from >=20, and the engines-satisfiable test passes from a clean checkout without network (extends rm-080)
- evidence: package.json engines census (drift lane 2026-11-04); root/desktop already >=26 via stitch 3c3465fe00e; upstream floor 4d5c6cfb0c0

### Post-adoption prompt-cache and compression integrity check
- id: `rm-095` | track: reliability | priority: 76.0 | status: candidate
- acceptance: after rm-088, a recorded determination for upstream #148675 (0% prompt-cache hits via aux route, append-only prefix broken) and #148147 (compression regurgitation 26k->50k+): either the shared code path is absent in the fork (evidence cited) or the upstream fix is ported with an invariant test protecting the per-conversation cache invariant
- evidence: upstream issues open as of 2026-11-04; agent/prepared_compaction.py (new upstream, 558 lines) lands via rm-088

### Stage the provider SDK major-bump train after adoption
- id: `rm-096` | track: reliability | priority: 72.0 | status: candidate
- acceptance: (1) openai 2.24.0->3.x and anthropic 0.87.0->2.x ride separate staged lanes behind their own provider tests (pyproject pins are deliberate CVE pins — re-audit CVE-34450/34452 and the starlette CVE-2026-48710 down-pin at bump time); (2) fastapi/uvicorn/websockets minors folded in; (3) hermes pm lock run and uv.lock committed per pm doctrine; sequenced AFTER rm-088 so adoption aligns the base first
- evidence: drift lane table 2026-11-04 (pyproject.toml:40, :236/:554 vs PyPI latest); upstream rides openai 2.54.0 at v0.22.7

### Watch the opencode v2.2.x train; probe @opencode/pty protocol 7
- id: `rm-097` | track: reliability | priority: 68.0 | status: candidate
- acceptance: (1) a recorded probe decision when npm dist-tags.latest moves off 1.19.5 — GitHub already carries the stable v2.2.0..v2.2.5 train while /releases/latest and npm still serve 1.19.5 (verified 2026-11-04; always enumerate /releases, never trust /latest); (2) @opencode/pty (process-daemon, protocol 7 at v0.4.0) assessed as prior art for rm-089/rm-090, not adopted as a dependency
- evidence: api.github.com releases enumeration + npm dist-tags probe 2026-11-04 (run 70112009b8eb research); fork consumes the v1.19.x protocol (PRs #559/#561)

### Close the transient-SQLite-contention class on every cron firer lane
- id: `rm-098` | track: reliability | priority: 97.0 | status: candidate
- acceptance: (1) one shared transient-lock predicate (sqlite errorcode {SQLITE_BUSY, SQLITE_LOCKED} OR 'locked'/'busy' substring OR GatewayRPCError code 5001/'storage_unavailable') replaces the two disagreeing matchers in cron/scheduler_authority.py (:38-40, :226-234) and is used by the status/recover poll, the cancel op (:212), and reconcile_pending's recover poll (:302-310); (2) the CronExecutionUnknown failure tail (cron/scheduler.py:3471-3473) guards pause_for_unknown/give_up_execution with the settle-pattern try/except; (3) behavior-contract tests feed BOTH the raw sqlite3.OperationalError shape AND the code-5001 transport shape (tests/cron/test_scheduler_authority_lock_retry.py today feeds only raw shapes), proven red on base; (4) a read-pool routing decision for read-only polls is recorded (route status/recover through the mode=ro pool in hermes_state_readpool.py so polls stop contending, or a cited rejection); (5) journal-mode continuity sentinel: the cached _wal_active verdict (hermes_state.py:810-816) is re-checked at read-pool checkout and surfaced in hermes health; (6) the predicate+tests are PRed upstream — upstream/main carries cron/scheduler_authority.py without the retry helper, so the landing path is real — referencing open #135487/#140622/#131838
- evidence: campaign-recorded (run 1e2436bdf565): assess P1 + four-lane ideation consensus (delegate/354b711bb21342f7aa6c56e3aec458d5.json + lane-recovery-354b711bb21342f7aa6c56e3aec458d5/reliability-lane-c37bdb20.findings.json); wrap chain gateway/session_controls.py:327-333 -> hermes_cli/gateway_client.py:91-93; hermes_state.py:802 writer timeout=1.0 makes busy routine

### Split delegate-session authorization into observer and controller verbs
- id: `rm-099` | track: reliability | priority: 93.0 | status: candidate
- acceptance: (1) scope-match authorization (tools/delegate_session_tool.py:825-848) grants read-only recovery (status, offline summary, resume) while destructive verbs (stop; resume-with-new-goal on a non-owner session) require the owner conversation key or an explicit creation-time grant; (2) list rows shown to non-owner conversations redact last_line/error prose (up to 400 chars of another conversation's delegate output today); (3) a behavior-contract test exercises conversation B (same workspace scope, different owner) calling list/stop on A's session, proven red on base; (4) the tradeoff decision is recorded in tools/AGENTS.md
- evidence: campaign-recorded (run 1e2436bdf565 assess security lane P1): owner_scope is sha256(profile_root\0workspace) (:347-349, secret-free, identical across conversations); delegate_session is model-callable (toolsets.py:156) across ~20 gateway front-ends; stop path kills the live child (:1871-1878); lane-recovery-354b711bb21342f7aa6c56e3aec458d5/security-lane-9fcdb795.findings.json

### Waiver governance: freeze-at-snapshot ceilings, one #82010 helper, advisory debt ledger
- id: `rm-100` | track: reliability | priority: 84.0 | status: candidate
- acceptance: (1) a FILE_LINES waiver records the file's line count at grant time and the ratchet enforces growth-above-snapshot as blocking while shrinkage re-baselines down (scripts/code_health/report.py:15-19 _allow_lines currently accepts lines 1-5, disarming the whole file); (2) the triplicated #82010 empty-allowlist fail-closed branches (cron/jobs.py:1693/:1757, cron/scheduler.py:439-478, tui_gateway/server.py) collapse into one shared test-pinned helper and the three waivers shrink toward removal; (3) adoption-time advisory demotions (scripts/code_health/adoption.py:79-99) append to a committed debt ledger the next adoption diffs against (31 waivers rode in on v0.22.4 alone); (4) a guard test pins the waiver population so new waivers are reviewed diffs
- evidence: campaign-recorded (run 1e2436bdf565 ideation S5/S13/S15): natural experiment — non-waived agent/auxiliary_client.py froze 8403->8395 (2026-10-10 -> 11-03) while waived files grew freely (cron/scheduler.py +246, slack adapter +194); 10 line-1 waivers, three sharing identical #82010 text

### Adoption mechanization: standing delta ledger, conflict census, one-command repair kit
- id: `rm-101` | track: reliability | priority: 74.0 | status: candidate
- acceptance: (1) a committed per-file fork-vs-last-adopted-tag delta artifact (baseline vs v0.22.5: 323 files +24310/-1237; a filtered view excluding intentionally stripped website/docs) refreshed by a scheduled job; (2) the job also dry-runs a merge-tree conflict census against the newest upstream tag and reports conflict files by category (fork-only / upstream-only / both-changed); (3) a scripts/ post-adoption entrypoint regenerates the mechanical repair-tail artifacts (model catalog, contributor maps, prompt-surface token counts, engines guard — the v0.22.6 tail) idempotently; (4) rm-088's v0.22.7 pass consumes the census instead of rediscovering it
- evidence: campaign-recorded (run 1e2436bdf565 research S6/S10 + inversion rehearsal): conflict trend 24 (v0.22.4 #512) -> 2 (v0.22.5 #520) -> 18 (v0.22.6 b49317b4492); 97 files changed on both sides since v0.22.5; both sides touched cron/scheduler.py

### Deployment-verification lane: the canary probes the deployed gateway
- id: `rm-102` | track: reliability | priority: 66.0 | status: candidate
- acceptance: (1) the daily Canary Release lane (scripts/release.py; workflow fixed by 0639f3c847f/#560) gains a deployed-gateway health probe: stale-heartbeat row count using the epoch-correct comparison (last_heartbeat < strftime('%s','now')-N — datetime() mis-parses REAL unix epochs and silently reports zero stale rows), the running commit pin, and post-deploy stale-row drain; (2) the probe's first live assertion is the heartbeat-reaper heal (the three-times-verified two-file candidate), landed via the digest-based flow (base 027e3a0d175 is not an ancestor of origin/main via squash twin 99996064b77); (3) 'merged' vs 'healed' becomes a recorded determination for every fix riding this lane
- evidence: campaign-recorded (run 1e2436bdf565 research S11): deployed gateway pid 1373835 running since 2026-10-29 with 8 stale heartbeat rows (dead pids, ages 8088-14971 min) — push alone does not heal

### Crash-adoptable opencode serve singleton
- id: `rm-103` | track: reliability | priority: 56.0 | status: candidate
- acceptance: (1) the detached 'opencode serve' spawn (agent/opencode_client.py:302-321, start_new_session=True; atexit-only reaping at :355-361) persists its identity (pid, start_ticks, port, boot epoch) beside profile state at spawn and clears it on graceful shutdown; (2) at startup, a recorded-but-ownerless server with a dead or mismatched incarnation is killed and its port reclaimed (the fail-closed identity pattern rm-089/rm-090 establish); (3) a hard-crash test (SIGKILL the parent, restart) proves the singleton is adopted or reaped, never leaked
- evidence: campaign-recorded (run 1e2436bdf565 research): every gateway hard-exit currently leaks one node process + one port; nothing durable records the server's identity

## Closed items

- `rm-006` Port skills.auto_load from upstream — superseded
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
- `rm-079` Adopt upstream v0.22.2 (never v0.22.1) — done (v0.22.4 #512 1d574429595 and v0.22.5 #520 81a2c242a1b shipped; the train continues as rm-088)

<!-- managed by hermes-roadmap render; do not edit by hand -->
