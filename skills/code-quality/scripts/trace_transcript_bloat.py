#!/usr/bin/env python3
"""Forensic analyzer for monolithic source file growth across git history and agent transcripts.

Pure Python 3 standard library CLI tool (zero third-party dependencies).
Traces git line-growth curves and conversation transcript tool calls back to upstream
plans, swarm briefs, and model edits to attribute append-only file bloat.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REFLECTION_RE = re.compile(
    r"(?:too large|too long|oversized|monolith|god[- ]?(?:file|module|struct|function)|"
    r"split\s+(?:this|the|into)\s+(?:file|module|submodule)|\d{4}\s+lines)",
    re.IGNORECASE,
)
EXT_MOD_RE = re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?mod\s+[A-Za-z0-9_]+\s*;")
SKIP_DIRS = {".git", "target", "build", ".build", "DerivedData", "node_modules", "__pycache__"}
SOURCE_EXTS = {".rs", ".swift", ".py", ".ts", ".tsx", ".js", ".go", ".java", ".kt", ".c", ".cc", ".cpp"}


@dataclasses.dataclass
class ScanState:
    targets: list[str]
    delta_threshold: int
    net_by_model_file: collections.Counter[tuple[str, str]] = dataclasses.field(default_factory=collections.Counter)
    large_edits: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    plans_naming_targets: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    swarm_locks: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    total_edits: int = 0


def default_transcripts_root() -> Path:
    for rel in (".gemini/antigravity/brain", ".gemini/antigravity-cli/brain"):
        candidate = Path.home() / rel
        if candidate.is_dir():
            return candidate
    return Path.home() / ".gemini" / "antigravity" / "brain"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Trace source file bloat across git history and conversation transcripts."
    )
    parser.add_argument("--repo", required=True, help="Path to the target git repository.")
    parser.add_argument("--transcripts-root", default=str(default_transcripts_root()), help="Transcript brain root.")
    parser.add_argument("--files", default="", help="Comma-separated basenames or relative paths to trace.")
    parser.add_argument("--line-threshold", type=int, default=800, help="Auto-detect non-test line threshold.")
    parser.add_argument("--delta-threshold", type=int, default=80, help="Min |net_delta| for inflection steps.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON instead of text.")
    return parser.parse_args()


def _skip_rust_cfg_test(lines: list[str], start: int) -> int:
    n = len(lines)
    j = start + 1
    while j < n and (not lines[j].strip() or lines[j].strip().startswith(("//", "#["))):
        j += 1
    if j < n and EXT_MOD_RE.match(lines[j].strip()):
        return j + 1
    k = j
    while k < n and "{" not in lines[k]:
        if lines[k].strip().endswith(";"):
            return k + 1
        k += 1
    if k >= n:
        return n
    depth = 0
    while k < n:
        depth += lines[k].count("{") - lines[k].count("}")
        if depth <= 0:
            return k + 1
        k += 1
    return n


def count_non_test_lines(path: Path) -> int:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0
    count, i, n = 0, 0, len(lines)
    while i < n:
        if path.suffix == ".rs" and lines[i].strip().startswith("#[cfg(test)]"):
            i = _skip_rust_cfg_test(lines, i)
            continue
        count += 1
        i += 1
    return count


def detect_target_files(repo: Path, files_arg: str, line_threshold: int) -> list[str]:
    if files_arg.strip():
        return [item.strip() for item in files_arg.split(",") if item.strip()]
    detected: list[tuple[int, str]] = []
    for root, dirs, filenames in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fname in filenames:
            if fname == "tests.rs":
                continue
            fpath = Path(root) / fname
            if fpath.suffix not in SOURCE_EXTS:
                continue
            rel = fpath.relative_to(repo).as_posix()
            if "/tests/" in f"/{rel}" or rel.startswith("tests/") or "Tests/" in rel:
                continue
            n_lines = count_non_test_lines(fpath)
            if n_lines >= line_threshold:
                detected.append((n_lines, rel))
    detected.sort(reverse=True)
    return [rel for _, rel in detected]


def matches_target(path_str: str, targets: list[str]) -> str | None:
    norm = path_str.replace("\\", "/")
    for target in targets:
        t_norm = target.replace("\\", "/")
        if norm.endswith(f"/{t_norm}") or norm == t_norm or Path(norm).name == Path(t_norm).name:
            return target
    return None


def collect_git_growth(repo: Path, targets: list[str]) -> list[dict[str, Any]]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", "--reverse", "--numstat", "--format=COMMIT|%H|%aI|%s"],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        return []
    commits: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for raw in proc.stdout.splitlines():
        if raw.startswith("COMMIT|"):
            parts = raw.split("|", 3)
            cur = {"sha": parts[1][:8], "date": parts[2], "subject": parts[3], "files": []}
            continue
        if not raw.strip() or cur is None:
            continue
        cols = raw.split("\t")
        if len(cols) != 3 or cols[0] == "-" or cols[1] == "-":
            continue
        matched = matches_target(cols[2], targets)
        if matched:
            added, deleted = int(cols[0]), int(cols[1])
            commits.append({
                "sha": cur["sha"], "date": cur["date"], "subject": cur["subject"],
                "target": matched, "path": cols[2], "added": added, "deleted": deleted, "net": added - deleted,
            })
    return commits


def compute_edit_delta(tool_name: str, args: dict[str, Any]) -> int:
    if tool_name in ("write_file", "write_to_file"):
        return len((args.get("Content") or args.get("CodeContent") or "").splitlines())
    if tool_name == "edit_file":
        edits = args.get("Edits")
        if isinstance(edits, list):
            return sum(
                len((e.get("Replacement") or "").splitlines()) - len((e.get("Target") or "").splitlines())
                for e in edits if isinstance(e, dict)
            )
        return len((args.get("Replacement") or "").splitlines()) - len((args.get("Target") or "").splitlines())
    if tool_name == "replace_file_content":
        return len((args.get("ReplacementContent") or "").splitlines()) - len((args.get("TargetContent") or "").splitlines())
    if tool_name == "multi_replace_file_content":
        chunks = args.get("ReplacementChunks") or []
        return sum(
            len((c.get("ReplacementContent") or "").splitlines()) - len((c.get("TargetContent") or "").splitlines())
            for c in chunks if isinstance(c, dict)
        )
    return 0


def _decode_tool_args(tc: dict[str, Any]) -> dict[str, Any]:
    args = tc.get("args") or tc.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return {}
    return args if isinstance(args, dict) else {}


def _record_tool_call(tc: dict[str, Any], obj: dict[str, Any], conv_id: str, model: str, state: ScanState) -> None:
    tname = str(tc.get("name") or tc.get("tool_name") or "")
    args = _decode_tool_args(tc)
    if not args:
        return
    if tname == "exit_plan_mode":
        hit = [t for t in state.targets if t in str(args.get("plan") or "")]
        if hit:
            state.plans_naming_targets.append({
                "created_at": obj.get("created_at", ""), "conversation_id": conv_id,
                "step_index": obj.get("step_index"), "model": model, "targets": hit,
                "reflected_on_size": bool(REFLECTION_RE.search(str(obj.get("thinking") or ""))),
            })
        return
    if tname == "swarm" and args.get("action") == "add":
        brief = str(args.get("brief") or "")
        hit = [t for t in state.targets if t in brief]
        if hit:
            state.swarm_locks.append({
                "created_at": obj.get("created_at", ""), "conversation_id": conv_id,
                "step_index": obj.get("step_index"), "coordinator_model": model,
                "worker": args.get("name"), "targets": hit,
                "single_file_lock": "own ONLY" in brief or "Do NOT edit any other file" in brief,
            })
        return
    if tname in ("write_file", "edit_file", "replace_file_content", "multi_replace_file_content"):
        raw_path = str(args.get("Path") or args.get("TargetFile") or args.get("path") or "")
        matched = matches_target(raw_path, state.targets)
        if not matched:
            return
        delta = compute_edit_delta(tname, args)
        state.total_edits += 1
        state.net_by_model_file[(model, matched)] += delta
        if abs(delta) >= state.delta_threshold:
            state.large_edits.append({
                "created_at": obj.get("created_at", ""), "conversation_id": conv_id,
                "step_index": obj.get("step_index"), "model": model,
                "tool": tname, "target": matched, "net_delta": delta,
            })


def _load_full_entry(fpath: Path, cache: dict[str, list[str]], idx: int) -> dict[str, Any] | None:
    if "lines" not in cache:
        try:
            cache["lines"] = fpath.read_text(encoding="utf-8", errors="replace").splitlines() if fpath.is_file() else []
        except OSError:
            cache["lines"] = []
    if idx < len(cache["lines"]):
        try:
            return json.loads(cache["lines"][idx])
        except json.JSONDecodeError:
            return None
    return None


def _scan_conversation(entry: Path, tlines: list[str], fpath: Path, state: ScanState) -> None:
    cache: dict[str, list[str]] = {}
    for idx, line in enumerate(tlines):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        tcalls = obj.get("tool_calls") or []
        if not tcalls:
            continue
        if obj.get("truncated_fields"):
            hydrated = _load_full_entry(fpath, cache, idx)
            if hydrated:
                obj = hydrated
                tcalls = obj.get("tool_calls") or []
        model = str(obj.get("model") or "unknown")
        for tc in tcalls:
            _record_tool_call(tc, obj, entry.name, model, state)


def scan_transcripts(repo: Path, transcripts_root: Path, targets: list[str], delta_threshold: int) -> dict[str, Any]:
    state = ScanState(targets=targets, delta_threshold=delta_threshold)
    repo_marker, repo_abs = repo.name, str(repo.resolve())
    matched_conversations, total_conversations = 0, 0
    if transcripts_root.is_dir():
        for entry in sorted(transcripts_root.iterdir()):
            tpath = entry / ".system_generated" / "logs" / "transcript.jsonl"
            if not (entry.is_dir() and tpath.is_file()):
                continue
            total_conversations += 1
            try:
                tlines = tpath.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            joined = "\n".join(tlines)
            if repo_abs not in joined and f"/{repo_marker}/" not in joined:
                continue
            matched_conversations += 1
            _scan_conversation(entry, tlines, entry / ".system_generated" / "logs" / "transcript_full.jsonl", state)
    state.large_edits.sort(key=lambda item: (item["created_at"], item["step_index"] or 0))
    state.plans_naming_targets.sort(key=lambda item: (item["created_at"], item["step_index"] or 0))
    state.swarm_locks.sort(key=lambda item: (item["created_at"], item["step_index"] or 0))
    return {
        "total_conversations": total_conversations,
        "matched_conversations": matched_conversations,
        "total_edits": state.total_edits,
        "net_delta_by_model_and_file": {f"{m} :: {f}": d for (m, f), d in sorted(state.net_by_model_file.items())},
        "large_edits": state.large_edits,
        "plans_naming_targets": state.plans_naming_targets,
        "plans_with_size_reflection": sum(1 for p in state.plans_naming_targets if p["reflected_on_size"]),
        "swarm_briefs_naming_targets": state.swarm_locks,
    }


def main() -> int:
    args = parse_args()
    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"error: repository path not found: {repo}", file=sys.stderr)
        return 2
    targets = detect_target_files(repo, args.files, args.line_threshold)
    if not targets:
        print("No target files matched or exceeded --line-threshold.")
        return 0
    git_growth = collect_git_growth(repo, targets)
    transcript_report = scan_transcripts(repo, Path(args.transcripts_root).expanduser(), targets, args.delta_threshold)
    payload = {"repo": str(repo), "targets": targets, "git_growth": git_growth, "transcript_attribution": transcript_report}
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    print(f"Repository: {repo}\nTargets: {', '.join(targets)}\n\n=== Git Growth Commits ({len(git_growth)}) ===")
    for item in git_growth:
        print(f"  {item['date']} | {item['sha']} | {item['target']} (+{item['added']} / -{item['deleted']}, net {item['net']:+d}) | {item['subject']}")
    ta = transcript_report
    print(f"\n=== Transcript Attribution ({ta['matched_conversations']}/{ta['total_conversations']} conversations matched) ===")
    print(f"Total target edits: {ta['total_edits']}\nNet line delta by model and target:")
    for key, delta in ta["net_delta_by_model_and_file"].items():
        print(f"  {key}: {delta:+d}")
    print(f"Plans naming targets: {len(ta['plans_naming_targets'])} (with size reflection: {ta['plans_with_size_reflection']})")
    print(f"Swarm briefs naming targets: {len(ta['swarm_briefs_naming_targets'])}")
    print(f"Large edit inflection steps (|net_delta| >= {args.delta_threshold}): {len(ta['large_edits'])}")
    for ev in ta["large_edits"]:
        print(f"  {ev['created_at']} | {ev['conversation_id'][:8]} step={ev['step_index']} | {ev['model']} | {ev['tool']} {ev['target']} ({ev['net_delta']:+d})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
