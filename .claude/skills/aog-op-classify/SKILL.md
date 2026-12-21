---
name: aog-op-classify
description: >
  Classify an op by reading its source (Python / PyTorch / AscendC) and
  emit `op_classification.json` with KB recommendations as the load-bearing
  output. Invoked by the Python orchestrator at Phase O1.7, or by a human for
  one-off inspection: `Skill(name="aog-op-classify", args="workspace/{op}")`.
  Use when Phase O1.7 needs operator classification and KB recommendations.
category: ascendc-dev
entry: true
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
relations:
  composes_with: [aog-self-critic, ascendc-backward-gen, ascendc-cross-gen-port, aog-a3-author, aog-input-gen-builder, aog-prior-art-verify]
---

# aog-op-classify

Read an op's source and emit `op_classification.json` with KB recommendations.
Open one step at a time. Do not load them all.

## Steps

| Step | Open |
|---|---|
| 1. Read source files | `references/step-1-read-source.md` |
| 2. Identify op-class tags | `references/step-2-identify-tags.md` |
| 3. Layer multiple tags | `references/step-3-layer-tags.md` |
| 4. Recommend KB sections | `references/step-4-recommend-kb.md` |
| 5. Write rationale | `references/step-5-rationale.md` |
| 6. Write JSON | `references/step-6-write-json.md` |

Inputs and the output schema: `references/inputs-and-schema.md`.
Anti-patterns and handoff: `references/anti-patterns.md`.

## Order

Read source, tag, layer, recommend KB, write rationale, write JSON.
The full original text is in `references/original-workflow.md`.
