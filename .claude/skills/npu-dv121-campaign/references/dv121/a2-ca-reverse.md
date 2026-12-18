---
name: a2-ca-reverse
description: >
  Reverse-engineer compiler/CA model from .so artifacts; document instruction throughput. USE FOR: CA model, reverse engineer, .so hook, instruction throughput.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# A2. CA Model Reverse Engineering

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§3.1 routing: CA_REVERSE → A2). A2 has no dedicated §5 workflow; it is dispatched as a single-skill analysis task.
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill a2-ca-reverse.md --complexity heavy`

## Purpose

Reverse-engineer compiler/CA model from .so artifacts; document instruction throughput.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

.so path, disassembly, latency table

## Outputs

CA model doc + defect tickets

## Model tier

heavy (deepseek-v4-pro) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

Requires: **B4** (must complete first)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.8 COMPARE of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
