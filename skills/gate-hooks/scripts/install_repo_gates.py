#!/usr/bin/env python3
"""Idempotent installer for self-contained Git gates and 5 first-party Harness shims.

Installs strictly inside the target repository with zero third-party wrapper dependencies.
Never reads, writes, or modifies operator ~/CLAUDE.md, ~/AGENTS.md, or global host configs.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ANTIGRAVITY_CMD = (
    "if [ -f ../scripts/gate_guard.py ]; then /usr/bin/env python3 -B ../scripts/gate_guard.py --harness antigravity; "
    "elif [ -f ./scripts/gate_guard.py ]; then /usr/bin/env python3 -B ./scripts/gate_guard.py --harness antigravity; "
    'elif _r="$(git rev-parse --show-toplevel 2>/dev/null)" && [ -n "$_r" ] && [ -f "$_r/scripts/gate_guard.py" ]; then '
    '/usr/bin/env python3 -B "$_r/scripts/gate_guard.py" --harness antigravity; '
    'else printf \'{"decision":"deny","reason":"Repository gate_guard.py missing (fail-closed)."}\\n\'; fi'
)
CLAUDE_CMD = (
    'if [ -n "${CLAUDE_PROJECT_DIR:-}" ] && [ -f "$CLAUDE_PROJECT_DIR/scripts/gate_guard.py" ]; then '
    '/usr/bin/env python3 -B "$CLAUDE_PROJECT_DIR/scripts/gate_guard.py" --harness claude; '
    "elif [ -f ./scripts/gate_guard.py ]; then /usr/bin/env python3 -B ./scripts/gate_guard.py --harness claude; "
    "elif [ -f ../scripts/gate_guard.py ]; then /usr/bin/env python3 -B ../scripts/gate_guard.py --harness claude; "
    'elif _r="$(git rev-parse --show-toplevel 2>/dev/null)" && [ -n "$_r" ] && [ -f "$_r/scripts/gate_guard.py" ]; then '
    '/usr/bin/env python3 -B "$_r/scripts/gate_guard.py" --harness claude; '
    "else printf 'Repository gate_guard.py missing (fail-closed).\\n' >&2; exit 2; fi"
)
CODEX_CMD = (
    "if [ -f ./scripts/gate_guard.py ]; then /usr/bin/env python3 -B ./scripts/gate_guard.py --harness codex; "
    "elif [ -f ../scripts/gate_guard.py ]; then /usr/bin/env python3 -B ../scripts/gate_guard.py --harness codex; "
    'elif _r="$(git rev-parse --show-toplevel 2>/dev/null)" && [ -n "$_r" ] && [ -f "$_r/scripts/gate_guard.py" ]; then '
    '/usr/bin/env python3 -B "$_r/scripts/gate_guard.py" --harness codex; '
    'else printf \'{"decision":"block","reason":"Repository gate_guard.py missing (fail-closed)."}\\n\'; fi'
)

PI_EXTENSION_TS = """// First-party Pi repository-local anti-bypass gate extension (zero third-party deps).
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const WATCHED_TOOLS = new Set(["bash", "write", "edit", "patch"]);

function resolveGuardScript(cwd: string): string | null {
  const here = dirname(fileURLToPath(import.meta.url));
  const direct = resolve(here, "../../scripts/gate_guard.py");
  if (existsSync(direct)) return direct;
  let cur = resolve(cwd);
  for (;;) {
    const candidate = resolve(cur, "scripts/gate_guard.py");
    if (existsSync(candidate)) return candidate;
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  return null;
}

export default function (pi: any) {
  pi.on("tool_call", async (event: any, ctx?: any) => {
    const toolName = String(event?.toolName ?? "").toLowerCase();
    if (!WATCHED_TOOLS.has(toolName)) return undefined;
    const cwd = ctx?.cwd || process.cwd();
    const guard = resolveGuardScript(cwd);
    if (!guard) return { block: true, reason: "Repository gate guard script missing (fail-closed)." };
    const res = spawnSync("python3", ["-B", guard, "--harness", "pi"], {
      input: JSON.stringify({ tool_name: event.toolName, tool_input: event.input ?? {}, cwd }),
      encoding: "utf-8",
      timeout: 10000,
    });
    if (res.error || res.status !== 0 || !res.stdout) {
      return { block: true, reason: "Repository gate guard execution failed closed." };
    }
    try {
      const parsed = JSON.parse(res.stdout.trim());
      if (parsed && parsed.block === true) {
        return { block: true, reason: String(parsed.reason || "Blocked by repository gate guard.") };
      }
      if (parsed && parsed.block === false) return undefined;
    } catch {
      return { block: true, reason: "Repository gate guard returned malformed JSON (fail-closed)." };
    }
    return { block: true, reason: "Repository gate guard returned unexpected decision (fail-closed)." };
  });
}
"""

OPENCODE_PLUGIN_JS = """// First-party OpenCode repository-local anti-bypass gate plugin (zero third-party deps).
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const WATCHED_TOOLS = new Set([
  "bash",
  "shell",
  "edit",
  "write",
  "patch",
  "apply_patch",
  "multiedit",
]);

function resolveGuardScript(directory) {
  const here = dirname(fileURLToPath(import.meta.url));
  const direct = resolve(here, "../../scripts/gate_guard.py");
  if (existsSync(direct)) return direct;
  let cur = resolve(directory || process.cwd());
  for (;;) {
    const candidate = resolve(cur, "scripts/gate_guard.py");
    if (existsSync(candidate)) return candidate;
    const parent = dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  return null;
}

export const GateGuardPlugin = async ({ directory } = {}) => {
  const cwd = directory || process.cwd();
  return {
    "tool.execute.before": async (input, output) => {
      const toolName = String(input?.tool ?? "").toLowerCase();
      if (!WATCHED_TOOLS.has(toolName)) return;
      const guard = resolveGuardScript(cwd);
      if (!guard) throw new Error("Repository gate guard script missing (fail-closed).");
      const res = spawnSync("python3", ["-B", guard, "--harness", "opencode"], {
        input: JSON.stringify({ tool_name: input?.tool ?? "", tool_input: output?.args ?? {}, cwd }),
        encoding: "utf-8",
        timeout: 10000,
      });
      if (res.error || res.status !== 0 || !res.stdout) {
        throw new Error("Repository gate guard execution failed closed.");
      }
      let parsed = null;
      try {
        parsed = JSON.parse(res.stdout.trim());
      } catch {
        throw new Error("Repository gate guard returned malformed JSON (fail-closed).");
      }
      if (parsed && parsed.block === true) {
        throw new Error(String(parsed.reason || "Blocked by repository gate guard."));
      }
      if (!parsed || parsed.block !== false) {
        throw new Error("Repository gate guard returned unexpected decision (fail-closed).");
      }
    },
  };
};

export default {
  id: "gate-guard",
  server: GateGuardPlugin,
};
"""


def make_hook_script(verify_cmd: str, mode: str) -> str:
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"\n'
        'cd "$REPO_ROOT"\n'
        f'if [ -x "{verify_cmd}" ]; then\n'
        f'  exec "{verify_cmd}" --mode {mode}\n'
        "else\n"
        f'  echo "ERROR: expected executable verify command \'{verify_cmd}\' missing" >&2\n'
        "  exit 1\n"
        "fi\n"
    )


def write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def read_json_dict(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def write_json_dict(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def merge_antigravity_hooks(path: Path) -> None:
    data = read_json_dict(path)
    data["repo-gate-guard"] = {
        "PreToolUse": [
            {
                "matcher": "run_command|edit_file|write_file|replace_file_content|multi_replace_file_content|write_to_file",
                "hooks": [{"type": "command", "command": ANTIGRAVITY_CMD, "timeout": 10}],
            }
        ]
    }
    write_json_dict(path, data)


def merge_claude_settings(path: Path) -> None:
    data = read_json_dict(path)
    pre_list: List[Dict[str, Any]] = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
    pre_list[:] = [
        item for item in pre_list
        if not any("gate_guard.py" in str(h.get("command", "")) for h in item.get("hooks", []))
    ]
    pre_list.append({
        "matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit",
        "hooks": [{"type": "command", "command": CLAUDE_CMD, "timeout": 10}],
    })
    write_json_dict(path, data)


def merge_codex_hooks(path: Path) -> None:
    data = read_json_dict(path)
    pre_list: List[Dict[str, Any]] = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
    pre_list[:] = [
        item for item in pre_list
        if not any("gate_guard.py" in str(h.get("command", "")) for h in item.get("hooks", []))
    ]
    pre_list.append({"hooks": [{"type": "command", "command": CODEX_CMD, "timeout": 10}]})
    write_json_dict(path, data)


def merge_opencode_config(path: Path) -> None:
    data = read_json_dict(path)
    data.setdefault("$schema", "https://opencode.ai/config.json")
    plugins = data.get("plugin") if isinstance(data.get("plugin"), list) else []
    entry = "./.opencode/plugins/gate-guard.js"
    if entry not in plugins:
        plugins.append(entry)
    data["plugin"] = plugins
    write_json_dict(path, data)


def _extract_pre_tool_use(data: Dict[str, Any]) -> Any:
    hooks = data.get("hooks")
    return hooks.get("PreToolUse", []) if isinstance(hooks, dict) else []


def _extract_antigravity_guard(data: Dict[str, Any]) -> Any:
    guard = data.get("repo-gate-guard")
    if not isinstance(guard, dict) or guard.get("enabled") is False:
        return {}
    return guard


def _check_json_entry(repo: Path, rel: str, extractor: Callable[[Dict[str, Any]], Any], needle: str) -> Optional[str]:
    p = repo / rel
    if not p.is_file():
        return f"Missing hook config file: {p}"
    try:
        data = read_json_dict(p)
        if needle not in json.dumps(extractor(data)):
            return f"Missing gate registration '{needle}' in {p}"
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return f"Invalid JSON config {p}: {exc}"
    return None


def _check_git_hook_contents(repo: Path) -> List[str]:
    errs: List[str] = []
    for name, expected_flag in (("pre-commit", "--mode pre-commit"), ("pre-push", "--mode full")):
        hp = repo / ".githooks" / name
        if not hp.is_file() or not os.access(hp, os.X_OK):
            errs.append(f"Missing executable file: {hp}")
        elif expected_flag not in hp.read_text(encoding="utf-8", errors="ignore"):
            errs.append(f"Git hook {hp} missing expected '{expected_flag}' invocation")
    return errs


def check_installation(repo: Path) -> List[str]:
    errors = _check_git_hook_contents(repo)
    guard_bin = repo / "scripts" / "gate_guard.py"
    if not guard_bin.is_file() or not os.access(guard_bin, os.X_OK):
        errors.append(f"Missing executable file: {guard_bin}")
    json_checks = [
        (".agents/hooks.json", _extract_antigravity_guard, "gate_guard.py --harness antigravity"),
        (".claude/settings.json", _extract_pre_tool_use, "gate_guard.py --harness claude"),
        (".codex/hooks.json", _extract_pre_tool_use, "gate_guard.py --harness codex"),
        ("opencode.json", lambda d: d.get("plugin", []), "./.opencode/plugins/gate-guard.js"),
    ]
    for rel, extractor, needle in json_checks:
        err = _check_json_entry(repo, rel, extractor, needle)
        if err:
            errors.append(err)
    for rel, tokens in (
        (".pi/extensions/gate-guard.ts", ("--harness", '"pi"')),
        (".opencode/plugins/gate-guard.js", ("--harness", '"opencode"')),
    ):
        p = repo / rel
        if not p.is_file():
            errors.append(f"Missing hook config file: {p}")
        elif not all(tok in p.read_text(encoding="utf-8", errors="ignore") for tok in tokens):
            errors.append(f"Missing gate invocation tokens in {p}")
    if (repo / ".git").exists():
        res = subprocess.run(
            ["git", "-C", str(repo), "config", "--local", "--get", "core.hooksPath"],
            capture_output=True, text=True, check=False,
        )
        if res.stdout.strip() != ".githooks":
            errors.append(f"Expected git core.hooksPath=.githooks, got '{res.stdout.strip()}'")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Install self-contained Git and 5-Harness gate hooks in a repo.")
    parser.add_argument("--repo", required=True, help="Path to target Git repository.")
    parser.add_argument("--verify-cmd", default="./scripts/verify_code_quality.sh", help="Repo-relative verify command.")
    parser.add_argument("--check", action="store_true", help="Verify installation without modifying files.")
    ns = parser.parse_args()

    repo = Path(ns.repo).resolve()
    if not repo.is_dir():
        print(f"ERROR: repository path does not exist: {repo}", file=sys.stderr)
        return 1
    if ns.check:
        errors = check_installation(repo)
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1 if errors else (print(f"PASS: repository gate hooks verified in {repo}") or 0)

    src_guard = Path(__file__).resolve().parent / "gate_guard.py"
    if not src_guard.is_file():
        print(f"ERROR: bundled gate_guard.py missing at {src_guard}", file=sys.stderr)
        return 1

    dst_guard = repo / "scripts" / "gate_guard.py"
    dst_guard.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src_guard, dst_guard)
    dst_guard.chmod(dst_guard.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    write_executable(repo / ".githooks" / "pre-commit", make_hook_script(ns.verify_cmd, "pre-commit"))
    write_executable(repo / ".githooks" / "pre-push", make_hook_script(ns.verify_cmd, "full"))
    merge_antigravity_hooks(repo / ".agents" / "hooks.json")
    merge_claude_settings(repo / ".claude" / "settings.json")
    merge_codex_hooks(repo / ".codex" / "hooks.json")

    pi_ext = repo / ".pi" / "extensions" / "gate-guard.ts"
    pi_ext.parent.mkdir(parents=True, exist_ok=True)
    pi_ext.write_text(PI_EXTENSION_TS, encoding="utf-8")

    oc_plugin = repo / ".opencode" / "plugins" / "gate-guard.js"
    oc_plugin.parent.mkdir(parents=True, exist_ok=True)
    oc_plugin.write_text(OPENCODE_PLUGIN_JS, encoding="utf-8")
    merge_opencode_config(repo / "opencode.json")

    if (repo / ".git").exists():
        subprocess.run(["git", "-C", str(repo), "config", "--local", "core.hooksPath", ".githooks"], check=True)

    errors = check_installation(repo)
    for err in errors:
        print(f"FAIL: {err}", file=sys.stderr)
    if errors:
        return 1
    print(f"OK: installed self-contained Git gates and 5 first-party Harness shims in {repo}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
