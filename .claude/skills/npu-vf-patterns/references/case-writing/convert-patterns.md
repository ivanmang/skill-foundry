# Type Conversion Patterns on A5 — VCVT

Type conversion (`vcvt`) is one of the most complex instruction families. The right
conversion strategy depends on source/destination types, whether narrowing or widening,
the number of output channels, and performance constraints.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)

---

## VCVT Families

The hardware has four conversion families based on source/destination domain:

| Family | Builtin Prefix | Direction | Example |
|--------|---------------|-----------|---------|
| VCVTFF | `vcvtff` | Float → Float | f32→f16, f16→bf16, f32→fp8 |
| VCVTFI | `vcvtfi` | Float → Int | f32→s32, f16→s8, f32→u8 |
| VCVTIF | `vcvtif` | Int → Float | s32→f32, u8→f16, s16→f32 |
| VCVTII | `vcvtii` | Int → Int | u16→u8, s32→s16, u8→u32 |

All use the `vcvt` CCE intrinsic name. The compiler dispatches to the appropriate hardware
family based on input/output types.

---

## Parameters

### Part (Channel Selection)

When narrowing (e.g., f32→f16), one VL of B32 produces half a VL of B16. To fill a
complete B16 output, two `vcvt` calls are needed — one for EVEN lanes, one for ODD:

| Parameter | Meaning | When Used |
|-----------|---------|-----------|
| `PART_EVEN` | Output goes to even-indexed positions | Narrowing 2:1 (B32→B16, B16→B8) |
| `PART_ODD` | Output goes to odd-indexed positions | Second half of narrowing 2:1 |
| `PART_P0` | Output to positions 0,4,8,... (every 4th) | Narrowing 4:1 (B32→B8) |
| `PART_P1` | Output to positions 1,5,9,... | Second quarter of 4:1 |
| `PART_P2` | Output to positions 2,6,10,... | Third quarter of 4:1 |
| `PART_P3` | Output to positions 3,7,11,... | Fourth quarter of 4:1 |

For **widening** (B16→B32), `PART_EVEN` selects even-indexed source elements.

### Rounding

| Mode | Meaning | Typical Use |
|------|---------|-------------|
| `ROUND_R` | Round to nearest, ties to even (IEEE 754) | Default for most conversions |
| `ROUND_A` | Round away from zero | Hifloat8 conversions |
| `ROUND_Z` | Round toward zero (truncate) | Integer remainder/fmod |
| `ROUND_F` | Round toward negative infinity (floor) | |
| `ROUND_C` | Round toward positive infinity (ceiling) | |
| `ROUND_O` | Round to odd | f32→f16 specific paths |
| `ROUND_H` | Half-round (truncate with sticky) | |

### Saturation

| Mode | Meaning |
|------|---------|
| `RS_ENABLE` | Clamp to destination range (no overflow) |
| `RS_DISABLE` | No saturation (wrap/truncate on overflow) |

### Mode (v3101 Limitation)

On NPU_ARCH 3101, `MODE_ZEROING` is available (inactive lanes become zero). There is
**no hardware merge mode** — to merge results from two `vcvt` calls (EVEN + ODD), use
`vor` to combine them manually.

**What `MODE_MERGING` really costs (compiler headers, CANN 9.1 / 9.2; A5 probe 2026-11-26).** It is native
in exactly one place: the 7-argument convert on A6 (`vcvt(dst, src, mask, round, sat, PART_*, MODE_MERGING)`,
"for DAV_920R1"). On A5 that convert refuses the mode. For every other op — `vadd`, `vmax`, `vmin`, `vsub`,
`vmul`, `vand`, `vor`, `vabs`, `vadds`, `vmuls`, … — the header itself writes the op into a temporary and adds
one select, on A5 (a masked move that the log shows as `VSEL`) and on A6 (`vsel`). Count one instruction for it.
Exception: `vdup` with a scalar is one `VDUPS` on A5 (measured; on A6 not verified here). The 5-argument
`vfcvt(dst, src, round, part, mode)` is software-merged on both (convert + mask + select on A5).
The table below is about the 7-argument form. Details and the estimator keys:
[../performance/lowering-search/arch-paths.md](../performance/lowering-search/arch-paths.md) §5b.

---

## Conversion Patterns

### Pattern 1: Narrowing 2:1 — `vcvt EVEN/ODD + vor` (Most Common)

**f32 → f16** (the canonical narrowing pattern):

```cpp
// Two B32 halves (from DINTLV load) → one merged B16 vector
vlds(v_even, v_odd, src, cols, DINTLV_B32, POST_UPDATE);

vcvt(v_f16_even, v_even, preg_b32, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);
vcvt(v_f16_odd,  v_odd,  preg_b32, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);
vor(v_merged, v_f16_even, v_f16_odd, preg_b16, MODE_ZEROING);

vsts(v_merged, dst, cols, NORM_B16, preg_b16, POST_UPDATE);
```

**Why DINTLV + EVEN/ODD**: A B32 VL holds 64 elements. After `vcvt PART_EVEN`, the 64
f16 values land at even positions (0,2,4,...) of a B16 register. `vcvt PART_ODD` from the
second B32 source fills odd positions (1,3,5,...). `vor` combines them into a dense B16 VL.

**Instruction count**: 2× `vcvt` + 1× `vor` = 3 instructions (all ADD sub-unit, dual-issue)

→ Real usage: `exu_softmax_bench_kernel.cpp` lines 155–161, `TCvt.hpp` `cast32to16`,
  `TRem.hpp`, `TFMod.hpp`, `TPow.hpp`.

**Evaluated efficiency**: This is the **optimal** pattern for f32→f16. The DINTLV load
naturally splits even/odd rows, the two `vcvt` calls can pipeline through the ADD unit,
and `vor` is a single-cycle merge. Total: 3 ADD-unit cycles per output VL (dual-issue
compatible with MUL/LNEXP).

### Pattern 2: Widening 1:2 — `vcvt PART_EVEN` (Simple)

**f16 → f32**:

```cpp
vlds(v_f16, src, cols, NORM, POST_UPDATE);
vcvt(v_f32, v_f16, preg_b16, PART_EVEN);  // even elements → f32
vsts(v_f32, dst, cols_f32, NORM_B32, preg_b32, POST_UPDATE);
```

Each B16 VL (128 elements) expands to 2 B32 VLs (64 elements each). If you need both
halves, use `PART_EVEN` then `PART_ODD` (or load with `UNPK_B16` which duplicates the
half-VL and access even/odd separately).

→ Real usage: `TPow.hpp` `LoadSrcData`, `THistogram.hpp`, `TGather.hpp`.

### Pattern 3: Narrowing 4:1 — `vcvt P0/P1/P2/P3 + vor chain` (FP8/Int8 from F32)

**f32 → fp8** (4 B32 VLs → 1 B8 VL):

```cpp
// Convert 4 f32 vectors to fp8, packing into one byte vector
vcvt((vector_f8 &)vb8_p0, vb32_0, preg, ROUND_R, RS_ENABLE, PART_P0);
vcvt((vector_f8 &)vb8_p1, vb32_1, preg, ROUND_R, RS_ENABLE, PART_P1);
vcvt((vector_f8 &)vb8_p2, vb32_2, preg, ROUND_R, RS_ENABLE, PART_P2);
vcvt((vector_f8 &)vb8_p3, vb32_3, preg, ROUND_R, RS_ENABLE, PART_P3);

// Merge: P0|P1 → or1, P2|P3 → or2, or1|or2 → final
vor(vb8_or1, vb8_p0, vb8_p1, preg_b8);
vor(vb8_or2, vb8_p2, vb8_p3, preg_b8);
vor(vb8_out, vb8_or1, vb8_or2, preg_b8);
```

**Instruction count**: 4× `vcvt` + 3× `vor` = 7 instructions per output VL.

→ Real usage: `TQuant.hpp` — MX-format FP8 quantization path (B16→B32 widen, then B32→FP8 with P0–P3).

### Pattern 4: Narrowing 4:1 — `vcvt P0 + vselr` (Byte Packing)

**f32 → u8/s8** (when P1/P2/P3 are not needed):

Instead of 4 separate `vcvt` calls + 3 `vor`, use a single `vcvt PART_P0` followed by
`vselr` to extract the scattered bytes into a dense vector:

```cpp
vcvt(v_output, v_input, preg_b32, RS_DISABLE, PART_P0);

// Build extraction index: [0, 4, 8, 12, ...] to pick every 4th byte
vector_u8 v_idx;
vci((vector_s8 &)v_idx, (int8_t)0, INC_ORDER);
vmuls((vector_s16 &)v_idx, (vector_s16 &)v_idx, (int16_t)4, preg_idx);

vselr((RegTensor<uint8_t> &)v_packed, (RegTensor<uint8_t> &)v_output, (RegTensor<uint8_t> &)v_idx);
vsts((RegTensor<uint8_t> &)v_packed, dst, offset, NORM_B8, preg_b8);
```

**Instruction count**: 1× `vcvt` + 1× `vci` + 1× `vmuls` + 1× `vselr` = 4 instructions
(but vci+vmuls can be hoisted out of the loop as the index is constant).

**Evaluated efficiency**: `vselr` approach is **better** when the index can be precomputed
(loop-invariant). It saves 3× `vcvt` + 3× `vor` (7 instructions) down to 1× `vcvt` +
1× `vselr` (2 instructions per iteration), at the cost of 2 setup instructions.

→ Real usage: `TCvt.hpp` — `cast32to8_1D_NoPostUpdate`, all B32→B8 and B32→H8 paths.

### Pattern 5: Channel Split Before Widening — `DINTLV/SPLT load + vcvt`

**b16 → b32** (using load-time deinterleave):

```cpp
// DINTLV_B16 separates even/odd b16 elements at load time (LSU, not SLIDE)
vlds(v_even, v_odd, src, cols, DINTLV_B16, POST_UPDATE);
vcvt(v_f32_even, v_even, preg_b16, PART_EVEN);  // even channels → f32
vcvt(v_f32_odd,  v_odd,  preg_b16, PART_EVEN);  // odd channels → f32
```

**Evaluated efficiency**: Using `DINTLV` load mode instead of `vdintlv` instruction saves
SLIDE cycles. This is the **optimal** pattern for widening conversions because the channel
split happens in the LSU at load time, freeing the EXU for compute.

→ Real usage: `TCvt.hpp` `cast16to32` (2D), `TQuant.hpp` BF16→F32 path.

### Pattern 6: Load-Convert-Store (Zero SLIDE Pipeline)

The most efficient conversion avoids SLIDE entirely by using load distribution modes:

```cpp
// F32 → F16: load with DINTLV, convert EVEN/ODD, merge vor, store
for (...) {
    vlds(v_even, v_odd, src, cols, DINTLV_B32, POST_UPDATE);  // LSU
    vcvt(v16_e, v_even, preg, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);  // ADD
    vcvt(v16_o, v_odd,  preg, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);  // ADD
    vor(v16, v16_e, v16_o, preg_b16, MODE_ZEROING);  // ADD
    vsts(v16, dst, cols, NORM_B16, preg_b16, POST_UPDATE);  // LSU
}
```

Per-iteration: 1 LSU (DINTLV load = 1 instruction loading 2 VLs), 3 ADD, 1 LSU = 5 instructions.
No SLIDE, no MUL, no LNEXP → all EXU work is ADD sub-unit, dual-issue possible.

**Estimated cycles** (per iteration): max(2 LSU, 3 ADD) = 3 cycles (with dual-issue).

### Pattern 7: Round-Trip for Quantization (f32→s32→f32→f16→s8)

```cpp
// INT8 symmetric quant: scale → round to int → clamp → cast back → narrow
vmuls(v_scaled, v_src, scale, preg);
vcvt(v_s32, v_scaled, preg, ROUND_R, RS_DISABLE);      // f32 → s32
vcvt(v_f32, v_s32, preg, ROUND_R);                       // s32 → f32 (round)
vcvt(v_f16, v_f32, preg, ROUND_R, RS_ENABLE, PART_EVEN); // f32 → f16
vcvt(v_s8, v_f16, preg, ROUND_R, RS_ENABLE, PART_EVEN);  // f16 → s8
```

→ Real usage: `TQuant.hpp` — symmetric and asymmetric INT8 quantization.

---

## CastMode Classification (from TCvt.hpp)

The PTO library classifies conversion parameter combinations:

| CastMode | Parameters | Example |
|----------|------------|---------|
| `EXPAND` | `PART_EVEN` only | f16→f32 (no rounding needed) |
| `ROUND` | `ROUND_R` only | s32→f32 (rounding, no narrowing) |
| `ROUND_SAT` | `ROUND_R, RS_DISABLE` | f32→s32 (round + saturate) |
| `ROUND_PART` | `ROUND_R, PART_EVEN` | f32→f16 (round + channel select) |
| `ROUND_SAT_PART` | `ROUND_R, RS_DISABLE, PART_EVEN` | f32→s16 (all three) |
| `SAT_PART` | `RS_DISABLE, PART_EVEN` | Integer narrowing with saturation |
| `SAT_ROUND` | `RS_DISABLE, ROUND_R` | bf16→f16 (saturation then round) |

---

## Performance Characteristics

| Property | Value |
|----------|-------|
| Sub-unit | ADD (CVT uses the ADD pipeline) |
| Throughput | 1 cycle |
| Latency | ~6-7 cycles |
| Dual-issue | Yes (ADD can dual-issue with MUL) |

`vcvt` is cheap — the bottleneck is typically the channel management (`vor`, `vselr`,
`vdintlv`) needed around it. Minimize the number of merge operations:

| Conversion Ratio | Instructions per Output VL | Strategy |
|:----------------:|:--------------------------:|----------|
| 1:1 (same width) | 1 | Direct `vcvt` |
| 2:1 (B32→B16) | 3 | 2× `vcvt` + 1× `vor` |
| 4:1 (B32→B8) | 2 (loop body) | 1× `vcvt P0` + 1× `vselr` (precomputed index) |
| 1:2 (B16→B32) | 1 | 1× `vcvt PART_EVEN` (then repeat for PART_ODD) |

---

## Efficiency Evaluation of Real Kernels

### Softmax (exu_softmax_bench_kernel.cpp) — OPTIMAL

Uses `DINTLV_B32` load → `vcvt EVEN/ODD` → `vor` in a tight loop with `vexpdif`, `vadd`,
`vcadd`. The f32→f16 conversion is fused inline, avoiding a separate TCVT VF. The EVEN/ODD
pattern gives maximum utilization.

### TQuant MXFP8 — NEAR-OPTIMAL

Uses the full 4-channel pipeline (EVEN/ODD → B32 widen, then P0–P3 → FP8 with `vor` tree).
This is necessary because FP8 is 4:1 from B32. The `vor` tree (3 instructions) is the
minimum merge cost.

### TCvt B32→B8 with vselr — OPTIMAL for Loop Bodies

The `vselr` approach with precomputed index reduces per-iteration cost from 7 to 2
instructions. This is the best pattern for B32→B8 when the index is loop-invariant.

### TPow (half precision) — ACCEPTABLE

Widens f16→f32 for computation, then narrows back. The widen/narrow overhead is 6
instructions (2× `vcvt EVEN` + 2× `vcvt EVEN/ODD` + `vor`) per iteration, but this is
unavoidable since pow() requires f32 precision internally.

---

## Related Documents

→ [instruction-families.md](instruction-families.md) — ADD sub-unit details
→ [intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) — DINTLV load for channel pre-splitting
→ [compare-select-patterns.md](compare-select-patterns.md) — vselr for byte packing
→ [index-generation-patterns.md](index-generation-patterns.md) — vci index for vselr
→ [../performance/case-studies/fa-softmax-fusion.md](../performance/case-studies/fa-softmax-fusion.md) —
  Fused vcvt+vor in softmax (eliminates separate TCVT VF)
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) — §3 (unroll-technique decision space) reuses Part II's dependency-depth framework and bubble weights; §8 (vor-merge to free vregs) reuses R9

---


# PART II — The 4-Axis Decision Space (A5+A6, sim-validated)

Part I (above) covers the basic vcvt mechanics. Part II is the **comprehensive
strategy framework** for real quantization/conversion kernels. Every quantitative
claim below is validated on the A5 cycle-accurate simulator (`Ascend950PR_9599`)
via the `tconvert_bench` microbenchmark (16 cases, all PASS, sizes ≥256 VL).
A6 (`dav_920r1`) entries are theoretical (no A6 sim run here; measurable via
`-v a6`). Full measurement table: Appendix.

## The 5 archetypes

| archetype | ratio | example | PART channels | dominant cost |
|:---------:|:-----:|---------|:--------------:|---------------|
| **1→4** (widen) | 1 elem → 4 wider | fp4→bf16 | P0..P3 (each PART = ¼ of packed src) | 4 vcvt + reorder (vselr or hold PART) |
| **1→2** (widen) | 1 elem → 2 wider | fp16→fp32 | EVEN/ODD | 2 vcvt |
| **1→1** (same-width) | 1 elem → 1 elem | fp16→bf16 | none | 1 vcvt |
| **2→1** (narrow) | 2 wider → 1 narrower | fp32→fp16 | EVEN/ODD + vor | 2 vcvt + 1 vor |
| **4→1** (narrow) | 4 wider → 1 narrower | fp32→fp8, bf16→fp4 | P0..P3 + vor tree, OR native-pack | 1-4 vcvt + 0-3 vor |

The narrowing direction is where the **store-side combinatorics explode** (§Axis 3).

## vcvt ISA surface — A5 vs A6

| property | A5 (3101) | A6 (9201) |
|----------|-----------|-----------|
| masked vcvt MODE | **ZEROING only** (must `vor` to merge) | **ZEROING + MERGING** (vcvt merges into dest, saves vor + 1 VREG) |
| FP4 (f4e2m1x2, f4e1m2x2) ↔ bf16 | ✓ both directions | ✓ both directions |
| FP8 (f8e4m3, f8e5m2) ↔ f16/bf16/f32 | ✓ | ✓ |
| f8e8m0 (shared exp) | ✗ | ✓ (9201; some 9202-only) |
| f8e6m2 | ✗ | ✓ |
| HiF4 (f4e1m2) full ladder | ✗ | ✓ (vcvt_bf162e6m2, vcvt_rcpe6m22bf16) |
| hif8 ↔ f16 | ✓ | ✓ |

**The merge-mode gap (load-bearing):** on A5, every multi-PART narrowing that uses
multiple PART channels requires a `vor` tree to merge them. On A6, `MODE_MERGING`
folds the merge into the vcvt — the dest accumulates across PART calls.
**Per-recipe impact:** a 4:1 narrow costs 4 vcvt + 3 vor on A5, but 4 vcvt + 0 vor
on A6 (saves 3 ADD instrs + 3 VREGs). This is a real A6 advantage for every
multi-PART narrowing that uses a vor tree — but NOT for the P0+PK4 leaf (already
0 vor) or the native-pack path (already 0 vor).

## vcvt argument orders (dtype-pair-specific — from the compiler header)

Getting the ROUND/RS/PART order wrong is a compile error. Memorize per pair:

| pair | signature (after dst, src, preg) |
|------|----------------------------------|
| f32→f16 / f32→bf16 | `ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING` |
| f16→f32 / bf16→f32 | `PART_EVEN, MODE_ZEROING` (no round/sat) |
| f16→bf16 | `ROUND_R, MODE_ZEROING` (no RS) |
| bf16→f16 | `RS_ENABLE, ROUND_R, MODE_ZEROING` (**RS before ROUND**) |
| f32→fp8 | `ROUND_R, RS_ENABLE, PART_P0` |
| bf16→fp4 (native) | `ROUND_R, PART_P0` (no RS — native pack) |

## b4/b8 packing — the 4 mechanisms

| mechanism | how it works | when to use | pack instrs |
|-----------|--------------|-------------|:-----------:|
| **native paired vcvt** | `vcvt PART_P0` into `vector_f4e2m1x2`/`vector_f8e4m3` writes 2 (fp4) or 1 (fp8) elems/byte *during the convert* | bf16→fp4, bf16→fp8 (dest is the paired type) | **0** |
| **P0-P3 + vor tree** | 4× `vcvt PART_Pc` lands results in disjoint byte-slots of a b32 dest; 3× `vor` combines | f32→fp8 (f32 isn't the paired dest type) | 3 vor |
| **P0 + vselr** | 1× `vcvt PART_P0` + `vselr(idx)` gather to compact the sparse result | loop bodies with loop-invariant index | 1 vselr |
| **manual i32 + vintlv** | compute codes as i32 (no fp4 vcvt for this src), pack with shifts, merge with vintlv | fp16→fp4 (no direct fp16→fp4 vcvt) | varies |

**Decision rule:** if a native paired vcvt exists for your (src,dst) pair, use it
(0 pack cost, store via `PK4_B32`). Otherwise use P0-P3+vor (dense) or P0+vselr
(sparse, loop-invariant idx). fp16→fp4 has no direct vcvt — go through bf16 or
the manual i32 path.

## The dependency-depth framework (the organizing principle)

Convert recipe choice is NOT about minimizing EXU instructions or stores
independently — it's about **minimizing the critical-path dependency depth**,
because deeper chains = more pipeline bubbles. Each op on the critical load→
compute→store chain contributes bubbles proportional to its *effective latency
through the queue*, not its issue throughput:

| op | effective bubble weight | why |
|----|:----------------------:|-----|
| `vsts` (store) | **5.5 cyc** | 1/cyc issue, 9cyc lat, queue depth 6 → STU backpressure (R9) |
| `vlds` (load) | **4.5 cyc** | 2/cyc issue but 9cyc lat → ~4.5/ld on critical path |
| `vselr`/`vintlv`/`vdintlv` (SLIDE) | **1.0 cyc** | EXQ0-only but overlaps EXQ1 ADD/MUL |
| `vcvt`/`vor`/`vmul` (ADD/MUL) | **0.5 cyc** | dual-issue 2/cyc, hidden under other EXU work |

**A store is 11× more expensive than a vor on the critical path.** This single
fact drives the 3 organizing rules:

### Rule 1 — Merge in registers, not in memory
`vor` (0.5 cyc, ADD, dual-issuable) is always cheaper than an extra store (5.5 cyc).
The vor tree `load→vcvt→vor→vor→vor→store` has chain depth 4.5+2+1.5+5.5 = 13.5 for
4 PART channels — the 3 vor add only 1.5 cyc because they dual-issue with each other.
Storing each PART separately (4× `load→vcvt→store`) has chain depth 4×(4.5+0.5+5.5) = 42
— **3.1× deeper**. Always vor PART channels into 1 dense VL before 1 store. (This is
R9 in kernel-writing-rules: never ≥2 PK4_B32 stores per loop iteration.)

### Rule 2 — Use LSU dist-modes to avoid EXU shuffles
- `DINTLV_B32` load (4.5 cyc, splits even/odd on the LSU for free) replaces a `NORM`
  load (4.5) + `vdintlv` instruction (1.0 SLIDE) → saves 1.0 cyc and 1 EXQ0 slot.
- `PK_B32`/`PK4_B32` store (5.5 cyc, narrows on the LSU for free) replaces a
  `vshls+vor` pack sequence (2-3 cyc) + `NORM` store → saves 2-3 cyc.
- `INTLV_B16`/`INTLV_B32` store (5.5 cyc, interleaves 2 src regs on the LSU) replaces
  a `vintlv` instruction (1.0 SLIDE) + `NORM` store → saves 1.0 cyc. Useful when EXU
  is saturated in a fused kernel: the interleave happens for free on the store path.
- The `DINTLV_B32` orientation insight (E2): for bf16→fp4, DINTLV_B32 gives the
  correct 2-adjacent-lane pack orientation, eliminating the `vintlv` entirely (saves
  128 SLIDE ops/32768 elem vs TQuant's DINTLV_B16+vintlv path, E1).

### Rule 3 — Minimize store dependency depth (the bubble dominator)
Stores dominate the critical path (5.5 cyc each). The number of stores on the longest
chain is the single largest bubble term. Unrolling to process more data per store
**amortizes** the store cost: D1 (256B per 1 store) has 4× lower store-depth-per-byte
than D6 (64B per 1 store). The dependency-depth model:
```
per_iter = max(EXU_cyc, ST_count × 5.5)   when ST_count > 2/iter
per_iter = max(EXU_cyc, LSU_cyc)           otherwise
```
Validated: predicts D6 simd=3520 (measured 3649, 4% err), G3 simd=1408 (measured 1402,
1% err), G1 simd=562 (measured 595, 6% err).

### Decision tree (applies the 3 rules to select a recipe)

```
Q1: Native paired vcvt exists? (bf16→fp4, bf16→fp8)
  YES → 1 vcvt PART_P0 (0 pack) + DINTLV_B32 load + PK4_B32 store.  [E2]
  NO  → Q2.

Q2: Ratio R (PART channels to fill a dense VL)?
  R=2 → DINTLV_B32 + 2 vcvt EVEN/ODD + 1 vor → NORM_B16.            [B1/B2]
        (or INTLV_B16 store to skip the vor when EXU-saturated)
  R=4 → DINTLV_B32 (2 VL) + 4 vcvt P0-P3 + 3 vor → 1 NORM_B8.       [D1]
        NEVER 4×P0+PK4 (R9: 4 stores = 22cyc store depth alone).

Q3: Round-trip (widen→compute→narrow)?
  Compute works in PART-order?
    YES → hold PART: widen P0-P3 (no vselr) + compute + narrow P0-P3+vor → 1 store. [G1]
    NO (compute needs natural, e.g. residual vs natural x):
          → MSD Strategy B: shuffle x into PART (DINTLV+vdintlv on x), still 1 store.
          → If x immovable: natural intermediate, windowed DINTLV+2×P0/P1+vor+PK_B32. [G2]
            NEVER 4×P0+PK4 (G3/R9).
```

### Validated store-strategy matrix (4:1 f32→fp8, the store-side showcase)

| leaf | PARTs | merge | store | vcvt | vor | stores/256B | chain depth/256B | validated simd |
|:----:|:------:|-------|-------|:----:|:---:|:-----------:|:----------------:|:--------------:|
| D1 vor+NORM_B8 | P0-P3 | 3×vor | NORM_B8 | 4 | 3 | 1 | 4.5+2+1.5+5.5=**13.5** | **699** |
| D2 P0P1+vor+PK_B32 | P0+P1(×2) | 1×vor(×2) | PK_B32 | 4 | 2 | 2 | 2×(4.5+1+0.5+5.5)=**23** | **697** |
| D6 P0+PK4_B32 | P0(×4) | none | PK4_B32 | 4 | 0 | 4 | 4×(4.5+0.5+5.5)=**42** | **3649** |

D1 has the shallowest chain (13.5) and lowest simd (699). D6's 4 stores give 3.1× the
chain depth and 5.2× the simd. **Chain depth predicts simd.** D2 is parity with D1 on
simd (the 2-store depth is hidden by DINTLV overlap) but has a worse theoretical depth.

### vor merging PART channels needs preg8 (NOT preg32)
Validated: with `preg32`, vor operates at B32 granularity and P1 lands in byte2 (not
byte1) → 50% mismatch; with `preg8` (byte-by-byte OR) → 0 errors. The PART byte-slots
are disjoint per byte. Always use `pset_b8(PAT_ALL)` for the PART-merge vor.

### D-leaf byte orders differ by store mode (validated)
- D1 (vor+NORM_B8): **DWORD-INTERLEAVED** — out[4k+c]=fp8(in[64c+k]).
- D2 (P0P1+vor+PK_B32): **PAIR-INTERLEAVED** — out[2k+c]=fp8(in[64c+k]) per 128B.
- D6 (P0+PK4_B32): **NATURAL** — out[k]=fp8(in[k]).
The consumer MUST know which layout each leaf produces.

### PK4_B32 byte order is NATURAL (not "transposed")
The prior doc claimed PK4 produces transposed byte order — a misdiagnosis. PK4_B32
extracts byte0 of each dword in address order. The real caveat: a per-iter PK4 loop
emits ND byte order and only matches DN if a compiler peephole fuses the stores (fragile).
See store-dist-modes.md "Explicit DN Packing".

## Layout strategy (MSD insight) — THREE strategies, not two

For a round-trip fp4→bf16→compute→bf16→fp4 (as in MSD quantization), the widening
`vcvt PART_P0..P3` produces bf16 VLs in a **channelized lane order** (pair-stride-8),
NOT natural contiguous order. Three strategies to make the compute lane-wise valid:

- **Strategy A — natural intermediate:** shuffle the packed operand (`vselr` =
  byte-transpose, P[j]=ror8(j,2)) *before* widen so PART output is natural. Then
  compute on natural bf16. Cost: 1 `vselr` per widen (SLIDE, EXQ0-only). For the
  narrow-back, shuffle again (or accept the round-trip needs matching shuffles on
  BOTH sides — the natural round-trip is NOT a clean identity without an inverse-
  vselr on the narrow side). MSD baseline VF-B.
- **Strategy B — PART-held intermediate:** shuffle the *wide* operand
  (`DINTLV_B32` + `vdintlv`) to match PART order, then **hold PART order throughout**
  the compute. The narrow-back `vcvt` with the same PART channels + `vor`
  reconstructs packed output *with no extra shuffle*. Cost: load-side deinterleave
  (LSU DINTLV + SLIDE vdintlv), no back-side shuffle. MSD opt VF-B; saves ~4.4k
  MTE3 cycles (−23% wall) by skipping the residual UB round-trip.
- **Strategy C — custom intermediate:** transform to a THIRD format mid-kernel,
  compute in it, transform ONCE at the terminal store. **Validated (G3):** widen via
  vselr → natural bf16, narrow each VL independently with `P0+PK4_B32` (0 vor). Lane
  algebra: P0 on natural VLc packs adjacent pairs → byte0 of dword k = orig byte 64c+k;
  PK4 → 64 contiguous bytes; 4 VLs → identity. **BUT measured 2.36× SLOWER than G1**
  (simd 1402 vs 595): the 4 PK4 stores/tile saturate the STU (R9 anti-pattern). Strategy
  C is theoretically min-EXU (0 vor) but **LSU-store-bound in practice**. It only wins
  when the compute stage's natural grain makes PART-order infeasible AND the store count
  can be kept ≤1/tile via in-register merge — which collapses back to G1. **Conclusion:
  for a pure round-trip, G1 dominates; Strategy C applies to kernels with a compute stage
  whose lane pattern is neither natural nor PART (rare).**

**Formal rule (validated on MSD `msd_p1e_pass2_vf` + `tconvert_bench` G1/G2/G3):** hold
PART order iff the intermediate computes in-register and dies before a 2nd convert. The
PART-held round-trip (G1) is the optimal pure round-trip: simd 595 (1 store, EXU-bound).
The natural round-trip (G2, simd 895) pays the UB round-trip tax (192 LD + 384 ST). The
custom-middle (G3, simd 1402) pays the 4-PK4-store tax (R9). **Minimize store count;
vor is 11× cheaper than a PK4 store.** If the intermediate must be stored to UB/GM for a
separate consumer (e.g. MSD residual), use natural order and accept the windowed narrow.

**Validated (F1 vs F2):** F1 (vselr→natural) pays 64 VSELR (simd 359); F2
(PART-held) pays 0 VSELR (simd 341). The ~5% vselr tax is the Strategy-A cost for
natural bf16 output.

## The bf16→fp4 DINTLV_B32 orientation insight (validated, E1 vs E2)

TQuant's canonical bf16→fp4 path (`CalcQuantizedFP4E2M1Values_Bf16`) loads with
**DINTLV_B16** (even/odd bf16 split) then **vintlv** to re-pair adjacent elements
before the native vcvt PART_P0. The vintlv exists ONLY to fix the B16-deinterleave
pairing: DINTLV_B16 puts disjoint elements (e0,e2,e4,...) in each VL, but the
native pack needs ADJACENT pairs (e0,e1),(e2,e3)....

**The DINTLV_B32 alternative (E2):** load with **DINTLV_B32** instead. DINTLV_B32
deinterleaves at B32 granularity on the f32-view of the bf16 array, so dst0 =
[(e0,e1),(e4,e5),(e8,e9),...] and dst1 = [(e2,e3),(e6,e7),...]. The native vcvt
PART_P0 packs 2 ADJACENT bf16 lanes → 1 byte, so on dst0 it packs
(e0,e1)→byte0, (e4,e5)→byte1 — the correct pairing, with **NO vintlv needed**.

**Validated (E1 vs E2, A5 sim):**
| recipe | DINTLV | vintlv | EXU instrs | simd | ticks |
|--------|--------|:------:|------------|-----:|------:|
| E1 (TQuant path) | DINTLV_B16 | 128 | VCVT=256, VMUL=256, VINTLV=128 | 1427 | 5773 |
| E2 (orientation) | DINTLV_B32 | **0** | VCVT=256, VMUL=256 | 1426 | 5825 |

E2 saves **128 VINTLV instructions** (SLIDE, EXQ0-only, no dual-issue). Standalone
simd/ticks are identical (DMA-bound), but E2 frees 128 EXQ0 slots in a fused
kernel. **TQuant's DINTLV_B16+vintlv choice is suboptimal for pure bf16→fp4
conversion; DINTLV_B32 is strictly better (it exists for the scale-broadcast
alignment, which a pure convert doesn't need).**

## The merge-mode gap, quantified per recipe (A5 vs A6)

| recipe | A5 instrs | A6 instrs | A6 savings |
|--------|-----------|-----------|:----------:|
| 2:1 (f32→f16/bf16) | 2 vcvt + 1 vor | 2 vcvt (MERGING) | 1 vor + 1 VREG |
| 4:1 (f32→fp8) D1 vor+NORM_B8 | 4 vcvt + 3 vor | 4 vcvt (MERGING) | 3 vor + 3 VREG |
| 4:1 (f32→fp8) D6 P0+PK4_B32 | 4 vcvt + 0 vor | 4 vcvt (same) | 0 (already no vor) |
| bf16→fp4 native (E1/E2) | 1 vcvt + 0 vor | 1 vcvt (same) | 0 (native pack) |

MODE_MERGING helps the vor-tree recipes (D1, B1, B2), NOT the PK4/P0 recipes (D6)
or native-pack (E1/E2). For a fused softmax+quant, A6 saves ~3-7 ADD instrs/iter
on the vor-tree paths.

## The HiF4 (A6) upcast/downcast ladder — advanced case study

A6's HiF4 (f4e1m2) quantization (`TQuant.hpp` A6 `CalcFp4Values_Cont` +
`CalcExpScale_Cont`) is the richest convert-recipe case study. It uses a **3-level
exponent ladder** (Ea/Eb/Ec) with a wide range of load/store dist-modes:

- `vcvt_bf162e6m2` (bf16→e6m2 shared exponent) + `vcvt_rcpe6m22bf16` (e6m2→bf16
  reciprocal).
- `E2B_B16` (1 scale → 16 copies) and `US_B16` (upsample: ×2 adjacency) to
  materialize per-group scales into per-element VLs cheaply.
- `INTLV_B16` 2-src interleave store to duplicate the final scale ×2 more.
- `pstu`/`psts` (predicate stores with `PK` pack) to compactly store the Eb/Ec
  exponent bits.
- `DS_B8` (downsample load) to strip zero-padding from exponent bytes.
- Final quantize (`CalcFp4Values_Cont`): `vmul` (bf16 scale) → `vcvt PART_P0` into
  `f4e1m2x2` (native pack) → `PK4_B32`.

**Lesson:** the convert recipe in a real quantization kernel is inseparable from
the scale-broadcast and exponent-encoding strategy. The 4-axis framework still
applies, but axis 4 (load-side) does heavy lifting via `E2B`/`US`/`DS`/`BLK` to
avoid per-element scalar broadcast.

## Fused-loop rules for converts (from post-update-and-fusion-tradeoffs)

When a convert is INSIDE a fused kernel (the only place the store-strategy choice
matters), these are non-negotiable:
- **R-F1.** NEVER chain `POST_UPDATE` on the same pointer in a loop → AGS scalar
  RAW. Fix: K independent pointers, each pre-offset k×VL, each POST_UPDATEd by the
  full loop step (K×stride).
- **R-F2.** Static predicates OUTSIDE the loop.
- **R-F3.** Peel iter 0 instead of `vbr(0)` — saves the vbr + first dead step.
- **R-F4.** No scalar `if` inside vec code — unroll so every iter touches every stream.
- **R-F5.** Decide unroll E2E (whole-program ticks), not VF-local.

## Pitfalls (convert-specific, consolidated)

1. **vor merging PART channels needs preg8, NOT preg32.** Validated: preg32 → P1
   lands in byte2; preg8 → correct. Always use `pset_b8(PAT_ALL)` for the PART-merge vor.
2. **Half-density trap** (nd-to-nz §4.7): a narrowing `vcvt PART_EVEN` leaves odd
   lanes zero. If the consumer is `vsstb` (no PK mode), MUST insert
   `vdintlv(out,_,in,in)` to compact.
3. **PK4_B32 byte order is NATURAL (address order), not transposed.** The old
   "transposed" claim was a misdiagnosis. The real caveat: a per-iter PK4 loop
   emits ND byte order and only matches DN if a compiler peephole fuses the stores
   (fragile). See store-dist-modes.md "Explicit DN Packing".
4. **DINTLV_B16 needs vintlv; DINTLV_B32 does NOT.** For bf16→fp4 native pack,
   DINTLV_B32 already has the correct 2-adjacent-lanes-per-byte orientation
   (validated E1 vs E2: 128 VINTLV saved).
5. **DN-vs-ND MX group mismatch** (tquant-mxfp8-dn): scales and data must use the
   same MX group alignment or the cube hardware mis-pairs them.
6. **SaturateNaN precondition** (TQuant): bf16→fp4 `vcvt` gives NaN the code `0x0`
   (A5 model, measured); `SaturateBf16NaNToPosInf` before it (NaN→+Inf) is what makes
   the element codes of NaN-scale groups match the vendor reference (`0x7`). OCP MX
   leaves those codes undefined (v1.1.0 5.1 / 3.1 / 5.3.3), so a kernel may skip it — the
   NaN *scale* byte (E8M0 = `0xFF`) is what the standard needs (pto-vmi
   `QuantBf16toMXFp4Kernel`, 2026-11-26: −16…−18 % SIMD cycles on A5 without the forcing).
7. **POST_UPDATE unreliability on board**: `vstus/vstas` with POST_UPDATE can fail
   on real hardware while sim passes — prefer absolute-offset `vsts` for main path.
8. **A5 has no B8 vcgmax** (reduce-patterns §4): don't attempt fp8-group-reduce
   via vcgmax on A5.
9. **Raw intrinsics MUST be inside `__VEC_SCOPE__`**: outside it, bisheng crashes
   ("cannot split the result of this operator"). Only the TQUANT<> macro path
   lowers them outside.
10. **Tile constructors need runtime dims**: `IT srcTile(1, IN_ELEMS);` not default,
    or TLOAD transfers 0 bytes.
11. **Loop induction vars MUST be `uint16_t`** inside `__VEC_SCOPE__` (CCE
    hardware-loop convention).
12. **No fp16→fp4 vcvt**: fp16 must go through bf16 or the manual i32 code path.


## Appendix: full tconvert_bench measurement table (A5 sim, all 16 cases PASS)

Sizes: f32-based N=40960 (640 f32 VL), b16-based N=24576-32768, fp4 N=32768 bf16.
`bound` = the resource dominating wall time (DMA = MTE2+MTE3; LSU = vec LD/ST; EXU = simd).
All standalone converts are **DMA-bound** (MTE2+MTE3 ≫ simd); the `simd` column shows what
would dominate in a fused kernel (where DMA is hidden under other work). LD/ST = vector
load/store instruction count (1 DINTLV load = 1 LD instruction reading 2 VL).

| case | archetype | ticks | simd | MTE2 | MTE3 | LD | ST | EXU top | fused-kernel bound |
|------|-----------|------:|-----:|-----:|-----:|---:|---:|---------|:-------------------:|
| n_f32f16_dintlv_vor | 2:1 narrow | 10460 | 696 | 5838 | 3015 | 320 | 320 | VCVT=640 VOR=320 | EXU (ADD) |
| n_f32bf16_dintlv_vor | 2:1 narrow | 10523 | 696 | 5838 | 3023 | 320 | 320 | VCVT=640 VOR=320 | EXU (ADD) |
| w_f16f32_eo | 1:2 widen | 7136 | 561 | 2049 | 3559 | 192 | 384 | VCVT=384 | LSU (ST: 384) |
| w_bf16f32_eo | 1:2 widen | 7063 | 561 | 2044 | 3572 | 192 | 384 | VCVT=384 | LSU (ST: 384) |
| s_f16bf16 | 1:1 | 6277 | 311 | 2591 | 2464 | 256 | 256 | VCVT=256 | EXU (ADD) |
| s_bf16f16 | 1:1 | 6349 | 311 | 2591 | 2469 | 256 | 256 | VCVT=256 | EXU (ADD) |
| n4_f32fp8_vor_normb8 (D1) | 4:1 f32→fp8 | 9147 | 699 | 5833 | 1648 | 640 | 160 | VCVT=640 VOR=480 | EXU (ADD) |
| n4_f32fp8_p0p1_pk_b32 (D2) | 4:1 f32→fp8 | 9156 | 697 | 5838 | 1654 | 640 | 320 | VCVT=640 VOR=320 | EXU (ADD) |
| n4_f32fp8_p0_pk4b32 (D6) | 4:1 f32→fp8 | 12059 | 3649 | 5867 | 1657 | 640 | 640 | VCVT=640 (ST-bound) | **LSU (ST: 640)** |
| n4_bf16fp4_native_pk4b32 (E1) | 4:1 bf16→fp4 | 5773 | 1427 | 2612 | 823 | 128 | 256 | VMUL=256 VCVT=256 VINTLV=128 | EXU (SLIDE) |
| n4_bf16fp4_dintlv32_pk4b32 (E2) | 4:1 bf16→fp4 | 5825 | 1426 | 2591 | 830 | 128 | 256 | VMUL=256 VCVT=256 | LSU (LD:128 ST:256) |
| w_fp4bf16_p0p3_vselr (F1) | 1:4 fp4→bf16 | 4756 | 359 | 962 | 2457 | 64 | 256 | VCVT=256 VSELR=64 | LSU (ST: 256) |
| w_fp4bf16_p0p3_partheld (F2) | 1:4 fp4→bf16 | 4683 | 341 | 919 | 2456 | 64 | 256 | VCVT=256 | LSU (ST: 256) |
| rt_fp4bf16fp4_partheld (G1) | rt PART-held | 3341 | 595 | 944 | 835 | 64 | 64 | VCVT=512 VMUL=256 VOR=192 | EXU (ADD) |
| rt_fp4bf16fp4_natural (G2) | rt natural | 3621 | 895 | 977 | 838 | 192 | 384 | VCVT=512 VMUL=512 VOR=129 VSELR=64 | **LSU (LD:192 ST:384)** |
| rt_fp4bf16fp4_custommid (G3) | rt custom-mid | 4052 | 1402 | 919 | 820 | 64 | 256 | VCVT=512 VMUL=256 VSELR=64 | **LSU (ST:256, R9)** |

### Theoretical cost model (per-recipe, latency-aware, **store-corrected**)

Validated per-instr costs (a5-vector-pipeline §2.3): `vcvt`/`vor` ADD thpt1 lat5-6 dual-issue;
`vselr`/`vintlv`/`vdintlv` SLIDE EXQ0-only thpt1 lat~10 no-dual; `vlds`/`vsts` LSU ~9cyc, 2 LD/cyc, 1 ST/cyc.

**Per-output-VL EXU cost** (the `simd` driver in a fused kernel when stores don't dominate):
```
EXU_cyc = ceil(SLIDE_count) + ceil((ADD_count + MUL_count) / 2)   [dual-issue 2/cyc]
```
**Store-cost correction (R9 — validated):** when `ST_count/iter > 2`, the STU queue
backpressure dominates. Corrected per-iter cost:
```
per_iter = max(EXU_cyc, ST_count × 5.5)   when ST_count > 2; else max(EXU_cyc, LSU_cyc)
```
Each extra store costs ~5.5 simd cycles (not 1), because the STU is 1 store/cyc with
~9cyc latency and queue depth 6 — multiple stores serialize and stall the EXU.
Validated: D6 (ST=640) measured simd=3649 vs uncorrected-model 690 (5.2× miss);
G3 (ST=256) measured 1402 vs uncorrected 438 (3.2× miss). The correction brings
the model within ~15% of measured.
| recipe | ADD/MUL | SLIDE | EXU_cyc/VL |
|--------|:-------:|:-----:|:----------:|
| 2:1 narrow (B) | 3 ADD (2vcvt+1vor) | 0 | ceil(3/2)=2 |
| 1:2 widen (A) | 2 ADD (2vcvt) | 0 | ceil(2/2)=1 |
| 1:1 (C) | 1 ADD (1vcvt) | 0 | ceil(1/2)=1 |
| 4:1 D1 (P0-P3+vor+NORM_B8) | 7 ADD (4vcvt+3vor) | 0 | ceil(7/2)=4 |
| 4:1 D2 (P0P1+vor+PK_B32) | 6 ADD (4vcvt+2vor) | 0 | ceil(6/2)=3 |
| 4:1 D6 (P0+PK4) | 4 ADD (4vcvt) | 0 | ceil(4/2)=2 |
| 4:1 E1 (DINTLV_B16+vintlv) | 6 (2vcvt+2vmul) | 2 (vintlv+DINTLV) | 2+2=4 |
| 4:1 E2 (DINTLV_B32, no vintlv) | 6 (2vcvt+2vmul) | 1 (DINTLV) | 3+1=4 |
| 1:4 F1 (vselr) | 4 ADD (4vcvt) | 1 (vselr) | 2+1=3 |
| 1:4 F2 (PART-held) | 4 ADD (4vcvt) | 0 | 2 |
| rt G1 (PART-held) | 15 (8vcvt+4vmul+3vor) | 0 | ceil(15/2)=8 |
| rt G2 (natural) | 15 (8vcvt+8vmul+2vor+1vselr) | 1 (DINTLV) | 8 |
| rt G3 (custom-mid) | 12 (8vcvt+4vmul) | 1 (vselr) | ceil(12/2)+1=7 |

**LSU cost** (the store-bottleneck check; STU = 1 store/cyc, but **~5.5 cyc effective per store
when ST_count/iter > 2** per R9):
```
LSU_cyc = max(ceil(LD_count/2), ST_count × store_cost)
  store_cost = 1 if ST_count/iter ≤ 2; else 5.5   [R9 store-backpressure correction]
```
D6: LD=640, ST=640 → LSU_cyc = max(320, 640×5.5) = **3520** ← predicts simd≈3649 ✓ (within 4%)
D1: LD=640, ST=160 → LSU_cyc = max(320, 160×1) = 320 ← EXU=640 dominates → simd≈690 ✓
G3: LD=64, ST=256 → LSU_cyc = max(32, 256×5.5) = **1408** ← predicts simd≈1402 ✓ (within 1%!)
G1: LD=64, ST=64 → LSU_cyc = max(32, 64×1) = 64 ← EXU=512 dominates → simd≈562 ✓ (within 6%)

**DMA cost** (wall-time driver, standalone):
```
MTE2 = 381 + in_bytes/29.5;  MTE3 = 284 + out_bytes/30.2
wall ≈ MTE2 + MTE3 + simd  (single-buffer; double-buffer hides DMA under compute)
```

### Headline conclusions

1. **All standalone converts are DMA-bound** (MTE2+MTE3 ≫ simd). Wall ≈ DMA; recipe
   choice affects wall marginally. Recipe choice matters for **fused-kernel EXU/LSU density**.

2. **D-leaf store matrix**: D1 (vor+NORM_B8, 1 store/iter, simd 699) is EXU+store-optimal.
   D6 (P0+PK4, **4 stores/iter, simd 3649**) is **LSU-store-bound** — the 4 PK4 stores
   serialize on the 1-store/cyc STU and inflate simd 5.2×. D2 is the middle ground.
   Rule: minimize ST count; the vor tree (3 ADD, dual-issuable) is cheaper than 3 extra stores.

3. **bf16→fp4 DINTLV_B32 (E2) vs DINTLV_B16+vintlv (E1)**: E2 saves 128 VINTLV (SLIDE).
   E1 is **EXU-SLIDE-bound** (128 vintlv on EXQ0); E2 shifts to **LSU-bound** (the DINTLV_B32
   load + PK4 stores dominate). Identical simd standalone (1427 vs 1426) because both are
   DMA-bound, but in a fused kernel E2 frees 128 EXQ0 slots.

4. **fp4→bf16 F1 (vselr) vs F2 (PART-held)**: F1 pays 64 VSELR (SLIDE) for natural output;
   F2 pays 0 for channelized. Both LSU-store-bound (256 ST). Choose F1 when consumer needs
   natural bf16; F2 when a follow-on convert reuses PART order.

5. **Round-trip G1 (PART-held) vs G2 (natural) vs G3 (custom-mid)**:
   - **G1** (1 store/tile): simd **595** (EXU-bound). The optimal pure round-trip.
   - **G2** (UB round-trip, 192 LD + 384 ST): simd **895** (LSU-store-bound). 1.50× slower.
     Pays the natural intermediate's windowed-narrow tax.
   - **G3** (4 PK4 stores/tile): simd **1402** (LSU-store-bound, **R9 anti-pattern**). 2.36× slower.
     Theoretically min-EXU (0 vor) but the 4 stores dominate. **The prediction model's
     `max(EXU,LSU)` failed here — corrected with the R9 store-backpressure term
     (`ST_count × 5.5` when ST>2/iter), which brings G3's prediction to 1408 (within 1% of 1402).**
   - **Exhaustive search confirms:** G1 dominates for a pure round-trip. INTLV/PK_B32 creative
     stores don't open a better point — vor already achieves the in-register merge that INTLV
     would provide at the LSU. Strategy C (custom-middle) only applies when the compute stage's
     lane pattern makes PART-order infeasible (rare; MSD is not such a case — it uses Strategy B).
