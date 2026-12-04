#!/usr/bin/env python3
"""Promotion gates: size on a CI diff, and retirement as the one allowed edit."""

from __future__ import annotations

import unittest

from skill_foundry.lib import gates


class AddOnlyRetirementTest(unittest.TestCase):
    def test_content_removal_is_blocked(self):
        old = "maturity: ready\n- keep this check\n"
        new = "maturity: ready\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))

    def test_maturity_retirement_is_allowed(self):
        old = "---\nname: demo\nmaturity: ready\n---\n\n- keep this check\n"
        new = "---\nname: demo\nmaturity: deprecated\n---\n\n- keep this check\n"
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_retirement_plus_another_removal_is_blocked(self):
        old = "maturity: ready\n- keep this check\n"
        new = "maturity: deprecated\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))


class DiffSizeTest(unittest.TestCase):
    def test_size_cap_matches_promote(self):
        under = "\n".join("+" + "x" for _ in range(gates.MAX_DIFF_LINES))
        over = under + "\n+one more"
        self.assertEqual(gates.check_size_text(under), [])
        violations = gates.check_size_text(over)
        self.assertEqual(
            violations,
            [
                f"diff adds {gates.MAX_DIFF_LINES + 1} lines (max {gates.MAX_DIFF_LINES})"
            ],
        )

    def test_ci_diff_uses_the_same_size_and_add_only_gates(self):
        retired = "--- a/SKILL.md\n+++ b/SKILL.md\n@@\n-maturity: ready\n+maturity: deprecated\n"
        self.assertEqual(gates.add_only_violations(retired), [])
        self.assertEqual(gates.check_size_text(retired), [])
        deleted = retired + "-keep this check\n"
        self.assertTrue(
            any("keep this check" in v for v in gates.add_only_violations(deleted))
        )


if __name__ == "__main__":
    unittest.main()
