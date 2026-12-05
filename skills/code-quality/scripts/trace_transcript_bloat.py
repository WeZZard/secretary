#!/usr/bin/env python3
"""Forensic analyzer for monolithic source file growth across git history and agent transcripts.

Pure Python 3 standard library CLI tool (zero third-party dependencies).
Traces git line-growth curves and conversation transcript tool calls back to upstream
plans, swarm briefs, and model edits to attribute append-only file bloat.
"""

from __future__ import annotations

import argparse
import collections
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


def parse_args() -> argparse.Namespace:
    default_transcripts = Path.home() / ".gemini" / "antigravity" / "brain"
    parser = argparse.ArgumentParser(
        description="Trace source file bloat across git history and conversation transcripts."
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="Path to the target git repository.",
    )
    parser.add_argument(
        "--transcripts-root",
        default=str(default_transcripts),
        help="Root directory containing conversation subdirectories with .system_generated/logs/transcript.jsonl.",
    )
    parser.add_argument(
        "--files",
        default="",
        help="Comma-separated basenames or relative paths to trace. If omitted, auto-detects source files above --line-threshold.",
    )
    parser.add_argument(
        "--line-threshold",
        type=int,
        default=800,
        help="Auto-detection non-test line threshold when --files is omitted (default: 800).",
    )
    parser.add_argument(
        "--delta-threshold",
        type=int,
        default=80,
        help="Minimum absolute net line delta per edit to list as a large inflection step (default: 80).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON instead of human-readable text.",
    )
    return parser.parse_args()


def count_non_test_lines(path: Path) -> int:
    count = 0
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if path.suffix == ".rs" and line.strip().startswith("#[cfg(test)]"):
                    break
                count += 1
    except OSError:
        return 0
    return count


def detect_target_files(repo: Path, files_arg: str, line_threshold: int) -> list[str]:
    if files_arg.strip():
        return [item.strip() for item in files_arg.split(",") if item.strip()]
    detected: list[tuple[int, str]] = []
    exts = {".rs", ".swift", ".py", ".ts", ".tsx", ".js", ".go", ".java", ".kt", ".c", ".cc", ".cpp"}
    for root, dirs, filenames in os.walk(repo):
        dirs[:] = [
            d
            for d in dirs
            if d not in {".git", "target", "build", ".build", "DerivedData", "node_modules", "__pycache__"}
        ]
        for fname in filenames:
            fpath = Path(root) / fname
            if fpath.suffix not in exts:
                continue
            rel = str(fpath.relative_to(repo))
            if "/tests/" in f"/{rel}/" or rel.startswith("tests/"):
                continue
            nlines = count_non_test_lines(fpath)
            if nlines >= line_threshold:
                detected.append((nlines, rel))
    detected.sort(reverse=True)
    return [rel for _, rel in detected[:15]]


def matches_target(candidate: str, targets: list[str]) -> str | None:
    norm = candidate.replace("\\", "/")
    base = os.path.basename(norm)
    for t in targets:
        tnorm = t.replace("\\", "/")
        if "/" in tnorm:
            if norm.endswith(tnorm):
                return tnorm
        elif base == tnorm:
            return tnorm
    return None


def collect_git_growth(repo: Path, targets: list[str]) -> list[dict[str, Any]]:
    cmd = ["git", "-C", str(repo), "log", "--reverse", "--format=COMMIT\t%h\t%ai\t%s", "--numstat"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return []
    events: list[dict[str, Any]] = []
    current: dict[str, str] | None = None
    for raw in proc.stdout.splitlines():
        if raw.startswith("COMMIT\t"):
            parts = raw.split("\t", 3)
            if len(parts) == 4:
                current = {"sha": parts[1], "date": parts[2], "subject": parts[3]}
        elif current and "\t" in raw:
            cols = raw.split("\t")
            if len(cols) == 3 and cols[0].isdigit() and cols[1].isdigit():
                matched = matches_target(cols[2], targets)
                if matched:
                    events.append(
                        {
                            "sha": current["sha"],
                            "date": current["date"],
                            "subject": current["subject"],
                            "file": cols[2],
                            "target": matched,
                            "added": int(cols[0]),
                            "deleted": int(cols[1]),
                            "net": int(cols[0]) - int(cols[1]),
                        }
                    )
    return events


def compute_edit_delta(tool_name: str, args: dict[str, Any]) -> int:
    if tool_name == "write_file":
        return len((args.get("Content") or "").splitlines())
    if tool_name == "edit_file":
        edits = args.get("Edits")
        if isinstance(edits, list) and edits:
            return sum(
                len((ed.get("Replacement") or "").splitlines())
                - len((ed.get("Target") or "").splitlines())
                for ed in edits
                if isinstance(ed, dict)
            )
        return len((args.get("Replacement") or "").splitlines()) - len(
            (args.get("Target") or "").splitlines()
        )
    if "ReplacementContent" in args:
        return len((args.get("ReplacementContent") or "").splitlines()) - len(
            (args.get("TargetContent") or "").splitlines()
        )
    chunks = args.get("ReplacementChunks")
    if isinstance(chunks, list):
        return sum(
            len((ch.get("ReplacementContent") or "").splitlines())
            - len((ch.get("TargetContent") or "").splitlines())
            for ch in chunks
            if isinstance(ch, dict)
        )
    return 0


def scan_transcripts(
    repo: Path,
    transcripts_root: Path,
    targets: list[str],
    delta_threshold: int,
) -> dict[str, Any]:
    repo_marker = repo.name
    repo_abs = str(repo.resolve())
    net_by_model_file: collections.Counter[tuple[str, str]] = collections.Counter()
    large_edits: list[dict[str, Any]] = []
    plans_naming_targets: list[dict[str, Any]] = []
    swarm_locks: list[dict[str, Any]] = []
    matched_conversations = 0
    total_conversations = 0
    total_edits = 0

    if not transcripts_root.is_dir():
        return {
            "total_conversations": 0,
            "matched_conversations": 0,
            "total_edits": 0,
            "net_delta_by_model_and_file": {},
            "large_edits": [],
            "plans_naming_targets": [],
            "plans_with_size_reflection": 0,
            "swarm_briefs_naming_targets": [],
        }

    for entry in sorted(transcripts_root.iterdir()):
        if not entry.is_dir():
            continue
        tpath = entry / ".system_generated" / "logs" / "transcript.jsonl"
        fpath = entry / ".system_generated" / "logs" / "transcript_full.jsonl"
        if not tpath.is_file():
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

        full_lines: list[str] | None = None

        def load_full_line(idx: int) -> dict[str, Any] | None:
            nonlocal full_lines
            if full_lines is None and fpath.is_file():
                try:
                    full_lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    full_lines = []
            if full_lines and idx < len(full_lines):
                try:
                    return json.loads(full_lines[idx])
                except json.JSONDecodeError:
                    return None
            return None

        for idx, line in enumerate(tlines):
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            tcalls = obj.get("tool_calls") or []
            if not tcalls:
                continue
            if obj.get("truncated_fields"):
                hydrated = load_full_line(idx)
                if hydrated:
                    obj = hydrated
                    tcalls = obj.get("tool_calls") or []
            model = str(obj.get("model") or "unknown")
            for tc in tcalls:
                tname = str(tc.get("name") or tc.get("tool_name") or "")
                args = tc.get("args") or tc.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                if not isinstance(args, dict):
                    continue
                if tname == "exit_plan_mode":
                    plan_txt = str(args.get("plan") or "")
                    hit_targets = [t for t in targets if t in plan_txt]
                    if hit_targets:
                        thought = str(obj.get("thinking") or "")
                        reflected = bool(REFLECTION_RE.search(thought))
                        plans_naming_targets.append(
                            {
                                "created_at": obj.get("created_at", ""),
                                "conversation_id": entry.name,
                                "step_index": obj.get("step_index"),
                                "model": model,
                                "targets": hit_targets,
                                "reflected_on_size": reflected,
                            }
                        )
                elif tname == "swarm" and args.get("action") == "add":
                    brief = str(args.get("brief") or "")
                    hit_targets = [t for t in targets if t in brief]
                    if hit_targets:
                        swarm_locks.append(
                            {
                                "created_at": obj.get("created_at", ""),
                                "conversation_id": entry.name,
                                "step_index": obj.get("step_index"),
                                "coordinator_model": model,
                                "worker": args.get("name"),
                                "targets": hit_targets,
                                "single_file_lock": "own ONLY" in brief or "Do NOT edit any other file" in brief,
                            }
                        )
                elif tname in (
                    "write_file",
                    "edit_file",
                    "replace_file_content",
                    "multi_replace_file_content",
                ):
                    raw_path = str(args.get("Path") or args.get("TargetFile") or args.get("path") or "")
                    matched = matches_target(raw_path, targets)
                    if matched:
                        delta = compute_edit_delta(tname, args)
                        total_edits += 1
                        net_by_model_file[(model, matched)] += delta
                        if abs(delta) >= delta_threshold:
                            large_edits.append(
                                {
                                    "created_at": obj.get("created_at", ""),
                                    "conversation_id": entry.name,
                                    "step_index": obj.get("step_index"),
                                    "model": model,
                                    "tool": tname,
                                    "target": matched,
                                    "net_delta": delta,
                                }
                            )

    large_edits.sort(key=lambda item: (item["created_at"], item["step_index"] or 0))
    plans_naming_targets.sort(key=lambda item: (item["created_at"], item["step_index"] or 0))
    swarm_locks.sort(key=lambda item: (item["created_at"], item["step_index"] or 0))
    return {
        "total_conversations": total_conversations,
        "matched_conversations": matched_conversations,
        "total_edits": total_edits,
        "net_delta_by_model_and_file": {
            f"{m} :: {f}": d for (m, f), d in sorted(net_by_model_file.items())
        },
        "large_edits": large_edits,
        "plans_naming_targets": plans_naming_targets,
        "plans_with_size_reflection": sum(
            1 for p in plans_naming_targets if p["reflected_on_size"]
        ),
        "swarm_briefs_naming_targets": swarm_locks,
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
    transcript_report = scan_transcripts(
        repo,
        Path(args.transcripts_root).expanduser(),
        targets,
        args.delta_threshold,
    )
    payload = {
        "repo": str(repo),
        "targets": targets,
        "git_growth": git_growth,
        "transcript_attribution": transcript_report,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print(f"Repository: {repo}")
    print(f"Targets: {', '.join(targets)}")
    print(f"\n=== Git Growth Commits ({len(git_growth)}) ===")
    for item in git_growth:
        print(
            f"  {item['date']} | {item['sha']} | {item['target']} "
            f"(+{item['added']} / -{item['deleted']}, net {item['net']:+d}) | {item['subject']}"
        )

    ta = transcript_report
    print(
        f"\n=== Transcript Attribution ({ta['matched_conversations']}/{ta['total_conversations']} conversations matched) ==="
    )
    print(f"Total target edits: {ta['total_edits']}")
    print("Net line delta by model and target:")
    for key, delta in ta["net_delta_by_model_and_file"].items():
        print(f"  {key}: {delta:+d}")
    print(
        f"Plans naming targets: {len(ta['plans_naming_targets'])} "
        f"(plans with size/split reflection in thinking: {ta['plans_with_size_reflection']})"
    )
    print(f"Swarm briefs naming targets: {len(ta['swarm_briefs_naming_targets'])}")
    print(f"Large edit inflection steps (|net_delta| >= {args.delta_threshold}): {len(ta['large_edits'])}")
    for ev in ta["large_edits"]:
        print(
            f"  {ev['created_at']} | {ev['conversation_id'][:8]} step={ev['step_index']} "
            f"| {ev['model']} | {ev['tool']} {ev['target']} ({ev['net_delta']:+d})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
