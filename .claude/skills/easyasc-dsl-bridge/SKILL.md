---
name: easyasc-dsl-bridge
disable-model-invocation: true
description: Use when wiring an easyasc-codegen kernel into CAKE evaluation — generate the torch_npu pybind cpp and ModelNew wrapper with easyasc-style EXECOP dispatch.
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
entry: true
relations:
  depends_on: [easyasc-codegen]
  composes_with: [ascendc-evaluation]
---

# easyasc DSL bridge

Wire an easyasc-codegen kernel into CAKE evaluation: generate the torch_npu pybind cpp and the ModelNew wrapper.
Open one reference at a time.

## Steps

| Step | Open |
|---|---|
| 1. Sanity-check inputs | `references/workflow.md` |
| 2. Run `scripts/gen_bridge.py` | `references/workflow.md` |
| 3. Validate the generated files | `references/workflow.md` |
| 4. Edit ModelNew if it has parameters | `references/workflow.md` |
| 5. Hand off to `ascendc-evaluation` | `references/workflow.md` |

What this does, inputs, outputs: `references/overview.md`.
Why the aclnn header is ground truth: `references/header-and-design.md`.
Supported patterns and scalar rules: `references/patterns.md`.
Troubleshooting: `references/troubleshooting.md`.

## Order

Depends on `easyasc-codegen` having finished with `--build`. Then generate, validate, edit if needed, continue to `ascendc-evaluation`.
The full original text is in `references/original-workflow.md`.
