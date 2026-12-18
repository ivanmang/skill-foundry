# VF Fusion Guide — Writing Optimal Fused Kernels

How to translate PTO tile-macro sequences into manually fused CCE vector intrinsic code
that keeps intermediate results in registers, eliminates redundant UB traffic, and
maximizes pipeline utilization.

> **MANDATORY PREREQUISITES**: You MUST read ALL of the following before writing fused kernels.
> No bypass allowed — skipping any of these leads to suboptimal or incorrect fusion.
>
> - [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md) — all stages, FU capabilities, dual-issue rules, EXQ allocation
> - [A5 Core Architecture](../architecture/a5-core.md) — memory hierarchy, UB banks, MTE engines
> - [Instruction Families](instruction-families.md) — every FU's throughput, latency, dual-issue
> - [Load Dist Modes](load-dist-modes.md) — all VLD distribution modes and alignment rules
> - [Store Dist Modes](store-dist-modes.md) — all VST distribution modes
> - [POST_UPDATE Tradeoffs](post-update-and-fusion-tradeoffs.md) — why pointer auto-increment is critical
> - [Performance Prediction](../performance/prediction.md) — roofline model for cycle estimation
> - [FA Softmax Fusion (ND)](../performance/case-studies/fa-softmax-fusion.md) — 66% SIMD reduction, row-reduce
> - [FA MXFP8 Softmax Fusion (DN)](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md) — 4.3x softmax speedup, column-reduce, instruction selection analysis
> - ALL case studies in `performance/case-studies/` — each contains architectural insights
>
> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)

---

## 1. Why Fuse?

When the PTO compiler expands tile macros, each becomes a separate VF (Vector Function).
Each VF reads its input tile from UB, computes, and writes the result back to UB. For a
chain of N operations, this creates N full-tile passes through UB.

**Unfused softmax** (5 tile macros → 5 VFs):
```
TROWMAX(max, X)       → VF1: read X (64KB), write max
TROWEXPANDSUB(tmp, X, max) → VF2: read X+max (68KB), write tmp
TMULS(tmp, tmp, scale)     → VF3: read tmp (64KB), write tmp
TEXP(P, tmp)               → VF4: read tmp (64KB), write P
TROWSUM(sum, P)            → VF5: read P (64KB), write sum
                            Total UB traffic: ~640KB read + 640KB write
```

**Fused softmax** (1 `__VEC_SCOPE__` → 1 VF):
```
Single loop: read X once, compute max/exp/sum in registers, write result once
                            Total UB traffic: ~128KB read + 32KB write
```

Measured impact: **66% fewer SIMD cycles, 69-74% less UB traffic, 37% fewer VFs**
([see case study](../performance/case-studies/fa-softmax-fusion.md)).

---

## 2. Fusion Methodology: PTO → CCE Translation

### Step 1: Identify the PTO Macro Chain

List all tile operations in the kernel. For each, note:
- Input/output tile types and sizes
- Dependencies (which operation produces input for the next)
- Whether the operation is row-wise, column-wise, or element-wise

### Step 2: Determine Register Residency

Identify which intermediate results can stay in vector registers:
- **Register-resident**: results used immediately by the next operation (no UB round-trip)
- **UB-resident**: results needed by a later, non-adjacent operation (must store to UB)

Rule: keep as many intermediates in registers as possible. The A5 has ~64 vector registers;
a well-fused loop body typically uses 10-20.

### Step 3: Map PTO Operations to CCE Instructions

| PTO Macro | CCE Instruction(s) | FU | Notes |
|-----------|--------------------|----|-------|
| `TROWMAX(dst, src)` | `vlds DINTLV` + `vmax` + `vcmax` | LSU, ADD, SLIDE | Pairwise max then cross-lane reduce |
| `TROWSUM(dst, src)` | `vadd` + `vcadd` | ADD, SLIDE | Pairwise add then cross-lane reduce |
| `TROWEXPANDSUB(dst, src, scalar)` | `vlds BRC` + `vsub` (or `vmuls + vexpdif`) | LSU, MUL, ADD/LNEXP | Broadcast scalar, subtract |
| `TMULS(dst, src, s)` | `vmuls` | MUL | Scalar multiply |
| `TEXP(dst, src)` | `vexp` or `vexpdif` | LNEXP | `vexpdif` fuses exp(a-b) |
| `TCVT(dst, src)` | `vcvt EVEN/ODD` + `vor` | ADD | Channel narrowing + merge |
| `TADD(dst, a, b)` | `vadd` | ADD | Element-wise add |
| `TMUL(dst, a, b)` | `vmul` | MUL | Element-wise multiply |
| `TSUB(dst, a, b)` | `vsub` | ADD | Element-wise subtract |
| `TMAX(dst, a, b)` | `vmax` | ADD | Element-wise max |

### Step 4: Design the Loop Structure

**2-pass structure** (common for operations with data-dependent scalars like softmax):

```
Pass 1: Compute scalar summaries (row max, row sum)
         └─ Store scalars to UB via vstus/vstas
         └─ mem_bar(VST_VLD)

Pass 2: Use scalars to transform data (exp, scale, convert)
         └─ Load scalars via BRC broadcast
         └─ Store final result
```

**1-pass structure** (when no data-dependent scalars are needed):

```
Single pass: Load → compute → store, all in registers
```

### Step 5: Schedule Instructions for Maximum IPC

Interleave instructions across different FUs to avoid stalls:

```cpp
// BAD: serial ADD chain (pipeline bubble after each)
vadd(v0, v1, v2, preg);
vadd(v3, v4, v5, preg);
vadd(v6, v7, v8, preg);

// GOOD: interleave ADD + MUL + LSU
vadd(v0, v1, v2, preg);     // ADD
vmuls(v3, v4, scale, preg); // MUL (dual-issue with ADD)
vlds(v5, ptr, n, NORM, POST_UPDATE);  // LSU (independent)
vadd(v6, v7, v8, preg);     // ADD
```

---

## 3. Reference: Fused Softmax Walkthrough

This is the canonical fusion example. The unfused version uses 5 tile macros; the fused
version uses 2 register-resident loops in a single `__VEC_SCOPE__`.

### PTO Source (Unfused)

```cpp
TROWMAX(new_global_max, input_x, tmp_float);
TROWEXPANDSUB(p_tile_f32, input_x, new_global_max);
TMULS(p_tile_f32, p_tile_f32, scale);
TEXP(p_tile_f32, p_tile_f32);
TROWSUM(new_global_sum, p_tile_f32, tmp_float);
TCVT(x_exp_1d, p_tile_f32_1d, RoundMode::CAST_ROUND);
```

### CCE Fusion (from exu_softmax_bench_kernel.cpp)

**Phase 1 — Row max (SLIDE-heavy, 2 rows/iteration):**

```cpp
// Setup: static predicates, pointer backups
vector_bool preg_b32_all = pset_b32(PAT_ALL);
vector_bool preg_b16_all = pset_b16(PAT_ALL);
vector_align ureg_max;

for (uint16_t i = 0; i < uint16_t(rows / 2); ++i) {
    // Load 2 rows deinterleaved — maps to TROWMAX input
    vlds(v_even, v_odd, src_ub, cols, DINTLV_B32, POST_UPDATE);   // LSU ×2
    vlds(v_even2, v_odd2, src_ub, cols, DINTLV_B32, POST_UPDATE); // LSU ×2

    // Pairwise max — first step of TROWMAX
    vmax(v_max, v_even, v_odd, preg_b32_all);     // ADD
    vmax(v_max2, v_even2, v_odd2, preg_b32_all);  // ADD

    // Cross-lane reduce — completes TROWMAX
    vcmax(v_rowmax, v_max, preg_b32_all, MODE_ZEROING);    // SLIDE
    vcmax(v_rowmax2, v_max2, preg_b32_all, MODE_ZEROING);  // SLIDE

    // Store scalar max to UB (vstus streams partial writes)
    vstus(ureg_max, 1, v_rowmax, max_ptr, POST_UPDATE);    // LSU
    vstus(ureg_max, 1, v_rowmax2, max_ptr, POST_UPDATE);   // LSU
}
vstas(ureg_max, max_ptr, 0, POST_UPDATE);  // Flush alignment register
mem_bar(VST_VLD);  // Ensure max values are visible for Phase 2
```

**Phase 2 — Exp + sum + CVT (all FUs interleaved):**

```cpp
src_ub = src_backup;   // Reset pointer for second pass
max_ptr = max_backup;

for (uint16_t j = 0; j < uint16_t(rows / 2); ++j) {
    // Broadcast row max — replaces TROWEXPANDSUB's expand
    vlds(v_brc_max0, max_ptr, 1, BRC_B32, POST_UPDATE);          // LSU
    vmuls(v_brc_max0, v_brc_max0, scale, preg_b32_all);          // MUL

    // Load 2 rows — same data as Phase 1
    vlds(v0, v1, src_ub, cols, DINTLV_B32, POST_UPDATE);         // LSU ×2
    vmuls(v0, v0, scale, preg_b32_all);                           // MUL
    vmuls(v1, v1, scale, preg_b32_all);                           // MUL

    vlds(v2, v3, src_ub, cols, DINTLV_B32, POST_UPDATE);
    vmuls(v2, v2, scale, preg_b32_all);
    vmuls(v3, v3, scale, preg_b32_all);

    vlds(v_brc_max1, max_ptr, 1, BRC_B32, POST_UPDATE);
    vmuls(v_brc_max1, v_brc_max1, scale, preg_b32_all);

    // vexpdif = exp(a - b) — fuses TROWEXPANDSUB + TMULS + TEXP into ONE instruction
    vexpdif(v0, v0, v_brc_max0, preg_b32_all, PART_EVEN);        // LNEXP
    vexpdif(v1, v1, v_brc_max0, preg_b32_all, PART_EVEN);        // LNEXP
    vexpdif(v2, v2, v_brc_max1, preg_b32_all, PART_EVEN);        // LNEXP
    vexpdif(v3, v3, v_brc_max1, preg_b32_all, PART_EVEN);        // LNEXP

    // Pairwise add for row sum — replaces TROWSUM (register-resident!)
    vadd(v_add0, v0, v1, preg_b32_all, MODE_ZEROING);            // ADD
    vadd(v_add1, v2, v3, preg_b32_all, MODE_ZEROING);            // ADD

    // Cross-lane reduce sum
    vcadd(v_sum0, v_add0, preg_b32_all, MODE_ZEROING);           // SLIDE
    vcadd(v_sum1, v_add1, preg_b32_all, MODE_ZEROING);           // SLIDE
    vstus(ureg_sum, 1, v_sum0, sum_ptr, POST_UPDATE);             // LSU
    vstus(ureg_sum, 1, v_sum1, sum_ptr, POST_UPDATE);             // LSU

    // Convert f32→f16 — replaces TCVT (register-to-register, no UB!)
    vcvt(v16_0, v0, preg_b32_all, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);  // ADD
    vcvt(v16_1, v1, preg_b32_all, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);  // ADD
    vor(v16_0, v16_0, v16_1, preg_b16_all, MODE_ZEROING);                         // ADD

    vcvt(v16_2, v2, preg_b32_all, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);
    vcvt(v16_3, v3, preg_b32_all, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);
    vor(v16_2, v16_2, v16_3, preg_b16_all, MODE_ZEROING);

    // Store f16 result — final output
    vsts(v16_0, (__ubuf__ half *&)dst_ptr, cols, NORM_B16, preg_b16_all, POST_UPDATE);
    vsts(v16_2, (__ubuf__ half *&)dst_ptr, cols, NORM_B16, preg_b16_all, POST_UPDATE);
}
vstas(ureg_sum, sum_ptr, 0, POST_UPDATE);
```

### Key Fusion Techniques Used

1. **`vexpdif`**: Fuses `sub + mul_scale + exp` into one LNEXP instruction — replaces
   3 separate tile macros (TROWEXPANDSUB + TMULS + TEXP)
2. **Register-resident accumulation**: `vadd` + `vcadd` for row sums stays in registers
   — no `TROWSUM` UB write/read cycle
3. **Inline `vcvt + vor`**: Type conversion happens in the same loop body — no separate
   TCVT VF
4. **POST_UPDATE pointers**: Zero scalar overhead for address calculation
5. **Static predicates**: `pset_b32(PAT_ALL)` once before the loop — no per-iteration PLT

---

## 4. Mandatory Pre-Fusion Rules

These rules are non-negotiable. Violating them leads to incorrect or suboptimal code.

### Rule 1: Full Instruction Cost Analysis

Before choosing ANY instruction for the fused loop body, evaluate ALL alternatives with a
cycle-cost table. For each candidate instruction, document:

| Metric | Instruction A | Instruction B | Instruction C |
|--------|:------------:|:------------:|:------------:|
| Sub-unit | ? | ? | ? |
| Throughput (cyc) | ? | ? | ? |
| Latency (cyc) | ? | ? | ? |
| Dual-issue? | ? | ? | ? |
| Instructions saved | ? | ? | ? |
| Wall-clock impact (128 rows) | ? | ? | ? |

**Worked example from DN softmax fusion** ([full analysis](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md)):

| Metric | vmuls+vsub+vexp | vmadd+vexp | vmuls+vexpdif |
|--------|:--------------:|:----------:|:-------------:|
| Sub-units | MUL+ADD+LNEXP | MUL+LNEXP | MUL+LNEXP |
| Instr/row | 3 | 2 | 2 |
| LNEXP thpt/op | 1 | 1 | **4** |
| LNEXP wall-clock (128 rows, dual-EXQ) | 64 | 64 | **256** |
| Bottleneck | 128 (store) | 128 (store) | **256 (LNEXP)** |
| Correctness | Pass | **Fail (FMA precision)** | N/A (slower) |
| **Decision** | **Chosen** | Rejected | Rejected |

Key insight: both `vexp` and `vexpdif` have **identical throughput=4** for FP32 (thpt=8 for FP16).
The difference is latency: vexp=13 cycles, vexpdif=15 cycles (FP32 in) or 16 cycles (FP16 in,
auto-converts to FP32, consumes 64 elem/VL). Since both have the same throughput, `vexpdif`
saves 1 vsub/row with only 2 extra latency cycles (easily hidden by unrolling). Always compute
the actual wall-clock impact before choosing an instruction.

### Rule 2: Read ALL Load/Store Patterns

Before writing ANY fused load loop, read:
- [load-dist-modes.md](load-dist-modes.md) — every dist mode and its alignment requirements
- [store-dist-modes.md](store-dist-modes.md) — every store dist mode
- The PTO macro implementations in `include/pto/npu/a5/` — see how the compiler loads data

Verify for each `vlds`/`vsts`:
- Stride is in **elements** (e.g., `elemPerVL = CCE_VL / sizeof(T)` = 64 for FP32), NOT bytes
- Alignment requirement (32B for NORM, 1 element for BRC_BX)
- POST_UPDATE advances by stride elements, not by 1

### Rule 3: Verify Tile Geometry from Generated Code

Never assume tile dimensions. Always read:
- `generated_cases.h` for the actual `TILE_S1`, `CUBE_S0`, `HEAD_SIZE` values
- The tile template parameters (`TileDataS1::Rows`, `TileDataS1::Cols`)

Add `static_assert` guards:
```cpp
static_assert(TileDataS1::Cols == elemPerVL, "DN softmax requires 1 VL per row");
static_assert(validRow % 4 == 0, "Requires row count divisible by unroll factor");
```

### Rule 4: `__VEC_SCOPE__` Creates Hard VF Boundaries

Hand-fused `__VEC_SCOPE__` blocks prevent the compiler's VF auto-fusion from merging them
with adjacent PTO macros. Each `__VEC_SCOPE__` = 1 VF with ~30-50 cycles of entry/exit
overhead. Minimize the number of `__VEC_SCOPE__` blocks — merge Phase 1 and Phase 2 into
a single block when possible (as done in init-path DN softmax).

## 5. Semantic Verification (MANDATORY — Before Writing Fused Code)

> **Purpose**: Ensure you deeply understand what the PTO code actually computes before
> attempting fusion. This prevents silent correctness bugs that are extremely hard to debug.
>
> **CRITICAL RULE**: NEVER copy or reference ANY existing Python script in the vicinity.
> Write your verification script FROM SCRATCH based solely on your understanding of the
> PTO tile operations and the architecture documentation.

### Step 1: Run the Unfused PTO Case

Build and run the unfused (baseline) PTO kernel on the simulator:

```bash
bash run.sh -r npu -v Ascend910_9599 -c <case_name>
```

Record the output values (from `biu.bwif.wr_log.dump` or the test harness output).

### Step 2: Mathematical Modeling of the Kernel

Before writing any Python, create a **mathematical model** of the kernel being fused:

1. For each PTO tile macro in the chain, write down:
   - The mathematical operation it performs (element-wise, reduce, broadcast, etc.)
   - The input/output tensor shapes and dtypes
   - Any implicit operations (clipping, rounding modes, special cases)
2. Document the complete data flow as equations:
   ```
   Example for softmax:
   m[j] = max_k(X[k,j])                    ← TCOLMAX
   Y[i,j] = X[i,j] - m[j]                  ← TCOLEXPANDSUB  
   Y[i,j] = Y[i,j] * scale                 ← TMULS
   Y[i,j] = exp(Y[i,j])                    ← TEXP
   s[j] = sum_k(Y[k,j])                    ← TCOLSUM
   ```
3. Identify numerical edge cases (overflow, underflow, NaN/Inf handling)
4. Document the **theoretical roofline** of the fused kernel:
   - Minimum loads/stores required (data reuse analysis)
   - Minimum compute ops (FU breakdown: ADD, MUL, LNEXP, SLIDE, LSU)
   - **EXU IPC target**: `useful_ops / min_cycles` — what is the peak throughput?
   - **Elements per cycle**: `total_elements_processed / total_cycles`
   - Identify the **inherent bottleneck FU** for this kernel

### Step 3: Write a Python Reference Script (FROM SCRATCH)

Translate the PTO/tile operations into a standalone Python/NumPy script:

```python
import numpy as np

def fused_kernel_reference(inputs, shapes, params):
    """
    Pure Python implementation of the PTO tile macro chain.
    Written FROM SCRATCH based on mathematical understanding.
    DO NOT reference any other script in the repo.
    """
    # Step-by-step, one tile macro at a time
    # Use the EXACT same precision semantics (fp32, fp16, fp8 as applicable)
    # Include rounding modes, clipping, special-case handling
    ...
    return output
```

Requirements for the Python script:
- Must be written **entirely from scratch** — no copying from gen_data.py or any vicinity
- Must match the **exact** numerical semantics of the PTO operations
- Must handle the same tile shapes, dtypes, and edge cases
- Must produce output in the same format as the simulator

### Step 4: Cross-Validate

Run your Python script with the same inputs used in the simulator and compare outputs:

```bash
python3 verify_semantics.py --input <input_data> --golden <simulator_output>
```

If outputs **match exactly**: You understand the kernel. Proceed to fusion.

If outputs **diverge**:
1. Read [Testcase Debugger](../debugging/testcase-debugger.md) for log correlation
2. Read [Log Analysis Guide](../performance/log-analysis.md) for PMU/pipeline interpretation
3. Re-read ALL case-writing pattern guides to verify your understanding:
   - [Load Dist Modes](load-dist-modes.md)
   - [Store Dist Modes](store-dist-modes.md)
   - [Reduce Patterns](reduce-patterns.md)
   - [Convert Patterns](convert-patterns.md)
   - [Predicate Patterns](predicate-patterns.md)
   - [Broadcast/Duplicate Patterns](broadcast-duplicate-patterns.md)
4. Identify the first divergence point and fix your understanding
5. **Do NOT proceed to fusion until verification passes**

### Step 5: Document as Case Study

After successful verification, add the mathematical model and verification results
to the case studies under `performance/case-studies/` as a new `.md` file:

```
performance/case-studies/<kernel-name>-semantic-model.md
```

Include:
- Mathematical formulation with equations
- Data flow diagram (tile shapes at each stage)
- Numerical edge cases discovered
- Theoretical roofline (EXU IPC, elements/cycle, bottleneck FU)
- Python verification script (inline or path reference)
- Lessons learned about instruction semantics

---

## 6. Loop Fusion vs VF Fusion Analysis (MANDATORY)

> After dependency mapping and before writing fused CCE code, determine which stages
> should be **loop-fused** (merged into the same hardware loop body) vs **VF-fused only**
> (separate loops within the same `__VEC_SCOPE__` connected by `mem_bar`).

### When to Use VF Fusion Only (Separate Loops + mem_bar)

VF fusion without loop fusion means: operations run in separate loop passes within one
`__VEC_SCOPE__`, sharing UB buffers but connected by `mem_bar(VST_VLD)` barriers.

**Use VF-only fusion when:**

1. **Store→Load cost is cheaper than VL under-utilization**: If loop-fusing would force
   some iterations to process fewer elements than a full VL (e.g., reducing 128 rows to
   1 scalar, then broadcasting that scalar back for 128 rows), the wasted VL capacity
   may exceed the cost of a store→reload cycle.

2. **Data-dependent scalars require 2-pass structure**: When Pass 1 computes a summary
   (max, sum) needed by every element in Pass 2, loop fusion is impossible — you MUST
   store the summary and reload it. Use `mem_bar(VST_VLD)` between passes.

3. **Register pressure would explode**: If loop-fusing requires >40 live vector registers
   simultaneously, `phy_vreg_stall` will dominate. Split into separate loops.

**Example (TQuant MXFP8 stages 1-3)**: In the Flash Attention DN pipeline, the TQuant
quantization occurs after softmax. The softmax output P[S1,S0] needs to be:
- Stage 1: Column-max (reduce across rows → 1 VL of max values)
- Stage 2: Scale each element by shared exponent (requires max from Stage 1)
- Stage 3: Cast to FP8 with stochastic rounding

Stages 1-2 CANNOT be loop-fused (Stage 2 needs the complete max from Stage 1).
But Stages 2-3 CAN be loop-fused (cast immediately follows scale, no data dependency).

See [TQuant MXFP8](../pto-isa/instructions/tquant-mxfp8.md) §3-5 and
[FA MXFP8 DN Softmax Fusion](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md)
§3 for the complete worked example.

### When to Use Loop Fusion (Same Hardware Loop)

**Use loop fusion when:**

1. **All operations are element-wise or row-local**: No cross-iteration data dependencies
2. **Combined register pressure is manageable**: <40 live registers in the fused body
3. **FU utilization improves**: Different operations use different sub-units and can
   dual-issue (e.g., ADD + MUL, or LNEXP + LSU in parallel)
4. **UB traffic is significantly reduced**: Intermediate results stay in registers

### Decision Framework

For each pair of adjacent operations in the chain:

| Question | If YES → | If NO → |
|----------|----------|---------|
| Does Op B need a global summary from Op A? | VF-only (separate loops + mem_bar) | Consider loop fusion |
| Would fusing double register pressure beyond 40? | VF-only | Consider loop fusion |
| Is the store→load cost < the VL under-utilization cost? | Loop fusion not worth it | Loop fusion preferred |
| Do Op A and Op B use DIFFERENT FUs? | Loop fusion (dual-issue benefit) | Analyze carefully |

### Major Rule: ALWAYS Try to Fuse VFs First

> **Fusing VFs (reducing VF count) is ALWAYS beneficial** — it eliminates VF entry/exit
> overhead (~30-50 cycles each) and enables UB buffer reuse.
>
> **Loop fusion within a VF is often beneficial but NOT always.** A detailed cost analysis
> comparing `store + mem_bar + reload` cycles vs `VL under-utilization + register pressure`
> must be performed. When in doubt, benchmark both approaches.

When performing this analysis, refer to:
- [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md) — dual-issue rules, EXQ allocation
- [Instruction Families](instruction-families.md) — per-FU throughput and latency
- [Performance Prediction](../performance/prediction.md) — roofline model
- [POST_UPDATE Tradeoffs](post-update-and-fusion-tradeoffs.md) — pointer overhead

### Special Case: Hand-Fusing TMOV ND→NZ (VSSTB)

A frequent fusion opportunity is the **ND→NZ format conversion** that prepares vector
output for L1 ingestion by the Cube unit. The PTO compiler emits this as a separate
`TMOV` VF (one full UB pass: read ND, write NZ blocks). Hand-fusing it into a
neighboring `__VEC_SCOPE__` removes one VF and one full UB round-trip.

**Required pattern** (see [ND→NZ Patterns](nd-to-nz-patterns.md) for the math):

```cpp
// In the same __VEC_SCOPE__ as the producer, immediately after each row is computed:
vsstb(vreg_row,                  // 256B = 8 blocks of 32B
      nz_dst_ptr,
      /*block_stride=*/rows + 1,  // CRITICAL: NZ+1 to avoid UB bank conflicts
      /*repeat_stride=*/1,
      preg_blocks,                 // per-block predicate (sub-VL row widths)
      POST_UPDATE);
```

**Why `block_stride = rows + 1` is mandatory**: With block_stride = `rows` (a multiple
of 16 for typical tile sizes 64/128/256/512), all 8 blocks of one VL hit the **same
UB bank**, serializing the store into 8 sequential cycles. Using `rows + 1` makes
`gcd(block_stride, 16) = 1`, mapping the 8 blocks to 8 distinct banks → 0 conflicts.

**Sub-VL row widths** (e.g., [128, 64] FP16 = 4 blocks/row): use a per-block predicate
(`pset_b32(PAT_VL128)`) to suppress the upper 4 block writes. NZ+1 still applies.

**Loop unrolling tip**: VSSTB is store-port limited (1/cycle). To hide load latency,
pair vsstb writes with `vlds` from a different row position (e.g., row `r` and row
`r + rows/2`) so loads pipeline at 2/cycle while stores serialize at 1/cycle.

This applies to any kernel whose vector output feeds the Cube (Q tile prep, P quant
output, V tile prep, etc.) — see [TQuant MXFP8 §8](../pto-isa/instructions/tquant-mxfp8.md)
and [FA MXFP8 DN Softmax Fusion](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md)
for worked examples.

#### Half-Density Trap: `vcvt PART_EVEN/ODD` Feeding `vsstb`

Narrowing `vcvt` instructions (e.g. FP32→FP16, INT32→INT16, FP16→INT8) **always**
require a `PART_EVEN` or `PART_ODD` qualifier. The qualifier picks which half of
the destination lanes receive the narrowed result; **the other half is left as
zero**. The resulting vreg is therefore *sparse* — every other lane is a zero gap.

This is harmless for `vsts` because `vsts` accepts a `PK_B32` / `PK_B16` mode
that compresses the sparse vreg on the store path. **`vsstb` has no such mode.**
Forwarding a `PART_EVEN`-output vreg directly to `vsstb` writes the zero gaps to
UB, halving the effective data density and silently corrupting the NZ tile.

**Mandatory pack step**: insert a `vdintlv` to compact the even (or odd) lanes
into the contiguous lower half of a new vreg before the `vsstb`:

```cpp
// FP32 → FP16, sparse: data in lanes 0,2,4,…,126, zeros in 1,3,5,…,127.
vcvt(v_h,     v_f32, preg_b16, ROUND_A, RS_DISABLE, PART_EVEN);

// Pack the even lanes into v_pack[0..63]; v_pack[64..127] is a harmless
// duplicate that the next vsstb predicate will mask off.
vdintlv(v_pack, v_garbage_sink, v_h, v_h);

// Scatter the first 4 (or 8) blocks of v_pack to NZ+1.
vsstb((vector_u16 &)v_pack, dst_ptr, cfgVsstb, preg_blocks, POST_UPDATE);
```

`vdintlv(out0, out1, in0, in1)` is a 256-half deinterleave of `in0 || in1`:
`out0` receives even-indexed lanes, `out1` receives odd-indexed lanes. With
`in0 = in1 = v_h` and a `PART_EVEN`-sparse `v_h`, `out0[0..63]` becomes the
packed 64 valid halves of one row.

**Cost**: one extra SLIDE-pipe instruction per row (vdintlv). The producer→
consumer pair `vdintlv → vsstb` introduces a measurable RAW hazard that shows
up in PMU as `c_cycle_shq_st_src_not_ready_all` and `c_cycle_phy_vreg_stall`.
Hide it by increasing inner-loop unrolling (e.g. process 2 rows at a time so
vdintlv of row r+1 overlaps with vsstb of row r).

**When you can skip the pack step**: if the `vsstb` is being followed by a
`vsstb` *to UB scratch* and then a `vlds(UNPK_B16)` back, the `PK_B32` /
`UNPK_B16` pair will compress/decompress on the move — but that is precisely
the cost the hand-fused TMOV is meant to eliminate, so prefer the explicit
`vdintlv` route.

Worked example: [FA4 FP16 DN Softmax Opus Fusion §5.3–5.4](../performance/case-studies/fa4-fp16-dn-softmax-opus-fusion.md).

---

## 7. Fusion Checklist (Extended)

Before writing a fused kernel, verify each item. At each step, **re-read the relevant
skill documents** listed in the reference column — do NOT rely on memory alone.

### Phase A: Understanding & Verification

| # | Check | Relevant Skills to Re-Read |
|---|-------|---------------------------|
| A1 | **Read ALL prerequisites** listed at the top of this document | All links in the prerequisite block |
| A2 | **Semantic verification passed** (Section 5 above) | [Testcase Debugger](../debugging/testcase-debugger.md), [Log Analysis](../performance/log-analysis.md) |
| A3 | **Mathematical model documented** with theoretical roofline | [Performance Prediction](../performance/prediction.md) |
| A4 | **Python reference script passes** vs simulator output | Pattern guides (all of them) |

### Phase B: Dependency & Fusion Strategy

| # | Check | Relevant Skills to Re-Read |
|---|-------|---------------------------|
| B1 | **Map ALL dependencies**: which ops produce inputs for which? | [Instruction Families](instruction-families.md) |
| B2 | **Loop fusion vs VF-only analysis** completed (Section 6) | [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md), [Prediction](../performance/prediction.md) |
| B3 | **Identify register-resident intermediates** | [A5 Core](../architecture/a5-core.md) |
| B4 | **Count FUs per iteration**: ADD, MUL, LNEXP, SLIDE, LSU | [Instruction Families](instruction-families.md) |
| B5 | **Check register pressure**: <40 live VREGs? | [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md) §OOO |
| B6 | **Plan UB layout**: buffer overlap, reuse across phases | [A5 Core](../architecture/a5-core.md) §UB |

### Phase C: Instruction Selection & Scheduling

| # | Check | Relevant Skills to Re-Read |
|---|-------|---------------------------|
| C1 | **Full instruction cost analysis** (Rule 1): ALL alternatives with cycle table | [Instruction Families](instruction-families.md), case studies |
| C2 | **Verify load/store patterns**: dist modes, alignment, stride | [Load Dist Modes](load-dist-modes.md), [Store Dist Modes](store-dist-modes.md) |
| C3 | **Check predicate setup**: static vs dynamic, lifetime | [Predicate Patterns](predicate-patterns.md) |
| C4 | **Verify type conversions**: EVEN/ODD, vor merge | [Convert Patterns](convert-patterns.md) |
| C5 | **Check reduce operations**: cross-lane vs element-wise | [Reduce Patterns](reduce-patterns.md) |
| C6 | **Verify broadcast/duplicate patterns** | [Broadcast/Duplicate Patterns](broadcast-duplicate-patterns.md) |
| C7 | **Schedule for maximum IPC**: interleave FUs | [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md) §EXU |
| C8 | **Verify sync barriers**: `mem_bar(VST_VLD)` between phases | [VF Kernel Guide](vf-kernel-guide.md) |
| C9 | **Verify pointer management**: POST_UPDATE, backups | [POST_UPDATE Tradeoffs](post-update-and-fusion-tradeoffs.md) |
| C10 | **Verify tile geometry**: `static_assert` guards | Generated case headers |
| C11 | **If output feeds Cube (L1 NZ)**: hand-fuse `vlds + vsstb` with `block_stride = rows + 1` (NZ+1) to avoid UB bank conflicts. Prove zero-conflict mathematically: `gcd(rows+1, 16) = 1` for even `rows`. For sub-VL row widths, use per-block predicate. | [ND→NZ Patterns](nd-to-nz-patterns.md), [NZ Format](../pto-isa/architecture/nz-format-and-tile-slicing.md), [A5 Core §UB banks](../architecture/a5-core.md) |
| C12 | **If output is variable-length / predicate-filtered**: use `vsqz` (with `STORE_REG` hint) → `vstus`/`vstur` chain. Verify VSQZ-with-hint count matches consuming-store count (else hardware deadlock). VSQZ is SLIDE EXQ0-only, thpt=5, lat=15. | [Squeeze Patterns](squeeze-patterns.md), [Strided/Unaligned Access](strided-unaligned-access.md) |

### Phase D: Write CCE Code

| # | Check | Relevant Skills to Re-Read |
|---|-------|---------------------------|
| D1 | **Refer to vec intrinsics header** for exact function signatures | `__clang_cce_vector_intrinsics.h`, [VPTO Intrinsic Mapping](../pto-isa/a5_intrinsic/vpto_intrinsic_mapping.md) |
| D2 | **Use correct patterns** for each operation type | ALL pattern guides in `case-writing/` |
| D3 | **Judge efficiency at each step**: what is the current bottleneck? | [Performance Prediction](../performance/prediction.md) |
| D4 | **Compare against theoretical roofline** from Phase A | Mathematical model from §5 |

### Phase E: Test, Debug, Iterate

| # | Check | Relevant Skills to Re-Read |
|---|-------|---------------------------|
| E1 | **Run fused kernel** on simulator | [NPU Sim Testing](../pto-isa/testing/npu-sim.md) |
| E2 | **Verify correctness** against golden AND Python reference | [Testcase Debugger](../debugging/testcase-debugger.md) |
| E3 | **If correctness fails**: use debugger + log analysis skills | [Debugger Workflow](../workflows/debugger.md), [Log Analysis](../performance/log-analysis.md) |
| E4 | **Collect ALL logs** (Section 10 below) | [VF Latency](../performance/vf-latency.md) |
| E5 | **Bottleneck analysis**: compare actual vs theoretical roofline | [Pipeline Reconstruction](../performance/pipeline-reconstruction.md) |
| E6 | **If performance is suboptimal**: re-analyze and iterate | Back to Phase B with new insights |
| E7 | **Document lessons learned**: update case study and skill set | `performance/case-studies/` |

---

## 8. Theoretical Roofline & Performance Targets

Before writing fused code, compute the **theoretical peak** for the fused kernel:

### EXU IPC (Instructions Per Cycle)

```
Theoretical IPC = useful_compute_ops / bottleneck_cycles

Where bottleneck_cycles = max(
    ceil(add_ops / 2),        // ADD can dual-issue on EXQ0+EXQ1
    ceil(mul_ops / 2),        // MUL can dual-issue
    lnexp_1_ops * 1 + lnexp_4_ops * 4,  // LNEXP (halved if dual-EXQ)
    slide_ops,                // SLIDE is EXQ0-only
    lsu_ops                   // LSU throughput
)
```

### Elements Per Cycle

```
elements_per_cycle = total_elements_processed / total_kernel_cycles

Target: Compare against known benchmarks:
  - Pure element-wise chain: ~32-64 elem/cyc (VL=64 FP32, 1-2 cyc/iter)
  - Reduce + transform: ~8-16 elem/cyc (multi-pass overhead)
  - Complex fused (softmax): ~4-8 elem/cyc
```

### Judging Your Performance

After running the fused kernel, compute:

```
Actual IPC = c_slot_idu_disp_rvecex / kernel_ticks  (from perf_pmu.log)
Actual elem/cyc = total_elements / kernel_ticks

Efficiency = Actual / Theoretical × 100%
```

If efficiency < 70%, there is significant room for improvement. Use the bottleneck
analysis from Phase E to identify the gap:

| Efficiency | Likely Issue | Action |
|------------|-------------|--------|
| >90% | Near-optimal | Minor scheduling tweaks only |
| 70-90% | FU imbalance or mild stalls | Re-schedule, check dual-issue |
| 50-70% | Register pressure or sync overhead | Reduce live regs, minimize mem_bar |
| <50% | Fundamental design issue | Re-think fusion strategy (Phase B) |

---

## 9. DN (Column-Reduce) Fusion Patterns

DN format tiles have many rows with 1 VL per row. Column-reduce operations (TCOLMAX,
TCOLSUM) reduce across rows using element-wise `vmax`/`vadd` -- no SLIDE instructions at all.

### DN Softmax: 2-Phase Register-Resident Fusion

```
Phase 1 -- Column max: fold N rows to 1 VL via element-wise vmax
Phase 2 -- exp(scale*(x-max)) + column sum: vmuls + vsub + vexp + vadd per row, store back
```

**Key differences from ND (row-reduce) softmax:**

| Aspect | ND Fusion | DN Fusion |
|--------|-----------|-----------|
| Reduce instruction | vcmax/vcadd (SLIDE, EXQ0-only) | vmax/vadd (ADD, dual-issue) |
| Phase 1 bottleneck | SLIDE serialization | Load throughput (2/cyc) |
| Phase 2 bottleneck | LNEXP (vexpdif thpt=4) | Store port (1/cyc) |
| DINTLV load trick | Yes (2 rows per load) | No (1 VL = 1 row, standard NORM load) |
| Unaligned store (vstus) | Yes (scalar max/sum into UB) | No (max/sum are full VLs) |
| mem_bar needed | Yes (after vstus flush) | No (same buffer, in-place) |

### DN Fusion Template

```cpp
__VEC_SCOPE__ {
    constexpr uint16_t elemPerVL = CCE_VL / sizeof(float);
    MaskReg preg = pset_b32(PAT_ALL);
    __ubuf__ float *src_ptr = src_base;

    // Phase 1: Column max -- 4 accumulators hide vmax 5-cycle latency
    RegTensor<float> v_max0, v_max1, v_max2, v_max3;
    vlds(v_max0, src_ptr, elemPerVL, NORM, POST_UPDATE);
    vlds(v_max1, src_ptr, elemPerVL, NORM, POST_UPDATE);
    vlds(v_max2, src_ptr, elemPerVL, NORM, POST_UPDATE);
    vlds(v_max3, src_ptr, elemPerVL, NORM, POST_UPDATE);

    for (uint16_t row = 4; row < NUM_ROWS; row += 4) {
        RegTensor<float> v_row;
        vlds(v_row, src_ptr, elemPerVL, NORM, POST_UPDATE);
        vmax(v_max0, v_max0, v_row, preg, MODE_ZEROING);
        // ... repeat for v_max1, v_max2, v_max3
    }
    vmax(v_max0, v_max0, v_max1, preg, MODE_ZEROING);
    vmax(v_max2, v_max2, v_max3, preg, MODE_ZEROING);
    vmax(v_max0, v_max0, v_max2, preg, MODE_ZEROING);
    vsts(v_max0, max_ptr, 0, distNorm, preg);

    // Phase 2: exp(scale*(x-max)) + column sum
    RegTensor<float> v_scale_max;
    vmuls(v_scale_max, v_max0, scale, preg);
    RegTensor<float> v_sum0, v_sum1, v_sum2, v_sum3;
    vbr(v_sum0, 0); vbr(v_sum1, 0); vbr(v_sum2, 0); vbr(v_sum3, 0);

    src_ptr = src_base;
    __ubuf__ float *dst_ptr = src_base;
    for (uint16_t row = 0; row < NUM_ROWS; row += 4) {
        // 4x load, vmuls, vsub, vexp, vadd, store (see case study for full code)
    }
    // merge sums, store
}
```

See [FA MXFP8 DN Softmax Fusion](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md)
for the complete implementation with PMU validation.

---

## 10. Bottleneck Estimation for Fused Kernels

For each loop iteration, count instructions per FU:

```
ADD:   add_count (vadd, vsub, vmax, vmin, vcvt, vor, vsel, vcmp)
MUL:   mul_count (vmul, vmuls, vmadd)
LNEXP: lnexp_fp32 (vexp, vlog, vdiv, vexpdif, vsqrt, vrecip, vrsqrt) × 4 cyc thpt each (FP32)
        lnexp_fp16 (vexp, vdiv — FP16 variants) × 8 cyc thpt each (FP16)
        NOTE: ALL LNEXP ops have identical thpt=4 (FP32) — vexp and vexpdif are the same
SLIDE: slide_count (vcmax, vcmin, vcadd, vcgmax) — ~1 cyc throughput, EXQ0 only
LSU:   lsu_count (vlds, vsts, vstus, vstas)
```

**LNEXP throughput reminder**: ALL LNEXP instructions (`vexp`, `vlog`, `vdiv`, `vexpdif`, etc.)
have **throughput=4 for FP32** and **throughput=8 for FP16** per EXQ. `vexp` and `vexpdif` have
identical throughput. `vexpdif` saves 1 vsub/row at the cost of 2 extra latency cycles (15 vs 13).
For FP16 inputs, `vexpdif` auto-converts to FP32 (64 elem/VL, latency=16).

Dual-issue: ADD and MUL can dual-issue (one on EXQ0, one on EXQ1), so effective throughput
is 2 compute ops/cycle when using different sub-units:
`exu_cycles = max(add_cyc/2, mul_cyc/2, lnexp_fp32*4/2 + lnexp_fp16*8/2, slide_count)`
(SLIDE is EXQ0-only, no dual-issue with other SLIDE).

```
per_iter_cycles = max(exu_cycles, lsu_count)
total_cycles = per_iter_cycles * iterations + loop_overhead
```

For the softmax Phase 2 (per iteration):
- LSU: 6 loads + 4 stores = 10 cycles
- ADD: 2 vadd + 4 vcvt + 2 vor = 8 cycles
- MUL: 6 vmuls = 6 cycles
- LNEXP: 4 vexp/vexpdif × 4 cyc thpt = 16 cycles (all LNEXP ops have same thpt=4 FP32)
- SLIDE: 2 vcadd × 4 cyc = 8 cycles
- EXU total: max(8, 6) + 16 + 8 = 32 cycles
- Bottleneck: EXU (32 cycles) >> LSU (10 cycles) → LNEXP-bound

---

## 11. Common Fusion Patterns

### Element-wise Chain: TADD + TMUL + TSUB

```cpp
// PTO: 3 separate VFs
TADD(tmp, a, b);
TMUL(tmp, tmp, c);
TSUB(dst, tmp, d);

// Fused: 1 VF, 3 instructions per VL
__VEC_SCOPE__ {
    for (...) {
        vlds(va, a_ptr, n, NORM, POST_UPDATE);   // LSU
        vlds(vb, b_ptr, n, NORM, POST_UPDATE);   // LSU
        vlds(vc, c_ptr, n, NORM, POST_UPDATE);   // LSU
        vlds(vd, d_ptr, n, NORM, POST_UPDATE);   // LSU
        vadd(vtmp, va, vb, preg);                 // ADD
        vmul(vtmp, vtmp, vc, preg);               // MUL (dual-issue with next ADD)
        vsub(vdst, vtmp, vd, preg);               // ADD
        vsts(vdst, dst_ptr, n, NORM_BX, preg, POST_UPDATE);  // LSU
    }
}
```

### Reduce + Transform: TROWMAX + TROWEXPANDSUB + TEXP

See the softmax walkthrough above (Section 3).

### Convert Chain: TCVT + TMULS (Type Conversion + Scaling)

```cpp
// PTO: 2 VFs
TCVT(f32_tile, f16_tile);
TMULS(f32_tile, f32_tile, scale);

// Fused: 1 VF
__VEC_SCOPE__ {
    for (...) {
        vlds(v_f16, src, n, NORM, POST_UPDATE);
        vcvt(v_f32, v_f16, preg_b16, PART_EVEN);  // f16 → f32
        vmuls(v_f32, v_f32, scale, preg_b32);      // scale in register
        vsts(v_f32, dst, n, NORM_B32, preg_b32, POST_UPDATE);
    }
}
```

---

## 12. Evaluating Kernel Efficiency

When reviewing an existing kernel, check these indicators:

### Signs of Inefficiency
- **Multiple VFs doing the same load**: The tile is read from UB N times for N operations
  → fuse into one pass
- **Scalar instruction count > 10% of total**: Excessive address calculation
  → use POST_UPDATE
- **UB traffic >> data size**: Multiple full-tile passes
  → register-resident intermediates
- **SLIDE/LNEXP idle in some VFs**: Functional units underutilized
  → interleave across FUs

### Signs of Optimal Fusion
- **VF count matches minimum passes**: Usually 1 VF for element-wise chains, 2 for
  reduce-then-transform
- **`phy_vreg_stall` < 500 cycles**: Register pressure is manageable
- **`icache_miss` = 0**: Code fits in instruction cache
- **`simd_busy` close to `kernel_ticks`**: No wasted cycles
- **Balanced FU utilization**: No single FU > 80% of total cycles unless it's the
  inherent bottleneck (e.g., LNEXP for exp-heavy kernels)

---

## 13. Mandatory Log Collection After Every Benchmark Run

> **CRITICAL**: Collect ALL logs listed below after EVERY simulator run. The `run.sh` script
> recreates `build/` on each invocation, destroying prior logs. Save logs to a versioned
> directory (e.g., `logs_unfused_v3/`, `logs_fused_v3/`) BEFORE the next run.
> PMU data alone is NOT sufficient for proper analysis — you need instruction logs, RVEC
> pipeline dumps, summary logs, and cross-core logs to draw correct conclusions.

### Log Collection Script

After every simulator run, copy ALL of the following from `build/` into a saved directory:

**Summary & Scalar PMU (always available)**:
- `core0_summary_log` — kernel_ticks, per-unit busy cycles, completion status
- `core0.veccore{0,1}_su_perf_summary_log` — scalar stalls, busy cycles, MTE2/MTE3
- `core0.cubecore0_su_perf_summary_log` — cube scalar stalls

**PMU Counters (require `perf_event_log = true`)**:
- `0.core0.veccore{0,1}.perf_pmu.log` — 200+ counters total
- `0.core0.veccore{0,1}.perf_pmu_per_vf.log` — same counters per VF block

**Instruction Logs (require `file_print_level ≤ 1`)**:
- `core0.veccore{0,1}.instr_log.dump` — retirement log, VF timing (`vf_real_execute_time`)
- `core0.veccore{0,1}.instr_popped_log.dump` — dispatch log
- `core0.cubecore0.instr_log.dump` — cube retirement
- `core0.cubecore0.instr_popped_log.dump` — cube dispatch

**RVEC Pipeline Dumps (AIV, require `file_print_level ≤ 1`)**:
- `core0.veccore{0,1}.rvec.EXU.dump` — per-instruction start/retire, sub-unit
- `core0.veccore{0,1}.rvec.ISU.dump` — issue timing, queue occupancy
- `core0.veccore{0,1}.rvec.LSU.dump` — load/store UB access, bank conflicts
- `core0.veccore{0,1}.rvec.GSU.dump` — gather/scatter bank-conflict analysis
- `core0.veccore{0,1}.rvec.ASU.dump` — scalar unit instructions
- `core0.veccore{0,1}.rvec.IDU.dump` — dispatch decisions
- `core0.veccore{0,1}.rvec.OOO.dump` — register renaming, vreg/preg availability
- `core0.veccore{0,1}.rvec.simd.ifu.dump` — fetch, hardware loops
- `core0.veccore{0,1}.rvec.simd.isu.STALL.dump` — stall reasons per cycle
- `core0.veccore{0,1}.rvec.simd.isu.PERF.dump` — ISU performance counters
- `core0.veccore{0,1}.rvec.simd.depmgr.dump` — RAW/WAW dependency tracking
- `core0.veccore{0,1}.rvec.simd.idu.TRACE.dump` — per-cycle dispatch trace

**Cross-Core & Memory**:
- `core0.ssb.wr_log.dump` — Vec→Cube SSBUF writes
- `core0.ssb.rd_log.dump` — Cube reading SSBUF
- `core0.biu.bwif.wr_log.dump` — GM buffer data

**AIC (Cube) Logs**:
- `core0.cubecore0.cube.dump` — matmul timing
- `core0.cubecore0.mte.dump` — L1→L0 transfer timing
- `core0.cubecore0.fixp.dump` — L0C→OUT conversion
- `core0.cubecore0.ccu.dump` — command scheduling
- `core0.cubecore0.cube_log.dump` — cube operation log
- `core0.cubecore0.ccu.cube_issque.dump` — cube issue queue
- `core0.cubecore0.ccu.fixp_issque.dump` — fixp issue queue

**UB Access Logs**:
- `core0.veccore{0,1}.ub.rd_log.dump` — UB read access patterns
- `core0.veccore{0,1}.ub.wr_log.dump` — UB write access patterns

**Profiling & Timeline**:
- `profile_aiv_log0.toml` — AIV profiling data
- `profile_stream_log0.toml` — stream profiling data
- `stars_log0.dump` — coarse timeline

### Analysis Order (from [log-analysis.md](../performance/log-analysis.md))

1. `core0_summary_log` → identify long pole by sub-core (kernel_ticks, busy cycles)
2. `*_su_perf_summary_log` → stall breakdown (scalar_wait_sync, bar_all, payloadQ)
3. `perf_pmu_per_vf.log` → per-VF cycle breakdown, identify which VFs are bottlenecks
4. `instr_log.dump` → VF lines with `vf_real_execute_time` for accurate per-VF latency
5. `rvec.simd.isu.STALL.dump` → specific stall reasons per cycle
6. `rvec.EXU.dump` → per-instruction FU allocation and timing
7. `rvec.OOO.dump` → register pressure (`vreg_avail`, `preg_avail`)
8. Cross-core logs as needed for AIC/AIV overlap analysis

See [Log Analysis Guide](../performance/log-analysis.md) and
[VF Latency Extraction](../performance/vf-latency.md) for full methodology.

---

## 14. Iterative Optimization Loop (Post-Correctness)

> After the fused kernel passes correctness, the work is NOT done. The goal is to achieve
> the **best possible end-to-end latency**. This requires a systematic iterative process.

### The Optimization Loop

```
┌─────────────────────────────────────────────────────────────────────────┐
│  CORRECTNESS PASSED                                                      │
│                                                                          │
│  ┌─────────────┐     ┌──────────────┐     ┌────────────────────┐       │
│  │ 1. Collect  │────▶│ 2. Bottleneck│────▶│ 3. Root Cause      │       │
│  │    ALL logs │     │    Analysis  │     │    Identification  │       │
│  └─────────────┘     └──────────────┘     └────────────────────┘       │
│         ▲                                           │                    │
│         │                                           ▼                    │
│  ┌──────┴──────┐     ┌──────────────┐     ┌────────────────────┐       │
│  │ 6. Test &   │◀────│ 5. Implement │◀────│ 4. Design Fix      │       │
│  │    Verify   │     │    Change    │     │    (Arch-Aware)    │       │
│  └─────────────┘     └──────────────┘     └────────────────────┘       │
│         │                                                                │
│         ▼                                                                │
│  ┌─────────────┐     ┌──────────────┐                                  │
│  │ 7. Document │────▶│ 8. Update    │                                  │
│  │    Lessons  │     │    Skills    │                                  │
│  └─────────────┘     └──────────────┘                                  │
└─────────────────────────────────────────────────────────────────────────┘
```

### Step 1: Collect ALL Logs

Follow Section 13 exactly. Save to a versioned directory before the next run.

### Step 2: Bottleneck Analysis (Hierarchical)

Use a **hierarchical** approach — start broad, then zoom in:

**Level 1 — System bottleneck** (which sub-core is the long pole?):
- Read `core0_summary_log`: compare veccore0/1 kernel_ticks vs cubecore0 kernel_ticks
- If veccore > cubecore: AIV is the bottleneck → focus on vector optimization
- If cubecore > veccore: AIC is the bottleneck → focus on matmul/MTE optimization

**Level 2 — Pipe bottleneck** (within the long-pole sub-core):
- Read `*_su_perf_summary_log`: which stall dominates?
  - `simd_busy` → compute-bound (dig into FU breakdown)
  - `scalar_wait_sync_stall` → sync-bound (reduce wait_flags)
  - `bar_all_stall` → cross-pipe sync (pipeline balance issue)
  - `mte2/mte3_busy` → memory-bound (UB traffic or GM bandwidth)

**Level 3 — VF bottleneck** (which VF is the hotspot?):
- Read `perf_pmu_per_vf.log`: identify the VF with highest cycle count
- Read `instr_log.dump`: find `vf_real_execute_time` for each VF

**Level 4 — Instruction bottleneck** (within the hot VF):
- Read `rvec.EXU.dump`: per-instruction start/retire, identify pipeline bubbles
- Read `rvec.simd.isu.STALL.dump`: specific stall reasons per cycle
- Read `rvec.OOO.dump`: `vreg_avail`/`preg_avail` — register pressure?
- Read `rvec.LSU.dump`: UB bank conflicts?

**Prioritize logs by level.** Only dig into Level 4 logs after Levels 1-3 have narrowed
the problem. If Level 2 clearly shows `sync_stall` dominates, there is no need to analyze
per-instruction EXU timing — fix the sync first.

### Step 3: Root Cause Identification

Based on bottleneck level, identify the **architectural limitation**:

| Bottleneck | Common Root Causes | Architectural Constraint |
|------------|-------------------|--------------------------|
| LNEXP-bound | Too many LNEXP ops (all thpt=4 FP32, thpt=8 FP16) | 1 LNEXP sub-unit per EXQ, 4-cycle (FP32) or 8-cycle (FP16) throughput |
| SLIDE-bound | Cross-lane reduces in tight loop | SLIDE is EXQ0-only, no dual-issue |
| LSU-bound | Too many loads per iteration | 2 load ports, but 1 store port |
| Register pressure | Too many live intermediates | 64 physical VREGs, OOO window limited |
| Sync overhead | Too many mem_bar or wait_flag | Pipeline flush on barrier |
| VF overhead | Too many small VFs | ~30-50 cycles entry/exit per VF |
| Icache miss | Fused code too large | 32KB icache, ~8K instructions |

### Step 4: Design Fix (Architecture-Aware)

Look for **alternative patterns** that solve the bottleneck while maintaining correctness.
At this stage, re-read ALL relevant skills:

- If LNEXP-bound: Can you use `vmuls + vsub + vexp` instead of `vexpdif`?
  → Read [Instruction Families](instruction-families.md) for alternatives
- If register-bound: Can you split the loop or reduce unroll factor?
  → Read [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md) §OOO
- If sync-bound: Can you overlap compute with the wait?
  → Read [VF Kernel Guide](vf-kernel-guide.md), [Pipeline Reconstruction](../performance/pipeline-reconstruction.md)
- If LSU-bound: Can you use different dist modes or reduce stores?
  → Read [Load Dist Modes](load-dist-modes.md), [Store Dist Modes](store-dist-modes.md)

**Look for patterns not yet documented**: If no existing pattern solves the issue,
you may need to invent a new one. Document it as a new case study.

### Step 5: Implement Change

Write the optimized code, referring to:
- [VPTO Intrinsic Mapping](../pto-isa/a5_intrinsic/vpto_intrinsic_mapping.md) for exact signatures
- `__clang_cce_vector_intrinsics.h` for the function interface
- ALL relevant pattern guides for the specific operations being changed

### Step 6: Test & Verify

- Run the modified kernel and verify **correctness first** (against golden + Python ref)
- If correctness fails: use [Testcase Debugger](../debugging/testcase-debugger.md) workflow
- If correctness passes: collect logs and compare against previous iteration

### Step 7: Document Lessons Learned

For EVERY optimization iteration, record:
- What was the bottleneck (with PMU evidence)
- What was tried (with architectural reasoning)
- What was the result (before/after cycle counts)
- Why it worked or didn't work
- New architectural insights gained

Add this to `performance/case-studies/<kernel-name>-optimization-log.md`.

### Step 8: Update Skills

If the optimization revealed a pattern or insight not captured in the existing skills:
- Update the relevant `.md` files in `case-writing/`, `architecture/`, or `performance/`
- Add a new pattern guide if a new technique was invented
- Update this VF fusion guide if the workflow itself needs refinement
- Update the reference table (Section 15) with any new relevant documents

**The loop continues** until:
- Actual performance ≥ 90% of theoretical roofline, OR
- The remaining gap is due to a hardware limitation that cannot be worked around in software

### Step 9: Always Measure BOTH VF-Local and Whole-Program Ticks

Two independent quantities matter, and they can move in opposite directions:

| Quantity | Where to read | What it reflects |
|---|---|---|
| **VF-local ticks** | `0.core0.veccore*.perf_pmu_per_vf.log` → `kernel total ticks` | the fused `__VEC_SCOPE__` window |
| **Whole-program ticks** | `core0_summary_log` → `kernel total ticks` per core | the entire `kernel_run()` from launch to end-flag |

**Why this matters.** A common failure mode of "deeper unroll" optimisations
is to shrink the VF window by a few percent while shifting downstream
events (MTE3 publish, cube wake, inter-tile sync) by tens to hundreds of
cycles, regressing the whole program even though the VF "won".  The
**FA4 Opus Fusion case (iter 1 → iter 2)** is a worked example: VF1
shrank by 13 cyc (−1.8 %), every in-VF PMU counter improved by 2–6.5 %,
yet cubecore0 / veccore0 / veccore1 all **regressed by a uniform +200
cyc** — confirmed deterministic by re-running iter 1 bit-identically.
See [FA4 FP16 DN Softmax Opus Fusion §8.3–§8.5](../performance/case-studies/fa4-fp16-dn-softmax-opus-fusion.md).

**Operational rule.** Every iteration report must include a comparison
table with **both** columns:

```
| Iter | VF1 ticks | cube ticks | vec0 ticks | vec1 ticks | Δ VF | Δ vec0 |
|---|---:|---:|---:|---:|---:|---:|
| iter 1 | 729 | 9416 | 10215 | 10114 | (baseline) | (baseline) |
| iter 2 | 716 | 9618 | 10418 | 10318 | −13 (-1.8%) | +203 (+2.0%) |
```

A "net positive" optimisation must show both Δ columns either negative
or at least not worse than ±0.5 % of baseline.

### Step 10: Cautionary Pattern — Inner-Loop Unroll Depth

The intuition "more unroll = more ILP = better" breaks at three points:

1. **Vreg-rename saturation.** Once `c_cycle_phy_vreg_stall` is already at
   60–70 % of the VF, further unroll only deepens the wait without freeing
   new physical regs. The phy-regfile is fixed at ~64 vregs, and each
   in-flight unrolled iter holds ~6–10 vregs live in steady state. Beyond
   4-deep unroll, you're trading rename pressure for issue pressure.

2. **Pipe-latency precision matters.** A roofline calculated under
   `L_pipe ≈ N` is only accurate when `N` is measured, not assumed. The
   FA4 case predicted ~128 cyc savings from 4-row unroll using
   `L_vdintlv ≈ 5` cyc; measured savings were ~13 cyc. The most likely
   reconciliation is `L_vdintlv ≈ 10–15` cyc. **Microbench pipe latency
   before committing to unroll depth**: a 1-line loop of `vdintlv → vsstb`
   with rdy-time delta in the per-VF log will reveal the true number.

3. **VF-end ⇒ downstream-event sched can shift.** The same code that runs
   13 cyc faster inside the VF may trigger MTE3 wake / cube wake / sync
   events at a different absolute time, blocking on a different
   downstream flag. **Use `instr_log.dump` event-trace correlation** —
   busy-cycle counters won't show this kind of regression.

**Practical default.** Start with the **smallest unroll that fits the
critical RAW chain**. Measure. Only increase unroll if the RAW-related
PMU counter (`c_cycle_shq_st_src_not_ready_all` or `c_cycle_phy_vreg_stall`)
shows a clear ratio over the VF (>50 %). After each step, run the Step 9
two-column comparison.

### Step 11: Hard Rule — Never Chain POST_UPDATE On The Same Pointer

Inside a `__VEC_SCOPE__` inner loop, **every POST_UPDATE-bearing
instruction must own its own scalar pointer.** Two `vlds(..., src_ptr, ...,
POST_UPDATE)` back-to-back through the *same* `src_ptr` create a scalar
Read-After-Write hazard at the Address Generation Stage (AGS), serialising
the LSU front-end on the pointer rather than on the vector pipe.

**Diagnostic signature** — `c_cycle_idu_ports_stall.asu` jumps from
single-digits to hundreds. `c_cycle_idu_not_disp.vec_stall` rises in
proportion. LSU busy% remains *low* relative to the expected throughput.

**Mandatory fix.** For an unroll-by-K body, declare K independent pointers,
each pre-offset by k × VL_in_elements from the buffer base, and each
POST_UPDATEd by the **full loop step** (= K × per-iter stride). Same rule
applies on the store side.

```cpp
// FORBIDDEN inside the loop (AGS RAW chain):
for (...) {
    vlds(v0, src_ptr, VL, NORM, POST_UPDATE);
    vlds(v1, src_ptr, VL, NORM, POST_UPDATE);   // RAW on src_ptr
    vlds(v2, src_ptr, VL, NORM, POST_UPDATE);   // RAW
    vlds(v3, src_ptr, VL, NORM, POST_UPDATE);   // RAW
}

// REQUIRED — one pointer per unrolled lane:
__ubuf__ float *p0 = base + 0 * VL;
__ubuf__ float *p1 = base + 1 * VL;
__ubuf__ float *p2 = base + 2 * VL;
__ubuf__ float *p3 = base + 3 * VL;
for (...) {
    vlds(v0, p0, 4*VL, NORM, POST_UPDATE);
    vlds(v1, p1, 4*VL, NORM, POST_UPDATE);
    vlds(v2, p2, 4*VL, NORM, POST_UPDATE);
    vlds(v3, p3, 4*VL, NORM, POST_UPDATE);
}
```

Measured impact (FA4 FP16 softmax, U=4): `idu_ports_stall.asu` collapsed
from ~480 cyc (iter 1, chained) to **14 cyc** (iter 3, split).

See [post-update-and-fusion-tradeoffs.md §5](post-update-and-fusion-tradeoffs.md#5-critical-never-chain-post_update-on-the-same-pointer-in-a-loop) for
the formal treatment.

### Step 12: Hard Rule — Static Predicates, Peeled Init, No `if`

These three sub-rules are independent but all routinely missed by
first-pass implementations of a fused kernel.

**12a. Static pregs.** All `pset_b*(PAT_ALL)` and constexpr `plt_b*` calls
**must** be hoisted to the very top of `__VEC_SCOPE__` and referenced
read-only inside the loop. Building a predicate inside the inner loop
spends SLIDE-pipe cycles on a loop-invariant value.

**12b. Peel iter 0 to avoid `vbr` init.** When you would have written
`vbr(acc, 0)` to initialise a reduction accumulator, instead **peel the
first iteration** and write the first computed value directly into the
accumulator. For an N-iter, K-unrolled phase this saves:

- K × `vbr` cycles (typically 1 cyc/each on ADD pipe), plus
- K × wasted reduction-against-zero (`vmax(acc, acc, x)` with `acc = 0`
  is just `acc ← x`, or `vadd(sum, sum, e)` with `sum = 0` is just `sum
  ← e`), plus
- For `vmax` specifically, it also **fixes a silent correctness bug**:
  `vbr(max, 0); vmax(max, max, x)` would clamp negative inputs to 0,
  giving a wrong column-max. Peeling gives the true max over the full
  input domain.

```cpp
// FORBIDDEN — wasted vbr + wasted iter-0 reduction + silent bug for vmax
vbr(acc, 0);
for (uint16_t i = 0; i < N; ++i) {
    vlds(v, src_p, stride, NORM, POST_UPDATE);
    vmax(acc, acc, v, preg);   // iter 0: max(0, v) — wrong for v < 0
}

// REQUIRED — peeled iter 0, no vbr
vlds(acc, src_p, stride, NORM, POST_UPDATE);   // iter 0
for (uint16_t i = 0; i < N - 1; ++i) {
    vlds(v, src_p, stride, NORM, POST_UPDATE);
    vmax(acc, acc, v, preg);   // iters 1..N-1
}
```

**12c. No `if` inside `__VEC_SCOPE__`.** A scalar `if` inside the vec
inner loop spends scalar dispatch cycles **every iter** on a condition
the architecture should not be asked to re-evaluate, and forces the
register allocator to reason across both arms. The most common offender
is round-robin accumulator updates:

```cpp
// FORBIDDEN — round-robin via scalar if
for (uint16_t r = 0; r < N; ++r) {
    // ...
    if ((r & 1u) == 0u) { vadd(sum0, ...); vadd(sum1, ...); }
    else                { vadd(sum2, ...); vadd(sum3, ...); }
}

// REQUIRED — unroll the loop so every iter touches every stream
for (uint16_t r2 = 0; r2 < N/2; ++r2) {
    // ... vexpdif into v_exp0/1 (iter "even") and v_exp2/3 (iter "odd") ...
    vadd(sum0, sum0, v_exp0, preg);
    vadd(sum1, sum1, v_exp1, preg);
    vadd(sum2, sum2, v_exp2, preg);
    vadd(sum3, sum3, v_exp3, preg);
}
```

**Rule of thumb**: `#sum-streams == unroll factor`. If you have more
sum streams than the unroll touches per iter, your unroll is wrong, not
the streams. If you have fewer, you have an unnecessary RAW chain on the
single stream.

Companion treatment with code: [post-update-and-fusion-tradeoffs.md §§6–8](post-update-and-fusion-tradeoffs.md#6-critical-static-predicates--build-them-once-outside-the-loop).

### Step 13: Hard Rule — Unroll Sweet-Spot Sweep, Decided E2E

Picking unroll-K **must** be done empirically by sweeping K ∈ {1, 2, 4, 8, …}
and selecting the K that minimises **whole-program** ticks (max over all
cores of `kernel total ticks` from `core0_summary_log`). Never decide
unroll from the VF-local ticks alone.

**Why E2E and not VF.** A larger unroll typically:
- Reduces in-VF ticks by 10–30 cyc (good).
- Increases OOO-rename pressure → `c_cycle_phy_vreg_stall` rises (bad,
  scales with K).
- Grows binary size → I-cache miss risk (bad).
- Shifts the *time-of-end* of the VF → different inter-VF event-flag
  ordering → may slow a downstream core that had been waiting on the
  fused producer (bad).

The FA4-FP16 softmax case worked example:

| Iter | U | VF1 ticks | cube ticks | vec0 ticks | vec1 ticks | phy_vreg_stall | asu stall |
|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| iter 1 | 2 (chained ptr, vbr) | 729 | 9416 | 10215 | 10114 | (n/a) | ~480 |
| iter 2 | 4 (chained ptr, vbr) | 716 | 9618 | 10418 | 10318 | (n/a) | ~480 |
| iter 3-U4 | 4 (indep ptr, peeled) | 697 | 9374 | 10073 | 10172 | 467 | 14 |
| iter 3-U2 | 2 (indep ptr, peeled) | *TBD* | *TBD* | *TBD* | *TBD* | *TBD* | *TBD* |

iter 3-U4 collapsed `asu` from 480 → 14 (fixing the AGS RAW chain) but
exposed a new bottleneck (`phy_vreg_stall = 467`) which suggests U=2 may
recover that without losing the AGS win. **The sweep is the only way to
tell.** A roofline-only argument would have picked U=4; the data says U
must be searched.

**Practical sweep recipe**:
1. Implement the lowest-feasible unroll K = K_min (often 2).
2. Build, run, capture: VF ticks, all core kernel-ticks, all core
   system-ticks, `c_cycle_phy_vreg_stall`, `c_cycle_idu_ports_stall.asu`,
   `c_slot_idu_not_disp.vec_stall`.
3. Double K and repeat. Stop when either (a) `phy_vreg_stall` exceeds
   ~30 % of the VF, or (b) the slowest-core kernel-tick stops improving.
4. Pick the K with the **smallest slowest-core kernel-tick**, breaking
   ties with the smaller VF.

---

## 15. Context Freshness: Skill Reference Table

> **CRITICAL**: At EVERY stage of the fusion workflow, re-read the relevant skills.
> DO NOT rely on cached knowledge. The table below maps each workflow stage to the
> exact documents that MUST be consulted.

### Architecture & Pipeline

| Document | Path | When to Read |
|----------|------|-------------|
| A5 Core Architecture | `architecture/a5-core.md` | Before starting; when planning UB layout |
| A5 Vector Pipeline | `architecture/a5-vector-pipeline.md` | Before starting; when analyzing FU utilization |
| ISA Reference | `architecture/isa-reference.md` | When reading rvec_pv.dump instruction mnemonics |
| A5 Vector Throughput | `pto-isa/architecture/a5-vector-throughput.md` | When doing instruction cost analysis |
| A5 VLD Latency | `pto-isa/architecture/a5_vld_latency_report.md` | When analyzing load latency bottlenecks |
| Memory Model | `pto-isa/architecture/memory-model.md` | When reasoning about barriers and ordering |

### Case-Writing Patterns (ALL must be consulted for each fusion)

| Document | Path | When to Read |
|----------|------|-------------|
| Instruction Families | `case-writing/instruction-families.md` | Instruction cost analysis (Phase C) |
| Load Dist Modes | `case-writing/load-dist-modes.md` | Any VLD instruction (every fusion) |
| Store Dist Modes | `case-writing/store-dist-modes.md` | Any VST instruction (every fusion) |
| POST_UPDATE Tradeoffs | `case-writing/post-update-and-fusion-tradeoffs.md` | Loop pointer management |
| Reduce Patterns | `case-writing/reduce-patterns.md` | Any row/column reduce (vcmax, vcadd, vmax, vadd) |
| Convert Patterns | `case-writing/convert-patterns.md` | Any type conversion (vcvt, vor) |
| Predicate Patterns | `case-writing/predicate-patterns.md` | Any predicate setup or conditional |
| Broadcast/Duplicate | `case-writing/broadcast-duplicate-patterns.md` | BRC loads, vbr, duplicate patterns |
| Compare/Select | `case-writing/compare-select-patterns.md` | vcmp, vsel, conditional operations |
| Intlv/Dintlv | `case-writing/intlv-dintlv-patterns.md` | DINTLV loads, interleave patterns |
| Sort Patterns | `case-writing/sort-patterns.md` | Any sorting/ranking operations |
| Index Generation | `case-writing/index-generation-patterns.md` | Index computation in registers |
| Strided/Unaligned | `case-writing/strided-unaligned-access.md` | Unaligned access patterns (vstus/vldu) |
| ND→NZ Patterns | `case-writing/nd-to-nz-patterns.md` | VSSTB, NZ+1 bank conflict avoidance, hand-fused TMOV |
| Squeeze Patterns | `case-writing/squeeze-patterns.md` | VSQZ stream compaction, SQZN→vstus chain |
| VF Kernel Guide | `case-writing/vf-kernel-guide.md` | VF structure, sync, testcase integration |

### Performance & Analysis

| Document | Path | When to Read |
|----------|------|-------------|
| Performance Prediction | `performance/prediction.md` | Theoretical roofline computation |
| Log Analysis Guide | `performance/log-analysis.md` | Every time you analyze logs |
| VF Latency Extraction | `performance/vf-latency.md` | Per-VF timing analysis |
| Pipeline Reconstruction | `performance/pipeline-reconstruction.md` | Timeline-based analysis |
| Msprof Profiling | `performance/msprof-simulator-profiling.md` | Profiling with msprof tool |

### Case Studies (Read for patterns and insights)

| Document | Path | When to Read |
|----------|------|-------------|
| FA Softmax Fusion (ND) | `performance/case-studies/fa-softmax-fusion.md` | Row-reduce fusion reference |
| FA MXFP8 DN Softmax | `performance/case-studies/fa-mxfp8-dn-softmax-fusion.md` | Column-reduce fusion, VF-only vs loop fusion |
| FA Pipeline Bottleneck | `performance/case-studies/fa-pipeline-bottleneck.md` | AIC/AIV pipeline overlap analysis |
| FA DN Layout Migration | `performance/case-studies/fa-mxfp8-dn-layout-migration.md` | DN layout handling |
| EXU FU Interaction | `performance/case-studies/exu-fu-interaction-bench.md` | FU dual-issue behavior |
| TADD Benchmark Sweep | `performance/case-studies/tadd-benchmark-sweep.md` | Simple baseline benchmark |

### Debugging & Correctness

| Document | Path | When to Read |
|----------|------|-------------|
| Testcase Debugger | `debugging/testcase-debugger.md` | When correctness fails |
| Debugger Workflow | `workflows/debugger.md` | When correctness fails |
| UB Predicate Debugging | `debugging/ub-predicate-debugging.md` | Predicate-related bugs |
| SSBUF Debug | `debugging/ssbuf-debug.md` | Cross-core communication bugs |

### Intrinsics & ISA Reference

| Document | Path | When to Read |
|----------|------|-------------|
| VPTO Intrinsic Mapping | `pto-isa/a5_intrinsic/vpto_intrinsic_mapping.md` | Writing CCE code — exact function signatures |
| VPTO Use Cases | `pto-isa/a5_intrinsic/vpto-use-cases.md` | Usage examples of intrinsics |
| TQuant MXFP8 | `pto-isa/instructions/tquant-mxfp8.md` | Quantization fusion patterns |
| TLOAD | `pto-isa/instructions/tload.md` | Data movement to L1 |
| Vec Intrinsics Header | `__clang_cce_vector_intrinsics.h` (CANN tools/bisheng_compiler/lib/clang/) | ALWAYS for exact function interface |

### Testing & Simulation

| Document | Path | When to Read |
|----------|------|-------------|
| NPU Sim Guide | `pto-isa/testing/npu-sim.md` | Running on simulator |
| CPU Sim Guide | `pto-isa/testing/cpu-sim.md` | Quick functional validation |
| Testing Skill | `pto-isa/testing/skill.md` | Test infrastructure |
| ISA Throughput Measurement | `pto-isa/verification/pto-isa-throughput-st-measurement-SKILL.md` | Microbenchmarking |

### External References

| Document | Path | When to Read |
|----------|------|-------------|
| Flash Atten MXFP8 Analysis | `/home/omar/work/huawei/csjlchen/pto-isa/kernels/manual/a5/flash_atten_mxfp8/fa-mxfp8-dn-softmax-fusion.md` | Deep log analysis patterns, PMU interpretation |
| Flash Atten Fused vs Unfused | `/home/omar/work/huawei/csjlchen/pto-isa/kernels/manual/a5/flash_atten_mxfp8/fa-fused-vs-unfused.md` | Before/after fusion comparison methodology |

---

## 16. End-to-End Workflow Summary

The complete VF fusion workflow is an **iterative loop** with two major phases:

### Phase I: Correctness (Sections 5-7, Phases A-D of Checklist)

```
1. Read ALL prerequisites (architecture, pipeline, ISA, case studies)
2. Semantic verification:
   a. Run unfused PTO case
   b. Write Python reference FROM SCRATCH (NEVER copy nearby scripts)
   c. Cross-validate Python vs simulator output
   d. Document mathematical model + theoretical roofline
3. Analyze dependencies → decide loop fusion vs VF-only fusion
4. Instruction cost analysis (evaluate ALL alternatives)
5. Write fused CCE code (referring to intrinsic headers + pattern guides at each step)
6. Test for correctness
7. If FAIL → use debugger + log analysis skills → fix → re-test
8. If PASS → proceed to Phase II
```

### Phase II: Performance Optimization (Section 14)

```
1. Collect ALL logs
2. Hierarchical bottleneck analysis (system → pipe → VF → instruction)
3. Identify root cause (architectural limitation)
4. Design fix (re-read all relevant skills for alternatives)
5. Implement optimized code
6. Test correctness (MUST pass before performance analysis)
7. Compare performance vs previous iteration + theoretical roofline
8. Document lessons learned → update case studies → update skills
9. If efficiency < 90% of roofline AND improvement possible → loop back to step 1
10. If at roofline OR hardware-limited → declare done, final documentation
```

### Key Principle: Keep Context Fresh

At **every** step, re-read the specific skills relevant to that step (see Section 15).
Never assume you remember the details correctly. The patterns, constraints, and edge
cases are too numerous to hold in working memory. Prioritize:

1. For **understanding**: Architecture + ISA docs
2. For **writing code**: Pattern guides + intrinsic mapping
3. For **debugging**: Debugger skill + log analysis + relevant case studies
4. For **optimization**: Performance prediction + pipeline reconstruction + case studies

---

## Related Documents

→ [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) — POST_UPDATE mechanics
→ [vf-kernel-guide.md](vf-kernel-guide.md) — VF kernel anatomy, sync, testcase integration
→ [instruction-families.md](instruction-families.md) — Complete FU/throughput/latency reference
→ [convert-patterns.md](convert-patterns.md) — VCVT patterns for inline type conversion
→ [reduce-patterns.md](reduce-patterns.md) — Reduce instruction pipeline characteristics
→ [../performance/prediction.md](../performance/prediction.md) — Roofline model for cycle estimation
→ [../performance/case-studies/fa-softmax-fusion.md](../performance/case-studies/fa-softmax-fusion.md) —
  ND softmax fusion analysis (66% SIMD reduction)
→ [../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md) —
  DN softmax fusion analysis (4.3x softmax speedup, vexp vs vexpdif cost analysis)
→ [../performance/case-studies/fa-pipeline-bottleneck.md](../performance/case-studies/fa-pipeline-bottleneck.md) —
  AIC/AIV pipeline analysis for Flash Attention
→ Compiler header: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
  for exact instruction signatures
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) — §4 (VF/VLOOP split-and-fusion 3-level hierarchy, per-op-pair decision) consolidates this doc's §6; §2/§3 expand Steps 10/13 (unroll); §5/§7 expand Steps 11/12
