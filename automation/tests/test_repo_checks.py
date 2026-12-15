import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.repo_checks import (  # noqa: E402
    check_create_or_replace_table,
    check_file,
    check_no_test_objects,
    check_sandbox_writes,
    check_secrets,
    check_table_comments,
    check_ticket_docs,
)

PIPE = "ETL/orders_pipeline/01_tables.sql"


class StandardsTests(unittest.TestCase):
    def test_test_objects_never_appear_in_pipeline_code(self):
        text = "SELECT * FROM RETAIL_DEMO_DB.SANDBOX.ORDERS_CLEAN_VALIDATION_DEMO_12;"
        self.assertEqual([f.rule for f in check_no_test_objects(PIPE, text)], ["test-object"])
        self.assertEqual(check_no_test_objects("docs/tickets/DEMO-12/x.sql", text), [])  # not pipeline code
        self.assertEqual(check_no_test_objects(PIPE, "-- ORDERS_CLEAN_VALIDATION_DEMO_12 is dropped later\nSELECT 1;"), [])

    def test_pipeline_code_does_not_touch_the_sandbox_schema(self):
        self.assertEqual([f.rule for f in check_sandbox_writes("Update_Scripts/DEMO-1_fix.sql", "UPDATE RETAIL_DEMO_DB.SANDBOX.T SET a = 1;")], ["sandbox-reference"])
        self.assertEqual(check_sandbox_writes("Update_Scripts/DEMO-1_fix.sql", "UPDATE RETAIL_DEMO_DB.STAGING.T SET a = 1;"), [])
        self.assertEqual(check_sandbox_writes("notes.sql", "SELECT 1 FROM RETAIL_DEMO_DB.SANDBOX.T;"), [])

    def test_create_or_replace_table_is_flagged_but_views_and_temp_tables_are_not(self):
        self.assertEqual([f.rule for f in check_create_or_replace_table(PIPE, "CREATE OR REPLACE TABLE RETAIL_DEMO_DB.RAW.T (a NUMBER) COMMENT = 'x';")], ["replace-table"])
        self.assertEqual(check_create_or_replace_table(PIPE, "CREATE OR REPLACE VIEW V AS SELECT 1;"), [])
        self.assertEqual(check_create_or_replace_table(PIPE, "CREATE OR REPLACE TEMPORARY TABLE T AS SELECT 1;"), [])
        self.assertEqual(check_create_or_replace_table(PIPE, "CREATE TABLE IF NOT EXISTS T (a NUMBER) COMMENT = 'x';"), [])

    def test_new_tables_need_a_comment(self):
        bad = "CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.RAW.T (A NUMBER(10,2), B VARCHAR);"
        good = "CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.RAW.T (A NUMBER(10,2), B VARCHAR) COMMENT = 'what it is';"
        self.assertEqual([f.rule for f in check_table_comments(PIPE, bad)], ["table-comment"])
        self.assertEqual(check_table_comments(PIPE, good), [])
        self.assertEqual(check_table_comments(PIPE, "CREATE TEMPORARY TABLE T (a NUMBER);"), [])
        self.assertEqual(check_table_comments(PIPE, "CREATE TABLE T AS SELECT 1;"), [])

    def test_the_real_pipeline_files_follow_the_standards(self):
        root = Path(__file__).resolve().parents[2]
        for path in sorted((root / "ETL").rglob("*.sql")):
            rel = path.relative_to(root).as_posix()
            findings = [f for f in check_file(rel, path.read_text(encoding="utf-8")) if f.severity == "block"]
            self.assertEqual(findings, [], rel)


class SecretTests(unittest.TestCase):
    def test_detects(self):
        for text in (
            "password = 'hunter2hunter2'",
            "AKIAABCDEFGHIJKLMNOP",
            "-----BEGIN RSA PRIVATE KEY-----",
            "api_key: 'abcdef0123456789abcdef'",
            "jdbc:x://user:Sup3rSecret@host/db",
            "token = ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        ):
            self.assertTrue(check_secrets("a.sql", text), text)

    def test_ignores_normal_sql(self):
        for text in (
            "SELECT PASSWORD_CHANGED_DATE FROM T;",
            "-- the password is read from the vault",
            "SELECT 'secret' AS LABEL;",
            "password = <PLACEHOLDER>",
            "DEMO_SNOWFLAKE_PASSWORD=<password or programmatic access token>",
        ):
            self.assertFalse(check_secrets("a.sql", text), text)


class TicketDocsTests(unittest.TestCase):
    VALIDATION = "\n\n".join(
        [
            "Title: DEMO-1 Fix currency\nDate: 2026-12-10\nUser: demo",
            "## Problem statement\nRevenue for DE is too high.",
            "## Goal\nNormalise the amounts without changing grain.",
            "## Validation details",
            *[f"{h}\nDetails for this section are written here." for h in (
                "### 1) Validation analysis (notes)", "### 2) Sample query")],
            "### 3) Status\nStatus: PASSED",
            "### 4) Conclusion\nThe change behaves as expected on the sample.",
            "## Final summary\nValidated in the sandbox. No PROD writes performed in this run.",
        ]
    )

    def _make(self, root, files):
        base = root / "docs" / "tickets" / "DEMO-1"
        base.mkdir(parents=True)
        for name, text in files.items():
            (base / f"DEMO-1_{name}").write_text(text, encoding="utf-8")

    def test_complete_feature_ticket(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make(root, {"VALIDATION.md": self.VALIDATION, "KNOWLEDGE.md": "Knowledge notes " * 5})
            self.assertEqual(check_ticket_docs(root, "DEMO-1", is_bug=False), [])

    def test_documents_must_carry_the_ticket_key_in_their_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "docs" / "tickets" / "DEMO-1"
            base.mkdir(parents=True)
            (base / "VALIDATION.md").write_text(self.VALIDATION, encoding="utf-8")
            (base / "KNOWLEDGE.md").write_text("Knowledge notes " * 5, encoding="utf-8")
            findings = check_ticket_docs(root, "DEMO-1", is_bug=False)
            self.assertEqual({f.path for f in findings}, {"docs/tickets/DEMO-1/DEMO-1_VALIDATION.md", "docs/tickets/DEMO-1/DEMO-1_KNOWLEDGE.md"})
            self.assertEqual({f.rule for f in findings}, {"docs-missing"})

    ROOT_CAUSE = "Title: DEMO-1 Fix\nDate: 2026-12-10\nUser: demo\n\n" + "\n\n".join(
        f"{h}\nWritten details for this section." for h in ("## Problem Details", "## ROOT_CAUSE Details", "## Debugging Details", "## Conclusion"))

    def test_root_cause_needs_its_four_sections_and_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make(root, {"VALIDATION.md": self.VALIDATION, "KNOWLEDGE.md": "Knowledge notes " * 5, "ROOT_CAUSE.md": self.ROOT_CAUSE})
            self.assertEqual(check_ticket_docs(root, "DEMO-1", is_bug=True), [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weak = self.ROOT_CAUSE.replace("## Debugging Details", "## Notes").replace("User: demo", "User:")
            self._make(root, {"VALIDATION.md": self.VALIDATION, "KNOWLEDGE.md": "Knowledge notes " * 5, "ROOT_CAUSE.md": weak})
            self.assertEqual(sorted(f.rule for f in check_ticket_docs(root, "DEMO-1", is_bug=True)), ["docs-header", "docs-heading"])

    def test_bug_ticket_needs_root_cause(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make(root, {"VALIDATION.md": self.VALIDATION, "KNOWLEDGE.md": "Knowledge notes " * 5})
            self.assertEqual([f.rule for f in check_ticket_docs(root, "DEMO-1", is_bug=True)], ["docs-missing"])

    def test_missing_prod_statement_and_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weak = self.VALIDATION.replace("No PROD writes performed", "ok").replace("## Goal", "## Aim")
            self._make(root, {"VALIDATION.md": weak, "KNOWLEDGE.md": "Knowledge notes " * 5})
            self.assertEqual({f.rule for f in check_ticket_docs(root, "DEMO-1", is_bug=False)}, {"docs-heading", "docs-prod-statement"})

    def test_status_must_be_one_of_the_three_values(self):
        for bad in ("Status: Passed / Failed", "Status: ", "Status: maybe"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self._make(root, {"VALIDATION.md": self.VALIDATION.replace("Status: PASSED", bad), "KNOWLEDGE.md": "Knowledge notes " * 5})
                self.assertIn("docs-status", {f.rule for f in check_ticket_docs(root, "DEMO-1", is_bug=False)}, bad)
        for good in ("Status: FAILED", "Status: NOT RUN"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self._make(root, {"VALIDATION.md": self.VALIDATION.replace("Status: PASSED", good), "KNOWLEDGE.md": "Knowledge notes " * 5})
                self.assertEqual(check_ticket_docs(root, "DEMO-1", is_bug=False), [], good)

    def test_header_needs_title_date_and_user(self):
        for field in ("Title:", "Date:", "User:"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                text = "\n".join(ln.split(":")[0] + ":" if ln.startswith(field) else ln for ln in self.VALIDATION.splitlines())
                self._make(root, {"VALIDATION.md": text, "KNOWLEDGE.md": "Knowledge notes " * 5})
                findings = check_ticket_docs(root, "DEMO-1", is_bug=False)
                self.assertTrue([f for f in findings if f.rule == "docs-header" and field in f.detail], field)

    def test_raw_rows_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = "\n".join(f"| O{i} | x |" for i in range(60))
            self._make(root, {"VALIDATION.md": self.VALIDATION + "\n" + rows, "KNOWLEDGE.md": "Knowledge notes " * 5})
            self.assertIn("docs-raw-data", {f.rule for f in check_ticket_docs(root, "DEMO-1", is_bug=False)})

    def test_stub_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make(root, {"VALIDATION.md": self.VALIDATION, "KNOWLEDGE.md": "TODO"})
            self.assertIn("docs-empty", {f.rule for f in check_ticket_docs(root, "DEMO-1", is_bug=False)})


class BaselineTests(unittest.TestCase):
    OLD = "CREATE OR REPLACE TABLE RETAIL_DEMO_DB.RAW.T_OLD (A NUMBER) COMMENT = 'old';\n"
    NEW = "CREATE OR REPLACE TABLE RETAIL_DEMO_DB.RAW.T_NEW (A NUMBER) COMMENT = 'new';\n"

    def test_existing_findings_are_ignored_new_ones_are_not(self):
        self.assertEqual(len(check_file(PIPE, self.OLD)), 1)
        fresh = check_file(PIPE, self.OLD + self.NEW, base_text=self.OLD)
        self.assertEqual(len(fresh), 1)
        self.assertIn("T_NEW", fresh[0].detail)

    def test_fixing_an_old_finding_is_never_reported(self):
        fixed = "CREATE TABLE IF NOT EXISTS RETAIL_DEMO_DB.RAW.T_OLD (A NUMBER) COMMENT = 'old';\n"
        self.assertEqual(check_file(PIPE, fixed, base_text=self.OLD), [])

    def test_new_file_has_no_base(self):
        self.assertEqual(len(check_file(PIPE, self.OLD, base_text="")), 1)

    def test_secret_moved_down_the_file_is_not_new_but_an_added_one_is(self):
        base = "password = 'hunter2hunter2'\n"
        moved = "-- header\n-- more\npassword = 'hunter2hunter2'\n"
        self.assertEqual(check_file("ETL/x/a.sql", moved, base_text=base), [])
        added = moved + "password = 'differentsecret99'\n"
        self.assertEqual(len(check_file("ETL/x/a.sql", added, base_text=base)), 1)


if __name__ == "__main__":
    unittest.main()
