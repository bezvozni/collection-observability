"""The README badges tell the truth: the tests badge shows a workflow that exists, the ADR badge counts the records."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


class ReadmeBadges(unittest.TestCase):
    def test_tests_badge_shows_an_existing_workflow(self):
        workflows = re.findall(r"/actions/workflows/([\w.-]+)/badge\.svg", README)
        self.assertTrue(workflows, "no tests badge")
        for workflow in workflows:
            self.assertTrue((ROOT / ".github/workflows" / workflow).is_file(), workflow)

    def test_adr_badge_counts_the_decisions(self):
        badge = re.search(r"img\.shields\.io/badge/ADR-(\d+)-", README)
        self.assertIsNotNone(badge, "no ADR badge")
        decisions = (ROOT / "coordination/DECISIONS.md").read_text(encoding="utf-8")
        records = re.findall(r"^## D-(\d{3})\. ", decisions, re.MULTILINE)
        self.assertEqual(int(badge.group(1)), len(records),
                         "update the ADR badge in README.md to the number of records in coordination/DECISIONS.md")


if __name__ == "__main__":
    unittest.main()
