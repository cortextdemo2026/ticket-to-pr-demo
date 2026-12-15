"""Per-ticket run state and the gates between steps.

The agent does the thinking and the editing. This module is what makes the process
enforceable when the agent runtime has no hooks (Cortex Code): a step cannot start until
the evidence for the earlier steps is recorded, and the push and PR step has a gate that
re-checks the facts (branch, docs, repo checks, review file, statement log) at that moment.

State lives in <repo>/.automation/runs/<KEY>/ (git-ignored):
  state.json        step status, summaries, artifacts
  statements.jsonl  every Snowflake statement run through the guarded runner
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

STEPS = ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"]
STEP_NAMES = {
    "S1": "Intake and duplicate check",
    "S2": "Readiness gate",
    "S3": "Impact analysis",
    "S4": "Implement and repo checks",
    "S5": "Validate in the sandbox",
    "S6": "Documents",
    "S7": "Self review",
    "S8": "Commit, push, draft PR",
    "S9": "Report",
}
STATUSES = {"pending", "done", "skipped", "failed", "stopped"}
BLOCKING = {"failed", "stopped"}
# Steps that must be "done" before this step may start.
NEEDS = {"S2": "S1", "S3": "S2", "S4": "S3", "S5": "S4", "S6": "S5", "S7": "S6", "S8": "S7"}


class RunError(RuntimeError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


KEY_RE = re.compile(r"[A-Z][A-Z0-9_]*-\d+")


def run_dir(repo_root: Path, key: str) -> Path:
    # The key becomes a folder name, so anything but a JIRA key (for example "../x") is refused.
    if not KEY_RE.fullmatch(key or ""):
        raise RunError(f"invalid ticket key {key!r}: expected something like DEMO-123")
    return Path(repo_root) / ".automation" / "runs" / key


def state_path(repo_root: Path, key: str) -> Path:
    return run_dir(repo_root, key) / "state.json"


def statements_path(repo_root: Path, key: str) -> Path:
    return run_dir(repo_root, key) / "statements.jsonl"


def load(repo_root: Path, key: str) -> dict:
    path = state_path(repo_root, key)
    if not path.is_file():
        raise RunError(f"no run for {key}: run `cli.py run init --key {key}` first")
    return json.loads(path.read_text(encoding="utf-8"))


def save(repo_root: Path, state: dict) -> None:
    path = state_path(repo_root, state["key"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def init(repo_root: Path, key: str, title: str, *, test_override: bool = False, run_id: str | None = None, force: bool = False,
         read_only: bool = False) -> dict:
    if state_path(repo_root, key).is_file() and not force:
        raise RunError(f"a run for {key} already exists; use --force to start over")
    state = {
        "key": key,
        "run_id": run_id or f"r-{uuid.uuid4().hex[:8]}",
        "title": title,
        "started": now_iso(),
        "test_override": test_override,
        "read_only": read_only,  # root-cause analysis: queries and metadata only, nothing may change
        "mode_history": [],
        "classification": None,
        "branch": None,
        "validation_tier": None,
        "pr_url": None,
        "assumptions": [],
        "scope": [],  # pipeline tables the changed code names; the only protected objects this run may read
        "steps": {s: {"status": "pending", "summary": "", "at": None, "artifacts": {}} for s in STEPS},
    }
    save(repo_root, state)
    return state


def set_mode(repo_root: Path, key: str, mode: str, reason: str) -> dict:
    """Switch between read-only (root-cause analysis) and sandbox-write (build and validate the fix).
    The switch is recorded with its reason, so the history shows when and why writes became possible."""
    if mode not in ("read-only", "sandbox-write"):
        raise RunError("mode must be read-only or sandbox-write")
    if not (reason or "").strip():
        raise RunError("give --reason: the switch is recorded in the run state")
    state = load(repo_root, key)
    target = mode == "read-only"
    if bool(state.get("read_only")) == target:
        raise RunError(f"the run is already {mode}")
    if not target and state["steps"]["S2"]["status"] != "done":
        raise RunError("S2 (readiness gate) must be done before writes are allowed")
    state["read_only"] = target
    state.setdefault("mode_history", []).append({"at": now_iso(), "to": mode, "reason": reason.strip()[:200]})
    save(repo_root, state)
    return state


def add_scope(repo_root: Path, key: str, objects: list[str], *, replace: bool = False) -> dict:
    """Record the pipeline (protected) tables this ticket's code reads. Entries look like RETAIL_DEMO_DB.STAGING.T1."""
    from .scope_guard import normalize_scope_entry

    state = load(repo_root, key)
    try:
        entries = [normalize_scope_entry(o) for o in objects]
    except ValueError as error:
        raise RunError(str(error)) from error
    existing = [] if replace else list(state.get("scope", []))
    state["scope"] = sorted(set(existing) | set(entries))
    save(repo_root, state)
    return state


def record(repo_root: Path, key: str, step: str, status: str, summary: str = "", artifacts: dict | None = None) -> dict:
    if step not in STEPS:
        raise RunError(f"unknown step {step}")
    if status not in STATUSES:
        raise RunError(f"unknown status {status}")
    state = load(repo_root, key)
    artifacts = dict(artifacts or {})
    if status == "done":
        unmet = prior_problems(state, step)
        if unmet:
            raise RunError(f"cannot finish {step}: " + "; ".join(unmet))
    state["steps"][step] = {
        "status": status,
        "summary": summary.strip().replace("\n", " ")[:300],
        "at": now_iso(),
        "artifacts": {**state["steps"][step].get("artifacts", {}), **artifacts},
    }
    # Facts that later gates read.
    for name in ("classification", "branch", "validation_tier", "pr_url"):
        if name in artifacts:
            state[name] = artifacts[name]
    if "assumption" in artifacts:
        state["assumptions"].append(artifacts["assumption"])
    save(repo_root, state)
    return state


def prior_problems(state: dict, step: str) -> list[str]:
    """Reasons the step cannot start, from recorded evidence only."""
    problems: list[str] = []
    for s in STEPS[: STEPS.index(step)]:
        info = state["steps"][s]
        if info["status"] in BLOCKING:
            problems.append(f"{s} {STEP_NAMES[s]} is {info['status']}: {info['summary'] or 'no reason recorded'}")
    needed = NEEDS.get(step)
    if needed:
        info = state["steps"][needed]
        skipped_ok = needed == "S5" and info["status"] == "skipped" and state.get("validation_tier") == 3
        if info["status"] != "done" and not skipped_ok:
            problems.append(f"{needed} {STEP_NAMES[needed]} is not done (status {info['status']})")
    if step == "S2":
        action = state["steps"]["S1"]["artifacts"].get("action")
        if state["steps"]["S1"]["status"] == "done" and action != "proceed" and not state.get("test_override"):
            problems.append(f"S1 action is {action!r}, not 'proceed' (test override is off)")
    return problems


def gate(state: dict, step: str, facts: dict | None = None, cfg: dict | None = None) -> list[str]:
    """Everything that stops this step from starting now. Empty list means go.

    facts (collected by the CLI at the moment of the call):
      branch, protected_branches, branch_prefix, checks_blocking (list), docs_findings (list),
      review_doc_exists (bool), statements_logged (int), statements_blocked (int)
    """
    problems = prior_problems(state, step)
    facts = facts or {}
    if step in ("S5", "S6", "S7", "S8") and facts.get("checks_blocking"):
        problems.append(f"{len(facts['checks_blocking'])} blocking repo-check finding(s); run cli.py checks and fix")
    if step in ("S7", "S8") and facts.get("docs_findings"):
        problems.append(f"{len(facts['docs_findings'])} document finding(s); run cli.py docs and fix")
    if step == "S8":
        branch = facts.get("branch") or ""
        if not branch:
            problems.append("cannot determine the current branch")
        elif branch in (facts.get("protected_branches") or []):
            problems.append(f"current branch {branch} is protected")
        else:
            prefix = (facts.get("branch_prefix") or "").strip("/")
            pattern = rf"^{re.escape(prefix)}/{re.escape(state['key'])}[-_]" if prefix else rf"^{re.escape(state['key'])}[-_]"
            if not re.match(pattern, branch):
                problems.append(f"branch {branch!r} does not start with {prefix}/{state['key']}-")
        if not facts.get("review_doc_exists"):
            problems.append(f"docs/tickets/{state['key']}/{state['key']}_CODE_REVIEW.md is missing")
        tier = state.get("validation_tier")
        if tier not in (1, 2, 3):
            problems.append("validation tier is not recorded (1, 2 or 3)")
        if tier in (1, 2) and not facts.get("statements_logged"):
            problems.append(f"validation tier {tier} claimed but no statements were logged by the guarded runner")
        if tier == 3 and state["steps"]["S5"]["status"] == "skipped" and not state["steps"]["S5"]["summary"]:
            problems.append("validation tier 3 needs a stated reason in the S5 summary")
        if state.get("test_override") and not (cfg or {}).get("allow_test_override_pr", False):
            problems.append("this run uses the test override; a PR is not allowed (set run.allow_test_override_pr to permit it)")
    return problems


def overall_state(state: dict) -> str:
    """claimed | done | stopped, in the vocabulary of the JIRA claim markers."""
    steps = state["steps"]
    if any(s["status"] in BLOCKING for s in steps.values()):
        return "stopped"
    if steps["S8"]["status"] == "done":
        return "done"
    return "claimed"


def _cell(text: str, limit: int = 140) -> str:
    return re.sub(r"[|\n\r]+", " ", text).strip()[:limit]


def render_activity(state: dict) -> str:
    """JIRA wiki-markup activity comment, rewritten in place as the run progresses."""
    overall = overall_state(state)
    lines = [
        f"[agent-run:{state['run_id']}:{overall}]",
        "h3. Automation activity",
        f"*Run:* {state['run_id']} | *Started:* {state['started']} | *State:* {overall}",
    ]
    if state.get("branch"):
        lines.append(f"*Branch:* {{{{{state['branch']}}}}}")
    if state.get("classification"):
        lines.append(f"*Type:* {state['classification']}")
    if state.get("validation_tier"):
        lines.append(f"*Validation tier:* {state['validation_tier']} (1 = sandbox copy, 2 = plus read-only comparison with the pipeline layers, 3 = not run)")
    if state.get("pr_url"):
        lines.append(f"*Draft PR:* {state['pr_url']}")
    lines += ["", "||Step||Status||What was done||"]
    for step in STEPS:
        info = state["steps"][step]
        lines.append(f"|{step} {STEP_NAMES[step]}|{info['status']}|{_cell(info['summary'])}|")
    if state.get("assumptions"):
        lines += ["", "*Assumptions:*"] + [f"* {_cell(a, 200)}" for a in state["assumptions"]]
    if overall == "stopped":
        lines += ["", "The run stopped. See the step above for the reason. No PR was opened. Reply on this ticket and the next run will pick it up."]
    lines += ["", "_No data rows are included here. The pipeline layers were read only. This ticket's status was not changed._"]
    return "\n".join(lines)


def read_statements(repo_root: Path, key: str) -> list[dict]:
    path = statements_path(repo_root, key)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
