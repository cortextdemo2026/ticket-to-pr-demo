import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.ticket_match import (  # noqa: E402
    branch_name,
    canonical_key,
    claim_state,
    handled_reasons,
    mentions_key,
    possible_duplicates,
    slugify,
)

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

# Branch name styles people really use: prefix before the key, underscore or hyphen, bare key, folder style.
BRANCHES = [
    "origin/DEMO-12_add_country_filter",
    "origin/Correcting_join_condition_DEMO_15",
    "origin/hotfix_DEMO-21-move-job-to-new-user",
    "origin/DEMO-30/alex-currency-fix",
    "origin/DEMO-40",
    "origin/demo/DEMO_51_RETAIL_PIPELINE_Changes",
    "origin/bugfix/DEMO-60_amount-wrong-for-cancelled-orders",
    "origin/feature/OPS-70_orchestrator_refresh",
]
COMMITS = ["DEMO-12: add country filter", "DEMO-51: pipeline changes", "unrelated change"]


def iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


class CrossKeyDeliveryTests(unittest.TestCase):
    """A ticket can be delivered under another project key, and a pull request link on the ticket proves it."""

    COMMITS = ["SHOP-2938: currency pipeline (MERGE on ORDER_ID)"]
    DOCS = ["Update_Scripts/SHOP_2938_currency_one_time_update"]
    COMMENT = {
        "created": iso(48),
        "body": "PR: https://github.com/example-user/ticket-to-pr-demo/pull/12\nOne-time backfill is complete.",
    }

    def test_pr_link_on_the_ticket_means_handled_even_with_a_different_key(self):
        reasons = handled_reasons("DEMO-2938", commits=self.COMMITS, doc_dirs=self.DOCS, jira_comments=[self.COMMENT])
        self.assertEqual([r.source for r in reasons], ["jira-pr-link"])
        self.assertIn("pull/12", reasons[0].text)

    def test_pr_link_in_the_description_counts(self):
        reasons = handled_reasons("DEMO-1", description="see https://git.example.com/projects/X/repos/y/pull-requests/12/overview")
        self.assertEqual([r.source for r in reasons], ["jira-pr-link"])

    def test_same_number_under_another_project_is_a_possible_duplicate_not_a_skip(self):
        self.assertEqual(handled_reasons("DEMO-2938", commits=self.COMMITS, doc_dirs=self.DOCS), [])
        found = possible_duplicates("DEMO-2938", ["SHOP", "DEMO", "OPS"], commits=self.COMMITS, doc_dirs=self.DOCS)
        self.assertEqual(sorted(r.source for r in found), ["commit", "docs"])

    def test_own_key_is_never_reported_as_a_possible_duplicate(self):
        self.assertEqual(possible_duplicates("SHOP-2938", ["SHOP", "DEMO"], commits=self.COMMITS), [])

    def test_a_different_number_is_not_a_possible_duplicate(self):
        self.assertEqual(possible_duplicates("DEMO-29", ["SHOP", "DEMO"], commits=self.COMMITS), [])

    def test_comment_without_a_link_is_not_a_pr_link(self):
        reasons = handled_reasons("DEMO-5", jira_comments=[{"created": iso(1), "body": "please review, PR coming"}])
        self.assertEqual(reasons, [])


class MatcherTests(unittest.TestCase):
    def test_branch_styles_are_all_found(self):
        cases = {
            "DEMO-12": "origin/DEMO-12_add_country_filter",
            "DEMO-15": "origin/Correcting_join_condition_DEMO_15",  # underscore, key at the end
            "DEMO-21": "origin/hotfix_DEMO-21-move-job-to-new-user",  # prefix before key
            "DEMO-30": "origin/DEMO-30/alex-currency-fix",
            "DEMO-40": "origin/DEMO-40",  # bare key
            "DEMO-51": "origin/demo/DEMO_51_RETAIL_PIPELINE_Changes",  # user prefix + underscore
            "DEMO-60": "origin/bugfix/DEMO-60_amount-wrong-for-cancelled-orders",
            "OPS-70": "origin/feature/OPS-70_orchestrator_refresh",
            "demo-12": "origin/DEMO-12_add_country_filter",  # case-insensitive
        }
        for key, branch in cases.items():
            self.assertTrue(mentions_key(key, branch), f"{key} should match {branch}")
            self.assertIn(branch, BRANCHES)

    def test_underscore_and_hyphen_are_equivalent(self):
        self.assertTrue(mentions_key("DEMO_51", "demo/DEMO-51-x"))
        self.assertTrue(mentions_key("DEMO-51", "demo/DEMO_51_x"))

    def test_number_boundary(self):
        self.assertFalse(mentions_key("DEMO-12", "DEMO-123_something"))
        self.assertFalse(mentions_key("DEMO-123", "DEMO-12_something"))
        self.assertTrue(mentions_key("DEMO-12", "DEMO-12"))
        self.assertTrue(mentions_key("DEMO-12", "DEMO-12: fix"))

    def test_project_boundary(self):
        self.assertFalse(mentions_key("DEMO-583", "NOTDEMO-583"))
        self.assertFalse(mentions_key("DEMO-1", "XDEMO-1"))

    def test_made_up_key_is_not_handled(self):
        self.assertEqual(handled_reasons("DEMO-9999", branches=BRANCHES, commits=COMMITS), [])

    def test_existing_tickets_are_flagged_handled(self):
        for key in ("DEMO-12", "DEMO-15", "DEMO-21", "DEMO-30", "DEMO-40", "DEMO-51", "DEMO-60"):
            self.assertTrue(handled_reasons(key, branches=BRANCHES, commits=COMMITS), f"{key} should already be handled")

    def test_pr_and_docs_sources(self):
        reasons = handled_reasons("DEMO-7000", prs=["[DEMO-7000] new view"], doc_dirs=["docs/tickets/DEMO-7000"])
        self.assertEqual({r.source for r in reasons}, {"pr", "docs"})

    def test_canonical_key(self):
        self.assertEqual(canonical_key("demo_5589"), "DEMO-5589")
        with self.assertRaises(ValueError):
            canonical_key("not a key")


class ClaimTests(unittest.TestCase):
    def test_no_comments(self):
        self.assertEqual(claim_state([], now=NOW), ("none", None))

    def test_active_claim_skips(self):
        comments = [{"created": iso(1), "body": "[agent-run:r1:claimed] started"}]
        self.assertEqual(claim_state(comments, now=NOW)[0], "claimed")
        self.assertTrue(handled_reasons("DEMO-7001", jira_comments=comments, now=NOW))

    def test_stale_claim_can_be_retried(self):
        comments = [{"created": iso(6), "body": "[agent-run:r1:claimed] started"}]
        self.assertEqual(claim_state(comments, now=NOW, expiry_hours=4)[0], "stale_claim")
        self.assertEqual(handled_reasons("DEMO-7001", jira_comments=comments, now=NOW), [])

    def test_done_is_handled(self):
        comments = [
            {"created": iso(5), "body": "[agent-run:r1:claimed]"},
            {"created": iso(4), "body": "[agent-run:r1:done] PR opened"},
        ]
        self.assertEqual(claim_state(comments, now=NOW)[0], "done")
        self.assertTrue(handled_reasons("DEMO-7001", jira_comments=comments, now=NOW))

    def test_stopped_waits_until_a_human_answers(self):
        stopped = {"created": iso(10), "body": "[agent-run:r1:stopped] which table?"}
        self.assertEqual(claim_state([stopped], now=NOW)[0], "stopped_waiting")
        self.assertTrue(handled_reasons("DEMO-7001", jira_comments=[stopped], now=NOW))
        answered = [stopped, {"created": iso(2), "body": "Use ORDERS_CLEAN."}]
        self.assertEqual(claim_state(answered, now=NOW)[0], "stopped_answered")
        self.assertEqual(handled_reasons("DEMO-7001", jira_comments=answered, now=NOW), [])

    def test_z_suffix_timestamps(self):
        comments = [{"created": "2026-12-08T11:00:00Z", "body": "[agent-run:r1:claimed]"}]
        self.assertEqual(claim_state(comments, now=NOW)[0], "claimed")


class NamingTests(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(slugify("Add country columns to DAILY_SALES (curated layer)!"), "add-country-columns-to-daily-sales")
        self.assertLessEqual(len(slugify("word " * 30, 40)), 40)
        self.assertEqual(slugify("!!!"), "change")

    def test_branch_name(self):
        self.assertEqual(branch_name("demo", "demo_5600", "Fix duplicate rows"), "demo/DEMO-5600-fix-duplicate-rows")


if __name__ == "__main__":
    unittest.main()
