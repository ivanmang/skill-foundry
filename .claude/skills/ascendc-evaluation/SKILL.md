---
name: ascendc-evaluation
description: Multi-case operator evaluation with precision testing and performance profiling, use when you want to evaluate the performance and correctness of your AscendC operator implementation.
category: ascendc-dev
relations:
  composes_with: [aog-perf-eval]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
---

## What I do

Complete evaluation pipeline for AscendC operators with:
- **Multi-case testing**: Run multiple test cases per operator
- **Three-way precision**: Compare custom kernel against PyTorch's own numerical error
- **Hardware profiling**: msprof-based performance measurement without dispatch overhead
- **Geometric mean**: Aggregate speedup across all test cases

## Prerequisites

### 1. Operator files in work directory

**CAKE2 operators** (`output/{op_name}/`):
```
output/{op_name}/
├── {op_name}_reference.py      # PyTorch reference implementation
├── {op_name}_custom.py          # Custom operator with ModelNew class
├── {op_name}.cpp                # PyBind bindings
├── {op_name}Custom/             # AscendC project
│   ├── build.sh
│   ├── build_out/
│   │   └── custom_opp_ubuntu_aarch64.run
│   └── ...
└── test_cases.py                # Test cases (you create this)
```

### 2. test_cases.py

**You must create** `test_cases.py` in the operator's work directory. Use exemplars from `skills/ascendc-evaluation/examples/`:

- **Unary operators** (FastGelu, ReLU, etc.): Copy `test_cases_unary.py`
- **Binary operators** (Matmul, Add, etc.): Copy `test_cases_binary.py`

## Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  Step 1   Install .run file                                         │
│           bash {op_name}Custom/build_out/custom_opp_*.run           │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Step 2   Generate PyBind bindings                                  │
│           python3 generate_pybind.py {op_name}                      │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Step 3   Create / verify test_cases.py                             │
│           (define TEST_CASES + generate_input())                    │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Step 4   Evaluate with multi-case testing                          │
│           python3 run_cases.py {op_name} [--msprof]                 │
│           ├─ Precision check (torch vs custom)                      │
│           ├─ Speedup measurement (msprof, if requested)             │
│           └─ Output JSON + summary table                            │
└─────────────────────────────────────────────────────────────────────┘
```

### Step 1: Install .run file

```bash
bash output/{op_name}/{op_name}Custom/build_out/custom_opp_ubuntu_aarch64.run \
    --install-path=$(pwd)/output/{op_name}
```

**⚠️ CRITICAL**: Always use **absolute paths** with `$(pwd)` expansion. Relative paths fail silently.

This creates:
```
output/{op_name}/vendors/customize/op_api/lib/libcust_opapi.so
```

### Step 2: Generate PyBind bindings

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/generate_pybind.py {op_name}
```

Generates and installs PyBind wheel for `torch.ops.cust.{op_name}`.

### Step 3: Create test_cases.py

**Read `api_description.md` section 8** to understand test cases, then:

```bash
# For unary operators (e.g., FastGelu)
cp ${CLAUDE_SKILL_DIR}/examples/test_cases_unary.py \
   output/{op_name}/test_cases.py

# For binary operators (e.g., Matmul)
cp ${CLAUDE_SKILL_DIR}/examples/test_cases_binary.py \
   output/{op_name}/test_cases.py
```

**Edit** `test_cases.py`:
- Update `TEST_CASES["operator"]` to your operator name
- **Translate EVERY row in the api_description.md test case table into a case entry — do not skip or merge any rows**
- Customize distribution generators if needed

> **Why all cases matter**: api_description.md defines the full benchmark. Omitting cases means the operator is never validated on those shapes/dtypes, which can hide correctness and performance regressions on real workloads (e.g., actual LLM shapes).

**Example mapping** (translate each row from the full table in api_description.md):
```markdown
| 1 | llama3_8b | (2048, 4096) | (32, 2048, 64) | (32, 64, 4096) | 1.0 | 1.0 | bfloat16 | LLaMA-3-8B |
| 2 | small_batch | (64, 128) | (4, 64, 64) | (4, 64, 128) | 1.0 | 1.0 | bfloat16 | 小批次基础测试 |
```
↓
```python
{
    "id": 1,
    "name": "llama3_8b",
    "shape1": [2048, 4096], "shape2": ...,  # all input shapes for this case
    "distribution": "normal",
    "dtype": "bfloat16",
    "description": "LLaMA-3-8B"
},
{
    "id": 2,
    "name": "small_batch",
    "shape1": [64, 128], "shape2": ...,
    "distribution": "normal",
    "dtype": "bfloat16",
    "description": "小批次基础测试"
},
```

### Step 4: Evaluate with multi-case testing

```bash
# Basic evaluation (all test cases)
python3 ${CLAUDE_SKILL_DIR}/scripts/evaluate.py {op_name}

# With explicit device ID
python3 ${CLAUDE_SKILL_DIR}/scripts/evaluate.py {op_name} --device-id 2

# With JSON output
python3 ${CLAUDE_SKILL_DIR}/scripts/evaluate.py {op_name} \
    --json-output output/{op_name}/results.json

# Custom work directory（⚠️ 必须指向父目录，见下方说明）
python3 ${CLAUDE_SKILL_DIR}/scripts/evaluate.py {op_name} \
    --work-dir output/{op_name}

# Explicit api_description path (still supported when the doc is not under work_dir)
python3 ${CLAUDE_SKILL_DIR}/scripts/evaluate.py {op_name} \
    --work-dir /path/to/operator \
    --api-desc /path/to/api_description.md
```

> ⚠️ **`--work-dir` 必须指向包含 `vendors/customize/` 和 `pybind_lib/` 的父目录**（即 `output/{op_name}/`），
> 而不是 AscendC 工程子目录（如 `output/{op_name}/{op_name}Custom/`）。
> 使用子目录会报：`FileNotFoundError: vendors/customize not found in .../OpNameCustom`
>
> 通常情况下，`api_description.md` 会由上游 `op-desc-generation` 阶段预先复制到 `work_dir/api_description.md`。
> 但 `evaluate.py` 仍保留 `--api-desc` 显式传参能力，用于非标准目录或跨阶段路径保真。

5. Continue to the next step in agent workflow


## Reference detail (load on demand)

Evaluation features, `test_cases.py` structure (shape/dtype distribution
types), the JSON output schema, CLI options, and example outputs live in
`references/evaluation-details.md` — load only the section you need
(§Features · §test_cases.py Structure · §Distribution Types · §JSON Output
Format · §CLI Options · §Example Output).

## When NOT to use

- Not for ACLNN/ATB operator evaluation — this is the AscendC `.run` + PyBind path.
- Not without a `test_cases.py` in the work dir — it must be authored first (see `references/evaluation-details.md` §test_cases.py Structure).

Fallback: if the `.run` file or PyBind generation is unavailable, report the
missing prerequisite and stop — do not fabricate evaluation results.

## Complete Example

```bash
# 1. Generate operator with CAKE2
# (produces output/fastgelu/)

# 2. Create test_cases.py
cp ${CLAUDE_SKILL_DIR}/examples/test_cases_unary.py \
   output/fastgelu/test_cases.py
# Edit test_cases.py based on api_description.md

# 3. Install .run file
bash output/fastgelu/FastgeluCustom/build_out/custom_opp_ubuntu_aarch64.run \
    --install-path=$(pwd)/output/fastgelu

# 4. Generate PyBind
python3 ${CLAUDE_SKILL_DIR}/scripts/generate_pybind.py fastgelu

# 5. Evaluate
python3 ${CLAUDE_SKILL_DIR}/scripts/evaluate.py fastgelu \
    --device-id 2 \
    --json-output output/fastgelu/results.json
```

## Notes

- **Python environment**: Use `.venv/bin/python3` if available for consistent torch_npu version
- **NPU device**: Always specify `--device-id` explicitly in multi-NPU environments
- **L2 flush**: Enabled by default for realistic performance measurement
- **test_cases.py is required**: Must be created manually from exemplars
- **msprof required**: Must be in PATH for performance measurement

## Troubleshooting

### "test_cases.py not found"
Create it from exemplars in `skills/ascendc-evaluation/examples/`

### "test_cases.py must define TEST_CASES dict"
Ensure your file has `TEST_CASES = {...}` at module level

### "test_cases.py must define generate_input()"
Add the function (copy from exemplar)

### "msprof failed"
Ensure msprof is in PATH: `which msprof`

### "No op_summary CSV found"
Check msprof output directory for profiling artifacts

### "Performance measurement failed"
Try with `--skip-performance` to run precision-only evaluation
