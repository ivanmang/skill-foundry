# VPTO CA Model Simulation Guide

This guide explains how to run CA (Cycle-Accurate) model simulation to verify VPTO test cases on pto-isa.

## Prerequisites

- Access to pto-b10 server (or similar Ascend development environment)
- CANN toolkit installed (e.g., `/usr/local/Ascend/cann`)
- PTOAS repository cloned and built
- pto-isa repository for headers

## Environment Setup

### 1. Source CANN Environment

```bash
# Source the CANN environment (adjust path as needed)
source /usr/local/Ascend/cann/set_env.sh

# Or for specific version:
source /usr/local/Ascend/cann-9.0.0-alpha.1/set_env.sh
```

### 2. Set Required Environment Variables

```bash
# Device mode: SIM for simulator, DEVICE for real hardware
export DEVICE=SIM

# Simulator library path (Ascend910 simulator)
export SIM_LIB_DIR=/usr/local/Ascend/cann/aarch64-linux/simulator/Ascend910_9599/lib/

# Working directory for test outputs (auto-created temp dir)
export WORK_SPACE=$(mktemp -d /tmp/vpto-test.XXXXXX)

# Include path for pto-isa headers
export CPLUS_INCLUDE_PATH=~/pto-isa/include:$CPLUS_INCLUDE_PATH

# Path to ptoas binary
export PTOAS_BIN=~/PTOAS-vpto/build/tools/ptoas/ptoas

# Test case name (e.g., abs, mul, exp, rowmax, etc.)
export CASE_NAME=abs
```

## Running a Single Test Case

### Quick Command

```bash
cd ~/PTOAS-vpto
export DEVICE=SIM
export SIM_LIB_DIR=/usr/local/Ascend/cann/aarch64-linux/simulator/Ascend910_9599/lib/
export WORK_SPACE=$(mktemp -d /tmp/vpto-test.XXXXXX)
export CPLUS_INCLUDE_PATH=~/pto-isa/include:$CPLUS_INCLUDE_PATH
export PTOAS_BIN=~/PTOAS-vpto/build/tools/ptoas/ptoas
export CASE_NAME=abs

bash test/vpto/scripts/run_host_vpto_validation.sh
```

### Test Script Workflow

The validation script (`run_host_vpto_validation.sh`) performs these steps:

1. **Step 1/6: Lower A5VM MLIR to LLVM IR**
   - Runs `ptoas` with `--pto-backend=a5vm --a5vm-emit-hivm-llvm`
   - Converts `.pto` kernel to LLVM IR

2. **Step 2/6: Compile stub**
   - Compiles `stub.cpp` with bisheng compiler

3. **Step 3/6: Compile launch**
   - Compiles `launch.cpp` (host-side kernel launcher)

4. **Step 4/6: Compile main**
   - Compiles `main.cpp` (test driver)

5. **Step 5/6: Link executable**
   - Links all objects into final test binary

6. **Step 6/6: Run simulator**
   - Executes the test on CA model simulator
   - Compares output against golden reference

## Test Case Structure

Each test case in `test/vpto/cases/<name>/` contains:

```
test/vpto/cases/abs/
├── kernel.pto      # PTO IR kernel definition
├── stub.cpp        # Device stub code
├── launch.cpp      # Host kernel launcher
├── main.cpp        # Test driver with input generation
├── golden.py       # Golden reference generator (Python)
└── compare.py      # Output comparison script
```

## Available Test Cases

```bash
ls ~/PTOAS-vpto/test/vpto/cases/
# abs, cmp, exp, max, mul, muls, rowmax, rowexpanddiv, rowexpandmul, rowsum, sub
```

## Running Multiple Test Cases

```bash
# Run all test cases
cd ~/PTOAS-vpto
for case in abs mul exp rowmax rowsum; do
    export CASE_NAME=$case
    export WORK_SPACE=$(mktemp -d /tmp/vpto-$case.XXXXXX)
    bash test/vpto/scripts/run_host_vpto_validation.sh
done
```

## Interpreting Results

### Success Output

```
[INFO] Model Start Time: 2026-03-27 14:04:49
[info] [0000000011] [block_start]           : AIV, task_id=0, core_id=0, block_id=0
[info] [0000002409] [block_end]             : AIV, task_id=0, core_id=0, block_id=0
[INFO] Total tick: 2412
[INFO] Model stopped successfully.
[INFO] compare passed
[2026-03-27 14:04:59] [abs] compare passed
[2026-03-27 14:04:59] All 1 VPTO case(s) passed
```

### Failure Output

```
[ERROR] Mismatch: golden_v2.bin vs v2.bin, max diff=0.997 at idx=873
[ERROR] compare failed
```

## Debugging Tips

### Check Generated Assembly

```bash
# View lowered LLVM IR
$PTOAS_BIN --pto-arch a5 --pto-backend=a5vm --a5vm-emit-hivm-llvm \
    test/vpto/cases/abs/kernel.pto -o /tmp/kernel.ll
cat /tmp/kernel.ll
```

### Use tmux for Long Runs

```bash
# Start a tmux session
tmux new -s vpto-test

# Run test inside tmux
# ... (run commands)

# Detach: Ctrl+B, D
# Reattach later:
tmux attach -t vpto-test
```

### Check Simulator Output

The simulator outputs to `$WORK_SPACE/<case>/`:
- `v1.bin` - Input data
- `v2.bin` - Output data
- `golden_v2.bin` - Expected output

## Common Issues

### Missing Headers

```
fatal error: pto/pto-inst.hpp: No such file or directory
```

**Fix:** Ensure `CPLUS_INCLUDE_PATH` includes pto-isa headers:
```bash
export CPLUS_INCLUDE_PATH=~/pto-isa/include:$CPLUS_INCLUDE_PATH
```

### Simulator Not Found

```
error while loading shared libraries: libcamodel.so
```

**Fix:** Check `SIM_LIB_DIR` points to correct simulator path:
```bash
ls $SIM_LIB_DIR/*.so
```

### PTOAS Parse Error

```
error: expected '>'
```

**Fix:** Rebuild ptoas to match current IR syntax:
```bash
cd ~/PTOAS-vpto/build && ninja ptoas
```

## Performance Notes

- CA model simulation takes ~9-10 seconds per test case
- Cycle counts (e.g., 2412 ticks) indicate kernel execution time
- Lower cycle counts = better performance

## References

- PTOAS Repository: `https://github.com/mouliangyu/PTOAS`
- CANN Documentation: `/usr/local/Ascend/cann/doc/`
- Simulator Config: `$SIM_LIB_DIR/1982_cloud_config.toml`
