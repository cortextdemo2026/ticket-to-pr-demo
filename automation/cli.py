#!/usr/bin/env python3
"""Command line entry point for the deterministic steps of the ticket-to-PR automation.

  python automation/cli.py handled  --key DEMO-1 --input run.json
  python automation/cli.py branch   --key DEMO-1 --title "Fix duplicate rows"
  python automation/cli.py guard    --file script.sql        (or --sql "SELECT 1")
  python automation/cli.py checks   [--base main] [--files a b ...]
  python automation/cli.py docs     --key DEMO-1 [--bug] [--review]
  python automation/cli.py jira whoami|search|get|activity|labels      (read, comment, label only)
  python automation/cli.py intake   --key DEMO-1   (S1: ticket plus git evidence, then skip, stop_and_ask or proceed)
  python automation/cli.py run init|status|gate|step     (per-ticket run state and gates)
  python automation/cli.py sql      --key K --file x.sql [--dry-run]   (guarded Snowflake runner)
  python automation/cli.py statement-log --key K
  python automation/cli.py cleanup  --key K [--apply]   (drop the key-named test objects the run created)
  python automation/cli.py pr-create --key K --title T --body-file f [--apply]

Exit codes: 0 ok, 1 blocking findings, 2 usage error. JSON goes to stdout for the agent to read.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import pr_helper, run_state, sf_runner  # noqa: E402
from lib.config import load_config  # noqa: E402
from lib.jira_client import Jira, JiraError, build_default_jql, connect  # noqa: E402
from lib.repo_checks import Finding, check_file, check_ticket_docs  # noqa: E402
from lib.scope_guard import check_scope  # noqa: E402
from lib.statement_guard import blocking, check_read_only, check_sql  # noqa: E402
from lib.ticket_match import branch_name, handled_reasons, possible_duplicates  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_demo_env(env: dict | None = None, env_file: Path | None = None) -> None:
    """Fill empty DEMO_* variables from the repo .env, and point Snowflake at the demo home.

    CoCo Desktop does not start inside start-demo-shell.ps1, so the variables are not in its
    process. Reading .env here keeps the tokens out of the Windows user environment.
    A variable that is already set wins, so the demo shell is unchanged.
    """
    env = os.environ if env is None else env
    path = env_file or (REPO_ROOT / ".env")
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            name, value = name.strip(), value.strip()
            if name and value and not env.get(name):
                env[name] = value
    if not env.get("SNOWFLAKE_HOME"):
        home = REPO_ROOT.parent / "home" / ".snowflake"
        if home.is_dir():
            env["SNOWFLAKE_HOME"] = str(home)


def _remote_repo(cfg: dict) -> str:
    """owner/name of the GitHub repo: automation.json, or DEMO_GITHUB_REPO from the environment."""
    repo = cfg["git"].get("remote_repo") or os.environ.get("DEMO_GITHUB_REPO", "")
    if not repo:
        raise pr_helper.PrError("no GitHub repo: set DEMO_GITHUB_REPO=owner/name in .env")
    return repo


def _git(*args: str) -> str:
    # Explicit UTF-8: the Windows default (cp1252) crashes on repo files that contain other characters.
    result = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return result.stdout if result.returncode == 0 else ""


def handled_report(key: str, data: dict, cfg: dict) -> dict:
    reasons = handled_reasons(
        key,
        branches=data.get("branches", []),
        prs=data.get("prs", []),
        commits=data.get("commits", []),
        doc_dirs=data.get("doc_dirs", []),
        jira_comments=data.get("jira_comments", []),
        description=data.get("description", ""),
        expiry_hours=cfg["jira"]["claim_expiry_hours"],
    )
    possible = possible_duplicates(
        key,
        cfg["jira"]["project_keys"],
        branches=data.get("branches", []),
        prs=data.get("prs", []),
        commits=data.get("commits", []),
        doc_dirs=data.get("doc_dirs", []),
    )
    return {
        "key": key,
        "handled": bool(reasons),
        "reasons": [r.__dict__ for r in reasons],
        "possible_duplicates": [r.__dict__ for r in possible],
        "action": "skip" if reasons else ("stop_and_ask" if possible else "proceed"),
    }


def cmd_handled(args, cfg) -> int:
    data = json.loads(Path(args.input).read_text(encoding="utf-8")) if args.input else {}
    print(json.dumps(handled_report(args.key, data, cfg), indent=2))
    return 0


def cmd_branch(args, cfg) -> int:
    print(branch_name(cfg["git"]["branch_prefix"], args.key, args.title, cfg["git"]["branch_slug_max_length"]))
    return 0


def cmd_guard(args, cfg) -> int:
    if args.sql is not None:
        sql = args.sql
    elif args.file:
        sql = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8", errors="ignore")
    else:
        print("give --file or --sql", file=sys.stderr)
        return 2
    violations = check_sql(sql, allowed_role=cfg["snowflake"]["role"])
    print(json.dumps([{"rule": v.rule, "severity": v.severity, "detail": v.detail, "statement": " ".join(v.statement.split())[:200]} for v in violations], indent=2))
    return 1 if blocking(violations) else 0


def _changed_files(base: str) -> list[str]:
    """Files this branch changes: committed since the base, plus uncommitted and new untracked files.

    Without the last two, `checks` run before `git commit` (step S4) would see nothing and pass vacuously.
    """
    seen: dict[str, None] = {}
    for out in (
        _git("diff", "--name-only", "--diff-filter=ACMR", f"{base}...HEAD"),
        _git("diff", "--name-only", "--diff-filter=ACMR", "HEAD"),
        _git("ls-files", "--others", "--exclude-standard"),
    ):
        for line in out.splitlines():
            if line.strip():
                seen[line.strip()] = None
    return list(seen)


def checks_findings(base: str, files: list[str] | None = None) -> list:
    explicit = bool(files)
    if not explicit and not _git("rev-parse", "--verify", "--quiet", f"origin/{base}").strip():
        # Fail closed: with no base to compare against, "no changed files" would look like a clean pass.
        return [Finding("base-missing", f"origin/{base}", f"origin/{base} not found; run `git fetch origin {base}` and retry")]
    files = files or _changed_files(f"origin/{base}")
    # The automation's own tests hold deliberately fake credentials to test the scanner itself.
    files = [f for f in files if not f.replace("\\", "/").startswith("automation/tests/")]
    findings = []
    for rel in files:
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        base_text = _git("show", f"origin/{base}:{rel}") if not explicit else ""
        findings.extend(check_file(rel.replace("\\", "/"), text, base_text=base_text))
    return findings


def cmd_checks(args, cfg) -> int:
    findings = checks_findings(args.base, args.files)
    print(json.dumps([{"rule": f.rule, "severity": f.severity, "path": f.path, "detail": f.detail} for f in findings], indent=2))
    return 1 if any(f.severity == "block" for f in findings) else 0


def docs_findings(cfg, key: str, *, is_bug: bool, review: bool) -> list:
    docs = cfg["docs"]
    return check_ticket_docs(
        REPO_ROOT, key, is_bug=is_bug, docs_root=docs["ticket_docs_root"], required=docs["required"],
        required_bug=docs["required_for_bug_tickets"], max_table_rows=docs["max_table_rows_in_docs"], require_review=review,
    )


def cmd_docs(args, cfg) -> int:
    findings = docs_findings(cfg, args.key, is_bug=args.bug, review=args.review)
    print(json.dumps([{"rule": f.rule, "path": f.path, "detail": f.detail} for f in findings], indent=2))
    return 1 if findings else 0


# ---- JIRA ---------------------------------------------------------------------------------

def _jira(cfg) -> Jira:
    return connect(cfg["jira"]["base_url"])


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def cmd_jira(args, cfg) -> int:
    action = args.jira_command
    if action == "labels":
        allowed = {cfg["jira"]["eligible_label"], cfg["jira"]["in_progress_label"], cfg["jira"]["pr_opened_label"]}
        bad = [label for label in [*args.add, *args.remove] if label not in allowed]
        if bad:
            print(f"refusing: label(s) {bad} are not in the allowed set {sorted(allowed)}", file=sys.stderr)
            return 1
    try:
        jira = _jira(cfg)
        if action == "whoami":
            _print(jira.whoami())
        elif action == "search":
            jql = args.jql or build_default_jql(cfg["jira"], include_label=not args.no_label)
            _print({"jql": jql, "issues": jira.search(jql, args.limit)})
        elif action == "get":
            issue = jira.get_issue(args.key).as_dict()
            if args.out:
                Path(args.out).write_text(json.dumps(issue, indent=2), encoding="utf-8")
            _print({k: v for k, v in issue.items() if k != "comments"} | {"comments": len(issue["comments"]), "out": args.out})
        elif action == "activity":
            state = run_state.load(REPO_ROOT, args.key)
            me = jira.whoami()["account_id"]
            result = jira.upsert_activity(args.key, state["run_id"], run_state.render_activity(state), me, apply=args.apply)
            _print(result)
        elif action == "labels":
            _print(jira.set_labels(args.key, args.add, args.remove, apply=args.apply))
        return 0
    except (JiraError, run_state.RunError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def _git_lines(*args: str) -> list[str]:
    return [line.strip() for line in _git(*args).splitlines() if line.strip()]


def collect_git_evidence(key: str, base: str) -> dict:
    """Branches, commit subjects and document folders that carry this ticket number."""
    number = key.rsplit("-", 1)[-1]
    branches = [b for b in _git_lines("branch", "-r") if number in b]
    commits = _git_lines("log", f"origin/{base}", "--format=%s", "-i", f"--grep={number}")
    paths = [p for p in _git_lines("ls-tree", "-r", "--name-only", f"origin/{base}") if number in p]
    doc_dirs = sorted({str(Path(p).parent).replace("\\", "/") for p in paths})
    return {"branches": branches, "commits": commits, "doc_dirs": doc_dirs}


def intake_report(key: str, issue: dict, git_evidence: dict, me: str, cfg: dict) -> dict:
    data = {
        **git_evidence,
        "prs": [],
        "description": issue["description"],
        "jira_comments": issue["comments"],
    }
    report = handled_report(key, data, cfg)
    jira = cfg["jira"]
    notes = []
    if issue["status"] != jira["ready_status"]:
        notes.append(f"status is {issue['status']!r}, not {jira['ready_status']!r}")
    if issue["assignee"] != me:
        notes.append(f"assigned to {issue['assignee'] or 'nobody'!r}, not {me!r}")
    if jira.get("eligible_label") and jira["eligible_label"] not in issue["labels"]:
        notes.append(f"label {jira['eligible_label']!r} is not set")
    if not issue["description"].strip():
        notes.append("the ticket description is empty")
    else:
        for section in jira.get("required_description_sections", []):
            if section.lower() not in issue["description"].lower():
                notes.append(f"the description has no '{section}' section (object names, files and roles must be written there)")
    report["issue"] = {k: issue[k] for k in ("key", "summary", "status", "type", "assignee", "labels")}
    report["eligibility_notes"] = notes
    report["eligible"] = not notes
    return report


def cmd_intake(args, cfg) -> int:
    try:
        jira = _jira(cfg)
        issue = jira.get_issue(args.key).as_dict()
        report = intake_report(args.key, issue, collect_git_evidence(args.key, cfg["git"]["base_branch"]), jira.whoami()["account_id"], cfg)
    except JiraError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    out = run_state.run_dir(REPO_ROOT, args.key) / "intake.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    _print(report)
    return 0


# ---- run state and gates ------------------------------------------------------------------

def _current_branch() -> str:
    return _git("rev-parse", "--abbrev-ref", "HEAD").strip()


def _is_bug(state: dict) -> bool:
    return str(state.get("classification") or "").lower().startswith("bug")


def finish_problems(state: dict, step: str, cfg: dict) -> list[str]:
    """Facts re-checked when a step is marked done (the output of that step)."""
    problems: list[str] = []
    if step == "S4":
        found = [f for f in checks_findings(cfg["git"]["base_branch"]) if f.severity == "block"]
        if found:
            problems.append(f"{len(found)} blocking repo-check finding(s): " + "; ".join(str(f) for f in found[:3]))
    if step in ("S6", "S7"):
        found = docs_findings(cfg, state["key"], is_bug=_is_bug(state), review=(step == "S7"))
        if found:
            problems.append(f"{len(found)} document finding(s): " + "; ".join(f"{f.rule} {f.path}" for f in found[:3]))
    return problems


def gate_facts(state: dict, step: str, cfg: dict) -> dict:
    """Facts for the 'may this step start' gate, collected now."""
    review_path = REPO_ROOT / cfg["docs"]["ticket_docs_root"] / state["key"] / f"{state['key']}_CODE_REVIEW.md"
    statements = run_state.read_statements(REPO_ROOT, state["key"])
    facts = {
        "branch": _current_branch(),
        "protected_branches": cfg["git"]["protected_branches"],
        "branch_prefix": cfg["git"]["branch_prefix"],
        "review_doc_exists": review_path.is_file(),
        "statements_logged": sum(1 for s in statements if s["status"] == "ok"),
        "checks_blocking": [],
        "docs_findings": [],
    }
    if step in ("S5", "S6", "S7", "S8"):
        facts["checks_blocking"] = [f for f in checks_findings(cfg["git"]["base_branch"]) if f.severity == "block"]
    if step in ("S7", "S8"):
        facts["docs_findings"] = docs_findings(cfg, state["key"], is_bug=_is_bug(state), review=(step == "S8"))
    return facts


def full_gate(state: dict, step: str, cfg: dict) -> list[str]:
    return run_state.gate(state, step, gate_facts(state, step, cfg), cfg["run"])


def _parse_artifacts(pairs: list[str]) -> dict:
    artifacts: dict = {}
    for pair in pairs or []:
        name, _, value = pair.partition("=")
        artifacts[name.strip()] = int(value) if name.strip() == "validation_tier" and value.strip().isdigit() else value.strip()
    return artifacts


def cmd_run(args, cfg) -> int:
    try:
        action = args.run_command
        if action == "init":
            state = run_state.init(REPO_ROOT, args.key, args.title, test_override=args.test_override, force=args.force, read_only=args.read_only)
            _print({"run_id": state["run_id"], "key": state["key"], "test_override": state["test_override"], "read_only": state["read_only"]})
        elif action == "status":
            state = run_state.load(REPO_ROOT, args.key)
            _print({
                "run_id": state["run_id"], "overall": run_state.overall_state(state), "branch": state["branch"],
                "mode": "read-only" if state.get("read_only") else "sandbox-write", "mode_history": state.get("mode_history", []),
                "classification": state["classification"], "validation_tier": state["validation_tier"], "pr_url": state["pr_url"], "scope": state.get("scope", []),
                "steps": {s: f"{i['status']}: {i['summary']}" for s, i in state["steps"].items()},
            })
        elif action == "mode":
            state = run_state.set_mode(REPO_ROOT, args.key, args.mode, args.reason)
            _print({"key": args.key, "mode": args.mode, "history": state["mode_history"]})
        elif action == "scope":
            state = run_state.add_scope(REPO_ROOT, args.key, args.object, replace=args.replace)
            _print({"key": args.key, "scope": state["scope"]})
        elif action == "gate":
            state = run_state.load(REPO_ROOT, args.key)
            problems = full_gate(state, args.step, cfg)
            _print({"step": args.step, "go": not problems, "problems": problems})
            return 1 if problems else 0
        elif action == "step":
            state = run_state.load(REPO_ROOT, args.key)
            artifacts = _parse_artifacts(args.artifact)
            if args.status == "done" and args.step in ("S4", "S6", "S7"):
                problems = finish_problems(state, args.step, cfg)
                if problems:
                    _print({"step": args.step, "recorded": False, "problems": problems})
                    return 1
            run_state.record(REPO_ROOT, args.key, args.step, args.status, args.summary or "", artifacts)
            _print({"step": args.step, "recorded": True, "status": args.status})
        return 0
    except run_state.RunError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


# ---- Snowflake (guarded runner) -----------------------------------------------------------

def cmd_sql(args, cfg) -> int:
    if args.sql is not None:
        sql = args.sql
    elif args.file:
        try:
            sql = Path(args.file).read_text(encoding="utf-8-sig", errors="ignore")
        except OSError as error:
            print(f"error: cannot read {args.file}: {error}", file=sys.stderr)
            return 2
    else:
        print("give --file or --sql", file=sys.stderr)
        return 2
    try:
        state = run_state.load(REPO_ROOT, args.key)
    except run_state.RunError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    config = sf_runner.RunnerConfig.from_config(cfg)
    if args.dry_run:
        violations = check_sql(sql, allowed_role=config.role) + check_scope(sql, args.key, state.get("scope", []))
        if state.get("read_only"):
            violations += check_read_only(sql)
        statements = sf_runner.split_for_execution(sql)
        _print({"dry_run": True, "statements": len(statements), "blocked": bool(blocking(violations)),
                "violations": [str(v) for v in violations]})
        return 1 if blocking(violations) else 0
    try:
        outcome = sf_runner.run_sql(sql, key=args.key, repo_root=REPO_ROOT, config=config, run_id=state["run_id"], scope=state.get("scope", []),
                                    read_only=bool(state.get("read_only")))
    except sf_runner.RunnerError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    _print({
        "ok": outcome["ok"],
        "violations": [str(v) for v in outcome["violations"]],
        "results": [
            {k: v for k, v in r.__dict__.items() if v not in (None, "", [])} | {"preview_note": "preview only; never paste rows into documents"} if r.preview else
            {k: v for k, v in r.__dict__.items() if v not in (None, "", [])}
            for r in outcome["results"]
        ],
    })
    return 0 if outcome["ok"] else 1


CLEANUP_TYPES = {"TABLE", "VIEW", "PROCEDURE", "FUNCTION", "STAGE", "SEQUENCE", "FILE FORMAT", "STREAM", "TASK", "DYNAMIC TABLE"}


def cleanup_statements(records: list[dict]) -> tuple[list[str], list[str]]:
    """DROP statements, newest object first, for key-named objects this run created and has not dropped."""
    created: list[str] = []
    dropped: set[str] = set()
    for record in records:
        if record.get("status") != "ok":
            continue
        created.extend(record.get("created", []))
        dropped.update(record.get("dropped", []))
    statements, skipped, seen = [], [], set()
    for item in reversed(created):
        if item in dropped or item in seen:
            continue
        seen.add(item)
        kind, _, name = item.partition(" ")
        if kind in CLEANUP_TYPES:
            statements.append(f"DROP {kind} IF EXISTS {name};")
        else:
            skipped.append(item)
    return statements, skipped


def cmd_cleanup(args, cfg) -> int:
    try:
        state = run_state.load(REPO_ROOT, args.key)
    except run_state.RunError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    statements, skipped = cleanup_statements(run_state.read_statements(REPO_ROOT, args.key))
    if not statements:
        _print({"dry_run": not args.apply, "drop": [], "skipped": skipped, "note": "nothing to clean up"})
        return 0
    script = "\n".join(statements)
    config = sf_runner.RunnerConfig.from_config(cfg)
    violations = check_sql(script, allowed_role=config.role) + check_scope(script, args.key, state.get("scope", []))
    if blocking(violations):
        _print({"go": False, "violations": [str(v) for v in blocking(violations)]})
        return 1
    if not args.apply:
        _print({"dry_run": True, "drop": statements, "skipped": skipped})
        return 0
    try:
        outcome = sf_runner.run_sql(script, key=args.key, repo_root=REPO_ROOT, config=config, run_id=state["run_id"], scope=state.get("scope", []))
    except sf_runner.RunnerError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    _print({"ok": outcome["ok"], "dropped": [r.sql_head for r in outcome["results"] if r.status == "ok"], "failed": [f"{r.sql_head}: {r.detail}" for r in outcome["results"] if r.status != "ok"], "skipped": skipped})
    return 0 if outcome["ok"] else 1


def cmd_statement_log(args, cfg) -> int:
    records = run_state.read_statements(REPO_ROOT, args.key)
    print(sf_runner.statement_log_markdown(records) if records else "No statements were run through the guarded runner.")
    return 0


# ---- push and draft PR --------------------------------------------------------------------

def cmd_pr_create(args, cfg) -> int:
    try:
        state = run_state.load(REPO_ROOT, args.key)
        problems = full_gate(state, "S8", cfg)
        if problems:
            _print({"go": False, "problems": problems})
            return 1
        git_cfg = cfg["git"]
        result = pr_helper.create_draft_pr(
            repo=_remote_repo(cfg), base=git_cfg["base_branch"], branch=_current_branch(),
            protected=git_cfg["protected_branches"], key=args.key, title=args.title, body_file=args.body_file, apply=args.apply,
        )
        if result.get("pr_url") and not result["dry_run"]:
            run_state.record(REPO_ROOT, args.key, "S8", "done", f"draft PR opened: {result['pr_url']}", {"pr_url": result["pr_url"], "branch": _current_branch()})
        _print(result)
        # Pushed but no PR link: S8 stays open and the exit code says so.
        return 1 if (not result["dry_run"] and not result.get("pr_url")) else 0
    except (run_state.RunError, pr_helper.PrError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("handled"); p.add_argument("--key", required=True); p.add_argument("--input"); p.set_defaults(fn=cmd_handled)
    p = sub.add_parser("branch"); p.add_argument("--key", required=True); p.add_argument("--title", required=True); p.set_defaults(fn=cmd_branch)
    p = sub.add_parser("guard"); p.add_argument("--file"); p.add_argument("--sql"); p.set_defaults(fn=cmd_guard)
    p = sub.add_parser("checks"); p.add_argument("--base", default="main"); p.add_argument("--files", nargs="*"); p.set_defaults(fn=cmd_checks)
    p = sub.add_parser("docs"); p.add_argument("--key", required=True); p.add_argument("--bug", action="store_true"); p.add_argument("--review", action="store_true"); p.set_defaults(fn=cmd_docs)

    p = sub.add_parser("jira", help="read, comment and label only; writes are dry runs without --apply")
    js = p.add_subparsers(dest="jira_command", required=True)
    js.add_parser("whoami")
    q = js.add_parser("search"); q.add_argument("--jql"); q.add_argument("--no-label", action="store_true"); q.add_argument("--limit", type=int, default=50)
    q = js.add_parser("get"); q.add_argument("--key", required=True); q.add_argument("--out")
    q = js.add_parser("activity"); q.add_argument("--key", required=True); q.add_argument("--apply", action="store_true")
    q = js.add_parser("labels"); q.add_argument("--key", required=True); q.add_argument("--add", nargs="*", default=[]); q.add_argument("--remove", nargs="*", default=[]); q.add_argument("--apply", action="store_true")
    p.set_defaults(fn=cmd_jira)

    p = sub.add_parser("intake", help="S1: read the ticket and git evidence, decide skip, stop_and_ask or proceed"); p.add_argument("--key", required=True); p.set_defaults(fn=cmd_intake)

    p = sub.add_parser("run", help="per-ticket run state and gates")
    rs = p.add_subparsers(dest="run_command", required=True)
    q = rs.add_parser("init"); q.add_argument("--key", required=True); q.add_argument("--title", required=True); q.add_argument("--test-override", action="store_true"); q.add_argument("--force", action="store_true")
    q.add_argument("--read-only", action="store_true", help="root-cause analysis: queries and metadata only; nothing may change, not even a sandbox copy")
    q = rs.add_parser("status"); q.add_argument("--key", required=True)
    q = rs.add_parser("mode", help="switch between read-only (analysis) and sandbox-write (build and validate the fix); recorded with the reason")
    q.add_argument("--key", required=True); q.add_argument("--mode", required=True, choices=["read-only", "sandbox-write"]); q.add_argument("--reason", required=True)
    q = rs.add_parser("scope", help="record the pipeline tables the changed code names (the only protected objects this run may read)")
    q.add_argument("--key", required=True); q.add_argument("--object", action="append", required=True, help="RETAIL_DEMO_DB.STAGING.TABLE; repeatable"); q.add_argument("--replace", action="store_true")
    q = rs.add_parser("gate"); q.add_argument("--key", required=True); q.add_argument("--step", required=True, choices=run_state.STEPS)
    q = rs.add_parser("step"); q.add_argument("--key", required=True); q.add_argument("--step", required=True, choices=run_state.STEPS)
    q.add_argument("--status", required=True, choices=sorted(run_state.STATUSES)); q.add_argument("--summary"); q.add_argument("--artifact", action="append", default=[], help="name=value, repeatable")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("sql", help="run SQL through the guard, the pinned role and the statement log")
    p.add_argument("--key", required=True); p.add_argument("--file"); p.add_argument("--sql"); p.add_argument("--dry-run", action="store_true"); p.set_defaults(fn=cmd_sql)
    p = sub.add_parser("cleanup", help="drop the key-named test objects this run created; dry run without --apply")
    p.add_argument("--key", required=True); p.add_argument("--apply", action="store_true"); p.set_defaults(fn=cmd_cleanup)
    p = sub.add_parser("statement-log", help="markdown table of statements run, for VALIDATION.md"); p.add_argument("--key", required=True); p.set_defaults(fn=cmd_statement_log)
    p = sub.add_parser("pr-create", help="S8 gate, push the ticket branch, open a DRAFT PR; dry run without --apply")
    p.add_argument("--key", required=True); p.add_argument("--title", required=True); p.add_argument("--body-file", required=True); p.add_argument("--apply", action="store_true"); p.set_defaults(fn=cmd_pr_create)
    return parser


def main(argv=None) -> int:
    load_demo_env()
    args = build_parser().parse_args(argv)
    return args.fn(args, load_config())


if __name__ == "__main__":
    sys.exit(main())
