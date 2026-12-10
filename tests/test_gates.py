#!/usr/bin/env python3
"""Promotion gates: size on a CI diff, and retirement as the one allowed edit."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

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


class DescriptionExemptionTest(unittest.TestCase):
    def test_description_rewrite_is_allowed(self):
        old = (
            "---\nname: demo\ndescription: broken: colon here\ncategory: t\n---\n"
            "- keep this check\n"
        )
        new = (
            "---\nname: demo\ndescription: |-\n  broken: colon here\ncategory: t\n---\n"
            "- keep this check\n"
        )
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_description_block_scalar_continuation_removal_is_allowed(self):
        old = (
            "---\nname: demo\ndescription: |-\n  one\n  two\ncategory: t\n---\n"
            "- keep this check\n"
        )
        new = (
            "---\nname: demo\ndescription: |-\n  one\ncategory: t\n---\n"
            "- keep this check\n"
        )
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_non_description_removal_still_blocked(self):
        old = "---\nname: demo\ndescription: t\ncategory: t\n---\n- keep this check\n"
        new = "---\nname: demo\ndescription: t\ncategory: t\n---\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))

    def test_description_inside_body_is_not_exempt(self):
        old = "---\nname: demo\n---\ndescription: not frontmatter\n"
        new = "---\nname: demo\n---\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("not frontmatter" in v for v in violations))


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


class LibraryVendorSizeTest(unittest.TestCase):
    def _skill(self, root: Path, name: str, origin: str) -> None:
        d = root / ".claude" / "skills" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: t\ncategory: t\norigin: {origin}\n---\n",
            encoding="utf-8",
        )

    def test_library_origin_files_are_exempt_from_size(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._skill(root, "libskill", "library")
            self._skill(root, "nativeskill", "native")
            diff = (
                "+++ b/.claude/skills/libskill/ref.md\n+one\n+two\n"
                "+++ b/.claude/skills/nativeskill/SKILL.md\n+three\n"
            )
            old_root = gates.ROOT
            gates.ROOT = root
            try:
                # only the native skill's line counts; library snapshot is exempt
                self.assertEqual(gates.scoped_added_line_count(diff), 1)
            finally:
                gates.ROOT = old_root


if __name__ == "__main__":
    unittest.main()
