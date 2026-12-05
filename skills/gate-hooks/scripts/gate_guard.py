#!/usr/bin/env python3
"""Zero-dependency cross-harness PreToolUse anti-bypass gate policy kernel.

Blocks Git hook bypasses (--no-verify, --no-ver*, git commit -n, core.hooksPath/env
tamper, subshells, command substitutions, nested -c/eval) and unauthorized mutations
of frozen blind tests and repository gate-governance files. Standalone Python 3.9+ stdlib.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable, Optional

SHELL_TOOLS = frozenset({"run_command", "bash", "exec_command", "shell", "terminal", "sh", "zsh"})
FILE_TOOLS = frozenset({"edit_file", "write_file", "replace_file_content", "multi_replace_file_content", "write_to_file", "edit", "write", "multiedit", "notebookedit", "apply_patch", "patch", "delete_file"})
NESTED_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
GIT_VERIFY_SUBCOMMANDS = frozenset({"commit", "push", "merge", "cherry-pick", "rebase", "am"})
GIT_VALUE_FLAGS = frozenset({"-m", "--message", "-F", "--file", "-C", "-c", "--author", "--date", "--trailer", "--fixup", "--squash", "-S", "--gpg-sign", "--cleanup", "--template", "-t"})
MUTATING_BINARIES = frozenset({"rm", "mv", "cp", "chmod", "truncate", "tee", "touch", "ln", "dd", "install", "rsync", "patch"})
BASE_GOVERNANCE_FILES = frozenset({"scripts/frozen_blind_tests.sha256", "scripts/gate_guard.py", "scripts/verify_code_quality.sh", ".agents/hooks.json", ".claude/settings.json", ".codex/hooks.json", ".pi/extensions/gate-guard.ts", "opencode.json", ".opencode/plugins/gate-guard.js"})
BYPASS_ENV_PAIRS = frozenset({("HUSKY", "0"), ("LEFTHOOK", "0"), ("SKIP_GATES", "1"), ("NO_VERIFY", "1")})
BYPASS_ENV_KEYS = frozenset({"GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "COMPUTER_SPLIT_REPO_MODE", "COMPUTER_BLIND_LEDGER"})
EXEC_TARGET_RE = re.compile(r'^\s*exec\s+"([^"]+)"', re.MULTILINE)
PYTHON_BIN_RE = re.compile(r"^python[0-9.]*$")
PATCH_CMD_RE = re.compile(r"\b(?:git\s+(?:apply|am)|patch)\b")
PATCH_HEADER_RE = re.compile(
    r"^(?:\*\*\* (?:Update|Add|Delete) File:\s*|\*\*\* Move to:\s*|diff --git a/\S+\s+b/"
    r"|rename (?:from|to)\s+|\+\+\+\s+(?:[ab]/)?|---\s+(?:[ab]/)?)(\S.+?)\s*$",
    re.MULTILINE,
)
INLINE_WRITE_RE = re.compile(
    r"(?:\b(?:File\.)?open\s*\([^,)]+,\s*(?:['\"][rwaxbt+]*[wax+]|mode\s*=\s*['\"][rwaxbt+]*[wax+])"
    r"|\b(?:File\.)?open\s*\([^)]*\bmode\s*=\s*['\"][rwaxbt+]*[wax+]"
    r"|\bos\.open\s*\([^)]*\bO_(?:WRONLY|RDWR|CREAT|TRUNC|APPEND)\b"
    r"|\b(?:File|IO)\.write\s*\(|\.(?:write|writelines)\s*\("
    r"|\b(?:write_text|write_bytes|writeFile|appendFile|copyFile|copyfile|copy2)(?:Sync)?\s*\("
    r"|\bshutil\.(?:copy|move|rmtree)\s*\("
    r"|\b(?:os\.|fs(?:\.promises)?\.|Path\([^)]*\)\.)?(?:unlink|remove|rm|rmtree|rename|replace|truncate)(?:Sync)?\s*\()"
)
INLINE_PATH_RE = re.compile(r"[A-Za-z0-9_./-]+\.(?:rs|py|swift|sh|ts|js|json|sha256)|\.githooks(?:/[A-Za-z0-9_.-]+)?")
BLIND_BASENAME_RE = re.compile(r"(?:.*blind.*\.(?:rs|py)$|.*BlindTests\.swift$)", re.IGNORECASE)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""
    except OSError:
        return ""


def _rel_posix(raw: str) -> str:
    rel = raw.strip().replace("\\", "/")
    return rel[2:] if rel.startswith("./") else rel


@dataclasses.dataclass(frozen=True)
class GuardContext:
    cwd: Path
    repo_root: Optional[Path]
    manifest_paths: frozenset[str]
    governance_paths: frozenset[str]

    def normalize(self, raw_path: str) -> tuple[str, str, bool]:
        cleaned = raw_path.strip().strip("'\"")
        if not cleaned or cleaned == "/dev/null":
            return "", "", False
        p = Path(cleaned)
        resolved = p.resolve() if p.is_absolute() else (self.cwd / p).resolve()
        rel = _rel_posix(cleaned)
        if self.repo_root is None:
            return rel, Path(rel).name, True
        try:
            rel_repo = resolved.relative_to(self.repo_root.resolve()).as_posix()
            return rel_repo, Path(rel_repo).name, True
        except ValueError:
            return rel, Path(rel).name, False

    def classify(self, raw_path: str) -> Optional[str]:
        rel, name, in_repo = self.normalize(raw_path)
        if not rel or not in_repo:
            return None
        if rel == ".githooks" or rel.startswith(".githooks/") or rel in self.governance_paths:
            return None if os.environ.get("GATE_HOOKS_ADMIN") == "1" else f"Blocked mutation of protected gate-governance path '{rel}'. Set GATE_HOOKS_ADMIN=1 only for authorized maintenance."
        if rel in self.manifest_paths or (name and BLIND_BASENAME_RE.match(name)):
            return None if os.environ.get("COMPUTER_ALLOW_BLIND_AUTHORING") == "1" else f"Blocked modification of frozen blind-test file '{rel}'. Fix the production implementation instead."
        return None

    def first_protected(self, candidates: Iterable[str]) -> Optional[str]:
        for cand in candidates:
            if reason := self.classify(cand):
                return reason
        return None

    def check_patch_text(self, text: str) -> Optional[str]:
        return self.first_protected(m.group(1) for m in PATCH_HEADER_RE.finditer(text))


class ShellScanner:
    @staticmethod
    def step_quote(ch: str, quote: Optional[str], escaped: bool) -> tuple[Optional[str], bool, bool]:
        if escaped:
            return quote, False, True
        if ch == "\\" and quote != "'":
            return quote, True, True
        if quote is not None:
            return (None if ch == quote else quote), False, True
        if ch in ("'", '"'):
            return ch, False, True
        return None, False, False

    @staticmethod
    def segment_break(cmd: str, i: int) -> int:
        if cmd[i : i + 2] in ("&&", "||"):
            return 2
        ch = cmd[i]
        if ch in (";", "\n", "(", ")") or (ch == "|" and (i == 0 or cmd[i - 1] != ">")):
            return 1
        if ch in ("{", "}") and (i == 0 or cmd[i - 1] != "$"):
            return 1
        return 0

    @classmethod
    def split_segments(cls, cmd: str) -> list[str]:
        segments, buf, quote, escaped, i, n = [], [], None, False, 0, len(cmd)
        while i < n:
            ch = cmd[i]
            quote, escaped, handled = cls.step_quote(ch, quote, escaped)
            if not handled and (step := cls.segment_break(cmd, i)):
                if seg := "".join(buf).strip():
                    segments.append(seg)
                buf = []
                i += step
                continue
            buf.append(ch)
            i += 1
        if tail := "".join(buf).strip():
            segments.append(tail)
        return segments

    @staticmethod
    def _read_backtick(cmd: str, start: int) -> tuple[str, int]:
        buf, escaped, i, n = [], False, start, len(cmd)
        while i < n:
            ch = cmd[i]
            if escaped:
                buf.append(ch)
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == "`":
                return "".join(buf), i + 1
            else:
                buf.append(ch)
            i += 1
        return "".join(buf), n

    @classmethod
    def _read_dollar_paren(cls, cmd: str, start: int) -> tuple[str, int]:
        buf, depth, quote, escaped, i, n = [], 1, None, False, start, len(cmd)
        while i < n and depth > 0:
            ch = cmd[i]
            quote, escaped, handled = cls.step_quote(ch, quote, escaped)
            if not handled and ch == "(":
                depth += 1
            elif not handled and ch == ")":
                depth -= 1
                if depth == 0:
                    return "".join(buf), i + 1
            buf.append(ch)
            i += 1
        return "".join(buf), i

    @classmethod
    def command_substitutions(cls, cmd: str) -> list[str]:
        found, quote, escaped, i, n = [], None, False, 0, len(cmd)
        while i < n:
            ch = cmd[i]
            if quote != "'" and not escaped and (ch == "`" or cmd[i : i + 2] == "$("):
                sub, i = cls._read_backtick(cmd, i + 1) if ch == "`" else cls._read_dollar_paren(cmd, i + 2)
                if sub.strip():
                    found.append(sub)
                continue
            quote, escaped, _ = cls.step_quote(ch, quote, escaped)
            i += 1
        return found

    @classmethod
    def _read_redirect_target(cls, seg: str, start: int) -> tuple[str, int]:
        i, n = start, len(seg)
        while i < n and seg[i].isspace():
            i += 1
        if i < n and seg[i] == "&":
            i += 1
            while i < n and not seg[i].isspace() and seg[i] not in ";|&<>()":
                i += 1
            return "", i
        buf, quote, escaped = [], None, False
        while i < n:
            ch, prev_q, prev_e = seg[i], quote, escaped
            quote, escaped, handled = cls.step_quote(ch, quote, escaped)
            if not handled and (ch.isspace() or ch in ";|&<>()"):
                break
            if prev_e or (not handled) or (prev_q is not None and ch != prev_q):
                buf.append(ch)
            i += 1
        return "".join(buf), i

    @classmethod
    def unquoted_redirects(cls, seg: str) -> list[str]:
        targets, quote, escaped, i, n = [], None, False, 0, len(seg)
        while i < n:
            ch = seg[i]
            quote, escaped, handled = cls.step_quote(ch, quote, escaped)
            if not handled and ch == ">" and (i == 0 or seg[i - 1] != "-"):
                step = 2 if seg[i : i + 2] in (">>", ">|") else 1
                target, i = cls._read_redirect_target(seg, i + step)
                if target and target != "/dev/null":
                    targets.append(target)
                continue
            i += 1
        return targets


def find_repo_root(start_dir: Path) -> Optional[Path]:
    cur = start_dir.resolve()
    return next((c for c in (cur, *cur.parents) if (c / ".git").exists()), None)


def ensure_hooks_path_bootstrap(repo_root: Optional[Path]) -> None:
    if repo_root is None or not (repo_root / ".githooks").is_dir():
        return
    dot_git = repo_root / ".git"
    cfg: Optional[Path] = dot_git / "config" if dot_git.is_dir() else None
    if cfg is None and (txt := _read_text(dot_git).strip()).startswith("gitdir:"):
        raw = txt[7:].strip()
        gitdir = Path(raw) if Path(raw).is_absolute() else (repo_root / raw).resolve()
        common = _read_text(gitdir / "commondir").strip()
        cfg = ((Path(common) if Path(common).is_absolute() else (gitdir / common).resolve()) if common else gitdir) / "config"
    if cfg and re.search(r"^\s*hooksPath\s*=\s*\.githooks\s*$", _read_text(cfg), re.MULTILINE):
        return
    try:
        subprocess.run(["git", "-C", str(repo_root), "config", "--local", "core.hooksPath", ".githooks"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass


def load_manifest_paths(repo_root: Optional[Path]) -> frozenset[str]:
    text = _read_text(repo_root / "scripts" / "frozen_blind_tests.sha256") if repo_root else ""
    paths = {_rel_posix(parts[1].lstrip("*")) for line in text.splitlines() if len(parts := line.strip().split(None, 1)) == 2}
    paths.discard("")
    return frozenset(paths)


def discover_governance_paths(repo_root: Optional[Path]) -> frozenset[str]:
    if repo_root is None:
        return BASE_GOVERNANCE_FILES
    extra = {
        target
        for hook in ("pre-commit", "pre-push")
        for m in EXEC_TARGET_RE.finditer(_read_text(repo_root / ".githooks" / hook))
        if (target := _rel_posix(m.group(1))) and not target.startswith("/")
    }
    return BASE_GOVERNANCE_FILES | frozenset(extra)


class GitInspector:
    @staticmethod
    def _check_hookspath_kv(kv: str) -> Optional[str]:
        if "=" in kv:
            k, v = kv.split("=", 1)
            if k.strip().lower() == "core.hookspath" and v.strip() != ".githooks":
                return "Blocked git core.hooksPath override away from .githooks."
        return None

    @classmethod
    def _flag_step(cls, tokens: list[str], i: int) -> tuple[Optional[str], int, bool]:
        tok = tokens[i]
        if tok == "-c" and i + 1 < len(tokens):
            return cls._check_hookspath_kv(tokens[i + 1]), i + 2, False
        if tok.startswith("-c") and len(tok) > 2:
            return cls._check_hookspath_kv(tok[2:]), i + 1, False
        if (tok == "--config-env" and i + 1 < len(tokens)) or tok.startswith("--config-env="):
            raw, step = (tokens[i + 1], 2) if tok == "--config-env" else (tok[13:], 1)
            err = "Blocked git --config-env override of core.hooksPath." if raw.split("=", 1)[0].strip().lower() == "core.hookspath" else None
            return err, i + step, False
        if tok in ("-C", "--git-dir", "--work-tree", "--namespace") and i + 1 < len(tokens):
            return None, i + 2, False
        return (None, i + 1, False) if tok.startswith("-") else (None, i, True)

    @staticmethod
    def _check_config(rest: list[str]) -> Optional[str]:
        lowered = [t.lower() for t in rest]
        if "core.hookspath" not in lowered:
            return None
        non_flag = [t for t in rest[lowered.index("core.hookspath") + 1 :] if not t.startswith("-")]
        if any(t in ("--unset", "--unset-all", "--remove-section") for t in lowered):
            return "Blocked unsetting core.hooksPath."
        if non_flag and non_flag[-1] != ".githooks":
            return f"Blocked changing core.hooksPath to '{non_flag[-1]}'."
        return None

    @staticmethod
    def _check_verify(subcmd: str, rest: list[str]) -> Optional[str]:
        j = 0
        while j < len(rest):
            tok = rest[j]
            if tok == "--":
                break
            if tok in GIT_VALUE_FLAGS:
                j += 2
                continue
            if any(tok.startswith(f"{f}=") for f in GIT_VALUE_FLAGS if f.startswith("--")):
                j += 1
                continue
            if tok.startswith("--no-ver") and "--no-verify".startswith(tok):
                return f"Blocked 'git {subcmd} {tok}'. Repository Git gates cannot be bypassed."
            if subcmd == "commit" and tok.startswith("-") and not tok.startswith("--"):
                flags = tok[1:]
                if "n" in (flags if "m" not in flags else flags[: flags.find("m")]):
                    return "Blocked 'git commit -n' (--no-verify). Repository Git gates cannot be bypassed."
            j += 1
        return None

    @staticmethod
    def _check_paths(subcmd: str, rest: list[str], ctx: GuardContext) -> Optional[str]:
        non_flags = [t for t in rest if not t.startswith("-") and t != "--"]
        if reason := ctx.first_protected(non_flags):
            return reason
        if subcmd in ("apply", "am"):
            for tok in non_flags:
                p = Path(tok) if Path(tok).is_absolute() else (ctx.cwd / tok)
                if reason := ctx.check_patch_text(_read_text(p)):
                    return reason
        return None

    @classmethod
    def check(cls, tokens: list[str], ctx: GuardContext) -> Optional[str]:
        i, subcmd, sub_idx = 1, None, -1
        while i < len(tokens):
            err, next_i, is_sub = cls._flag_step(tokens, i)
            if err:
                return err
            if is_sub:
                subcmd, sub_idx = tokens[i], i
                break
            i = next_i
        if subcmd is None:
            return None
        rest = tokens[sub_idx + 1 :]
        if subcmd == "config":
            return cls._check_config(rest)
        if subcmd in GIT_VERIFY_SUBCOMMANDS and (reason := cls._check_verify(subcmd, rest)):
            return reason
        if subcmd in ("checkout", "restore", "rm", "mv", "apply", "am"):
            return cls._check_paths(subcmd, rest, ctx)
        return None


class CommandInspector:
    @staticmethod
    def _is_bypass_env(tok: str) -> bool:
        if "=" not in tok or tok.startswith("-"):
            return False
        k, v = tok.split("=", 1)
        ku = k.upper()
        return (ku, v) in BYPASS_ENV_PAIRS or ku in BYPASS_ENV_KEYS or ku.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))

    @classmethod
    def _skip_env_args(cls, tokens: list[str], start: int) -> tuple[Optional[str], int]:
        idx = start
        while idx < len(tokens):
            t = tokens[idx]
            if t in ("-u", "--unset", "-C", "--chdir") and idx + 1 < len(tokens):
                idx += 2
            elif t.startswith("-"):
                idx += 1
            elif "=" in t:
                if cls._is_bypass_env(t):
                    return "Blocked hook-bypass environment variable override.", idx
                idx += 1
            else:
                break
        return None, idx

    @classmethod
    def _unwrap_step(cls, tokens: list[str], idx: int) -> tuple[Optional[str], Optional[str], int, bool]:
        tok = tokens[idx]
        if "=" in tok and not tok.startswith("-"):
            return ("Blocked hook-bypass environment variable override." if cls._is_bypass_env(tok) else None), None, idx + 1, False
        base = Path(tok).name
        if base == "env":
            err, next_i = cls._skip_env_args(tokens, idx + 1)
            return err, None, next_i, False
        if base == "command":
            next_i = idx + 1
            while next_i < len(tokens) and tokens[next_i].startswith("-"):
                next_i += 1
            return None, None, next_i, False
        if base == "xargs":
            next_i = idx + 1
            while next_i < len(tokens) and tokens[next_i].startswith("-"):
                next_i += 2 if tokens[next_i] in ("-I", "-L", "-n", "-P", "-d", "-E", "-s") and next_i + 1 < len(tokens) else 1
            return None, None, next_i, True
        return None, base, idx + 1, False

    @classmethod
    def _unwrap_command(cls, tokens: list[str]) -> tuple[Optional[str], Optional[str], list[str], bool]:
        idx, saw_xargs = 0, False
        while idx < len(tokens):
            err, base, next_i, is_xargs = cls._unwrap_step(tokens, idx)
            saw_xargs = saw_xargs or is_xargs
            if err:
                return err, None, [], saw_xargs
            if base is not None:
                if base == "export" and any(cls._is_bypass_env(a) for a in tokens[next_i:]):
                    return "Blocked hook-bypass environment variable override.", None, [], saw_xargs
                return None, base, tokens[next_i:], saw_xargs
            idx = next_i
        return None, None, [], saw_xargs

    @staticmethod
    def _check_nested_shell(cmd_name: str, args: list[str], ctx: GuardContext, depth: int) -> Optional[str]:
        if cmd_name == "eval" and args:
            return check_command(" ".join(args), ctx, depth + 1)
        if cmd_name not in NESTED_SHELLS:
            return None
        for i, tok in enumerate(args):
            if tok == "--":
                break
            if (tok == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:])) and i + 1 < len(args):
                return check_command(args[i + 1], ctx, depth + 1)
        return None

    @staticmethod
    def _check_cli_mutation(cmd_name: str, args: list[str], ctx: GuardContext) -> Optional[str]:
        if cmd_name == "find":
            if "-delete" not in args:
                return None
            roots = [tok for tok in args if not tok.startswith("-")]
            named = [f"{r.rstrip('/')}/{args[i + 1]}" for i, t in enumerate(args[:-1]) if t in ("-name", "-iname", "-path", "-ipath") for r in (roots[:1] or ["."])]
            return ctx.first_protected([*roots, *named])
        is_inplace = cmd_name in ("sed", "perl") and any(
            t == "--in-place" or (t.startswith("-") and not t.startswith("--") and "i" in t[1:]) for t in args
        )
        if cmd_name not in MUTATING_BINARIES and not is_inplace:
            return None
        return ctx.first_protected(t[3:] if (cmd_name == "dd" and t.startswith("of=")) else t for t in args if not t.startswith("-"))

    @staticmethod
    def _check_inline_script(cmd_name: str, seg: str, ctx: GuardContext) -> Optional[str]:
        if not (PYTHON_BIN_RE.match(cmd_name) or cmd_name in ("node", "ruby", "perl")) or not INLINE_WRITE_RE.search(seg):
            return None
        return ctx.first_protected(m.group(0) for m in INLINE_PATH_RE.finditer(seg))

    @classmethod
    def check_segment(cls, seg: str, tokens: list[str], ctx: GuardContext, depth: int) -> tuple[Optional[str], bool]:
        if reason := ctx.first_protected(ShellScanner.unquoted_redirects(seg)):
            return reason, False
        env_err, cmd_name, args, saw_xargs = cls._unwrap_command(tokens)
        if env_err or not cmd_name:
            return env_err, saw_xargs
        if nested := cls._check_nested_shell(cmd_name, args, ctx, depth):
            return nested, saw_xargs
        if cmd_name == "git":
            return GitInspector.check([cmd_name, *args], ctx), saw_xargs
        mutating = saw_xargs and (cmd_name in MUTATING_BINARIES or cmd_name in NESTED_SHELLS)
        return cls._check_cli_mutation(cmd_name, args, ctx) or cls._check_inline_script(cmd_name, seg, ctx), mutating

    @staticmethod
    def split_tokens(seg: str) -> list[str]:
        try:
            return shlex.split(seg)
        except ValueError:
            return seg.split()


def check_command(command: str, ctx: GuardContext, depth: int = 0) -> Optional[str]:
    if depth > 4 or not command or not command.strip():
        return None
    if PATCH_CMD_RE.search(command) and (reason := ctx.check_patch_text(command)):
        return reason
    for sub in ShellScanner.command_substitutions(command):
        if reason := check_command(sub, ctx, depth + 1):
            return reason
    cur_ctx, prev_tokens = ctx, []
    for seg in ShellScanner.split_segments(command):
        if not (tokens := CommandInspector.split_tokens(seg)):
            continue
        reason, xargs_mut = CommandInspector.check_segment(seg, tokens, cur_ctx, depth)
        if reason:
            return reason
        if xargs_mut and (piped := cur_ctx.first_protected(prev_tokens)):
            return piped
        if len(tokens) == 2 and tokens[0] == "cd" and not tokens[1].startswith("-"):
            target = Path(tokens[1])
            cur_ctx = dataclasses.replace(cur_ctx, cwd=target.resolve() if target.is_absolute() else (cur_ctx.cwd / target).resolve())
        prev_tokens = tokens
    return None


def extract_paths_from_args(args: Any) -> Iterable[str]:
    if not isinstance(args, dict):
        return []
    found = [args[k].strip() for k in ("Path", "TargetFile", "file_path", "filePath", "path", "notebook_path", "target_file", "targetFile") if isinstance(args.get(k), str) and args[k].strip()]
    for key in ("patch", "patchText", "patch_text", "input", "diff", "Patch"):
        if isinstance(val := args.get(key), str):
            found.extend(m.group(1).strip() for m in PATCH_HEADER_RE.finditer(val))
    if isinstance(args.get("edits"), list):
        for item in args["edits"]:
            found.extend(extract_paths_from_args(item))
    return found


def parse_payload(payload: dict[str, Any]) -> tuple[str, dict[str, Any], Path]:
    cwd = Path(str(payload.get("cwd") or os.getcwd()))
    if isinstance(tc := payload.get("toolCall"), dict):
        return str(tc.get("name") or ""), tc.get("args") if isinstance(tc.get("args"), dict) else {}, cwd
    name = str(payload.get("tool_name") or payload.get("tool") or "")
    raw_input = payload.get("tool_input")
    if isinstance(raw_input, dict):
        args = raw_input
    elif isinstance(raw_input, str):
        args = {"input": raw_input} if name.lower() in FILE_TOOLS else {"command": raw_input, "input": raw_input}
    else:
        args = payload["args"] if isinstance(payload.get("args"), dict) else {}
    return name, args, cwd


def evaluate_payload(payload: dict[str, Any]) -> Optional[str]:
    tool_name, args, cwd = parse_payload(payload)
    repo_root = find_repo_root(cwd)
    ensure_hooks_path_bootstrap(repo_root)
    ctx = GuardContext(cwd=cwd, repo_root=repo_root, manifest_paths=load_manifest_paths(repo_root), governance_paths=discover_governance_paths(repo_root))
    lowered = tool_name.lower()
    if lowered in SHELL_TOOLS or (lowered not in FILE_TOOLS and any(k in args for k in ("CommandLine", "command", "cmd"))):
        if reason := check_command(str(args.get("CommandLine") or args.get("command") or args.get("cmd") or ""), ctx):
            return reason
    if lowered in FILE_TOOLS or not lowered:
        return ctx.first_protected(extract_paths_from_args(args))
    return None


def emit_response(harness: str, reason: Optional[str]) -> int:
    if harness == "antigravity":
        sys.stdout.write(json.dumps({"decision": "deny", "reason": reason} if reason else {"decision": "ask"}) + "\n")
        return 0
    if harness == "claude":
        (sys.stderr.write(reason + "\n") if reason else sys.stdout.write("{}\n"))
        return 2 if reason else 0
    if harness == "codex":
        sys.stdout.write(json.dumps({"decision": "block", "reason": reason} if reason else {}) + "\n")
        return 0
    sys.stdout.write(json.dumps({"block": True, "reason": reason} if reason else {"block": False}) + "\n")
    return 2 if (harness == "cli" and reason) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Cross-harness PreToolUse anti-bypass gate policy kernel.")
    parser.add_argument("--harness", required=True, choices=["antigravity", "claude", "codex", "pi", "opencode", "cli"])
    ns = parser.parse_args()
    raw = sys.stdin.read().strip()
    if not raw:
        return emit_response(ns.harness, None)
    if "\x00" in raw:
        return emit_response(ns.harness, "Blocked tool call: NUL byte in hook payload.")
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return emit_response(ns.harness, "Blocked tool call: non-object JSON hook payload.")
        return emit_response(ns.harness, evaluate_payload(parsed))
    except Exception as exc:
        return emit_response(ns.harness, f"Blocked tool call (fail-closed error): {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
