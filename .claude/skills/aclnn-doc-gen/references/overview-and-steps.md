# ACLNN 文档生成技能

> **强制执行计划，必须优先遵守**：不要使用历史的五阶段串行模板。当前唯一允许的 LLM 阶段计划是：
> - 阶段 1：extract，写入 `1_extract.md`。
> - 阶段 2：compare，写入 `2_compare.md`，必须与阶段 1 extract 并行启动，不得等待 `1_extract.md`。
> - 阶段 3：formula，写入 `3_formula.md`，必须在阶段 1 extract 完成后与阶段 4 generate_skeleton 并行启动。
> - 阶段 4：generate_skeleton，写入 `4_generate_skeleton.md`，不是 generate，不生成完整文档；必须与阶段 3 formula 并行启动。
> - 阶段 5：review patch，写入 `5_review_patch.json`，不输出完整文档。
> 禁止输出“阶段2+3：formula 和 compare 并行执行”，禁止输出“阶段4：generate（文档生成）”，禁止把并行阶段改为串行。

## 概述

生成华为 CANN ACLNN 算子 API 参考文档。skill 只负责 LLM 分析阶段；预处理产物准备、函数原型拼接、公式块拼接、第二段执行接口固定章节拼接、4_generate.md 合成、review 补丁应用、调用示例拼接、空格规范化和最终文档写入由外部程序执行。

> **路径基准说明**：本文件（SKILL.md）所在目录即为**技能根目录**。下文所有 `references/`、`config/`、`tasks/`、`tools/` 路径均以技能根目录为基准，**与用户提供的算子目录和项目根目录无关**。执行任何读文件操作前，必须先确定 SKILL.md 的绝对路径，并以此推算技能根目录的绝对路径，再拼出目标文件的完整路径。例如，若 SKILL.md 位于 `C:\Users\foo\.config\opencode\skills\aclnn-doc-gen\SKILL.md`，则 `references/quantization_introduction.md` 的完整路径为 `C:\Users\foo\.config\opencode\skills\aclnn-doc-gen\references\quantization_introduction.md`。

### 执行步骤

1. **加载领域知识** — 按顺序读取以下参考文件，**所有步骤之前执行，每次会话只读一次**（路径相对于技能根目录）：
   - `references/quantization_introduction.md` — 量化概念（pertensor/perchannel/pergroup 等模式、组合量化、静态/动态量化），在算子代码中大量出现，不理解会导致误解参数语义和约束逻辑
   - `references/数据类型.md` — ACL 数据类型与文档简写形式的对照表，参数 dtype 描述必须使用表中简写形式
   - `references/broadcast关系.md` — 广播规则与限制，理解参数间 broadcast 约束的基础
   - `references/sparse_mode参数说明.md` — sparseMode 各取值的语义、mask 矩阵形态及适用场景，涉及 sparseMode 参数时必须参考
   - `references/chip_mapping.md` — 芯片/产品映射规则说明、匹配优先级、最终产品输出规范；用于解释如何匹配，不作为用户可编辑的生效映射表
   - `references/terminology_dict.yml` — 术语字典，统一 API 文档中的中文术语、英文缩写、参数描述和约束表述；后续所有阶段都应遵循
   - `config/error_codes.yml` — ACLNN 文档允许输出的错误码数值映射；不存在时使用默认 4 个
   - `config/product_mapping.yml` — 当前生效的产品型号映射表，已包含默认映射；用户可直接修改或新增。与 `chip_mapping.md` 默认表冲突时，以该 YAML 为准
2. **检测算子目录与接口** — 若用户已明确指定接口名，跳过接口检测。若未指定接口名，应由外部程序完成接口检测和选择；skill 内不运行检测脚本。
3. **确定路径变量** — 确定技能根目录、算子目录、项目根目录、目标接口名和输出目录 `{算子目录}/outputs/{目标接口名}/`。目标接口名使用完整 ACLNN 执行接口名，例如 `aclnnGroupedMatmulV5`；若输入是 `GetWorkspaceSize` 接口，规范化为对应执行接口名。
4. **检查外部预处理产物** — skill 不运行预处理脚本，只检查外部程序已生成的文件。至少应存在：
   - `0_extract_plan.json` — extract 预分析计划，推荐读取路径、函数和批量工具调用路线
   - `0_prototype.md` — 函数原型
   - `0_cross_dir.md` — 跨目录引用追踪
   - `0_chip_evidence.md` — 芯片证据
   - `0_error_codes.md` — 错误码证据
   - `0_call_example.md` — 调用示例，供外部最终合成使用

   若缺少必需预处理产物，停止对应阶段并报告缺失文件；不要在 skill 内临时运行预处理脚本。
5. **执行 LLM 阶段** — 必须按外部编排步骤执行，阶段产物都写入输出目录。注意：`1_extract.md`、`2_compare.md`、`3_formula.md`、`4_generate_skeleton.md`、`5_review_patch.json` 中的数字只是兼容既有产物命名，不代表执行顺序。并行阶段是强制要求，不是优化建议；不得为了简化执行而改为串行。

   **步骤 A：extract 与 compare 必须并行启动**

   - extract：读取 `tasks/extract.md`、`0_extract_plan.json`、`0_cross_dir.md`、`0_chip_evidence.md`、`0_error_codes.md`，写入 `1_extract.md`
   - compare：读取 `tasks/compare.md`、`0_prototype.md`、`0_cross_dir.md`，探索关联接口代码，写入 `2_compare.md`

   **步骤 B：formula 与 generate_skeleton 必须并行启动**

   等待 extract 完成后，formula 与 generate_skeleton 必须并行启动；generate_skeleton 同时要求 compare 已完成。不得先完成 formula 再启动 generate_skeleton，也不得先完成 generate_skeleton 再启动 formula。若 `3_formula.md` 与 `4_generate_skeleton.md` 已存在且非空，步骤 B 必须直接视为完成，禁止再次启动 formula 或 generate_skeleton；若只缺失其中一个产物，只启动缺失阶段。

   - formula：读取 `tasks/formula.md`、`1_extract.md`，生成公式块和变量映射，写入 `3_formula.md`
   - generate_skeleton：读取 `tasks/generate_skeleton.md`、`1_extract.md`、`2_compare.md`、`0_prototype.md`，生成不含公式正文、函数原型正文和第二段执行接口固定章节的文档骨架，写入 `4_generate_skeleton.md`

   **步骤 C：review patch 校验**

   等待 formula 与 generate_skeleton 都完成。读取 `tasks/review.md`，并将 `1_extract.md`、`2_compare.md`、`3_formula.md`、`4_generate_skeleton.md`、`0_prototype.md` 作为可按需读取的证据源；禁止默认全文读取这些上游产物。review 初始只读取完成校验所需的最小片段：`4_generate_skeleton.md` 的标题结构和目标章节、`0_prototype.md` 的目标接口原型片段、`3_formula.md` 的 `## 最终文档公式块`、`1_extract.md` 的 `## 文档生成语义基准`。仅在证据不足、索引冲突或需要构造唯一 `oldText` 时，才补读对应文件的最小相关片段。只输出分离补丁 `5_review_patch.json`。

6. **外部最终合成** — skill 到 `5_review_patch.json` 为止。外部程序负责将 `0_prototype.md` 的函数原型、`3_formula.md` 的最终公式块和第二段执行接口固定章节拼入 `4_generate_skeleton.md`，合成 `4_generate.md`，应用 `5_review_patch.json`，合成 `5_review.md`，追加 `0_call_example.md`，执行空格规范化，并写入 `{目标接口名}_YYYYMMDDHHMM.md`。
7. **最终输出** — skill 向用户报告本次已生成的阶段产物路径，以及仍需外部程序完成的合成步骤；不要宣称已生成最终交付物，除非外部程序已经完成最终合成。

**核心原则**：先搜索，后推理；按优先级提取；记录证据来源；通过文件传递阶段产出；skill 不执行外部预处理和最终拼接。

---

## 接口选择

**若用户在请求中已明确指定接口名（如"为 aclnnXxx 生成文档"），直接使用该接口名。**

若未指定接口名，skill 不运行接口检测脚本；应由外部程序先完成接口检测和选择，再把目标接口名传给 skill。接口选择规则：

- **多个算子目录**：列出目录供用户选择（可多选），每个选中算子独立执行后续流程；只有一个目录时直接使用
- **多个接口**：列出接口名供用户选择（可多选），每个选中接口独立生成一份文档；只有一个接口时直接使用

---

