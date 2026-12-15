import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import make_connection  # noqa: E402

BASE = {"DEMO_SNOWFLAKE_ACCOUNT": "org-acct", "DEMO_SNOWFLAKE_USER": "presenter"}


class RenderTests(unittest.TestCase):
    def test_password_profile(self):
        text = make_connection.render({**BASE, "DEMO_SNOWFLAKE_PASSWORD": 'pa"ss\\word'})
        self.assertIn("[demo]", text)
        self.assertIn("[demo-admin]", text)
        self.assertIn('role = "DEMO_AGENT_ROLE"', text)
        self.assertIn('role = "DEMO_ADMIN"', text)
        self.assertIn('password = "pa\\"ss\\\\word"', text)
        self.assertNotIn("SNOWFLAKE_JWT", text)

    def test_key_pair_profile_has_no_password(self):
        text = make_connection.render({**BASE, "DEMO_SNOWFLAKE_PRIVATE_KEY_FILE": "C:\\demo\\home\\keys\\k.p8", "DEMO_SNOWFLAKE_PASSWORD": "ignored"})
        self.assertIn('authenticator = "SNOWFLAKE_JWT"', text)
        self.assertIn("private_key_file", text)
        self.assertNotIn("password", text)

    def test_placeholders_are_refused(self):
        with self.assertRaises(SystemExit) as caught:
            make_connection.render({**BASE, "DEMO_SNOWFLAKE_PASSWORD": "<password or programmatic access token>"})
        self.assertIn("DEMO_SNOWFLAKE_PASSWORD", str(caught.exception))
        with self.assertRaises(SystemExit):
            make_connection.render({"DEMO_SNOWFLAKE_ACCOUNT": "x"})

    def test_the_agent_profile_never_uses_the_admin_role(self):
        text = make_connection.render({**BASE, "DEMO_SNOWFLAKE_PASSWORD": "x"})
        demo_block = text.split("[demo-admin]")[0]
        self.assertNotIn("DEMO_ADMIN", demo_block)


if __name__ == "__main__":
    unittest.main()
