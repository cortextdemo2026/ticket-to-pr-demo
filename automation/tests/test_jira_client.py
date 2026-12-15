import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.jira_client import (  # noqa: E402
    Jira,
    JiraError,
    build_default_jql,
    check_comment_body,
    connect,
    credentials_from_env,
)

ENV = {"DEMO_JIRA_URL": "https://example.atlassian.net/", "DEMO_JIRA_EMAIL": "me@example.com", "DEMO_JIRA_API_TOKEN": "tok-123"}


class FakeTransport:
    def __init__(self, responses=None):
        self.calls = []
        self.responses = responses or {}

    def __call__(self, method, url, payload):
        self.calls.append((method, url, payload))
        for (m, fragment), (status, body) in self.responses.items():
            if m == method and fragment in url:
                return status, json.dumps(body)
        return 404, "{}"


ISSUE = {
    "key": "DEMO-1",
    "fields": {
        "summary": "Revenue for DE is 100x too high",
        "status": {"name": "In Progress"},
        "issuetype": {"name": "Bug"},
        "assignee": {"accountId": "acc-1"},
        "labels": ["agent-eligible"],
        "description": "Plain text description",
        "comment": {"comments": [{"id": 10, "author": {"accountId": "acc-1"}, "created": "2026-12-01T10:00:00.000+0000", "body": "[agent-activity:r-1]\nold"}]},
    },
}


class CredentialTests(unittest.TestCase):
    def test_reads_the_three_demo_variables(self):
        self.assertEqual(credentials_from_env(ENV), ("https://example.atlassian.net", "me@example.com", "tok-123"))

    def test_missing_values_are_named(self):
        with self.assertRaises(JiraError) as caught:
            credentials_from_env({"DEMO_JIRA_URL": "x"})
        self.assertIn("DEMO_JIRA_EMAIL", str(caught.exception))
        self.assertIn("DEMO_JIRA_API_TOKEN", str(caught.exception))

    def test_other_tools_variables_are_not_used(self):
        with self.assertRaises(JiraError):
            credentials_from_env({"JIRA_API_TOKEN": "other", "JIRA_PERSONAL_TOKEN": "other", "JIRA_URL": "https://x"})

    def test_connect_checks_the_login(self):
        transport = FakeTransport({("GET", "/myself"): (200, {"accountId": "acc-1", "displayName": "Demo", "active": True})})
        client = connect(env=ENV, transport_factory=lambda email, token: transport)
        self.assertEqual(client.whoami()["account_id"], "acc-1")
        bad = FakeTransport({("GET", "/myself"): (401, {})})
        with self.assertRaises(JiraError) as caught:
            connect(env=ENV, transport_factory=lambda email, token: bad)
        self.assertEqual(caught.exception.status, 401)


class ReadTests(unittest.TestCase):
    def client(self, responses):
        return Jira("https://example.atlassian.net", "me@example.com", "tok-123", transport=FakeTransport(responses))

    def test_get_issue(self):
        issue = self.client({("GET", "/issue/DEMO-1"): (200, ISSUE)}).get_issue("DEMO-1")
        self.assertEqual((issue.key, issue.status, issue.assignee, issue.labels), ("DEMO-1", "In Progress", "acc-1", ["agent-eligible"]))
        self.assertEqual(issue.comments[0].author, "acc-1")

    def test_atlassian_document_format_is_flattened(self):
        adf = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Hello"}]}]}
        data = json.loads(json.dumps(ISSUE))
        data["fields"]["description"] = adf
        self.assertEqual(self.client({("GET", "/issue/DEMO-1"): (200, data)}).get_issue("DEMO-1").description, "Hello")

    def test_search_uses_the_current_endpoint(self):
        transport = FakeTransport({("GET", "/search/jql"): (200, {"issues": [{"key": "DEMO-2", "fields": {"summary": "s", "status": {"name": "In Progress"}}}]})})
        client = Jira("https://example.atlassian.net", transport=transport)
        self.assertEqual(client.search("project = DEMO")[0]["key"], "DEMO-2")
        self.assertIn("/rest/api/2/search/jql?", transport.calls[0][1])

    def test_errors_carry_the_status(self):
        with self.assertRaises(JiraError) as caught:
            self.client({}).get_issue("DEMO-9")
        self.assertEqual(caught.exception.status, 404)


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport({
            ("GET", "/issue/DEMO-1"): (200, ISSUE),
            ("POST", "/comment"): (201, {"id": "11"}),
            ("PUT", "/comment/10"): (204, {}),
            ("PUT", "/issue/DEMO-1"): (204, {}),
        })
        self.client = Jira("https://example.atlassian.net", "me@example.com", "tok-123", transport=self.transport)

    def test_there_is_no_way_to_change_a_ticket_status(self):
        public = [name for name in dir(Jira) if not name.startswith("_")]
        self.assertFalse([n for n in public if "transition" in n.lower() or "status" in n.lower()], public)
        self.assertFalse(any("transitions" in call[1] for call in self.transport.calls))

    def test_writes_are_dry_runs_by_default(self):
        self.assertTrue(self.client.add_comment("DEMO-1", "hello")["dry_run"])
        self.assertTrue(self.client.set_labels("DEMO-1", add=["agent-in-progress"])["dry_run"])
        self.assertEqual(self.transport.calls, [])

    def test_apply_posts_a_comment(self):
        result = self.client.add_comment("DEMO-1", "hello", apply=True)
        self.assertEqual((result["dry_run"], result["id"]), (False, "11"))

    def test_activity_comment_is_edited_in_place(self):
        result = self.client.upsert_activity("DEMO-1", "r-1", "new body", "acc-1", apply=True)
        self.assertEqual(result["action"], "update_comment")
        other = self.client.upsert_activity("DEMO-1", "r-2", "new body", "acc-1", apply=True)
        self.assertEqual(other["action"], "add_comment")

    def test_someone_elses_marker_is_not_edited(self):
        result = self.client.upsert_activity("DEMO-1", "r-1", "new body", "acc-someone-else", apply=True)
        self.assertEqual(result["action"], "add_comment")

    def test_label_names_are_validated(self):
        with self.assertRaises(JiraError):
            self.client.set_labels("DEMO-1", add=["bad label"], apply=True)

    def test_comment_guards(self):
        with self.assertRaises(JiraError):
            check_comment_body("   ")
        with self.assertRaises(JiraError):
            check_comment_body("the token is tok-123", "tok-123")
        with self.assertRaises(JiraError):
            check_comment_body("\n".join(f"| {i} |" for i in range(40)))
        check_comment_body("fine")


class JqlTests(unittest.TestCase):
    def test_default_jql(self):
        cfg = {"project_keys": ["DEMO"], "ready_status": "In Progress", "eligible_label": "agent-eligible"}
        jql = build_default_jql(cfg)
        self.assertIn("project in (DEMO)", jql)
        self.assertIn('labels = "agent-eligible"', jql)
        self.assertNotIn("labels", build_default_jql(cfg, include_label=False))


if __name__ == "__main__":
    unittest.main()
