"""Tests for the optional SkillDAG relations block."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from skill_foundry.lib import validate_skills as vs


def _skill(root: Path, name: str, body: str) -> None:
    d = root / name
    d.mkdir()
    (d / "SKILL.md").write_text(body, encoding="utf-8")


class RelationsTest(unittest.TestCase):
    def test_missing_relations_is_valid(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _skill(root, "a", "---\nname: a\ndescription: x\n---\n# A\n")
            known = {"a"}
            self.assertEqual(vs.check_relations(root / "a", known), [])

    def test_valid_relations(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _skill(
                root,
                "a",
                "---\nname: a\ndescription: x\nrelations:\n  depends_on: [b]\n  composes_with: c\n---\n# A\n",
            )
            _skill(root, "b", "---\nname: b\ndescription: y\n---\n# B\n")
            known = {"a", "b", "c"}
            self.assertEqual(vs.check_relations(root / "a", known), [])

    def test_unknown_type_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _skill(
                root,
                "a",
                "---\nname: a\ndescription: x\nrelations:\n  calls: [b]\n---\n# A\n",
            )
            errs = vs.check_relations(root / "a", {"a", "b"})
            self.assertTrue(any("unknown relation type" in e for e in errs))

    def test_self_edge_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _skill(
                root,
                "a",
                "---\nname: a\ndescription: x\nrelations:\n  depends_on: [a]\n---\n# A\n",
            )
            errs = vs.check_relations(root / "a", {"a"})
            self.assertTrue(any("targets itself" in e for e in errs))

    def test_unknown_target_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _skill(
                root,
                "a",
                "---\nname: a\ndescription: x\nrelations:\n  depends_on: [missing]\n---\n# A\n",
            )
            errs = vs.check_relations(root / "a", {"a"})
            self.assertTrue(any("unknown skill" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
