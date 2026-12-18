---
name: b3-cv-sync
description: >
  Verify set_flag/wait_flag correctness; detect data hazards / missing sync. USE FOR: CV sync, set flag, wait flag, overlap, data hazard.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# B3. CV Sync Static Check

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.1/5.4).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill b3-cv-sync.md --complexity fast`

## Purpose

Verify set_flag/wait_flag correctness; detect data hazards / missing sync.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

kernel source (PTO-ISA)

## Outputs

CV sync report (pass / hazard list)

## Model tier

fast (qwen3.6-plus) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

None (entry skill)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.1/5.4 of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
