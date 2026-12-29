"""Regression tests for teach.py capture triage (`--noise` → rejected)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skill_foundry.cli import promote, teach
from skill_foundry.lib import metrics

_tmp = None
_patch = None


def setUpModule():
    # Isolate telemetry: teach.main records a capture event; keep it out of the
    # real .cache/metrics.jsonl.
    global _tmp, _patch
    _tmp = tempfile.TemporaryDirectory()
    _patch = mock.patch.object(
        metrics, "METRICS_FILE", Path(_tmp.name) / "metrics.jsonl"
    )
    _patch.start()


def tearDownModule():
    _patch.stop()
    _tmp.cleanup()


class TeachNoiseTest(unittest.TestCase):
    def _run(self, extra: list[str], learnings: Path) -> int:
        return teach.main(
            [
                "--wrong",
                "w",
                "--correct",
                "c",
                "--action",
                "a",
                "--skill",
                "foo",
                "--context",
                "test",
                "--file",
                str(learnings),
            ]
            + extra
        )

    def _entries(self, learnings: Path) -> list[dict]:
        return promote.parse_entries(learnings.read_text(encoding="utf-8"))

    def test_noise_flag_writes_rejected(self):
        learnings = Path(tempfile.mkdtemp()) / "recent.md"
        rc = self._run(["--noise"], learnings)
        self.assertEqual(rc, 0)
        entries = self._entries(learnings)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["status"], "rejected")

    def test_default_writes_pending(self):
        learnings = Path(tempfile.mkdtemp()) / "recent.md"
        rc = self._run([], learnings)
        self.assertEqual(rc, 0)
        entries = self._entries(learnings)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["status"], "pending")

    def test_triage_reusable_answers(self):
        with mock.patch("builtins.input", side_effect=["n"]):
            self.assertFalse(teach.triage_reusable())
        with mock.patch("builtins.input", side_effect=[""]):
            self.assertTrue(teach.triage_reusable())
        with mock.patch("builtins.input", side_effect=["y"]):
            self.assertTrue(teach.triage_reusable())
        with mock.patch("builtins.input", side_effect=["maybe", "no"]):
            self.assertFalse(teach.triage_reusable())


if __name__ == "__main__":
    unittest.main()
