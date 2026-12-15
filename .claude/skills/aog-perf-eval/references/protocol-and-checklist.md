## 测量与报告协议（按需加载）

1. **参考路径决策树 + 标杆路径要求**（小算子拼接、baseline 选取）：`references/evaluation-protocol.md` §参考路径决策树。
2. **固定 Profiler 步数**（warmup/测量轮次）：同上 §固定 Profiler 步数。
3. **性能用例 JSONL 完整规范**（文件形态、单条结构、完整示例）：§性能用例 JSONL 完整规范。
4. **性能对比报告（Markdown）必备结构**（标题/统一单表/全量汇总/简短分析）：§性能对比报告必备结构。

## 文件落点（统一在算子 `test/` 子目录）

所有下列产物放在 **`ascend-kernel/csrc/ops/<op>/test/`**：

| 类别 | 命名约定（`<op>` 如 `layer_norm`） |
|------|-------------------------------------|
| 用例 **仅 JSONL** | **`<op>_perf_cases.jsonl`**（一行一个 JSON 对象）；**不维护、不生成** `<op>_perf_cases.json` |
| Markdown 报告 | **`<op>_torch_npu_profiler_report.md`**（唯一结构化结果落盘；**不生成** `<op>_torch_npu_profiler_results.json`） |
| Profiler 导出根目录 | **`test/profiler_trace/`**（或 `--trace-root` 覆盖） |

性能脚本、公共模块与上述文件 **同处 `test/`**。

---

## Profiler 与目录语义（摘要）

- 每次 `with torch_npu.profiler.profile(...)`，在 handler 目录下生成 **以 `_ascend_pt` 为后缀** 的导出目录；CSV 路径 **`…/*_ascend_pt/ASCEND_PROFILER_OUTPUT/op_statistic.csv`**。
- **每个用例、每种实现**（如 `custom` / `baseline`）**一次独立** `with`；子路径建议 `{trace_root}/{op_trace_tag}/{custom|baseline}/case_XXX/`，运行前清空 `case_XXX`。

详见 **`references/REFERENCE_PROFILER_AND_METRICS.md`**。

## 指标（摘要）

1. 对单次 `with` 对应 CSV：**各算子行 Total Time(us) 求和**。
2. **除以** `active×repeat`（`divisor_mode=active_steps` 时）或仅 `active`（`active_only`）。本技能固定 **`active=5`**；若 **`repeat=1`**，则 **`divisor = 5`**。

---

## When NOT to use

- Not for correctness/precision evaluation — that is `skill:ascendc-evaluation`; this skill measures performance (baseline vs custom, dual-path).
- Not for ACLNN/ATB operators — this is the AscendC op-gen output (or csrc/ops) path.

Fallback: 无双方法可对比（缺 baseline 或 custom 之一）时，报告单侧数据并显式标注
"无双路径对比"，不要伪造对比表。

## 对话内展示结果（MANDATORY）

生成 **`csrc/ops/<op>/test/<op>_torch_npu_profiler_report.md`**（或已存在且本次运行已更新）后，助手在**当前对话**的回复中 **MUST** 同时完成下列事项，**不得**只输出「报告已生成」和路径而不展示数据：

1. **粘贴主要性能内容**（用户无需打开文件即可阅读结论，展示内容与报告结构一致）：
   - **统一对比表**：表头 `Case | Shape | DType | 自定义算子(us) | 标杆(us) | 加速比`，所有 dtype 在同一张表中展示。case 多时可截断并注明「其余见报告」。
   - **全量汇总**：键值对形式的汇总指标（用例数、平均比值、自定义算子/标杆更优条数）及按数据类型汇总表。
   - **简短分析**：**≥3 条** 无序列表结论，涵盖整体趋势、不同 dtype / shape 规模差异、访存与计算特征等。

**NEVER**：仅回复报告路径；NEVER 用「请自行打开 Markdown」替代在对话中展示核心数字与结论。

---

易错点（常见陷阱）与参考实现说明见 `references/evaluation-protocol.md` §易错点；参考实现在 `examples/layer_norm_profiler_reference/`。

## 检查清单（助手自检）

- [ ] 已读取 **`csrc/ops/<op>/test/<op>-test-cases.md`**（若存在），从中提取 SUPPORTED_DTYPES、TEST_SHAPES、GENERAL_SHAPES、算子标杆
- [ ] 已读取 **`csrc/ops/<op>/design.md`**，从中提取 dtype、参数约束、典型 shape、执行模式
- [ ] 用例覆盖 design.md 中描述的**所有执行模式**（如 transpose/非transpose、input_split 模式等）
- [ ] 用例中参数值（属性值与整数张量值）均在 design.md 约束范围内
- [ ] 已确认标杆路径类型（标杆 API 或小算子拼接），并在报告头部明确标注
- [ ] 若无标杆等价接口，已实现**小算子拼接**标杆路径，且标杆实现以张量操作为主（非 Python 标量循环）
- [ ] 已用 **`torch_npu.profiler`**，且 **`warmup=5`、`active=5`** 未被改写
- [ ] 已生成或更新 **`<op>_torch_npu_profiler_report.md`**，格式与 `examples/sample_report.md` 一致：含 DType 列的统一对比表 + 全量汇总 + 按数据类型汇总 + 简短分析
- [ ] **已在当前对话中展示**含 DType 列的统一对比表、全量汇总、按数据类型汇总与 **≥3 条**简短分析结论，不仅附路径
- [ ] 已说明固定步数约定与指标口径
