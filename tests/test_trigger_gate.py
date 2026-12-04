#!/usr/bin/env python3
"""The skill that owns a query must be the one that fires."""

from __future__ import annotations

import unittest

from skill_foundry.lib import trigger_gate as tg


def _skill(name, description="does a thing", **extra):
    skill = {
        "name": name,
        "description": description,
        "keywords": [],
        "triggers": [],
        "non_triggers": [],
        "maturity": "ready",
    }
    skill.update(extra)
    return skill


class TriggerGateTest(unittest.TestCase):
    def test_name_probe_selects_that_skill(self):
        skills = [
            _skill("extract-logs", "Parse raw gtest logs into a results object."),
            _skill("generate-report", "Turn normalized results into a report."),
        ]
        self.assertEqual(tg.check(skills), [])

    def test_description_cannot_outrank_the_named_skill(self):
        skills = [
            _skill("extract-logs", "Parse raw gtest logs."),
            _skill("other-tool", "This text mentions extract logs in passing."),
        ]
        self.assertEqual(tg.winners(skills, "extract logs"), ["extract-logs"])

    def test_declared_trigger_and_non_trigger(self):
        skills = [
            _skill(
                "extract-logs",
                "Parse gtest logs.",
                triggers=["normalize a gtest log"],
                non_triggers=["write a performance report"],
            ),
            _skill("generate-report", "Write a performance report from results."),
        ]
        self.assertEqual(tg.check(skills), [])

    def test_non_trigger_that_selects_itself_fails(self):
        skills = [
            _skill("extract-logs", "Parse gtest logs.", non_triggers=["extract logs"])
        ]
        violations = tg.check(skills)
        self.assertTrue(any("non-trigger" in v for v in violations))

    def test_deprecated_skill_cannot_fire(self):
        skills = [
            _skill("extract-logs", "Parse gtest logs.", maturity="deprecated"),
            _skill("generate-report", "Write a report. Also parse gtest logs."),
        ]
        self.assertEqual(tg.check(skills), [])
        fired = tg.winners(tg.discoverable(skills), "extract logs")
        self.assertNotIn("extract-logs", fired)

    def test_published_corpus_fires(self):
        violations = tg.check(tg.load_skills())
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
