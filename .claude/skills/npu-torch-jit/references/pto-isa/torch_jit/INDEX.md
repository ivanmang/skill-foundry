# Port a PTO Kernel to torch_jit and Profile with msprof

How to take a PTO C++ kernel, expose it as a Python-callable function
via JIT compilation and ctypes, and profile it using CANN msprof tools.

**Reference demos** (in the PTO-ISA repo at `demos/torch_jit/`):

| Demo | Path | Complexity |
|------|------|------------|
| add | `demos/torch_jit/add/` | Simple — no workspace, single AIV kernel |
| gemm | `demos/torch_jit/gemm/` | Medium — no workspace, AIC kernel |
| flash_attention | `demos/torch_jit/flash_atten/` | Complex — workspace buffers, Cube+Vec cross-core |
| tpushpop_cv | `demos/torch_jit/tpushpop_cv/` | Medium — no workspace, Cube+Vec cross-core (TPipe) |

**Bundled resources** in this skill folder:

| File | Description |
|------|-------------|
| `scripts/jit_profile.py` | Profiling utility library — `profile_with_torch_npu()`, `profile_via_env_wrap()`, `parse_prof_dir()`, `query_kernel_time()`, `compute_utilization()`, `print_kernel_summary()`, `compare_kernels()`, `cleanup_prof_dir()` |

To use `jit_profile.py`, copy it into your project directory or add the skill folder to `sys.path`:

```python
import sys
sys.path.insert(0, "pto-isa/torch_jit/scripts")
from jit_profile import profile_with_torch_npu, parse_prof_dir
```

---

## 0. Environment Prerequisites

Before using torch_jit or msprof profiling, ensure the following are set up.

### CANN Toolkit

The Ascend CANN toolkit must be **installed and sourced** so that `bisheng`
(compiler), `msprof` (profiler), and headers are available:

```bash
# Source CANN environment (adjust path to your install)
source /path/to/Ascend/ascend-toolkit/set_env.sh

# Verify
bisheng --version       # CCE compiler for NPU
msprof --version        # Profiling tool
echo $ASCEND_TOOLKIT_HOME  # Should point to CANN install dir
```

Required environment variables (set by `set_env.sh` or manually):

| Variable | Purpose | Example |
|----------|---------|---------|
| `ASCEND_TOOLKIT_HOME` | CANN install root (headers, libs) | `/usr/local/Ascend/ascend-toolkit/latest` |
| `PATH` | Must include `bisheng` and `msprof` | `$ASCEND_TOOLKIT_HOME/bin` |
| `LD_LIBRARY_PATH` | CANN runtime libraries | `$ASCEND_TOOLKIT_HOME/lib64` |
| `PTO_LIB_PATH` | PTO-ISA include root | `/path/to/pto-isa` |

### Python Environment

A conda or venv environment with these packages:

| Package | Purpose | Required by |
|---------|---------|-------------|
| `torch` | Tensor creation, NPU device | All JIT scripts |
| `torch_npu` | NPU backend for PyTorch | All JIT scripts, `profile_with_torch_npu()` |
| `numpy` | Array utilities (optional) | `jit_profile.py` — enhance `compute_utilization()` |
| `pandas` | DataFrame analysis (optional) | `jit_profile.py` — richer query/print |
| `pyyaml` | YAML config parsing (optional) | Future extensions |

```bash
# Example conda setup
conda create -n pto_jit python=3.10
conda activate pto_jit
pip install torch==2.10.0 torch_npu==2.10.0 numpy pandas pyyaml
```

### Quick Sanity Check

```python
import torch
import torch_npu

print(f"PyTorch:      {torch.__version__}")
print(f"torch_npu:    {torch_npu.__version__}")
print(f"NPU available: {torch.npu.is_available()}")
print(f"NPU device:    {torch.npu.get_device_name(0)}")

# Verify bisheng is on PATH
import shutil
print(f"bisheng:      {shutil.which('bisheng')}")
print(f"msprof:       {shutil.which('msprof')}")
```

---

## 1. Architecture Overview

The torch_jit pattern has three layers:

```
┌─────────────────────────────────────────────────────────────┐
│  Python caller (*_compile_and_run.py / *_benchmark.py)      │
│    - Creates tensors, calls kernel function, checks results  │
└─────────────────────┬───────────────────────────────────────┘
                      │
┌─────────────────────▼───────────────────────────────────────┐
│  jit_util_<name>.py  (JIT compile + load + wrap)             │
│    compile_<name>()  → bisheng → <name>_jit.so               │
│    load_<name>_lib() → ctypes.CDLL → lib.call_kernel         │
│    jit_compile_<name>() → compose compile+load → callable     │
└─────────────────────┬───────────────────────────────────────┘
                      │ ctypes FFI
┌─────────────────────▼───────────────────────────────────────┐
│  <name>_kernel.cpp  (C++ host launcher + PTO kernel)         │
│    extern "C" void call_kernel(stream, params..., ptrs...)   │
│    → kernel<<<blockDim, nullptr, stream>>>(args...)           │
│    → PTO intrinsics: TLOAD, TMATMUL, TADD, TSTORE, ...      │
└───────────────────────────────────────────────────────────────┘
```

### End-to-end call flow (flash_attention example)

```python
# Python
flash(q, k, v)
  → _alloc_workspace(s0, s1, head)   # allocate NPU buffers
  → lib.call_kernel(stream, head, s0, s1, is_causal, q.data_ptr(), ...)
    → ctypes FFI call
      → C++ call_kernel()
        → runTFA<<<s0/128, nullptr, stream>>>(...)
          → PTO intrinsics on NPU
```

---

## 2. Step-by-Step Porting Guide

### Step 1: Analyze the PTO Kernel

Before writing any Python, understand the kernel's interface:

| Question | Where to find it | Why it matters |
|----------|------------------|----------------|
| What are the inputs/outputs? | `__global__ AICORE` kernel signature | Drives Python tensor creation and ctypes argtypes |
| What workspace buffers are needed? | Global memory allocations in kernel | Drives `_alloc_workspace()` in jit_util |
| What are compile-time constants? | `constexpr` variables in kernel | Must mirror in Python (e.g., `_CUBE_S0 = 128`) |
| What is the blockDim? | `<<<blockDim, ...>>>` launch syntax | Simple kernels: fixed (20–24). Complex: computed (s0/CUBE_S0) |
| What NPU arch is targeted? | Platform guards `__DAV_C220_VEC__` etc. | Drives `--npu-arch=` compiler flag |
| Does it need FFTS? | `rtGetC2cCtrlAddr(&ffts, &fftsLen)` | FFTS address must be obtained in `call_kernel` |

### Step 2: Write the C++ `call_kernel` Bridge

Every torch_jit kernel must export a C-linkage host launcher function.
The signature pattern differs by complexity:

#### Simple kernel (add/gemm style)

```cpp
// add_custom.cpp
extern "C" void call_kernel(
    uint32_t blockDim,   // number of AIV cores to launch
    void *stream,        // NPU compute stream (from torch.npu)
    uint8_t *x,          // input tensor data pointer
    uint8_t *y,          // input tensor data pointer
    uint8_t *z,          // output tensor data pointer
    int N                // total element count
) {
    add_custom<<<blockDim, nullptr, stream>>>(x, y, z, N);
}
```

#### Complex kernel (flash_attention style)

```cpp
// fa_kernel.cpp
extern "C" void call_kernel(
    void *stream,        // NPU stream
    int headSize,        // runtime parameters
    int s0, int s1,
    bool is_causal,
    uint8_t *q,          // inputs (device pointers)
    uint8_t *k,
    uint8_t *v,
    uint8_t *o_out,      // output
    // --- workspace / intermediates ---
    float *qk_tile_fifo,
    uint16_t *p_tile_fifo,
    float *exp_max_ififo,
    float *pv_tile_fifo,
    float *global_sum_out,
    float *exp_max_out,
    float *o_parts_out
) {
    // Fixed tuning knobs (compile-time)
    constexpr int CUBE_S0 = 128;
    constexpr int CV_FIFO_SIZE = 8;
    // ...

    // FFTS (only for cross-core kernels)
    uint64_t ffts{0};
    uint32_t fftsLen{0};
    rtGetC2cCtrlAddr(&ffts, &fftsLen);

    // Dispatch to template-instantiated kernel
    runTFA<...><<<s0 / CUBE_S0, nullptr, stream>>>(
        (__gm__ uint64_t *)ffts, q, k, v, ...);
}
```

**Key rules for `call_kernel`:**

1. Use `extern "C"` linkage — no C++ name mangling
2. Use raw pointer types (`uint8_t *`, `float *`, `half *`) for data
3. Pass NPU stream as `void *` — maps to `ctypes.c_void_p` in Python
4. Compute blockDim inside `call_kernel` for complex kernels
5. Use `reinterpret_cast<__gm__ uint8_t *>(0)` for unused optional buffers (like profile_buf)

### Step 3: Create `jit_util_<name>.py`

This file has three functions that compose into the full JIT pipeline:

```python
# jit_util_<name>.py — Three-phase JIT pipeline

import ctypes, os, subprocess
import torch, torch_npu

# ── Constants ─────────────────────────────────────────────
PTO_LIB_PATH = os.environ.get("PTO_LIB_PATH", "../../../")
ASCEND_TOOLKIT_HOME = os.environ["ASCEND_TOOLKIT_HOME"]

# ── Helper ────────────────────────────────────────────────
def torch_to_ctypes(t: torch.Tensor) -> ctypes.c_void_p:
    return ctypes.c_void_p(t.data_ptr())

def _npu_arch_flag() -> str:
    dev_name = torch_npu.npu.get_device_properties().name
    if dev_name.startswith("Ascend910B"):
        return os.environ.get("NPU_ARCH", "dav-2201").strip()
    elif dev_name.startswith("Ascend950"):
        return os.environ.get("NPU_ARCH", "dav-3510").strip()
    else:
        raise RuntimeError("Non-supported SoC: " + dev_name)

# ── Phase 1: Compile ──────────────────────────────────────
def compile_<name>(kernel_cpp: str, verbose: bool = False,
                    timeout: int = 300) -> str:
    """Compile <name>_kernel.cpp into <name>_jit.so via bisheng."""
    lib_path = os.path.join(os.path.dirname(kernel_cpp),
                            "<name>_jit.so")
    flags = [
        "-fPIC", "-shared", "-xcce",
        f"--npu-arch={_npu_arch_flag()}",   # manual mode
        # OR: "--cce-aicore-arch=dav-c220-vec",  # auto mode
        #     "--cce-enable-pto-passes",          # auto mode required
        "-O2", "-std=c++17",
        f"-I{PTO_LIB_PATH}/include",
        # Add kernel-specific includes as needed:
        # f"-I{PTO_LIB_PATH}/kernels/manual/a2a3/flash_atten",
        f"-I{ASCEND_TOOLKIT_HOME}/include",
        f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc/runtime",
        f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc",
        f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc/profiling",
    ]
    cmd = ["bisheng", *flags, kernel_cpp, "-o", lib_path]
    subprocess.run(cmd, check=True, timeout=timeout)
    return lib_path

# ── Phase 2: Load ─────────────────────────────────────────
def load_<name>_lib(lib_path: str, check_type: bool = True):
    """Load <name>_jit.so, set up argtypes, return callable."""
    lib = ctypes.CDLL(os.path.abspath(lib_path))
    if check_type:
        lib.call_kernel.argtypes = [
            # --- MUST match C++ extern "C" call_kernel signature ---
            ctypes.c_void_p,  # stream
            ctypes.c_int,     # headSize
            # ... add all parameters ...
        ]
        lib.call_kernel.restype = None

    default_stream = torch.npu.current_stream()._as_parameter_

    def kernel_fn(q, k, v, stream_ptr=default_stream):
        # For simple kernels: just call directly
        # For complex kernels: allocate workspace first
        lib.call_kernel(stream_ptr, ...)
        return output

    return kernel_fn

# ── Phase 3: Compose ─────────────────────────────────────
def jit_compile_<name>(verbose: bool = False,
                        clean_up: bool = True,
                        kernel_cpp: str = "<name>_kernel.cpp"):
    """One-stop: compile → load → return callable."""
    lib_path = compile_<name>(kernel_cpp, verbose=verbose)
    func = load_<name>_lib(lib_path)
    if clean_up:
        try: os.remove(lib_path)
        except OSError: pass
    return func
```

### Step 4: Create `*_compile_and_run.py`

```python
import torch, torch_npu
from jit_util_<name> import jit_compile_<name>

def test_<name>():
    device = "npu:0"
    torch.npu.set_device(device)
    dtype = torch.float16

    # Create inputs
    x = torch.randn((...), dtype=dtype).npu()

    # Compile kernel ONCE
    kernel_fn = jit_compile_<name>(verbose=False)

    # Warmup + benchmark
    for _ in range(WARMUP): kernel_fn(x)
    torch.npu.synchronize()
    start = torch.npu.Event(enable_timing=True)
    end = torch.npu.Event(enable_timing=True)
    start.record()
    for _ in range(NUM_ITERS): kernel_fn(x)
    end.record()
    torch.npu.synchronize()
    ms = start.elapsed_time(end) / NUM_ITERS

    # Correctness
    out = kernel_fn(x)
    ref = reference_implementation(x)
    torch.testing.assert_close(out, ref, rtol=1e-3, atol=1e-3)
    print(f"PASSED — {ms:.3f} ms/iter")

if __name__ == "__main__":
    test_<name>()
```

### Step 5: Handle Workspace Allocation

#### Simple kernels (add/gemm) — No workspace

No workspace needed. Input and output tensors are passed directly:
```python
lib.call_kernel(block_dim, stream_ptr,
                torch_to_ctypes(x), torch_to_ctypes(y),
                torch_to_ctypes(z), N)
```

#### Complex kernels (flash_attention) — Workspace with shape caching

```python
_ws: dict = {}

def _alloc_workspace(s0: int, s1: int, head: int, device):
    shape = (s0, s1, head, str(device))
    if _ws.get("_shape") == shape:
        return  # reuse cached buffers
    _ws.clear()
    _ws["_shape"] = shape

    num_blocks = s0 // _CUBE_S0
    slots = num_blocks * _CV_FIFO_SIZE

    _ws["o_out"]          = torch.empty((s0, head),          device=device, dtype=torch.float32)
    _ws["qk_tile_fifo"]   = torch.empty((slots, CS, TS),     device=device, dtype=torch.float32)
    _ws["p_tile_fifo"]    = torch.empty((slots, CS, TS),     device=device, dtype=torch.float16)
    _ws["exp_max_ififo"]  = torch.empty((slots, CS),         device=device, dtype=torch.float32)
    # ... allocate all workspace buffers ...
```

**Critical**: Compile-time constants in C++ must be mirrored in Python:
```python
# From fa_kernel.cpp constexpr values
_CUBE_S0   = 128   # CUBE_S0 in C++
_TILE_S1   = 256   # TILE_S1 in C++
_CV_FIFO_SIZE = 8  # CV_FIFO_SIZE in C++
```

### Step 6: Test and Validate

| Check | How |
|-------|-----|
| Correctness | `torch.testing.assert_close(output, reference, rtol=1e-3, atol=1e-3)` |
| Performance | `torch.npu.Event(enable_timing=True)` with warmup iterations |
| Profiling | `msprof` or `msprof op` (see Section 5 below) |

---

## 3. Simple Kernel Template (add-style)

### C++ kernel — `add_custom.cpp`

```cpp
#include <pto/pto-inst.hpp>
using namespace pto;

constexpr uint32_t BLOCK_DIM = 20;               // number of AIV cores

template <typename T, unsigned tileRows, unsigned tileCols>
AICORE void runTAdd(__gm__ T *z, __gm__ T *x, __gm__ T *y,
                     uint32_t totalLength)
{
    // ... PTO tile operations: TLOAD, TADD, TSTORE ...
}

__global__ AICORE void add_custom(__gm__ void *x, __gm__ void *y,
                                   __gm__ void *z, uint32_t totalLength)
{
    runTAdd<half, 20, 2048>((__gm__ half *)z, (__gm__ half *)x,
                            (__gm__ half *)y, totalLength);
}

extern "C" void call_kernel(uint32_t blockDim, void *stream,
                             uint8_t *x, uint8_t *y, uint8_t *z, int N)
{
    add_custom<<<blockDim, nullptr, stream>>>(x, y, z, N);
}
```

### Python — `jit_util_add.py`

```python
import ctypes, os, subprocess, torch

BLOCK_DIM = 20  # must match C++

def compile_cpp(kernel_cpp, verbose=False, timeout=120):
    lib_path = os.path.join(os.path.dirname(kernel_cpp), "add_jit.so")
    PTO_LIB_PATH = os.environ["PTO_LIB_PATH"]
    flags = ["-fPIC", "-shared", "-xcce", "--npu-arch=dav-2201",
             "-O2", "-std=c++17", f"-I{PTO_LIB_PATH}/include"]
    subprocess.run(["bisheng", *flags, kernel_cpp, "-o", lib_path],
                   check=True, timeout=timeout)
    return lib_path

def torch_to_ctypes(t): return ctypes.c_void_p(t.data_ptr())

def load_lib(lib_path, check_type=True):
    lib = ctypes.CDLL(os.path.abspath(lib_path))
    if check_type:
        lib.call_kernel.argtypes = [
            ctypes.c_uint32,  # blockDim
            ctypes.c_void_p,  # stream
            ctypes.c_void_p,  # x
            ctypes.c_void_p,  # y
            ctypes.c_void_p,  # z
            ctypes.c_int,     # N
        ]
        lib.call_kernel.restype = None
    stream_ptr = torch.npu.current_stream()._as_parameter_
    def add_func(x, y, z, block_dim=BLOCK_DIM, stream_ptr=stream_ptr):
        lib.call_kernel(block_dim, stream_ptr,
                        torch_to_ctypes(x), torch_to_ctypes(y),
                        torch_to_ctypes(z), x.numel())
    return add_func

def jit_compile(src_path, clean_up=True):
    lib_path = compile_cpp(src_path)
    func = load_lib(lib_path)
    if clean_up: os.remove(lib_path)
    return func
```

---

## 4. Complex Kernel Template (flash_attention-style)

### Key differences from simple pattern

| Aspect | Simple | Complex |
|--------|--------|---------|
| blockDim | Fixed (20–24) | Computed at runtime (s0 / CUBE_S0) |
| Workspace | None | Multiple NPU buffers, shape-cached |
| FFTS | Not needed | `rtGetC2cCtrlAddr()` required |
| Cross-core | Single AIC or AIV | Cube+Vec pipeline with `TSync_Custom` |
| Profile support | Not needed | `profile_buf` parameter (optional) |

### C++ `call_kernel` — workspace parameters

```cpp
extern "C" void call_kernel(
    void *stream,
    int headSize, int s0, int s1, bool is_causal,  // runtime params
    uint8_t *q, uint8_t *k, uint8_t *v,            // inputs
    uint8_t *o_out,                                  // output
    // --- workspace / intermediates (allocated by Python) ---
    float *qk_tile_fifo,
    uint16_t *p_tile_fifo,
    float *exp_max_ififo,
    float *pv_tile_fifo,
    float *global_sum_out,
    float *exp_max_out,
    float *o_parts_out
) {
    constexpr int CUBE_S0 = 128;
    constexpr int CV_FIFO_SIZE = 8;
    // ...
    uint64_t ffts{0}; uint32_t fftsLen{0};
    rtGetC2cCtrlAddr(&ffts, &fftsLen);

    // Dispatch based on is_causal template parameter
    if (is_causal)
        LAUNCH_TFA(s0, s1, true);
    else
        LAUNCH_TFA(s0, s1, false);
}
```

### Python workspace allocation with caching

```python
_ws: dict = {}

def _alloc_workspace(s0, s1, head, device):
    shape = (s0, s1, head, str(device))
    if _ws.get("_shape") == shape:
        return  # reuse cached buffers for same shape
    _ws.clear()
    _ws["_shape"] = shape
    num_blocks = s0 // _CUBE_S0
    slots = num_blocks * _CV_FIFO_SIZE

    _ws["o_out"]          = torch.empty((s0, head),          device=device, dtype=torch.float32)
    _ws["qk_tile_fifo"]   = torch.empty((slots, _CUBE_S0, _TILE_S1),
                                         device=device, dtype=torch.float32)
    _ws["p_tile_fifo"]    = torch.empty((slots, _CUBE_S0, _TILE_S1),
                                         device=device, dtype=torch.float16)
    # ... allocate remaining buffers ...
```

### Python `call_kernel` invocation

```python
def flash(q, k, v, stream_ptr=default_stream, is_causal=False):
    _alloc_workspace(q.shape[0], k.shape[0], q.shape[1], q.device)
    lib.call_kernel(
        stream_ptr,
        q.shape[1],       # headSize
        q.shape[0],       # s0
        k.shape[0],       # s1
        is_causal,        # is_causal
        torch_to_ctypes(q),
        torch_to_ctypes(k),
        torch_to_ctypes(v),
        torch_to_ctypes(_ws["o_out"]),
        torch_to_ctypes(_ws["qk_tile_fifo"]),
        torch_to_ctypes(_ws["p_tile_fifo"]),
        torch_to_ctypes(_ws["exp_max_ififo"]),
        torch_to_ctypes(_ws["pv_tile_fifo"]),
        torch_to_ctypes(_ws["global_sum_out"]),
        torch_to_ctypes(_ws["exp_max_out"]),
        torch_to_ctypes(_ws["o_parts_out"]),
    )
    return _ws["o_out"]
```

---

## 5. Profiling with torch_npu.profiler

### 5.1 Profiling approaches: msprof vs torch_npu.profiler

There are two ways to profile JIT kernels:

| Approach | Works? | How |
|----------|--------|-----|
| `msprof --application="python3 script.py"` | **Yes** | `--application` takes the command as a single string |
| `msprof -- python3 script.py` | **No** | Fails: "aclInit/GEInitialize not invoked" |
| `msprof --application-only --start/--stop` | **No** | Returns exit code 255 |
| `msprof op` | **Limited** | Requires dedicated binary, not Python scripts |
| `torch_npu.profiler` | **Yes** | In-process, integrates with torch_npu |

**Key insight**: `msprof --application="python3 script.py"` works because
msprof properly initializes the ACL/GE context before launching the app.
The `-- python3 script.py` syntax (separate args after `--`) does NOT
establish the required context for ctypes-loaded kernels.

**Recommended approach**: Use `profile_via_env_wrap()` for whole-script
profiling with full msprof analysis, or `profile_with_torch_npu()` for
in-process profiling with programmatic control.

### 5.2 Recommended: torch_npu.profiler (via jit_profile.py)

The profiling utility `jit_profile.py` is bundled in this skill folder.
Copy it to your project or add it to `sys.path`:

```python
import sys
sys.path.insert(0, "pto-isa/torch_jit/scripts")

from jit_profile import (
    profile_with_torch_npu,       # Profile a function in-process
    profile_via_env_wrap,         # Profile a whole script with msprof
    parse_prof_dir,               # Parse PROF_* directory
    query_kernel_time,            # Filter op_summary by kernel name
    compute_utilization,          # Compute AICore/AIV/cube metrics
    list_kernels,                 # List all kernels from op_statistic
    print_kernel_summary,         # Pretty-print kernel summary
    compare_kernels,              # Compare multiple kernels
    cleanup_prof_dir,             # Remove profiling artifacts
)

# Profile with torch_npu.profiler (recommended)
prof_dir = profile_with_torch_npu(
    lambda: flash(q, k, v),
    output_dir="./my_prof_data",
    warmup=3,
    repeat=10,
    aic_metrics="PipeUtilization",    # or "ArithmeticUtilization", "Memory", etc.
)

# Parse and analyze
result = parse_prof_dir(prof_dir)
print(result.op_statistic)

# Query specific kernel time
kernel_data = query_kernel_time(result, "runTFA")
print(kernel_data[["Op Name", "Task Duration(us)", "aicore_time(us)"]])

# Compute utilization for a kernel
util = compute_utilization(result, "runTFA")
print(f"AICore time: {util['aicore_time_us']:.1f} us")
print(f"Cube utilization: {util['cube_utilization_pct']:.1f}%")

# List all kernels
all_kernels = list_kernels(result)

# Cleanup
cleanup_prof_dir(prof_dir)
```

### 5.3 msprof application-level profiling (via jit_profile.py)

For whole-script profiling that captures everything (including warm-up),
use `profile_via_env_wrap()` from `jit_profile.py` (bundled in this skill folder):

```python
import sys
sys.path.insert(0, "pto-isa/torch_jit/scripts")

from jit_profile import profile_via_env_wrap, parse_prof_dir, print_kernel_summary

# Profile an entire script (e.g., a benchmark or correctness test)
prof_dir = profile_via_env_wrap(
    script_cmd="python3 tpushpop_cv_compile_and_run.py",
    output_dir="./prof_data",
)

# Parse and analyze
result = parse_prof_dir(prof_dir)
print_kernel_summary(result, kernel_pattern="PushPop")

# Or run directly with msprof CLI:
# msprof --output=./prof_data --application="python3 script.py"
```

**Important**: The `--application` flag takes the entire command as a
single string argument. Do NOT use `msprof -- python3 script.py` — that
syntax fails with ctypes-loaded JIT kernels.

### 5.4 Fallback: torch.npu.Event timing

For simple benchmarking (no kernel-level breakdown), use NPU events:

```python
start = torch.npu.Event(enable_timing=True)
end = torch.npu.Event(enable_timing=True)
start.record()
for _ in range(NUM_ITERS):
    kernel(inputs...)
end.record()
torch.npu.synchronize()
ms_per_iter = start.elapsed_time(end) / NUM_ITERS
```

### 5.4 PROF Output Structure

```
PROF_000001_YYYYMMDDHHMMSS_<random>/
├── device_0/
│   ├── data/                    # Raw profiling binary data
│   ├── sqlite/                  # SQLite databases
│   │   ├── ai_core_op_summary.db
│   │   ├── ascend_task.db
│   │   ├── op_counter.db
│   │   └── step_trace.db
│   └── info.json.0
├── host/
│   ├── data/                    # Host-side binary data
│   └── sqlite/
│       ├── runtime.db
│       └── api_event.db
└── mindstudio_profiler_output/  # Human-readable CSVs
    ├── op_summary_*.csv        # Per-op-detail timing + utilization
    ├── op_statistic_*.csv      # Aggregated per-op-type stats
    ├── task_time_*.csv          # Task scheduler summary
    ├── api_statistic_*.csv      # AscendCL API timing
    └── README.txt               # Column descriptions
```

### 5.5 Key CSV Files and Columns

#### `op_summary.csv` — Per-op detail

| Column | Meaning |
|--------|---------|
| `Op Name` | Mangled kernel name (e.g., `_Z6runTFA...`) or built-in op name |
| `OP Type` | Op type (e.g., `MatMulV3`, `Cast`) |
| `Task Type` | `AI_CORE`, `AI_VECTOR_CORE`, or `MIX_AIC` (Cube+Vec) |
| `Task Duration(us)` | Wall-clock task duration in microseconds |
| `Block Num` | Number of task blocks (= number of cores used) |
| `aicore_time(us)` | AI Core execution time |
| `aiv_time(us)` | AI Vector execution time |
| `aic_total_cycles` | Total AI Core cycles |
| `aiv_total_cycles` | Total AI Vector cycles |
| `aic_mac_time(us)` | Cube MAC (multiply-accumulate) time |
| `aic_mac_ratio` | Fraction of AI Core time spent in MAC |
| `cube_utilization(%)` | Cube MAC utilization |

#### `op_statistic.csv` — Aggregated per-op-type

| Column | Meaning |
|--------|---------|
| `OP Type` | Kernel mangled name (PTO kernels) or built-in op name |
| `Core Type` | `MIX_AIC`, `AI_CORE`, `AI_VECTOR_CORE` |
| `Count` | Number of invocations |
| `Total Time(us)` | Cumulative time |
| `Avg Time(us)` | Average time per invocation |
| `Ratio(%)` | Percentage of total profiled time |

### 5.6 Interpreting flash_attention profiling results

From the flash_attention benchmark profiling data:

```
# op_statistic.csv — PTO kernel vs built-in ops
OP Type                                    | Count | Total Time(us) | Avg Time(us) | Ratio(%)
_Z6runTFA...                               | 61    | 1696           | 27.8         | 37.4%
FusedInferAttentionScore                   | 61    | 1111           | 18.2         | 24.5%
```

Key observations:
- The PTO `runTFA` kernel appears with its mangled C++ name
- `MIX_AIC` Task Type indicates Cube+Vec cross-core execution
- `cube_utilization(%)` shows MAC efficiency for the kernel
- Comparison with `FusedInferAttentionScore` shows the PTO kernel's speedup

### 5.7 torch_npu.profiler output location

`torch_npu.profiler` writes raw profiling data to:

```
./export_only_prof_dir/<hostname>_<pid>_<timestamp>_ascend_pt/PROF_*/
```

To get processed CSV files (op_summary, op_statistic), run `msprof --export`
on the output directory:

```bash
msprof --export --output=./export_only_prof_dir
```

This creates `mindstudio_profiler_output/*.csv` files that `parse_prof_dir()`
can read. If you already have a `PROF_*/` directory with `mindstudio_profiler_output/`
(from a prior msprof collection on an ACL binary), you can parse it directly
without re-running profiling.

---

## 6. Compile Flags Reference

### Manual Mode (default — full control over pipeline)

```python
flags = [
    "-fPIC", "-shared", "-xcce",
    f"--npu-arch={_npu_arch_flag()}",   # dav-2201 (910B) or dav-3510 (950)
    "-O2",
    "-std=c++17",
    "-Wno-ignored-attributes",
    f"-I{PTO_LIB_PATH}/include",
    # Manual kernel headers (if using shared macros)
    f"-I{PTO_LIB_PATH}/kernels/manual/a2a3/flash_atten",
    # CANN toolkit headers
    f"-I{ASCEND_TOOLKIT_HOME}/include",
    f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc/runtime",
    f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc",
    f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc/profiling",
]
```

### Auto Mode (compiler manages pipeline)

```python
flags = [
    "-fPIC", "-shared", "-xcce",
    "--cce-aicore-arch=dav-c220-vec",    # auto mode arch
    "-O2",                                # REQUIRED for auto mode
    "--cce-enable-pto-passes",            # REQUIRED: enables auto PTO optimization
    "-std=c++17",
    f"-I{PTO_LIB_PATH}/include",
    f"-I{ASCEND_TOOLKIT_HOME}/include",
    f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc/runtime",
    f"-I{ASCEND_TOOLKIT_HOME}/pkg_inc",
]
```

| Flag | Manual Mode | Auto Mode | Notes |
|------|:-----------:|:---------:|-------|
| `-xcce` | Yes | Yes | Cross-compile for Ascend NPU |
| `--npu-arch=` | Yes | No | `dav-2201` for 910B, `dav-3510` for 950 |
| `--cce-aicore-arch=` | No | Yes | `dav-c220-vec` for vector auto-parallelism |
| `--cce-enable-pto-passes` | No | Yes | Enables compiler-managed PTO scheduling |
| `-O2` | Recommended | Required | Must use `-O2` or higher with auto mode |
| `-I.../kernels/manual/` | If needed | No | Only needed for manual-mode kernel headers |
| `-I.../pkg_inc/profiling` | If profiling | No | Needed for `get_sys_cnt()` profiling |

### NPU Arch Detection

```python
def _npu_arch_flag() -> str:
    dev_name = torch_npu.npu.get_device_properties().name
    if dev_name.startswith("Ascend910B"):
        return os.environ.get("NPU_ARCH", "dav-2201").strip()
    elif dev_name.startswith("Ascend950"):
        return os.environ.get("NPU_ARCH", "dav-3510").strip()
    else:
        raise RuntimeError("Non-supported SoC: " + dev_name)
```

---

## 7. Validation Checklist

Before considering a port complete, verify each item:

- [ ] **C-linkage**: `extern "C" void call_kernel(...)` — no name mangling
- [ ] **Argtypes match**: Python `ctypes` argtypes exactly match C++ parameter types
- [ ] **Workspace dtypes**: Python tensor dtypes match C++ pointer types (`float*` → `torch.float32`, `uint16_t*` → `torch.float16` for PTO half)
- [ ] **Workspace shapes**: Python shapes match C++ expected dimensions (mirror all `constexpr` values)
- [ ] **Compile-time constants**: All `constexpr` values in C++ have corresponding Python constants
- [ ] **NPU arch flag**: `--npu-arch=` matches target device (910B=`dav-2201`, 950=`dav-3510`)
- [ ] **Stream pointer**: Use `torch.npu.current_stream()._as_parameter_` for default stream
- [ ] **Device placement**: All tensors on `.npu()` device before passing to kernel
- [ ] **Correctness**: `torch.testing.assert_close(output, reference, rtol=1e-3, atol=1e-3)`
- [ ] **Benchmark**: Warmup + `torch.npu.Event(enable_timing=True)` for accurate timing
- [ ] **Profile**: Use `jit_profile.py` (bundled in skill folder) — `profile_via_env_wrap()` for msprof or `profile_with_torch_npu()` for in-process

---

## 8. Lessons Learned from Real Ports

### Port: tpushpop_cv (Cube+Vec cross-core, A5/950)

**Source**: `tests/npu/a5/src/st/testcase/tpushpop_cv/`
**Ported to**: `demos/torch_jit/tpushpop_cv/`

Key learnings from porting a Cube+Vec cross-core kernel with TPipe/TPUSH/TPOP:

#### Template-based tiling dispatch

When a kernel has multiple tiling configurations (template parameters varying
by shape, dtype, or split axis), use a `tiling_key` integer parameter in
`call_kernel` and dispatch with `switch`:

```cpp
extern "C" void call_kernel(void *stream, int32_t tiling_key,
                            uint8_t *out, uint8_t *srcA, uint8_t *srcB, uint8_t *bias)
{
    switch (tiling_key) {
    case 1: LaunchTPushPopMatmulAdd<1>(out, srcA, srcB, bias, stream); break;
    case 2: LaunchTPushPopMatmulAdd<2>(out, srcA, srcB, bias, stream); break;
    // ...
    }
}
```

This avoids needing to expose C++ template parameters to Python.

#### Python tiling parameter dictionary

Mirror the tiling keys in Python with a lookup dictionary:

```python
TILING_PARAMS = {
    1: {"M": 16, "K": 32, "N": 32, "in_dtype": torch.float16,
        "out_dtype": torch.float32, "split_axis": "TILE_UP_DOWN"},
    # ...
}
```

This makes it easy to create correctly-shaped tensors for each key.

#### Medium-complexity kernel (no workspace, but cross-core)

Between simple (add/gemm) and complex (flash_attention), there's a medium
complexity category: cross-core kernels that DON'T need workspace buffers
allocated on the Python side. The `tpushpop_cv` kernel uses `TPipe`/`TPUSH`/
`TPOP`/`TFREE` for Cube→Vec communication but manages the FIFO internally.
Only inputs and outputs are passed through `call_kernel`.

#### NPU arch auto-detection handles A5/950

The `_npu_arch_flag()` helper correctly detects:
- `Ascend910B` → `dav-2201`
- `Ascend950` → `dav-3510`

No manual arch flag needed — the kernel compiled and ran correctly on 950
with `dav-3510`.

#### Explicit template instantiations required

When the kernel uses template functions with `if constexpr` dispatching,
all template instantiations must be explicitly instantiated at the end of
the `.cpp` file so they're emitted in the shared library:

```cpp
template void LaunchTPushPopMatmulAdd<1>(uint8_t*, uint8_t*, uint8_t*, uint8_t*, void*);
// through <8>
```

#### msprof application-level profiling

**Key finding**: `msprof --application="python3 script.py"` DOES work with
ctypes-loaded JIT kernels, but `msprof -- python3 script.py` (separate args)
does NOT. The `--application` flag passes the command as a single string
which allows msprof to properly initialize the ACL/GE context.

The `msprof --application-only --start/--stop` approach still does NOT work
(exit code 255).

**Recommended profiling approaches for JIT kernels:**

1. **`msprof --application=`** (whole-script profiling, full msprof analysis):
   ```bash
   msprof --output=./prof_data --application="python3 my_script.py"
   ```
   Or use the `jit_profile.profile_via_env_wrap()` helper (bundled in this
   skill folder).

2. **`torch_npu.profiler`** (in-process, fine-grained control):
   ```python
   # jit_profile.py is bundled in this skill folder
   from jit_profile import profile_with_torch_npu, parse_prof_dir

   prof_dir = profile_with_torch_npu(
       lambda: flash(q, k, v),
       output_dir="./prof_data",
       warmup=3, repeat=10,
   )
   result = parse_prof_dir(prof_dir)
   ```

3. **`torch.npu.Event` timing** (always available, sufficient for benchmarking):
   ```python
   start = torch.npu.Event(enable_timing=True)
   end = torch.npu.Event(enable_timing=True)
   start.record()
   kernel(...)
   end.record()
   torch.npu.synchronize()
   ms = start.elapsed_time(end)
   ```

3. **Parse existing PROF data** (if collected separately via ACL-based binary):
    ```python
    # jit_profile.py is bundled in this skill folder
    from jit_profile import parse_prof_dir, compute_utilization
   result = parse_prof_dir("PROF_000001_...")
   ```

3. **`msprof op`** for single-kernel profiling (requires knowing the mangled
   kernel name, which can be found from a prior profiling collection).

---

## 9. Quick-Start Demos

Run after setting up the environment (see §0 — Environment Prerequisites):

```bash
# Flash attention (cross-core Cube+Vec, workspace, 910B/950)
cd demos/torch_jit/flash_atten
python fa_compile_and_run.py       # correctness + simple benchmark
python fa_benchmark.py             # multi-shape sweep → CSV
python fa_profile_demo.py --parse-only  # parse existing profiling data

# tpushpop_cv (Cube+Vec cross-core TPipe/TPUSH, A5/950, 8 tiling keys)
cd demos/torch_jit/tpushpop_cv
python tpushpop_cv_compile_and_run.py  # correctness + benchmark for all 8 keys

# Add (simple element-wise, no workspace)
cd demos/torch_jit/add
python add_compile_and_run.py           # correctness test

# GEMM (matrix multiply, no workspace)
cd demos/torch_jit/gemm
python gemm_compile_and_run.py          # correctness + benchmark
```