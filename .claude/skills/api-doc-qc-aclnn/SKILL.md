---
name: api-doc-qc-aclnn
description: |-
  Quality-check aclnn operator API reference docs against preset rules: spec compliance, code-doc consistency, completeness, readability, correctness. Triggers on checking/reviewing/auditing aclnn*.md docs.
  aclnn 算子 API 说明文档质检工具。用于检查算子 API 文档的质量，基于预设规则检测文档中的问题。
  当用户提到以下场景时触发：
  - 检查/质检/审核/验证 aclnn 算子 API 文档质量
  - 检查/质检/审核文档是否符合 aclnn 文档规范
  - aclnn 文档内容与代码一致性检查
  - aclnn 文档规范性、完备性、可读性、正确性检查
  - 审查/检查 aclnnxxx.md 文档
version: 1.0.0
metadata:
  author: Huawei Technologies Co., Ltd.
  category: utility-doc
category: doc-quality
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
entry: true
relations:
  specializes: [general-markdown-quality-checker]
  similar_to: [markdown-punctuation-quality-checker, markdown-compliance-quality-checker, markdown-filename-quality-checker, ascendc-markdown-quality-checker]
---

# aclnn API doc quality check

Open one reference at a time. Do not load them all.

## Open

| Part | File |
|---|---|
| principles | `references/principles.md` |
| input output | `references/input-output.md` |
| flow | `references/flow.md` |
| anti patterns | `references/anti-patterns.md` |

## Order

Prepare data, run the checks, write the JSON, then verify the result before reporting.
The full original text is in `references/original-workflow.md`.
