---
name: aclnn-doc-gen
description: |-
  Generate Huawei CANN ACLNN operator API reference documentation. Use when asked to: generate ACLNN operator docs; analyze chip/product support differences; extract operator info (parameters, constraints, formulas); compare related interfaces (V1 vs V2, WeightNz variants); or understand an operator's function/params/constraints from its source directory. Follows the external orchestration flow (preprocess -> extract+compare in parallel -> formula+generate_skeleton in parallel -> review).
  生成华为 CANN ACLNN 算子 API 参考文档。当用户提到以下场景时必须使用此技能：
  - 生成 ACLNN 算子文档、生成 aclnn 文档、生成算子文档、写算子API文档
  - 分析 CANN 算子的芯片/产品差异、芯片差异分析、产品支持情况
  - 提取算子信息（参数、约束、公式）、提取算子信息、分析算子参数
  - 对比相关算子接口（V1 vs V2、WeightNz 变体）、接口对比
  - 生成公式分析报告、算子公式生成、推导算子计算公式
  - 用户提供算子目录路径，要求生成该算子的完整 API 参考文档
  - 用户提到 aclnn、ACLNN、CANN 算子相关文档任务
  - 用户给了一个算子代码目录，想了解该算子的功能、参数、约束
  即使只是问"这个算子支持哪些芯片"或"帮我分析这个算子的约束"，也应使用此技能。
version: 1.0.0
metadata:
  author: tzh
  category: doc-generation
category: doc-gen
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
relations:
  specializes: [doc-gen]
  similar_to: [ascendc-doc-gen]
---

# ACLNN doc generation

Generate an ACLNN operator API reference. Open one part at a time.

## Parts

| Part | Open |
|---|---|
| Overview and execution steps | `references/overview-and-steps.md` |
| Orchestration pipeline (preprocess → extract+compare → formula+skeleton → review) | `references/pipeline.md` |
| Program boundaries, final synthesis, output dirs | `references/boundaries-and-output.md` |

## Order

Preprocess, then extract and compare in parallel, then formula and skeleton in parallel, then review.
The full original text is in `references/original-workflow.md`.
