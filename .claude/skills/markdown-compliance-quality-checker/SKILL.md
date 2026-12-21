---
name: markdown-compliance-quality-checker
description: Use when checking Markdown compliance — terminology, tables, privacy, typos, and non-standard or discontinued-product terms. Use inside the doc-QA pipeline where the rules files and CHECKPOINT workflow exist; not for ad-hoc single-doc spot checks a model can do directly (paired-eval tie, 2026-12-14).
  对Markdown（MD）文档进行合规性专项质检：术语、表格、隐私，以及错别字/不规范用语/已下线产品术语（非政治性），输出结构化问题列表及修改建议。适用于直接输入内容、单个文档、多个文档/目录三种场景。通用结构/语言/标签检查请用 general-markdown-quality-checker。
  触发词：合规、术语、隐私、错别字、不规范用语、表格、质检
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
  similar_to: [markdown-punctuation-quality-checker, markdown-filename-quality-checker, ascendc-markdown-quality-checker, api-doc-qc-aclnn]
---

# Compliance quality check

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
