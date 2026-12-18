import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.pr_helper import PrError, _default_runner, create_draft_pr, demo_auth_env, plan  # noqa: E402

_BODY = Path(tempfile.mkdtemp()) / "pr.md"
_BODY.write_text("body", encoding="utf-8")

ARGS = dict(repo="example-user/ticket-to-pr-demo", base="main", branch="demo/DEMO-9-fix", protected=["main", "master"], key="DEMO-9", title="Fix it", body_file=str(_BODY))


class Fake:
    def __init__(self, status="", fail_on=None, pr_output="https://github.com/example-user/ticket-to-pr-demo/pull/77\n"):
        self.calls, self.status, self.fail_on, self.pr_output = [], status, fail_on, pr_output

    def __call__(self, command):
        self.calls.append(command)
        if command[:2] == ["git", "status"]:
            return 0, self.status
        if self.fail_on and command[0] == self.fail_on:
            return 1, "denied"
        return 0, self.pr_output if command[0] == "gh" else ""


class AuthEnvTests(unittest.TestCase):
    def test_the_token_is_not_part_of_the_command(self):
        env = demo_auth_env("demo-token-value", {})
        commands = [" ".join(c) for c in plan(**ARGS)]
        self.assertNotIn("demo-token-value", " ".join(commands))
        self.assertEqual(env["GH_TOKEN"], "demo-token-value")
        self.assertEqual(env["GIT_CONFIG_VALUE_1"], "")
        self.assertTrue(env["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic "))


class PlanTests(unittest.TestCase):
    def test_pr_is_always_a_draft_into_the_base_and_only_the_ticket_branch_is_pushed(self):
        push, pr = plan(**ARGS)
        self.assertEqual(push, ["git", "push", "-u", "origin", "demo/DEMO-9-fix"])
        self.assertIn("--draft", pr)
        self.assertEqual(pr[pr.index("--base") + 1], "main")
        self.assertNotIn("--force", push)
        self.assertNotIn("-f", push)

    def test_title_gets_the_key_prefix_once(self):
        self.assertEqual(plan(**ARGS)[1][plan(**ARGS)[1].index("--title") + 1], "[DEMO-9] Fix it")
        titled = plan(**{**ARGS, "title": "[DEMO-9] Fix it"})[1]
        self.assertEqual(titled[titled.index("--title") + 1], "[DEMO-9] Fix it")

    def test_validation_failed_prefix_is_kept(self):
        pr = plan(**{**ARGS, "title": "[VALIDATION FAILED] Fix it"})[1]
        self.assertEqual(pr[pr.index("--title") + 1], "[VALIDATION FAILED] Fix it")

    def test_protected_branch_is_refused(self):
        with self.assertRaises(PrError):
            plan(**{**ARGS, "branch": "main"})

    def test_odd_branch_or_base_names_are_refused(self):
        for bad in ("a b", "a;rm -rf", "a$(x)", ""):
            with self.assertRaises(PrError):
                plan(**{**ARGS, "branch": bad})
            with self.assertRaises(PrError):
                plan(**{**ARGS, "base": bad})


class CreateTests(unittest.TestCase):
    def test_dry_run_runs_nothing(self):
        fake = Fake()
        result = create_draft_pr(**ARGS, runner=fake)
        self.assertTrue(result["dry_run"])
        self.assertEqual(fake.calls, [])
        self.assertTrue(any("--draft" in c for c in result["commands"]))

    def test_uncommitted_changes_are_refused(self):
        with self.assertRaises(PrError):
            create_draft_pr(**ARGS, apply=True, runner=Fake(status=" M file.sql"))

    def test_success_returns_the_pr_url(self):
        fake = Fake()
        result = create_draft_pr(**ARGS, apply=True, runner=fake)
        self.assertEqual(result["pr_url"], "https://github.com/example-user/ticket-to-pr-demo/pull/77")
        self.assertEqual([c[0] for c in fake.calls], ["git", "git", "gh"])

    def test_push_failure_stops_before_the_pr(self):
        calls = []

        def runner(command):
            calls.append(command)
            if command[:2] == ["git", "status"]:
                return 0, ""
            if command[:2] == ["git", "push"]:
                return 1, "denied"
            return 0, ""

        with self.assertRaises(PrError):
            create_draft_pr(**ARGS, apply=True, runner=runner)
        self.assertFalse(any(c[0] == "gh" for c in calls))

    def test_no_url_in_the_output_is_reported_not_invented(self):
        result = create_draft_pr(**ARGS, apply=True, runner=Fake(pr_output="created something"))
        self.assertIsNone(result["pr_url"])
        self.assertIn("no PR URL", result["warning"])

    def test_missing_body_file_is_refused_even_in_a_dry_run(self):
        with self.assertRaises(PrError):
            create_draft_pr(**{**ARGS, "body_file": str(_BODY) + ".missing"}, runner=Fake())

    def test_a_missing_program_is_reported_cleanly(self):
        code, text = _default_runner(["definitely-not-a-real-program-xyz", "--version"])
        self.assertEqual(code, 127)
        self.assertIn("not installed", text)


if __name__ == "__main__":
    unittest.main()
