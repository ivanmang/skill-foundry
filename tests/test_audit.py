#!/usr/bin/env python3
"""Tests for the SkillsBench audit (skill_foundry.lib.audit + coverage wiring)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from skill_foundry.lib import audit


def _skill(
    root: Path,
    name: str,
    body: str,
    description: str = "does things",
    maturity: str = "ready",
    extra_fm: str = "",
    refs: dict[str, int] | None = None,
) -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: >\n  {description}\n"
        f"maturity: {maturity}\n{extra_fm}\n---\n\n{body}\n",
        encoding="utf-8",
    )
    for rel, lines in (refs or {}).items():
        p = d / "references" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            "\n".join(f"line {i}" for i in range(lines)) + "\n", encoding="utf-8"
        )
    return d


class SplitFrontmatterTest(unittest.TestCase):
    def test_strips_frontmatter(self):
        fm, body = audit.split_frontmatter("---\nname: x\n---\n\n# Title\n")
        self.assertIn("name: x", fm)
        self.assertEqual(body, "\n# Title\n")

    def test_no_frontmatter_passthrough(self):
        text = "# Just a body\n"
        self.assertEqual(audit.split_frontmatter(text), ("", text))

    def test_unterminated_fence_passthrough(self):
        text = "---\nname: x\n"
        self.assertEqual(audit.split_frontmatter(text), ("", text))


class BlocksTest(unittest.TestCase):
    def test_splits_on_blank_lines(self):
        self.assertEqual(audit.blocks("a\n\nb"), ["a", "b"])
        self.assertEqual(audit.blocks("a\nb\nc"), ["a\nb\nc"])

    def test_blank_lines_inside_fence_stay_together(self):
        body = "before\n\n```\ncode\n\nstill code\n```\n\nafter"
        self.assertEqual(
            audit.blocks(body), ["before", "```\ncode\n\nstill code\n```", "after"]
        )


class ProcFirstTest(unittest.TestCase):
    def _prose(self, n: int) -> str:
        return "\n\n".join(f"Paragraph {i} of running prose text." for i in range(n))

    def test_steps_before_long_prose(self):
        body = f"# T\n\n1. Do this.\n2. Then this.\n\n{self._prose(6)}"
        self.assertTrue(audit.proc_first(body))

    def test_long_prose_before_steps(self):
        body = f"# T\n\n{self._prose(6)}\n\n1. Do this."
        self.assertFalse(audit.proc_first(body))

    def test_short_prose_below_threshold(self):
        body = f"# T\n\n{self._prose(4)}\n\n1. Do this.\n2. Then this."
        self.assertTrue(audit.proc_first(body))

    def test_no_ordered_steps(self):
        self.assertFalse(audit.proc_first("# T\n\nJust prose, no steps.\n"))

    def test_steps_only(self):
        self.assertTrue(audit.proc_first("# T\n\n1. One.\n2. Two.\n"))

    def test_heading_resets_prose_run(self):
        prose5 = self._prose(5)
        body = f"# T\n\n{self._prose(3)}\n\n## Section\n\n{prose5}\n\n1. Step."
        # First long-prose run starts *before* the steps → not procedure-first.
        self.assertFalse(audit.proc_first(body))

    def test_numbered_lines_inside_code_fence_do_not_count(self):
        fence = "```\n1. not a step\n2. still code\n```"
        body = f"# T\n\n{fence}\n\nPlain prose only."
        self.assertFalse(audit.proc_first(body))

    def test_unordered_list_is_not_ordered(self):
        self.assertFalse(audit.proc_first("# T\n\n- bullet one\n- bullet two\n"))


class BoundaryTest(unittest.TestCase):
    def test_heading_variants(self):
        for heading in (
            "## When NOT to use",
            "### When not to use",
            "## When Not To Use",
            "## Out of scope",
            "## Not for these cases",
        ):
            self.assertTrue(audit.has_boundary(f"{heading}\n\nirrelevant", ""), heading)

    def test_line_anchored_scope_exclusion(self):
        for line in (
            "Out of scope: TBE operators.",
            "- Not for capturing corrections.",
        ):
            self.assertTrue(audit.has_boundary(f"intro\n\n{line}\n", ""), line)

    def test_description_boundary(self):
        self.assertTrue(
            audit.has_boundary(
                "body", "Renders a template; not for implementing kernels."
            )
        )

    def test_mid_sentence_out_of_scope_is_not_a_boundary(self):
        # aog-self-critic style: prose about *content* scope, not the skill's.
        body = 'The pattern includes "out of scope, handled separately" language.'
        self.assertFalse(audit.has_boundary(body, "audits sessions"))

    def test_code_instruction_do_not_use_is_not_a_boundary(self):
        body = "When dtypes differ, do NOT use `a.options()` to create tensors."
        self.assertFalse(audit.has_boundary(body, "generates calls"))

    def test_bulleted_do_not_use_is_not_a_boundary(self):
        # Conservative by design: content rules may start lines too.
        body = '- Do not use "Attempt A/B" as the public name.'
        self.assertFalse(audit.has_boundary(body, "benchmarks ops"))


class FallbackTest(unittest.TestCase):
    def test_variants(self):
        for text in (
            "Fallback: run the manual path.",
            "falls back to plain grep",
            "Use the degraded mode when the simulator is missing.",
        ):
            self.assertTrue(audit.has_fallback(text), text)

    def test_absent(self):
        self.assertFalse(audit.has_fallback("Just the procedure."))


class AuditSkillTest(unittest.TestCase):
    def test_full_row(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(
                root,
                "demo",
                "1. Step one.\n2. Step two.",
                description="Demo skill",
                refs={"a.md": 3, "sub/b.md": 2},
            )
            row = audit.audit_skill(root / "demo")
            self.assertIsNotNone(row)
            self.assertEqual(row["name"], "demo")
            self.assertFalse(row["deprecated"])
            self.assertEqual(row["body_lines"], 3)  # blank sep line + 2 steps
            self.assertEqual(row["ref_files"], 2)
            self.assertEqual(row["ref_lines"], 5)
            self.assertTrue(row["proc_first"])
            self.assertFalse(row["boundary"])
            self.assertFalse(row["fallback"])
            self.assertFalse(row["source"])

    def test_source_cited_via_frontmatter(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(root, "sourced", "1. S.", extra_fm="source: LRN-20261209-171359\n")
            self.assertTrue(audit.audit_skill(root / "sourced")["source"])

    def test_source_cited_via_body_line(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(root, "bodysrc", "1. S.\n\nSource: command log from session 42\n")
            self.assertTrue(audit.audit_skill(root / "bodysrc")["source"])

    def test_empty_source_marker_does_not_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(
                root,
                "emptysrc",
                "1. S.\n\nSource:\n",
                extra_fm="source:\n",
            )
            self.assertFalse(audit.audit_skill(root / "emptysrc")["source"])

    def test_fenced_source_example_does_not_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(
                root,
                "fencesrc",
                "Example frontmatter:\n\n```\nsource: LRN-12345\n```\n\n1. S.\n",
            )
            self.assertFalse(audit.audit_skill(root / "fencesrc")["source"])

    def test_fence_glued_to_prose_does_not_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(
                root,
                "glued",
                "Example frontmatter:\n```\nsource: LRN-12345\n```\n\n1. S.\n",
            )
            self.assertFalse(audit.audit_skill(root / "glued")["source"])

    def test_source_library_origin_counts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(root, "libs", "1. S.", extra_fm="origin: library\n")
            self.assertTrue(audit.audit_skill(root / "libs")["source"])

    def test_maturity_deprecated(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(root, "old", "body", maturity="deprecated")
            row = audit.audit_skill(root / "old")
            self.assertTrue(row["deprecated"])

    def test_missing_skill_md_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "not-a-skill").mkdir()
            self.assertIsNone(audit.audit_skill(root / "not-a-skill"))
            self.assertEqual(audit.audit_skills(root), [])

    def test_audit_skills_walks_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _skill(root, "a", "1. x")
            _skill(root, "b", "2. y")
            self.assertEqual([r["name"] for r in audit.audit_skills(root)], ["a", "b"])


class SummarizeTest(unittest.TestCase):
    def _rows(self) -> list[dict]:
        base = dict(
            ref_files=0,
            ref_lines=0,
            boundary=True,
            fallback=True,
            proc_first=True,
            source=True,
        )
        return [
            dict(
                name="big", maturity="ready", deprecated=False, body_lines=500, **base
            ),
            dict(
                name="old",
                maturity="deprecated",
                deprecated=True,
                body_lines=999,
                **base,
            ),
            dict(
                name="small",
                maturity="ready",
                deprecated=False,
                body_lines=10,
                boundary=False,
                fallback=False,
                proc_first=False,
                ref_files=0,
                ref_lines=0,
                source=False,
            ),
        ]

    def test_counts_exclude_deprecated(self):
        s = audit.summarize(self._rows())
        self.assertEqual(s["skills"], 3)
        self.assertEqual(s["live"], 2)
        self.assertEqual(s["deprecated"], 1)
        # 'old' (999 lines) is deprecated → only 'big' counts against the caps.
        self.assertEqual(s["body_over_soft"], 1)
        self.assertEqual(s["body_over_hard"], 1)
        self.assertEqual(s["no_boundary"], 1)
        self.assertEqual(s["no_fallback"], 1)
        self.assertEqual(s["not_proc_first"], 1)
        self.assertEqual(s["no_source"], 1)

    def test_top_offenders_excludes_deprecated_and_sorts_desc(self):
        rows = self._rows()
        # 'old' (999, deprecated) must drop out; live rows sort descending.
        self.assertEqual(
            [r["name"] for r in audit.top_offenders(rows, "body_lines")],
            ["big", "small"],
        )
        self.assertEqual(
            [r["name"] for r in audit.top_offenders(rows, "body_lines", n=1)], ["big"]
        )

    def test_empty_corpus(self):
        s = audit.summarize([])
        self.assertEqual(s["live"], 0)
        self.assertEqual(s["body_over_soft"], 0)


class CoverageSectionTest(unittest.TestCase):
    def test_renders_audit_section_with_injected_rows(self):
        from skill_foundry.workflow import coverage

        rows = [
            dict(
                name="demo",
                maturity="ready",
                deprecated=False,
                body_lines=500,
                ref_files=1,
                ref_lines=9,
                boundary=False,
                fallback=True,
                proc_first=False,
                source=False,
            )
        ]
        md = coverage.render_markdown(
            {"skill_loads": {}, "skill_searches": {}}, None, audit_rows=rows
        )
        self.assertIn("## SkillsBench audit", md)
        self.assertIn("`demo`", md)
        self.assertIn("over hard cap (400)", md)

    def test_empty_rows_do_not_crash(self):
        from skill_foundry.workflow import coverage

        md = coverage.render_markdown(
            {"skill_loads": {}, "skill_searches": {}}, None, audit_rows=[]
        )
        self.assertIn("## SkillsBench audit", md)
        self.assertIn("_(none)_", md)


if __name__ == "__main__":
    unittest.main()
