#!/usr/bin/env python3
"""The skill corpus stays inside the gitleaks scan."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".gitleaks.toml"

# Paths gitleaks must be allowed to scan. skills/ and .agents/skills are
# symlinks onto .claude/skills; a regex that excludes any of them hides the corpus.
CORPUS_PATHS = (
    ".claude/skills/extract-logs/SKILL.md",
    ".claude/skills/extract-logs/scripts/parse_gtest.py",
    "skills/extract-logs/SKILL.md",
    ".agents/skills/extract-logs/SKILL.md",
)


def allowlist_paths(text: str) -> list[str]:
    match = re.search(r"(?m)^\s*paths\s*=\s*\[(.*?)\]", text, re.S)
    if not match:
        raise AssertionError("gitleaks allowlist has no paths array")
    return re.findall(r"'''(.*?)'''", match.group(1))


class GitleaksConfigTest(unittest.TestCase):
    def test_config_extends_default_rules(self):
        text = CONFIG.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^\[extend\]\s*$")
        self.assertRegex(text, r"(?m)^\s*useDefault\s*=\s*true\s*$")

    def test_skill_corpus_is_not_allowlisted(self):
        paths = allowlist_paths(CONFIG.read_text(encoding="utf-8"))
        for sample in CORPUS_PATHS:
            for pattern in paths:
                self.assertIsNone(
                    re.search(pattern, sample),
                    f"allowlist {pattern!r} excludes {sample}",
                )

    def test_detector_source_and_demo_fixtures_stay_allowlisted(self):
        paths = allowlist_paths(CONFIG.read_text(encoding="utf-8"))
        self.assertTrue(
            any(re.search(p, "skill_foundry/lib/gates.py") for p in paths),
            paths,
        )
        self.assertTrue(any(re.search(p, "demo/run_demo.sh") for p in paths), paths)


if __name__ == "__main__":
    unittest.main()
