## 外部编排流水线

### 阶段间数据流

```text
外部预处理
  ├─ 0_extract_plan.json
  ├─ 0_prototype.md
  ├─ 0_cross_dir.md
  ├─ 0_chip_evidence.md
  ├─ 0_error_codes.md
  └─ 0_call_example.md
        │
        ├──────────────┬──────────────┐
        │              │              │
        ▼              ▼              │
   1_extract.md   2_compare.md        │
        │              │              │
        ├──────┬───────┘              │
        │      │                      │
        ▼      ▼                      │
  3_formula.md 4_generate_skeleton.md │
        │      │                      │
        └──────┴──────────┐           │
                          ▼           │
                  5_review_patch.json │
                          │           │
                          ▼           ▼
                 外部合成 4_generate.md
                 外部合成 5_review.md
                 外部拼接调用示例并生成最终文档
```

### 跨阶段公共规则

**任务描述读取**：每个阶段执行前必须读取对应 `tasks/*.md`。阶段输出格式由任务文件定义，不能凭记忆复现。

**外部产物优先**：预处理产物已经包含函数原型、跨目录引用、芯片证据、错误码、调用示例和 extract 计划。阶段开始时先读取这些文件；缺失时报告外部预处理未完成，不在 skill 内补跑脚本。函数原型正文以 `0_prototype.md` 为唯一来源，模型只能用它对齐参数表，不得自行生成或修改函数原型。

`0_extract_plan.json` 只作为读取路线图和加速索引，不是证据全集：
- 不能替代 `0_cross_dir.md`、`0_chip_evidence.md`、`0_error_codes.md`。
- 不得只根据 extract plan 输出产品支持、芯片差异、参数约束或错误码结论。
- 当 plan 信息不足、结论无法闭环或其他预处理产物提示额外命中时，按需补读对应片段和必要源码上下文。
- 补读目标是补齐证据闭环，不要求默认读完整预处理产物全文。

**extract 语义基准**：`1_extract.md` 必须输出 `## 文档生成语义基准`。formula 和 generate_skeleton 都以该节作为参数描述、公式变量和变量映射的共同基准，确保并行生成后仍能对齐。generate_skeleton 和 review 阶段禁止读取源码；若 `1_extract.md` 信息不足，只能保守标注 `<span style="color:#dc2626;">【需用户补齐】</span>`、输出 issue 或失败，不得回源码补证。

**芯片标识替换**：输出面向外部用户，内部芯片标识必须转换为固定 6 个对外产品型号。`references/chip_mapping.md` 只说明匹配规则和默认表；实际映射以 `config/product_mapping.yml` 为准。若 YAML 中缺少某项，可参考 `chip_mapping.md` 的默认规则理解；最终文档允许出现的产品型号白名单固定，不允许通过配置新增。不得泄漏代码层面的芯片/架构标识。

**错误码范围**：ACLNN 文档只输出 `ACLNN_ERR_PARAM_NULLPTR`、`ACLNN_ERR_PARAM_INVALID`、`ACLNN_ERR_INNER_INFERSHAPE_ERROR`、`ACLNN_ERR_INNER_TILING_ERROR` 这 4 个错误码；数值码从 `config/error_codes.yml` 读取，文件不存在或非法时使用默认值。

**跨目录引用追踪**：代码分析前读取 `0_cross_dir.md`，追踪到的外部文件与本算子目录内文件同等对待。

**代码分析清单**：仅 extract、compare、formula 这三类分析报告允许在末尾附 `## 代码分析清单`。`4_generate_skeleton.md` 是对外文档骨架，严禁输出 `## 代码分析清单`、源码路径、分析原因或任何分析痕迹。

**失败标志文件**：阶段无法产出有效结果时写入 `{N}_{阶段名}_FAILED.md`，不写不完整的正常产物。下游阶段发现依赖缺失且存在 `_FAILED.md` 时立即停止。

**阶段幂等与防重复执行（强制）**：每个 LLM 阶段启动前必须先检查对应目标产物是否已经存在且非空。若目标产物已经存在，且不存在同阶段 `_FAILED.md`，该阶段必须直接判定为已完成，禁止再次启动 task、禁止覆盖已有产物，除非用户明确要求“重新生成/覆盖”。同一会话内某阶段 task 已返回成功后，必须记录为 completed；后续推理再次进入该步骤时只能复用已有产物，不得重新执行。

**并行阶段幂等规则（强制）**：步骤 A 和步骤 B 的“必须并行启动”只适用于两个目标产物都未成功生成的首次执行。若并行组中某个产物已存在且非空，只启动缺失的阶段；若两个产物都已存在且非空，整个并行组直接视为完成。尤其是 `3_formula.md` 与 `4_generate_skeleton.md` 均已存在时，步骤 B 禁止再次启动 formula 或 generate_skeleton。

**子任务 prompt 最小化（强制）**：启动各阶段 task 时，只允许传递阶段名、技能根目录、算子目录、目标接口、输出目录、任务文件路径、必须读取的输入文件路径和阶段禁止项。禁止把 `1_extract.md`、`2_compare.md`、`3_formula.md`、`4_generate_skeleton.md`、`0_prototype.md` 或源码分析结果大段内联进子任务 prompt；禁止手写、复述或压缩 `tasks/*.md` 中的详细规则；禁止把旧规则、历史总结、领域知识摘要、参数列表、产品支持结论、dtype/shape 摘要、返回值规则、约束规则注入子任务。子任务必须自行读取对应 `tasks/*.md` 和所需输入片段，以任务文件为准。

**子任务 prompt 模板（强制）**：每个 task prompt 只能使用以下结构，不得新增 `Critical rules`、`Domain knowledge references`、`Process`、`核心要求` 等大段规则区块：
```text
执行 {阶段名} 阶段。
技能根目录：{skillRoot}
算子目录：{operatorDir}
目标接口：{interfaceName}
输出目录：{outputsDir}
任务文件：{taskFile}
输入文件：
- {inputFile1}
- {inputFile2}
输出文件：{outputFile}
禁止项：{stageForbiddenItems}
请先读取任务文件，再按任务文件要求读取输入文件的必要片段，生成输出文件。不得复述任务规则，不得读取未列出的文件，除任务文件明确允许的按需补读外不得扩展输入范围。
```

### 各阶段任务（按执行步骤）

#### 步骤 A1：extract（算子信息提取，输出 `1_extract.md`）

- 读取 `tasks/extract.md`
- 读取 `0_extract_plan.json`、`0_cross_dir.md`、`0_chip_evidence.md`、`0_error_codes.md`
- 按 extract 计划优先使用推荐路径、函数和批量读取路线，减少反复探索
- 输出 `1_extract.md`
- 必须包含 `## 文档生成语义基准`，供 formula 与 generate_skeleton 并行使用

#### 步骤 A2：compare（接口对比，输出 `2_compare.md`）

- 读取 `tasks/compare.md`
- 读取 `0_prototype.md`、`0_cross_dir.md`
- 必须与 extract 并行启动，不依赖 `1_extract.md`；不得等待 extract 完成后再执行
- 输出 `2_compare.md`

#### 步骤 B1：formula（公式生成，输出 `3_formula.md`）

- 读取 `tasks/formula.md`
- 读取 `1_extract.md`，特别是 `## 文档生成语义基准`
- 生成公式分析报告和可直接拼入最终文档的 `## 最终文档公式块`
- 输出 `3_formula.md`

#### 步骤 B2：generate_skeleton（正文骨架生成，输出 `4_generate_skeleton.md`）

- 读取 `tasks/generate_skeleton.md`
- 读取 `1_extract.md`、`2_compare.md`、`0_prototype.md`
- 禁止读取源码或主动探索算子目录；所有结论必须来自上游阶段产物
- 输出 `4_generate_skeleton.md`
- `## 功能说明` 的 `- 计算公式：` 位置只放占位符 `{{ACLNN_FORMULA_BLOCK_PLACEHOLDER}}`，不推导、不改写公式
- `## 函数原型` 章节只放占位符 `{{ACLNN_PROTOTYPE_BLOCK_PLACEHOLDER}}`，不生成、不补写、不改写函数签名
- 第二段执行接口固定章节只放占位符 `{{ACLNN_EXECUTE_INTERFACE_BLOCK_PLACEHOLDER}}`，不生成、不补写、不改写固定参数表和返回值说明

#### 步骤 C：review（一致性校验补丁，输出 `5_review_patch.json`）

- 读取 `tasks/review.md`
- 禁止读取源码或主动探索算子目录；只校验阶段产物之间的语义一致性和明显内部实现泄漏
- 将 `1_extract.md`、`2_compare.md`、`3_formula.md`、`4_generate_skeleton.md`、`0_prototype.md` 作为按需证据源，禁止默认全文读取
- 初始只读取 `4_generate_skeleton.md` 的标题结构和目标章节、`0_prototype.md` 的目标接口原型片段、`3_formula.md` 的 `## 最终文档公式块`、`1_extract.md` 的 `## 文档生成语义基准`
- 仅在语义证据不足、语义冲突或需要构造唯一 `oldText` 时补读对应文件的最小相关片段；纯格式类问题由外部 finalize 脚本处理，review 不做全量格式审查
- 只输出 `5_review_patch.json`
- 不输出完整文档，不应用补丁，不合成最终文档

---
