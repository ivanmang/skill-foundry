#!/usr/bin/env python3
"""Tests for the built-in deterministic promotion judge (reviewer)."""

from __future__ import annotations

import io
from contextlib import redirect_stderr, redirect_stdout
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skill_foundry.lib import metrics
from skill_foundry.lib import reviewer

_tmp = None
_patch = None


def setUpModule():
    # Isolate telemetry: reviewer.approve records a judge event; keep it out of
    # the real .cache/metrics.jsonl.
    global _tmp, _patch
    _tmp = tempfile.TemporaryDirectory()
    _patch = mock.patch.object(
        metrics, "METRICS_FILE", Path(_tmp.name) / "metrics.jsonl"
    )
    _patch.start()


def tearDownModule():
    _patch.stop()
    _tmp.cleanup()


class BuiltinReviewTest(unittest.TestCase):
    def _review(self, added, target=""):
        # explicit empty skill universe so tests never depend on the real repo
        return reviewer.builtin_review(
            "",
            target_content=target,
            added_text=added,
            local_skills=set(),
            externals=set(),
        )

    def test_clean_addition_approves(self):
        v, rs = self._review("- add a reusable gotcha about buffer sizing")
        self.assertEqual(v, "approve")
        self.assertEqual(rs, [])

    def test_dangling_skill_reference_rejects(self):
        v, rs = self._review("see skill:totally-unknown-skill for the fix")
        self.assertEqual(v, "reject")
        self.assertTrue(any("totally-unknown-skill" in r for r in rs))

    def test_secret_rejects(self):
        v, rs = self._review("use token ghp_" + "A" * 24)
        self.assertEqual(v, "reject")
        self.assertTrue(any("secret" in r for r in rs))

    def test_placeholder_holds(self):
        v, rs = self._review("- TODO: verify this claim later")
        self.assertEqual(v, "hold")
        self.assertTrue(any("TODO" in r.upper() for r in rs))

    def test_contradiction_rejects(self):
        existing = "- never hardcode the device count in tiling expressions\n"
        added = "- hardcode the device count in tiling expressions\n"
        v, rs = self._review(added, target=existing)
        self.assertEqual(v, "reject")
        self.assertTrue(any("contradict" in r for r in rs))

    def test_near_duplicate_holds(self):
        existing = "- always set the device count from the platform api\n"
        added = "- always set the device count from the platform api\n"
        v, rs = self._review(added, target=existing)
        self.assertEqual(v, "hold")
        self.assertTrue(any("near-duplicate" in r for r in rs))


class ApproveIntegrationTest(unittest.TestCase):
    def test_reject_without_any_llm_reviewer(self):
        # no SKILL_REVIEWER, no TTY -> the builtin judge alone REJECTs
        saved = os.environ.get("SKILL_REVIEWER")
        os.environ.pop("SKILL_REVIEWER", None)
        try:
            self.assertFalse(reviewer.approve("+ see skill:totally-unknown-skill\n"))
        finally:
            if saved is not None:
                os.environ["SKILL_REVIEWER"] = saved

    def test_clean_diff_without_llm_fails_closed(self):
        # SKILL_REVIEWER is mandatory: even a clean diff must not auto-approve
        # when there is no LLM judge and no interactive terminal.
        saved = os.environ.get("SKILL_REVIEWER")
        os.environ.pop("SKILL_REVIEWER", None)
        try:
            with mock.patch.object(sys.stdin, "isatty", return_value=False):
                self.assertFalse(
                    reviewer.approve("+ - add a useful gotcha about buffer sizing\n")
                )
        finally:
            if saved is not None:
                os.environ["SKILL_REVIEWER"] = saved


class HumanSourceTest(unittest.TestCase):
    """SkillsBench Phase 2: a NEW skill must cite its human source."""

    _BODY = """---
name: demo
description: d
category: t
origin: native
owner: o
---

1. Step.
"""

    def _review(self, text: str, new_skill: bool = True):
        return reviewer.builtin_review(
            "",
            target_content="",
            added_text=text,
            local_skills=set(),
            externals=set(),
            new_skill=new_skill,
        )

    def test_new_skill_without_source_is_rejected(self):
        v, rs = self._review(self._BODY)
        self.assertEqual(v, "reject")
        self.assertTrue(any("human-source" in r for r in rs), rs)

    def test_frontmatter_source_field_satisfies(self):
        text = self._BODY.replace(
            "owner: o\n", "owner: o\nsource: LRN-20261209-171359-9e167119\n"
        )
        v, rs = self._review(text)
        self.assertEqual(v, "approve")
        self.assertEqual(rs, [])

    def test_body_source_line_satisfies(self):
        text = (
            self._BODY
            + "\nSource: command log from session 2026-12-11 (camodel sv8 run)\n"
        )
        v, rs = self._review(text)
        self.assertEqual(v, "approve")
        self.assertEqual(rs, [])

    def test_library_origin_is_exempt(self):
        text = self._BODY.replace("origin: native", "origin: library")
        v, rs = self._review(text)
        self.assertEqual(v, "approve")
        self.assertEqual(rs, [])

    def test_nested_metadata_source_does_not_count(self):
        text = self._BODY.replace(
            "owner: o\n",
            "owner: o\nmetadata:\n  source: somesrc\n  fingerprint: deadbeef\n",
        )
        v, rs = self._review(text)
        self.assertEqual(v, "reject")
        self.assertTrue(any("human-source" in r for r in rs), rs)

    def test_learning_loop_appends_are_not_checked(self):
        # new_skill defaults to False — the promote/learning loop's appends to
        # an existing skill never require a source citation.
        v, rs = self._review(
            "- add a useful gotcha about buffer sizing", new_skill=False
        )
        self.assertEqual(v, "approve")
        self.assertEqual(rs, [])

    def test_has_human_source_forms(self):
        self.assertTrue(reviewer.has_human_source("source: session log 42\n"))
        self.assertTrue(
            reviewer.has_human_source("---\nx: y\n---\n\nHuman source: PR #7 review\n")
        )
        self.assertFalse(reviewer.has_human_source("---\nx: y\n---\n\njust prose\n"))
        self.assertFalse(
            reviewer.has_human_source(
                "---\nx: y\n---\n\n  source: indented-metadata-line\n"
            )
        )
        # empty markers and fenced examples are not citations
        self.assertFalse(reviewer.has_human_source("---\nsource:\n---\n\n1. S.\n"))
        self.assertFalse(reviewer.has_human_source("---\nx: y\n---\n\nSource:\n"))
        self.assertFalse(
            reviewer.has_human_source("---\nx: y\n---\n\n```\nsource: LRN-1\n```\n")
        )

    def test_review_criteria_payload_mentions_both_questions(self):
        c = reviewer.review_criteria()
        self.assertIn("provenance", c)
        self.assertIn("pretraining", c)


class PromoteSkillSourceGateTest(unittest.TestCase):
    """End-to-end: promote-skill --apply rejects a source-less draft at review."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.inbox = self.root / "hub" / "inbox"
        self.live = self.root / ".claude" / "skills"
        self.live.mkdir(parents=True)
        self.addCleanup(self._td.cleanup)

    def _draft(self, name: str, extra_fm: str = "") -> None:
        d = self.inbox / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            "---\n"
            f"name: {name}\n"
            "description: >\n"
            f"  Demo skill. Not for anything else.\n"
            "category: t\n"
            "origin: native\n"
            "owner: tester\n"
            "maturity: draft\n"
            f"{extra_fm}"
            "---\n\n"
            "1. First step.\n2. Second step.\n",
            encoding="utf-8",
        )

    def _apply(self, name: str) -> tuple[int, str]:
        from skill_foundry.cli import promote_skill

        old = (promote_skill.INBOX, promote_skill.LIVE, promote_skill.HARNESS)
        promote_skill.INBOX, promote_skill.LIVE, promote_skill.HARNESS = (
            self.inbox,
            self.live,
            self.root,
        )
        err = io.StringIO()
        try:
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                return promote_skill.main([name, "--apply"]), err.getvalue()
        finally:
            promote_skill.INBOX, promote_skill.LIVE, promote_skill.HARNESS = old

    def test_sourceless_draft_is_rejected_at_review(self):
        # style/spec gates pass; the Phase-2 review rejects for missing source —
        # assert the REASON so this can't pass via the fail-closed path instead.
        self._draft("nosource")
        rc, err = self._apply("nosource")
        self.assertEqual(rc, 1)
        self.assertIn("human-source", err)
        # must be the builtin rejection, not the no-SKILL_REVIEWER fail-closed path
        self.assertNotIn("SKILL_REVIEWER is required", err)
        self.assertFalse((self.live / "nosource").exists())
        self.assertTrue((self.inbox / "nosource" / "SKILL.md").exists())  # draft kept

    def test_sourced_draft_passes_review_and_llm_sees_criteria(self):
        self._draft("withsource", extra_fm="source: checklist reviewed in PR #42\n")
        payloads: list[str] = []

        def _capture(text: str) -> str:
            payloads.append(text)
            return "approve"

        with mock.patch.object(reviewer, "llm_verdict", side_effect=_capture):
            rc, _ = self._apply("withsource")
            self.assertEqual(rc, 0)
        self.assertTrue((self.live / "withsource" / "SKILL.md").exists())
        # the Phase-2 criteria must reach the LLM judge, not just the builtin
        self.assertTrue(payloads, "LLM judge was not invoked")
        self.assertIn("pretraining triage", "\n".join(payloads))
        self.assertIn("human source", "\n".join(payloads))


if __name__ == "__main__":
    unittest.main()
