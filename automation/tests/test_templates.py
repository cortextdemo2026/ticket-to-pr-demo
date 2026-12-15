import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.repo_checks import PROD_SAFETY_PHRASE, VALIDATION_HEADINGS, check_ticket_docs  # noqa: E402
from lib.ticket_match import CLAIM_MARKER_RE  # noqa: E402

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
NAMES = ("VALIDATION.md", "KNOWLEDGE.md", "ROOT_CAUSE.md", "CODE_REVIEW.md")


def fill(text):
    text = text.replace("{{STATUS}}", "PASSED")
    return re.sub(r"\{\{[A-Z0-9_]+\}\}", "filled", text)


def write_set(root):
    base = root / "docs" / "tickets" / "DEMO-1"
    base.mkdir(parents=True)
    for name in NAMES:
        text = (TEMPLATES / name).read_text(encoding="utf-8")
        (base / f"DEMO-1_{name}").write_text(fill(text), encoding="utf-8")
    return base


class TemplateTests(unittest.TestCase):
    def test_validation_template_has_every_required_heading_and_statement(self):
        text = (TEMPLATES / "VALIDATION.md").read_text(encoding="utf-8")
        for heading in VALIDATION_HEADINGS:
            self.assertIn(heading, text)
        self.assertIn(PROD_SAFETY_PHRASE, text)

    def test_template_set_passes_the_docs_check_when_placeholders_are_filled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_set(root)
            self.assertEqual(check_ticket_docs(root, "DEMO-1", is_bug=True, require_review=True), [])

    def test_a_data_dump_in_the_review_doc_is_still_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = write_set(root)
            review = base / "DEMO-1_CODE_REVIEW.md"
            review.write_text(review.read_text(encoding="utf-8") + "\n" + "| 1 | row |\n" * 200, encoding="utf-8")
            self.assertIn("docs-raw-data", [f.rule for f in check_ticket_docs(root, "DEMO-1", is_bug=True, require_review=True)])

    def test_every_template_exists(self):
        for name in (*NAMES, "PR_BODY.md", "JIRA_COMMENTS.md"):
            self.assertTrue((TEMPLATES / name).is_file(), name)

    def test_jira_markers_in_template_are_the_ones_the_parser_reads(self):
        text = (TEMPLATES / "JIRA_COMMENTS.md").read_text(encoding="utf-8")
        states = {m.group(0) for m in re.finditer(r"\[agent-run:\{\{RUN_ID\}\}:(claimed|done|stopped)\]", text)}
        self.assertEqual(len(states), 3)
        for state in ("claimed", "done", "stopped"):
            self.assertTrue(CLAIM_MARKER_RE.search(f"[agent-run:r-1:{state}] x"))

    def test_pr_body_links_the_documents_and_states_the_safety_line(self):
        text = (TEMPLATES / "PR_BODY.md").read_text(encoding="utf-8")
        for needle in ("VALIDATION.md", "KNOWLEDGE.md", "CODE_REVIEW.md", "No PROD writes performed"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
