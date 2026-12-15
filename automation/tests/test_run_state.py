import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import run_state as rs  # noqa: E402
from lib.ticket_match import CLAIM_MARKER_RE, claim_state  # noqa: E402

KEY = "DEMO-50"
GOOD_FACTS = {
    "branch": "demo/DEMO-50-fix", "protected_branches": ["main", "master"], "branch_prefix": "demo",
    "review_doc_exists": True, "statements_logged": 3, "checks_blocking": [], "docs_findings": [],
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def start(self, **kw):
        return rs.init(self.root, KEY, "Fix it", **kw)

    def walk(self, upto, override=False):
        """Finish S1..upto in order."""
        for step in rs.STEPS[: rs.STEPS.index(upto) + 1]:
            artifacts = {"action": "proceed"} if step == "S1" else {}
            rs.record(self.root, KEY, step, "done", f"{step} ok", artifacts)


class InitTests(Base):
    def test_init_refuses_to_overwrite_a_run(self):
        self.start()
        with self.assertRaises(rs.RunError):
            self.start()
        self.assertEqual(self.start(force=True)["key"], KEY)

    def test_load_without_init_is_a_clear_error(self):
        with self.assertRaises(rs.RunError):
            rs.load(self.root, "NOPE-1")


class OrderTests(Base):
    def test_a_step_cannot_finish_before_the_one_it_needs(self):
        self.start()
        with self.assertRaises(rs.RunError):
            rs.record(self.root, KEY, "S4", "done", "jumped ahead")

    def test_steps_finish_in_order(self):
        self.start()
        self.walk("S7")
        self.assertEqual(rs.load(self.root, KEY)["steps"]["S7"]["status"], "done")

    def test_s1_skip_blocks_s2_unless_test_override(self):
        self.start()
        rs.record(self.root, KEY, "S1", "done", "skip", {"action": "skip"})
        self.assertTrue(rs.gate(rs.load(self.root, KEY), "S2"))
        rs.init(self.root, KEY, "Fix it", test_override=True, force=True)
        rs.record(self.root, KEY, "S1", "done", "skip but override", {"action": "skip"})
        self.assertEqual(rs.gate(rs.load(self.root, KEY), "S2"), [])

    def test_a_stopped_step_blocks_everything_after_it(self):
        self.start()
        rs.record(self.root, KEY, "S1", "done", "ok", {"action": "proceed"})
        rs.record(self.root, KEY, "S2", "stopped", "no acceptance criteria")
        problems = rs.gate(rs.load(self.root, KEY), "S3")
        self.assertTrue(any("S2" in p and "stopped" in p for p in problems))

    def test_validation_may_be_skipped_only_at_tier_3(self):
        self.start()
        self.walk("S4")
        rs.record(self.root, KEY, "S5", "skipped", "no Snowflake access", {"validation_tier": 1})
        self.assertTrue(rs.gate(rs.load(self.root, KEY), "S6"))
        rs.record(self.root, KEY, "S5", "skipped", "no Snowflake access", {"validation_tier": 3})
        self.assertEqual(rs.gate(rs.load(self.root, KEY), "S6"), [])


class PrGateTests(Base):
    def ready(self, tier=1):
        self.start()
        self.walk("S7")
        rs.record(self.root, KEY, "S5", "done", "validated", {"validation_tier": tier})
        return rs.load(self.root, KEY)

    def test_gate_passes_when_everything_holds(self):
        self.assertEqual(rs.gate(self.ready(), "S8", GOOD_FACTS), [])

    def test_protected_or_wrongly_named_branch_is_refused(self):
        state = self.ready()
        self.assertTrue(rs.gate(state, "S8", {**GOOD_FACTS, "branch": "main"}))
        self.assertTrue(rs.gate(state, "S8", {**GOOD_FACTS, "branch": "demo/OTHER-9-x"}))
        self.assertTrue(rs.gate(state, "S8", {**GOOD_FACTS, "branch": "DEMO-50-fix"}))

    def test_missing_review_document_is_refused(self):
        self.assertTrue(any("CODE_REVIEW" in p for p in rs.gate(self.ready(), "S8", {**GOOD_FACTS, "review_doc_exists": False})))

    def test_tier_must_be_recorded_and_backed_by_statements(self):
        state = self.ready()
        state["validation_tier"] = None
        self.assertTrue(any("tier is not recorded" in p for p in rs.gate(state, "S8", GOOD_FACTS)))
        state["validation_tier"] = 2
        self.assertTrue(any("no statements were logged" in p for p in rs.gate(state, "S8", {**GOOD_FACTS, "statements_logged": 0})))

    def test_tier_3_needs_a_reason(self):
        self.start()
        self.walk("S4")
        rs.record(self.root, KEY, "S5", "skipped", "", {"validation_tier": 3})
        rs.record(self.root, KEY, "S6", "done", "docs")
        rs.record(self.root, KEY, "S7", "done", "review")
        self.assertTrue(any("stated reason" in p for p in rs.gate(rs.load(self.root, KEY), "S8", GOOD_FACTS)))

    def test_blocking_checks_or_document_findings_are_refused(self):
        state = self.ready()
        self.assertTrue(rs.gate(state, "S8", {**GOOD_FACTS, "checks_blocking": ["x"]}))
        self.assertTrue(rs.gate(state, "S8", {**GOOD_FACTS, "docs_findings": ["y"]}))

    def test_a_test_override_run_cannot_open_a_pr_by_default(self):
        self.start(test_override=True)
        self.walk("S7")
        rs.record(self.root, KEY, "S5", "done", "validated", {"validation_tier": 1})
        state = rs.load(self.root, KEY)
        self.assertTrue(any("test override" in p for p in rs.gate(state, "S8", GOOD_FACTS, {})))
        self.assertEqual(rs.gate(state, "S8", GOOD_FACTS, {"allow_test_override_pr": True}), [])


class ActivityTests(Base):
    def test_overall_state_follows_the_steps(self):
        self.start()
        self.assertEqual(rs.overall_state(rs.load(self.root, KEY)), "claimed")
        rs.record(self.root, KEY, "S1", "done", "ok", {"action": "proceed"})
        rs.record(self.root, KEY, "S2", "stopped", "ambiguous")
        self.assertEqual(rs.overall_state(rs.load(self.root, KEY)), "stopped")

    def test_the_comment_carries_a_marker_the_claim_parser_understands(self):
        state = self.start()
        text = rs.render_activity(state)
        match = CLAIM_MARKER_RE.search(text.splitlines()[0])
        self.assertEqual((match.group(1), match.group(2)), (state["run_id"], "claimed"))
        comment = {"created": "2026-12-09T10:00:00+00:00", "updated": "2026-12-09T10:05:00+00:00", "body": text}
        from datetime import datetime, timezone
        now = datetime(2026, 12, 9, 10, 10, tzinfo=timezone.utc)
        self.assertEqual(claim_state([comment], now=now)[0], "claimed")

    def test_a_long_run_is_not_stale_while_its_comment_keeps_being_updated(self):
        from datetime import datetime, timezone
        state = self.start()
        text = rs.render_activity(state)
        comment = {"created": "2026-12-09T01:00:00+00:00", "updated": "2026-12-09T09:55:00+00:00", "body": text}
        now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(claim_state([comment], now=now, expiry_hours=4)[0], "claimed")
        old = {**comment, "updated": comment["created"]}
        self.assertEqual(claim_state([old], now=now, expiry_hours=4)[0], "stale_claim")

    def test_done_run_renders_pr_and_tier_and_no_pipes_break_the_table(self):
        self.start()
        self.walk("S8")
        rs.record(self.root, KEY, "S5", "done", "a | b\nc", {"validation_tier": 2, "pr_url": "https://github.com/o/r/pull/9"})
        text = rs.render_activity(rs.load(self.root, KEY))
        self.assertIn(":done]", text.splitlines()[0])
        self.assertIn("pull/9", text)
        self.assertIn("Validation tier:* 2", text)
        for line in text.splitlines():
            if line.startswith("|S5"):
                self.assertEqual(line.count("|"), 4)

    def test_the_comment_states_that_status_was_not_changed_and_has_no_rows(self):
        text = rs.render_activity(self.start())
        self.assertIn("status was not changed", text)
        self.assertLess(sum(1 for line in text.splitlines() if line.startswith("|")), 15)

    def test_a_key_that_is_not_a_jira_key_is_refused(self):
        for bad in ("../escape", "x", "ABC-", "abc-1", "A B-1", ""):
            with self.assertRaises(rs.RunError):
                rs.init(self.root, bad, "t")


if __name__ == "__main__":
    unittest.main()
