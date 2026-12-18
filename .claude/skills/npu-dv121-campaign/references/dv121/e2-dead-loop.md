---
name: e2-dead-loop
description: >
  Wrapper-level dead-loop detection on the dispatch JSONL stream. NOTE: pi has NO native doom_loop; E2 operates at the dispatch wrapper. USE FOR: dead loop, doom loop, repetitive, no progress.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# E2. Dead-Loop Monitor (Wrapper-Level)

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§4.4 / 4.6.4).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill e2-dead-loop.md --complexity fast`

## Purpose

Wrapper-level dead-loop detection on the dispatch JSONL stream. NOTE: pi has NO native doom_loop; E2 operates at the dispatch wrapper.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

dispatch event stream / execution log

## Outputs

interrupt reason + report to user

## Model tier

n/a — wrapper hook (no LLM call) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

None (entry skill)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §4.4 / 4.6.4 of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
