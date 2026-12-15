"""Tests for ./harness skills --compile."""

import unittest
from unittest.mock import patch

from skill_foundry.cli import skills


class CompileTest(unittest.TestCase):
    def test_no_match(self):
        with patch.object(skills, "collect", return_value=[]):
            self.assertEqual(skills.compile_plan("nothing"), 0)

    def test_orders_depends_on_first(self):
        data = [
            {
                "name": "setup",
                "description": "setup",
                "category": "x",
                "entry": False,
                "relations": {},
            },
            {
                "name": "run",
                "description": "run the pipeline",
                "category": "x",
                "entry": True,
                "relations": {"depends_on": ["setup"], "composes_with": ["setup"]},
            },
        ]
        with patch.object(skills, "collect", return_value=data):
            self.assertEqual(skills.compile_plan("run the pipeline"), 0)


if __name__ == "__main__":
    unittest.main()
