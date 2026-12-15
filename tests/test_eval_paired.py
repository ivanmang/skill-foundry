#!/usr/bin/env python3
"""Paired (with/without) evaluation — SKILLSBENCH_PLAN.md Phase 4 tests."""

from __future__ import annotations

import re
import unittest
from unittest import mock

from skill_foundry.workflow import eval_paired as ep


class _FakeMetrics:
    def __init__(self):
        self._events: list[dict] = []

    def record(self, event: str, **fields):
        e = {"event": event, "event_id": f"e{len(self._events)}", **fields}
        self._events.append(e)
        return e["event_id"]

    def events(self):
        return list(self._events)


class TaskSetTest(unittest.TestCase):
    """The checked-in task set stays valid: ids, skills, verifiers."""

    def test_task_set_loads_and_is_wellformed(self):
        tasks = ep.load_tasks()
        self.assertGreaterEqual(len(tasks), 1)
        ids = [t["id"] for t in tasks]
        self.assertEqual(len(ids), len(set(ids)))
        for t in tasks:
            self.assertTrue((ep.SKILLS / t["skill"] / "SKILL.md").is_file(), t["skill"])
            v = t["verifier"]
            for pattern in v.get("must") or []:
                re.compile(pattern)
            for pattern in (v.get("any_of") or {}).get("patterns") or []:
                re.compile(pattern)

    def test_pilot_covers_generic_suspects_and_domain(self):
        skills = {t["skill"] for t in ep.load_tasks()}
        for suspect in (
            "markdown-compliance-quality-checker",
            "markdown-punctuation-quality-checker",
            "markdown-filename-quality-checker",
            "general-markdown-quality-checker",
            "git-version-management",
            "extract-logs",
            "run-testcase",
        ):
            self.assertIn(suspect, skills)


class VerifyTest(unittest.TestCase):
    def test_must_all_and_any_of_k(self):
        v = {"must": ["alpha", "beta"], "any_of": {"patterns": ["x", "y", "z"], "k": 2}}
        self.assertTrue(ep.verify(v, "alpha beta x y"))
        self.assertFalse(ep.verify(v, "alpha beta x"))  # k unmet
        self.assertFalse(ep.verify(v, "alpha x y"))  # must unmet

    def test_case_insensitive_and_defaults(self):
        self.assertTrue(ep.verify({"must": ["FAILED"]}, "the tests Failed"))
        self.assertTrue(ep.verify({"any_of": {"patterns": ["a", "b"], "k": 2}}, "A B"))
        self.assertTrue(ep.verify({}, "anything"))


class ArmPromptTest(unittest.TestCase):
    """Arms differ ONLY by the skill block — the deny-list is explicit."""

    def setUp(self):
        self.task = next(t for t in ep.load_tasks() if t["skill"] == "run-testcase")

    def test_with_arm_embeds_routed_skill(self):
        prompt = ep.arm_prompt(self.task, "with")
        self.assertIn(ep.WITH_HEADER, prompt)
        self.assertIn("run_cpu.py", prompt)  # distinctive body content routed in

    def test_without_arm_has_deny_note_and_no_skill_content(self):
        prompt = ep.arm_prompt(self.task, "without")
        self.assertIn("unavailable in this session", prompt)
        self.assertNotIn(ep.WITH_HEADER, prompt)
        self.assertNotIn("run_cpu.py", prompt)  # skill content truly absent


class SummarizeTest(unittest.TestCase):
    def _ev(self, task, arm, success, wall):
        return {"task": task, "arm": arm, "success": success, "wall_s": wall}

    def test_outcomes(self):
        tasks = [
            {"id": "t1", "skill": "s1"},
            {"id": "t2", "skill": "s2"},
            {"id": "t3", "skill": "s3"},
            {"id": "t4", "skill": "s4"},
        ]
        events = [
            self._ev("t1", "with", True, 30),
            self._ev("t1", "without", False, 30),
            self._ev("t2", "with", False, 30),
            self._ev("t2", "without", True, 30),
            self._ev("t3", "with", True, 20),
            self._ev("t3", "without", True, 40),
            self._ev("t4", "with", False, 30),
            self._ev("t4", "without", False, 30),
        ]
        rows = {r["task"]: r for r in ep.summarize(tasks, events)}
        self.assertEqual(rows["t1"]["outcome"], "with-wins")
        self.assertEqual(rows["t2"]["outcome"], "without-wins")
        self.assertEqual(rows["t3"]["outcome"], "with-wins (effort)")
        self.assertEqual(rows["t4"]["outcome"], "both-fail")
        self.assertEqual(rows["t4"]["with_runs"], 1)

    def test_tie_and_incomplete(self):
        tasks = [{"id": "t1", "skill": "s1"}, {"id": "t2", "skill": "s2"}]
        events = [
            self._ev("t1", "with", True, 30),
            self._ev("t1", "without", True, 35),
            self._ev("t2", "with", True, 30),  # without never ran
        ]
        rows = {r["task"]: r for r in ep.summarize(tasks, events)}
        self.assertEqual(rows["t1"]["outcome"], "tie")
        self.assertEqual(rows["t2"]["outcome"], "incomplete")

    def test_repeat_runs_aggregate_best_result(self):
        tasks = [{"id": "t1", "skill": "s1"}]
        events = [
            self._ev("t1", "with", False, 10),
            self._ev("t1", "with", True, 20),
            self._ev("t1", "without", False, 10),
        ]
        self.assertEqual(ep.summarize(tasks, events)[0]["outcome"], "with-wins")


class RecommendTest(unittest.TestCase):
    def test_rules(self):
        rows = [
            {"skill": "winner", "task": "a", "outcome": "with-wins"},
            {"skill": "loser", "task": "a", "outcome": "without-wins"},
            {"skill": "tier", "task": "a", "outcome": "tie"},
            {"skill": "bothfail", "task": "a", "outcome": "both-fail"},
            {"skill": "partial", "task": "a", "outcome": "with-wins"},
            {"skill": "partial", "task": "b", "outcome": "tie"},
            {"skill": "incomplete", "task": "a", "outcome": "incomplete"},
        ]
        advice = ep.recommend(rows)
        self.assertIn("keep", advice["winner"])
        self.assertIn("retire", advice["loser"])
        self.assertIn("fix boundary", advice["tier"])
        self.assertIn("inconclusive", advice["bothfail"])
        self.assertIn("keep", advice["partial"])  # a demonstrated win outranks a tie
        self.assertIn("incomplete", advice["incomplete"])


class RecordAndDecideTest(unittest.TestCase):
    def test_run_arm_records_event(self):
        fake = _FakeMetrics()
        task = {
            "id": "t1",
            "skill": "run-testcase",
            "prompt": "p",
            "verifier": {"must": ["ok"]},
        }
        result = {
            "ok": True,
            "output": "ok result",
            "wall_s": 1.0,
            "tool_calls": 0,
            "tokens": None,
            "model": "m",
        }
        with (
            mock.patch.object(ep, "metrics", fake),
            mock.patch.object(ep, "_execute_payload", return_value=result),
        ):
            out = ep.run_arm(task, "with", "run1")
        self.assertTrue(out["verified"])
        ev = fake.events()[0]
        self.assertEqual(ev["event"], "skill.eval")
        self.assertEqual(ev["skill"], "run-testcase")
        self.assertTrue(ev["success"])

    def test_eval_events_scoping(self):
        fake = _FakeMetrics()
        fake._events = [
            {
                "event": "skill.eval",
                "run_id": "r1",
                "arm": "with",
                "task": "t",
                "success": True,
            },
            {
                "event": "skill.eval",
                "run_id": "r2",
                "arm": "without",
                "task": "t",
                "success": False,
            },
            {"event": "skill.load"},  # other telemetry types pass through unfiltered
        ]
        with mock.patch.object(ep, "metrics", fake):
            self.assertEqual(len(ep.eval_events()), 2)
            self.assertEqual(len(ep.eval_events("r1")), 1)
            self.assertEqual(ep.eval_events("r1")[0]["arm"], "with")
            self.assertEqual(len(ep.eval_events("latest")), 1)
            self.assertEqual(ep.eval_events("latest")[0]["run_id"], "r2")
            self.assertEqual(ep.eval_events("nope"), [])

    def test_decision_events_latest_wins(self):
        fake = _FakeMetrics()
        with mock.patch.object(ep, "metrics", fake):
            fake.record("skill.eval.decision", skill="s1", verdict="fix", reason="r1")
            fake.record(
                "skill.eval.decision", skill="s1", verdict="retire", reason="r2"
            )
            d = ep.decision_events()
        self.assertEqual(d["s1"]["verdict"], "retire")


class CoverageEvalSectionTest(unittest.TestCase):
    def test_renders_evals_with_injected_data(self):
        from skill_foundry.workflow import coverage

        data = {
            "rows": [
                {
                    "skill": "demo",
                    "task": "t1",
                    "with_pass": True,
                    "without_pass": False,
                    "outcome": "with-wins",
                    "with_wall": 10.0,
                    "without_wall": 20.0,
                }
            ],
            "advice": {"demo": "keep — skill wins on quality or effort"},
            "decisions": {"demo": {"verdict": "keep", "reason": "won quality"}},
        }
        md = coverage.render_markdown(
            {"skill_loads": {}, "skill_searches": {}},
            None,
            audit_rows=[],
            eval_data=data,
        )
        self.assertIn("## Skill evals", md)
        self.assertIn("with-wins", md)
        self.assertIn("keep — won quality", md)

    def test_empty_evals_render_placeholder(self):
        from skill_foundry.workflow import coverage

        md = coverage.render_markdown(
            {"skill_loads": {}, "skill_searches": {}}, None, audit_rows=[], eval_data={}
        )
        self.assertIn("no paired runs recorded yet", md)


if __name__ == "__main__":
    unittest.main()
