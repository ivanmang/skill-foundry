# Writing Handwritten VF Kernels

Guide to authoring handwritten Vector Function (VF) kernels using CCE vector intrinsics
inside `__VEC_SCOPE__` blocks. This covers the low-level authoring path — for high-level
PTO tile intrinsics (TLOAD/TADD/TSTORE), see the [Author workflow](../workflows/author.md).

---

## When to Use This

Use handwritten VF kernels when you need:
- **Fine-grained pipeline control**: Interleave instructions across FUs to maximize IPC
- **Custom distribution modes**: Exploit DINTLV, BRC, E2B for reduce/broadcast patterns
- **Mixed-precision flows**: Combine widening loads, compute, and narrowing stores
- **Benchmarking**: Isolate specific instruction sequences for throughput/latency measurement

For simple element-wise ops (TADD, TMUL), use the high-level PTO path instead.

---

## Anatomy of a VF Kernel

A VF kernel consists of three regions:

```
┌─────────────────────────────────────────────────┐
│  1. TLOAD / TASSIGN  (PTO-level DMA setup)      │
│     Moves data from GM → UB                     │
├─────────────────────────────────────────────────┤
│  2. set_flag / wait_flag  (MTE2 → PIPE_V sync)  │
├─────────────────────────────────────────────────┤
│  3. __VEC_SCOPE__ { ... }  (handwritten VF)     │
│     - UB pointer setup                          │
│     - Register declarations                     │
│     - Compute loops with vlds/vsts/vadd/...     │
├─────────────────────────────────────────────────┤
│  4. set_flag / wait_flag  (PIPE_V → MTE3 sync)  │
├─────────────────────────────────────────────────┤
│  5. TSTORE  (PTO-level DMA writeback)           │
│     Moves data from UB → GM                     │
└─────────────────────────────────────────────────┘
```

### Mixed-Level Example

```cpp
#include <pto/pto-inst.hpp>
#include <pto/common/constants.hpp>
#include "acl/acl.h"

using namespace pto;

template <int kTRows, int kTCols>
__global__ AICORE void myKernel(
    __gm__ half __out__ *out,
    __gm__ float __in__ *src)
{
    // --- 1. UB layout planning ---
    constexpr int srcBytes = kTRows * kTCols * sizeof(float);
    constexpr int dstBytes = kTRows * kTCols * sizeof(half);
    constexpr int srcOff = 0;
    constexpr int dstOff = srcOff + srcBytes;

    // --- 2. PTO-level TLOAD (DMA: GM → UB) ---
    using DynShape  = Shape<1,1,1,-1,-1>;
    using SrcStride = Stride<1,1,1,kTCols,1>;
    using SrcGlobal = GlobalTensor<float, DynShape, SrcStride>;
    using DstGlobal = GlobalTensor<half,  DynShape, SrcStride>;
    using F32Tile   = Tile<TileType::Vec, float, kTRows, kTCols, BLayout::RowMajor, -1, -1>;
    using F16Tile   = Tile<TileType::Vec, half,  kTRows, kTCols, BLayout::RowMajor, -1, -1>;

    SrcGlobal srcGlobal(src, DynShape(kTRows, kTCols));
    DstGlobal dstGlobal(out, DynShape(kTRows, kTCols));
    F32Tile srcTile(kTRows, kTCols);
    F16Tile dstTile(kTRows, kTCols);
    TASSIGN(srcTile, srcOff);
    TASSIGN(dstTile, dstOff);

    TLOAD(srcTile, srcGlobal);

    // --- 3. Pipeline sync: MTE2 → PIPE_V ---
#ifndef __PTO_AUTO__
    set_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);
    wait_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);
#endif

    // --- 4. Handwritten VF ---
    __VEC_SCOPE__ {
        __ubuf__ float *src_ub = (__ubuf__ float *)(srcOff);
        __ubuf__ half  *dst_ub = (__ubuf__ half  *)(dstOff);

        vector_bool preg_b32_all = pset_b32(PAT_ALL);
        vector_bool preg_b16_all = pset_b16(PAT_ALL);
        vector_f32 v_even, v_odd;
        vector_f16 v_f16_even, v_f16_odd;

        for (uint16_t i = 0; i < uint16_t(kTRows / 2); ++i) {
            vlds(v_even, v_odd, src_ub, kTCols, DINTLV_B32, POST_UPDATE);
            vcvt(v_f16_even, v_even, preg_b32_all, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);
            vcvt(v_f16_odd,  v_odd,  preg_b32_all, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);
            vor(v_f16_even, v_f16_even, v_f16_odd, preg_b16_all, MODE_ZEROING);
            vsts(v_f16_even, (__ubuf__ half *&)dst_ub, kTCols, NORM_B16, preg_b16_all, POST_UPDATE);
        }
    }

    // --- 5. Pipeline sync: PIPE_V → MTE3 ---
#ifndef __PTO_AUTO__
    set_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
    wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
#endif

    // --- 6. PTO-level TSTORE (DMA: UB → GM) ---
    TSTORE(dstGlobal, dstTile);
    out = dstGlobal.data();
}
```

---

## UB Layout Planning

All VF code operates on UB. Plan the layout before writing any instructions.

### Rules

1. **32-byte alignment**: All UB addresses must be 32-byte aligned.
2. **No overlap**: Buffers for different tiles must not overlap (unless intentional in-place).
3. **Total UB**: 256 KB per AIV. Stay within budget.
4. **VL-aligned rows**: Each row occupies `ceil(cols * sizeof(T) / 256) * 256` bytes in UB.

### Layout Template

```cpp
constexpr int srcBytes = kTRows * kTCols * sizeof(float);
constexpr int tmpBytes = kTRows * 16 * sizeof(float);  // scratch
constexpr int dstBytes = kTRows * kTCols * sizeof(half);

constexpr int srcOff = 0;
constexpr int tmpOff = srcOff + srcBytes;
constexpr int dstOff = tmpOff + tmpBytes;

static_assert(dstOff + dstBytes <= 256 * 1024, "UB overflow");
```

→ See [debugging/ub-predicate-debugging.md](../debugging/ub-predicate-debugging.md) for UB footprint calculation and overlap detection.

---

## Register Types

```cpp
vector_f32   v;        // 64 × float32 (256 bytes)
vector_f16   v;        // 128 × float16 (256 bytes)
vector_bf16  v;        // 128 × bfloat16 (256 bytes)
vector_i32   v;        // 64 × int32 (256 bytes)
vector_i16   v;        // 128 × int16 (256 bytes)
vector_i8    v;        // 256 × int8 (256 bytes)
vector_bool  preg;     // predicate register
vector_align ureg;     // accumulator for vstus/vstas
```

### Predicate Setup

```cpp
vector_bool preg_b32_all = pset_b32(PAT_ALL);   // all 64 B32 lanes active
vector_bool preg_b16_all = pset_b16(PAT_ALL);   // all 128 B16 lanes active
vector_bool preg_b8_all  = pset_b8(PAT_ALL);    // all 256 B8 lanes active
```

For partial predicates, use `CreatePredicate` or `plt_b32` with `POST_UPDATE`.

→ See [debugging/ub-predicate-debugging.md](../debugging/ub-predicate-debugging.md) for predicate debugging.

---

## Pipeline Synchronization

### Between PTO-level and VF-level

Always bracket `__VEC_SCOPE__` with sync barriers when mixing with TLOAD/TSTORE:

```cpp
// After TLOAD, before __VEC_SCOPE__:
set_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);
wait_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);

// After __VEC_SCOPE__, before TSTORE:
set_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
```

Guard these with `#ifndef __PTO_AUTO__` to let the compiler insert them automatically
when running in PTO-auto mode.

### Within VF — Memory Barriers

```cpp
mem_bar(VST_VLD);   // fence: wait for all prior VSTs to complete before any VLD
```

Use `mem_bar(VST_VLD)` after a batch of `vstas` flushes before reading the stored data
back with `vlds`. Without this, the subsequent loads may see stale data.

→ See [pypto/ptoas-insert-sync-analysis.md](../pypto/ptoas-insert-sync-analysis.md) for comprehensive sync analysis.
→ See [pto-isa/architecture/vst-out-of-order-behavior.md](../pto-isa/architecture/vst-out-of-order-behavior.md) for VST ordering.

---

## Instruction Mix Planning

Before writing a kernel, plan the instruction mix per loop iteration to predict
pipeline bottlenecks:

| FU | Instructions | Throughput |
|----|-------------|:----------:|
| **LSU** | vlds, vsts, vstus, vstas | 1 cyc each (9 cyc latency) |
| **ADD** | vadd, vsub, vmax, vmin, vcvt, vor, vand, vnot, vsel | 1 cyc (7 cyc latency) |
| **MUL** | vmul, vmuls | 1 cyc (7 cyc latency) |
| **LNEXP** | vexp, vlog, vexpdif, vdiv | 4 cyc FP32 / 8 cyc FP16 (13-17 cyc latency) |
| **SLIDE** | vcmax, vcmin, vcadd, vcgmax | 4 cyc (28 cyc latency) |

Dual-issue: EXU0 and EXU1 can execute ADD/MUL simultaneously (2 ADD/cyc or 2 MUL/cyc
or 1 ADD + 1 MUL). LNEXP can dual-issue across EXQ0/EXQ1. SLIDE is EXQ0 only (no dual-issue with other SLIDE).

### Bottleneck Estimation

```
exu_cycles  = max(add_count, mul_count) + lnexp_count * 4 + slide_count * 4
lsu_cycles  = load_count + store_count
predicted   = max(exu_cycles, lsu_cycles) * iterations + loop_overhead
```

→ See [performance/prediction.md](../performance/prediction.md) for the complete roofline model.
→ See [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.3 for validated throughput/latency table.

---

## Common Patterns

> **For comprehensive fusion methodology** (translating PTO macros to optimally fused CCE code,
> bottleneck estimation, efficiency evaluation), see [VF Fusion Guide](vf-fusion-guide.md).

### Softmax (complete fused pattern)

Phase 1 — Row max (SLIDE-heavy):
```cpp
for (int i = 0; i < rows/2; ++i) {
    vlds(v_even, v_odd, src, cols, DINTLV_B32, POST_UPDATE);     // LSU ×2
    vmax(v_max, v_even, v_odd, preg);                            // ADD
    vcmax(v_rowmax, v_max, preg, MODE_ZEROING);                  // SLIDE
    vstus(ureg, 1, v_rowmax, max_ptr, POST_UPDATE);              // LSU
}
vstas(ureg, max_ptr, 0, POST_UPDATE);
mem_bar(VST_VLD);
```

Phase 2 — Exp + sum + convert (all FUs):
```cpp
for (int j = 0; j < rows/2; ++j) {
    vlds(v_brc, max_ptr, 1, BRC_B32, POST_UPDATE);              // LSU (broadcast)
    vmuls(v_brc, v_brc, scale, preg);                            // MUL
    vlds(v0, v1, src, cols, DINTLV_B32, POST_UPDATE);            // LSU ×2
    vmuls(v0, v0, scale, preg);                                  // MUL
    vmuls(v1, v1, scale, preg);                                  // MUL
    vexpdif(v0, v0, v_brc, preg, PART_EVEN);                     // LNEXP
    vexpdif(v1, v1, v_brc, preg, PART_EVEN);                     // LNEXP
    vadd(v_sum, v0, v1, preg, MODE_ZEROING);                     // ADD
    vcadd(v_rowsum, v_sum, preg, MODE_ZEROING);                  // SLIDE
    vcvt(v_f16_e, v0, preg, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);  // ADD
    vcvt(v_f16_o, v1, preg, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);  // ADD
    vor(v_f16, v_f16_e, v_f16_o, preg_b16, MODE_ZEROING);       // ADD
    vsts(v_f16, dst, cols, NORM_B16, preg_b16, POST_UPDATE);     // LSU
}
```

→ Full working example: [exu_softmax_bench_kernel.cpp](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp)

### Type Conversion (f32 → f16)

```cpp
vlds(v_even, v_odd, src, offset, DINTLV_B32, POST_UPDATE);
vcvt(v_f16_e, v_even, preg, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);
vcvt(v_f16_o, v_odd,  preg, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);
vor(v_merged, v_f16_e, v_f16_o, preg_b16, MODE_ZEROING);
vsts(v_merged, dst, count, NORM_B16, preg_b16, POST_UPDATE);
```

→ See [vpto-use-cases.md](../pto-isa/a5_intrinsic/vpto-use-cases.md) — Pattern B (narrowing).

### Type Conversion (f16 → f32)

```cpp
vlds(v_wide, src, offset, UNPK_B16);
vcvt(v_f32, v_wide, preg_b16, ROUND_R, PART_EVEN);
vsts(v_f32, dst, count, NORM_B32, preg_b32, POST_UPDATE);
```

→ See [vpto-use-cases.md](../pto-isa/a5_intrinsic/vpto-use-cases.md) — Pattern A (widening).

### Element-wise with Scalar Broadcast

```cpp
vlds(v_scalar, scalar_ptr, 1, BRC_B32, POST_UPDATE);
vlds(v_data, data_ptr, cols, NORM, POST_UPDATE);
vmul(v_result, v_data, v_scalar, preg);
vsts(v_result, dst_ptr, cols, NORM_B32, preg, POST_UPDATE);
```

### Quantization — MXFP8 Reduce Pattern

```cpp
// AbsReduceMax using DINTLV for 4-VL unrolled pairwise max
vlds(v0, v1, src, offset, DINTLV_B32, POST_UPDATE);
vlds(v2, v3, src, offset, DINTLV_B32, POST_UPDATE);
vabs(v0, v0, preg); vabs(v1, v1, preg);
vabs(v2, v2, preg); vabs(v3, v3, preg);
vdintlv(v_a, v_b, v0, v2);   // re-arrange for 4-wide reduce
vmax(v_max0, v_a, v_b, preg);
vdintlv(v_c, v_d, v1, v3);
vmax(v_max1, v_c, v_d, preg);
vmax(v_max, v_max0, v_max1, preg);
vcgmax(v_grpmax, v_max, preg);
```

→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) §4a.1 — full AbsReduceMax decomposition.

---

## Testcase Integration

A handwritten VF kernel still uses the same testcase structure as high-level PTO tests:

```
testcase/my_kernel/
├── CMakeLists.txt          # pto_vec_st(my_kernel)
├── my_kernel_kernel.cpp    # Contains __VEC_SCOPE__ block
├── main.cpp                # Host test harness (GTest)
└── gen_data.py             # Golden data generator
```

The kernel file mixes PTO-level TLOAD/TSTORE with handwritten `__VEC_SCOPE__` blocks.
The main.cpp and gen_data.py follow the same patterns as any other ST test.

→ See [workflows/author.md](../workflows/author.md) for the full Author workflow (file structure, CMake, gen_data.py).
→ See [pto-isa/testing/tadd-tutorial.md](../pto-isa/testing/tadd-tutorial.md) for step-by-step testcase tutorial.
→ See [pto-isa/testing/skill.md](../pto-isa/testing/skill.md) for the testing skill reference.

---

## Running the Test

```bash
cd ~/pto-isa
python3 tests/script/run_st.py -r sim -v a5 -t my_kernel --soc Ascend910_9599
```

For single-case runs with log collection:

```bash
./run_one_case.sh my_kernel "MyKernelTest.case_float_32x128" my_kernel_f32_32x128
```

→ See [workflows/runner.md](../workflows/runner.md) for the Runner workflow.
→ See [pto-isa-worktree/run_one_case.sh](../pto-isa-worktree/run_one_case.sh) for the single-case script.

---

## Debugging Checklist

If the output is wrong:

1. **Check UB layout**: No buffer overlaps? All addresses 32B aligned?
2. **Check sync**: `set_flag`/`wait_flag` around `__VEC_SCOPE__`?
3. **Check mem_bar**: `mem_bar(VST_VLD)` between vstus/vstas and subsequent vlds?
4. **Check predicates**: Loads don't take predicates. Stores require them.
5. **Check POST_UPDATE**: Is the pointer advancing by the correct stride?
6. **Check DINTLV predicate interaction**: DINTLV distributes elements round-robin between even/odd; sequential predicates don't map directly to physical elements.

→ See [workflows/debugger.md](../workflows/debugger.md) for the Debugger workflow.
→ See [debugging/INDEX.md](../debugging/INDEX.md) for deep-dive debugging guides.
→ See [debugging/ub-predicate-debugging.md](../debugging/ub-predicate-debugging.md) for DINTLV predicate bugs.

---

## Performance Analysis

After the kernel runs, analyze with:

1. **PMU counters**: `grep "simd_busy_cycle" build/*_su_perf_summary_log`
2. **Instruction trace**: Check `rvec_pv.dump` for the actual instruction schedule
3. **Compare to prediction**: Use the instruction mix to predict expected cycles

→ See [performance/INDEX.md](../performance/INDEX.md) for the full performance analysis workflow.
→ See [performance/prediction.md](../performance/prediction.md) for the validated predictor (4.3% mean error).
→ See [performance/case-studies/exu-fu-interaction-bench.md](../performance/case-studies/exu-fu-interaction-bench.md) for real pipeline analysis of the softmax VF kernel.
