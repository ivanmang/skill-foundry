---
name: code-performance-advisor
description: Entry point for AscendC kernel performance optimization. Routes to profile, analyze, and report skills. Use when starting or continuing a full optimization session.
category: ascendc-dev
relations:
  composes_with: [code-perf-profile, code-perf-analyze, code-perf-report, npu-perf-method]
entry: true
stages: code-perf-profile, code-perf-analyze, code-perf-report
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: Phase 3 split (thin entry point)
---

# Code Performance Advisor

Thin entry point for the performance optimization workflow.

## When NOT to use

- Use the focused skills directly when you only need one stage:
  - profiling setup → `code-perf-profile`
  - suggestion generation → `code-perf-analyze`
  - report + knowledge capture → `code-perf-report`
- Do not use for pure correctness checking.

## Procedure

1. Start with `code-perf-profile` to initialize the workspace and load profiling data.
2. Run `code-perf-analyze` to tag, score rules, and produce suggestions.
3. Use `code-perf-report` to format the output, compare results after changes, and capture validated rules.
4. Repeat analyze → apply → re-profile → report as needed until the target is met.

## Fallback

If any stage fails, stop and surface the error. Do not skip stages or invent metrics.

## Notes

- All original scripts, subskills, and rule assets remain under this directory.
- Full original workflow diagram, constraints, and CLI notes are preserved in `references/original-workflow.md`.
