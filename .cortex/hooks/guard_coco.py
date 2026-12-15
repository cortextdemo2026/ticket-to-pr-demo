"""Cortex Code PreToolUse hook: keep the agent on the guarded scripts in automation/cli.py.

CoCo passes JSON on stdin ({"tool_name", "tool_input", "cwd", ...}). Exit 0 allows, exit 2 blocks.
Any internal error blocks (fail closed). Rules live in automation/lib/hook_rules.py with tests.
If `python` itself cannot start, the hook cannot run and CoCo would not be blocked, so the
Snowflake role grants and GitHub branch protection remain the controls that count.
"""
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "automation"))


def block(message: str) -> None:
    print(json.dumps({
        "decision": "block",
        "reason": message,
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": message},
    }))
    sys.exit(2)


def log(tool_name: str, verdict: str, reasons: list[str] | None = None) -> None:
    """Best-effort evidence that the hook fired. Never records the command or any tool input."""
    if os.environ.get("COCO_HOOK_NO_LOG"):
        return
    try:
        import datetime

        folder = REPO_ROOT / ".automation"
        folder.mkdir(exist_ok=True)
        stamp = datetime.datetime.now().isoformat(timespec="seconds")
        line = {"time": stamp, "tool": tool_name, "verdict": verdict, "python": sys.version.split()[0], "reasons": [r[:60] for r in (reasons or [])]}
        with open(folder / "coco_hook.log", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(line) + "\n")
    except Exception:
        pass


def main() -> None:
    from lib.hook_rules import evaluate_coco_tool

    raw = sys.stdin.read()
    data = json.loads(raw) if raw.strip() else {}
    decision = evaluate_coco_tool(
        data.get("tool_name") or "",
        data.get("tool_input") or {},
        cwd=data.get("cwd") or os.getcwd(),
    )
    log(data.get("tool_name") or "", "allow" if decision.allowed else "block", [] if decision.allowed else list(decision.reasons))
    if not decision.allowed:
        block("Blocked by repo guardrails (docs/guardrails.md): " + "; ".join(decision.reasons))
    print(json.dumps({"decision": "allow"}))
    sys.exit(0)


try:
    main()
except SystemExit:
    raise
except Exception as error:  # fail closed
    block(f"Guardrail hook crashed, blocking to be safe: {error!r}")
