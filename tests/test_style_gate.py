#!/usr/bin/env python3
"""Phase 1 style contract (SKILLSBENCH_PLAN.md): audit.style_violations as a gate.

Covers the four checks (body cap, boundary, pipeline fallback, procedure-first),
the exemption paths (origin: library line-count exemption, reviewed
config/style_exemptions.json), and the wiring: gates.check_skill_spec,
promote-skill --propose dry-run, and the CI diff scoping.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path

from skill_foundry.lib import audit, gates


def _draft(
    root: Path,
    name: str,
    body: str,
    description: str = "Does a thing. Use when asked to do that thing.",
    extra_fm: str = "",
) -> Path:
    """A spec-clean skill folder: name/description/category/origin/owner set."""
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        "---\n"
        f"name: {name}\n"
        "description: >\n"
        f"  {description}\n"
        "category: t\n"
        "origin: native\n"
        "owner: tester\n"
        "maturity: ready\n"
        f"{extra_fm}"
        "---\n\n"
        f"{body}\n",
        encoding="utf-8",
    )
    return d


def _steps() -> str:
    return "1. First step.\n2. Second step.\n3. Third step."


def _filler(total: int) -> str:
    """~`total` body lines of harmless filler paragraphs."""
    return "\n\n".join(
        f"Filler {i} — paragraph of running prose." for i in range(total // 2)
    )


def _prose(n: int) -> str:
    return "\n\n".join(f"Paragraph {i} of running prose." for i in range(n))


@contextmanager
def _patched(obj, **attrs):
    olds = {k: getattr(obj, k) for k in attrs}
    for k, v in attrs.items():
        setattr(obj, k, v)
    try:
        yield
    finally:
        for k, v in olds.items():
            setattr(obj, k, v)


class StyleViolationsTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.addCleanup(self._td.cleanup)

    def test_clean_compact_skill_passes(self):
        d = _draft(
            self.root,
            "clean",
            _steps(),
            description="Runs the thing. Not for the other thing.",
        )
        self.assertEqual(audit.style_violations(d, exemptions={}), ([], []))

    def test_body_over_hard_cap_is_an_error(self):
        d = _draft(self.root, "big", _steps() + "\n\n" + _prose(500))
        errors, warnings = audit.style_violations(d, exemptions={})
        self.assertTrue(any("hard cap" in e for e in errors), errors)
        self.assertEqual(warnings, [])

    def test_body_between_caps_is_a_warning_only(self):
        d = _draft(
            self.root,
            "mid",
            "## When NOT to use\n\nOther cases.\n\n" + _steps() + "\n\n" + _filler(320),
        )
        errors, warnings = audit.style_violations(d, exemptions={})
        self.assertEqual(errors, [])
        self.assertTrue(any("soft cap" in w for w in warnings), warnings)

    def test_missing_boundary_is_an_error(self):
        d = _draft(self.root, "unbounded", _steps())
        errors, _ = audit.style_violations(d, exemptions={})
        self.assertTrue(any("no applicability boundary" in e for e in errors), errors)

    def test_boundary_in_description_counts(self):
        d = _draft(self.root, "desc", _steps(), description="Does X; not for Y.")
        errors, _ = audit.style_violations(d, exemptions={})
        self.assertFalse(any("boundary" in e for e in errors), errors)

    def test_pipeline_skill_without_fallback_is_an_error(self):
        for extra in ("entry: true\n", "stages: a, b\n"):
            d = _draft(self.root, "pipe", _steps(), extra_fm=extra)
            errors, _ = audit.style_violations(d, exemptions={})
            self.assertTrue(
                any("lightweight fallback" in e for e in errors),
                (extra, errors),
            )

    def test_pipeline_skill_with_fallback_passes(self):
        d = _draft(
            self.root,
            "pipe-ok",
            _steps(),
            extra_fm="entry: true\n",
        )
        (d / "SKILL.md").write_text(
            (d / "SKILL.md").read_text(encoding="utf-8")
            + "\nFallback: run stage one manually and stop.\n",
            encoding="utf-8",
        )
        errors, _ = audit.style_violations(d, exemptions={})
        self.assertFalse(any("fallback" in e for e in errors), errors)

    def test_not_procedure_first_is_an_error(self):
        d = _draft(self.root, "prosey", _prose(6) + "\n\n" + _steps())
        errors, _ = audit.style_violations(d, exemptions={})
        self.assertTrue(any("not procedure-first" in e for e in errors), errors)

    def test_broken_frontmatter_defers_to_spec_gates(self):
        d = self.root / "broken"
        d.mkdir()
        (d / "SKILL.md").write_text("no frontmatter here\n", encoding="utf-8")
        self.assertEqual(audit.style_violations(d, exemptions={}), ([], []))

    def test_all_four_errors_at_once(self):
        d = _draft(
            self.root,
            "worse",
            _prose(500),
            extra_fm="entry: true\n",
        )
        errors, _ = audit.style_violations(d, exemptions={})
        self.assertEqual(len(errors), 4, errors)


class LibraryExemptionTest(unittest.TestCase):
    """`origin: library` vendor snapshots: line-count exempt, rest enforced."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.addCleanup(self._td.cleanup)

    def test_body_cap_exempt_for_library_origin(self):
        d = _draft(
            self.root, "lib", _steps(), description="Vendored; not for hand edits."
        )
        (d / "SKILL.md").write_text(
            (d / "SKILL.md")
            .read_text(encoding="utf-8")
            .replace("origin: native", "origin: library")
            + "\n"
            + _prose(500)
            + "\n",
            encoding="utf-8",
        )
        errors, warnings = audit.style_violations(d, exemptions={})
        self.assertFalse(any("cap" in e for e in errors), errors)
        self.assertEqual(warnings, [])

    def test_boundary_still_required_for_library_origin(self):
        d = _draft(self.root, "lib2", _steps())
        (d / "SKILL.md").write_text(
            (d / "SKILL.md")
            .read_text(encoding="utf-8")
            .replace("origin: native", "origin: library")
            + "\n"
            + _prose(500)
            + "\n",
            encoding="utf-8",
        )
        errors, _ = audit.style_violations(d, exemptions={})
        self.assertTrue(any("no applicability boundary" in e for e in errors), errors)


class ExemptionsListTest(unittest.TestCase):
    def test_reviewed_exemption_skips_all_checks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = _draft(root, "legacy", _prose(500), extra_fm="entry: true\n")
            self.assertEqual(
                audit.style_violations(d, exemptions={"legacy": "Phase 3 pending"}),
                ([], []),
            )

    def test_load_style_exemptions_reads_file_and_skips_comment_keys(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "style_exemptions.json"
            p.write_text(
                json.dumps(
                    {"_readme": "docs", "legacy": "Phase 3 slim pending (P3-17)"}
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                audit.load_style_exemptions(p),
                {"legacy": "Phase 3 slim pending (P3-17)"},
            )

    def test_load_style_exemptions_tolerates_garbage(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "style_exemptions.json"
            p.write_text("not json", encoding="utf-8")
            self.assertEqual(audit.load_style_exemptions(p), {})


class CheckSkillSpecTest(unittest.TestCase):
    """The shared promotion hook carries the style errors."""

    def test_check_skill_spec_includes_style_violations(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = _draft(root, "spec-demo", _steps())  # boundary-less
            violations = gates.check_skill_spec(d)
            self.assertTrue(
                any("no applicability boundary" in v for v in violations), violations
            )

    def test_gate_with_skill_folder_carries_style_violations(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = _draft(root, "gate-demo", _steps())
            v = gates.gate("", (d / "SKILL.md").read_text(encoding="utf-8"), d)
            self.assertTrue(any("no applicability boundary" in x for x in v), v)

    def test_fix_hints_for_style_violations(self):
        for frag, hint in (
            ("no applicability boundary", "When NOT to use"),
            ("without a lightweight fallback", "degraded path"),
            ("not procedure-first", "ordered steps"),
        ):
            violation = f"demo: style: {frag} — fix me"
            self.assertIn(hint, gates.violations_json([violation])[0]["fix"], frag)


class ProposeGateTest(unittest.TestCase):
    """promote-skill --propose dry-runs the mechanical gates (done-when P1)."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.inbox = self.root / "hub" / "inbox"
        self.live = self.root / ".claude" / "skills"
        self.live.mkdir(parents=True)
        self.addCleanup(self._td.cleanup)

    def _propose(self, name: str) -> int:
        from skill_foundry.cli import promote_skill

        with (
            _patched(
                promote_skill, INBOX=self.inbox, LIVE=self.live, HARNESS=self.root
            ),
            _patched(audit, STYLE_EXEMPTIONS_FILE=self.root / "missing.json"),
        ):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                return promote_skill.main([name, "--propose"])

    def test_oversized_boundaryless_draft_fails_propose(self):
        _draft(self.inbox, "bad", _prose(500))  # no steps, no boundary, 500+ lines
        self.assertEqual(self._propose("bad"), 2)

    def test_clean_draft_passes_propose(self):
        _draft(
            self.inbox,
            "good",
            "## When NOT to use\n\nOther cases.\n\n" + _steps(),
        )
        self.assertEqual(self._propose("good"), 0)

    def test_soft_cap_draft_warns_but_passes(self):
        _draft(
            self.inbox,
            "mid",
            "## When NOT to use\n\nOther cases.\n\n" + _steps() + "\n\n" + _filler(320),
        )
        self.assertEqual(self._propose("mid"), 0)


class CiStyleGateTest(unittest.TestCase):
    """CI gates only the SKILL.md files the branch adds or edits."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.addCleanup(self._td.cleanup)

    _BASE_BODY = "---\nname: edited\n---\n\nOld body without steps.\n"
    _NEW_BODY = "---\nname: edited\n---\n\n1. First step.\n2. Second step.\n"
    _NEW_REL_ONLY = (
        "---\nname: edited\nrelations:\n  composes_with: [other]\n---\n\n"
        "Old body without steps.\n"
    )

    def _fake_git(self, *args):
        joined = " ".join(args)
        if joined.startswith("merge-base"):
            return ""
        if "--name-only" in joined:
            # The touched-skills call scopes to .claude/skills only (no learnings).
            if " learnings" in joined:
                return ""
            return ".claude/skills/edited/SKILL.md"
        if joined.startswith("show "):
            # Body edit: HEAD differs from base below the frontmatter.
            return self._NEW_BODY if "HEAD:" in joined else self._BASE_BODY
        return ""

    def _fake_git_frontmatter_only(self, *args):
        joined = " ".join(args)
        if joined.startswith("merge-base"):
            return ""
        if "--name-only" in joined:
            if " learnings" in joined:
                return ""
            return ".claude/skills/edited/SKILL.md"
        if joined.startswith("show "):
            # Same body; only the frontmatter (relations) changed.
            return self._NEW_REL_ONLY if "HEAD:" in joined else self._BASE_BODY
        return ""

    def _corpus(self):
        skills = self.root / ".claude" / "skills"
        # legacy: oversized + boundary-less but NOT touched by the diff → ignored
        _draft(skills, "legacy", _prose(500))
        # edited: touched by the branch diff → style errors surface
        _draft(skills, "edited", _steps())

    def test_touched_skill_is_style_gated_untouched_legacy_is_not(self):
        self._corpus()
        with (
            _patched(gates, ROOT=self.root),
            _patched(gates, _git=self._fake_git),
            _patched(audit, STYLE_EXEMPTIONS_FILE=self.root / "missing.json"),
        ):
            with redirect_stderr(io.StringIO()):
                violations = gates.ci_check("base")
        self.assertTrue(
            any(v.startswith("edited: style:") for v in violations), violations
        )
        self.assertFalse(
            any(v.startswith("legacy: style:") for v in violations), violations
        )

    def test_reviewed_exemption_suppresses_ci_style_errors(self):
        self._corpus()
        exempt = self.root / "style_exemptions.json"
        exempt.write_text(
            json.dumps({"edited": "legacy; Phase 3 slim pending"}), encoding="utf-8"
        )
        with (
            _patched(gates, ROOT=self.root),
            _patched(gates, _git=self._fake_git),
            _patched(audit, STYLE_EXEMPTIONS_FILE=exempt),
        ):
            with redirect_stderr(io.StringIO()):
                violations = gates.ci_check("base")
        self.assertFalse(any(": style:" in v for v in violations), violations)

    def test_frontmatter_only_edit_is_not_style_gated(self):
        # A `relations`-only rewiring must not force body remediation, so the
        # boundary-less body on disk produces no style violation.
        self._corpus()
        with (
            _patched(gates, ROOT=self.root),
            _patched(gates, _git=self._fake_git_frontmatter_only),
            _patched(audit, STYLE_EXEMPTIONS_FILE=self.root / "missing.json"),
        ):
            with redirect_stderr(io.StringIO()):
                violations = gates.ci_check("base")
        self.assertFalse(any(": style:" in v for v in violations), violations)


if __name__ == "__main__":
    unittest.main()
