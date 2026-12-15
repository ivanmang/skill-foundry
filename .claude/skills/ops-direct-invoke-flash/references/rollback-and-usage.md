## 阶段回退

如果在实现阶段 N 时发现某个阶段 M 产物（M < N）存在缺陷，更新该阶段 M 产物，若改动较为实质则重新运行其评审，再继续阶段 N。

## Agent 用法

使用 `Agent` 工具进行评审和可并行的分析。模式：

**并行评审 Agent** —— 是否发起由 `harness.review` 决定（见「文档评审开关」）；发起时在单条消息中以 `run_in_background=true` 启动：
- 为每个 Agent 起描述性的名字（例如 `math-review`、`ub-review`）
- 保持提示词具体：`Read X and Y, verify A/B/C, write findings to Z.`
- 要求结构化判定（PASS/FAIL/CONCERN）—— 见 [references/review-prompts.md](references/review-prompts.md)
- 等待完成通知；在继续之前确认结论文件存在且包含判定

**隔离探查** —— 使用 `subagent_type="Explore"` 进行只读研究：
- 在算子工程的 `operators/` 与插件自带的 `${CLAUDE_SKILL_DIR}/operators/` 范围内查找参考算子模式
- 搜索 AscendC 文档以获取 API 细节

**worktree 隔离** —— 当 Agent 编辑共享文件时使用 `isolation="worktree"`：
- 防止并行 Agent 互相覆盖各自的核函数代码
- 在多个算子同时移植时必不可少
- 写入不同文件的评审 Agent 不需要 worktree 隔离

**多算子批量移植** —— 为每个算子派生一个 worktree 隔离的 Agent：
- 见 [references/agent-team-patterns.md](references/agent-team-patterns.md)

可复用的提示词模板：[references/review-prompts.md](references/review-prompts.md)

## 故障排查日志

当你遇到非平凡问题时，向以下文件追加一条记录：

`docs/{OP}/plans/troubleshooting.md`

模板与反复出现的失败模式：
- [references/common-failure-modes.md](references/common-failure-modes.md)

如果某条 `Prevention` 项暗示了更好的工作流规则，在可行时把它作为文档改动的一部分，更新本 Skill 或其支撑文件。

## 支撑文件

- [state-template.md](state-template.md)：完整的 `STATE.md` 模板
- [references/implementation-patterns.md](references/implementation-patterns.md)：代码结构、构建、切分、核函数及 API 模式
- [references/reg-api-guide.md](references/reg-api-guide.md)：Ascend950 `AscendC::Reg` 策略、代码形态、模板及评审清单
- [references/reg-api-patterns.yaml](references/reg-api-patterns.yaml)：允许与禁止的 Reg API 扫描模式
- [references/review-prompts.md](references/review-prompts.md)：子 Agent 评审提示词模板
- [references/common-failure-modes.md](references/common-failure-modes.md)：故障排查模板及反复出现的陷阱
- [references/agent-team-patterns.md](references/agent-team-patterns.md)：多算子移植的 Agent Team 协同
- [scripts/detect_soc.py](scripts/detect_soc.py)：探测当前 NPU 的 `SocVersion` 与 `NpuArch`（dav-*），用于阶段 0 判定目标芯片
- [hooks/pre-build-check.sh](hooks/pre-build-check.sh)：自动化的构建前校验（检测 host-only 辅助函数）
- [hooks/post-edit-reminder.sh](hooks/post-edit-reminder.sh)：编辑后的核函数规范检查
