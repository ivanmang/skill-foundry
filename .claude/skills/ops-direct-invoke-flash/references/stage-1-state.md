### 阶段 1：状态跟踪

依据 [state-template.md](state-template.md) 创建 `docs/{OP}/STATE.md`。这是本地持久化进度记录。STATE.md 是持久化进度的唯一可信来源。

使用 `TaskCreate` 为每个阶段（阶段 2 到阶段 8，`harness.test_gate` 为 `on` 时包含阶段 7.5）创建会话内任务。
开始每个阶段时使用 `TaskUpdate(status="in_progress")`，完成时使用 `TaskUpdate(status="completed")`。完成每个阶段时更新 STATE.md 的勾选框。

**恢复之前的会话：** 如果 `docs/{OP}/STATE.md` 已存在，阅读它以确定哪些阶段已完成。仅为未完成的阶段重新创建 `TaskCreate` 条目。

**退出条件：** STATE.md 已存在，已创建会话内任务。

