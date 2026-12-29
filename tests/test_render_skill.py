"""Snapshot + round-trip + verifier tests for the P0→P2 skill IR stack."""

from __future__ import annotations

import json
import unittest

from skill_foundry.paths import ROOT
from skill_foundry.lib import parse_skill, render_skill, skill_verify

EXAMPLE = ROOT / "docs/examples/formula-block-scale.skill-ir.json"
SNAPSHOT = ROOT / "tests/snapshots/formula-block-scale.skill.md"


def _ir() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class RenderSnapshotTest(unittest.TestCase):
    def test_render_matches_locked_bytes(self):
        """The renderer output is byte-locked to the committed snapshot.

        If this fails because you intentionally changed the renderer, regenerate
        the snapshot with:
            python3 -m skill_foundry.lib.render_skill \
                docs/examples/formula-block-scale.skill-ir.json \
                tests/snapshots/formula-block-scale.skill.md
        """
        rendered = render_skill.render_skill(_ir())
        expected = SNAPSHOT.read_text(encoding="utf-8")
        self.assertEqual(rendered, expected)

    def test_render_is_deterministic(self):
        self.assertEqual(
            render_skill.render_skill(_ir()), render_skill.render_skill(_ir())
        )


class RoundTripTest(unittest.TestCase):
    def test_round_trip_is_exact(self):
        """parse(render(ir)) == ir — the fixed-section form round-trips byte-for-byte."""
        recovered = parse_skill.parse_skill(render_skill.render_skill(_ir()))["ir"]
        self.assertEqual(recovered, _ir())

    def test_round_trip_is_lossless(self):
        result = parse_skill.parse_skill(render_skill.render_skill(_ir()))
        self.assertEqual(result["completeness"], "full")
        self.assertEqual(result["unrecovered"], [])


class VerifyExampleTest(unittest.TestCase):
    def test_example_has_no_errors(self):
        errors = [f for f in skill_verify.verify_skill(_ir()) if f.severity == "error"]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
