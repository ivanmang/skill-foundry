### 阶段 3：定义文档

> **simple 档：** 见「simple 档快速路径」——本阶段与阶段 4 的文档**不要求先于实现**，改在阶段 6 首次编译进行中补写。确定性校验仍是强制项，但门禁时点从「构建前」变为「`pytest` 前」。

编写 `docs/{OP}/{OP}_definition.md`：

- 数学公式
- 输入/输出语义
- 数据类型策略
- 边界场景
- CPU 参考伪代码

在编写 CPU 参考伪代码之前，检查来源（如果提供了代码）是否存在迭代累加模式 —— 见 [references/common-failure-modes.md](references/common-failure-modes.md) § 迭代累加精度。如果输入是公式或描述，验证推导是否严谨，并与用户一起补全缺失的 I/O 细节。

按 `harness.review` 与复杂度档位决定本阶段是否评审（见「文档评审开关」，默认 `auto`）：
- **跳过**（`off`，或 `auto` + simple 档）：不发起评审 Agent，在 STATE.md 记录按配置跳过，写完定义文档并进入阶段 4。
- **`on` + simple 档**：`run_in_background=true` 启动 **1 个** `definition-review` 合并 Agent（数学+语义 checklist 合并）。
- **`auto` / `on` + complex 档**：`run_in_background=true` 并行启动 `math-review` 和 `semantics-review` 两个 Agent。

Agent 都会阅读定义文档与算子来源（如果存在来源文件）。准确的提示词（含合并版）、验证清单以及结构化判定格式见 [references/review-prompts.md](references/review-prompts.md)。

发起了评审时：在等待评审时，可并行起草阶段 4 设计文档草稿（见「并行起草」）。等待所有 Agent 完成，然后吸收其结论。如果任何检查为 FAIL，处理该问题并重新运行相关评审。如果两次评审相互矛盾，阅读双方结论与来源，做出判断，并记录解决方案。

**退出条件：** 定义文档已存在；若发起了评审，其结论均已吸收（没有未解决的 FAIL）；若跳过，STATE.md 已记录跳过原因。

