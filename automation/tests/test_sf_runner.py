import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import run_state  # noqa: E402
from lib.sf_runner import RunnerConfig, RunnerError, needs_cost_check, run_sql, split_for_execution, statement_kind, statement_log_markdown  # noqa: E402

KEY = "DEMO-60"
ROLE = "DEMO_AGENT_ROLE"
CFG = RunnerConfig(role=ROLE, warehouse="DEMO_AGENT_WH", database="RETAIL_DEMO_DB", max_rows=3, preview_rows=2, prod_read_max_bytes=1000)

TOS = "RETAIL_DEMO_DB.SANDBOX.T1"
PROD = "RETAIL_DEMO_DB.STAGING.T1"


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rows = []
        self.description = None
        self.rowcount = -1
        self.sfqid = "qid-1"

    def execute(self, sql):
        self.conn.executed.append(sql)
        self.rows, self.description, self.rowcount = self.conn.respond(sql)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchmany(self, n):
        return self.rows[:n]


class FakeConn:
    def __init__(self, role=ROLE, explain_bytes=100, fail_on=None, rows=None):
        self.role, self.explain_bytes, self.fail_on, self.rows = role, explain_bytes, fail_on, rows or [("a",), ("b",)]
        self.executed, self.closed = [], False

    def cursor(self):
        return FakeCursor(self)

    def close(self):
        self.closed = True

    def respond(self, sql):
        if sql == "SELECT CURRENT_ROLE()":
            return [(self.role,)], [("CURRENT_ROLE()",)], 1
        if sql.startswith("EXPLAIN USING JSON"):
            if self.explain_bytes is None:
                raise RuntimeError("cannot explain")
            return [(json.dumps({"GlobalStats": {"bytesAssigned": self.explain_bytes}}),)], None, 1
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("boom")
        if sql.lstrip().upper().startswith(("SELECT", "SHOW")):
            return self.rows, [("C1",)], len(self.rows)
        return [], None, 7


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def run_script(self, sql, conn=None, **kw):
        conn = conn or FakeConn()

        def connect(config):
            self.connected = True
            return conn

        self.connected = False
        self.conn = conn
        return run_sql(sql, key=KEY, repo_root=self.root, config=CFG, connect=connect, run_id="r-1", **kw)

    def log(self):
        return run_state.read_statements(self.root, KEY)


class SplitTests(unittest.TestCase):
    def test_semicolons_inside_dollar_bodies_and_quotes_do_not_split(self):
        sql = "CREATE PROCEDURE p() RETURNS STRING LANGUAGE SQL AS $$ BEGIN SELECT 1; SELECT 2; END; $$; SELECT 'a;b'; -- c;\nSELECT 3;"
        pieces = split_for_execution(sql)
        self.assertEqual(len(pieces), 3)
        self.assertIn("SELECT 2;", pieces[0])
        self.assertEqual(pieces[1], "SELECT 'a;b'")
        self.assertEqual(pieces[2], "SELECT 3")

    def test_escaped_quote_is_kept(self):
        self.assertEqual(split_for_execution("SELECT 'it''s; fine'; SELECT 2;"), ["SELECT 'it''s; fine'", "SELECT 2"])

    def test_a_byte_order_mark_does_not_end_up_in_the_statement(self):
        pieces = split_for_execution("\ufeffSHOW GRANTS TO ROLE R;\nSELECT 1;")
        self.assertEqual(pieces, ["SHOW GRANTS TO ROLE R", "SELECT 1"])

    def test_kind(self):
        self.assertEqual(statement_kind("  select 1"), "SELECT")
        self.assertEqual(statement_kind("(WITH x AS (SELECT 1) SELECT * FROM x)"), "WITH")


class GuardIsPartOfExecution(Base):
    def test_a_prod_write_never_reaches_snowflake(self):
        outcome = self.run_script(f"DELETE FROM {PROD} WHERE 1=1;")
        self.assertFalse(outcome["ok"])
        self.assertFalse(self.connected)
        self.assertEqual(self.log()[0]["status"], "blocked")

    def test_one_blocked_statement_stops_the_whole_script(self):
        outcome = self.run_script(f"SELECT 1 FROM {TOS} LIMIT 1; TRUNCATE TABLE {PROD};")
        self.assertFalse(outcome["ok"])
        self.assertFalse(self.connected)

    def test_unbounded_prod_read_is_blocked(self):
        self.assertFalse(self.run_script(f"SELECT * FROM {PROD};")["ok"])
        self.assertFalse(self.connected)

    def test_role_switch_is_blocked(self):
        self.assertFalse(self.run_script("USE ROLE ACCOUNTADMIN;")["ok"])
        self.assertFalse(self.connected)


class SessionTests(Base):
    def test_wrong_session_role_refuses_everything(self):
        with self.assertRaises(RunnerError):
            self.run_script(f"SELECT 1 FROM {TOS} LIMIT 1;", conn=FakeConn(role="SYSADMIN"))
        self.assertFalse(any("SELECT 1" in s for s in self.conn.executed))
        self.assertTrue(self.conn.closed)

    def test_secondary_roles_off_timeout_and_tag_are_set_before_any_statement(self):
        self.run_script(f"SELECT 1 FROM {TOS} LIMIT 1;")
        executed = self.conn.executed
        self.assertEqual(executed[1], "USE SECONDARY ROLES NONE")
        self.assertIn("STATEMENT_TIMEOUT_IN_SECONDS = 300", executed[2])
        self.assertIn("demo:DEMO-60:r-1", executed[2])
        self.assertTrue(self.conn.closed)


class ExecutionTests(Base):
    def test_a_stg_write_and_a_bounded_prod_read_run_and_are_logged(self):
        sql = f"CREATE TABLE {TOS} AS SELECT * FROM {PROD} WHERE LOAD_DATE >= DATEADD(day,-7,CURRENT_DATE());"
        outcome = self.run_script(sql)
        self.assertTrue(outcome["ok"], outcome["results"])
        record = self.log()[0]
        self.assertEqual(record["status"], "ok")
        self.assertTrue(record["touches_prod"])
        self.assertIn("SANDBOX", record["schemas"])
        self.assertIn("STAGING", record["schemas"])

    def test_prod_select_above_the_byte_cap_is_refused_and_not_run(self):
        sql = f"SELECT C FROM {PROD} WHERE LOAD_DATE >= '2026-12-01';"
        outcome = self.run_script(sql, conn=FakeConn(explain_bytes=10_000))
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["results"][0].status, "refused")
        self.assertFalse(any(s.startswith("SELECT C FROM") for s in self.conn.executed))

    def test_prod_select_that_cannot_be_costed_is_refused(self):
        sql = f"SELECT C FROM {PROD} WHERE LOAD_DATE >= '2026-12-01';"
        outcome = self.run_script(sql, conn=FakeConn(explain_bytes=None))
        self.assertEqual(outcome["results"][0].status, "refused")

    def test_prod_select_under_the_cap_runs(self):
        sql = f"SELECT C FROM {PROD} WHERE LOAD_DATE >= '2026-12-01';"
        self.assertTrue(self.run_script(sql, conn=FakeConn(explain_bytes=500))["ok"])

    def test_error_stops_the_script_and_is_logged(self):
        outcome = self.run_script(f"SELECT 1 FROM {TOS} LIMIT 1; SELECT 2 FROM {TOS} LIMIT 1; SELECT 3 FROM {TOS} LIMIT 1;", conn=FakeConn(fail_on="SELECT 2"))
        self.assertFalse(outcome["ok"])
        self.assertEqual([r["status"] for r in self.log()], ["ok", "error"])
        self.assertFalse(any("SELECT 3" in s for s in self.conn.executed))

    def test_rows_are_capped_and_the_log_never_contains_row_content(self):
        rows = [("secret-1",), ("secret-2",), ("secret-3",), ("secret-4",), ("secret-5",)]
        outcome = self.run_script(f"SELECT C FROM {TOS} LIMIT 10;", conn=FakeConn(rows=rows))
        result = outcome["results"][0]
        self.assertEqual(result.rows, 3)
        self.assertIn("truncated", result.detail)
        self.assertEqual(len(result.preview), 2)
        raw = (self.root / ".automation" / "runs" / KEY / "statements.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("secret", raw)

    def test_connection_is_closed_even_on_error(self):
        self.run_script(f"SELECT 1 FROM {TOS} LIMIT 1;", conn=FakeConn(fail_on="SELECT 1"))
        self.assertTrue(self.conn.closed)

    def test_ctas_from_prod_is_costed_and_refused_over_the_cap(self):
        sql = f"CREATE TABLE {TOS} AS SELECT * FROM {PROD} WHERE LOAD_DATE >= '2026-12-01';"
        outcome = self.run_script(sql, conn=FakeConn(explain_bytes=10_000))
        self.assertEqual(outcome["results"][0].status, "refused")
        self.assertFalse(any(s.startswith("CREATE TABLE") for s in self.conn.executed))

    def test_insert_select_from_prod_that_cannot_be_costed_is_refused(self):
        sql = f"INSERT INTO {TOS} SELECT * FROM {PROD} WHERE LOAD_DATE >= '2026-12-01';"
        outcome = self.run_script(sql, conn=FakeConn(explain_bytes=None))
        self.assertEqual(outcome["results"][0].status, "refused")

    def test_connection_failure_is_a_runner_error_not_a_traceback(self):
        def boom(config):
            raise OSError("browser login cancelled")

        with self.assertRaises(RunnerError):
            run_sql(f"SELECT 1 FROM {TOS} LIMIT 1;", key=KEY, repo_root=self.root, config=CFG, connect=boom)

    def test_call_returns_its_result_row(self):
        conn = FakeConn()
        orig = conn.respond
        conn.respond = lambda sql: ([("OK 5 rows",)], [("RESULT",)], 1) if sql.startswith("CALL") else orig(sql)
        outcome = self.run_script(f"CALL {TOS.rsplit('.', 1)[0]}.P1();", conn=conn)
        self.assertEqual(outcome["results"][0].preview, [["OK 5 rows"]])


class ScopedRunTests(Base):
    KEY_TABLE = "RETAIL_DEMO_DB.SANDBOX.T1_VALIDATION_DEMO_60"

    def test_a_shared_object_write_is_blocked_before_connecting(self):
        outcome = self.run_script(f"INSERT INTO {TOS} VALUES (1);", scope=[])
        self.assertFalse(outcome["ok"])
        self.assertFalse(self.connected)
        self.assertIn("scope-write", self.log()[0]["detail"])

    def test_a_prod_read_outside_the_scope_is_blocked_before_connecting(self):
        outcome = self.run_script(f"SELECT C FROM {PROD} WHERE LOAD_DATE >= '2026-12-01';", scope=[])
        self.assertFalse(outcome["ok"])
        self.assertFalse(self.connected)
        self.assertIn("scope-read", self.log()[0]["detail"])

    def test_the_same_read_runs_once_it_is_in_scope(self):
        outcome = self.run_script(f"SELECT C FROM {PROD} WHERE LOAD_DATE >= '2026-12-01';", scope=[PROD], conn=FakeConn(explain_bytes=10))
        self.assertTrue(outcome["ok"], outcome["results"])

    def test_without_a_scope_only_the_statement_guard_applies(self):
        self.assertTrue(self.run_script(f"INSERT INTO {TOS} VALUES (1);")["ok"])

    def test_created_and_dropped_objects_are_logged_for_cleanup(self):
        sql = (f"CREATE OR REPLACE TABLE {self.KEY_TABLE} AS SELECT 1 AS A;"
               f"DROP TABLE IF EXISTS RETAIL_DEMO_DB.SANDBOX.OLD_VALIDATION_DEMO_60;")
        self.assertTrue(self.run_script(sql, scope=[])["ok"])
        records = self.log()
        self.assertEqual(records[0]["created"], [f"TABLE {self.KEY_TABLE}"])
        self.assertEqual(records[1]["dropped"], ["TABLE RETAIL_DEMO_DB.SANDBOX.OLD_VALIDATION_DEMO_60"])


class CostCheckSelection(unittest.TestCase):
    def test_which_statements_are_costed(self):
        cases = [
            ("SELECT", "SELECT 1", True, True),
            ("INSERT", "INSERT INTO a SELECT * FROM b", True, True),
            ("MERGE", "MERGE INTO a USING b ON 1=1", True, True),
            ("CREATE", "CREATE OR REPLACE TRANSIENT TABLE a AS SELECT * FROM b", True, True),
            ("CREATE", "CREATE TABLE a AS (WITH x AS (SELECT 1) SELECT * FROM x)", True, True),
            ("CREATE", "CREATE OR REPLACE PROCEDURE p() RETURNS STRING LANGUAGE SQL AS $$ SELECT 1 $$", True, False),
            ("CREATE", "CREATE OR REPLACE VIEW v AS SELECT * FROM b", True, False),
            ("CREATE", "CREATE TABLE a (c INT)", True, False),
            ("SELECT", "SELECT 1", False, False),
            ("SHOW", "SHOW TABLES", True, False),
        ]
        for kind, sql, prod, expected in cases:
            self.assertEqual(needs_cost_check(kind, sql, prod), expected, sql)


class LogTableTests(unittest.TestCase):
    def test_rows_are_numbered_continuously_and_truncated(self):
        records = [{"seq": 1, "kind": "SELECT", "schemas": [], "touches_prod": False, "status": "ok", "rows": 2, "seconds": 0.1}] * 30
        text = statement_log_markdown(records, limit=25)
        self.assertEqual(len(re.findall(r"^\| \d+ \|", text, re.M)), 25)
        self.assertIn("5 further statements", text)
        self.assertIn("| 25 |", text)


if __name__ == "__main__":
    unittest.main()
