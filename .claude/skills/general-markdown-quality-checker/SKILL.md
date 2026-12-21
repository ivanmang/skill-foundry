---
name: general-markdown-quality-checker
description: Use when checking general Markdown quality — structure, fluency, correctness, and npu/@ref tag validity. Value concentrated in the npu/@ref tag rules and routing to the specialist checkers; not for basic structure/fluency checks the model can do directly (paired-eval tie, 2026-12-14).
  对Markdown（MD）文档进行通用质量检查：结构完整性、语言通顺性、内容正确性，以及文档标签（npu标签/@ref位置标签）合法性，输出结构化问题列表及修改建议。适用于直接输入内容、单个文档、多个文档/目录三种场景。
  专项质检请分流给对应技能：
  - 标点/空格/路径 → markdown-punctuation-quality-checker
  - 术语/表格/隐私/敏感词合规 → markdown-compliance-quality-checker
  - 文件名规范 → markdown-filename-quality-checker
  - AscendC 文档 → ascendc-markdown-quality-checker；aclnn API 文档 → api-doc-qc-aclnn
  触发词：Markdown内容、结构检查、语言通顺、标签检查、质量检查、质检
version: 1.0.0
metadata:
  author: Huawei Technologies Co., Ltd.
  category: utility-doc
category: doc-quality
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
relations:
  composes_with: [markdown-punctuation-quality-checker, markdown-compliance-quality-checker, markdown-filename-quality-checker, ascendc-markdown-quality-checker, api-doc-qc-aclnn]
entry: true
---

# General markdown quality check

Open one reference at a time. Do not load them all.

## Open

| Part | File |
|---|---|
| principles | `references/principles.md` |
| input output | `references/input-output.md` |
| flow | `references/flow.md` |
| scan rules | `references/scan-rules.md` |
| anti patterns | `references/anti-patterns.md` |

## Order

Prepare data, run the checks, write the JSON, then verify the result before reporting.
The full original text is in `references/original-workflow.md`.
