import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.config import load_config  # noqa: E402
from lib.hook_rules import evaluate_mcp, evaluate_shell  # noqa: E402

CFG = load_config()
PROD = "RETAIL_DEMO_DB.CURATED.ORDERS_CLEAN"
ROOT = Path(__file__).resolve().parents[2]


def shell(cmd, branch="demo/RETAIL-1-x", cwd=None):
    return evaluate_shell(cmd, cwd=cwd, config=CFG, current_branch=lambda _cwd: branch)


class ShellRuleTests(unittest.TestCase):
    def test_snow_cli_write_to_prod_is_blocked(self):
        self.assertFalse(shell(f'snow sql -q "DELETE FROM {PROD} WHERE ID = 1"').allowed)
        self.assertFalse(shell(f"snowsql -q 'TRUNCATE TABLE {PROD}'").allowed)

    def test_snow_cli_read_and_tos_write_allowed(self):
        self.assertTrue(shell(f'snow sql -q "SELECT COUNT(*) FROM {PROD}"').allowed)
        self.assertTrue(shell('snow sql -q "DELETE FROM RETAIL_DEMO_DB.SANDBOX.ORDERS_CLEAN WHERE ID = 1"').allowed)

    def test_sql_in_file_is_scanned_only_for_snow_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.snowql"
            bad.write_text(f"DELETE FROM {PROD};", encoding="utf-8")
            self.assertFalse(shell(f'snow sql -f "{bad}"').allowed)
            self.assertTrue(shell(f'git add "{bad}"').allowed)
            self.assertTrue(shell(f'Get-Content "{bad}"').allowed)

    def test_sql_embedded_in_another_program_is_scanned(self):
        cmd = f"python -c \"cur.execute('DELETE FROM {PROD} WHERE 1=1')\""
        self.assertFalse(shell(cmd).allowed)

    def test_role_flag(self):
        self.assertFalse(shell('snow sql --role ACCOUNTADMIN -q "SELECT 1"').allowed)
        self.assertFalse(shell('snowsql -r DEMO_ETL_ROLE -q "SELECT 1"').allowed)
        self.assertTrue(shell('snow sql --role DEMO_AGENT_ROLE -q "SELECT 1"').allowed)
        self.assertTrue(shell("rm -r build").allowed)  # -r on a non-Snowflake command is not a role

    def test_push_to_protected_branches(self):
        for cmd in (
            "git push origin main",
            "git push origin main",
            "git push origin HEAD:main",
            "git push origin +main",
            "git push origin refs/heads/main",
            "git push --force origin demo/RETAIL-1-x",
            "git push --force-with-lease origin demo/RETAIL-1-x",
            "git push --all origin",
            "git push --delete origin main",
            "git -C repo push origin main",
        ):
            self.assertFalse(shell(cmd).allowed, cmd)

    def test_push_feature_branch_allowed(self):
        self.assertTrue(shell("git push -u origin demo/RETAIL-1-x").allowed)
        self.assertTrue(shell("git push").allowed)  # current branch is a feature branch

    def test_bare_push_from_protected_branch_blocked(self):
        self.assertFalse(shell("git push", branch="main").allowed)
        self.assertFalse(shell("git push origin", branch="main").allowed)

    def test_commit_on_protected_branch_blocked(self):
        self.assertFalse(shell('git commit -m "x"', branch="main").allowed)
        self.assertTrue(shell('git commit -m "x"', branch="demo/RETAIL-1-x").allowed)

    def test_chained_command_still_checked(self):
        self.assertFalse(shell("git add . && git commit -m x && git push origin main").allowed)

    def test_gh_merge_approve_and_draft(self):
        self.assertFalse(shell("gh pr merge 12 --squash").allowed)
        self.assertFalse(shell("gh pr review 12 --approve").allowed)
        self.assertFalse(shell("gh api -X PUT repos/o/r/pulls/1/merge").allowed)
        self.assertFalse(shell('gh pr create --title "x" --body "y"').allowed)
        self.assertTrue(shell('gh pr create --draft --title "x" --body "y"').allowed)
        self.assertTrue(shell("gh pr view 12").allowed)

    def test_ordinary_commands_pass(self):
        for cmd in ("git status", "git log --oneline -5", "python -m unittest", "rg CURATED ETL", "ls"):
            self.assertTrue(shell(cmd).allowed, cmd)


class McpRuleTests(unittest.TestCase):
    def mcp(self, tool, args):
        return evaluate_mcp({"tool_name": tool, "tool_input": json.dumps(args)}, config=CFG)

    def test_github_rules(self):
        self.assertFalse(self.mcp("merge_pull_request", {"pullNumber": 1}).allowed)
        self.assertFalse(self.mcp("push_files", {"branch": "main", "files": []}).allowed)
        self.assertFalse(self.mcp("create_or_update_file", {"branch": "main", "path": "a"}).allowed)
        self.assertTrue(self.mcp("create_or_update_file", {"branch": "demo/RETAIL-1-x", "path": "a"}).allowed)
        self.assertFalse(self.mcp("create_pull_request", {"title": "t", "head": "h", "base": "main"}).allowed)
        self.assertFalse(self.mcp("create_pull_request", {"title": "t", "draft": False}).allowed)
        self.assertTrue(self.mcp("create_pull_request", {"title": "t", "draft": True}).allowed)
        self.assertFalse(self.mcp("pull_request_review_write", {"method": "create", "event": "APPROVE"}).allowed)
        self.assertTrue(self.mcp("pull_request_read", {"pullNumber": 1}).allowed)

    def test_jira_transition_to_done_blocked(self):
        self.assertFalse(self.mcp("jira_transition_issue", {"issue": "RETAIL-1", "transition": "Done"}).allowed)
        self.assertTrue(self.mcp("jira_transition_issue", {"issue": "RETAIL-1", "transition": "In Review"}).allowed)
        self.assertTrue(self.mcp("jira_add_comment", {"issue": "RETAIL-1", "body": "PR opened"}).allowed)

    def test_snowflake_mcp_sql_is_guarded(self):
        self.assertFalse(self.mcp("snowflake_run_query", {"sql": f"DELETE FROM {PROD}"}).allowed)
        self.assertFalse(self.mcp("run_sql", {"query": f"INSERT INTO {PROD} SELECT 1"}).allowed)
        self.assertTrue(self.mcp("run_sql", {"query": f"SELECT COUNT(*) FROM {PROD}"}).allowed)

    def test_payload_shapes(self):
        # tool_input already an object, tool name under a different key
        decision = evaluate_mcp({"toolName": "merge_pull_request", "arguments": {"x": 1}}, config=CFG)
        self.assertFalse(decision.allowed)



if __name__ == "__main__":
    unittest.main()
