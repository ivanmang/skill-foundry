---
name: markdown-punctuation-quality-checker
description: Use when checking Markdown punctuation and spacing — Chinese-English mixed spacing, mismatched punctuation, and path format — under the preset rule set, for batch doc-QA pipelines; not for one-off spot checks of a short document a model can proof directly (paired-eval tie, 2026-12-14).
  对Markdown（MD）文档进行标点符号和空格使用规范性质检，基于预设规则检测文档中的标点符号、空格间距、路径格式等问题。适用于对"一段Markdown内容、一个Markdown文档、多个Markdown文档（包输入一个文档目录）"三种场景下Markdown内容的语法规范性检查，并输出结构化问题列表及修改建议。当用户提到以下场景时触发：
  - 检查/质检/审核/验证 Markdown 文档标点符号质量
  - 检查/质检/审核 Markdown 文档空格间距规范性
  - Markdown 中英文混排空格检查
  - Markdown 标点符号混用、缺失、配对检查
  - Markdown 路径格式规范性检查
  触发词：Markdown内容、质量检查、质检、标点检查、空格检查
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
  similar_to: [markdown-compliance-quality-checker, markdown-filename-quality-checker, ascendc-markdown-quality-checker, api-doc-qc-aclnn]
---

# Punctuation quality check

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
