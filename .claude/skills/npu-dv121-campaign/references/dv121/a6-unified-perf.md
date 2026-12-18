---
name: a6-unified-perf
description: >
  Entry point for performance: IPC/UB/EX summary, bottleneck type classification. USE FOR: slow, performance, IPC, bottleneck, UB bandwidth, EX utilization.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# A6. Unified Performance Analysis

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.3 PROFILE).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill a6-unified-perf.md --complexity balanced`

## Purpose

Entry point for performance: IPC/UB/EX summary, bottleneck type classification.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

simulator/msprof logs, trace.json

## Outputs

bottleneck attribution + next step

## Model tier

balanced (qwen3.7-max) — per `e1-...md` §4.6.3 (authoritative model-selection table). Upgraded from fast under Accuracy > Speed > Token Use (§8.3): A6 does bottleneck classification, an accuracy-critical decision that cascades to A1/A3/B3 — wrong classification wastes downstream work.

## Dependencies

Requires: **A1, A3, B3** (must complete first)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.3 PROFILE of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
