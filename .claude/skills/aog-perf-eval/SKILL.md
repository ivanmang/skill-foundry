---
name: aog-perf-eval
description: >-
  Use when measuring an AscendC operator's performance in an op-gen output directory. Dual-method evaluation: torch_npu.profiler (kernel_details.csv) plus wall-clock timing.
argument-hint: >-
  {output_dir}（例如 output/npukernelbench-a3/src/kernels/1_GELU）
category: ascendc-dev
relations:
  depends_on: [ascendc-evaluation]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
---

# /aog-perf-eval — AscendC 算子双方法性能评估

## 模式 1: op-gen 输出目录（推荐）

适用于本插件三个用户入口通过编排引擎产生的算子，位于 `output/<project>/src/kernels/<op>/`。

### 脚本

`scripts/aog_perf_eval.py` — 双方法 profiler + wall clock 性能测试脚本。与 skill 同目录演进，不受 vendor 更新影响。

### 测量方法

| 方法 | 数据源 | 测量内容 | 包含 |
|------|--------|----------|------|
| **Profiler（device 侧）** | `kernel_details.csv` → AI_VECTOR_CORE/AI_CORE（含 TensorMove） | NPU kernel 计算时间 | kernel 计算 + padding copy |
| **Wall Clock（host 侧）** | `time.perf_counter()` + `torch.npu.synchronize()` | 端到端延迟 | kernel + launch + sync 开销 |

**Profiler 采集方法（V5）**:
1. `torch_npu.profiler.Level1`，`skip_first=1+warmup`，`total_steps = skip_first + warmup + repeats`
2. 解析 `kernel_details.csv`（**不是** `operator_details.csv` — 自定义 aclrtlaunch kernel 在 operator 层不可见）
3. 过滤 `Accelerator Core ∈ {AI_VECTOR_CORE, AI_CORE}`（所有类型，含 TensorMove）
4. `sum(Duration(us)) / active_count` = 单步平均

### Step 0: 定位测试用例 JSON（MANDATORY）

**在调用 `aog_perf_eval.py` 之前，MUST 先确定正确的测试用例文件**。op-gen workspace/output 目录通常包含多个 `.json` 文件（如 `model.json`、`manifest.json`、`verification.json`），脚本无法自动区分哪个是测试用例 JSONL。

**定位规则**（按优先级）：
1. 列出目录下所有 `.json` 文件：`ls <output_dir>/*.json`
2. 确认哪个文件包含 `"inputs"` 数组的 JSONL 格式（每行一个 JSON 对象，含 `{"inputs": [{"name": "x", "type": "tensor", "shape": [...], "dtype": "..."}, ...]}`）
3. 典型文件名：`model.json`（op-gen workspace/output 的测试用例文件）
4. **排除**：`manifest.json`（单 JSON 对象，无 per-case inputs 结构）、`verification.json`、`*_all_case.json`、`*.json.bak`
5. 将正确文件通过 `--cases` 显式传入脚本

### 使用方式

```
/aog-perf-eval <output_dir>                             # 双方法测量，打印摘要
/aog-perf-eval <output_dir> --keep-traces               # 保留 profiler trace 目录
/aog-perf-eval <output_dir> --warmup 5 --repeats 50     # 自定义参数（默认值如上）
```

### 调用命令

```bash
ASCEND_RT_VISIBLE_DEVICES=<lane> python3 scripts/aog_perf_eval.py \
  --output_dir <output_dir> --cases <output_dir>/model.json \
  --output <output_dir>/perf_result.json \
  --html <output_dir>/perf_report.html [--keep-traces] [--warmup 5] [--repeats 50]
```

`--cases` 为必传参数。如果不传，脚本会按字母序选第一个 `.json` 文件，在有 `manifest.json` 等文件时可能选错，导致 HTML 报告生成失败。

### 输出文件

| 文件 | 内容 |
|------|------|
| `perf_result.json` | 完整 JSON，含 profiler + wall clock 两份 per-case 数据 |
| `perf_report.html` | HTML 报告：汇总卡片 + per-case 双方法并排对比表 |
| `profiler_traces/` | （需 --keep-traces）原始 profiler trace 目录，含 kernel_details.csv |

### HTML 报告结构

- 汇总卡片：Profiler speedup、Wall Clock speedup、≥1.0x 个数
- Per-case 对比表：Shape / dtype / approx / 元素数 / Ref(μs) / Asc(μs) / Speedup — profiler 和 wall clock 双列并排
- 底部方法说明

---

## 模式 2: ascend-kernel csrc/ops 流程（旧版）

以下内容描述原有 `ascend-kernel/csrc/ops/<op>/test/` 流程，使用 `op_statistic.csv` 及固定 `warmup=5, active=5`。

## 本技能目录内参考文件

执行本技能时，应优先使用 **本目录** 下材料：

| 文件 / 目录 | 用途 |
|-------------|------|
| **`SKILL.md`**（本文件） | 流程、目录约定、**完整 JSONL 用例规范**、报告结构、**固定 schedule** |
| **`references/REFERENCE_JSON_CASE_FORMAT.md`** | 与下文「性能用例 JSONL 规范」**同文** |
| **`references/REFERENCE_PROFILER_AND_METRICS.md`** | `torch_npu.profiler`、`op_statistic.csv`、`*_ascend_pt` 路径 |
| **`examples/sample_perf_cases.jsonl`** | 最小 LayerNorm 风格 JSONL，可复制改名 |
| **`examples/layer_norm_profiler_reference/`** | **Layer Norm 参考实现**（`layer_norm_profiler_common.py`、`benchmark_layer_norm_torch_npu_profiler.py`、用例 JSONL、说明）；新算子可复制该目录到 `csrc/ops/<op>/test/` 再替换前向与文件名 |

---

## 角色

在 **ascend-kernel** 中，为 `csrc/ops/<算子名>/` 建立可复用的 **profiler 性能用例** 与 **自定义算子 vs 标杆** 的 Markdown 报告流程。采集必须走 **`torch_npu.profiler`**，且 **`warmup` 与 `active` 固定为 5**（见下节）。细节见 **`references/REFERENCE_PROFILER_AND_METRICS.md`**。

**核心原则（两条强制约束）**：

1. **对比报告始终必须呈现**：无论标杆路径是标杆 API 还是小算子拼接，最终报告都必须含自定义算子 vs 标杆的双路径对比表，**禁止使用单路径报告替代**，**标杆必须在NPU上运行**。
2. **用例生成必须先读 `design.md`**：在生成任何 JSONL 用例之前，必须读取算子目录下的 `csrc/ops/<op>/design.md`，从中提取参数约束、典型 shape、支持的 dtype 及关键属性值，用例须覆盖设计文档中描述的所有执行模式。

---

## 用例来源：从 testcase-gen 用例文档加载（MANDATORY）

**在生成或修改任何 JSONL 用例之前**，**MUST** 首先读取 testcase-gen 产出的用例文档：

### Step 0：读取 testcase-gen 用例文档

```
READ csrc/ops/<op>/test/<op>-test-cases.md
```

从中提取：

| 提取项 | 在用例文档中的位置 | 用途 |
|--------|-------------------|------|
| SUPPORTED_DTYPES | §测试配置 | JSONL 用例的 dtype 覆盖范围 |
| TEST_SHAPES | §测试配置 | 小/中/大规模 shape 的选取基准 |
| GENERAL_SHAPES | §测试配置 | 泛化 shape，可补充用于性能场景 |
| NPU 调用方式 | §算子标杆 | 自定义算子的前向调用 |
| CPU 参考实现 | §算子标杆 | 标杆路径的参考实现 |

### testcase-gen 输出 → JSONL 用例转换规则

1. 从 TEST_SHAPES + GENERAL_SHAPES 中选取**代表性 shape**（覆盖小/中/大规模），避免重复
2. 每个 shape 遍历 SUPPORTED_DTYPES 中的全部 dtype
3. 结合 design.md 中的属性值（如 block_size、eps 等）填充 JSONL 的 `inputs` 字段
4. JSONL 用例总数 **≥ 8**
5. 算子标杆中的 NPU 调用方式和 CPU 参考实现用于构建自定义算子路径和标杆路径

> **若 `<op>-test-cases.md` 不存在**：回退为完全从 design.md 自行设计用例（按下方流程），但需在报告中注明"用例为自行设计，非 testcase-gen 产出"。

---

## 用例生成：必须先读 design.md（强制）

**在生成或修改任何 JSONL 用例之前**（无论是否已加载 testcase-gen 用例文档），必须执行以下步骤：

### Step 1：读取设计文档

```
READ csrc/ops/<op>/design.md
```

从中提取：

| 提取项 | 在 design.md 中的位置 | 用途 |
|--------|----------------------|------|
| 支持的数据类型 | §1「支持的数据类型」 | 用例的 dtype 覆盖范围 |
| 参数约束与取值范围 | §1「参数说明」约束条件列 | 属性值的合法范围（如 block_size ≤ 128） |
| 典型 shape / 输入规模 | §2「计算逻辑」/ §3「Tiling 策略」 | 小/中/大规模用例的 shape 基准 |
| 关键属性的模式组合 | §2「伪代码」/ §1「参数说明」 | 需要各自覆盖的执行路径（如 do_transpose=True/False、is_input_split=True/False） |
| 性能关键点 | §6「性能优化」/ §3「Tiling 策略」 | 影响性能的分支（如转置 vs 非转置走不同 DMA 路径） |

### Step 2：用例设计规则

| 规则 | 说明 |
|------|------|
| **覆盖所有执行模式** | design.md 描述了多个执行路径（如转置/非转置、input_split 模式）时，每种模式必须有至少一个用例 |
| **覆盖所有支持的 dtype** | 每种支持的数据类型至少有一组用例，典型中等规模 shape |
| **小/中/大规模 shape 各一组** | 小规模（内核 launch 开销主导）、中规模（典型生产场景）、大规模（访存带宽主导）各需覆盖 |
| **参数值来自约束范围** | 属性值（如 block_size）必须从 design.md 的约束条件中选取，不得随意设定 |
| **整数/索引张量值须语义合法** | win_lengths、offsets 等张量的具体值需满足算子语义（如 offsets 必须是合法的 window 起始偏移） |

### Step 3：验证用例

生成用例后检查：
- [ ] 所有 dtype 均已覆盖
- [ ] 所有执行模式（由 design.md 定义）均有对应用例
- [ ] 参数值（含属性值和整数张量值）在 design.md 约束范围内
- [ ] 包含至少一个「小 shape」用例和一个「大 shape」用例

---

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
