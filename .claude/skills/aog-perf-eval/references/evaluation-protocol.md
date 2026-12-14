# aog-perf-eval — 测量与报告协议

_Moved verbatim from SKILL.md (SkillsBench Phase 3 slim): 参考路径决策树、小算子拼接标杆路径要求、固定 Profiler 步数、性能用例 JSONL 完整规范、性能对比报告（Markdown）必备结构。按需加载对应章节。_

## 参考路径决策树（强制）

性能评估**始终**需要双路径对比（自定义算子 vs 标杆），按以下顺序确定标杆路径：

```
算子是否有标杆等价 API？
  ├─ 是（如 torch.nn.functional.*、torch_npu 内置算子）
  │    └─ 使用标杆 API 作为标杆路径
  └─ 否（无标杆等价接口）
       └─ 必须实现「小算子拼接」标杆路径 ← 本技能的强制要求
            └─ 用设计文档 §「参考实现」或「伪代码」中的 PyTorch 基础算子组合实现
```

### 小算子拼接标杆路径要求

当无标杆等价接口时，**必须**：

1. **从 design.md 读取参考实现**：设计文档通常包含 PyTorch 参考实现（伪代码或 Python 函数），以该实现为基础构建标杆路径。
2. **使用 PyTorch 基础算子组合**：`torch.zeros`、切片赋值、`.permute()`、`torch.cat` 等。不得使用循环+Python 标量赋值（否则 profiler 采集的是 CPU 算子而非 NPU 算子，无法公平对比）；整个标杆实现必须以张量操作为主，可在 NPU 上执行。
3. **在报告中明确标注**：报告头部须写明「无标杆等价接口，标杆路径为小算子拼接」，列明所用的基础算子。
4. **对比表格必须呈现**：不得因「无标杆接口」而退化为单路径报告，必须保留「自定义算子 per-step」「标杆 per-step」「比值」三列。

**NEVER**：以「无标杆等价接口」为由输出单路径报告或跳过对比表。

---

## 固定 Profiler 步数（强制）

| 参数 | 值 | 说明 |
|------|-----|------|
| `warmup` | **5** | 不允许脚本或 CLI 改为其它值 |
| `active` | **5** | 不允许脚本或 CLI 改为其它值 |
| `wait` | 默认 `0` | 可保留 CLI 或常量，按需 |
| `repeat` | 默认 `1` | 简单场景固定为 1；若 `repeat>1`，须在文档中说明 CSV 选取语义 |

每步末尾必须 **`prof.step()`**；循环总步数 = `repeat * (wait + warmup + active)`。

---


## 性能用例 JSONL 完整规范

以下为用例文件的 **完整** 字段与类型说明；**仅使用 `.jsonl`** 作为用例载体。

### 1. 文件形态

| 形态 | 说明 |
|------|------|
| **JSONL** | 每行 **一个** JSON 对象，行尾换行；空行忽略。扩展名 **`.jsonl`**。 |

**禁止**在本流程中生成或与用例同步维护 `.json` 数组文件。

### 2. 单条用例顶层结构

每个用例对象 **必须** 含键 **`"inputs"`**，值为 **数组**。

**Layer Norm 示例**（算子不同则替换 `build_inputs` 约定，结构仍须含 `inputs` 数组）：

```json
{
  "inputs": [
    { "name": "x", "type": "tensor", "required": true, "dtype": "float16", "shape": [8, 128] },
    { "name": "normalized_shape", "type": "attr", "required": true, "dtype": "int", "value": [128] },
    { "name": "use_affine", "type": "attr", "required": false, "dtype": "bool", "value": true },
    { "name": "eps", "type": "attr", "required": false, "dtype": "float", "value": 1e-05 }
  ]
}
```

- `inputs` 内各元素的 **`name` 在同一用例内唯一**。
- 其它算子：张量 / `tensor_list` / `attr` / 整数张量 `range` 等规则见 **`references/REFERENCE_JSON_CASE_FORMAT.md`**。

### 3. JSONL 完整示例（两行，Layer Norm）

```json
{"inputs":[{"name":"x","type":"tensor","required":true,"dtype":"float16","shape":[2,128]},{"name":"normalized_shape","type":"attr","required":true,"dtype":"int","value":[128]},{"name":"use_affine","type":"attr","required":false,"dtype":"bool","value":true},{"name":"eps","type":"attr","required":false,"dtype":"float","value":1e-05}]}
{"inputs":[{"name":"x","type":"tensor","required":true,"dtype":"float16","shape":[4,256]},{"name":"normalized_shape","type":"attr","required":true,"dtype":"int","value":[256]},{"name":"use_affine","type":"attr","required":false,"dtype":"bool","value":false},{"name":"eps","type":"attr","required":false,"dtype":"float","value":1e-05}]}
```

更完整的字段说明（`tensor_list`、`int` 张量 `range` 等）见 **`references/REFERENCE_JSON_CASE_FORMAT.md`**。

---


## 性能对比报告（Markdown）必备结构

报告格式严格参照 **`examples/sample_report.md`**，结构如下：

### 1. 标题

```markdown
# 性能评估结果
```

### 2. 对比表（统一单表，强制双路径）

所有用例在**同一张表**中展示，表头固定为 `Case | Shape | DType | 自定义算子(us) | 标杆(us) | 加速比`。

示例：

```markdown
## 性能对比

| Case | Shape | DType | 自定义算子(us) | 标杆(us) | 加速比 |
| ---- | ----- | ----- | ------------- | -------- | -------------- |
| 0 | [128, 4096] | float16 | 9.75 | 10.10 | 1.036 |
| 1 | [128, 5120] | float16 | 10.52 | 9.39 | 0.893 |
| 2 | [128, 6144] | float16 | 10.99 | 14.36 | 1.307 |
| 3 | [64, 6400] | float16 | 9.13 | 9.49 | 1.040 |
| 4 | [2, 1024, 4096] | float16 | 57.01 | 84.92 | 1.490 |
| 5 | [2, 1024, 6144] | float16 | 73.80 | 139.56 | 1.891 |
| 6 | [1, 2048, 6400] | float16 | 75.60 | 143.09 | 1.893 |
| 7 | [64, 4096] | float32 | 8.45 | 7.14 | 0.846 |
```

### 3. 全量汇总

使用 `## 全量汇总` 二级标题，内含**键值对表**：

```markdown
## 全量汇总

| 指标 | 值 |
| ---- | -- |
| 用例数 | N |
| 平均 加速比（>1 表示自定义算子更快） | X.XXX |
| 自定义算子更优（比值>1） | M |
| 标杆更优（比值<1） | K |
```

紧接其下用 `### 按数据类型汇总` 三级标题，展示分 dtype 的汇总表：

```markdown
### 按数据类型汇总

| DType | 用例数 | 平均 加速比 | 自定义算子更优 | 标杆更优 |
| ----- | ------ | ------------------- | ------------- | -------- |
| float16 | 7 | 1.364 | 6 | 1 |
| float32 | 1 | 0.846 | 0 | 1 |
```

### 4. 简短分析

使用 `## 简短分析` 二级标题，列出 **≥3 条** 无序列表形式的简短结论，内容涵盖：整体趋势、不同 dtype / shape 规模差异、访存与计算特征等。

```markdown
## 简短分析

- 平均 加速比 大于 1，自定义算子整体略有优势。
- 大 shape 下自定义算子优势更明显，向量路径利用更充分。
- float32 小 shape 场景自定义算子略逊于标杆，可能与 kernel launch 开销占比较高有关。
```

### 其他约定
- **不写**与报告重复的 `*_profiler_results.json`；中间统计仅存在于脚本内存中并写入 Markdown。

---


## 易错点

- `warmup` / `active` 被改为非 5，与技能约定不一致。
- 未使用 **`torch_npu.profiler`** 或 `prof.step()` 与 schedule 不一致。
- **`repeat>1`** 可能多份 `*_ascend_pt` 导出；按 mtime 取 CSV 时需说明语义。
- CSV 表头 BOM / 列名变化时须兼容 **Total Time(us)**。
- 自定义算子未注册时只做标杆路径；对比前须加载自定义库。
- **未读 `<op>-test-cases.md` 就直接自行设计用例**：testcase-gen 已生成统一用例文档，应优先从中提取 shape 和 dtype，避免重复设计。
- **未读 design.md 就直接生成用例**：导致 shape 不符合约束、缺少关键执行模式的覆盖（如漏掉 transpose=True 路径）。
- **以「无标杆等价接口」为由输出单路径报告**：必须实现小算子拼接标杆路径，始终输出双路径对比表。
- **小算子拼接用 Python 循环逐标量赋值**：profiler 采集的是 CPU 逻辑而非 NPU 算子，导致标杆路径耗时失真；标杆实现应以张量操作为主。
- **助手仅输出报告路径、未在当前对话中展示主要表格与汇总结论**（违反「对话内展示结果」）。
- **未通过 `--cases` 显式指定测试用例 JSON**：op-gen 目录通常有多个 `.json` 文件（`model.json`、`manifest.json`、`verification.json`），脚本按字母序盲选第一个会导致选错（如选到 `manifest.json`），HTML 报告生成失败或 case 信息错乱。必须先 `ls *.json` 确认正确的 JSONL 文件，再通过 `--cases` 传入。

---

## 参考实现（`examples/layer_norm_profiler_reference/`）

与 **`ascend-kernel/csrc/ops/layer_norm/test/`** 中 profiler 相关文件保持同构，包含：

- `layer_norm_profiler_common.py`、`benchmark_layer_norm_torch_npu_profiler.py`
- **`layer_norm_perf_cases.jsonl`（仅 JSONL，无 `.json`）**
- `LAYER_NORM_PROFILER_PERF_GUIDE.md`、`README.md`

新算子从该目录 **整体拷贝** 到 `csrc/ops/<op>/test/`，再替换算子名、前向调用、`build_inputs` 与 trace 子目录名。若仓内 `layer_norm/test/` 有更新，应同步回 `examples/layer_norm_profiler_reference/`。

---

