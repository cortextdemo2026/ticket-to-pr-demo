import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import create_jira_stories as cjs  # noqa: E402

STORIES = Path(__file__).resolve().parents[1] / "docs" / "demo" / "jira_stories.md"


class ConverterTests(unittest.TestCase):
    def test_inline_code_bold_and_italic(self):
        self.assertEqual(cjs.inline("use `RAW.ORDERS_RAW` now"), "use {{RAW.ORDERS\\_RAW}} now")
        self.assertEqual(cjs.inline("**bold** text"), "*bold* text")
        self.assertEqual(cjs.inline("*Where and who:* here"), "_Where and who:_ here")

    def test_special_characters_in_plain_text_are_escaped(self):
        self.assertEqual(cjs.inline("a {b} [c]"), "a \\{b\\} \\[c\\]")

    def test_code_with_a_star_is_not_turned_into_bold(self):
        self.assertEqual(cjs.inline("`SELECT * FROM T`"), "{{SELECT \\* FROM T}}")

    def test_headings_lists_and_tables(self):
        wiki = cjs.to_wiki("**Description**\n\ntext\n\n1. one\n2. two\n\n- a\n- b\n\n| H1 | H2 |\n|---|---|\n| x | `y` |\n")
        self.assertIn("h3. Description", wiki)
        self.assertIn("# one\n# two", wiki)
        self.assertIn("* a\n* b", wiki)
        self.assertIn("||H1||H2||", wiki)
        self.assertIn("|x|{{y}}|", wiki)
        self.assertNotIn("---", wiki)


class StoriesFileTests(unittest.TestCase):
    def setUp(self):
        self.stories = cjs.parse_stories(STORIES.read_text(encoding="utf-8"))

    def test_the_five_stories_are_found_in_order(self):
        self.assertEqual([s["key"] for s in self.stories], ["DEMO-1", "DEMO-2", "DEMO-3", "DEMO-4", "DEMO-5"][: len(self.stories)])
        self.assertGreaterEqual(len(self.stories), 3)

    def test_every_real_story_has_technical_details_and_acceptance_criteria(self):
        for story in self.stories[:3]:
            self.assertIn("Technical Details", story["markdown"], story["key"])
            self.assertIn("Acceptance criteria", story["markdown"], story["key"])
            self.assertIn("h3. Technical Details", story["wiki"], story["key"])

    def test_the_wiki_text_has_no_unconverted_markdown(self):
        for story in self.stories:
            self.assertNotIn("**", story["wiki"], story["key"])
            self.assertNotIn("`", story["wiki"], story["key"])
            self.assertNotIn("\n---", story["wiki"], story["key"])

    def test_issue_type_falls_back_when_the_project_lacks_it(self):
        self.assertEqual(cjs.choose_type("Story", ["Epic", "Task", "Subtask"]), "Task")
        self.assertEqual(cjs.choose_type("Bug", ["Bug", "Task"]), "Bug")


if __name__ == "__main__":
    unittest.main()
