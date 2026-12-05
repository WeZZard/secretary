---
name: gate-hooks
description: "Install and verify zero-dependency repository Git gates, first-party cross-harness PreToolUse anti-bypass hooks, and cross-harness skill symlinks."
---

# Gate Hooks

Enforce repository code-quality gates and blind-test immutability automatically across Antigravity, Claude Code, Codex, Pi, and OpenCode using strictly first-party native interfaces and standard library scripts—with zero third-party wrapper dependencies and without versioning or mutating operator global `AGENTS.md` / `CLAUDE.md`.

## Two-Layer Enforcement Architecture

1. **Repository Git Gates (`.githooks/pre-commit`, `.githooks/pre-push`)**:
   - Triggered identically by every Agent Harness and human terminal session.
   - `pre-commit` runs fast formatting, structural size caps, unwrap/purity hygiene, frozen blind-test SHA-256 checks, and staged linter verification.
   - `pre-push` runs the repository's full fitness suite (including Split-Repo Dry Run).
2. **First-Party Harness Anti-Bypass Shims (`scripts/gate_guard.py`)**:
   - Installed strictly at repository scope via each Harness's official native mechanism:
     - Antigravity: `.agents/hooks.json` (`PreToolUse`)
     - Claude Code: `.claude/settings.json` (`hooks.PreToolUse`)
     - Codex: `.codex/hooks.json` (`hooks.PreToolUse`)
     - Pi: `.pi/extensions/gate-guard.ts` (`pi.on("tool_call", ...)`)
     - OpenCode: `opencode.json` + `.opencode/plugins/gate-guard.js` (`tool.execute.before`)
   - Adds zero lint latency to normal reads/edits; hard-blocks `git --no-verify` / `git commit -n` / `core.hooksPath` bypasses and direct edits or shell mutations targeting frozen blind tests, `.githooks/*`, or `scripts/frozen_blind_tests.sha256`.
   - Automatically configures `git config --local core.hooksPath .githooks` on first invocation in fresh clones.

## CLI Scripts

- **Install or check gates in a repository**:
  ```bash
  python3 scripts/install_repo_gates.py --repo /path/to/repo
  python3 scripts/install_repo_gates.py --repo /path/to/repo --check
  ```
- **Sync or verify skill symlinks across all 5 Agent Harnesses** (never touches `~/AGENTS.md`, `~/CLAUDE.md`, or global settings):
  ```bash
  python3 scripts/sync_harness_skills.py
  python3 scripts/sync_harness_skills.py --check
  ```
- **Authorized maintenance overrides** (for operator-sanctioned workflows only):
  - `COMPUTER_ALLOW_BLIND_AUTHORING=1`: permits writing new blind test files during clean-room blind authoring.
  - `GATE_HOOKS_ADMIN=1`: permits editing `.githooks/*` or `scripts/frozen_blind_tests.sha256` during gate maintenance.
