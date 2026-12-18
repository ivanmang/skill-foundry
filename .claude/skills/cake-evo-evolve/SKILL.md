---
name: cake-evo-evolve
description: Run parallel evolution rounds for an AscendC kernel — spawn variants, evaluate, classify, and decide whether to continue. Use after cake-evo-setup has produced a shared workspace.
category: ascendc-dev
relations:
  depends_on: [cake-evo-setup]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: split from cake-evo (Phase 3)
---

# Cake Evo Evolve

Execute the parallel evolution rounds.

## When NOT to use

- Do not use before a complete shared/ directory exists (use `cake-evo-setup`).
- Do not use to format the final multi-round report (use `cake-evo-report`).
- Do not use for single-variant code review (use `cake-code-review`).

## Procedure

1. For each round r from 1 to max_rounds:
   1. Create `round_r/parallel_p` directories and copy shared files into each.
   2. Launch `cake-partial` sub-agents in parallel (same message) with the shared files already present. Instruct them to start from DSL baseline generation and not regenerate shared files.
   3. Collect results from `evaluation_results.json` in each parallel directory (do not rely on agent text).
   4. Classify into good / medium / poor by speedup.
   5. Check termination: target speedup met, no successes, or max rounds reached.
   6. If continuing, build inspiration text from the best and medium results for the next round.
2. Hand the round results and best path to `cake-evo-report`.

## Fallback

If a sub-agent times out, stop it, mark that variant failed, and continue with the others. If zero variants succeed in a round, stop and report the failure.

## References

- Round-loop details, prompt templates, and classification rules: `cake-evo/SKILL.md` (step 4).
- Strategy index used by variants: `cake-evo/references/meta_prompts/strategy_index.md`.
