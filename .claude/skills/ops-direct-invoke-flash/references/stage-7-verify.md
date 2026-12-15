### 阶段 7：验证

> **simple 档：** 见「simple 档快速路径」——跳过独立的干净重建（阶段 6 已是全新配置上的首次编译）；仅在怀疑陈旧产物时才 `rm -rf build` 重建一次。

在目标 NPU 硬件上做最终验证：

1. 在 NPU 上做一次**干净重建**（这是全流程唯一的干净重建，用于排除增量编译的陈旧产物）：`rm -rf build && mkdir build && cd build && cmake -DCMAKE_ASC_ARCHITECTURES=${NPU_ARCH} .. && make -j`，然后 `pytest test_{OP}.py -v`
2. 检视构建/测试日志，迭代直到全部用例通过

确认核函数源码包含完整实现（而非阶段 2 的骨架）。陈旧构建产物的故障排查见 [references/common-failure-modes.md](references/common-failure-modes.md) § 构建新鲜度。

**退出条件：** NPU 上构建通过，测试套件全部通过。

### 阶段 7.5：黑/白盒测试门禁

从 Team `AGENTS.md` frontmatter 读取 `harness.test_gate`，取值为 `on` 或 `off`，默认 `off`。

- 若为 `off`：在 `docs/{OP}/STATE.md` 记录按配置跳过，并继续阶段 8。
- 若为 `on`：按照 `ascendc-st-design` skill 执行黑盒用例生成与执行；
  按照 `ascendc-whitebox-design` skill 执行白盒用例生成与执行；保留真实生成用例、执行结果、日志和 provenance。
- 将黑盒与白盒产物路径写入 `docs/{OP}/test-harness/results/test_gate.json`，路径均相对于 `docs/{OP}`。
- 运行 `python3 ${CLAUDE_SKILL_DIR}/scripts/validate_test_gate.py --operator-doc-dir docs/{OP}`，确认输出 `STATUS: PASSED`。
- 若有精度用例失败，回到阶段 6 修复实现，重新完成阶段 7 和阶段 7.5，并在 `docs/{OP}/plans/troubleshooting.md` 记录非平凡问题。

**退出条件：** `harness.test_gate` 为 `off` 且已记录跳过；或黑/白盒测试门禁通过。

