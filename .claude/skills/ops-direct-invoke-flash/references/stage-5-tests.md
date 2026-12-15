### 阶段 5：测试套件

> **simple 档：** 见「simple 档快速路径」——写完套件只做静态检查（`py_compile`），不 build/collect/跑用例；接口测试与用例收集推迟到阶段 6 唯一一次构建后。

在 `test_{OP}.py` 中构建完整的 pytest 测试套件，以 torch 作为 CPU 参考：

- 模块级 `SHAPES` 用例矩阵（最少：一个小 shape、一个非 tile 对齐 shape、一个大 shape，以及按定义文档每个边界场景各一个边界值用例）与 `DTYPES`（每个受支持 dtype 一项）
- 接口存在性测试：断言算子已注册到 `torch.ops.op_{OP}` 命名空间
- 用 `@pytest.mark.parametrize` 对 `(shape, dtype)` 参数化的 NPU 测试：在 NPU 上执行算子，与 torch CPU 参考用 `torch.allclose`（整型用 `torch.equal`）比对；以 `@pytest.mark.skipif(not torch.npu.is_available())` 守卫

检查命名：算子 host 入口应放在 `namespace op_{OP}` 内（而非顶层 `namespace {OP}`），以避免与标准库数学符号冲突（例如 `erf`、`sinh`、`exp`）—— 见 [references/common-failure-modes.md](references/common-failure-modes.md) § 测试命名冲突。

增量构建（`cd build && make -j`）后验证测试套件就绪：
- 运行接口存在性测试并确认通过：`pytest test_{OP}.py -v -k interface`。
- 确认参数化 NPU 用例能被正常收集：`pytest test_{OP}.py --collect-only -q`（应列出全部 `(shape, dtype)` 组合）。
- **不要**在此对骨架执行整套 NPU 用例——它们注定失败、只是消耗真机时间而不带来新信息；核函数正确性在阶段 6 验证。

**退出条件：** 测试套件就绪，接口测试通过，参数化用例可被收集。

