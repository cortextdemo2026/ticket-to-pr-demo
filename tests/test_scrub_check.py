import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import scrub_check  # noqa: E402


class ScrubTests(unittest.TestCase):
    def make(self, files, terms="acme\nsecret-site\n"):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / ".scrub-terms.local").write_text(terms, encoding="utf-8")
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.addCleanup(tmp.cleanup)
        return root

    def test_clean_project_passes(self):
        root = self.make({"a.sql": "SELECT 1;", "docs/readme.md": "hello"})
        self.assertEqual(scrub_check.scan(root, scrub_check.load_terms(root, {})), [])

    def test_hits_are_case_insensitive_and_report_file_and_line_without_the_line(self):
        root = self.make({"etl/a.sql": "SELECT 1;\n-- Owned by ACME Corp\n"})
        hits = scrub_check.scan(root, scrub_check.load_terms(root, {}))
        self.assertEqual(hits, ["etl/a.sql:2: contains 'acme'"])
        self.assertNotIn("Corp", hits[0])

    def test_file_and_folder_names_are_checked(self):
        root = self.make({"acme_notes/readme.md": "ok", "secret-site.txt": "ok"})
        hits = scrub_check.scan(root, scrub_check.load_terms(root, {}))
        self.assertEqual(len(hits), 2)  # one per path that contains a term

    def test_the_terms_file_env_file_and_git_folder_are_not_scanned(self):
        root = self.make({".env": "acme=1", ".git/config": "acme", "home/x": "acme", "ok.txt": "fine"})
        self.assertEqual(scrub_check.scan(root, scrub_check.load_terms(root, {})), [])

    def test_extra_terms_come_from_the_environment(self):
        root = self.make({"a.txt": "mentions widgetco"}, terms="")
        self.assertEqual(scrub_check.load_terms(root, {"SCRUB_TERMS": "WidgetCo, other"}), ["other", "widgetco"])
        self.assertEqual(len(scrub_check.scan(root, ["widgetco"])), 1)


if __name__ == "__main__":
    unittest.main()
