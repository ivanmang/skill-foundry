---
name: b2-timing
description: >
  Single-commit timing correlation; barrier isolation; PV debug. USE FOR: timing, correlate, barrier, PV, single-commit.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# B2. Timing Correlation

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.2 DEBUG).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill b2-timing.md --complexity balanced`

## Purpose

Single-commit timing correlation; barrier isolation; PV debug.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

simulator logs, single-commit kernel, golden

## Outputs

timing correlation report

## Model tier

default (balanced) per §4.3 — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

Requires: **B4** (must complete first)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.2 DEBUG of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
