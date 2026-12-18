# AscendC ST Testing on PTO-ISA

How to run AscendC (TPipe/TQue pattern) system tests alongside PTO tile tests on A2/A3 architecture.

## Overview

The PTO-ISA repo includes both:
- **PTO tests** (`tadd`, `tfillpad`, etc.): Use `Tile + TLOAD/TADD/TSTORE + Event` pattern
- **AscendC tests** (`tadd_asc`): Use `TPipe + TQue + CopyIn/Compute/CopyOut` pattern

Both can run on the same simulator and produce instruction logs for comparison.

## Prerequisites

```bash
# SSH to pto-b10
ssh -p 8022 happybot@pto-b10.ddns.net

# Source CANN environment (REQUIRED before all builds)
source /usr/local/Ascend/cann/set_env.sh

# Set simulator library path (REQUIRED before running tests)
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/usr/local/Ascend/cann/tools/simulator/Ascend910B3/lib
```

## Directory Structure

```
~/pto-isa/tests/npu/a2a3/src/st/
├── testcase/
│   ├── tadd/               # PTO tadd test
│   │   ├── tadd_kernel.cpp
│   │   ├── main.cpp
│   │   └── CMakeLists.txt
│   ├── tadd_asc/           # AscendC tadd test (TPipe/TQue)
│   │   ├── tadd_asc_kernel.cpp
│   │   ├── main.cpp
│   │   └── CMakeLists.txt
│   └── CMakeLists.txt      # Defines pto_vec_st() function
└── CMakeLists.txt          # Top-level cmake
```

## Build & Run Workflow

### Step 1: Configure

```bash
cd ~/pto-isa/tests/npu/a2a3/src/st
rm -rf build && mkdir build && cd build

# Configure with cmake
cmake .. \
  -DCMAKE_BUILD_TYPE=Release \
  -DRUN_MODE=sim \
  -DSOC_VERSION=Ascend910B3 \
  -DTEST_CASE=tadd        # Change to tadd_asc for AscendC version
```

**Critical CMake Variables:**
| Variable | Values | Description |
|----------|--------|-------------|
| `RUN_MODE` | `sim` / `npu` | `sim` uses `runtime_camodel`, `npu` uses `runtime` |
| `SOC_VERSION` | `Ascend910B3` | Required for simulator lib path |
| `TEST_CASE` | `tadd`, `tadd_asc`, etc. | Which test to build |

### Step 2: Build

```bash
make -j8
```

### Step 3: Run

```bash
# Set library path
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/usr/local/Ascend/cann/tools/simulator/Ascend910B3/lib

# Run specific test case
./bin/tadd --gtest_filter=TADDTest.case_half_16x256_16x256
# or
./bin/tadd_asc --gtest_filter=TADDASCTest.case_half_16x256_16x256
```

## Comparing PTO vs AscendC

After running tests, check the instruction logs in the build directory:

```bash
# Count SCALAR instructions (overhead metric)
grep -c SCALAR core0.veccore0.instr_log.dump
```

### Benchmark Results (half 16×256 tile)

| Kernel | SCALAR Count | Total Ticks |
|--------|--------------|-------------|
| PTO tadd | **62** | 2799 |
| AscendC tadd_asc | 366 | 3974 |

PTO is ~6× fewer SCALAR instructions because it encapsulates:
1. Pipeline + sync management (TPipe/TQue → Event)
2. UB buffer allocation (AllocTensor → TASSIGN)
3. Shape/stride bookkeeping (DataCopy len → GlobalTensor)

### Top SCALAR Opcodes Comparison

**PTO tadd (62 total):**
```
MOV_XD_IMM  14
MOVK        12
MOV_XD_SPR   6
LD_XD_XN_IMM 5
AND          5
```

**AscendC tadd_asc (366 total):**
```
LD_XD_XN_IMM 74
ST_XD_XN_IMM 42
MOV_XD_IMM  29
STI_XN_IMM  25
SUB_IMM     24
```

AscendC has heavy load/store overhead from queue management.

## Code Patterns

### PTO Pattern (tadd_kernel.cpp)

```cpp
template <typename T, int kTRows_, int kTCols_, int vRows, int vCols>
__global__ AICORE void runTAdd(__gm__ T __out__ *out, __gm__ T __in__ *src0, __gm__ T __in__ *src1)
{
    using TileData = Tile<TileType::Vec, T, kTRows_, kTCols_, BLayout::RowMajor, -1, -1>;
    TileData src0Tile(vRows, vCols);
    TileData src1Tile(vRows, vCols);
    TileData dstTile(vRows, vCols);
    
    TASSIGN(src0Tile, 0x0);
    TASSIGN(src1Tile, 0x10000);
    TASSIGN(dstTile, 0x20000);

    Event<Op::TLOAD, Op::TADD> event0;
    Event<Op::TADD, Op::TSTORE_VEC> event1;

    TLOAD(src0Tile, src0Global);
    event0 = TLOAD(src1Tile, src1Global);
    event1 = TADD(dstTile, src0Tile, src1Tile, event0);
    TSTORE(dstGlobal, dstTile, event1);
}
```

### AscendC Pattern (tadd_asc_kernel.cpp)

```cpp
template <typename T, int kTRows_, int kTCols_, int vRows, int vCols>
class KernelTAdd {
public:
    __aicore__ inline void Init(__gm__ T *src0, __gm__ T *src1, __gm__ T *dst)
    {
        src0Global.SetGlobalBuffer(src0);
        src1Global.SetGlobalBuffer(src1);
        dstGlobal.SetGlobalBuffer(dst);
        
        int dataSize = vRows * kTCols_;
        pipe.InitBuffer(inQueue0, 1, dataSize * sizeof(T));
        pipe.InitBuffer(inQueue1, 1, dataSize * sizeof(T));
        pipe.InitBuffer(outQueue, 1, dataSize * sizeof(T));
    }

    __aicore__ inline void Process() {
        CopyIn();
        Compute();
        CopyOut();
    }

private:
    __aicore__ inline void CopyIn() {
        AscendC::LocalTensor<T> src0Local = inQueue0.AllocTensor<T>();
        AscendC::LocalTensor<T> src1Local = inQueue1.AllocTensor<T>();
        AscendC::DataCopy(src0Local, src0Global, totalRows * stride);
        AscendC::DataCopy(src1Local, src1Global, totalRows * stride);
        inQueue0.EnQue(src0Local);
        inQueue1.EnQue(src1Local);
    }
    
    __aicore__ inline void Compute() {
        auto src0Local = inQueue0.DeQue<T>();
        auto src1Local = inQueue1.DeQue<T>();
        auto dstLocal = outQueue.AllocTensor<T>();
        AscendC::Add(dstLocal, src0Local, src1Local, totalRows * stride);
        outQueue.EnQue(dstLocal);
        inQueue0.FreeTensor(src0Local);
        inQueue1.FreeTensor(src1Local);
    }
    
    __aicore__ inline void CopyOut() {
        auto dstLocal = outQueue.DeQue<T>();
        AscendC::DataCopy(dstGlobal, dstLocal, totalRows * stride);
        outQueue.FreeTensor(dstLocal);
    }

private:
    AscendC::TPipe pipe;
    AscendC::TQue<AscendC::TPosition::VECIN, 1> inQueue0, inQueue1;
    AscendC::TQue<AscendC::TPosition::VECOUT, 1> outQueue;
    AscendC::GlobalTensor<T> src0Global, src1Global, dstGlobal;
};
```

## What PTO Encapsulates

| Stage | AscendC (explicit) | PTO (implicit) |
|-------|-------------------|----------------|
| **CopyIn** | `AllocTensor` + `DataCopy` + `EnQue` | `TLOAD` |
| **Compute** | `DeQue` + `Add` + `EnQue` + `FreeTensor` | `TADD` |
| **CopyOut** | `DeQue` + `DataCopy` + `FreeTensor` | `TSTORE` |
| **Sync** | TPipe internal scheduling | `Event<Op::A, Op::B>` |
| **Buffer** | `InitBuffer` + queue allocation | `TASSIGN` |

## Troubleshooting

### Library not found
```
./bin/tadd: error while loading shared libraries: libnpu_drv_camodel.so
```
**Fix:** Export `LD_LIBRARY_PATH`:
```bash
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/usr/local/Ascend/cann/tools/simulator/Ascend910B3/lib
```

### Linker errors (rtDevBinaryRegister)
```
ld.lld: error: undefined reference: rtDevBinaryRegister
```
**Fix:** Add `-DRUN_MODE=sim -DSOC_VERSION=Ascend910B3` to cmake

### "Failed to get file" errors
```
[ERROR] Failed to get file. Path = ../TADDTest.xxx/input1.bin
```
**Safe to ignore** — test generates data in-memory. Check result:
```
max diff: 0  ← Test passed!
```

## Quick Reference

```bash
# Full workflow for PTO tadd
cd ~/pto-isa && source /usr/local/Ascend/cann/set_env.sh
cd tests/npu/a2a3/src/st && rm -rf build && mkdir build && cd build
cmake .. -DRUN_MODE=sim -DSOC_VERSION=Ascend910B3 -DTEST_CASE=tadd && make -j8
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/usr/local/Ascend/cann/tools/simulator/Ascend910B3/lib
./bin/tadd --gtest_filter=TADDTest.case_half_16x256_16x256
grep -c SCALAR core0.veccore0.instr_log.dump  # → 62

# Full workflow for AscendC tadd_asc
cd ~/pto-isa && source /usr/local/Ascend/cann/set_env.sh
cd tests/npu/a2a3/src/st && rm -rf build && mkdir build && cd build
cmake .. -DRUN_MODE=sim -DSOC_VERSION=Ascend910B3 -DTEST_CASE=tadd_asc && make -j8
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/usr/local/Ascend/cann/tools/simulator/Ascend910B3/lib
./bin/tadd_asc --gtest_filter=TADDASCTest.case_half_16x256_16x256
grep -c SCALAR core0.veccore0.instr_log.dump  # → 366
```
