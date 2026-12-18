---
name: skill-trace
description: >
  Track skill invocations, durations, and outcomes during operator generation.
  Records which skills were called, their inputs/outputs, and correlates with final results.
  MUST use when: (1) Starting any skill step, (2) Completing any skill step,
  (3) Final summary to correlate skills with outcomes.
allowed-tools: Read, Write, Edit, Bash
category: ascendc-dev
entry: true
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
relations:
  composes_with: [cake-evo, ascendc-op-debug]
---

# Skill Trace

Record which skills ran, how long they took, and how that correlates with the result.
Open one reference per operation. Do not load them all.

## When

- Starting a skill step
- Completing a skill step
- Final summary that correlates skills with outcomes

## Operations

| Operation | When | Open |
|---|---|---|
| TRACE-INIT | Task start | `references/trace-init.md` |
| TRACE-START | A skill begins | `references/trace-start.md` |
| TRACE-END | A skill finishes | `references/trace-end.md` |
| TRACE-META | Optional extra metadata | `references/trace-meta.md` |
| TRACE-FINALIZE | Task done | `references/trace-finalize.md` |
| TRACE-AGGREGATE | cake-evo multi-variant only | `references/trace-aggregate.md` |

File location and the JSON schema: `references/data-structure.md`.
How to print the summary: `references/output.md`.

## Order

1. TRACE-INIT once, at task start.
2. TRACE-START then TRACE-END for each skill step.
3. TRACE-FINALIZE at the end.
4. TRACE-AGGREGATE only for cake-evo, after all variants.

The full original text is in `references/original-workflow.md`.
