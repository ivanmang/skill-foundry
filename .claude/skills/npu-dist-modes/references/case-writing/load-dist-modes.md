# VLD Distribution Modes Reference

Complete reference for all `Dist` enum values used with `vlds` / `vld` vector load intrinsics.
Every load reads from UB (Unified Buffer) into VRF (Vector Register File).

> **Compiler header**: `__clang_cce_vector_intrinsics.h` — `enum class Dist { ... }`
> **VL (Vector Length)**: 256 bytes. Element counts per VL: 64 × B32, 128 × B16, 256 × B8.
> **Block**: 32 bytes. 8 blocks per VL.

---

## Key Rule: Loads Have No Predicates

Unlike stores and compute instructions, **load instructions do not take a predicate register**.
All 256 bytes of the destination VL are always written. If you need to mask the result,
apply a predicated compute instruction after the load.

---

## Quick Reference Table

| Dist Mode | Element Width | # VLs Loaded | Src Alignment | Summary |
|-----------|:---:|:---:|:---:|---------|
| `NORM` | any | 1 | 32 B | Contiguous load, 1 full VL |
| `BRC_B8` | B8 | 1 | 1 B | Broadcast 1 byte → 256 lanes |
| `BRC_B16` | B16 | 1 | 2 B | Broadcast 1 halfword → 128 lanes |
| `BRC_B32` | B32 | 1 | 4 B | Broadcast 1 word → 64 lanes |
| `US_B8` | B8 | 1 | 32 B | Upsample: each element duplicated |
| `US_B16` | B16 | 1 | 32 B | Upsample: each element duplicated |
| `DS_B8` | B8 | 1 | 32 B | Downsample: load every other element |
| `DS_B16` | B16 | 1 | 32 B | Downsample: load every other element |
| `BDINTLV` | block | 2 | 32 B | Block de-interleave → 2 dst regs |
| `DINTLV_B8` | B8 | 2 | 32 B | Element de-interleave → 2 dst regs |
| `DINTLV_B16` | B16 | 2 | 32 B | Element de-interleave → 2 dst regs |
| `DINTLV_B32` | B32 | 2 | 32 B | Element de-interleave → 2 dst regs |
| `UNPK_B8` | B8 | 1 | 32 B | Load half VL, repeat once in VL |
| `UNPK_B16` | B16 | 1 | 32 B | Load half VL, zero-extend 16→32 |
| `UNPK_B32` | B32 | 1 | 32 B | Load half VL, zero-extend 32→64 |
| `UNPK4_B8` | B8 | 1 | 32 B | Load 64 B, repeat 3 times in VL |
| `BLK` | block | 1 | 32 B | Load 1 block (32 B), broadcast ×8 |
| `E2B_B16` | B16 | 1 | 32 B | Each B16 element → 16 copies (block) |
| `E2B_B32` | B32 | 1 | 32 B | Each B32 element → 8 copies (block) |
| `SPLT2CHN_B8` | B8 | 1 | 32 B | Split into 2 interleaved B8 channels |
| `SPLT2CHN_B16` | B16 | 1 | 32 B | Split into 2 interleaved B16 channels |
| `SPLT4CHN_B8` | B8 | 1 | 32 B | Split into 4 interleaved B8 channels |

---

## Detailed Mode Descriptions

### NORM — Normal Contiguous Load

```
vlds(dst, src_ptr, offset, NORM);
```

Loads one full VL (256 bytes) starting at `src_ptr + offset`.
Source address must be **32-byte aligned**.

```
Memory:  [a0  a1  a2  a3  ... a63]     (B32, 256 bytes)
VRF:     [a0  a1  a2  a3  ... a63]
```

**Use case**: Default load for any contiguous tile data.

→ See [exu_softmax_bench](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp) for usage with `POST_UPDATE`.

---

### BRC_BX — Broadcast Load (X = 8, 16, 32)

```
vlds(dst, src_ptr, count, BRC_B32);          // single-element load
vlds(dst, src_ptr, count, BRC_B32, POST_UPDATE);  // auto-increment
```

Loads **1 element** from UB and broadcasts it to every lane of the destination VL.

| Variant | Elem Size | Lanes Filled | Src Alignment |
|---------|:---------:|:------------:|:-------------:|
| `BRC_B8` | 1 B | 256 | 1 B |
| `BRC_B16` | 2 B | 128 | 2 B |
| `BRC_B32` | 4 B | 64 | 4 B |

Alignment is **per-element unit** (not 32 B like most loads).

```
Memory:  [s]                              (1 element)
VRF:     [s  s  s  s  ... s]              (all lanes = s)
```

**Use case**: Loading a scalar (e.g., row-max, scaling factor) for element-wise ops.

**Live example** — softmax benchmark Phase 2 (broadcast row max):
```cpp
vlds(vb32_brc_max0, max_ptr, 1, BRC_B32, POST_UPDATE);
vmuls(vb32_brc_max0, vb32_brc_max0, scale, preg_b32_all);
```

→ See [exu_softmax_bench](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp) lines 123-124.
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — `CalcQuantizedFP8Values` uses `BRC_B32` for per-group scaling.

---

### US_BX — Upsample (X = 8, 16 only)

```
vlds(dst, src_ptr, offset, US_B16);
```

Loads elements and **duplicates each one** into two consecutive lanes.
For B16: loads 64 elements (128 B) and produces 128 B16 lanes (256 B) with each element appearing twice.
For B8: loads 128 elements and produces 256 B8 lanes.

Source must be **32-byte aligned**.

```
Memory:  [a0  a1  a2  a3  ...]            (half-VL worth)
VRF:     [a0 a0  a1 a1  a2 a2  a3 a3 ...] (each element ×2)
```

**Use case**: Doubling element density for certain interpolation or reshape patterns.

---

### DS_BX — Downsample (X = 8, 16 only)

```
vlds(dst, src_ptr, offset, DS_B16);
```

Loads from every **other** element (indices 0, 2, 4, 6, ...) to produce one VL.
For B16: reads from 256 B16 elements (512 B), taking only even-indexed ones → 128 elements in VRF.
Source must be **32-byte aligned**.

```
Memory:  [a0  a1  a2  a3  a4  a5  ...]    (2× VL worth)
VRF:     [a0  a2  a4  a6  ...]            (even indices only)
```

**Use case**: Subsampling / stride-2 access without gather.

---

### BDINTLV — Block De-interleave

```
vlds(dst_even, dst_odd, src_ptr, offset, BDINTLV);
```

Loads **2 VLs** (512 bytes = 16 blocks of 32 B each) and de-interleaves at block granularity.
Even-numbered blocks (0, 2, 4, 6) → `dst_even`, odd-numbered blocks (1, 3, 5, 7) → `dst_odd`.

Source must be **32-byte aligned**. Output is two full VLs.

```
Memory:  [blk0 blk1 blk2 blk3 blk4 blk5 blk6 blk7 | blk8 blk9 blk10 blk11 blk12 blk13 blk14 blk15]
dst_even: [blk0 blk2 blk4 blk6 blk8 blk10 blk12 blk14]    (even blocks)
dst_odd:  [blk1 blk3 blk5 blk7 blk9 blk11 blk13 blk15]    (odd blocks)
```

**Use case**: Splitting data that is interleaved at 32-byte block boundaries (e.g., NZ layout separation).

---

### DINTLV_BX — Element De-interleave (X = 8, 16, 32)

```
vlds(dst_even, dst_odd, src_ptr, offset, DINTLV_B32);          // B32
vlds(dst_even, dst_odd, src_ptr, offset, DINTLV_B16);          // B16
vlds(dst_even, dst_odd, src_ptr, offset, DINTLV_B8);           // B8
```

Loads **2 VLs** and de-interleaves at **element** granularity:
- Even-indexed elements → `dst_even` (Vd)
- Odd-indexed elements → `dst_odd` (Vd+1)

Source must be **32-byte aligned**.

| Variant | Elements Read | Per Dst Reg |
|---------|:------------:|:-----------:|
| `DINTLV_B32` | 128 × B32 (512 B) | 64 × B32 each |
| `DINTLV_B16` | 256 × B16 (512 B) | 128 × B16 each |
| `DINTLV_B8`  | 512 × B8  (512 B) | 256 × B8 each |

```
Memory:  [a0  a1  a2  a3  a4  a5  ...]    (2 VLs interleaved)
dst_even: [a0  a2  a4  a6  ...]           (even-index elements)
dst_odd:  [a1  a3  a5  a7  ...]           (odd-index elements)
```

**Critical use cases**:

1. **Pairwise reduction**: Load 2 rows with DINTLV, then `vmax`/`vadd` the halves for instant 2:1 reduce.
2. **Type narrowing** (f32→f16/bf16): DINTLV_B32 splits even/odd, then `vcvt PART_EVEN` + `vcvt PART_ODD` + `vor` merges the narrowed halves.
3. **Quantization** (MXFP8): DINTLV separates elements for paired `vcvt` operations.

**Live example** — softmax benchmark Phase 1 (row-max with pairwise reduce):
```cpp
vlds(vb32_in_even, vb32_in_odd, src_ub, ubN, DINTLV_B32, POST_UPDATE);
vmax(vb32_max, vb32_in_even, vb32_in_odd, preg_b32_all);
vcmax(vb32_row_max, vb32_max, preg_b32_all, MODE_ZEROING);
```

→ See [exu_softmax_bench](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp) lines 99-106.
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — `AbsReduceMax_f32_opt` uses DINTLV_B32 for 4-VL unrolled max-reduce.
→ See [vpto-use-cases.md](../pto-isa/a5_intrinsic/vpto-use-cases.md) — Pattern B (narrowing f32→bf16) uses DINTLV for even/odd split.
→ See [debugging/ub-predicate-debugging.md](../debugging/ub-predicate-debugging.md) — DINTLV_B16 predicate bug: round-robin distribution breaks sequential predicate assumptions.

---

### UNPK_BX — Unpack / Repeat-Half (X = 8, 16, 32)

```
vlds(dst, src_ptr, offset, UNPK_B16);
```

Loads **half** a VL worth of data and repeats (or zero-extends to wider element) to fill the full VL.

| Variant | Source Bytes | Elements In | Effect |
|---------|:-----------:|:----------:|--------|
| `UNPK_B8` | 128 B | 128 × B8 | 128 elements loaded, then repeated once → 256 × B8 |
| `UNPK_B16` | 128 B | 64 × B16 | Zero-extends each B16 → B32 (128 B16 → 64 B32 in VRF) |
| `UNPK_B32` | 128 B | 32 × B32 | Zero-extends each B32 → B64 (64 B32 → 32 B64 in VRF) |

Source must be **32-byte aligned**.

For UNPK_B8 (pure repeat):
```
Memory:  [a0  a1  a2 ... a127]            (128 bytes)
VRF:     [a0  a1 ... a127  a0  a1 ... a127]  (repeated)
```

For UNPK_B16 (widening):
```
Memory:  [a0  a1  ... a63]                (64 × B16 = 128 bytes)
VRF:     [a0_32  a1_32  ... a63_32]       (64 × B32, zero-extended)
```

**Use case**: Type widening conversions (f16→f32, bf16→f32, i8→i16). The widening happens
in the load path for free — no extra ALU cycle.

> **Measured note on `UNPK_B8` (2026-11-25, A5 model, CANN 9.1.0-beta.3):** it does **not** repeat. It loads
> 128 bytes and zero-extends each one to a 16-bit lane: *byte j in the low byte of 16-bit lane j*, so 32-bit
> word *w* holds source bytes `2w` and `2w+1` in byte slots 0 and 2. Evidence (golden, output bit-identical to a
> numpy reference): the vendor `AntiquantVFImplW8D64` (`UNPK_B8` + `vcvt(f16, s8, b8 mask, PART_EVEN)` gives the
> 128 values in order), and the fp8 / fp4 dequant kernels built on it —
> `vcvt(f32, f8e4m3, PART_P0)` / `PART_P2` after `UNPK_B8` are the **even / odd element streams**, the load
> side of the intermediate layout in [intermediate-layouts.md](intermediate-layouts.md) §2. With a repeat,
> word *w* would hold bytes `4w mod 128` … and `PART_P0` would return bytes 0, 4, 8 … twice. Treat the "pure
> repeat" picture above as unverified for this toolchain.

→ See [vpto-use-cases.md](../pto-isa/a5_intrinsic/vpto-use-cases.md) — Pattern A (widening f16→f32): `vlds UNPK_B16` + `vcvt PART_EVEN`.
→ See [load_store_verification_plan.md](../pto-isa/verification/load_store_verification_plan.md) — UNPK_B8/B16/B32 verification entries with TCvt examples.

---

### UNPK4_B8 — Quad-Repeat (B8 only)

```
vlds(dst, src_ptr, offset, UNPK4_B8);
```

Loads **64 bytes** (64 × B8 elements) and repeats them **3 more times** to fill the 256-byte VL (total 4 copies).

Source must be **32-byte aligned**.

```
Memory:  [a0 a1 ... a63]                  (64 bytes)
VRF:     [a0..a63 | a0..a63 | a0..a63 | a0..a63]  (4× repeated)
```

**Use case**: Replicating small lookup tables or constant blocks across the full VL.

> **Measured note (2026-11-24, A5 model, CANN 9.1.0-beta.3):** after `vlds(..., UNPK4_B8)`,
> `vcvt PART_P0` delivers the **64 loaded bytes in order** (fp8 → f32, fp4 → bf16), and in
> `AntiMxQuantDequant` the same load, read as 32-bit words and shifted left by 23, builds one f32 scale
> per word — so the other three bytes of each word are zero. Both agree with *packed byte j in the low
> byte of 32-bit word j* and rule out the 4-consecutive-copies picture above on this toolchain (with
> 4 copies `PART_P0` would return bytes 0, 4, 8, … each four times).
> The evidence is golden PASS, not a register dump: `DequantMXFp4`, `DequantMXFp8`,
> `AntiMxQuantDequant`, `AntiMxQuantDintlvB8Vf` (3 cases).
> **Unverified:** what `PART_P1..P3` return after this load (kernel headers report zeros, or byte
> offsets 2 / 1 on an earlier toolchain) and the register content for a `vector_s4x2` destination
> (`b4Tob8CastKernel` stores it raw as the int4 → int8 result). Use `PART_P0` only — four loads per
> 256 bytes — and dump the register before depending on anything else.
> → [intermediate-layouts.md](intermediate-layouts.md) §2.

---

### BLK — Block Broadcast (a.k.a BEC_BLK)

```
vlds(dst, src_ptr, offset, BLK);
```

Loads **1 block (32 bytes)** and broadcasts it across all 8 block positions in the VL.
Result: 8 copies of the same 32-byte block = 256 bytes.

Source must be **32-byte aligned**.

```
Memory:  [blk0]                            (32 bytes)
VRF:     [blk0 blk0 blk0 blk0 blk0 blk0 blk0 blk0]  (8 copies)
```

**Use case**: Row-expansion operations (`trowexpandmul`, `trowexpanddiv`, `trowexpandsub`) where
a single row of scalars must be broadcast to every block.

→ See [vpto-use-cases.md](../pto-isa/a5_intrinsic/vpto-use-cases.md) — Load Modes table: `BLK` used by `trowexpandmul/div/sub`.
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — gather index generation: `vlds(vbase, basePtr, 0, BLK)` to replicate base indices.

---

### E2B_BX — Element-to-Block Broadcast (X = 16, 32)

```
vlds(dst, src_ptr, offset, E2B_B32);
vlds(dst, src_ptr, count, E2B_B16, POST_UPDATE);
```

Broadcasts each element to fill its **entire block** (32 bytes):

| Variant | Elements Read | Copies per Element | Total |
|---------|:------------:|:-----------------:|:-----:|
| `E2B_B16` | 8 × B16 (16 B) | 16 copies each | 8 blocks × 16 × B16 = 256 B |
| `E2B_B32` | 8 × B32 (32 B) | 8 copies each | 8 blocks × 8 × B32 = 256 B |

Source must be **32-byte aligned**.

For E2B_B32:
```
Memory:  [s0  s1  s2  s3  s4  s5  s6  s7]   (8 × B32 = 32 bytes)
VRF:     [s0×8 | s1×8 | s2×8 | ... | s7×8]  (each element fills its 32B block)
```

For E2B_B16:
```
Memory:  [s0  s1  s2  s3  s4  s5  s6  s7]   (8 × B16 = 16 bytes)
VRF:     [s0×16 | s1×16 | ... | s7×16]      (each element fills its 32B block)
```

**Use case**: Per-group scaling in quantization — each group's scale factor is broadcast
to all elements in that group's block position.

→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — `CalcQuantizedFP8Values_Unroll2` uses `E2B_B32` for scaling, B16 path uses `E2B_B16`.
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — gather index generation: `vlds(voff, offPtr, 8, E2B_B16, POST_UPDATE)`.

---

### SPLT2CHN_BX — Split into 2 Channels (X = 8, 16)

```
vlds(dst, src_ptr, offset, SPLT2CHN_B16);
vlds(dst, src_ptr, offset, SPLT2CHN_B8);
```

Splits input blocks into **2 interleaved channels**. Takes elements from consecutive blocks
and interleaves them at element granularity.

Given input blocks [blk0, blk1, blk2, blk3, ...]:
```
Output: [blk0[0], blk1[0], blk0[1], blk1[1], blk0[2], blk1[2], ...]
```

Pairs of blocks are interleaved element-by-element: first element from block 0, first element
from block 1, second from block 0, second from block 1, etc.

Source must be **32-byte aligned**.

**Use case**: Preparing input for `vcvt` type conversion, which operates on even/odd channels.
When converting between element widths (e.g., b32→b8), the converter expects data arranged
in 2 or 4 interleaved channels. `SPLT2CHN` arranges the source data into the channel layout
that `vcvt` with `PART_EVEN`/`PART_ODD` expects.

---

### SPLT4CHN_B8 — Split into 4 Channels (B8 only)

```
vlds(dst, src_ptr, offset, SPLT4CHN_B8);
```

Same concept as SPLT2CHN but interleaves from **4 consecutive blocks**.
B8 input only.

Given input blocks [blk0, blk1, blk2, blk3]:
```
Output: [blk0[0], blk1[0], blk2[0], blk3[0], blk0[1], blk1[1], blk2[1], blk3[1], ...]
```

Source must be **32-byte aligned**.

**Use case**: Input preparation for `vcvt` when converting from b32 to b8 (4:1 narrowing).
The converter has 4 channels (PART_P0/P1/P2/P3), so the source must be arranged with
elements from 4 blocks interleaved.

---

## POST_UPDATE — Auto-Increment Addressing

Any `vlds` call can append `POST_UPDATE` as the last argument to auto-increment the
source pointer after the load completes:

```cpp
vlds(dst, src_ptr, count, NORM, POST_UPDATE);
// src_ptr is now advanced by (count * element_size) bytes
```

This is the standard pattern for iterating through UB in a loop without manual pointer
arithmetic. The stride/count parameter controls the increment.

For dual-destination modes (DINTLV, BDINTLV), the pointer advances by **2 VLs** worth.

---

## Alignment Summary

| Alignment | Modes |
|:---------:|-------|
| **1 B** | `BRC_B8` |
| **2 B** | `BRC_B16` |
| **4 B** | `BRC_B32` |
| **32 B** | Everything else (NORM, US, DS, DINTLV, BDINTLV, UNPK, BLK, E2B, SPLT, UNPK4) |

---

## Pattern Cookbook

### Pairwise Max Reduction (DINTLV → vmax → vcmax)

Load 2 rows of f32, take element-wise max, then cross-lane max:
```cpp
vlds(v_even, v_odd, src_ub, cols, DINTLV_B32, POST_UPDATE);
vmax(v_max, v_even, v_odd, preg_b32_all);
vcmax(v_row_max, v_max, preg_b32_all, MODE_ZEROING);
```
Result: `v_row_max` contains the maximum across 2 rows × all columns.

### Scalar Broadcast + Element-wise Multiply (BRC → vmuls)

Load a single scaling factor and multiply across a full VL:
```cpp
vlds(v_scale, scale_ptr, 1, BRC_B32, POST_UPDATE);
vmuls(v_data, v_data, scale, preg_b32_all);
```

### Type Narrowing f32→f16 (DINTLV → vcvt → vor)

Split 2 VLs of f32 into even/odd, convert each half to f16, merge:
```cpp
vlds(v_even, v_odd, src, offset, DINTLV_B32, POST_UPDATE);
vcvt(v_f16_even, v_even, preg_b32_all, ROUND_R, RS_ENABLE, PART_EVEN, MODE_ZEROING);
vcvt(v_f16_odd,  v_odd,  preg_b32_all, ROUND_R, RS_ENABLE, PART_ODD,  MODE_ZEROING);
vor(v_f16_merged, v_f16_even, v_f16_odd, preg_b16_all, MODE_ZEROING);
vsts(v_f16_merged, dst, cols, NORM_B16, preg_b16_all, POST_UPDATE);
```

### Type Widening f16→f32 (UNPK → vcvt)

Load f16 with zero-extension to f32, then convert:
```cpp
vlds(v_wide, src, offset, UNPK_B16);
vcvt(v_f32, v_wide, preg_b16, ROUND_R, PART_EVEN);
```

### Per-Group Scaling (E2B → vmul)

Broadcast each group's scale factor to its block, then multiply:
```cpp
vlds(v_scaling, scale_ptr, 8, E2B_B32, POST_UPDATE);
vmul(v_result, v_data, v_scaling, preg_b32_all);
```

---

## Compiler Interface

All dist modes are defined in the CCE header as `constexpr` type aliases:

```cpp
#include <__clang_cce_vector_intrinsics.h>

// Load: enum class Dist
constexpr NormType NORM;
constexpr BRC_B32_Type BRC_B32;
constexpr DINTLV_B32_Type DINTLV_B32;
// ... etc.

// Store: enum class DistVST (separate enum — see store-dist-modes.md)
constexpr NORM_B32_Type NORM_B32;
// ... etc.
```

The `vlds` overloads are selected by the Dist type passed as an argument.
Single-destination modes use `vlds(dst, ptr, count, DIST, ...)`.
Dual-destination modes use `vlds(dst1, dst2, ptr, count, DIST, ...)`.

→ See [store-dist-modes.md](store-dist-modes.md) for the complementary store distribution modes.
→ See [architecture/isa-reference.md](../architecture/isa-reference.md) for how these appear in simulator log dumps.
→ See [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.3 for VLD throughput/latency (9 cycles).
