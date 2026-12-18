import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "cli.py"
sys.path.insert(0, str(CLI.parent))
import cli as cli_mod  # noqa: E402


def run(*args, stdin=None):
    proc = subprocess.run([sys.executable, str(CLI), *args], input=stdin, capture_output=True, text=True, timeout=60)
    return proc.returncode, proc.stdout, proc.stderr


class EnvLoadTests(unittest.TestCase):
    def test_fills_only_empty_names_and_ignores_comments(self):
        env = {"DEMO_JIRA_URL": "already"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("# note\nDEMO_JIRA_URL=from-file\nDEMO_JIRA_EMAIL=a@b.c\n\nNOT_A_VALUE\n", encoding="utf-8")
            cli_mod.load_demo_env(env, path)
        self.assertEqual(env["DEMO_JIRA_URL"], "already")
        self.assertEqual(env["DEMO_JIRA_EMAIL"], "a@b.c")


class CliTests(unittest.TestCase):
    def test_branch(self):
        code, out, _ = run("branch", "--key", "demo_5600", "--title", "Fix duplicate rows in ORDERS_CLEAN")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "demo/DEMO-5600-fix-duplicate-rows-in-orders-clean")

    def test_guard_exit_codes(self):
        bad = "DELETE FROM RETAIL_DEMO_DB.CURATED.ORDERS_CLEAN WHERE 1=1;"
        code, out, _ = run("guard", "--sql", bad)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)[0]["rule"], "delete")
        code, out, _ = run("guard", "--sql", "SELECT COUNT(*) FROM RETAIL_DEMO_DB.CURATED.ORDERS_CLEAN;")
        self.assertEqual((code, json.loads(out)), (0, []))
        code, _, _ = run("guard", "--file", "-", stdin=bad)
        self.assertEqual(code, 1)

    def test_handled(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "run.json"
            data.write_text(json.dumps({"branches": ["demo/DEMO_5589_pipeline"], "commits": []}), encoding="utf-8")
            code, out, _ = run("handled", "--key", "DEMO-5589", "--input", str(data))
            self.assertTrue(json.loads(out)["handled"])
            code, out, _ = run("handled", "--key", "DEMO-9999", "--input", str(data))
            self.assertFalse(json.loads(out)["handled"])

    def test_checks_on_explicit_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)).mkdir(exist_ok=True)
        code, out, _ = run("checks", "--files", "automation/config/automation.json")
        self.assertEqual(code, 0)
        self.assertIsInstance(json.loads(out), list)


if __name__ == "__main__":
    unittest.main()
