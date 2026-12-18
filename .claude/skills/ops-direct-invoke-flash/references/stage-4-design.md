### 阶段 4：设计文档

编写 `docs/{OP}/{OP}_design.md`：

- 计算策略
- 带 `liveBytesPerElem` 的 UB buffer 清单
- 切分参数
- 向量指令序列
- Cast 链（如果输出 dtype 与计算 dtype 不同）
- 对于 Ascend950 / `dav-3510`：Reg 包装器清单、掩码/尾块策略、`CastTrait` 细节、规约标量槽布局，以及禁止 API 的规避

按 `harness.review` 与复杂度档位决定本阶段是否评审（见「文档评审开关」，默认 `auto`）：
- **跳过**（`off`，或 `auto` + simple 档）：不发起评审 Agent，在 STATE.md 记录按配置跳过。**下方「设计定稿前的确定性校验」仍须执行。**
- **`on` + simple 档**：`run_in_background=true` 启动 **1 个** `design-review` 合并 Agent（UB 预算 + 指令序列 checklist 合并；dav-3510 时该 checklist 额外含 Reg API 合规项）。
- **`auto` / `on` + complex 档**：`run_in_background=true` 并行启动 `ub-review` 和 `instr-review`；对 Ascend950 / `dav-3510` 再加 `reg-api-review`。

准确的提示词（含合并版）与验证清单见 [references/review-prompts.md](references/review-prompts.md)。发起了评审时：在等待评审时，可并行起草阶段 5 测试套件（见「并行起草」）。等待所有 Agent 完成，然后吸收其结论。在仍存在未解决的 Reg API FAIL 结论时，不要定稿设计。

**设计定稿前的确定性校验（与 `harness.review` 无关，始终执行）：** 逐条核对每个块大小 / 传输计数常量对所有支持 dtype 满足 `count * sizeof(T) >= 32`；UB 预算涵盖所有存活缓冲区且不超限；Cast 链符合支持矩阵。把核对结果写进设计文档——关掉评审后，这三项没有其他兜底。

在最终确定设计文档之前，对照 [references/common-failure-modes.md](references/common-failure-modes.md) 中的陷阱进行验证 —— 尤其是 UB 拷贝路径、32B DMA 最小值以及 Cast 支持矩阵。

对于 Ascend950 / `dav-3510`，还需对照 [references/reg-api-guide.md](references/reg-api-guide.md) 验证：在规划的向量路径中不得使用 `AscendC::MicroAPI`、不得使用 Membase、除 `asc_vf_call` 外不得使用裸 `asc_*` API，且不得使用经典 AscendC 的 compute/cast/reduce。

**退出条件：** 设计文档已存在，确定性校验已完成；若发起了评审，其结论均已吸收；若跳过，STATE.md 已记录跳过原因。

