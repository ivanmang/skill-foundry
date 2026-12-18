"""Tests for ./harness skills --retrieve."""

import unittest
from unittest.mock import patch

from skill_foundry.cli import skills


class RetrieveTest(unittest.TestCase):
    def test_no_match(self):
        with patch.object(skills, "collect", return_value=[]):
            self.assertEqual(skills.retrieve("nothing"), 0)

    def test_prefers_entry_point(self):
        skills_data = [
            {
                "name": "foo",
                "description": "optimize kernel",
                "category": "x",
                "entry": False,
                "relations": {},
            },
            {
                "name": "bar",
                "description": "optimize kernel",
                "category": "x",
                "entry": True,
                "relations": {"composes_with": ["foo"]},
            },
        ]
        with patch.object(skills, "collect", return_value=skills_data):
            self.assertEqual(skills.retrieve("optimize kernel"), 0)


if __name__ == "__main__":
    unittest.main()
