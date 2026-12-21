---
name: dsl-baseline-generation-cv
disable-model-invocation: true
description: Use when generating initial AscendDSL with scope('cube')/scope('vector') structure for CV fused operators, after the CV scaffold exists.
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
entry: true
relations:
  specializes: [dsl-baseline-generation]
  composes_with: [dsl-lowering]
---

# DSL baseline generation (CV)

Generate the initial AscendDSL for a Cube+Vector fused operator. Open one part at a time.

## Parts

| Part | Open |
|---|---|
| Workflow, env.json, input explain, fixpipe | `references/workflow.md` |
| Step 0: data dependency analysis (mandatory) | `references/step-0-dependency-analysis.md` |
| Complexity levels and generation requirements | `references/complexity-and-requirements.md` |

## Order

Check `env.json`, run the dependency analysis, then generate the DSL with `tl.scope('cube')` and `tl.scope('vector')`.
The full original text is in `references/original-workflow.md`.
