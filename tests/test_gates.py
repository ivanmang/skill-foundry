#!/usr/bin/env python3
"""Promotion gates: size on a CI diff, and retirement as the one allowed edit."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from skill_foundry.lib import gates


class AddOnlyRetirementTest(unittest.TestCase):
    def test_content_removal_is_blocked(self):
        old = "maturity: ready\n- keep this check\n"
        new = "maturity: ready\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))

    def test_maturity_retirement_is_allowed(self):
        old = "---\nname: demo\nmaturity: ready\n---\n\n- keep this check\n"
        new = "---\nname: demo\nmaturity: deprecated\n---\n\n- keep this check\n"
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_retirement_plus_another_removal_is_blocked(self):
        old = "maturity: ready\n- keep this check\n"
        new = "maturity: deprecated\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))


class DescriptionExemptionTest(unittest.TestCase):
    def test_description_rewrite_is_allowed(self):
        old = (
            "---\nname: demo\ndescription: broken: colon here\ncategory: t\n---\n"
            "- keep this check\n"
        )
        new = (
            "---\nname: demo\ndescription: |-\n  broken: colon here\ncategory: t\n---\n"
            "- keep this check\n"
        )
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_description_block_scalar_continuation_removal_is_allowed(self):
        old = (
            "---\nname: demo\ndescription: |-\n  one\n  two\ncategory: t\n---\n"
            "- keep this check\n"
        )
        new = (
            "---\nname: demo\ndescription: |-\n  one\ncategory: t\n---\n"
            "- keep this check\n"
        )
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_non_description_removal_still_blocked(self):
        old = "---\nname: demo\ndescription: t\ncategory: t\n---\n- keep this check\n"
        new = "---\nname: demo\ndescription: t\ncategory: t\n---\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))

    def test_description_inside_body_is_not_exempt(self):
        old = "---\nname: demo\n---\ndescription: not frontmatter\n"
        new = "---\nname: demo\n---\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("not frontmatter" in v for v in violations))


class CategoryExemptionTest(unittest.TestCase):
    """Frontmatter `category` re-homes are discovery metadata, like description."""

    def test_category_rehome_is_allowed(self):
        old = "---\nname: demo\ndescription: t\ncategory: run\n---\n- keep this check\n"
        new = "---\nname: demo\ndescription: t\ncategory: tilelang\n---\n- keep this check\n"
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_body_removal_still_blocked_alongside_category_edit(self):
        old = "---\nname: demo\ndescription: t\ncategory: run\n---\n- keep this check\n"
        new = "---\nname: demo\ndescription: t\ncategory: tilelang\n---\n"
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))


class RelationsExemptionTest(unittest.TestCase):
    """Frontmatter `relations` rewiring is discovery metadata (SkillDAG edges)."""

    def test_relations_rewrite_is_allowed(self):
        old = (
            "---\nname: demo\ndescription: t\ncategory: t\nrelations:\n"
            "  composes_with: [a]\n---\n- keep this check\n"
        )
        new = (
            "---\nname: demo\ndescription: t\ncategory: t\nrelations:\n"
            "  composes_with: [a, b]\n  similar_to: [c]\n---\n- keep this check\n"
        )
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_relations_removal_is_allowed(self):
        old = (
            "---\nname: demo\ndescription: t\ncategory: t\nrelations:\n"
            "  composes_with: [a]\n---\n- keep this check\n"
        )
        new = "---\nname: demo\ndescription: t\ncategory: t\n---\n- keep this check\n"
        self.assertEqual(gates.check_add_only(old, new), [])

    def test_body_removal_still_blocked_alongside_relations_edit(self):
        old = (
            "---\nname: demo\ndescription: t\ncategory: t\nrelations:\n"
            "  composes_with: [a]\n---\n- keep this check\n"
        )
        new = (
            "---\nname: demo\ndescription: t\ncategory: t\nrelations:\n"
            "  composes_with: [a, b]\n---\n"
        )
        violations = gates.check_add_only(old, new)
        self.assertTrue(any("keep this check" in v for v in violations))


class VendorSnapshotSizeTest(unittest.TestCase):
    """Verbatim references/ snapshots from a registered source don't count
    toward the size cap; modified copies still do."""

    def _build(self, td: Path, identical: bool):
        src = td / "src"
        (src / "case-writing").mkdir(parents=True)
        body = "# upstream\n" + "measured line\n" * 30
        (src / "case-writing" / "x.md").write_text(body)
        repo = td / "repo"
        skill = repo / ".claude" / "skills" / "native-skill"
        (skill / "references" / "case-writing").mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            "---\nname: native-skill\ndescription: t\ncategory: t\n"
            "origin: native\n---\n"
        )
        (skill / "references" / "case-writing" / "x.md").write_text(
            body if identical else body + "\n# local edit\n"
        )
        diff = (
            "+++ b/.claude/skills/native-skill/references/case-writing/x.md\n"
            + "".join("+line\n" for _ in range(30))
        )
        return diff, [src]

    def test_verified_snapshot_is_exempt(self):
        with tempfile.TemporaryDirectory() as td:
            with (
                mock.patch.object(gates, "ROOT", Path(td) / "repo"),
                mock.patch.object(
                    gates, "_local_source_roots", return_value=[Path(td) / "src"]
                ),
            ):
                diff, roots = self._build(Path(td), identical=True)
                path = ".claude/skills/native-skill/references/case-writing/x.md"
                self.assertTrue(gates._vendor_verified(path, roots))
                self.assertEqual(gates.scoped_added_line_count(diff), 0)

    def test_modified_copy_still_counts(self):
        with tempfile.TemporaryDirectory() as td:
            with (
                mock.patch.object(gates, "ROOT", Path(td) / "repo"),
                mock.patch.object(
                    gates, "_local_source_roots", return_value=[Path(td) / "src"]
                ),
            ):
                diff, roots = self._build(Path(td), identical=False)
                path = ".claude/skills/native-skill/references/case-writing/x.md"
                self.assertFalse(gates._vendor_verified(path, roots))
                self.assertEqual(gates.scoped_added_line_count(diff), 30)

    def test_committed_record_verifies_without_local_source(self):
        """The CI path: hub/imports/<src>/extends.json sha256 records exempt
        vendored files even when no source tree exists on the machine."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            with mock.patch.object(gates, "ROOT", td / "repo"):
                diff, roots = self._build(td, identical=True)
                path = ".claude/skills/native-skill/references/case-writing/x.md"
                import hashlib

                rec_dir = td / "repo" / "hub" / "imports" / "test-src"
                rec_dir.mkdir(parents=True)
                rec_dir.joinpath("extends.json").write_text(
                    json.dumps(
                        {
                            "version": 1,
                            "source": "test-src",
                            "files": [
                                {
                                    "path": path,
                                    "sha256": hashlib.sha256(
                                        (td / "repo" / path).read_bytes()
                                    ).hexdigest(),
                                    "source_path": "case-writing/x.md",
                                }
                            ],
                        }
                    )
                )
                # no local roots at all — only the committed record
                self.assertTrue(gates._vendor_verified(path, roots=[]))
                self.assertEqual(gates.scoped_added_line_count(diff), 0)
                # a drifted file fails the record and counts again
                (td / "repo" / path).write_text("# drifted\n")
                self.assertFalse(gates._vendor_verified(path, roots=[]))


class CiBinaryDiffTest(unittest.TestCase):
    """Binary references (PNG charts, decks) must not crash the CI add-only gate."""

    def _git(self, root: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

    def test_binary_reference_in_diff_is_skipped_not_crashed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._git(root, "init", "-q")
            self._git(root, "config", "user.email", "t@example.com")
            self._git(root, "config", "user.name", "t")
            skill = root / ".claude" / "skills" / "bin-skill"
            (skill / "references").mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\nname: bin-skill\n---\n- keep this check\n", encoding="utf-8"
            )
            self._git(root, "add", "-A")
            self._git(root, "commit", "-qm", "base")
            (skill / "SKILL.md").write_text(
                "---\nname: bin-skill\n---\n", encoding="utf-8"
            )
            (skill / "references" / "chart.png").write_bytes(
                b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4
            )
            self._git(root, "add", "-A")
            self._git(root, "commit", "-qm", "drop check + add binary chart")
            with mock.patch.object(gates, "ROOT", root):
                violations = gates._ci_add_only_violations("HEAD~1")
            # no crash — and the text removal in the same diff is still caught
            self.assertTrue(any("keep this check" in v for v in violations))


class DiffSizeTest(unittest.TestCase):
    def test_size_cap_matches_promote(self):
        under = "\n".join("+" + "x" for _ in range(gates.MAX_DIFF_LINES))
        over = under + "\n+one more"
        self.assertEqual(gates.check_size_text(under), [])
        violations = gates.check_size_text(over)
        self.assertEqual(
            violations,
            [
                f"diff adds {gates.MAX_DIFF_LINES + 1} lines (max {gates.MAX_DIFF_LINES})"
            ],
        )

    def test_ci_diff_uses_the_same_size_and_add_only_gates(self):
        retired = "--- a/SKILL.md\n+++ b/SKILL.md\n@@\n-maturity: ready\n+maturity: deprecated\n"
        self.assertEqual(gates.add_only_violations(retired), [])
        self.assertEqual(gates.check_size_text(retired), [])
        deleted = retired + "-keep this check\n"
        self.assertTrue(
            any("keep this check" in v for v in gates.add_only_violations(deleted))
        )


class LibraryVendorSizeTest(unittest.TestCase):
    def _skill(self, root: Path, name: str, origin: str) -> None:
        d = root / ".claude" / "skills" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: t\ncategory: t\norigin: {origin}\n---\n",
            encoding="utf-8",
        )

    def test_library_origin_files_are_exempt_from_size(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._skill(root, "libskill", "library")
            self._skill(root, "nativeskill", "native")
            diff = (
                "+++ b/.claude/skills/libskill/ref.md\n+one\n+two\n"
                "+++ b/.claude/skills/nativeskill/SKILL.md\n+three\n"
            )
            old_root = gates.ROOT
            gates.ROOT = root
            try:
                # only the native skill's line counts; library snapshot is exempt
                self.assertEqual(gates.scoped_added_line_count(diff), 1)
            finally:
                gates.ROOT = old_root


@contextmanager
def _patched_root(root: Path):
    old = gates.ROOT
    gates.ROOT = root
    try:
        yield
    finally:
        gates.ROOT = old


class LibraryFingerprintGateTest(unittest.TestCase):
    """The size-cap waiver for `origin: library` skills requires a verified
    manifest-backed fingerprint over the vendored references/."""

    def _library_skill(
        self,
        root: Path,
        name: str,
        source: str = "mysrc",
        refs: dict | None = None,
        fingerprint_override: str | None = None,
    ) -> tuple[Path, str]:
        refs = refs or {"ref.md": "original\n"}
        refs_dir = root / ".claude" / "skills" / name / "references"
        for rel, content in refs.items():
            p = refs_dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        files = sorted(refs)
        fingerprint = gates._fingerprint_files(refs_dir, files)

        d = root / ".claude" / "skills" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: t\ncategory: t\norigin: library\n"
            f"owner: skills-library\nmaturity: ready\nmetadata:\n  source: {source}\n"
            f"  fingerprint: {fingerprint_override or fingerprint}\n---\n- body\n",
            encoding="utf-8",
        )
        mp = root / "hub" / "imports" / source / "manifest.json"
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(
            json.dumps(
                {
                    "candidates": [
                        {"name": name, "fingerprint": fingerprint, "files": files}
                    ]
                }
            ),
            encoding="utf-8",
        )
        return refs_dir, fingerprint

    def test_verbatim_snapshot_is_clean(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._library_skill(root, "libskill")
            with _patched_root(root):
                self.assertEqual(gates.library_origin_violations(), [])

    def test_tampered_reference_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            refs_dir, _ = self._library_skill(root, "libskill")
            (refs_dir / "ref.md").write_text("tampered\n", encoding="utf-8")
            with _patched_root(root):
                violations = gates.library_origin_violations()
            self.assertTrue(any("references/ hash" in v for v in violations))

    def test_fingerprint_mismatch_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._library_skill(root, "libskill", fingerprint_override="0" * 64)
            with _patched_root(root):
                violations = gates.library_origin_violations()
            self.assertTrue(any("metadata.fingerprint" in v for v in violations))

    def test_missing_manifest_candidate_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._library_skill(root, "libskill")
            (root / "hub" / "imports" / "mysrc" / "manifest.json").unlink()
            with _patched_root(root):
                violations = gates.library_origin_violations()
            self.assertTrue(any("no manifest candidate" in v for v in violations))

    def test_missing_metadata_source_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = root / ".claude" / "skills" / "libskill"
            d.mkdir(parents=True, exist_ok=True)
            (d / "SKILL.md").write_text(
                "---\nname: libskill\ndescription: t\ncategory: t\n"
                "origin: library\nowner: skills-library\nmaturity: ready\n---\n- body\n",
                encoding="utf-8",
            )
            with _patched_root(root):
                violations = gates.library_origin_violations()
            self.assertTrue(any("no metadata.source" in v for v in violations))


if __name__ == "__main__":
    unittest.main()


class MoveExemptionTest(unittest.TestCase):
    def test_moved_bodies_matches_stripped_lines(self):
        removed = ["line one", "line two", "unique"]
        others = ["line one\nline two\nextra"]
        self.assertEqual(gates._moved_bodies(removed, others), {"line one", "line two"})

    def test_moved_bodies_empty_when_no_match(self):
        self.assertEqual(gates._moved_bodies(["gone"], ["still here"]), set())


class RestructureSizeTest(unittest.TestCase):
    def test_is_restructure_when_content_moves_within_skill(self):
        diff = """diff --git a/.claude/skills/foo/SKILL.md b/.claude/skills/foo/SKILL.md
--- a/.claude/skills/foo/SKILL.md
+++ b/.claude/skills/foo/SKILL.md
-long procedure step one
+short router
diff --git a/.claude/skills/foo/references/original.md b/.claude/skills/foo/references/original.md
--- /dev/null
+++ b/.claude/skills/foo/references/original.md
+long procedure step one
"""
        self.assertTrue(gates._is_restructure_diff(diff))

    def test_is_not_restructure_for_pure_addition(self):
        diff = """diff --git a/.claude/skills/foo/SKILL.md b/.claude/skills/foo/SKILL.md
--- a/.claude/skills/foo/SKILL.md
+++ b/.claude/skills/foo/SKILL.md
+new line only
"""
        self.assertFalse(gates._is_restructure_diff(diff))
