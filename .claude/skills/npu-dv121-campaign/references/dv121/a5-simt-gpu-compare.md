---
name: a5-simt-gpu-compare
description: >
  Single-SM comparison NPU vs GPU (CUDA/Triton/PyTorch/Qwen NVFP4). USE FOR: compare, vs, baseline, SIMT, GPU, NPU vs GPU.
  STATUS: Phase 1 placeholder — full content lands in Phase 2.
---

# A5. NPU SIMT vs GPU Comparison

> **Status:** Phase 1 placeholder. Full workflow content lands in **Phase 2**.
> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (§5.8 COMPARE).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill a5-simt-gpu-compare.md --complexity balanced`

## Purpose

Single-SM comparison NPU vs GPU (CUDA/Triton/PyTorch/Qwen NVFP4).

## Preconditions

- SoC target set (`a5` default, or `a2a3`)
- Zone set (`blue` default, or `yellow`)
- `.venv` activated; `ASCEND_HOME_PATH` set where relevant
- Inputs below are available

## Inputs

NPU kernel, GPU baseline, toolchain source

## Outputs

comparison report (similar/better/gap)

## Model tier

default (balanced) per §4.3 — per `e1-...md` §4.6.3 (authoritative model-selection table).

## Dependencies

Requires: **D1-D4** (must complete first)

## TODO (Phase 2)

- [ ] Fill in detailed workflow steps (mirrors §5.8 COMPARE of the spec)
- [ ] Define output schema for `dispatch.py` validation
- [ ] Add helper scripts / reference docs under this skill directory
- [ ] Wire pre-condition checks into the dispatcher
