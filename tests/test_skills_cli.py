#!/usr/bin/env python3
"""Guard the `skills` CLI surface documented in README.md / dispatch.py.

Regressions here are easy (the verb was once rewritten and dropped
--install/--uninstall); these tests pin the user-facing flags.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skill_foundry.paths import ROOT
from skill_foundry.cli import skills as skills_cli
from skill_foundry.lib import install_skills, validate_skills


def _help_args() -> str:
    r = subprocess.run(
        ["python3", "-m", "skill_foundry.cli.skills", "--help"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    return (r.stdout or "") + " " + (r.stderr or "")


class SkillsCliSurfaceTest(unittest.TestCase):
    def test_discovery_flags_present(self):
        help_text = _help_args()
        for flag in (
            "--search",
            "--category",
            "--origin",
            "--entry",
            "--inbox",
            "--check",
            "--json",
            "--dry-run",
            "--mine",
            "--include-deprecated",
        ):
            self.assertIn(flag, help_text, f"missing {flag}")

    def test_install_uninstall_flags_present(self):
        # README.md + dispatch.py document these; they must stay implemented.
        help_text = _help_args()
        self.assertIn("--install", help_text)
        self.assertIn("--uninstall", help_text)


class InstallSelectionTest(unittest.TestCase):
    def _args(self, **kw):
        defaults = {
            "origin": None,
            "category": None,
            "entry": False,
            "name": None,
            "maturity": None,
            "owner": None,
        }
        defaults.update(kw)
        return argparse.Namespace(**defaults)

    def test_scope_core_selects_native_only(self):
        dirs = install_skills.select_dirs(self._args(origin="native"))
        self.assertTrue(dirs)
        for d in dirs:
            fm, _ = validate_skills.parse_frontmatter(
                (d / "SKILL.md").read_text(encoding="utf-8")
            )
            self.assertEqual((fm.get("origin") or "").strip(), "native")

    def test_entry_selects_entry_points_only(self):
        dirs = install_skills.select_dirs(self._args(entry=True))
        self.assertTrue(dirs)
        for d in dirs:
            fm, _ = validate_skills.parse_frontmatter(
                (d / "SKILL.md").read_text(encoding="utf-8")
            )
            self.assertEqual((fm.get("entry") or "").strip().lower(), "true")

    def test_name_selects_single_skill(self):
        dirs = install_skills.select_dirs(self._args(name=["pto-isa"]))
        self.assertEqual([d.name for d in dirs], ["pto-isa"])

    def test_deprecated_is_omitted_unless_requested(self):
        root = Path(tempfile.mkdtemp())

        def write(name: str, maturity: str) -> None:
            folder = root / name
            folder.mkdir()
            (folder / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: d\nmaturity: {maturity}\n---\n",
                encoding="utf-8",
            )

        write("live-skill", "ready")
        write("old-skill", "deprecated")
        with mock.patch.object(install_skills, "SKILLS", root):
            live = [p.name for p in install_skills.select_dirs(self._args())]
            retired = [
                p.name
                for p in install_skills.select_dirs(self._args(maturity="deprecated"))
            ]
        self.assertEqual(live, ["live-skill"])
        self.assertEqual(retired, ["old-skill"])


class CatalogShrinkTest(unittest.TestCase):
    def _skill(self, name, maturity, entry=False):
        return {
            "name": name,
            "description": f"Use when working on {name}.",
            "category": "demo",
            "entry": entry,
            "stages": [],
            "owner": "skill-foundry",
            "maturity": maturity,
            "status": "published",
        }

    def test_index_and_count_drop_deprecated(self):
        live = self._skill("live-skill", "ready", entry=True)
        old = self._skill("old-skill", "deprecated", entry=True)
        text = skills_cli._build_index([live, old])
        self.assertIn("1 skills · 1 entry points", text)
        self.assertIn("### live-skill", text)
        self.assertNotIn("### old-skill", text)
        self.assertIn("## Retired", text)
        self.assertIn("`old-skill`", text)
        self.assertEqual(skills_cli._published_count([live, old]), 1)


class KeywordsSearchTest(unittest.TestCase):
    def _skill(self, **kw):
        base = {
            "name": "scale-kernel",
            "description": "compute one scale for a tile",
            "category": "perf-analysis",
            "keywords": ["quantization", "calibration", "absmax"],
        }
        base.update(kw)
        return base

    def test_search_matches_keywords(self):
        s = self._skill()
        self.assertTrue(skills_cli._skill_filter(s, "quantization", None, False))
        self.assertTrue(skills_cli._skill_filter(s, "calibration", None, False))
        self.assertTrue(skills_cli._skill_filter(s, "absmax", None, False))

    def test_search_misses_unknown_term(self):
        self.assertFalse(
            skills_cli._skill_filter(self._skill(), "attention", None, False)
        )

    def test_name_description_category_still_searched_without_keywords(self):
        s = self._skill(keywords=[])
        self.assertTrue(skills_cli._skill_filter(s, "scale", None, False))
        self.assertFalse(skills_cli._skill_filter(s, "quantization", None, False))


if __name__ == "__main__":
    unittest.main()
