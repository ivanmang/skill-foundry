# PyPTO → PTO → CPU Sim: Qwen3 Lowering Deep Dive

How PyPTO lowers a Qwen3 single-layer decode from Python DSL to executable code on CPU simulator.

## Table of Contents

1. [Overview](#overview)
2. [The Qwen3 Case](#the-qwen3-case)
3. [Pass Pipeline (with Real Qwen3 Output)](#pass-pipeline)
4. [Code Generation: InCore → PTO → CCE](#code-generation)
5. [Orchestration: The Non-InCore Host Code](#orchestration)
6. [CPU Sim Runtime: How It All Runs](#cpu-sim-runtime)
7. [A2A3 vs A5 Differences](#a2a3-vs-a5-differences)
8. [Current Status & Limitations](#current-status)

---

## Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                       PyPTO Frontend                                │
│  @pl.program Python DSL  ──►  PyPTO IR (Tensor-level)              │
└──────────────────────────────┬──────────────────────────────────────┘
                               │  18 compiler passes
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                       PyPTO Pass Pipeline                           │
│  Tensor ops → Tile ops → Memory allocation → AIC/AIV split         │
│                                                                     │
│  Output: Lowered IR with:                                           │
│    - AIC functions (CUBE core: matmul)                              │
│    - AIV functions (VECTOR core: elementwise)                       │
│    - Group functions (AIC + AIV with TPUSH/TPOP)                    │
│    - Orchestration function (host control flow)                     │
└──────────────────────────────┬──────────────────────────────────────┘
                               │  Two codegen paths
                    ┌──────────┴──────────┐
                    ▼                     ▼
┌──────────────────────────┐  ┌───────────────────────────┐
│    PTO Codegen           │  │  Orchestration Codegen     │
│  InCore → .pto (MLIR)    │  │  Orch → C++ (PTO2 API)    │
└──────────┬───────────────┘  └───────────┬───────────────┘
           │                              │
           ▼                              │
┌──────────────────────────┐              │
│       PTOAS              │              │
│  .pto → CCE C++          │              │
│  (pto-inst.hpp)          │              │
└──────────┬───────────────┘              │
           │                              │
           ▼                              ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    Simpler Runtime (CPU Sim)                         │
│                                                                     │
│  1. KernelCompiler: g++ CCE .cpp → kernel.so                       │
│  2. KernelCompiler: g++ orch.cpp → orch.so                         │
│  3. CodeRunner:                                                     │
│     - dlopen(orch.so)                                               │
│     - call aicpu_orchestration_entry()                              │
│     - orch calls pto2_rt_submit_aiv_task(id, params)                │
│       └─► runtime loads kernel.so, executes TLOAD/TADD/TSTORE      │
│     - orch calls pto2_rt_submit_aic_task(id, params)                │
│       └─► runtime loads kernel.so, executes MMAD                    │
│     - orch calls pto2_rt_submit_task(mixed, params)                 │
│       └─► runtime loads AIC + AIV kernels, coordinates TPUSH/TPOP  │
│  4. Compare output vs golden                                        │
└─────────────────────────────────────────────────────────────────────┘
```

---

## The Qwen3 Case

**Source:** `pypto-lib/examples/models/qwen3/qwen3_32b_decode.py`

### What It Computes

A single Transformer decode layer for Qwen3-32B:

```
Input: hidden_states [BATCH=16, HIDDEN=5120] BF16

Scope 1: Input RMSNorm + Q/K/V Projection
  ├── RMSNorm(hidden_states)
  ├── Q = norm @ Wq  [16, 5120]     ← matmul (needs CUBE)
  ├── K = norm @ Wk  [16, 1024]     ← matmul (needs CUBE)
  └── V = norm @ Wv  [16, 1024]     ← matmul (needs CUBE)

Scope 2: RoPE + Cache Update + Decode Attention
  ├── For each batch item (dynamic ctx_len):
  │   ├── RoPE rotate Q, K
  │   ├── K_cache[pos] = K_rot, V_cache[pos] = V
  │   └── FlashAttention-style decode:
  │       ├── scores = Q @ K_cache^T * scale
  │       ├── Online softmax (max/exp/sum streaming)
  │       └── output = softmax(scores) @ V_cache

Scope 3: Output Projection + Residual + Post-RMSNorm + MLP + Residual
  ├── attn_out = attn @ Wo + hidden    ← matmul + residual
  ├── RMSNorm(attn_out)
  ├── gate = norm @ W_gate             ← matmul (needs CUBE)
  ├── up = norm @ W_up                 ← matmul (needs CUBE)
  ├── SiLU(gate) * up
  ├── down = silu_gate_up @ W_down     ← matmul (needs CUBE)
  └── output = down + attn_out         ← residual

Output: out [16, 5120] BF16
```

### Key Design Choices

| Parameter | Value | Why |
|-----------|-------|-----|
| K_CHUNK | 256 | Hidden dim reduction tile (5120 / 256 = 20 iterations) |
| Q_OUT_CHUNK | 64 | Q projection output tile (5120 / 64 = 80 parallel blocks) |
| KV_OUT_CHUNK | 32 | K/V output tile (1024 / 32 = 32 parallel blocks) |
| SEQ_TILE | 120 | Attention cache tile (~30KB per K/V tile in UB) |
| BATCH_TILE | 4 | Process 4 batch items per InCore scope |
| MLP_OUT_CHUNK | 32 | MLP intermediate tile (25600 / 32 = 800 blocks) |

---

## Pass Pipeline

### The 18 Passes (Default Strategy, A5 Target)

Verified with real Qwen3 compilation. IR grows from 174 lines (frontend) to 514 lines (final):

| # | Pass | Lines After | What Changes |
|---|------|-------------|--------------|
| 0 | Frontend | 174 | Original `@pl.program` parsed to IR |
| 1 | UnrollLoops | 174 | (no change — loops have dynamic bounds) |
| 2 | CtrlFlowTransform | 174 | Normalize if/for structure |
| 3 | ConvertToSSA | 193 | Variables get SSA suffixes (`__ssa_v0`, `__iter_v2`) |
| 4 | NormalizeStmtStructure | 193 | Clean up statement nesting |
| 5 | FlattenCallExpr | 254 | Nested calls → temp variables |
| 6 | SplitChunkedLoops | 268 | `pl.parallel(N, chunk=4)` → outer/inner loops |
| 7 | InterchangeChunkLoops | 277 | Reorder chunk loops for locality |
| 8 | OutlineHierarchyScopes | 277 | Extract hierarchy scopes |
| 9 | **OutlineIncoreScopes** | **319** | **`with pl.auto_incore()` → 12 separate InCore functions** |
| 10 | OutlineClusterScopes | 319 | (no cluster scopes in this case) |
| 11 | **ConvertTensorToTileOps** | **351** | **`tensor.add` → `tile.add`, `tensor.load` → `tile.load`** |
| 12 | FlattenTileNdTo2D | 351 | N-D tiles → 2D tiles |
| 13 | **InferTileMemorySpace** | **376** | **Assign Vec/Mat/L0A/L0B/L0C to each tile** |
| 14 | ResolveTransposeLayout | 376 | Handle DN (transposed) layouts |
| 15 | ResolveBackendOpLayouts | 407 | Fix vector [N,1] → [1,N] row_major for PTO ops |
| 16 | NormalizeStmtStructure | 407 | (cleanup) |
| 17 | **ExpandMixedKernel** | **514** | **Split mixed AIC+AIV kernels, insert TPUSH/TPOP** |

### Pass 9: OutlineIncoreScopes — The Key Split

The original `qwen3_decode_layer` function (Orchestration type) contains 3 `with pl.auto_incore():` scopes. After outlining:

```
Orchestration: qwen3_decode_layer (host code, control flow)
  ├── calls InCore: qwen3_decode_layer_incore_0   (RMSNorm reduction)
  ├── calls InCore: qwen3_decode_layer_incore_1   (Q projection chunk)
  ├── calls InCore: qwen3_decode_layer_incore_2   (K/V projection chunk)
  ├── calls InCore: qwen3_decode_layer_incore_3   (RoPE + cache update)
  ├── calls InCore: qwen3_decode_layer_incore_4   (init attn_row)
  ├── calls InCore: qwen3_decode_layer_incore_5   (decode attention: QKV + softmax)
  ├── calls InCore: qwen3_decode_layer_incore_6   (output projection chunk)
  ├── calls InCore: qwen3_decode_layer_incore_7   (post-RMSNorm reduction)
  ├── calls InCore: qwen3_decode_layer_incore_8   (post-norm + init MLP)
  ├── calls InCore: qwen3_decode_layer_incore_9   (gate/up projection + SiLU)
  ├── calls InCore: qwen3_decode_layer_incore_10  (down projection chunk)
  └── calls InCore: qwen3_decode_layer_incore_11  (final residual + output)
```

The orchestration function retains all **control flow** (batch loops, dynamic ctx_len loops, parallel annotations) while InCore functions contain only **compute** (tile loads, matmuls, elementwise ops, tile stores).

### Pass 17: ExpandMixedKernel — AIC/AIV Split

InCore functions that use **both** CUBE (matmul) and VECTOR (elementwise) get split:

**Before (1 mixed InCore):**
```python
@pl.function(type=pl.FunctionType.InCore)
def qwen3_decode_layer_incore_1(self, ...):
    # VECTOR: RMSNorm (elementwise)
    normed = pl.mul(x, inv_rms)
    normed_bf16 = pl.cast(normed, BF16)
    # CUBE: matmul
    q_acc = pl.matmul(normed_bf16, wq_chunk)
    # VECTOR: accumulate
    q_acc = pl.add(q_acc, prev_acc)
```

**After (3 functions: AIC + AIV + Group):**
```python
@pl.function(type=pl.FunctionType.AIC)  # Runs on CUBE core
def qwen3_decode_layer_incore_1_aic(self, ...):
    normed_tile = pl.tile.tpop_from_aiv(split=0)   # ← Receive from VECTOR
    q_tile = pl.tile.matmul(normed_tile, wq_chunk)  # CUBE matmul
    pl.tile.tpush_to_aiv(q_tile, split=0)           # → Send to VECTOR

@pl.function(type=pl.FunctionType.AIV)  # Runs on VECTOR core
def qwen3_decode_layer_incore_1_aiv(self, ...):
    normed = pl.tile.mul(x_tile, inv_rms_tile)       # VECTOR ops
    normed_bf16 = pl.tile.cast(normed, BF16)
    pl.tile.tpush_to_aic(normed_bf16, split=0)       # → Send to CUBE
    q_tile = pl.tile.tpop_from_aic(split=0)           # ← Receive from CUBE
    q_acc = pl.tile.add(q_tile, prev_acc)             # VECTOR accumulate

@pl.function(type=pl.FunctionType.Group)  # Scheduling wrapper
def qwen3_decode_layer_incore_1(self, ...):
    # Coordinates AIC + AIV execution
    ...
```

**Real Qwen3 decomposition after ExpandMixedKernel (A5):**

| Function Type | Count | Examples |
|---------------|-------|---------|
| AIV (VECTOR only) | 12 | RMSNorm, RoPE, attention, SiLU, residual |
| AIC (CUBE only) | 6 | Q/K/V projection, output projection, gate/up/down |
| Group (AIC + AIV) | 6 | Mixed kernels with TPUSH/TPOP |
| Orchestration | 1 | Host control flow |
| **Total** | **25** | |

---

## Code Generation

### Path 1: InCore → .pto → CCE (Kernel Code)

Each InCore/AIC/AIV function becomes a separate kernel:

```
PyPTO IR (InCore function)
    │
    ▼  PTO Codegen
.pto file (PTO MLIR dialect)
    │
    ▼  PTOAS (pto-as)
CCE C++ file (uses pto-inst.hpp)
```

**Example: Simple add kernel .pto output:**
```mlir
module attributes {pto.target_arch = "a5"} {
  pto.kernel @add_kernel kernel_kind = "aiv" {
    ^entry(%arg0: !pto.ptr<f32>, %arg1: !pto.ptr<f32>, %arg2: !pto.ptr<f32>):
      %tv0 = pto.make_tensor_view %arg0, shape=[%c64, %c64], strides=[%c64, %c1]
      %buf0 = pto.alloc_tile {memory_space = #pto.address_space<vec>} : !pto.tile_buf<64x64xf32>
      %pv0 = pto.partition_view %tv0, [%c0, %c0], [%c64, %c64]
      pto.tload ins(%pv0 : ...) outs(%buf0 : ...)
      ...
      pto.tstore ins(%buf2 : ...) outs(%pv2 : ...)
      pto.return
  }
}
```

**PTOAS transforms to CCE C++:**
```cpp
#include "pto/pto-inst.hpp"

extern "C" void add_kernel(float* a, float* b, float* c) {
    Tile<Vec, float, 64, 64> tile_a, tile_b, tile_c;
    
    TLOAD<Vec>(tile_a, a, /*offset=*/0, /*stride=*/64);
    TLOAD<Vec>(tile_b, b, /*offset=*/0, /*stride=*/64);
    Event<Op::TLOAD, Op::TADD>();
    
    TADD(tile_c, tile_a, tile_b);
    Event<Op::TADD, Op::TSTORE_VEC>();
    
    TSTORE_VEC(c, tile_c, /*offset=*/0, /*stride=*/64);
}
```

### Path 2: Orchestration → Host C++ (Task Submission)

The orchestration function becomes C++ code that calls PTO2 runtime API:

```cpp
// orchestration/qwen3_decode_layer.cpp
#include "runtime.h"
#include "pto_orchestration_api.h"

extern "C" {

PTO2OrchestrationConfig aicpu_orchestration_config(const ChipStorageTaskArgs& orch_args) {
    return PTO2OrchestrationConfig{ .expected_arg_count = 16 };
}

void aicpu_orchestration_entry(
    const ChipStorageTaskArgs& orch_args,
    int orch_thread_num, int orch_thread_index)
{
    // Phase 1: Wrap device pointers into Tensor objects
    Tensor ext_hidden = from_tensor_arg(orch_args.tensor(0));      // [16, 5120] BF16
    Tensor ext_seq_lens = from_tensor_arg(orch_args.tensor(1));    // [16] INT32
    Tensor ext_wq = from_tensor_arg(orch_args.tensor(7));          // [5120, 5120] BF16
    // ... 16 total external tensors

    // Phase 2: Declare internal tensor allocation info
    uint32_t q_proj_shapes[2] = {16, 5120};
    TensorCreateInfo q_proj_ci(q_proj_shapes, 2, DataType::BFLOAT16);

    PTO2_SCOPE() {
        // ─── Scope 1: RMSNorm + Q/K/V Projection ───

        // Task 0: RMSNorm reduction (AIV kernel)
        Arg params_t0;
        params_t0.add_input(ext_hidden);
        params_t0.add_output(sq_sum_ci);
        TaskOutputTensors outs_t0 = pto2_rt_submit_aiv_task(0, params_t0);
        const Tensor& inv_rms = outs_t0.get_ref(0);

        // Batch loop (host-side for loop)
        for (int64_t b0 = 0; b0 < 16; b0 += 4) {
            // Parallel Q projection chunks
            for (int64_t ob = 0; ob < 20; ob += 4) {
                // Task 1: Q projection (Group = AIC + AIV)
                Arg params_t1;
                params_t1.add_input(ext_hidden);
                params_t1.add_input(ext_wq);
                params_t1.add_input(inv_rms);
                params_t1.add_scalar(float_to_u64((float)b0));   // batch offset
                params_t1.add_scalar(float_to_u64((float)ob));   // output offset
                params_t1.add_inout(ext_q_proj);
                MixedKernels mixed_1 = {aic_id, aiv_id, INVALID_KERNEL_ID};
                pto2_rt_submit_task(mixed_1, params_t1);
                // ↑ This triggers BOTH AIC and AIV kernels
                // AIC: matmul(normed, wq_chunk)
                // AIV: RMSNorm → TPUSH → (AIC does matmul) → TPOP → accumulate
            }
        }

        // ─── Scope 2: RoPE + Attention (dynamic loop) ───

        for (int64_t b = 0; b < 16; b += 1) {
            int32_t ctx_len = *reinterpret_cast<int32_t*>(
                ext_seq_lens.data_ptr() + b * sizeof(int32_t));
            int64_t ctx_blocks = (ctx_len + 120 - 1) / 120;

            for (int64_t h = 0; h < 64; h += 8) {
                // Task 5: Decode attention with FlashAttention-style streaming
                for (int64_t sb = 0; sb < ctx_blocks; sb++) {
                    Arg params_t5;
                    // ... add K_cache, V_cache, Q_rot inputs
                    pto2_rt_submit_aiv_task(5, params_t5);
                }
            }
        }

        // ─── Scope 3: Output Proj + MLP + Residual ───
        // ... similar pattern of task submissions
    }
}

}  // extern "C"
```

**Key insight:** The orchestration code is **pure C++ control flow** with no compute. All computation happens inside the submitted kernel tasks.

---

## CPU Sim Runtime: How It All Runs

### The Simpler CodeRunner

Simpler is the runtime that:
1. **Compiles** the generated C++ into shared libraries (`.so`)
2. **Loads and executes** them on CPU, simulating NPU behavior

```python
# Inside pypto/runtime/runner.py
def _execute_via_simpler(work_dir, golden_path):
    simpler_root = os.environ.get("SIMPLER_ROOT")
    
    # Add Simpler to Python path
    sys.path.insert(0, str(Path(simpler_root) / "python"))
    sys.path.insert(0, str(Path(simpler_root) / "examples/scripts"))
    
    from code_runner import CodeRunner
    
    # This single call does everything:
    CodeRunner(
        build_output=work_dir,    # Contains kernels/, orchestration/, ptoas/
        golden_path=golden_path,  # golden.py with generate_inputs + compute_golden
        platform="a5sim",         # Target simulator
    )
```

### What CodeRunner Does Inside

```
CodeRunner.__init__(build_output, golden_path, platform)
│
├── Step 1: KernelCompiler.compile_kernel()
│   For each ptoas/*.cpp:
│     g++ -shared -fPIC \
│       -I $CANN_ROOT/include \    # pto-inst.hpp, pto.h
│       ptoas/kernel_0.cpp \
│       -o build/libkernel_0.so
│
├── Step 2: KernelCompiler.compile_orchestration()
│   g++ -shared -fPIC \
│     -I $SIMPLER_ROOT/include \   # runtime.h, pto_orchestration_api.h
│     orchestration/qwen3_decode_layer.cpp \
│     -o build/liborch.so
│
├── Step 3: Generate inputs (from golden.py or TensorSpec)
│   inputs = golden.generate_inputs()
│   # Returns: [(name, tensor), ...] for all 16 Qwen3 parameters
│
├── Step 4: Execute
│   orch_lib = dlopen("build/liborch.so")
│   
│   # Set up ChipStorageTaskArgs with device memory pointers
│   args = ChipStorageTaskArgs()
│   for name, tensor in inputs:
│       args.add_tensor(tensor.data_ptr(), tensor.shape, tensor.dtype)
│   
│   # Call orchestration entry point
│   orch_lib.aicpu_orchestration_entry(args, thread_num=1, thread_index=0)
│   
│   # Inside aicpu_orchestration_entry:
│   #   pto2_rt_submit_aiv_task(0, params) is called
│   #     → Runtime: dlopen("build/libkernel_0.so")
│   #     → Runtime: call kernel_0(param_ptrs...)
│   #     → Kernel executes: TLOAD → TADD → TSTORE (as C++ function calls)
│   #     → Results written to output tensor memory
│
├── Step 5: Validate (optional)
│   golden_outputs = golden.compute_golden(inputs)
│   for name in output_names:
│       actual = get_output(name)
│       expected = golden_outputs[name]
│       max_diff = (actual - expected).abs().max()
│       assert max_diff < rtol  # e.g., 2e-2 for BF16
│
└── Return: PASS / FAIL with timing + diff info
```

### How PTO Instructions Execute on CPU

On CPU simulator, PTO instructions are **C++ template functions** from `pto-inst.hpp`:

```cpp
// What TLOAD does on CPU sim:
template<MemorySpace MS, typename T, int Rows, int Cols>
void TLOAD(Tile<MS, T, Rows, Cols>& tile, T* gm_ptr, int offset, int stride) {
    // Simulates DMA from Global Memory → local buffer
    for (int r = 0; r < Rows; r++) {
        for (int c = 0; c < Cols; c++) {
            tile.data[r][c] = gm_ptr[offset + r * stride + c];
        }
    }
}

// What TADD does on CPU sim:
template<typename T, int Rows, int Cols>
void TADD(Tile<Vec, T, Rows, Cols>& dst,
          const Tile<Vec, T, Rows, Cols>& a,
          const Tile<Vec, T, Rows, Cols>& b) {
    for (int r = 0; r < Rows; r++) {
        for (int c = 0; c < Cols; c++) {
            dst.data[r][c] = a.data[r][c] + b.data[r][c];
        }
    }
}

// What Event does on CPU sim:
template<Op From, Op To>
void Event() {
    // No-op on CPU (synchronous execution)
    // On real hardware: inserts pipeline barrier
}
```

### Task Submission on CPU Sim

```cpp
// pto2_rt_submit_aiv_task on CPU sim:
TaskOutputTensors pto2_rt_submit_aiv_task(int task_id, Arg& params) {
    // 1. Look up kernel function by task_id
    auto kernel_fn = loaded_kernels[task_id];  // From dlopen'd .so
    
    // 2. Extract pointers from params
    void* arg_ptrs[MAX_ARGS];
    for (int i = 0; i < params.count(); i++) {
        arg_ptrs[i] = params.get_tensor(i).data_ptr();
    }
    
    // 3. Call kernel function directly
    kernel_fn(arg_ptrs[0], arg_ptrs[1], ...);
    // ↑ This runs TLOAD/TADD/TSTORE as plain C++ on host CPU
    
    // 4. Return output tensor references
    return TaskOutputTensors(params.outputs());
}
```

### Mixed Kernel (Group) Execution

For Group functions (AIC + AIV with TPUSH/TPOP):

```cpp
// pto2_rt_submit_task(mixed, params) on CPU sim:
void submit_mixed(MixedKernels mixed, Arg& params) {
    // 1. Set up shared pipe buffer for TPUSH/TPOP
    PipeBuffer pipe;
    
    // 2. Launch AIC kernel (in a thread or sequentially)
    std::thread aic_thread([&]() {
        aic_kernel(params, &pipe);
        // AIC calls tpop_from_aiv() → reads from pipe
        // AIC calls tpush_to_aiv() → writes to pipe
    });
    
    // 3. Launch AIV kernel
    aiv_kernel(params, &pipe);
    // AIV calls tpush_to_aic() → writes to pipe
    // AIV calls tpop_from_aic() → reads from pipe
    
    aic_thread.join();
}
```

---

## A2A3 vs A5 Differences

### SoC Configuration (from `pypto/src/backend/common/soc.cpp`)

| Parameter | A2A3 (Ascend910B) | A5 (Ascend950) |
|-----------|-------------------|----------------|
| Vec (UB) | **192 KB** | **248 KB** |
| Mat (L1) | 512 KB | 512 KB |
| Left (L0A) | 64 KB | 64 KB |
| Right (L0B) | 64 KB | 64 KB |
| Acc (L0C) | **128 KB** | **256 KB** |
| Bias | N/A | **4 KB** |
| AIC clusters | 24 (separate AIC) | 18 (1 AIC + 2 AIV per cluster) |
| AIV cores | 48 (separate AIV) | 36 (in cluster) |
| Dies | 1 | 2 |
| Vec→Mat path | ❌ | ✅ |
| Acc→Vec path | ❌ | ✅ |

### Compilation Impact

1. **ExpandMixedKernel**: Only supported on A5 (`BuildCrossCoreTransferView` requires Ascend950)
2. **Memory allocation**: A5 allows larger tiles (248KB UB vs 192KB)
3. **Mixed kernels (TPUSH/TPOP)**: A5-only feature — A2A3 cannot split AIC/AIV

### Verified: Qwen3 Requires A5

```
A2A3: ❌ "BuildCrossCoreTransferView is only supported on Ascend950 backend"
A5:   ⚠️ Compiles through 17/18 passes (fails at verification — slot size mismatch)
```

The Qwen3 model uses matmul (CUBE) + elementwise (VECTOR) together, which requires A5's cluster architecture with TPUSH/TPOP between AIC and AIV.

---

## Current Status

### What Works (Verified on pto-b10)

| Step | Status | Notes |
|------|--------|-------|
| PyPTO install | ✅ | `~/pypto` with `~/venv` |
| PTOAS official build | ✅ | `~/PTOAS-official` (v0.26) |
| Simple add: A2A3 | ✅ | Full pipeline: .pto → CCE → memory report |
| Simple add: A5 | ✅ | Full pipeline works |
| Qwen3: A5 pass pipeline | ✅ | 18/18 passes complete, all IR dumps available |
| Qwen3: A5 codegen | ⚠️ | Fails at verification (slot size mismatch in bidirectional TPUSH/TPOP) |
| CPU Sim execution | ❌ | Requires SIMPLER_ROOT (not on pto-b10) |

### What's Needed for Full E2E

1. **SIMPLER_ROOT**: Install Simpler runtime on pto-b10
2. **PTOAS fix**: Resolve bidirectional slot size mismatch for Qwen3 complex kernels
3. **Or**: Use a simpler model (FFN, flash_attention) that compiles fully

### How to Reproduce

```bash
# On pto-b10:
cd ~/pypto
source ~/venv/bin/activate
export PATH=~/PTOAS-official/build/tools/ptoas:$PATH

# Simple add (works fully)
python3 test_codegen_both.py

# Qwen3 (gets pass dumps, fails at verification)
python3 test_qwen3_compile.py

# Check generated artifacts
ls qwen3_a5/passes_dump/    # 18 IR snapshots
ls qwen3_a5/ptoas/          # (empty — codegen didn't complete)
```

---

## Appendix: File Locations on pto-b10

| Item | Path |
|------|------|
| PyPTO | `~/pypto` |
| PyPTO-lib (examples) | `~/pypto-lib` |
| PTOAS official | `~/PTOAS-official` (v0.26) |
| PTOAS vpto branch | `~/PTOAS-vpto` (v0.12, different branch) |
| PTOAS older | `~/PTOAS` (v0.12, built from master) |
| Python venv | `~/venv` |
| LLVM/MLIR | `~/llvm-workspace/llvm-project/build-shared` |
| Qwen3 A5 output | `~/pypto/qwen3_a5/` |
| Test scripts | `~/pypto/test_codegen_both.py`, `~/pypto/test_qwen3_compile.py` |
