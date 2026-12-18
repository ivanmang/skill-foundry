---
name: code-perf-report
description: Format optimization suggestions into a reviewable report, compare before/after metrics, and capture validated improvements as rules. Use after analysis produces suggestions.
category: ascendc-dev
relations:
  depends_on: [code-perf-analyze]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: split from code-performance-advisor (Phase 3)
---

# Code Performance Report

Turn analysis results into a structured report and close the knowledge loop.

## When NOT to use

- Do not use to generate the suggestions themselves (use `code-perf-analyze`).
- Do not use before a workspace and suggestions exist.
- Do not use if the only goal is to re-profile (use the evaluation stage of the parent workflow).

## Procedure

1. Take the suggestions produced by `code-perf-analyze`.
2. Format them into the standard suggestions.md structure (executive summary, evidence, code diffs, expected improvement, verification steps).
3. After the user applies changes and re-profiles, compare baseline vs new metrics.
4. If the improvement meets the threshold and correctness is preserved, invoke the `rule_update` subskill to capture the pattern.
5. Mark the session complete.

## Fallback

If comparison data is missing, report the suggestions without a verified improvement claim and stop. Do not invent metrics.

## References

- Suggestion format and constraints: `code-performance-advisor/subskills/suggest.md`
- Rule capture: `code-performance-advisor/subskills/rule_update.md`
- Parent workflow stages COMPARE / UPDATE: `code-performance-advisor/SKILL.md`
