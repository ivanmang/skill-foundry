# Interleave and Deinterleave Patterns on A5

`vintlv` (interleave) and `vdintlv` (deinterleave) are element-level shuffle operations
on the SLIDE sub-unit. They are essential building blocks for type conversion channeling,
upsampling, reduce pre-processing, and data reformatting.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)
> **Pipeline reference**: → [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.1 SLIDE sub-unit

---

## Pipeline Constraints

Both `vintlv` and `vdintlv` are **SLIDE** instructions:

| Property | Value |
|----------|-------|
| Sub-unit | SLIDE |
| EXQ allocation | **EXQ0 only** (alloc option = 0) |
| Throughput | ~1 cycle |
| Latency | ~10 cycles (validated from ISU trace in TMOV_ZZ) |
| Dual-issue | **No** — cannot dual-issue with other SLIDE ops |
| Can overlap with | ADD, MUL, LNEXP on EXQ1 (different sub-units on same EXU) |

Since SLIDE ops serialize on EXQ0, minimize the number of `vintlv`/`vdintlv` calls
in tight loops. When possible, use DINTLV load dist modes (which execute on the LSU,
not the SLIDE sub-unit) instead of separate `vdintlv` instructions.

---

## 1. Deinterleave (vdintlv)

### Signature

```cpp
void vdintlv(vector_T &dst_even, vector_T &dst_odd, vector_T src0, vector_T src1);
```

Supported types: `s32`/`u32`/`f32` (v64), `s16`/`u16`/`f16`/`bf16` (v128),
`s8`/`u8`/`f8e4m3`/`f8e5m2`/`f8e8m0` (v256), `s64`/`u64` (v32).

### Semantics

Separates two source VLs into even-index and odd-index streams:

```
src0:      [a0  a1  a2  a3  ... a(N-1)]
src1:      [b0  b1  b2  b3  ... b(N-1)]

Concatenated: [a0 a1 a2 a3 ... a(N-1) b0 b1 b2 b3 ... b(N-1)]
               ^even ^odd ^even ^odd    ^even ^odd ...

dst_even:  [a0  a2  a4  ... a(N-2)  b0  b2  ... b(N-2)]   (all even indices)
dst_odd:   [a1  a3  a5  ... a(N-1)  b1  b3  ... b(N-1)]   (all odd indices)
```

### Primary Use Cases

#### 1a. Separating Even/Odd for Type Conversion (vcvt Channeling)

When converting from a smaller type (e.g., B16) to a larger type (e.g., B32), `vcvt`
operates on "channels" — even elements go to one output VL, odd elements to another.
Use `vdintlv` to prepare the channeled input:

```cpp
// B16 → B32 conversion: 128 bf16 elements → 2 × 64 f32 elements
vdintlv(vb16_even, vb16_odd, vb16_input, vb16_zeros);
vcvt(vb32_out0, vb16_even, preg_b16, PART_P0);  // even channel → f32
vcvt(vb32_out1, vb16_odd,  preg_b16, PART_P0);  // odd channel → f32
```

Or combine with a DINTLV load for a zero-copy pipeline:

```cpp
// Load-dintlv-convert-store pipeline (no separate vdintlv needed)
vlds(vb16_ch0, vb16_ch1, srcPtr, offset, DINTLV_B16);  // LSU: even/odd split on load
vcvt(vb32_0, vb16_ch0, preg, PART_P0);
vcvt(vb32_1, vb16_ch1, preg, PART_P0);
vsts(vb32_0, dstPtr, 2*i,   NORM_B32, preg32);
vsts(vb32_1, dstPtr, 2*i+1, NORM_B32, preg32);
```

→ Real usage: `TCvt.hpp` — B8 → B16 and B16 → B32 conversion pipelines.

#### 1b. 4-Channel Deinterleave (B32 → B8 Conversion)

For B32 → B8 (4:1 packing), you need 4 channels. Chain two levels of `vdintlv`:

```cpp
// First level: split into 2 streams
vdintlv(stream_02, stream_13, input_0, input_1);
// Second level: split each stream into 2 more
vdintlv(ch0, ch2, stream_02, zero);
vdintlv(ch1, ch3, stream_13, zero);
// Now ch0..ch3 are the 4 channels for vcvt with PART_P0..PART_P3
```

→ Real usage: `THistogram.hpp` — byte-level deinterleave with `(vector_u8 &)` casts.

#### 1c. Reduce Pre-Processing (Pairwise Max/Sum)

Deinterleave can separate adjacent pairs for tree-style reduction:

```cpp
// Pairwise max: reduce 128 elements to 64 by taking max of adjacent pairs
vdintlv(vreg_even, vreg_odd, vreg_data0, vreg_data1);
vmax(vreg_reduced, vreg_even, vreg_odd, preg);
```

→ Real usage: `TQuant.hpp` `AbsReduceMax_f32_opt` — `vdintlv` + `vmax` before `vcgmax`.

---

## 2. Interleave (vintlv)

### Signature

```cpp
void vintlv(vector_T &dst0, vector_T &dst1, vector_T src0, vector_T src1);
```

Same type support as `vdintlv`.

### Semantics

Interleaves elements from two source VLs into two output VLs:

```
src0:  [a0  a1  a2  ... a(N/2-1) a(N/2)  ... a(N-1)]
src1:  [b0  b1  b2  ... b(N/2-1) b(N/2)  ... b(N-1)]

dst0:  [a0  b0  a1  b1  ... a(N/2-1)  b(N/2-1)]   (first half interleaved)
dst1:  [a(N/2) b(N/2) a(N/2+1) b(N/2+1) ... a(N-1) b(N-1)]  (second half interleaved)
```

For B32 (N=64):
```
dst0:  [a0 b0 a1 b1 ... a31 b31]    (64 elements from first halves)
dst1:  [a32 b32 a33 b33 ... a63 b63] (64 elements from second halves)
```

### Primary Use Cases

#### 2a. Scaling Duplication (Self-Interleave)

When each scaling factor applies to 2 adjacent elements, interleave a register with itself:

```cpp
// Duplicate each scaling factor: [s0 s1 s2 ...] → [s0 s0 s1 s1 s2 s2 ...]
vintlv(vb32_scaling_0, vb32_scaling_1, vb32_scaling, vb32_scaling);
vsts(vb32_scaling_0, scalingPtr, 2*i,   NORM_B32, preg);
vsts(vb32_scaling_1, scalingPtr, 2*i+1, NORM_B32, preg);
```

→ Real usage: `TQuant.hpp` `ExtractB8ExponentAndScaling` — duplicating per-group scaling.

#### 2b. Upsampling Before Store

If you need to store a VL twice (e.g., doubling each element for a wider output),
`vintlv` with zero produces an upsampled output:

```cpp
// Upsample: [a0 a1 a2 ...] → [a0 0 a1 0 a2 0 ...]
vintlv(vb32_up0, vb32_up1, vb32_data, vb32_zero);
```

Alternatively, use the `INTLV` store dist mode (`INTLV_B32`) which performs the
interleave on the store path (on the LSU, not SLIDE):

```cpp
// INTLV store: interleaves during store, no SLIDE instruction needed
vsts(vreg_data, dstPtr, offset, INTLV_B32, preg);
```

Prefer the INTLV store dist mode over `vintlv` + `NORM` store when the interleave
is only needed for memory layout — it avoids a SLIDE instruction entirely.

→ See [store-dist-modes.md](store-dist-modes.md) for INTLV store dist details.

#### 2c. Type Conversion Output Assembly

After B32 → B16 or B32 → B8 conversion (which produces partial outputs), `vintlv`
reassembles the channels:

```cpp
// B8 → B16 via UNPK load + interleave with zeros + convert
vlds((RegTensor<uint8_t> &)v_input, (__ubuf__ uint8_t *)src, offset, UNPK_B8);
vintlv((RegTensor<uint8_t> &)v_lo, (RegTensor<uint8_t> &)v_hi,
       (RegTensor<uint8_t> &)v_input, (RegTensor<uint8_t> &)v_zero);
vcvt(v_out0, v_lo, preg, PART_P0);
vcvt(v_out1, v_hi, preg, PART_P0);
```

→ Real usage: `TCvt.hpp` — UNPK load + vintlv with zero for B8 → B16 widening.

#### 2d. Index Vector Construction

For row-reduce-with-index operations, `vintlv` packs value/index pairs:

```cpp
vintlv(vregOutput0, vregOutput1, vregIdxEven, vregIdxOdd);
vcvt(outputEven, vregOutput0, preg, PART_EVEN);
vcvt(outputOdd,  vregOutput0, preg, PART_ODD);
vintlv(outputIndex0, outputIndex1, outputEven, outputOdd);
```

→ Real usage: `TColReduceIdx.hpp` — packing column indices with reduction results.

#### 2e. Random Number Reordering

```cpp
vintlv(tmpL0, tmpH0, ctr0, ctr2);
vintlv(tmpL1, tmpH1, ctr1, ctr3);
vintlv(ctr0, ctr1, tmpL0, tmpL1);
vintlv(ctr2, ctr3, tmpH0, tmpH1);
```

→ Real usage: `TRandom.hpp` — reordering Philox counter outputs to normal generation order.

---

## 3. DINTLV Load vs vdintlv Instruction

Two ways to deinterleave — via the **LSU** (load dist mode) or via the **SLIDE sub-unit**:

| Method | Unit | Uses SLIDE? | Input | Alignment |
|--------|------|:-----------:|-------|:---------:|
| `vlds(dst0, dst1, ptr, off, DINTLV_BX)` | LSU | No | Memory (UB) | 32B |
| `vdintlv(dst0, dst1, src0, src1)` | EXU (SLIDE) | Yes | Registers | N/A |

**Prefer DINTLV load** when the data is coming from UB anyway — it avoids occupying the
SLIDE sub-unit. Use `vdintlv` when the data is already in registers (e.g., after a
previous computation).

**Cost comparison**:
- DINTLV load: ~9-10 cycles (LSU latency), no SLIDE cost, can issue 1/cycle from LDQ
- `vdintlv`: ~10 cycles (SLIDE latency), blocks EXQ0, cannot dual-issue with other SLIDE

---

## 4. Efficiency Considerations

### Instruction Mix Planning

In a kernel with `vcgmax` (SLIDE) + `vdintlv` (SLIDE) + `vadd` (ADD):

```
Cycle N:    vdintlv on EXQ0  |  vadd on EXQ1     ← dual-issue OK (different sub-units)
Cycle N+1:  vcgmax on EXQ0   |  vadd on EXQ1     ← dual-issue OK
Cycle N+2:  vdintlv on EXQ0  |  vmul on EXQ1     ← dual-issue OK
Cycle N+3:  vcgmax on EXQ0   |  (nothing on EXQ1) ← wasted EXQ1 slot if no more ADD/MUL
```

The SLIDE ops serialize on EXQ0 but non-SLIDE ops can fill EXQ1 in parallel.
Aim for a 1:1 ratio of SLIDE to non-SLIDE instructions to keep both EXQs busy.

### When to Use INTLV Store Instead of vintlv

If the only reason for `vintlv` is to interleave data before a store, use the INTLV
store dist mode instead (`INTLV_B32`, `INTLV_B16`, `INTLV_B8`). This moves the
interleave to the LSU/store path and frees the SLIDE sub-unit.

→ See [store-dist-modes.md](store-dist-modes.md) for complete store dist mode reference.

### Load-Convert-Store Pipeline Optimization

For type conversion (e.g., bf16 → fp32), the optimal pipeline avoids `vdintlv` entirely:

```
Load (DINTLV_B16) → vcvt (even) + vcvt (odd) → Store (NORM_B32) × 2
```

vs the slower alternative:

```
Load (NORM) → vdintlv (SLIDE!) → vcvt (even) + vcvt (odd) → Store (NORM_B32) × 2
```

The first pipeline uses zero SLIDE instructions; the second uses one per iteration.

---

## Related Documents

→ [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — SLIDE sub-unit, EXQ allocation, throughput/latency table
→ [load-dist-modes.md](load-dist-modes.md) — DINTLV_BX load modes (LSU-based deinterleave)
→ [store-dist-modes.md](store-dist-modes.md) — INTLV_BX store modes (LSU-based interleave)
→ [reduce-patterns.md](reduce-patterns.md) — vdintlv used in reduce pre-processing
→ [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — Complete DINTLV + vdintlv + vcgmax pipeline
