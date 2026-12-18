---
name: a4-microbench
description: >
  Sweep shapes/dtypes/throughput; fit regression coefficients for end-to-end projection. USE FOR: benchmark, sweep, throughput, microbench, regression fit.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# A4. Microbenchmark Suite

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.7 BENCH).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill a4-microbench.md --complexity balanced`

## Purpose

Sweep shapes/dtypes/throughput; fit regression coefficients for end-to-end projection.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

op spec, sweep dimensions, SoC

## Outputs

coefficients + projections + confidence intervals

## Model tier

default (balanced) per §4.3 — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

Requires: **C1** (must complete first)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.7 BENCH of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
