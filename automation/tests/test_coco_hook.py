import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.hook_rules import evaluate_coco_tool  # noqa: E402

HOOK = Path(__file__).resolve().parents[2] / ".cortex" / "hooks" / "guard_coco.py"
SETTINGS = Path(__file__).resolve().parents[2] / ".cortex" / "settings.json"


def allowed(tool, tool_input=None):
    return evaluate_coco_tool(tool, tool_input or {}).allowed


def bash(command, branch="demo/DEMO-1-fix"):
    """The hook asks git for the current branch; pin it so the result does not depend on this checkout."""
    with mock.patch("lib.hook_rules.subprocess.run", return_value=SimpleNamespace(stdout=branch + "\n")):
        return evaluate_coco_tool("bash", {"command": command})


class SqlToolTests(unittest.TestCase):
    def test_the_built_in_sql_tool_is_blocked_on_both_surfaces(self):
        for name in ("sql_execute", "snowflake_sql_execute", "execute_sql"):
            decision = evaluate_coco_tool(name, {"sql": "SELECT 1"})
            self.assertFalse(decision.allowed, name)
            self.assertIn("cli.py sql", decision.reasons[0])


class BashTests(unittest.TestCase):
    def test_the_sanctioned_commands_are_allowed(self):
        for command in (
            "python automation/cli.py pr-create --key DEMO-1 --title x --body-file pr.md",
            "python automation/cli.py jira activity --key DEMO-1 --apply",
            "python automation/cli.py run step --key DEMO-1 --step S1 --status done",
            "git fetch origin main",
            "git switch -c demo/DEMO-1-fix origin/main",
            "git status --porcelain",
            "git commit -m \"DEMO-1: fix\"",
            "python -m unittest discover -s automation/tests",
            "pip install snowflake-connector-python",
        ):
            self.assertTrue(bash(command).allowed, command)

    def test_raw_push_and_pr_creation_are_blocked(self):
        self.assertFalse(bash("git push -u origin demo/DEMO-1-fix").allowed)
        self.assertFalse(bash("gh pr create --draft --title x --body y").allowed)
        self.assertFalse(bash("git push origin main").allowed)

    def test_protected_branch_and_merge_rules_still_apply(self):
        self.assertFalse(bash("gh pr merge 12 --squash").allowed)
        self.assertFalse(bash("git push --force origin demo/x").allowed)

    def test_direct_snowflake_clients_are_blocked(self):
        self.assertFalse(bash("snowsql -q \"select 1\"").allowed)
        self.assertFalse(bash("snow sql -q \"select 1\"").allowed)
        self.assertFalse(bash("python -c \"import snowflake.connector as c; c.connect()\"").allowed)

    def test_prod_sql_in_a_command_is_blocked(self):
        self.assertFalse(bash("python helper.py \"DELETE FROM RETAIL_DEMO_DB.STAGING.T1 WHERE 1=1\"").allowed)

    def test_run_state_files_cannot_be_edited_by_hand_but_sql_scripts_can_be_written(self):
        self.assertFalse(bash("echo {} > .automation/runs/DEMO-1/state.json").allowed)
        self.assertFalse(bash("Remove-Item .automation/runs/DEMO-1/statements.jsonl").allowed)
        self.assertTrue(bash("cat .automation/runs/DEMO-1/state.json").allowed)
        self.assertTrue(bash("python automation/cli.py sql --key DEMO-1 --file .automation/runs/DEMO-1/s5.sql --dry-run").allowed)


class RenamedToolTests(unittest.TestCase):
    def test_a_differently_named_shell_tool_is_still_a_shell(self):
        for name in ("run_shell_command", "execute_command", "terminal_exec", "Bash"):
            self.assertFalse(allowed(name, {"command": "git push --dry-run origin HEAD"}), name)
            self.assertFalse(allowed(name, {"command": "gh pr create --title x"}), name)
            self.assertTrue(allowed(name, {"command": "git status"}), name)

    def test_unknown_writer_tools_cannot_touch_the_run_state_but_readers_can(self):
        path = ".automation/runs/DEMO-1/state.json"
        self.assertFalse(allowed("create_file", {"path": path, "content": "{}"}))
        self.assertFalse(allowed("replace_in_file", {"file_path": path}))
        self.assertTrue(allowed("read_file", {"path": path}))
        self.assertTrue(allowed("create_file", {"path": ".automation/runs/DEMO-1/v.sql", "content": "select 1"}))


class EditTests(unittest.TestCase):
    def test_state_files_are_protected_but_other_files_are_not(self):
        self.assertFalse(allowed("write", {"file_path": ".automation/runs/DEMO-1/state.json", "content": "{}"}))
        self.assertFalse(allowed("edit", {"path": "C:\\r\\.automation\\runs\\DEMO-1\\statements.jsonl"}))
        self.assertTrue(allowed("write", {"file_path": ".automation/runs/DEMO-1/s5.sql", "content": "select 1;"}))
        self.assertTrue(allowed("edit", {"file_path": "ETL/x/proc.snowql"}))


class McpTests(unittest.TestCase):
    def test_read_tools_pass_and_write_tools_do_not(self):
        for name in ("mcp__jira__jira_search", "mcp__jira__jira_get_issue", "mcp__jira__jira_get_link_types",
                     "mcp__jira__jira_get_transitions", "mcp__jira__jira_search_assignable_users",
                     "mcp__github__get_file_contents", "mcp__github__list_pull_requests",
                     "mcp__github__pull_request_read", "mcp__github__search_code"):
            self.assertTrue(allowed(name), name)
        for name in ("mcp__github__merge_pull_request", "mcp__github__push_files", "mcp__github__create_pull_request",
                     "mcp__github__pull_request_review_write", "mcp__github__add_issue_comment",
                     "mcp__jira__jira_transition_issue", "mcp__jira__jira_add_comment", "mcp__jira__jira_update_issue"):
            self.assertFalse(allowed(name), name)


class HookScriptTests(unittest.TestCase):
    def run_hook(self, payload):
        proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, timeout=60, env={**os.environ, "COCO_HOOK_NO_LOG": "1"})
        return proc.returncode, proc.stdout

    def test_allow_exits_zero_and_block_exits_two_with_a_reason(self):
        code, out = self.run_hook({"tool_name": "bash", "tool_input": {"command": "git status"}})
        self.assertEqual((code, json.loads(out)["decision"]), (0, "allow"))
        code, out = self.run_hook({"tool_name": "sql_execute", "tool_input": {"sql": "select 1"}})
        self.assertEqual(code, 2)
        self.assertIn("cli.py sql", json.loads(out)["reason"])

    def test_garbage_input_blocks_rather_than_allows(self):
        proc = subprocess.run([sys.executable, str(HOOK)], input="{not json", capture_output=True, text=True, timeout=60, env={**os.environ, "COCO_HOOK_NO_LOG": "1"})
        self.assertEqual(proc.returncode, 2)

    def test_the_settings_file_registers_the_hook_for_the_right_tools(self):
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        entry = settings["hooks"]["PreToolUse"][0]
        # Match every tool: a matcher that names no real tool never fires and CoCo reports no error
        # (the Desktop shell tool is not necessarily called "bash").
        self.assertEqual(entry["matcher"], ".*")
        # CoCo only blocks on exit code 2, so a launcher that cannot start (the Windows Store python
        # stub) would let everything through. Several launchers are registered; any one that works blocks.
        commands = [h["command"] for h in entry["hooks"]]
        self.assertEqual(commands, ["py -3 .cortex/hooks/guard_coco.py", "python3 .cortex/hooks/guard_coco.py", "python .cortex/hooks/guard_coco.py"])

    def test_the_hook_logs_that_it_fired_without_recording_the_command(self):
        import tempfile, shutil
        secret = "echo SECRET-TOKEN-12345 && git push --dry-run"
        log = HOOK.parents[2] / ".automation" / "coco_hook.log"
        before = log.read_text(encoding="utf-8") if log.exists() else ""
        proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"tool_name": "bash", "tool_input": {"command": secret}}),
                              capture_output=True, text=True, timeout=60, env={k: v for k, v in os.environ.items() if k != "COCO_HOOK_NO_LOG"})
        self.assertEqual(proc.returncode, 2)
        added = log.read_text(encoding="utf-8")[len(before):]
        self.assertIn('"verdict": "block"', added)
        self.assertNotIn("SECRET-TOKEN", added)
        log.write_text(before, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
