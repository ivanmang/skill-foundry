"""Tests for ./harness skills --related."""

import unittest
from unittest.mock import patch

from skill_foundry.cli import skills


class RelatedTest(unittest.TestCase):
    def test_unknown_skill(self):
        with patch.object(skills, "collect", return_value=[]):
            self.assertEqual(skills.related("missing"), 1)

    def test_unknown_type(self):
        with patch.object(
            skills,
            "collect",
            return_value=[{"name": "a", "relations": {}, "description": ""}],
        ):
            self.assertEqual(skills.related("a", "not-a-type"), 1)

    def test_no_relations(self):
        with patch.object(
            skills,
            "collect",
            return_value=[{"name": "a", "relations": {}, "description": "x"}],
        ):
            self.assertEqual(skills.related("a"), 0)


if __name__ == "__main__":
    unittest.main()
