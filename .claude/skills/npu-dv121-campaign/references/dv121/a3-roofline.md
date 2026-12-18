---
name: a3-roofline
description: >
  Theoretical latency/throughput roofline vs measured; instruction-level gap analysis. USE FOR: roofline, theoretical, latency table, instruction throughput.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# A3. Instruction Roofline

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.1/5.3).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill a3-roofline.md --complexity balanced`

## Purpose

Theoretical latency/throughput roofline vs measured; instruction-level gap analysis.

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

kernel source, ISA throughput table, measured latency

## Outputs

roofline chart + gap report

## Model tier

balanced (qwen3.7-max) — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

No hard prerequisite. Theoretical roofline needs only the ISA throughput/latency table (data input). Optional measured-data feeders: **C3** (VMI VF kernel), **A2** (CA microbench), **A4** (microbench regression), or any existing kernel run.

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.1/5.3 of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
