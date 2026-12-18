# Cube Matmul 4-Buffer ST Reference

This directory contains the working ST (System Test) reference implementation for the 4-buffer K-split matmul kernel.

## Files

| File | Description |
|------|-------------|
| `cube_matmul_4buf_kernel.cpp` | Kernel implementation with 4-buffer B-tile rotation |
| `main.cpp` | GTest harness with data loading and golden comparison |
| `gen_data.py` | Python script to generate input/golden data |
| `CMakeLists.txt` | Build configuration for pto-isa CPU simulator |

## Test Case

**Test Name:** `CubeMatmul4BufTest.case_f16_32x1024_1024x256`

**Matrix Dimensions:**
- A: 64 tiles of (32, 16) float16 — stored contiguously
- B: 64 tiles of (16, 256) float16 — stored contiguously  
- C: (32, 256) float32

**Memory Layout (SPLIT_K pattern):**
```
A_tile[i] at offset: i * M * K = i * 32 * 16 = i * 512 elements
B_tile[i] at offset: i * K * N = i * 16 * 256 = i * 4096 elements
```

## Running the Test

### On pto-b10 server:

```bash
# 1. Copy files to pto-isa-ptoas-st testcase directory
cp -r ./* ~/pto-isa-ptoas-st/tests/cpu/st/testcase/cube_matmul_4buf/

# 2. Add to testcase list (if not already added)
# Edit ~/pto-isa-ptoas-st/tests/cpu/st/testcase/CMakeLists.txt
# Add "cube_matmul_4buf" after "tmatmul" in ALL_TESTCASES list

# 3. Generate test data
cd ~/pto-isa-ptoas-st/tests/cpu/st/testcase/cube_matmul_4buf
python3 gen_data.py

# 4. Build and run
cd ~/pto-isa-ptoas-st
python3 tests/run_cpu.py --testcase cube_matmul_4buf --clean --verbose
```

### Expected Output:

```
[  PASSED  ] CubeMatmul4BufTest.case_f16_32x1024_1024x256 (70 ms)
max diff: 1.14441e-05, diff threshold: 0.01
```

## Kernel Design

The kernel demonstrates K-loop tiled matmul with 4-buffer software pipelining:

1. **4-buffer B-tile rotation:** `buf_idx = i % 4`
2. **L1 buffers:** 4 separate B tile buffers at 8KB offsets
3. **L0 buffers:** Matching 4 B tiles in L0B
4. **Accumulation:** `TMATMUL` for first iteration, `TMATMUL_ACC` for rest

### Sync Pattern:
```cpp
// Load to L1
TLOAD(bMatTile[buf_idx], src1Global);
TLOAD(aMatTile, src0Global);

set_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID0);
wait_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID0);

// Move to L0
TMOV(aTile, aMatTile);
TMOV(bTile[buf_idx], bMatTile[buf_idx]);

set_flag(PIPE_MTE1, PIPE_M, EVENT_ID0);
wait_flag(PIPE_MTE1, PIPE_M, EVENT_ID0);

// Matmul
TMATMUL[_ACC](cTile, aTile, bTile[buf_idx]);
```

## Event ID Analysis

With 4 buffers:
- **IDs needed:** 4 buffers × 2 IDs/buffer = 8 IDs per pipeline pair
- **IDs available:** 8 per directed pair
- **Result:** Exactly fits, no fallback to `pipe_barrier`

This is the baseline case. A 5-buffer variant would overflow (5×2=10 > 8).

## Related Files

- `../cube_matmul_4buf_baseline.pto` — Original PTO IR
- `../dumps/4buf_output.cpp` — PTOAS-generated CCE C++ (auto-sync version)
- `../dumps/4buf_sync_debug.log` — InsertSync pass debug output
