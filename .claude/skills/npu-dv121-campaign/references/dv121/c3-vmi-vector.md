---
name: c3-vmi-vector
description: >
  Write VMI vector kernels; raw MLIR bridging for mix-CV unsupported cases. USE FOR: VMI, vector, MLIR, mix CV, VMI vector.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# C3. VMI Vector Kernel Authoring

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.6 WRITE_VMI).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill c3-vmi-vector.md --complexity balanced`

## Purpose

Write VMI vector kernels; raw MLIR bridging for mix-CV unsupported cases.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

ISA spec, VMI env, .venv

## Outputs

VMI kernel + golden compare

## Model tier

default (balanced) per §4.3 — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

No hard prerequisite (entry skill). C3 writes VMI kernels; its output can optionally feed A3 (roofline measured side). AscendC basic API microbench generation is A2's scope, not C3's.

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.6 WRITE_VMI of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
