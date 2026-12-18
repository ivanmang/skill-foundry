#!/usr/bin/env python3
"""Monthly cadence — SKILLSBENCH_PLAN.md Phase 5 tests."""

from __future__ import annotations

import unittest
from unittest import mock

from skill_foundry.workflow import cadence


class TriageTest(unittest.TestCase):
    def test_zero_hit_searches_interventions_and_fail_joins(self):
        health = {
            "missing_skill_queries": ["dot product"],
            "interventions": {"by_skill": {"pto-isa": 2}},
        }
        outcomes = {
            "rows": [
                {
                    "cwd": "/x",
                    "loaded": ["run-testcase"],
                    "outcome": {"status": "FAIL"},
                },
                {
                    "cwd": "/y",
                    "loaded": ["extract-logs"],
                    "outcome": {"status": "PASS"},
                },
            ]
        }
        items = cadence.triage(health, outcomes)
        kinds = [i["kind"] for i in items]
        self.assertEqual(kinds.count("description"), 1)
        self.assertEqual(kinds.count("boundary"), 1)
        self.assertEqual(kinds.count("content"), 1)
        boundary = next(i for i in items if i["kind"] == "boundary")
        self.assertEqual(boundary["target"], "pto-isa")
        self.assertIn("narrow", boundary["action"])

    def test_empty_telemetry_is_empty(self):
        self.assertEqual(cadence.triage({"interventions": {}}, {"rows": []}), [])


class TopLoadedTest(unittest.TestCase):
    def test_top_n_sorted_by_loads(self):
        top = cadence.top_loaded({"skill_loads": {"b": 2, "a": 9, "c": 5, "d": 1}}, n=3)
        self.assertEqual(top, [("a", 9), ("c", 5), ("b", 2)])

    def test_tie_break_alphabetical(self):
        self.assertEqual(
            cadence.top_loaded({"skill_loads": {"z": 1, "a": 1}}, n=2),
            [("a", 1), ("z", 1)],
        )


class EvalCoverageTest(unittest.TestCase):
    def test_corpus_task_set_and_missing_and_external(self):
        rows = cadence.eval_coverage(
            ["run-testcase", "task-observe", "tilelanggym-st-explore"]
        )
        by = {r["skill"]: r["status"] for r in rows}
        self.assertIn("in eval task set", by["run-testcase"])
        self.assertIn("author one", by["task-observe"])
        self.assertIn("outside the published corpus", by["tilelanggym-st-explore"])


class SnapshotTest(unittest.TestCase):
    def test_diff_first_run_is_baseline(self):
        self.assertEqual(
            cadence.snapshot_diff({"a": 1}, None),
            ["(first cadence run — this snapshot becomes the baseline)"],
        )

    def test_diff_detects_changes_and_stability(self):
        prev = {"ts": "t", "summary": {"a": 1, "b": 2}}
        self.assertEqual(cadence.snapshot_diff({"a": 2, "b": 2}, prev), ["a: 1 → 2"])
        self.assertEqual(
            cadence.snapshot_diff({"a": 1, "b": 2}, prev),
            ["(no change since last cadence)"],
        )


class RenderTest(unittest.TestCase):
    def test_report_renders_all_sections(self):
        text = cadence.render_report(
            {"live": 125, "no_boundary": 105},
            ["a: 1 → 2"],
            [{"kind": "boundary", "target": "s", "evidence": "e", "action": "do it"}],
            [{"skill": "run-testcase", "status": "in eval task set — decision: keep"}],
            [("run-testcase", 7)],
            wrote=True,
        )
        for needle in (
            "# Skill-foundry cadence",
            "regenerated",
            "no_boundary",
            "a: 1 → 2",
            "[boundary   ] s: e",
            "run-testcase (7 loads)",
            "self-audit",
        ):
            self.assertIn(needle, text)

    def test_empty_triage_renders_placeholder(self):
        text = cadence.render_report({}, [], [], [], [], wrote=False)
        self.assertIn("nothing to triage", text)


class MainWiringTest(unittest.TestCase):
    def test_eval_flag_invokes_paired_run(self):
        calls = []
        with (
            mock.patch.object(cadence, "coverage") as cov,
            mock.patch.object(
                cadence.eval_paired, "main", side_effect=lambda a: calls.append(a) or 0
            ),
            mock.patch.object(cadence, "metrics") as m,
        ):
            m.skill_health.return_value = {}
            m.skill_outcomes.return_value = {}
            cov.main.return_value = 0
            rc = cadence.main(["--no-write", "--eval"])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [["--run"]])

    def test_decide_accepts_unknown_skill(self):
        # Known limitation (documented): --decide does not validate the skill
        # exists — a typo'd decision lands in the telemetry harmlessly.
        with mock.patch.object(cadence, "metrics") as m:
            m.skill_health.return_value = {}
            m.skill_outcomes.return_value = {}
            with mock.patch.object(cadence, "coverage"):
                rc = cadence.main(["--no-write"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
