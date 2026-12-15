---
name: code-perf-analyze
description: Tag an AscendC operator, score expert rules, and generate concrete optimization suggestions from profiling data. Use after the workspace is initialized.
category: ascendc-dev
relations:
  depends_on: [code-perf-profile]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: split from code-performance-advisor (Phase 3)
---

# Code Performance Analyze

Turn profiling data and operator code into ranked, evidence-backed optimization suggestions.

## When NOT to use

- Do not use before the workspace and profiling CSV exist (use `code-perf-profile` first).
- Do not use for the final report formatting or rule capture (use `code-perf-report`).
- Do not use if the goal is only correctness checking.

## Procedure

1. Ensure the workspace is ready (`code-perf-profile`).
2. Run the analysis workflow (or the equivalent subskills):
   - TAG → call `code_tag` subskill to generate feature tags.
   - SCORE → rule scoring + already-applied pattern filter (automatic).
   - ROUTE → Fast (≥0.7) / Moderate (0.3–0.7) / Deep (<0.3) / Scalar-Locked.
3. Invoke the matching suggestion path:
   - Fast → `suggest` subskill (top rule → concrete code diffs).
   - Moderate / Deep → `deep_research` subskill (5-step analysis).
   - Scalar-Locked → `algorithm_redesign` subskill.
4. Produce a structured suggestions document that cites metrics and code locations.
5. Hand the suggestions to `code-perf-report`.

## Fallback

If rule scores are all low and deep research yields no actionable hypothesis, stop and ask the user whether to continue with a manual redesign or capture the current state.

## References

- Subskills: `code-performance-advisor/subskills/{code_tag,suggest,deep_research,algorithm_redesign}.md`
- Rules and code snippets: `code-performance-advisor/assets/rules/`
- Analysis engine scripts: `code-performance-advisor/scripts/analysis_engine/`
