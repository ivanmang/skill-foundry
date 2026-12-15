---
name: aog-perf-eval
description: >-
  Use when measuring an AscendC operator's performance in an op-gen output directory. Dual-method evaluation: torch_npu.profiler (kernel_details.csv) plus wall-clock timing.
argument-hint: >-
  {output_dir}（例如 output/npukernelbench-a3/src/kernels/1_GELU）
category: ascendc-dev
relations:
  depends_on: [ascendc-evaluation]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
---
# aog-perf-eval

Evaluate an AscendC operator with two measurement methods. Open one part at a time.

## Parts

| Part | Open |
|---|---|
| Mode 1: op-gen output (preferred) | `references/mode-1-opgen.md` |
| Mode 2 and case loading | `references/mode-2-and-cases.md` |
| Measurement protocol and checklist | `references/protocol-and-checklist.md` |

## Order

Prefer mode 1. Locate the testcase JSON, measure, write the HTML report, show the result.
The full original text is in `references/original-workflow.md`.
