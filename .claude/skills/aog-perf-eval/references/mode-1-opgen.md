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

