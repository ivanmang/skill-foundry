#!/usr/bin/env python3
"""Guard the auto-generated routing-report verb (`routing-report --st …`)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from skill_foundry.cli import routing_report
from skill_foundry.lib import metrics


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class RoutingReportBuildTest(unittest.TestCase):
    def setUp(self):
        self._old = metrics.METRICS_FILE

    def tearDown(self):
        metrics.METRICS_FILE = self._old

    def _repo(self, summary_rows: str) -> Path:
        repo = Path(tempfile.mkdtemp())
        node = repo / "benches" / "sv8" / "report"
        _write(
            node / "SUMMARY.tsv",
            "arm\tpath\tVF\tel_cyc\tstatus\n" + summary_rows,
        )
        _write(
            node / "arms.yaml",
            "st: sv8\nspine:\n  - id: a\n  - id: b\ntrail:\n  - id: trail-skill\n",
        )
        _write(
            node / "gaps.md",
            "# gaps\n\n## Open gaps\n\n- **a**: missing mid_in_el_cyc\n",
        )
        return repo

    def _emit(self, mf: Path, event: dict) -> None:
        with mf.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def test_session_scoping_and_pass(self):
        repo = self._repo("a\tx\t1\t1.0\tPASS\nb\ty\t2\t2.0\tPASS\n")
        mf = Path(tempfile.mkdtemp()) / "m.jsonl"
        metrics.METRICS_FILE = mf
        self._emit(
            mf,
            {
                "event": "skill.load",
                "skill": "x-skill",
                "found": True,
                "session": "AAA",
            },
        )
        self._emit(
            mf,
            {
                "event": "skill.load",
                "skill": "y-skill",
                "found": True,
                "session": "BBB",
            },
        )

        d = routing_report.build("AAA", st="sv8", repo=repo)
        self.assertEqual([u["skill"] for u in d["skills_used"]], ["x-skill"])
        self.assertEqual(d["at_a_glance"]["status"], "PASS")
        self.assertEqual(d["at_a_glance"]["signal"], "")
        self.assertEqual(d["st_outcome"]["open_gaps"], 1)
        self.assertEqual(d["st_outcome"]["trail"], ["trail-skill"])

    def test_fail_with_loaded_skill_signals_wrong(self):
        repo = self._repo("a\tx\t1\t1.0\tFAIL\n")
        mf = Path(tempfile.mkdtemp()) / "m.jsonl"
        metrics.METRICS_FILE = mf
        self._emit(
            mf,
            {"event": "skill.load", "skill": "x-skill", "found": True, "session": "S"},
        )

        d = routing_report.build("S", st="sv8", repo=repo)
        self.assertEqual(d["at_a_glance"]["status"], "FAIL")
        self.assertEqual(d["at_a_glance"]["signal"], "wrong_skill / not_followed")

    def test_fail_without_skill_signals_missing(self):
        repo = self._repo("a\tx\t1\t1.0\tFAIL\n")
        mf = Path(tempfile.mkdtemp()) / "m.jsonl"
        metrics.METRICS_FILE = mf
        self._emit(
            mf, {"event": "skill.search", "query": "roller", "hits": 0, "session": "S"}
        )

        d = routing_report.build("S", st="sv8", repo=repo)
        self.assertEqual(d["at_a_glance"]["signal"], "missing_skill")
        self.assertEqual(d["missed"], [{"kind": "search", "name": "roller"}])

    def test_generic_cwd_outcome(self):
        cwd = Path(tempfile.mkdtemp())
        _write(
            cwd / "RESULT.tsv", "arm\tcompile\tgold\tel_per_cyc\nx\tFAIL\tFAIL\t0.5\n"
        )
        mf = Path(tempfile.mkdtemp()) / "m.jsonl"
        metrics.METRICS_FILE = mf
        self._emit(
            mf,
            {
                "event": "skill.load",
                "skill": "x-skill",
                "found": True,
                "session": "S",
                "cwd": str(cwd),
            },
        )
        d = routing_report.build("S", cwd=str(cwd))
        self.assertEqual(d["task"], str(Path(cwd).resolve()))
        self.assertEqual(d["at_a_glance"]["status"], "FAIL")
        self.assertEqual(d["st_outcome"]["kind"], "simple")
        self.assertEqual(d["at_a_glance"]["signal"], "wrong_skill / not_followed")

    def test_task_scoping_for_st(self):
        # sp6 spine + two task-tagged loads (sp6 vs sv8); --st sp6 must pick sp6's.
        repo = Path(tempfile.mkdtemp())
        _write(
            repo / "benches" / "sp6" / "report" / "SUMMARY.tsv",
            "arm\tstatus\nsp6arm\tPASS\n",
        )
        mf = Path(tempfile.mkdtemp()) / "m.jsonl"
        metrics.METRICS_FILE = mf
        self._emit(
            mf,
            {
                "event": "skill.load",
                "skill": "sp6-skill",
                "found": True,
                "session": "S",
                "task": "tilelangGym/sp6",
            },
        )
        self._emit(
            mf,
            {
                "event": "skill.load",
                "skill": "sv8-skill",
                "found": True,
                "session": "S",
                "task": "tilelangGym/sv8",
            },
        )

        d = routing_report.build("S", st="sp6", repo=repo)
        self.assertEqual([u["skill"] for u in d["skills_used"]], ["sp6-skill"])

    def test_notes_appended_before_regenerate(self):
        repo = self._repo("a\tx\t1\t1.0\tPASS\n")
        mf = Path(tempfile.mkdtemp()) / "m.jsonl"
        metrics.METRICS_FILE = mf
        self._emit(
            mf,
            {"event": "skill.load", "skill": "x-skill", "found": True, "session": "S"},
        )

        d = routing_report.build("S", st="sv8", repo=repo)
        notes = "## Why rejected\n\n- `block-scale` — wrong math\n"
        md = routing_report.render_markdown(d, notes=notes)
        self.assertIn("## Maintained notes (human-added)", md)
        self.assertIn("- `block-scale` — wrong math", md)
        self.assertLess(md.index("## Maintained notes"), md.index("## Regenerate"))


if __name__ == "__main__":
    unittest.main()
