---
name: e3-audit
description: >
  Audit agent execution logs: hallucination detection, workaround masking, missed issue filing. USE FOR: audit, hallucination, workaround, defect masking.
  STATUS: Phase 1 placeholder — full content lands in Phase 3.
---

# E3. Agent Audit

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 3**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.11 AUDIT).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill e3-audit.md --complexity fast`

## Purpose

Audit agent execution logs: hallucination detection, workaround masking, missed issue filing.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

agent decision logs, issue tracker state

## Outputs

audit report + guardrail recommendations

## Model tier

fast (qwen3.6-plus) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

Requires: **E2** (must complete first)

## TODO (Phase 3)

- [ ] Fill in detailed workflow steps (mirrors §5.11 AUDIT of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
