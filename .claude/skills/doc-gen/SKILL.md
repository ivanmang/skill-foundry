---
name: doc-gen
description: >
  Generate a CANN API reference document from source: preprocess, extract
  evidence (chip/product differences, parameters, constraints), generate a
  skeleton, then review — the shared staged pipeline both doc generators use.
  Use when asked to generate a CANN API/operator reference doc and the source
  domain (AscendC API vs ACLNN operator) is not yet chosen. Not for the
  domain-specific task rules (use skill:ascendc-doc-gen / skill:aclnn-doc-gen)
  nor for the external preprocess/finalize scripts (outside these skills).
category: doc-gen
origin: native
owner: skill-foundry
maturity: ready
source: distilled from ascendc-doc-gen and aclnn-doc-gen SKILL.md
relations:
  composes_with: [ascendc-doc-gen, aclnn-doc-gen]
license: CANN Open Software License Agreement Version 2.0
---

# Generate a CANN API reference doc

Abstract parent for the two doc generators. Both turn a CANN API/operator code
directory into a reference document through the same staged pipeline; they
differ only in the source domain (AscendC API vs ACLNN operators). Read this
first when asked to "generate a CANN API doc" before the domain is chosen, then
open the specialization for the domain-specific task rules.

## Procedure

1. Preprocess (external): produce the prototype/manifest artifacts the staged
   flow consumes (`0_*` inputs). These scripts run outside the skill.
2. Extract evidence: read the source + preprocess artifacts, then record
   chip/product differences, function prototypes, parameters, and constraints
   into a stage-1 artifact.
3. Generate: turn the extracted evidence into a draft reference (structure,
   tables, prototypes, examples) per the stage rules.
4. Review: verify against the rules and write the final reviewed draft.

The stages are strictly serial and each writes a numbered artifact; do not skip,
merge, or invent sections. Every conclusion must trace to source evidence, never
to name similarity, parameter-name translation, or model intuition.

## Backends

| Backend | Source domain | Stage names | Specialization |
|---|---|---|---|
| AscendC API (C++ headers) | AscendC API reference | chipdiff → extract → generate → review | `skill:ascendc-doc-gen` |
| ACLNN operators | ACLNN operator reference | extract+compare → formula+skeleton → review | `skill:aclnn-doc-gen` |

## When NOT to use

- Do not use this for the domain-specific task rules — open `skill:ascendc-doc-gen`
  or `skill:aclnn-doc-gen` and read their `tasks/` / `references/`.
- Do not use this for interface detection, selection, or the finalization scripts
  — that is the external preprocess/postprocess, outside these skills.