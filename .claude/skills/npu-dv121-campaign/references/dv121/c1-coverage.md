---
name: c1-coverage
description: >
  Cluster benchmarks by latency+signature; LLM judges boundary cases; produce minimal set. USE FOR: coverage, redundant, minimize, testcase cluster.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# C1. ISA Coverage & Minimization

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.10 COVERAGE).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill c1-coverage.md --complexity fast`

## Purpose

Cluster benchmarks by latency+signature; LLM judges boundary cases; produce minimal set.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

benchmark corpus, latency database

## Outputs

minimal coverage set + coverage matrix

## Model tier

fast (qwen3.6-plus) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

None (entry skill)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.10 COVERAGE of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
