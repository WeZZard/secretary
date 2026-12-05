#!/usr/bin/env python3
"""Non-invasive cross-harness skill symlink synchronizer and verifier.

Manages uniform per-skill symlinks from ~/.agents/skills/* into Antigravity,
Claude Code, Pi, OpenCode, and Codex (automatically converting monolithic
whole-directory symlinks and stale copied skill directories into managed
per-skill symlinks). Strictly never reads, writes, or touches ~/CLAUDE.md,
~/AGENTS.md, or global Harness hook/settings files.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple


def discover_skills(skills_root: Path, only: Optional[Set[str]] = None) -> List[Path]:
    if not skills_root.is_dir():
        return []
    found: List[Path] = []
    for entry in sorted(skills_root.iterdir()):
        if entry.name.startswith("."):
            continue
        if only is not None and entry.name not in only:
            continue
        if entry.is_dir() and (entry / "SKILL.md").is_file():
            found.append(entry)
    return found


def harness_skill_roots(home: Path) -> Dict[str, Path]:
    return {
        "antigravity": home / ".gemini" / "config" / "skills",
        "claude": home / ".claude" / "skills",
        "pi": home / ".pi" / "agent" / "skills",
        "opencode": home / ".config" / "opencode" / "skills",
        "codex": home / ".codex" / "skills",
    }


def _reconcile_skill_link(
    harness: str, target_root: Path, skill_dir: Path, check_only: bool, allow_copied: bool
) -> Tuple[Optional[str], Optional[str]]:
    target_link = target_root / skill_dir.name
    expected = skill_dir.resolve()
    if target_link.exists() or target_link.is_symlink():
        if target_link.is_symlink() and target_link.resolve() == expected and (target_link / "SKILL.md").is_file():
            return None, None
        if target_link.is_symlink():
            if check_only:
                return None, f"{harness}: stale symlink {target_link} -> {os.readlink(target_link)}"
            target_link.unlink()
        elif (target_link / "SKILL.md").is_file():
            if allow_copied:
                return f"{harness}: kept existing copied skill directory {target_link}", None
            if check_only:
                return None, f"{harness}: non-symlink copied skill directory {target_link} must be normalized to symlink"
            shutil.rmtree(target_link)
            rel_target = os.path.relpath(expected, target_root.resolve())
            target_link.symlink_to(rel_target)
            return f"{harness}: normalized copied skill directory {target_link} -> {rel_target}", None
        else:
            return None, f"{harness}: non-skill path blocks {target_link}"

    if check_only:
        return None, f"{harness}: missing skill link {target_link} -> {expected}"
    rel_target = os.path.relpath(expected, target_root.resolve())
    target_link.symlink_to(rel_target)
    return f"{harness}: linked {skill_dir.name} -> {rel_target}", None


def sync_or_check(
    skills_root: Path, home: Path, check_only: bool, only: Optional[Set[str]] = None, allow_copied: bool = False
) -> Tuple[List[str], List[str]]:
    skills = discover_skills(skills_root, only=only)
    if not skills:
        return [], [f"No matching skills with SKILL.md found under {skills_root}"]
    actions: List[str] = []
    errors: List[str] = []
    for harness, target_root in harness_skill_roots(home).items():
        if target_root.is_symlink():
            if check_only:
                errors.append(f"{harness}: whole-directory symlink {target_root} must be normalized to per-skill symlinks")
                continue
            target_root.unlink()
            target_root.mkdir(parents=True, exist_ok=True)
            actions.append(f"{harness}: converted whole-directory symlink {target_root} to managed per-skill directory")
        elif not check_only:
            target_root.mkdir(parents=True, exist_ok=True)
        elif not target_root.is_dir():
            errors.append(f"{harness}: missing skills directory {target_root}")
            continue
        for skill_dir in skills:
            act, err = _reconcile_skill_link(harness, target_root, skill_dir, check_only, allow_copied)
            if act:
                actions.append(act)
            if err:
                errors.append(err)
    return actions, errors


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sync or check uniform per-skill symlinks across Antigravity, Claude Code, Pi, OpenCode, and Codex."
    )
    parser.add_argument("--home", default=str(Path.home()), help="Operator home directory (default: ~).")
    parser.add_argument("--skills-root", default=None, help="Canonical skills root (default: <home>/.agents/skills).")
    parser.add_argument("--only", default="", help="Optional comma-separated skill names to selectively mount.")
    parser.add_argument("--allow-copied", action="store_true", help="Permit non-symlink copied skill directories.")
    parser.add_argument("--check", action="store_true", help="Read-only check; exit non-zero on drift.")
    ns = parser.parse_args()

    home = Path(ns.home).expanduser().resolve()
    skills_root = Path(ns.skills_root).expanduser().resolve() if ns.skills_root else (home / ".agents" / "skills")
    only = {s.strip() for s in ns.only.split(",") if s.strip()} or None

    actions, errors = sync_or_check(skills_root, home, check_only=ns.check, only=only, allow_copied=ns.allow_copied)
    for msg in actions:
        print(f"OK: {msg}")
    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1
    mode = "check" if ns.check else "sync"
    print(f"PASS: cross-harness skill {mode} succeeded across 5 harnesses ({skills_root})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
