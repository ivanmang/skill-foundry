---
name: cake-evo-report
description: Summarize an AscendC kernel evolution session — best variants, speedups, and output paths. Use after evolution rounds finish.
category: ascendc-dev
relations:
  depends_on: [cake-evo-evolve]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: split from cake-evo (Phase 3)
---

# Cake Evo Report

Produce the final evolution summary.

## When NOT to use

- Do not use to run setup or rounds (use `cake-evo-setup` and `cake-evo-evolve`).
- Do not use for per-variant code review (use `cake-code-review` or `cake-review`).

## Procedure

1. Collect results from all completed rounds (`evaluation_results.json` and round summaries).
2. Rank the top implementations by speedup.
3. Report:
   - Top 3 implementations with round/parallel path and speedup.
   - Best implementation path.
   - Whether the target speedup was met.
4. Point the user at the best output directory for further use or review.

## Fallback

If no successful evaluations exist, report that explicitly and list the failure reasons. Do not invent speedups.

## References

- Final-result format: `cake-evo/SKILL.md` (step 5).
- Evaluation JSON schema is produced by the `ascendc-evaluation` skill.
