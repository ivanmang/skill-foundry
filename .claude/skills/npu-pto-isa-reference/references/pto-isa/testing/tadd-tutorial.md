# Tutorial: Implementing a TADD ST from Scratch

A step-by-step guide to creating a new ST (System Test) for the TADD instruction on A2A3/A5 simulator.

## Overview

By the end of this tutorial, you will have:
- A working TADD test case
- Understanding of the ST file structure
- Knowledge of how to run on NPU simulator

## Prerequisites

```bash
# Set up CANN environment
source /usr/local/Ascend/cann/set_env.sh

# Clone pto-isa (if not already)
cd ~
git clone https://gitcode.com/cann/pto-isa.git
cd pto-isa
```

---

## Step 1: Create Test Directory

```bash
cd ~/pto-isa/tests/npu/a2a3/src/st/testcase
mkdir -p tadd_tutorial
cd tadd_tutorial
```

---

## Step 2: Create CMakeLists.txt

The test uses helper functions defined in the parent `testcase/CMakeLists.txt`. Your CMakeLists.txt is simple:

```cmake
# CMakeLists.txt
# Use the pto_vec_st helper function (defined in parent CMakeLists.txt)
pto_vec_st(tadd_tutorial)
```

This single line handles:
- Kernel compilation with correct AICore flags
- Test executable linking with GTest, ACL runtime, etc.
- Include paths for PTO headers and test utilities

---

## Step 3: Register Test in Parent CMakeLists.txt

**⚠️ CRITICAL STEP!** You must add your test to the `ALL_TESTCASES` list.

Edit `~/pto-isa/tests/npu/a2a3/src/st/testcase/CMakeLists.txt`:

```bash
# Find the ALL_TESTCASES list (near end of file) and add tadd_tutorial:
vi ../CMakeLists.txt
```

Add `tadd_tutorial` to the list:
```cmake
set(ALL_TESTCASES
tmatmul
trowsum
...
txors
tadd_tutorial   # <-- ADD THIS LINE
)
```

Without this step, cmake will fail with:
```
CMake Error: not found TEST_CASE: tadd_tutorial
```

---

## Step 4: Create the Kernel (tadd_tutorial_kernel.cpp)

This runs on the NPU AICore.

```cpp
// tadd_tutorial_kernel.cpp
#include <pto/pto-inst.hpp>
#include <pto/common/constants.hpp>
#include "acl/acl.h"

using namespace pto;

template <typename T, int kTRows_, int kTCols_, int vRows, int vCols>
__global__ AICORE void runTAddTutorial(__gm__ T __out__ *out, __gm__ T __in__ *src0, __gm__ T __in__ *src1) {
    // Define tensor shapes and strides
    using DynShapeDim5 = Shape<1, 1, 1, vRows, vCols>;
    using DynStridDim5 = Stride<1, 1, 1, kTCols_, 1>;
    using GlobalData = GlobalTensor<T, DynShapeDim5, DynStridDim5>;
    using TileData = Tile<TileType::Vec, T, kTRows_, kTCols_, BLayout::RowMajor, -1, -1>;
    
    // Create tiles with dynamic valid dimensions
    TileData src0Tile(vRows, vCols);
    TileData src1Tile(vRows, vCols);
    TileData dstTile(vRows, vCols);
    
    // Assign UB memory offsets (each tile needs separate memory region)
    TASSIGN(src0Tile, 0x0);
    TASSIGN(src1Tile, 0x10000);
    TASSIGN(dstTile, 0x20000);
    
    // Create global tensor handles
    GlobalData src0Global(src0);
    GlobalData src1Global(src1);
    GlobalData dstGlobal(out);

    // Events for pipeline synchronization (CRITICAL!)
    // Without events, operations may execute out of order
    Event<Op::TLOAD, Op::TADD> event0;
    Event<Op::TADD, Op::TSTORE_VEC> event1;

    // Load -> Add -> Store with proper event chaining
    TLOAD(src0Tile, src0Global);
    event0 = TLOAD(src1Tile, src1Global);
    event1 = TADD(dstTile, src0Tile, src1Tile, event0);
    TSTORE(dstGlobal, dstTile, event1);
    out = dstGlobal.data();
}

// Launch wrapper - called from host test
template <typename T, int kTRows_, int kTCols_, int vRows, int vCols>
void LaunchTAddTutorial(T *out, T *src0, T *src1, void *stream) {
    runTAddTutorial<T, kTRows_, kTCols_, vRows, vCols><<<1, nullptr, stream>>>(out, src0, src1);
}

// Explicit template instantiations
template void LaunchTAddTutorial<float, 64, 64, 64, 64>(float *, float *, float *, void *);
```

**Key Points:**
- Use `<pto/pto-inst.hpp>` (not `pto/pto.h`)
- Use `Event<>` for pipeline synchronization between TLOAD/TADD/TSTORE
- `TASSIGN` sets UB memory offsets, not initial values
- Use `__global__ AICORE` for kernel functions

---

## Step 5: Create the Test Harness (main.cpp)

This runs on the host and validates results.

```cpp
// main.cpp
#include "test_common.h"
#include "acl/acl.h"
#include <gtest/gtest.h>

using namespace std;
using namespace PtoTestCommon;

class TADDTutorialTest : public testing::Test {
protected:
    void SetUp() override {}
    void TearDown() override {}
};

std::string GetGoldenDir() {
    const testing::TestInfo *testInfo = testing::UnitTest::GetInstance()->current_test_info();
    const std::string caseName = testInfo->name();
    std::string suiteName = testInfo->test_suite_name();
    std::string fullPath = "../" + suiteName + "." + caseName;
    return fullPath;
}

// Declare the kernel launch function (defined in kernel file)
template <typename T, int kTRows_, int kTCols_, int vRows, int vCols>
void LaunchTAddTutorial(T *out, T *src0, T *src1, void *stream);

template<typename T, int kTRows_, int kTCols_, int vRows, int vCols>
void test_tadd_tutorial() {
    size_t fileSize = kTRows_ * kTCols_ * sizeof(T);

    // Initialize ACL runtime
    aclInit(nullptr);
    aclrtSetDevice(0);
    aclrtStream stream;
    aclrtCreateStream(&stream);

    // Allocate host and device memory
    T *dstHost, *src0Host, *src1Host;
    T *dstDevice, *src0Device, *src1Device;

    aclrtMallocHost((void **)(&dstHost), fileSize);
    aclrtMallocHost((void **)(&src0Host), fileSize);
    aclrtMallocHost((void **)(&src1Host), fileSize);

    aclrtMalloc((void **)&dstDevice, fileSize, ACL_MEM_MALLOC_HUGE_FIRST);
    aclrtMalloc((void **)&src0Device, fileSize, ACL_MEM_MALLOC_HUGE_FIRST);
    aclrtMalloc((void **)&src1Device, fileSize, ACL_MEM_MALLOC_HUGE_FIRST);

    // Load input data from golden files
    ReadFile(GetGoldenDir() + "/input1.bin", fileSize, src0Host, fileSize);
    ReadFile(GetGoldenDir() + "/input2.bin", fileSize, src1Host, fileSize);

    // Copy to device
    aclrtMemcpy(src0Device, fileSize, src0Host, fileSize, ACL_MEMCPY_HOST_TO_DEVICE);
    aclrtMemcpy(src1Device, fileSize, src1Host, fileSize, ACL_MEMCPY_HOST_TO_DEVICE);

    // Launch kernel
    LaunchTAddTutorial<T, kTRows_, kTCols_, vRows, vCols>(dstDevice, src0Device, src1Device, stream);
    aclrtSynchronizeStream(stream);

    // Copy result back to host
    aclrtMemcpy(dstHost, fileSize, dstDevice, fileSize, ACL_MEMCPY_DEVICE_TO_HOST);

    // Load golden output and compare
    T *golden = new T[kTRows_ * kTCols_];
    ReadFile(GetGoldenDir() + "/golden.bin", fileSize, golden, fileSize);

    float maxDiff = 0;
    for (int i = 0; i < kTRows_ * kTCols_; i++) {
        float diff = std::abs((float)dstHost[i] - (float)golden[i]);
        maxDiff = std::max(maxDiff, diff);
    }
    std::cout << "max diff: " << maxDiff << std::endl;
    EXPECT_LE(maxDiff, 1e-5f);

    // Cleanup
    delete[] golden;
    aclrtFreeHost(dstHost);
    aclrtFreeHost(src0Host);
    aclrtFreeHost(src1Host);
    aclrtFree(dstDevice);
    aclrtFree(src0Device);
    aclrtFree(src1Device);
    aclrtDestroyStream(stream);
    aclrtResetDevice(0);
    aclFinalize();
}

TEST_F(TADDTutorialTest, case_float_64x64_64x64) {
    test_tadd_tutorial<float, 64, 64, 64, 64>();
}

int main(int argc, char** argv) {
    ::testing::InitGoogleTest(&argc, argv);
    return RUN_ALL_TESTS();
}
```

**Key Points:**
- Use `#include "test_common.h"` (not `pto/common/test_utils.h`)
- Test reads golden data from `../TestSuite.case_name/` directory (relative to `build/bin/`)
- Golden file is named `golden.bin` (not `output.bin`)
- Uses `PtoTestCommon::ReadFile()` helper from test_common.h

---

## Step 6: Create gen_data.py (CRITICAL!)

**⚠️ This file is required!** It generates golden input/output data for each test case.

**Important:** `run_st.py` copies this file to `build/` and runs it from there. The script should create directories **in the current working directory** (which will be `build/`).

```python
#!/usr/bin/python3
# coding=utf-8
# gen_data.py - Generate golden data for TADD tutorial test cases.

import os
import numpy as np

np.random.seed(42)  # Fixed seed for reproducibility


def gen_golden_data(case_name, dtype, rows, cols, valid_rows, valid_cols):
    """Generate input and golden output data for a test case."""
    # Generate random input arrays
    input1 = np.random.randint(1, 10, size=[rows, cols]).astype(dtype)
    input2 = np.random.randint(1, 10, size=[rows, cols]).astype(dtype)
    
    # Compute golden output: element-wise addition
    golden = input1 + input2
    
    # Apply valid region constraints (zero out invalid region)
    for h in range(rows):
        for w in range(cols):
            if h >= valid_rows or w >= valid_cols:
                golden[h][w] = 0
    
    # Save to binary files
    input1.tofile("input1.bin")
    input2.tofile("input2.bin")
    golden.tofile("golden.bin")


class TAddParams:
    def __init__(self, dtype, tile_row, tile_col, valid_row, valid_col):
        self.dtype = dtype
        self.tile_row = tile_row
        self.tile_col = tile_col
        self.valid_row = valid_row
        self.valid_col = valid_col


def generate_case_name(param):
    dtype_str = {
        np.float32: "float",
        np.float16: "half",
        np.int32: "int32",
        np.int16: "int16",
    }[param.dtype]
    return f"TADDTutorialTest.case_{dtype_str}_{param.tile_row}x{param.tile_col}_{param.valid_row}x{param.valid_col}"


if __name__ == "__main__":
    # Define test cases (must match TEST_F names in main.cpp!)
    case_params_list = [
        TAddParams(np.float32, 64, 64, 64, 64),
        # Add more cases here as needed
    ]
    
    for param in case_params_list:
        case_name = generate_case_name(param)
        
        # Create directory in current working directory (build/)
        if not os.path.exists(case_name):
            os.makedirs(case_name)
        
        # Change to case directory, generate data, return
        original_dir = os.getcwd()
        os.chdir(case_name)
        gen_golden_data(
            case_name,
            param.dtype,
            param.tile_row,
            param.tile_col,
            param.valid_row,
            param.valid_col
        )
        os.chdir(original_dir)
        
        print(f"Generated: {case_name}")
```

Make it executable:
```bash
chmod +x gen_data.py
```

**Key Points:**
- Creates directories **in current working directory** (not using `"..", "..", "build"`)
- `run_st.py` copies gen_data.py to `build/` and runs it from there
- Case name format must match TEST_F names exactly: `TADDTutorialTest.case_float_64x64_64x64`
- Output files: `input1.bin`, `input2.bin`, `golden.bin`

---

## Step 7: Run on NPU Simulator

Use the `run_st.py` script - it handles everything automatically:
- Cleans and rebuilds the test
- Copies and runs gen_data.py in build/ directory
- Executes the test on the simulator

```bash
cd ~/pto-isa

# Run on A3 simulator
python3 tests/script/run_st.py -r sim -v a3 -t tadd_tutorial

# Or run on A5 simulator
python3 tests/script/run_st.py -r sim -v a5 -t tadd_tutorial

# Run specific test case only
python3 tests/script/run_st.py -r sim -v a3 -t tadd_tutorial -g "*.case_float_64x64_64x64"
```

**Note:** You do NOT need to manually run cmake or gen_data.py - `run_st.py` handles this.

Expected output:
```
[==========] Running 1 test from 1 test suite.
[----------] 1 test from TADDTutorialTest
[ RUN      ] TADDTutorialTest.case_float_64x64_64x64
max diff: 0
[       OK ] TADDTutorialTest.case_float_64x64_64x64
[==========] 1 test from 1 test suite ran.
[  PASSED  ] 1 test.
```

---

## Step 8: Understanding the Data Flow

```
┌─────────────────────────────────────────────────────────────────┐
│                        HOST (main.cpp)                          │
│  1. Load input data from golden files (input1.bin, input2.bin)  │
│  2. Copy data to device (GM)                                    │
│  3. Launch NPU kernel                                           │
│  4. Copy result back, compare with golden (golden.bin)          │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     NPU KERNEL (AICore)                         │
│                                                                  │
│   Global Memory          UB (Unified Buffer)         Global Mem │
│  ┌─────────────┐        ┌─────────────────┐        ┌──────────┐ │
│  │   src0      │─TLOAD─▶│   src0Tile      │        │          │ │
│  │   src1      │─TLOAD─▶│   src1Tile      │        │          │ │
│  │             │        │       │         │        │          │ │
│  │             │        │     TADD        │        │          │ │
│  │             │        │   dstTile=A+B   │─TSTORE▶│   out    │ │
│  └─────────────┘        └─────────────────┘        └──────────┘ │
│                                                                  │
│  Pipeline: TLOAD ──event0──▶ TADD ──event1──▶ TSTORE            │
└─────────────────────────────────────────────────────────────────┘
```

### File Path Structure

Understanding how `run_st.py` sets up paths:

```
tests/npu/a2a3/src/st/           # run_st.py runs from here
├── build/                        # Created by run_st.py
│   ├── gen_data.py              # Copied from testcase/tadd_tutorial/
│   ├── TADDTutorialTest.case_float_64x64_64x64/  # Created by gen_data.py
│   │   ├── input1.bin
│   │   ├── input2.bin
│   │   └── golden.bin
│   └── bin/
│       └── tadd_tutorial        # Test binary runs from here
│                                # Looks for "../TADDTutorialTest.case_*/
└── testcase/
    └── tadd_tutorial/
        ├── CMakeLists.txt
        ├── tadd_tutorial_kernel.cpp
        ├── main.cpp
        └── gen_data.py          # Source (copied to build/)
```

---

## Common Issues & Solutions

| Issue | Cause | Solution |
|-------|-------|----------|
| `not found TEST_CASE` | Not in ALL_TESTCASES | Add to `testcase/CMakeLists.txt` |
| `pto/pto.h not found` | Wrong include | Use `<pto/pto-inst.hpp>` |
| `test_utils.h not found` | Wrong include | Use `"test_common.h"` |
| `Failed to get file` | Wrong gen_data.py path | Create dirs in cwd, not `../../build` |
| `max diff ≠ 0` | Missing Events | Add Event synchronization |
| Garbage output | Pipeline sync | Chain Events between TLOAD/TADD/TSTORE |
| Case not found | Name mismatch | Ensure TEST_F name matches gen_data.py case_name |

---

## Quick Reference: File Structure

```
testcase/
├── CMakeLists.txt          # Parent - contains ALL_TESTCASES list
└── tadd_tutorial/
    ├── CMakeLists.txt      # Just: pto_vec_st(tadd_tutorial)
    ├── tadd_tutorial_kernel.cpp   # NPU kernel code
    ├── main.cpp            # Host test harness
    └── gen_data.py         # Golden data generator
```

---

## Adding More Test Cases

### 1. Add kernel instantiation
```cpp
// In tadd_tutorial_kernel.cpp
template void LaunchTAddTutorial<float, 16, 64, 16, 64>(float *, float *, float *, void *);
```

### 2. Add test case
```cpp
// In main.cpp
TEST_F(TADDTutorialTest, case_float_16x64_16x64) {
    test_tadd_tutorial<float, 16, 64, 16, 64>();
}
```

### 3. Add to gen_data.py
```python
case_params_list = [
    TAddParams(np.float32, 64, 64, 64, 64),
    TAddParams(np.float32, 16, 64, 16, 64),  # NEW!
]
```

### 4. Re-run test
```bash
python3 tests/script/run_st.py -r sim -v a3 -t tadd_tutorial
```

---

## Next Steps

Once comfortable with TADD:
- Try other instructions: TMUL, TMATMUL, TFILLPAD
- Add TASSIGN for memory aliasing
- Test with different data types (bf16, int8)
- Add edge cases (unaligned columns, partial tiles)

→ See [Testing Skill](skill.md) for complete reference
→ See [TFILLPAD](../instructions/tfillpad.md) for padding examples
→ See [Memory Model](../architecture/memory-model.md) for tile placement
