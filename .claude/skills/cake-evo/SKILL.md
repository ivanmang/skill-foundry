---
name: cake-evo
description: Entry point for evolving an AscendC kernel through parallel optimization variants. Routes to setup, evolve, and report skills. Use when starting a full evolution session.
category: ascendc-dev
relations:
  composes_with: [cake-evo-setup, cake-evo-evolve, cake-evo-report, op-desc-generation, reference-generation, functional-conversion, ascend-call-generation, dsl-baseline-generation, cake-code-review, cake-review]
entry: true
stages: cake-evo-setup, cake-evo-evolve, cake-evo-report
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: Phase 3 split (thin entry point)
---

# Cake Evo

Thin entry point for the kernel evolution workflow.

## When NOT to use

- Use the focused skills directly when you only need one stage:
  - configuration + shared prep → `cake-evo-setup`
  - parallel rounds → `cake-evo-evolve`
  - final summary → `cake-evo-report`
- Do not use for single-variant code review (use `cake-code-review` or `cake-review`).

## Procedure

1. Run `cake-evo-setup` to collect config and produce the shared workspace.
2. Run `cake-evo-evolve` to execute the parallel rounds until termination.
3. Run `cake-evo-report` to summarize the best results.

## Fallback

If any stage fails, stop and surface the error. Do not invent speedups or skip required shared files.

## Notes

- Strategy references and scripts remain under this directory.
- Full original step-by-step workflow is preserved in `references/original-workflow.md`.
- Related focused skills already exist: `cake-code-review`, `cake-review`.
