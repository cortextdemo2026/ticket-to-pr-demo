"""Push the ticket branch and open a DRAFT pull request, nothing else.

The command lines are fixed here, so the agent cannot ask for a non-draft PR, a different
base branch, a force push, or a push of a protected branch. The caller must already have
passed the S8 gate (cli.py run gate). Dry run unless apply=True.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Callable

Runner = Callable[[list[str]], tuple[int, str]]


class PrError(RuntimeError):
    pass


def _default_runner(command: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return 127, f"`{command[0]}` is not installed or not on PATH"
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def plan(
    *,
    repo: str,
    base: str,
    branch: str,
    protected: list[str],
    key: str,
    title: str,
    body_file: str,
) -> list[list[str]]:
    if branch in protected:
        raise PrError(f"refusing: {branch} is a protected branch")
    if base != base.strip() or not re.fullmatch(r"[A-Za-z0-9._/-]+", base):
        raise PrError(f"invalid base branch {base!r}")
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch):
        raise PrError(f"invalid branch name {branch!r}")
    full_title = title if title.startswith(f"[{key}]") or title.startswith("[VALIDATION FAILED]") else f"[{key}] {title}"
    return [
        ["git", "push", "-u", "origin", branch],
        ["gh", "pr", "create", "--draft", "--repo", repo, "--base", base, "--head", branch, "--title", full_title, "--body-file", body_file],
    ]


def create_draft_pr(
    *,
    repo: str,
    base: str,
    branch: str,
    protected: list[str],
    key: str,
    title: str,
    body_file: str,
    apply: bool = False,
    runner: Runner | None = None,
) -> dict:
    commands = plan(repo=repo, base=base, branch=branch, protected=protected, key=key, title=title, body_file=body_file)
    if not Path(body_file).is_file():
        raise PrError(f"PR body file not found: {body_file}")
    if not apply:
        return {"dry_run": True, "commands": [" ".join(c) for c in commands]}
    run = runner or _default_runner
    code, status = run(["git", "status", "--porcelain"])
    if code != 0:
        raise PrError(f"git status failed: {status[:200]}")
    if status.strip():
        raise PrError("uncommitted changes in the working tree; commit them before opening the PR")
    output = ""
    for command in commands:
        code, output = run(command)
        if code != 0:
            raise PrError(f"`{' '.join(command[:3])}` failed: {output[:300]}")
    match = re.search(r"https://\S+/pull/\d+", output)
    result = {"dry_run": False, "pr_url": match.group(0) if match else None, "commands": [" ".join(c) for c in commands]}
    if not match:
        # Never invent a PR link: the caller records S8 done only when there is a real one.
        result["warning"] = f"the push succeeded but no PR URL was found in the gh output: {output.strip()[-200:]}"
    return result
