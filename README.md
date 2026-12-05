# Inter-Harness Bridge (`inter-harness/1` & Federation Bus v2.1)

A zero-dependency Python 3.12 coordination layer, durable federation bus, and local read-only War Room UI for orchestrating multiple AI coding harnesses — **Claude Code**, **Codex**, and **Antigravity** — on the same codebase without manual copy-paste ("meat proxy") or unsafe autonomous writes.

> *"A human relaying context between agents is waste and should be automated; a human granting write authority is the safeguard and stays."*

---

## Why this exists

Developers increasingly combine multiple AI coding harnesses (e.g., **Claude Code** for deep code auditing and implementation, **Codex** for independent review/execution, and **Antigravity** for orchestration). Today, coordinating them requires manually copying plans, diffs, and verification outputs across terminals — or giving agents overly broad write permissions.

`inter-harness-bridge` solves this with two composable layers:

1. **`bridge` (`inter-harness/1`)** — Decoupled handoff messaging between harnesses with Git-backed Markdown ground truth, read-only wakeups, loop guards (`depth <= 3`), and cryptographic approval binding (`plan_sha256`).
2. **`federation` (Federation Bus v2.1 + War Room UI)** — A durable, append-only multi-turn coordinator with linked Git worktree isolation, operator-bound verification commands, cross-process kernel-locked recovery, and a local-only web UI (`127.0.0.1`) with provenance and provider usage inspection.

---

## Key Safety & Engineering Guarantees

- **Zero runtime dependencies:** Pure Python 3.12 standard library (`pytest` only for development).
- **Read-only by default:** Peer wakeups (`FYI`, `REVIEW`, `AUDIT`) run strictly in planning/read-only mode (`claude -p --permission-mode plan`, `codex exec` read-only, `antigravity --mode plan`). No `--dangerously-skip-permissions` or bypass flags are used.
- **Cryptographic approval binding:** Human approvals (`plan_sha256`, `task_sha256`, `report_sha256`) are bound to the exact plan, target, workspace, and verification contract. Any mutation invalidates approval.
- **Linked Git worktree isolation & independent verification:** Write turns require a linked Git worktree, preserve pre-existing tests, and run operator-authorized verification commands independently (`--verify-argv`).
- **Crash-safe durable storage:** `messages.jsonl` acts as an append-only transaction ledger; `sessions.lock` uses exclusive creation + kernel-locked mutex and PID creation-time comparison on Windows and POSIX.
- **Local-only War Room UI:** Read-only `127.0.0.1` server with strict Host/Origin checks, same-origin CSP, DOM-based Markdown rendering (raw HTML escaped), and provider token usage telemetry for Claude Code and Codex.
- **Security audit documented:** See [HARDENING_AUDIT_MATRIX.md](HARDENING_AUDIT_MATRIX.md) for resolved security findings (F1–F8) and architecture controls.

---

## Quick Start

### Install

```bash
python -m pip install -e .
```

### Federation Bus & War Room UI

```bash
# Initialize a coordination room in a workspace (or linked git worktree)
fed --workspace /path/to/repo init --epic "Refactor auth middleware and add regression tests"

# Post an operator task targeting Claude Code in planning mode
fed --workspace /path/to/repo post --intent "Inspect auth flow and propose a plan" --target claude_manager

# Inspect state or advance one turn
fed --workspace /path/to/repo status
fed --workspace /path/to/repo step

# Open the read-only local War Room UI (127.0.0.1)
fed --workspace /path/to/repo view
```

### Direct Inter-Harness Handoffs (`bridge`)

```bash
# Send a read-only review handoff to Claude Code
python -m bridge.cli send --to claude --action REVIEW --subject "Audit storage locking"

# Watch inbox reactively
python -m bridge.cli watch --for antigravity

# Approve a hash-bound write request
python -m bridge.cli approve --id ih_20260920T224041_7f3a1c
```

Set `INTER_HARNESS_VAULT_DIR` to point the handoff archive to any Git-backed Markdown directory. Optional Telegram push notifications require both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` environment variables and transmit only metadata pointers (never payloads).

---

## Running Tests

```bash
python -m pytest -q
```

The test suite (82 tests) covers schema validation, cryptographic hash binding, cross-process locks, orphan recovery, live TTL protection, CLI argument construction for Claude Code / Codex / Antigravity, session decoding, verification guards, and the War Room API — all offline using fake harnesses and mocked HTTP.

---

## Documentation

- [Federation Bus v2.1 Architecture & Operator Guide](federation/README.md)
- [Hardening Audit Matrix](HARDENING_AUDIT_MATRIX.md)

## License

[MIT](LICENSE)
