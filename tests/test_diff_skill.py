"""Tests for the P3 semantic diff / three-way / reconcile engine."""

from __future__ import annotations

import copy
import json
import unittest

from skill_foundry.paths import ROOT
from skill_foundry.lib import diff_skill, render_skill

EXAMPLE = ROOT / "docs/examples/formula-block-scale.skill-ir.json"


def _ir() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class ThreeWayTest(unittest.TestCase):
    def test_semantic_change_is_flagged(self):
        b = _ir()
        a = copy.deepcopy(b)
        a["trigger"]["exclusions"].append("new-exclusion")
        res = diff_skill.three_way(b, a)
        self.assertTrue(
            any(
                c.path.startswith("trigger.exclusions") for c in res["semantic_changes"]
            )
        )
        self.assertEqual(res["cosmetic_changes"], [])

    def test_cosmetic_change_is_not_semantic(self):
        b = _ir()
        a = copy.deepcopy(b)
        a["identity"]["title"] = "Block scale (renamed)"
        res = diff_skill.three_way(b, a)
        self.assertEqual(res["semantic_changes"], [])
        self.assertTrue(
            any(c.path == "identity.title" for c in res["cosmetic_changes"])
        )

    def test_prose_diff_nonempty_on_change(self):
        b = _ir()
        a = copy.deepcopy(b)
        a["boundary"]["not_for"].append("quantization")
        res = diff_skill.three_way(b, a)
        self.assertTrue(res["prose_diff"])


class ReconcileTest(unittest.TestCase):
    def test_reconcile_recovers_prose_edit(self):
        b = _ir()
        prose = render_skill.render_skill(b)
        prose = prose.replace(
            "## Routing exclusions\n- column-scale",
            "## Routing exclusions\n- column-scale\n- quantization",
        )
        res = diff_skill.reconcile(b, prose)
        self.assertTrue(
            any("quantization" in str(c.after) for c in res["applied_changes"])
        )

    def test_reconcile_clean_roundtrip_has_no_conflicts(self):
        b = _ir()
        prose = render_skill.render_skill(b)
        res = diff_skill.reconcile(b, prose)
        self.assertEqual(res["completeness"], "full")
        self.assertEqual(res["conflicts"], [])


if __name__ == "__main__":
    unittest.main()
