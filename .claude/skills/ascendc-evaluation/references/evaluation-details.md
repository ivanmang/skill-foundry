# ascendc-evaluation — features, formats, and CLI reference

_Moved verbatim from SKILL.md (SkillsBench Phase 3 slim): evaluation
features, `test_cases.py` structure, distribution types, JSON output
format, CLI options, and example output. Load the section you need._

## Features

### Multi-Case Testing

Runs **all** test cases defined in `test_cases.py` and aggregates results:

```
[1/10] Case 1: basic_1d
  ✅ Precision PASSED
  Reference: 5.10us
  Custom:    4.22us
  Speedup:   1.21x

[2/10] Case 2: basic_2d
  ✅ Precision PASSED
  Reference: 4.60us
  Custom:    4.24us
  Speedup:   1.08x

...

Geometric mean speedup: 1.01x (over 9 passed tests)
```

### Geometric Mean Speedup

Computes **geometric mean** instead of arithmetic mean for aggregate performance:

```python
geo_mean = exp(mean(log(speedups)))
```

This gives equal weight to speedups and slowdowns (1.5x speedup ≈ 0.67x slowdown).

### Three-Way Precision Comparison

Compares custom kernel error against PyTorch's own error:

1. **Golden** (CPU fp64): Highest precision baseline
2. **Ref** (NPU, working dtype): PyTorch reference on NPU
3. **Ans** (NPU, working dtype): Custom kernel on NPU

**Judgment**:
```
ratio = ans_error / max(ref_error, floor)

passed = (
    NO new NaN/Inf introduced
    AND ratios.max_re  <= 10.0
    AND ratios.mean_re <= 2.0
    AND ratios.rmse    <= 2.0
    AND ratios.svec    <= 2.0
)
```

**Meaning**: Custom kernel passes as long as its error is within reasonable multiples of PyTorch's own error.

#### Per-Dtype Tolerances

| dtype | atol | rtol | ulp_tol | sv_th | sv_err |
|-------|------|------|---------|-------|--------|
| bfloat16 | 1e-2 | 1e-2 | 2 | 2^-8 | 2^-16 |
| float16 | 1e-3 | 1e-3 | 2 | 2^-11 | 2^-16 |
| float32 | 1e-5 | 1e-5 | 2 | 2^-14 | 2^-30 |

Integer types default to exact match (atol=0). Quantization operators (float→int) should set `"quantized_output": True` in `test_cases.py` to apply ±1 LSB tolerance — see [precision.md](references/precision.md#quantized-output-flag).

#### Diagnosis Patterns

When a test fails, the system identifies the root cause:

| Pattern | Description | Likely Cause |
|---------|-------------|--------------|
| `nan_inf_introduced` | NaN/Inf in ans but not golden/ref | Division by zero, log(0), exp overflow |
| `zero_output` | Output near-zero everywhere | Placeholder code, incomplete computation |
| `localized_outlier` | max_re high, mean_re ok | Boundary or special-value path issue |
| `systematic_drift` | mean_re exceeded | Algorithm error, dtype cast loss |
| `small_value_error` | svec exceeded | Small-value underflow |
| `uneven_distribution` | rmse exceeded, others ok | Input-dependent precision patterns |

### msprof Performance Measurement

Uses **AdvancedPerformanceEngine** with msprof profiling to measure pure hardware kernel time:

- **No dispatch overhead**: Python/PyTorch/ACLNN dispatch latency eliminated
- **L2 cache control**: Flush L2 before each trial with 10240x10240 matmul + ReduceMax
- **Pattern extraction**: Median-based statistics excluding cold start
- **Accurate for short kernels**: Critical for decode-phase kernels (30-100us)

## test_cases.py Structure

### Unary Operator (Single Input)

```python
import torch

TEST_CASES = {
    "operator": "FastGelu",
    "operator_type": "unary",
    "cases": [
        {
            "id": 1,
            "name": "basic_1d",
            "shape": [256],
            "distribution": "normal",
            "dtype": "float32",
            "description": "基础1D形状"
        },
        # ... more cases
    ]
}

def generate_input(test_case: dict, device: str = "cpu") -> torch.Tensor:
    """Generate input tensor based on distribution."""
    shape = test_case["shape"]
    distribution = test_case["distribution"]

    if distribution == "normal":
        return torch.randn(shape, dtype=torch.float32, device=device)
    elif distribution == "near_zero":
        return torch.randn(shape, dtype=torch.float32, device=device) * 0.1
    # ... other distributions
```

### Binary Operator (Two Inputs)

```python
import torch
from typing import Tuple

TEST_CASES = {
    "operator": "Matmul",
    "operator_type": "binary",
    "cases": [
        {
            "id": 1,
            "name": "small_2d",
            "shape1": [32, 64],
            "shape2": [64, 128],
            "distribution": "normal",
            "dtype": "float32",
            "description": "小规模2D矩阵乘"
        },
        # ... more cases
    ]
}

def generate_inputs(test_case: dict, device: str = "cpu") -> Tuple[torch.Tensor, torch.Tensor]:
    """Generate input tensors based on distribution."""
    shape1 = test_case["shape1"]
    shape2 = test_case["shape2"]
    distribution = test_case["distribution"]

    if distribution == "normal":
        input1 = torch.randn(shape1, dtype=torch.float32, device=device)
        input2 = torch.randn(shape2, dtype=torch.float32, device=device)
        return input1, input2
    # ... other distributions
```

## Distribution Types

Common distributions supported in exemplars:

| Distribution | Implementation | Use Case |
|-------------|----------------|----------|
| `normal` | `torch.randn()` | Standard N(0,1) |
| `near_zero` | `torch.randn() * 0.1` | Near-linear region |
| `positive_large` | `torch.rand() * 6 + 2` | [2, 8] saturation region |
| `negative_large` | `torch.rand() * 6 - 8` | [-8, -2] attenuation region |
| `uniform` | `torch.rand()` | [0, 1] uniform |
| `ones` | `torch.ones()` | All ones (stability test) |

**Add custom distributions** as needed per operator by editing `generate_input(s)` function.

## JSON Output Format

```json
{
  "operator": "FastGelu",
  "operator_type": "unary",
  "total_cases": 10,
  "passed_cases": 9,
  "geometric_mean_speedup": 1.01,
  "results": [
    {
      "case_id": 1,
      "case_name": "basic_1d",
      "status": "PASS",
      "speedup": 1.21,
      "ref_time_us": 5.10,
      "custom_time_us": 4.22,
      "precision": {
        "passed": true,
        "ratios": {
          "max_re": 0.90,
          "mean_re": 0.39,
          "rmse": 0.26,
          "svec": 0.0
        },
        "diagnosis": "{'verdict': 'pass', 'failed_checks': [], 'pattern': None, 'root_causes': []}"
      }
    },
    {
      "case_id": 5,
      "case_name": "quant_int8",
      "status": "PASS",
      "speedup": 2.10,
      "ref_time_us": 8.40,
      "custom_time_us": 4.00,
      "precision": {
        "passed": true,
        "ratios": null,
        "diagnosis": null
      }
    },
    {
      "case_id": 10,
      "case_name": "non_aligned",
      "status": "ERROR",
      "error": "Tiling failed (non-aligned dims)",
      "speedup": 0.0
    }
  ]
}
```

## CLI Options

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/evaluate.py <op_name> [options]
```

| Option | Description | Default |
|--------|-------------|---------|
| `--work-dir` | Work directory path | `output/<op_name>` |
| `--device-id` | NPU device ID | `ASCEND_DEVICE_ID` or `0` |
| `--no-flush-l2` | Disable L2 cache flushing | Enabled |
| `--skip-performance` | Skip performance measurement | Not skipped |
| `--json-output` | JSON output file path | None |
| `--api-desc` | Explicit api_description(.md) path for dtype/doc alignment; still supported even when upstream already copies the doc into work_dir | work_dir/api_description.md or api_desc.md |
| `--verbose` | Show full output including msprof subprocess logs. Default is quiet mode: only case results, errors, and summary. Use `--verbose` when debugging evaluation failures. | Quiet (suppressed) |

### Output Modes

**Quiet mode (default)** — prints one compact line per case + summary, suppresses msprof subprocess noise (~10KB/case). Critical errors and precision failures always print regardless:

```
[1/10] basic                ✅ PASS  ref=    44.1us  custom=    13.2us  speedup=  3.34x
[2/10] small_vocab          ✅ PASS  ref=    36.2us  custom=    12.8us  speedup=  2.84x
...
[ALL PASSED] 10/10 tests passed, geometric mean speedup=2.73x
```

**Verbose mode (`--verbose`)** — full output with all logging.INFO messages and msprof subprocess output. Use when diagnosing profiling issues or investigating unexpected results.

## Example Output

After running evaluation, you'll see a summary table in the console:

```
╔════╤══════════════════╤══════════╤═════════════╤═══════════════╤═══════════╤════════════════════════════════════════╗
║ ID │ Test Case        │ Status   │ Ref (us)    │ Custom (us)   │ Speedup   │ Precision (max_re / mean_re / rmse)    ║
╠════╪══════════════════╪══════════╪═════════════╪═══════════════╪═══════════╪════════════════════════════════════════╣
║ 1  │ basic_1d         │ ✅ PASS  │ 5.10        │ 4.22          │ 1.21x     │ 0.90 / 0.39 / 0.26                     ║
║ 2  │ basic_2d         │ ✅ PASS  │ 4.60        │ 4.24          │ 1.08x     │ 1.10 / 0.42 / 0.26                     ║
║ 3  │ basic_3d         │ ✅ PASS  │ 11.00       │ 4.72          │ 2.33x ⭐  │ 1.03 / 0.42 / 0.27                     ║
║ 4  │ llm_small        │ ✅ PASS  │ 16.54       │ 13.34         │ 1.24x     │ 1.16 / 0.42 / 0.28                     ║
║ 5  │ llm_medium       │ ✅ PASS  │ 60.38       │ 51.76         │ 1.17x     │ 1.14 / 0.42 / 0.28                     ║
║ 6  │ near_zero        │ ✅ PASS  │ 5.04        │ 4.22          │ 1.19x     │ 0.84 / 0.39 / 0.25                     ║
║ 7  │ positive_large   │ ✅ PASS  │ 4.66        │ 4.22          │ 1.10x     │ 0.89 / 0.40 / 0.26                     ║
║ 8  │ negative_large   │ ✅ PASS  │ 4.70        │ 4.22          │ 1.11x     │ 0.76 / 0.39 / 0.25                     ║
║ 9  │ large_negative   │ ✅ PASS  │ 16.02       │ 13.46         │ 1.19x     │ 1.14 / 0.42 / 0.27                     ║
║ 10 │ non_aligned      │ ❌ ERROR │ -           │ -             │ 0.00x     │ Tiling failed (non-aligned dims)       ║
╠════╧══════════════════╧══════════╧═════════════╧═══════════════╧═══════════╧════════════════════════════════════════╣
║ Summary: 9/10 tests passed | Geometric Mean Speedup: 1.01x                                                          ║
╚═══════════════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
```

