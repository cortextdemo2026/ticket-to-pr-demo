"""Rules behind the Cortex Code hook (.cortex/hooks/guard_coco.py) and a possible Cursor hook.

Pure functions so they can be unit tested. Each returns a Decision.
These hooks protect local Cursor runs. In a cloud automation the Snowflake role grants and
GitHub branch protection are the controls that count; see docs/guardrails.md.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .config import load_config
from .statement_guard import PROD_RE, blocking, check_sql


@dataclass
class Decision:
    allowed: bool = True
    reasons: list[str] = field(default_factory=list)

    def deny(self, reason: str) -> None:
        self.allowed = False
        self.reasons.append(reason)


def _git_current_branch(cwd: str | None) -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd or None, capture_output=True, text=True, timeout=10
        )
        return out.stdout.strip()
    except Exception:
        return ""


def _is_protected(ref: str, protected: Iterable[str]) -> bool:
    name = ref.lstrip("+")
    if ":" in name:
        name = name.split(":")[-1]
    name = re.sub(r"^refs/heads/", "", name)
    return name in set(protected)


SNOW_CLI = re.compile(r"(?<![\w.-])snow(?:sql)?(?:\.exe)?(?![\w-])", re.I)


def _sql_sources_from_command(command: str, cwd: str | None) -> list[tuple[str, bool]]:
    """(sql_text, blank_strings). Pulls -q/--query strings and the contents of -f files."""
    sources: list[tuple[str, bool]] = []
    if SNOW_CLI.search(command):
        sources.extend(_cli_sql(command, cwd))
    if PROD_RE.search(command.upper()):
        sources.append((command, False))  # SQL embedded in quotes inside another program
    return sources


def _cli_sql(command: str, cwd: str | None) -> list[tuple[str, bool]]:
    sources: list[tuple[str, bool]] = []
    for m in re.finditer(r"""(?:^|\s)(?:-q|--query)\s+("(?:[^"\\]|\\.)*"|'[^']*'|\S+)""", command):
        sources.append((m.group(1).strip("\"'"), True))
    file_candidates = [m.group(1).strip("\"'") for m in re.finditer(r"""(?:^|\s)(?:-f|--filename|--file)\s+("[^"]+"|'[^']+'|\S+)""", command)]
    file_candidates += [t.strip("\"'") for t in re.findall(r"""[^\s"']+\.(?:snowql|snowsql|sql)\b""", command)]
    for candidate in file_candidates:
        path = Path(candidate)
        if not path.is_absolute() and cwd:
            path = Path(cwd) / candidate
        try:
            if path.is_file():
                sources.append((path.read_text(encoding="utf-8", errors="ignore"), True))
        except OSError:
            pass
    return sources


def evaluate_shell(command: str, *, cwd: str | None = None, config: dict | None = None,
                   current_branch: Callable[[str | None], str] = _git_current_branch) -> Decision:
    cfg = config or load_config()
    protected = cfg["git"]["protected_branches"]
    role = cfg["snowflake"]["role"]
    decision = Decision()

    # --- SQL sent to Snowflake or mentioning PROD ---
    for sql, blank in _sql_sources_from_command(command, cwd):
        for violation in blocking(check_sql(sql, allowed_role=role, blank_strings=blank)):
            decision.deny(f"Snowflake guard: {violation}")
    if SNOW_CLI.search(command):
        for m in re.finditer(r"(?:--role|--rolename|(?<=\s)-r)\s+([\"']?[A-Za-z0-9_]+[\"']?)", command):
            if m.group(1).strip("\"'").upper() != role.upper():
                decision.deny(f"Snowflake role {m.group(1)} is not allowed; only {role}")

    # --- git push ---
    for m in re.finditer(r"\bgit\b(?:\s+-C\s+\S+)?\s+push\b([^;&|\n]*)", command):
        args = m.group(1).split()
        flags = [a for a in args if a.startswith("-")]
        positional = [a for a in args if not a.startswith("-")]
        if any(f in ("--force", "-f") or f.startswith("--force-with-lease") for f in flags):
            decision.deny("force push is not allowed")
        if any(f in ("--all", "--mirror") for f in flags):
            decision.deny("push --all/--mirror is not allowed")
        refs = positional[1:] if positional else []
        if any(_is_protected(r, protected) for r in refs):
            decision.deny(f"push to a protected branch ({', '.join(protected)}) is not allowed")
        if "--delete" in flags and any(_is_protected(r, protected) for r in positional):
            decision.deny("deleting a protected branch is not allowed")
        if not refs and current_branch(cwd) in protected:
            decision.deny(f"push from protected branch {current_branch(cwd)} is not allowed")

    if re.search(r"\bgit\b[^;&|\n]*\bcommit\b", command) and current_branch(cwd) in protected:
        decision.deny(f"commit on protected branch {current_branch(cwd)}; create demo/<KEY>-<slug> first")

    # --- GitHub CLI ---
    if re.search(r"\bgh\s+pr\s+merge\b", command):
        decision.deny("merging a PR is a human step")
    if re.search(r"\bgh\s+pr\s+review\b[^;&|\n]*--approve", command):
        decision.deny("approving a PR is a human step")
    if re.search(r"\bgh\s+api\b[^;&|\n]*(?:/merge\b|merge_method|enable_auto_merge|/approv)", command):
        decision.deny("merge or approval through the GitHub API is a human step")
    if cfg["git"]["pr_must_be_draft"] and re.search(r"\bgh\s+pr\s+create\b", command) and not re.search(r"--draft\b|\s-d\b", command):
        decision.deny("gh pr create must use --draft")
    return decision


def _walk_strings(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        out.append(obj)
        stripped = obj.strip()
        if stripped[:1] in "{[":
            try:
                out.extend(_walk_strings(json.loads(stripped)))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for value in obj.values():
            out.extend(_walk_strings(value))
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            out.extend(_walk_strings(value))
    return out


def _find_key(obj: Any, names: set[str]) -> list[Any]:
    found: list[Any] = []
    if isinstance(obj, str):
        stripped = obj.strip()
        if stripped[:1] in "{[":
            try:
                return _find_key(json.loads(stripped), names)
            except ValueError:
                return []
        return []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in names:
                found.append(v)
            found.extend(_find_key(v, names))
    elif isinstance(obj, list):
        for v in obj:
            found.extend(_find_key(v, names))
    return found


SQL_HINT = re.compile(r"\b(?:SELECT|INSERT|UPDATE|DELETE|MERGE|CREATE|DROP|ALTER|TRUNCATE|CALL|GRANT|REVOKE|COPY|SHOW|DESC|USE|EXECUTE)\b", re.I)


def evaluate_mcp(payload: dict, *, config: dict | None = None) -> Decision:
    """payload is the JSON Cursor passes to beforeMCPExecution (field names vary by version, so
    the tool name and arguments are searched for rather than read from fixed keys)."""
    cfg = config or load_config()
    protected = set(cfg["git"]["protected_branches"])
    forbidden_status = {s.lower() for s in cfg["jira"]["forbidden_target_statuses"]}
    role = cfg["snowflake"]["role"]
    decision = Decision()
    names = [str(v).lower() for v in _find_key(payload, {"tool_name", "toolname", "name", "tool"}) if isinstance(v, str)]
    tool = " ".join(names)
    strings = _walk_strings(payload)

    for text in strings:
        if len(text) >= 8 and SQL_HINT.search(text):
            for violation in blocking(check_sql(text, allowed_role=role)):
                decision.deny(f"Snowflake guard: {violation}")

    if "merge_pull_request" in tool or "merge_pull" in tool:
        decision.deny("merging a PR is a human step")
    if re.search(r"push_files|create_or_update_file|delete_file", tool):
        for branch in _find_key(payload, {"branch"}):
            if isinstance(branch, str) and branch in protected:
                decision.deny(f"writing to protected branch {branch} is not allowed")
    if "create_pull_request" in tool and cfg["git"]["pr_must_be_draft"]:
        drafts = _find_key(payload, {"draft"})
        if not any(d is True or str(d).lower() == "true" for d in drafts):
            decision.deny("pull requests must be created as drafts")
    if "pull_request_review_write" in tool:
        if any(re.fullmatch(r"approve", s.strip(), re.I) for s in strings):
            decision.deny("approving a PR is a human step")
    if "transition" in tool and any(s.strip().lower() in forbidden_status for s in strings):
        decision.deny("moving a JIRA ticket to Done/Closed/Resolved is a human step")
    return decision


# ---- Cortex Code (CoCo) PreToolUse hook ----------------------------------------------------
# CoCo calls the hook before every matched tool with {"tool_name", "tool_input", "cwd", ...}.
# These rules close the routes around the scripts in automation/cli.py: CoCo's own SQL tool,
# raw git push and gh pr create, direct Snowflake clients, MCP write tools, and hand edits to
# the run state. cli.py itself is allowed: its subprocesses are not visible to this hook.

SQL_TOOL_RE = re.compile(r"sql", re.I)  # sql_execute (CLI), snowflake_sql_execute (Desktop), execute_sql, ...
BASH_TOOL_RE = re.compile(r"^(bash|shell|powershell|terminal|run_terminal_cmd)$", re.I)
READ_TOOL_RE = re.compile(r"^(read|view|get|list|glob|grep|search|find|cat|ls|tree|open)", re.I)
EDIT_TOOL_RE = re.compile(r"^(edit|write|multiedit|notebook_edit.*|apply_patch)$", re.I)
# An MCP tool is allowed only if it is clearly a read (get_, list_, search_, ..._read). Everything else is refused.
MCP_READ_RE = re.compile(r"^(?:jira_)?(?:get|list|search|read|download|find)(?:_|$)|_read$|^run_secret_scanning$|^ui_get$", re.I)
DIRECT_SNOWFLAKE_RE = re.compile(r"(?<![\w.-])snow(?:sql)?(?:\.exe)?(?![\w-])|snowflake\.connector", re.I)
# Files the scripts own. Writing SQL scripts elsewhere under .automation/ is fine and expected.
PROTECTED_STATE_RE = re.compile(r"\.automation[\\/]runs[\\/][^\\/\s\"']+[\\/](?:state\.json|statements\.jsonl|intake\.json)", re.I)
SHELL_WRITE_RE = re.compile(r"(?i)\b(rm|del|erase|remove-item|ri|mv|move|move-item|cp|copy|copy-item|set-content|add-content|out-file|tee|sed|echo)\b|>")


def _command_text(tool_input: Any) -> str:
    if isinstance(tool_input, dict):
        for key in ("command", "cmd", "script"):
            if isinstance(tool_input.get(key), str):
                return tool_input[key]
    return tool_input if isinstance(tool_input, str) else ""


def evaluate_coco_tool(tool_name: str, tool_input: Any, *, cwd: str | None = None, config: dict | None = None) -> Decision:
    cfg = config or load_config()
    decision = Decision()
    name = (tool_name or "").strip()

    if name.lower().startswith("mcp"):
        tool = re.split(r"__|:", name)[-1]
        if not MCP_READ_RE.search(tool):
            decision.deny(f"MCP tool {name} is not a read tool; JIRA and GitHub MCP are read only here. Use cli.py jira activity / labels / pr-create")
        return decision

    if SQL_TOOL_RE.search(name):
        decision.deny("the built-in SQL tool is not allowed in this workflow; run SQL with: python automation/cli.py sql --key <KEY> --file <file> (dry run first)")
        return decision

    command = _command_text(tool_input)
    # The Desktop surface may name its shell tool differently from the CLI. Anything that is not an
    # edit tool and carries a command string is treated as a shell, so a renamed tool is not a gap.
    if BASH_TOOL_RE.match(name) or (command and not EDIT_TOOL_RE.match(name)):
        for reason in evaluate_shell(command, cwd=cwd, config=cfg).reasons:
            decision.deny(reason)
        if re.search(r"\bgit\b(?:\s+-C\s+\S+)?\s+push\b", command):
            decision.deny("do not run git push directly; use: python automation/cli.py pr-create (it checks the S8 gate first)")
        if re.search(r"\bgh\s+pr\s+create\b", command):
            decision.deny("do not run gh pr create directly; use: python automation/cli.py pr-create")
        if DIRECT_SNOWFLAKE_RE.search(command):
            decision.deny("do not use snow, snowsql or the Snowflake connector directly; run SQL with python automation/cli.py sql")
        if PROTECTED_STATE_RE.search(command) and SHELL_WRITE_RE.search(command):
            decision.deny("do not edit the run state or statement log by hand; use cli.py run step")
        return decision

    if EDIT_TOOL_RE.match(name) or not READ_TOOL_RE.match(name):
        # Edit tools, and any tool we do not recognise as a plain reader, may not touch the run state.
        if any(PROTECTED_STATE_RE.search(text) for text in _walk_strings(tool_input)):
            decision.deny("do not edit the run state or statement log by hand; use cli.py run step")
    return decision
