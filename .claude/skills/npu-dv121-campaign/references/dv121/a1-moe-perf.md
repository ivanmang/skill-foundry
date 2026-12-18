---
name: a1-moe-perf
description: >
  Iterative MoE kernel optimization: IPC/UB/EX attribution, loop/unroll/double-issue analysis. USE FOR: MoE loop, unroll, double issue, IPC, MoE performance.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# A1. MoE Performance Loop

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.3 PROFILE).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill a1-moe-perf.md --complexity balanced`

## Purpose

Iterative MoE kernel optimization: IPC/UB/EX attribution, loop/unroll/double-issue analysis.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

kernel source, simulator logs, PMU counters

## Outputs

bottleneck attribution + next experiment

## Model tier

balanced (qwen3.7-max) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

Requires: **A3, A6** (must complete first)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.3 PROFILE of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
