---
name: ascendc-markdown-quality-checker
description: Use when checking AscendC Markdown docs for structural integrity, language fluency, spec compliance, and correctness.
category: doc-quality
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
entry: true
relations:
  specializes: [general-markdown-quality-checker]
  similar_to: [markdown-punctuation-quality-checker, markdown-compliance-quality-checker, markdown-filename-quality-checker, api-doc-qc-aclnn]
---

# AscendC API quality check

Open one reference at a time. Do not load them all.

## Open

| Part | File |
|---|---|
| overview | `references/overview.md` |
| flow | `references/flow.md` |
| scan rules | `references/scan-rules.md` |
| anti patterns | `references/anti-patterns.md` |

## Order

Prepare data, run the checks, write the JSON, then verify the result before reporting.
The full original text is in `references/original-workflow.md`.
