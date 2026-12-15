import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import make_mcp_config  # noqa: E402

ENV = {
    "DEMO_JIRA_URL": "https://example.atlassian.net",
    "DEMO_JIRA_EMAIL": "me@example.com",
    "DEMO_JIRA_API_TOKEN": "jira-token",
    "DEMO_GITHUB_TOKEN": "gh-token",
}
HOME = Path("C:/demo/home/.snowflake")


class McpConfigTests(unittest.TestCase):
    def test_both_servers_are_read_only_and_demo_named(self):
        data = make_mcp_config.render(ENV, HOME, ["DEMO"])
        servers = data["mcpServers"]
        self.assertEqual(sorted(servers), ["demo-github", "demo-jira"])
        self.assertIn("--read-only", servers["demo-jira"]["args"])
        self.assertEqual(servers["demo-jira"]["args"][-1], "DEMO")
        self.assertEqual(servers["demo-github"]["headers"]["X-MCP-Readonly"], "true")

    def test_the_jira_server_runs_from_the_demo_environment(self):
        exe = make_mcp_config.render(ENV, HOME, ["DEMO"])["mcpServers"]["demo-jira"]["command"].replace("\\", "/")
        self.assertTrue(exe.startswith("C:/demo/home/venvs/"), exe)

    def test_missing_values_are_refused(self):
        with self.assertRaises(SystemExit):
            make_mcp_config.render({**ENV, "DEMO_GITHUB_TOKEN": ""}, HOME, ["DEMO"])
        with self.assertRaises(SystemExit):
            make_mcp_config.render({**ENV, "DEMO_JIRA_API_TOKEN": "<api token>"}, HOME, ["DEMO"])


if __name__ == "__main__":
    unittest.main()
