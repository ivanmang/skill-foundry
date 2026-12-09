#!/usr/bin/env python3
"""Guard the skill ↔ task outcome join (docs/skill-outcome-join.md)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from skill_foundry.lib import metrics, outcomes


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class ParseOutcomeTest(unittest.TestCase):
    def test_summary_tsv_pass(self):
        root = Path(tempfile.mkdtemp())
        p = _write(
            root / "benches" / "sv8" / "report" / "SUMMARY.tsv",
            "arm\tpath\tVF\tel_cyc\tstatus\n"
            "softlib\tsoftlib_simt\t1210\t6.77\tPASS\n"
            "simd\tdsl\t1964\t4.17\tPASS\n",
        )
        oc = outcomes.parse(p)
        self.assertEqual(oc["status"], "PASS")
        self.assertEqual(oc["task"], "sv8")
        self.assertEqual(oc["kpi"], "6.77")

    def test_result_tsv_partial(self):
        root = Path(tempfile.mkdtemp())
        p = _write(
            root / "benches" / "sv8" / "RESULT.tsv",
            "arm\tcompile\tgold\tel_per_cyc\na\tPASS\tPASS\t8.45\nb\tFAIL\tn/a\tNA\n",
        )
        oc = outcomes.parse(p)
        self.assertEqual(oc["status"], "PARTIAL")
        self.assertEqual(oc["task"], "sv8")
        self.assertEqual(oc["kpi"], "8.45")

    def test_json_fail(self):
        root = Path(tempfile.mkdtemp())
        p = _write(
            root / "cpu-st.results.json",
            json.dumps(
                {
                    "suite": "cpu-st",
                    "summary": {
                        "passed": 0,
                        "failed": 1,
                        "skipped": 0,
                        "total": 1,
                        "status": "FAIL",
                    },
                    "cases": [{"name": "x", "status": "FAIL", "duration_s": 0.0}],
                }
            ),
        )
        oc = outcomes.parse(p)
        self.assertEqual(oc["status"], "FAIL")
        self.assertEqual(oc["task"], "cpu-st")

    def test_unrecognized_tsv_is_unknown(self):
        p = _write(Path(tempfile.mkdtemp()) / "RESULT.tsv", "a\tb\n1\t2\n")
        self.assertEqual(outcomes.parse(p)["status"], "UNKNOWN")


class FindOutcomeTest(unittest.TestCase):
    def test_prefers_summary_tsv_and_shallow(self):
        root = Path(tempfile.mkdtemp())
        _write(
            root / "benches" / "sv8" / "report" / "SUMMARY.tsv",
            "arm\tstatus\tel_cyc\nx\tPASS\t6.0\n",
        )
        _write(
            root / "benches" / "sv9" / "RESULT.tsv",
            "arm\tcompile\tgold\nx\tFAIL\tPASS\n",
        )
        oc = outcomes.find_outcome(root)
        self.assertIsNotNone(oc)
        self.assertEqual(oc["status"], "PASS")
        self.assertEqual(oc["task"], "sv8")

    def test_no_result_returns_none(self):
        self.assertIsNone(outcomes.find_outcome(Path(tempfile.mkdtemp())))


class SkillOutcomesTest(unittest.TestCase):
    def setUp(self):
        self._old = metrics.METRICS_FILE

    def tearDown(self):
        metrics.METRICS_FILE = self._old

    def _emit(self, metrics_file: Path, event: dict) -> None:
        with metrics_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def test_join_fail_with_skill_signals_wrong_or_not_followed(self):
        tmp = Path(tempfile.mkdtemp())
        _write(
            tmp / "benches" / "sv8" / "report" / "SUMMARY.tsv",
            "arm\tstatus\tel_cyc\nsoftlib\tFAIL\t1.0\n",
        )
        metrics_file = tmp / "metrics.jsonl"
        metrics.METRICS_FILE = metrics_file
        self._emit(
            metrics_file,
            {
                "ts": "2026-11-27T10:00:00+0800",
                "event": "skill.load",
                "event_id": "a",
                "skill": "tilelanggym-st-explore",
                "via": "cli",
                "found": True,
                "trigger": "agent-proactive",
                "reason": "conductor",
                "cwd": str(tmp),
            },
        )
        res = metrics.skill_outcomes()
        row = next(r for r in res["rows"] if r["cwd"] == str(tmp))
        self.assertEqual(row["signal"], "wrong_skill / not_followed")
        self.assertEqual(row["outcome"]["status"], "FAIL")

    def test_join_fail_without_skill_signals_missing(self):
        tmp = Path(tempfile.mkdtemp())
        _write(
            tmp / "RESULT.tsv",
            "arm\tcompile\tgold\nx\tFAIL\tFAIL\n",
        )
        metrics_file = tmp / "metrics.jsonl"
        metrics.METRICS_FILE = metrics_file
        self._emit(
            metrics_file,
            {
                "ts": "2026-11-27T10:00:00+0800",
                "event": "skill.search",
                "event_id": "b",
                "query": "roller",
                "via": "cli",
                "hits": 0,
                "cwd": str(tmp),
            },
        )
        res = metrics.skill_outcomes()
        row = next(r for r in res["rows"] if r["cwd"] == str(tmp))
        self.assertEqual(row["signal"], "missing_skill")
        self.assertEqual(row["missed"], ["roller"])
        self.assertEqual(row["loaded"], [])


if __name__ == "__main__":
    unittest.main()
