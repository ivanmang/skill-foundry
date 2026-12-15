---
name: cake-evo-setup
description: Collect configuration and run shared pre-steps for an AscendC kernel evolution session (description mode or baseline-kernel mode). Use before launching evolution rounds.
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: split from cake-evo (Phase 3)
---

# Cake Evo Setup

Prepare a shared workspace for kernel evolution.

## When NOT to use

- Do not use to run evolution rounds (use `cake-evo-evolve`).
- Do not use to produce the final report (use `cake-evo-report`).
- Do not use if a valid shared/ directory already exists for this session.

## Procedure

1. Confirm mode:
   - Mode A (description): natural-language operator description.
   - Mode B (baseline): existing AscendC kernel path. Preserve the operator interface.
2. Collect or extract: operator name, description or baseline path, max rounds (default 2), parallel count (default 3), target speedup (default 3x).
3. Detect CANN environment (`which npu-smi`, `ASCEND_HOME_PATH`).
4. Create `output/{op}_evo_{timestamp}/shared/`.
5. Run the shared pre-steps once:
   - Mode A: `op-desc-generation` → `reference-generation` → `functional-conversion` → `ascend-call-generation` (output into shared/).
   - Mode B: read baseline files, evaluate baseline with `ascendc-evaluation`, copy into shared/, fill any missing files.
6. Hand the shared directory and config to `cake-evo-evolve`.

## Fallback

If the environment is missing or a required generation skill fails, stop and ask. Do not start rounds with an incomplete shared/ directory.

## References

- Full original steps and path notes: `cake-evo/SKILL.md` (steps 1–3).
- Strategy references: `cake-evo/references/`.
