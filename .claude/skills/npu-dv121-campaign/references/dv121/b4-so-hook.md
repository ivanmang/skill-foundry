---
name: b4-so-hook
description: >
  Hook .so for runtime trace; supports A2 reverse-engineering and B2 timing. USE FOR: .so hook, runtime trace, instrumentation, binary hook.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# B4. .so Hook / Runtime Instrumentation

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.2 DEBUG).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill b4-so-hook.md --complexity heavy`

## Purpose

Hook .so for runtime trace; supports A2 reverse-engineering and B2 timing.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

.so path, hook script

## Outputs

runtime trace

## Model tier

heavy (deepseek-v4-pro) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

None (entry skill)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.2 DEBUG of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
