## 外部程序边界

skill 不运行任何脚本。临时外部工具脚本放在技能根目录的 `tools/` 下，仅供外部程序或用户手动调用；LLM 阶段不得自行执行这些脚本。

外部程序在调用 skill 前必须完成预处理，并在输出目录生成以下文件：
- `0_extract_plan.json`
- `0_prototype.md`
- `0_cross_dir.md`
- `0_chip_evidence.md`
- `0_error_codes.md`
- `0_call_example.md`

skill 只读取这些文件，不负责生成它们。

skill 执行到 `5_review_patch.json` 后结束。外部程序负责：
- 将 `0_prototype.md` 的函数原型替换到 `4_generate_skeleton.md` 的 `{{ACLNN_PROTOTYPE_BLOCK_PLACEHOLDER}}`
- 将 `3_formula.md` 的 `## 最终文档公式块` 拼入 `4_generate_skeleton.md`
- 将第二段执行接口固定章节替换到 `4_generate_skeleton.md` 的 `{{ACLNN_EXECUTE_INTERFACE_BLOCK_PLACEHOLDER}}`
- 生成 `4_generate.md`
- 应用 `5_review_patch.json` 生成 `5_review.md`
- 拼接 `0_call_example.md`
- 执行格式/空格规范化
- 写入最终文档

---
## 外部最终合成约定

`## 调用示例` 章节不由模型生成，`4_generate_skeleton.md` 和 `5_review_patch.json` 中不得包含该章节。外部程序负责最终合成：

1. 从 `0_prototype.md` 读取函数原型正文。
2. 从 `3_formula.md` 读取 `## 最终文档公式块`。
3. 将函数原型替换到 `4_generate_skeleton.md` 的 `{{ACLNN_PROTOTYPE_BLOCK_PLACEHOLDER}}`。
4. 将公式块替换到 `4_generate_skeleton.md` 的 `{{ACLNN_FORMULA_BLOCK_PLACEHOLDER}}`。
5. 将第二段执行接口固定章节替换到 `4_generate_skeleton.md` 的 `{{ACLNN_EXECUTE_INTERFACE_BLOCK_PLACEHOLDER}}`，生成 `4_generate.md`。
6. 应用 `5_review_patch.json` 中的 `skeletonEdits` 和 `formulaBlockEdits`，生成 `5_review.md`。
7. 读取 `0_call_example.md`，在底稿末尾拼接 `## 调用示例` 章节。
8. 执行空格规范化。
9. 写入最终交付物 `{目标接口名}_YYYYMMDDHHMM.md`。

skill 不执行以上步骤，只描述产物与合成要求。

---
## 阶段产出目录

所有产出写入 `{算子目录}/outputs/{目标接口名}/`，其中 `{目标接口名}` 是完整 ACLNN 执行接口名，例如 `aclnnGroupedMatmulV5`：

```text
{算子目录}/outputs/{目标接口名}/
├── 0_extract_plan.json          # 外部预处理：extract 计划
├── 0_prototype.md               # 外部预处理：函数原型
├── 0_cross_dir.md               # 外部预处理：跨目录引用分析
├── 0_chip_evidence.md           # 外部预处理：芯片证据
├── 0_error_codes.md             # 外部预处理：错误码证据
├── 0_call_example.md            # 外部预处理：调用示例
├── 1_extract.md                 # skill：产品支持、芯片差异、参数、约束、语义基准
├── 1_extract_FAILED.md
├── 2_compare.md                 # skill：接口对比，必须与 extract 并行启动
├── 2_compare_FAILED.md
├── 3_formula.md                 # skill：公式分析与最终文档公式块
├── 3_formula_FAILED.md
├── 4_generate_skeleton.md       # skill：正文骨架，含公式、函数原型、执行接口固定章节占位符
├── 4_generate_skeleton_FAILED.md
├── 5_review_patch.json          # skill：问题驱动修正补丁
├── 5_review_patch_FAILED.md
├── 4_generate.md                # 外部合成：骨架 + 函数原型 + 公式块 + 执行接口固定章节
├── 5_review.md                  # 外部合成：应用 review patch 后的底稿
└── {目标接口名}_YYYYMMDDHHMM.md  # 外部合成：最终交付物
```









