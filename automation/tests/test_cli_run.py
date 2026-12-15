import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cli  # noqa: E402
from lib import run_state  # noqa: E402

KEY = "DEMO-70"


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    text = out.getvalue()
    try:
        data = json.loads(text)
    except ValueError:
        data = text
    return code, data, err.getvalue()


class CliBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for patcher in (
            mock.patch.object(cli, "REPO_ROOT", self.root),
            mock.patch.object(cli, "_current_branch", lambda: f"demo/{KEY}-fix"),
            mock.patch.object(cli, "checks_findings", lambda base, files=None: []),
            mock.patch.object(cli, "docs_findings", lambda cfg, key, **kw: []),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)


class IntakeReportTests(unittest.TestCase):
    CFG = cli.load_config()

    def issue(self, **kw):
        base = {"key": KEY, "summary": "s", "status": "In Progress", "type": "Story", "assignee": "demo",
                "labels": ["agent-eligible"], "description": "Do it\n\nTechnical Details\nObjects: X", "comments": []}
        return {**base, **kw}

    def report(self, issue, git=None):
        return cli.intake_report(KEY, issue, git or {"branches": [], "commits": [], "doc_dirs": []}, "demo", self.CFG)

    def test_clean_ticket_is_eligible(self):
        report = self.report(self.issue())
        self.assertTrue(report["eligible"], report["eligibility_notes"])
        self.assertEqual(report["action"], "proceed")

    def test_each_eligibility_note(self):
        notes = self.report(self.issue(status="To Do", assignee="someone", labels=[], description=" "))["eligibility_notes"]
        self.assertEqual(len(notes), 4)

    def test_a_story_without_technical_details_is_not_eligible(self):
        report = self.report(self.issue(description="Build a pipeline, please."))
        self.assertFalse(report["eligible"])
        self.assertTrue(any("Technical Details" in n for n in report["eligibility_notes"]), report["eligibility_notes"])

    def test_existing_branch_makes_it_skip(self):
        report = self.report(self.issue(), {"branches": [f"origin/demo/{KEY}-x"], "commits": [], "doc_dirs": []})
        self.assertEqual(report["action"], "skip")


class RunCommandTests(CliBase):
    def test_s2_cannot_start_before_s1_and_nothing_is_recorded(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        code, data, _ = run_cli("run", "gate", "--key", KEY, "--step", "S2")
        self.assertEqual(code, 1)
        self.assertFalse(data["go"])

    def test_walk_to_s8_and_gate_opens_only_with_evidence(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        run_cli("run", "step", "--key", KEY, "--step", "S1", "--status", "done", "--summary", "ok", "--artifact", "action=proceed")
        for step in ("S2", "S3", "S4", "S5", "S6", "S7"):
            artifacts = ["validation_tier=1"] if step == "S5" else []
            code, data, _ = run_cli("run", "step", "--key", KEY, "--step", step, "--status", "done", "--summary", "ok", *sum((["--artifact", a] for a in artifacts), []))
            self.assertEqual(code, 0, data)
        code, data, _ = run_cli("run", "gate", "--key", KEY, "--step", "S8")
        self.assertEqual(code, 1)
        joined = " ".join(data["problems"])
        self.assertIn(f"{KEY}_CODE_REVIEW.md", joined)
        self.assertIn("no statements were logged", joined)

        review = self.root / "docs" / "tickets" / KEY / f"{KEY}_CODE_REVIEW.md"
        review.parent.mkdir(parents=True)
        review.write_text("review", encoding="utf-8")
        run_state_path = self.root / ".automation" / "runs" / KEY / "statements.jsonl"
        run_state_path.write_text(json.dumps({"seq": 1, "status": "ok", "kind": "SELECT"}) + "\n", encoding="utf-8")
        code, data, _ = run_cli("run", "gate", "--key", KEY, "--step", "S8")
        self.assertEqual((code, data["problems"]), (0, []))

    def test_done_is_refused_when_repo_checks_block(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        for step, extra in (("S1", ["--artifact", "action=proceed"]), ("S2", []), ("S3", [])):
            run_cli("run", "step", "--key", KEY, "--step", step, "--status", "done", "--summary", "ok", *extra)
        finding = mock.Mock(severity="block")
        finding.__str__ = lambda self: "missing grant"
        with mock.patch.object(cli, "checks_findings", lambda base, files=None: [finding]):
            code, data, _ = run_cli("run", "step", "--key", KEY, "--step", "S4", "--status", "done", "--summary", "x")
        self.assertEqual(code, 1)
        self.assertFalse(data["recorded"])
        self.assertEqual(run_state.load(self.root, KEY)["steps"]["S4"]["status"], "pending")

    def test_second_init_needs_force(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        self.assertEqual(run_cli("run", "init", "--key", KEY, "--title", "t")[0], 1)
        self.assertEqual(run_cli("run", "init", "--key", KEY, "--title", "t", "--force")[0], 0)

    def test_artifacts_parse_tier_as_a_number(self):
        self.assertEqual(cli._parse_artifacts(["validation_tier=2", "pr_url=http://x/y=z"]), {"validation_tier": 2, "pr_url": "http://x/y=z"})

    def test_status_lists_steps(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        code, data, _ = run_cli("run", "status", "--key", KEY)
        self.assertEqual((code, data["overall"]), (0, "claimed"))
        self.assertEqual(len(data["steps"]), 9)

    def test_status_without_init_is_an_error(self):
        code, _, err = run_cli("run", "status", "--key", "DEMO-1")
        self.assertEqual(code, 1)
        self.assertIn("no run for", err)


class SqlCommandTests(CliBase):
    def test_dry_run_blocks_a_prod_write_without_connecting(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        code, data, _ = run_cli("sql", "--key", KEY, "--dry-run", "--sql", "DELETE FROM RETAIL_DEMO_DB.STAGING.T1 WHERE 1=1;")
        self.assertEqual(code, 1)
        self.assertTrue(data["blocked"])

    def test_sql_needs_a_run(self):
        code, _, err = run_cli("sql", "--key", "DEMO-1", "--sql", "SELECT 1")
        self.assertEqual(code, 1)

    def test_statement_log_when_empty(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        code, text, _ = run_cli("statement-log", "--key", KEY)
        self.assertIn("No statements", text)


class ScopeAndCleanupTests(CliBase):
    SBX = "RETAIL_DEMO_DB.SANDBOX"

    def test_run_scope_records_normalised_unique_entries(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        run_cli("run", "scope", "--key", KEY, "--object", "retail_demo_db.STAGING.t1", "--object", "STAGING.T1")
        code, data, _ = run_cli("run", "scope", "--key", KEY, "--object", "RETAIL_DEMO_DB.CURATED.T2")
        self.assertEqual((code, data["scope"]), (0, ["CURATED.T2", "STAGING.T1"]))
        code, data, _ = run_cli("run", "scope", "--key", KEY, "--object", "RAW.T3", "--replace")
        self.assertEqual(data["scope"], ["RAW.T3"])

    def test_a_bad_scope_entry_is_an_error(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        code, _, _ = run_cli("run", "scope", "--key", KEY, "--object", "just_a_table")
        self.assertEqual(code, 1)
        code, data, _ = run_cli("run", "status", "--key", KEY)
        self.assertEqual(data["scope"], [])

    def test_sql_dry_run_applies_the_scope_guard(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        code, data, _ = run_cli("sql", "--key", KEY, "--dry-run", "--sql", f"INSERT INTO {self.SBX}.SHARED VALUES (1);")
        self.assertEqual(code, 1)
        self.assertTrue(any("scope-write" in v for v in data["violations"]))
        code, data, _ = run_cli("sql", "--key", KEY, "--dry-run", "--sql", f"INSERT INTO {self.SBX}.X_VALIDATION_DEMO_70 VALUES (1);")
        self.assertEqual(code, 0, data)

    def test_cleanup_drops_newest_first_skips_dropped_and_never_touches_other_objects(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        log = self.root / ".automation" / "runs" / KEY / "statements.jsonl"
        records = [
            {"status": "ok", "created": [f"TABLE {self.SBX}.A_VALIDATION_DEMO_70", f"VIEW {self.SBX}.V_VALIDATION_DEMO_70"]},
            {"status": "ok", "created": [f"PROCEDURE {self.SBX}.P_VALIDATION_DEMO_70(VARCHAR)"]},
            {"status": "ok", "dropped": [f"VIEW {self.SBX}.V_VALIDATION_DEMO_70"]},
            {"status": "error", "created": [f"TABLE {self.SBX}.NEVER_CREATED_VALIDATION_DEMO_70"]},
        ]
        log.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
        code, data, _ = run_cli("cleanup", "--key", KEY)
        self.assertEqual(code, 0)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["drop"], [
            f"DROP PROCEDURE IF EXISTS {self.SBX}.P_VALIDATION_DEMO_70(VARCHAR);",
            f"DROP TABLE IF EXISTS {self.SBX}.A_VALIDATION_DEMO_70;",
        ])

    def test_cleanup_refuses_an_object_that_is_not_key_named(self):
        run_cli("run", "init", "--key", KEY, "--title", "t")
        log = self.root / ".automation" / "runs" / KEY / "statements.jsonl"
        log.write_text(json.dumps({"status": "ok", "created": [f"TABLE {self.SBX}.SHARED_TABLE"]}) + "\n", encoding="utf-8")
        code, data, _ = run_cli("cleanup", "--key", KEY, "--apply")
        self.assertEqual(code, 1)
        self.assertFalse(data["go"])

    def test_cleanup_apply_runs_the_drops_through_the_runner(self):
        from lib import sf_runner

        class Cursor:
            def __init__(self, conn): self.conn, self.rowcount, self.description, self.sfqid = conn, 1, None, "q"
            def execute(self, sql): self.conn.executed.append(sql); self.row = [(sf_runner_role,)] if sql == "SELECT CURRENT_ROLE()" else []
            def fetchone(self): return self.row[0] if self.row else None
            def fetchmany(self, n): return self.row[:n]

        class Conn:
            def __init__(self): self.executed = []
            def cursor(self): return Cursor(self)
            def close(self): pass

        sf_runner_role = cli.load_config()["snowflake"]["role"]
        conn = Conn()
        run_cli("run", "init", "--key", KEY, "--title", "t")
        log = self.root / ".automation" / "runs" / KEY / "statements.jsonl"
        log.write_text(json.dumps({"status": "ok", "created": [f"TABLE {self.SBX}.A_VALIDATION_DEMO_70"]}) + "\n", encoding="utf-8")
        with mock.patch.object(sf_runner, "default_connect", lambda config: conn):
            code, data, _ = run_cli("cleanup", "--key", KEY, "--apply")
        self.assertEqual(code, 0, data)
        self.assertIn(f"DROP TABLE IF EXISTS {self.SBX}.A_VALIDATION_DEMO_70", conn.executed)
        # the drop is now logged, so a second cleanup has nothing left to do
        code, data, _ = run_cli("cleanup", "--key", KEY)
        self.assertEqual(data["drop"], [])


class LabelTests(CliBase):
    def test_labels_outside_the_allowed_set_are_refused_before_any_network_call(self):
        with mock.patch.object(cli, "_jira", side_effect=AssertionError("must not connect")):
            code, _, err = run_cli("jira", "labels", "--key", KEY, "--add", "security-review")
        self.assertEqual(code, 1)
        self.assertIn("not in the allowed set", err)


class ChangedFilesTests(unittest.TestCase):
    """`checks` must see uncommitted and new files, otherwise step S4 passes before anything is committed."""

    def git(self, *args):
        import subprocess
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        (self.root / "a.sql").write_text("select 1;", encoding="utf-8")
        (self.root / "b.sql").write_text("select 2;", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        patcher = mock.patch.object(cli, "REPO_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_committed_modified_and_untracked_files_are_all_listed(self):
        (self.root / "c.sql").write_text("select 3;", encoding="utf-8")
        self.git("add", "c.sql")
        self.git("commit", "-q", "-m", "committed on the branch")
        (self.root / "a.sql").write_text("select 11;", encoding="utf-8")   # modified, not committed
        (self.root / "new.sql").write_text("select 4;", encoding="utf-8")  # new, untracked
        self.assertEqual(sorted(cli._changed_files("origin/main")), ["a.sql", "c.sql", "new.sql"])

    def test_nothing_changed_lists_nothing(self):
        self.assertEqual(cli._changed_files("origin/main"), [])

    def test_missing_base_branch_is_a_blocking_finding_not_a_clean_pass(self):
        findings = cli.checks_findings("no-such-branch")
        self.assertEqual([f.rule for f in findings], ["base-missing"])
        self.assertEqual(findings[0].severity, "block")


if __name__ == "__main__":
    unittest.main()
