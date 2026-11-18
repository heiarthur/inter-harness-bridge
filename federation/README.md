# Federation Bus v2.1

Local Python 3.12 implementation of SPEC-002. Standard-library runtime; pytest is needed only for development. DSH is registered but disabled. No daemon, model request or notification is started by installation.

## Install and use

```powershell
python -m pip install -e C:\Projetos\inter-harness-bridge
fed --workspace C:\path\to\workspace init --epic "Describe the acceptance criteria"
fed --workspace C:\path\to\workspace post --intent "Inspect and propose a plan" --target claude_manager
fed --workspace C:\path\to\workspace status
fed --workspace C:\path\to\workspace step
```

`python -m federation.cli` is equivalent to `fed`. `step` actually starts a CLI and can consume model quota. Use `status` for inspection. `post` is an operator interface: its only accepted sender is `human`; agent responses are ingested by the daemon as untrusted data and cannot replace the verification contract.

For implementation, provision a **linked Git worktree** with a `feat/` or `fix/` branch, then initialize the room there. `post --action-class write --verify-argv '["python","-m","pytest","-q"]'` binds the operator's verification command. JSON argv is preferred; `--verify-cmd` supports simple quoted arguments, not pipes, redirects or shell programs implicitly. The command itself is operator-authorized code, not a sandbox. Never accept verification commands from untrusted agent reports.

`fed daemon --interval 180` polls file modification every two seconds and performs a full check every 180 seconds. Ctrl+C stops it. It does not install a scheduled task or service. All options after `fed` and before the subcommand, including `--workspace`, are global.

`fed approve --turn UUID` approves exactly the current contract; changing payload, target, workspace, intent, action class or verification invalidates approval. Credential/destructive actions, unavailable adapters and exhausted budgets cannot be bypassed by approve. Use `fed abort --turn UUID` to end an awaiting-human room. `unlock` only reclaims dead ownership; it never evicts a live process, even after TTL. An interrupted dispatch is recorded as failed and awaits manual review, avoiding blind repetition of potentially completed side effects.

## Routing and verification

Jev uses `https://api.typesafe.ai/v1/systemone`, `model=jev-latest`, named `questions` with `criteria`, and an `answers` mapping, following the existing Automa.tu worker. Export `JEV_API_KEY` through the existing secrets workflow; no keys are read from disk, printed or embedded. OpenRouter and Vercel keys are not interchangeable with this endpoint and are intentionally unsupported until dedicated adapters exist. HTTP timeout is five seconds. Invalid responses, missing credentials and outages select an offline **planning-only** fallback; they never authorize writing or completion.

Hard guards run before routing. A confidence below .60 escalates; intermediate confidence requests a different planning auditor. High risk or semantic test fraud always escalates. A human explicit target bypasses Jev selection but not hard guards. Approval is scoped to one turn.

Write execution requires linked-worktree isolation, preserves pre-existing tests/configuration, and runs the human verification argv independently. Existing test edits deliberately escalate rather than pretending semantic integrity is proven. New tests are permitted. Termination requires successful verification, a different auditor, and an unchanged workspace hash. Jev sees bounded verification output and diff statistics; it is not a proof of semantic correctness. Plans without empirical verification require operator closure rather than automatic success.

## Sessions and authority

Claude uses `-p --session-id UUID` then `--resume UUID`, with `--permission-mode plan|acceptEdits --permission-prompts none`. Antigravity uses `-p --mode plan|accept-edits`, captures the actual conversation ID and resumes it. Codex sends prompts on stdin with `exec --json`, starts a fresh session for every write turn, and resumes previous sessions only for planning with `exec resume UUID --json`. It explicitly sets read-only/workspace-write plus approval_policy=never. Codex JSONL is decoded separately. No bypass-permissions flags are used. DSH selection pauses for human review.


### Windows Codex sandbox

The adapter intentionally uses `--ignore-user-config`, which also omits the user's Windows sandbox selection. On Windows it therefore passes `-c features.prefer_mxc=true` for new and resumed sessions. This selects native MXC when supported by the device and policy; otherwise Codex retains its legacy sandbox selection/setup flow. It does not disable the sandbox, bypass managed requirements, grant network access, or change the requested read/write mode. Older CLI releases must support this feature; the live regression was verified on `0.167.0-alpha.4.1`.

A successful process exit or `-s workspace-write` argument alone is not proof of writable tools. On the affected host, an unprovisioned legacy backend produced effective `read-only` instructions and `CreateProcess ... blocked by policy`, even in a fresh write session. The same binary and command with `features.prefer_mxc=true` successfully ran `git status` in the linked worktree and created/read an ignored probe file. The common `.git` directory outside the worktree was not the cause of those read/execute failures; Git mutations remain subject to their own permissions.

Check the exact binary selected by `FED_CODEX_BIN` / PATH, then test without a model call:

```powershell
codex -c windows.sandbox=mxc sandbox --include-managed-config --permission-profile :workspace -- cmd.exe /d /c echo MXC_OK
codex doctor --json
```

If MXC is unavailable or prohibited, use the administrator-approved legacy provisioning described in the [official Windows sandbox guide](https://learn.chatgpt.com/docs/windows/windows-sandbox). Do not infer a restrictive cloud policy merely from the doctor's generic `including cloud-managed policy` configuration-scope label. Check the effective permission instructions and actual diagnostic findings. An already running federation daemon must be restarted to load adapter changes; a new `fed step` loads them immediately.

No merge, deploy, push or automatic publication is implemented. Planning restrictions rely on each harness's native permission enforcement. A worktree isolates repository changes, **not operating-system credentials, network or arbitrary shell access**. This is a coordinator for trusted local operators and cooperative harnesses, not an OS sandbox against a hostile process running as the same user. In particular the room files must not be treated as a cross-user authentication mechanism.

CLI output is validated before use. Reports are written by the orchestrator, never by a planning agent. Failed commands/timeouts become bounded retry deltas. No entire ledger is injected into model prompts. Each envelope includes the complete root task and the latest report as JSON data, together with their immutable references/hashes. Antigravity receives an attached -p= argument (shell=False), while other adapters receive stdin. Windows Antigravity prompts over 24,000 UTF-16 units fail explicitly rather than truncating requirements. A harness with an unrecognized output format fails closed; real CLI/provider integration remains a separate smoke test requiring model calls.

## Durable storage and SPEC deviations

`messages.jsonl` is an append-only transaction ledger: each record wraps `message` and its `room_state`. This deliberate extension makes the ledger authoritative after a crash between append and state-file replacement. `room_state.json` is a materialized snapshot. Truncated/corrupt ledger lines stop processing rather than being silently discarded. Back up a corrupted room before manual repair.

`sessions.lock` uses exclusive creation plus a kernel-locked `.mutex` to serialize stale recovery on Windows and POSIX. TTL alone never revokes a live PID. No force-unlock option exists. Restart after a crash may conservatively require human intervention when PID reuse prevents proving ownership dead.

All mutation APIs are intended to be used through the locked CLI/step path. Keep `.chat-room/` out of Git and restrict local access appropriately; reports and verification output may contain project data. Optional desktop-only alerts reuse `bridge.notify.show_desktop_toast` when `desktop_alerts` is enabled in state by a trusted integration. Telegram is not sent by this module.

## Validation

```powershell
python -m pytest -q
```

Tests cover cross-process locks, orphan recovery, live TTL protection, schema guards, confidence/risk/fraud routing, actual CLI argument construction, session decoding, payload and approval mutation, independent verification/audit, protected tests, retry limits and child-process timeout. They use fake harnesses and mocked HTTP: no live model billing or notifications.


## v2.1 — provenance and visual room

### AI usage panel

The viewer includes responsive provider cards, conversation search and signal filters. `/api/usage` reads saved CLI response artifacts without invoking agents or contacting providers. Each card displays the latest **reported** token snapshot for that provider in this room, with source/history details. Repeated ledger snapshots are deduplicated; resumed-session counters are never summed. Missing telemetry is unknown, not zero. A newer response without telemetry does not erase the last known sample; its original timestamp remains visible.

Codex `turn.completed.usage` includes cached input within input tokens. Claude result usage reports input, cache reads and cache creation separately; the combined total is shown only when all components are present. Claude `total_cost_usd`, when supplied, is labeled an estimate, not a subscription charge. The current Antigravity adapter has no supported structured usage parser. Account quotas remain explicitly **not connected** for all platforms; tokens cannot determine remaining subscription quota. DSH remains deferred.

Provider references: [Codex event contract](https://github.com/openai/codex/blob/main/sdk/typescript/src/events.ts), [Claude cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking), [Antigravity usage command](https://antigravity.google/docs/cli/commands/usage).

Use `fed --workspace C:\Projetos\inter-harness-bridge view` (alias `ui`), optionally `--port 4242 --no-browser`. The viewer is read-only, binds **127.0.0.1 only**, and stops on Ctrl+C. It never starts agents. No CDN, npm or runtime web dependencies are required. CSS, JavaScript and the conservative Markdown renderer ship inside `federation/web/` as package data, so installed wheels work outside the source directory too. This packaging location deliberately replaces the SPEC's repository-level `web/`.

The tree shows unique turns, with parent/child relationships and all status transitions retained in the inspector. The conversation can be filtered by turn. Tabs show report, exact sent envelope, raw CLI response, verification output, Jev metadata and provenance. Older turns whose last recorded state was in_progress are explicitly historical, not presented as live processes. Missing legacy envelopes are shown as unavailable; they are never fabricated from current data.

The API has `/api/state`, `/api/events`, and `/api/artifacts/<filename>`. State comes from the durable ledger, not a possibly stale materialized snapshot. Artifacts are confined to the artifact directory (including resolved symlinks), served as plain UTF-8 with nosniff. Host/Origin checks, a same-origin Content Security Policy and DOM-based Markdown rendering protect local data from unrelated websites and embedded report scripts. Only Markdown headings, paragraphs, lists, code, block quotes, emphasis and HTTP(S) links are supported; raw HTML is displayed as text. Reports above 8 MiB are not served in the browser.

Legacy 2.0 ledgers are normalized **in memory** by following actual parent links to the human root. No history is overwritten; the next committed transaction uses 2.1. Missing parents, inconsistent snapshots, changed immutable task references or hashes fail closed. `task_ref/task_sha256/root_turn_id` remain unchanged in every descendant, while `report_ref/report_sha256` describe the last result. Both task and report are checked before execution and approval. Old approvals must be reviewed again if their fingerprint lacks the new fields.

Retry messages now carry `phase` and `retry_target`; failed planning stays planning and returns to the same manager. `last_planner` and `last_executor` are separate. Offline routing remains planning-only even for a failed write. DSH remains disabled.

Process creation time is captured using Windows kernel APIs (Linux uses /proc). Lock recovery compares PID **and creation time**, not merely the executable name. Unknown identity/access remains locked conservatively. Live-owner TTL expiration never revokes a lock.

Executables can be set explicitly with `FED_AGY_BIN`, `FED_CLAUDE_BIN`, `FED_CODEX_BIN`, then PATH is tried. Known local installation paths are fallback only when unambiguous; multiple Codex versions require an explicit choice. `PYTHONUTF8=1` and `PYTHONIOENCODING=utf-8` are passed to children; these configure Python processes, not a guaranteed fix for native gRPC errors. Codex uses the verified **exec resume** subcommand, not the outdated --resume example in the SPEC.
