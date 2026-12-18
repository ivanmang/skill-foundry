---
name: ptoas-e2e-incore-regression
description: Reproducible workflow to split a large PyPTO e2e scope into incore PTO kernels, generate PTOAS C++ + npu_validation cases, run simulator regression, and produce a performance report with commit hashes.
---

# PTOAS E2E Incore Regression

Use this skill when you need a stable regression workflow across repository versions (PTOAS / PyPTO / PTO-ISA), with emphasis on:
- compiling a large scope (e.g., Qwen decode scope) into multiple incore kernels
- generating `.pto`, `*-pto.cpp`, and `npu_validation` testcases
- running each incore testcase in simulator mode
- collecting per-incore tick metrics and failures
- recording commit hashes for traceability

This guide uses `qwen3_32b_decode_scope2.py` (A2/A3 first) as a concrete example.

---

## 1) Goal and Success Criteria

For each incore function:
- a runnable testcase exists under `test/samples/<Case>/npu_validation/<incore_name>/`
- simulator run is attempted via `GOLDEN_MODE=sim ./run.sh`
- result status is recorded (`PASS`/`FAIL`)
- `total tick` is parsed if available
- failures are preserved in report (no hard stop on first failure)

Regression record must include:
- repo commit hashes (`PTOAS`, `pypto-main`, `pypto-lib-main`, `pto-isa-main`)
- testcase list and run status
- per-incore tick values

---

## 2) Environment and Repository Inputs

Expected workspace layout (example):
- `/mnt/workspace/github/PTOAS`
- `/mnt/workspace/github/pypto-main`
- `/mnt/workspace/github/pypto-lib-main`
- `/mnt/workspace/github/pto-isa-main`

Typical env setup:
```bash
source /usr/local/Ascend/cann/set_env.sh
export PTO_ISA_ROOT=/mnt/workspace/github/pto-isa-main
```

Optional but recommended:
- set a dedicated output/report folder per run
- keep one run per commit tuple

---

## 3) Compile e2e scope into raw `.pto` (A2/A3 + A5 optional)

For PyPTO e2e scope script:
- `pypto-lib-main/examples/models/qwen3/qwen3_32b_decode_scope2.py`

Generate raw PTO by compiling with `skip_ptoas=True`.

Reference pattern:
```python
from pypto import ir
from pypto.backend import BackendType

program = build_decode_attention_program()
ir.compile(program, output_dir=..., backend_type=BackendType.Ascend910B, skip_ptoas=True, dump_passes=True)
# optional A5
ir.compile(program, output_dir=..., backend_type=BackendType.Ascend950, skip_ptoas=True, dump_passes=True)
```

Expected artifacts (example):
- `.../kernels/aiv/decode_attention_incore_*.pto`
- `.../kernels/aic/decode_attention_incore_*.pto`

---

## 4) Stage PTO kernels into PTOAS sample directory

For A2/A3 example:
- sample root: `PTOAS/test/samples/Qwen3DecodeScope2A3`

Copy all incore `.pto` into sample root, then run PTOAS lowering to C++:
```bash
PTOAS_BIN=/mnt/workspace/github/PTOAS/build/tools/ptoas/ptoas
for f in PTOAS/test/samples/Qwen3DecodeScope2A3/*.pto; do
  b="${f%.pto}"
  "$PTOAS_BIN" --pto-level=level3 "$f" -o "${b}-pto.cpp"
done
```

(For A5, add `--pto-arch a5`.)

---

## 5) Generate `npu_validation` testcases per incore

Use:
- `PTOAS/test/npu_validation/scripts/generate_testcase.py`

For A2/A3 simulator-oriented case generation:
```bash
GEN=PTOAS/test/npu_validation/scripts/generate_testcase.py
for cpp in PTOAS/test/samples/Qwen3DecodeScope2A3/*-pto.cpp; do
  tc="$(basename "$cpp" -pto.cpp)"
  python3 "$GEN" \
    --input "$cpp" \
    --testcase "$tc" \
    --run-mode sim \
    --soc-version Ascend910B1 \
    --emit-semantic-hook
done
```

Expected output per testcase directory:
- `main.cpp`
- `<testcase>_kernel.cpp`
- `launch.cpp`
- `CMakeLists.txt`
- `golden.py`
- `compare.py`
- `outputs.txt`
- `validation_meta.env`
- `run.sh`

---

## 6) Run each incore testcase in simulator mode

Per case command:
```bash
GOLDEN_MODE=sim PTOAS/test/samples/Qwen3DecodeScope2A3/npu_validation/<incore_name>/run.sh
```

Recommended batch execution behavior:
- continue on failure
- capture stdout/stderr per case into log files
- parse tick with tolerant regex, e.g.:
  - `total tick`
  - `Total Tick`
  - fallback `tick` line

---

## 7) Report format (CSV + Markdown)

Recommended columns:
- `incore`
- `run_status`
- `exit_code`
- `total_tick`
- `compare_status`
- `note`

Example Markdown row:
```text
| decode_attention_incore_0 | PASS | 0 | 7672 | PASS | - |
```

Failure row example:
```text
| decode_attention_incore_3 | FAIL | 2 | N/A | UNKNOWN | ...target feature error... |
```

---

## 8) Commit hash capture for traceability

Before/after run, collect exact revisions:

```bash
for r in /mnt/workspace/github/PTOAS /mnt/workspace/github/pypto-main /mnt/workspace/github/pypto-lib-main /mnt/workspace/github/pto-isa-main; do
  if [ -d "$r/.git" ]; then
    echo "[$r]"
    git -C "$r" rev-parse HEAD
    git -C "$r" branch --show-current || true
    git -C "$r" status --short | head
  else
    echo "[$r] not a git repo"
  fi
  echo
done
```

Store these in report header (or separate `revisions.txt`).

---

## 9) Qwen Scope2: known generator updates required (already implemented)

To make Qwen scope2 incore regression work reliably, `generate_testcase.py` was improved in these areas:

1. **Input generation placeholder fix**
- Correctly replaces template placeholder in `golden_template.py` so generated `golden.py` contains real input generation statements.

2. **Multi-output pointer detection**
- Not only one output: now detects **all** output pointers written by `TSTORE(...)`.
- Uses `GlobalTensor<...>(ptr_expr, ...)` matching and alias/cast resolution back to kernel params.

3. **Buffer size inference robustness**
- Improved pointer-offset expression evaluation for `GlobalTensor`-based access patterns.
- Uses fallback expression evaluation with unknown identifiers defaulted safely, improving inferred `elemCount_*`.

4. **Safer scalar defaults in generated host code**
- Scalars default to zero values (`0`, `0.0`, `false`) to reduce invalid configuration risks for standalone incore runs.

5. **Optional semantic hook generation**
- New `--emit-semantic-hook` adds a structured stub to `golden.py`:
  - `load_inputs_from_bin()`
  - `compute_golden(tensors, params)` (stub)
  - `write_golden_outputs(tensors)`
  - env switch `SEMANTIC_GOLDEN=1`

These changes are essential for scope2-style kernels where multiple GM outputs are updated in one incore function.

---

## 10) Recommended regression execution script behavior

A robust regression runner should:
- regenerate testcase folders each run (avoid stale artifacts)
- run all incore cases even if some fail
- produce:
  - `logs/<incore>.log`
  - `sim_tick_report_*.csv`
  - `sim_tick_report_*.md`
  - `revisions.txt`
- parse and record first meaningful error line for failed cases
- avoid deleting raw logs (for later root-cause)

---

## 11) Future work (semantic golden)

Current regression is primarily runtime/functional stability + tick trend per incore.

Future enhancement:
- connect per-incore testcase generation with semantic golden sources (PyPTO-level `golden_decode_attention`) using a mapping layer between semantic tensors and lowered `v*` ABI buffers.
- goal: optional true semantic oracle per incore, beyond deterministic sim-vs-run consistency.

For now, keep semantic hook as scaffold (`--emit-semantic-hook`) and treat full semantic auto-generation as follow-up work.

---

## 12) Minimal command checklist (A2/A3)

```bash
# 1) build raw .pto from qwen scope2 (pypto)
# 2) copy .pto to PTOAS/test/samples/Qwen3DecodeScope2A3/
# 3) lower with ptoas -> *-pto.cpp
# 4) generate npu_validation with --run-mode sim
# 5) for each incore dir: GOLDEN_MODE=sim ./run.sh
# 6) parse tick + status into csv/md
# 7) save commit hashes of PTOAS/PyPTO/PTO-ISA
```

This is the baseline reproducible workflow for cross-version incore performance regression.
