"""A root-cause-analysis run is read only: queries and metadata, nothing that changes data or objects."""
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
from lib.statement_guard import blocking, check_read_only  # noqa: E402

KEY = "DEMO-80"
TABLE = "RETAIL_DEMO_DB.STAGING.ORDERS_CLEAN"
SANDBOX_COPY = "RETAIL_DEMO_DB.SANDBOX.ORDERS_CLEAN_VALIDATION_DEMO_80"

ALLOWED = {
    "select": f"SELECT COUNT(*) FROM {TABLE} WHERE ORDER_DATE >= CURRENT_DATE - 3;",
    "cte": f"WITH a AS (SELECT SOURCE_FILE, COUNT(*) N FROM {TABLE} WHERE ORDER_DATE = CURRENT_DATE - 1 GROUP BY 1) SELECT * FROM a ORDER BY N DESC;",
    "show": "SHOW TABLES IN SCHEMA RETAIL_DEMO_DB.STAGING;",
    "show grants": f"SHOW GRANTS ON TABLE {TABLE};",
    "describe": f"DESC TABLE {TABLE};",
    "explain": f"EXPLAIN SELECT * FROM {TABLE} LIMIT 5;",
    "get ddl": "SELECT GET_DDL('PROCEDURE', 'RETAIL_DEMO_DB.OPS.SP_CLEAN_MERGE(VARCHAR)');",
    "updated_at column is not an UPDATE": f"SELECT MAX(LOADED_AT) AS UPDATED_AT FROM {TABLE} WHERE ORDER_DATE = CURRENT_DATE - 1;",
    "word in a string": f"SELECT COUNT(*) FROM {TABLE} WHERE STATUS = 'DELETE' AND ORDER_DATE = CURRENT_DATE - 1;",
    "use": "USE WAREHOUSE DEMO_AGENT_WH;",
}

MUST_BLOCK = {
    "sandbox copy": f"CREATE TABLE {SANDBOX_COPY} AS SELECT * FROM {TABLE} LIMIT 10;",
    "temporary table": f"CREATE TEMPORARY TABLE {SANDBOX_COPY} AS SELECT 1 AS X;",
    "clone": f"CREATE TABLE {SANDBOX_COPY} CLONE {TABLE};",
    "insert into sandbox": f"INSERT INTO {SANDBOX_COPY} SELECT * FROM {TABLE} LIMIT 1;",
    "update sandbox": f"UPDATE {SANDBOX_COPY} SET X = 1 WHERE ID = 2;",
    "delete sandbox": f"DELETE FROM {SANDBOX_COPY} WHERE ID = 1;",
    "alter sandbox": f"ALTER TABLE {SANDBOX_COPY} ADD COLUMN Y NUMBER;",
    "drop sandbox": f"DROP TABLE IF EXISTS {SANDBOX_COPY};",
    "call a procedure": "CALL RETAIL_DEMO_DB.OPS.SP_LOG('r', 'S', 'OK', 0, 'x');",
    "execute task": "EXECUTE TASK RETAIL_DEMO_DB.OPS.T_SOURCE_EXPORT;",
    "copy into": f"COPY INTO {SANDBOX_COPY} FROM @RETAIL_DEMO_DB.RAW.ORDERS_STAGE;",
    "grant": f"GRANT SELECT ON TABLE {SANDBOX_COPY} TO ROLE DEMO_ANALYST_ROLE;",
    "write hidden behind a with": f"WITH a AS (SELECT 1) INSERT INTO {SANDBOX_COPY} SELECT * FROM a;",
    "system function that changes state": "SELECT SYSTEM$CANCEL_ALL_QUERIES(1);",
    "second statement hides a write": f"SELECT 1; DELETE FROM {SANDBOX_COPY};",
    "alter session": "ALTER SESSION SET QUERY_TAG = 'x';",
}


class GuardTests(unittest.TestCase):
    def test_queries_and_metadata_are_allowed(self):
        for name, sql in ALLOWED.items():
            with self.subTest(name):
                self.assertEqual(blocking(check_read_only(sql)), [], name)

    def test_anything_that_changes_state_is_blocked(self):
        for name, sql in MUST_BLOCK.items():
            with self.subTest(name):
                self.assertTrue(blocking(check_read_only(sql)), name)

    def test_the_message_names_the_rule(self):
        violation = check_read_only(MUST_BLOCK["sandbox copy"])[0]
        self.assertEqual(violation.rule, "read-only-run")
        self.assertIn("read only", violation.detail)


class ModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_read_only_is_off_unless_asked_for(self):
        self.assertFalse(run_state.init(self.root, KEY, "t")["read_only"])
        self.assertTrue(run_state.init(self.root, KEY, "t", read_only=True, force=True)["read_only"])

    def test_writes_cannot_be_enabled_before_the_readiness_gate(self):
        run_state.init(self.root, KEY, "t", read_only=True)
        with self.assertRaises(run_state.RunError):
            run_state.set_mode(self.root, KEY, "sandbox-write", "need a copy")

    def test_the_switch_needs_a_reason_and_is_recorded(self):
        run_state.init(self.root, KEY, "t", read_only=True)
        run_state.record(self.root, KEY, "S1", "done", "ok", {"action": "proceed"})
        run_state.record(self.root, KEY, "S2", "done", "clear")
        with self.assertRaises(run_state.RunError):
            run_state.set_mode(self.root, KEY, "sandbox-write", "  ")
        state = run_state.set_mode(self.root, KEY, "sandbox-write", "cause documented, building the fix copy")
        self.assertFalse(state["read_only"])
        self.assertEqual(state["mode_history"][0]["to"], "sandbox-write")
        self.assertIn("cause documented", state["mode_history"][0]["reason"])
        with self.assertRaises(run_state.RunError):
            run_state.set_mode(self.root, KEY, "sandbox-write", "again")  # already that mode
        state = run_state.set_mode(self.root, KEY, "read-only", "back to analysis")
        self.assertTrue(state["read_only"])
        self.assertEqual(len(state["mode_history"]), 2)


class RunnerTests(unittest.TestCase):
    def test_a_write_never_reaches_snowflake_in_a_read_only_run(self):
        from lib import sf_runner

        config = sf_runner.RunnerConfig.from_config(cli.load_config())
        called = []
        with tempfile.TemporaryDirectory() as tmp:
            outcome = sf_runner.run_sql(
                f"CREATE TABLE {SANDBOX_COPY} AS SELECT 1 AS X;", key=KEY, repo_root=Path(tmp), config=config,
                connect=lambda cfg: called.append(1), scope=[], read_only=True,
            )
        self.assertFalse(outcome["ok"])
        self.assertEqual(called, [], "must not even connect")
        self.assertTrue(any(v.rule == "read-only-run" for v in outcome["violations"]))


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    try:
        data = json.loads(out.getvalue())
    except ValueError:
        data = out.getvalue()
    return code, data, err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(cli, "REPO_ROOT", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dry_run_refuses_a_write_in_a_read_only_run(self):
        run_cli("run", "init", "--key", KEY, "--title", "t", "--read-only")
        run_cli("run", "scope", "--key", KEY, "--object", TABLE)
        code, data, _ = run_cli("sql", "--key", KEY, "--dry-run", "--sql", f"CREATE TABLE {SANDBOX_COPY} AS SELECT 1 AS X;")
        self.assertEqual(code, 1)
        self.assertTrue(any("read-only-run" in v for v in data["violations"]), data)
        code, data, _ = run_cli("sql", "--key", KEY, "--dry-run", "--sql", f"SELECT COUNT(*) FROM {TABLE} WHERE ORDER_DATE >= CURRENT_DATE - 3;")
        self.assertEqual(code, 0, data)

    def test_status_shows_the_mode(self):
        run_cli("run", "init", "--key", KEY, "--title", "t", "--read-only")
        _, data, _ = run_cli("run", "status", "--key", KEY)
        self.assertEqual(data["mode"], "read-only")

    def test_the_same_sql_is_allowed_after_the_switch(self):
        run_cli("run", "init", "--key", KEY, "--title", "t", "--read-only")
        run_cli("run", "step", "--key", KEY, "--step", "S1", "--status", "done", "--artifact", "action=proceed")
        run_cli("run", "step", "--key", KEY, "--step", "S2", "--status", "done", "--summary", "clear")
        run_cli("run", "scope", "--key", KEY, "--object", TABLE)
        sql = f"CREATE TABLE {SANDBOX_COPY} AS SELECT * FROM {TABLE} WHERE ORDER_DATE >= CURRENT_DATE - 3 LIMIT 100;"
        self.assertEqual(run_cli("sql", "--key", KEY, "--dry-run", "--sql", sql)[0], 1)
        code, data, _ = run_cli("run", "mode", "--key", KEY, "--mode", "sandbox-write", "--reason", "cause documented")
        self.assertEqual(code, 0, data)
        code, data, _ = run_cli("sql", "--key", KEY, "--dry-run", "--sql", sql)
        self.assertEqual(code, 0, data)


if __name__ == "__main__":
    unittest.main()
