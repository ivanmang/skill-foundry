---
name: d1-d4-business-ops
description: >
  Generate business operators (SFA/LowBitFA/InferenceFA/MLA) via the full GENERATE workflow. USE FOR: SFA, flash attention, MLA, LowBitFA, InferenceFA, operator generation.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# D1_D4. Business Operator Generation

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.4 GENERATE).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill d1-d4-business-ops.md --complexity reasoning`

## Purpose

Generate business operators (SFA/LowBitFA/InferenceFA/MLA) via the full GENERATE workflow.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

operator type, shape, tiling, SoC

## Outputs

kernel + correctness + perf + baseline compare

## Model tier

reasoning (glm-5.2) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

Requires: **B1, B3, A6, A3** (must complete first)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.4 GENERATE of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
