### 阶段 6：核函数实现

> **simple 档：** 见「simple 档快速路径」——本阶段的 `make` 是全流程唯一一次 ASC 编译，以 `run_in_background=true` 发起，**编译期间**补写阶段 3/4/5 的三份文档（见「编译重叠」）；编译成功后一次性跑接口测试 + `--collect-only` + 完整 NPU 用例。

在 `{OP}.asc` 中增量实现：

1. device kernel `{OP}_kernel<T>()`（`__global__ __aicore__`，按 tile 处理 UB 数据）
2. tiling 函数 `calc_{OP}_tiling_params()`（返回 numBlocks / blockLength / tileSize）
3. `namespace op_{OP}` 中的 host 入口：按 dtype 分发，以 `{OP}_kernel<dtype><<<numBlocks, nullptr, aclStream>>>(...)` 启动核函数并返回输出张量
4. `TORCH_LIBRARY(op_{OP}, m)` 的 schema 定义与 `TORCH_LIBRARY_IMPL(op_{OP}, PrivateUse1, m)` 的实现绑定

对于 Ascend950 / `dav-3510`，按 [references/reg-api-guide.md](references/reg-api-guide.md) 中的 Reg 形态实现向量计算、cast 和规约：

- `__simd_vf__` 函数作用于 `__ubuf__` 指针和 `AscendC::Reg::RegTensor` 值。
- `__aicore__` 包装器将 `LocalTensor.GetPhyAddr()` 转换为 `__ubuf__` 指针并调用 `asc_vf_call`。
- 使用 `AscendC::Reg::UpdateMask` 或 `CreateMask` 生成全量/尾块掩码。
- 将 DMA、入队、UB 分配与同步保留在常规 AscendC 集成代码中。
- 在 Reg 路径中不要使用 `AscendC::MicroAPI`、Membase、除 `asc_vf_call` 外的裸 `asc_*` API，或经典 `AscendC::Mul/Cast/ReduceSum/Sigmoid/Sqrt/Duplicate/Adds/Muls` 风格的计算调用。

每完成一个有意义的步骤后：增量构建（`cd build && make -j`，复用阶段 2 的 cmake 配置，勿 `rm -rf build`）、运行测试、与定义文档和设计文档比对。如果测试失败，先修复再继续。

在最终确定之前，对照 [references/common-failure-modes.md](references/common-failure-modes.md) 验证 —— 尤其是 device 侧辅助函数调用、TBuf 生命周期 和 AscendC Cast 支持矩阵。代码模式见 [references/implementation-patterns.md](references/implementation-patterns.md)。

对于 Ascend950 / `dav-3510`，实现完成后对照 [references/reg-api-patterns.yaml](references/reg-api-patterns.yaml) 扫描实际的核函数源码，扫描方式按 `harness.review`（见「文档评审开关」）：
- **跳过**（`off`，或 `auto` + simple 档）：不起子 Agent，由主 Agent 直接对 `{OP}.asc` grep 该 yaml 中的禁止模式，并核对掩码为元素计数、尾块存储已加掩码。
- **其余取值**：重新运行只读的 API 查询子 Agent 或评审提示词做扫描。

无论走哪条路径，都要在构建前解决每一项禁止 API 的发现。

在阶段 6 中使用多个 Agent 时，始终使用 `isolation="worktree"`。

**退出条件：** 所有本地测试通过。

