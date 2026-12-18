# Compare, Select, and Rearrange Patterns on A5 — and `vselrv2` on A6

Conditional selection and element rearrangement within vector registers. These patterns
cover branch-free per-lane selection (`vsel`), small intra-VL gathers (`vselr`), and
block-scoped rearrangement (`vselrv2`).

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101 / 3510, Ascend950PR_9599); §4A is A6 (`__NPU_ARCH__` 9201 / 9202,
> CANN 9.2.0-beta.2 header). **`vselrv2` is an A6-only instruction** (§4A); §4 keeps the A5 view of it.

---

## 1. Vector Compare (vcmp / vcmps)

Compare generates a **predicate mask** — the input to `vsel` or predicated operations.

### Signatures

```cpp
// Compare vector vs scalar immediate
vcmps_lt(pred_dst, vreg_src, imm, pred_mask);   // pred[i] = (src[i] < imm)
vcmps_le(pred_dst, vreg_src, imm, pred_mask);
vcmps_gt(pred_dst, vreg_src, imm, pred_mask);
vcmps_ge(pred_dst, vreg_src, imm, pred_mask);
vcmps_eq(pred_dst, vreg_src, imm, pred_mask);
vcmps_ne(pred_dst, vreg_src, imm, pred_mask);

// Compare vector vs vector
vcmp_lt(pred_dst, vreg_a, vreg_b, pred_mask);
vcmp_le(pred_dst, vreg_a, vreg_b, pred_mask);
vcmp_gt(pred_dst, vreg_a, vreg_b, pred_mask);
vcmp_ge(pred_dst, vreg_a, vreg_b, pred_mask);
vcmp_eq(pred_dst, vreg_a, vreg_b, pred_mask);
vcmp_ne(pred_dst, vreg_a, vreg_b, pred_mask);
```

| Property | Value |
|----------|-------|
| Sub-unit | ADD |
| Throughput | 1 cycle |
| Latency | 5 cycles |
| Dual-issue | Yes (EXQ0 ⇄ EXQ1) |
| Output | Predicate register (`vector_bool`) |

→ Real usage: `TQuant.hpp` — `vcmps_ne` for NaN detection (`!= 0xFF`), `vcmps_ge` for clamp thresholds.
→ Real usage: `Div754.hpp` / `TSqrtHp.hpp` — comparison chains for IEEE-754 special cases (subnormals, infinities).

---

## 2. Vector Select (vsel)

Per-lane conditional selection between two source vectors based on a predicate mask.

### Signature

```cpp
void vsel(vector_T &dst, vector_T src0, vector_T src1, vector_bool mask);
// dst[i] = mask[i] ? src0[i] : src1[i]
```

Supported types: `u8`/`s8`, `u16`/`s16`/`f16`/`bf16`, `u32`/`s32`/`f32`, `f8e4m3`/`f8e5m2`/`f8e8m0`.

| Property | Value |
|----------|-------|
| Sub-unit | ADD |
| Throughput | 1 cycle |
| Latency | 5 cycles |
| Dual-issue | Yes (EXQ0 ⇄ EXQ1) |

### The Compare→Select Pattern

The most common pattern is compare-then-select, which implements branch-free conditional logic:

```cpp
// Clamp values: if src > threshold, use threshold; else keep src
vector_bool preg_cmp;
vcmps_gt(preg_cmp, vreg_src, threshold, preg_all);
vsel(vreg_dst, vreg_threshold, vreg_src, preg_cmp);
// Equivalent to: dst[i] = (src[i] > threshold) ? threshold : src[i]
```

### Common Use Cases

**NaN / special-value handling** (quantization):
```cpp
// Replace NaN exponents with sentinel value
vcmps_ne(preg_not_nan, vreg_exp, 0xFF, preg_all);
vsel(vreg_exp, vreg_exp, vreg_sentinel, preg_not_nan);
// If exp == 0xFF (NaN), use sentinel; else keep exp
```

**Conditional rescaling** (FlashAttention):
```cpp
// Select between rescaled and original accumulator
vcmp_gt(preg_rescale, vreg_new_max, vreg_old_max, preg_all);
vsel(vreg_acc, vreg_rescaled_acc, vreg_acc, preg_rescale);
```

**Remainder sign correction** (`TRem.hpp`):
```cpp
vadd(tmp, dst, src1, preg);   // tmp = dst + divisor
vsel(dst, tmp, dst, preg_neg); // if dst < 0, use tmp
```

**Tile-level masked blend** (`TSel.hpp`):
```cpp
// TSel: per-lane blend of two source tiles using a mask tile
vlds(vreg0, src0, offset, NORM);
vlds(vreg1, src1, offset, NORM);
plds(maskReg, mask, mask_offset, pldsMode);  // load mask from UB
vsel(vreg_dst, vreg0, vreg1, maskReg);
vsts(vreg_dst, dst, offset, distValue, preg);
```

→ Real usage: `TQuant.hpp`, `Div754.hpp`, `TSqrtHp.hpp`, `TLog_Custom.hpp`, `TPow.hpp`,
  `TRowReduceIdx.hpp`, `TColReduceIdx.hpp`, `TSel.hpp`, `TSels.hpp`, `TRem.hpp`.

---

## 3. Vector Select-Rearrange (vselr) — Small Intra-VL Gather

`vselr` is a **register-level gather** where the index vector selects which element from
the source goes to each output position. Indices are bounded by the VL length in elements.

### Signature

```cpp
void vselr(vector_T &dst, vector_T src, vector_IDX idx);
// dst[i] = src[idx[i]]
```

- `src`: source data vector
- `idx`: index vector (unsigned integer type matching element size)
- If index exceeds VL element count, the **least significant bits** are used
  (i.e., for B32 with 64 elements, only bits [5:0] matter — effectively `idx[i] % 64`)

Supported pairs: `(u8,u8)`, `(s8,u8)`, `(u16,u16)`, `(s16,u16)`, `(f16,u16)`, `(bf16,u16)`,
`(u32,u32)`, `(s32,u32)`, f8 types with u8.

### Key Use Case: Byte Lane Packing for Type Conversion

After converting B32 → B8 via `vcvt` with `PART_P0`, the output bytes are at positions
0, 4, 8, 12, ... (every 4th byte in the B32 register). `vselr` compacts them:

```cpp
// Build index vector: [0, 4, 8, 12, ..., 252] to extract every 4th byte
vector_u8 v_idx;
vci((vector_s8 &)v_idx, (int8_t)0, INC_ORDER);  // [0, 1, 2, ..., 255]
vmuls((vector_s16 &)v_idx, (vector_s16 &)v_idx, (int16_t)4, preg_idx);  // [0, 4, 8, ...]

// After vcvt places bytes at positions 0, 4, 8, ...
vcvt(v_output, v_input, preg, PART_P0);
vselr((RegTensor<uint8_t> &)v_packed, (RegTensor<uint8_t> &)v_output, (RegTensor<uint8_t> &)v_idx);
// v_packed now has contiguous bytes [b0, b1, b2, ...]
vsts((RegTensor<uint8_t> &)v_packed, dst, offset, NORM_B8, preg_b8);
```

→ Real usage: `TCvt.hpp` — all B32→B8 and hifloat8 conversion paths use this exact pattern.

### Performance Characteristics

| Property | Value |
|----------|-------|
| Sub-unit | Likely SLIDE or specialized (no validated measurement yet) |
| Notes | More efficient than `vgather2` for intra-register rearrangement since no UB access |

---

## 4. Block-Scoped Rearrange (vselrv2)

`vselrv2` is a **block-local** version of `vselr`. Each block (32 bytes) is rearranged
independently — indices only select within the block they belong to.

### Signature

```cpp
void vselrv2(vector_T &dst, vector_T src, vector_IDX idx);
// For each block b:
//   dst[b*blk_elems + i] = src[b*blk_elems + idx[b*blk_elems + i]]
```

- For B16 (16 elements per block): each index is in range [0, 15]; for B8 (A6): [0, 31]
- Indices exceeding the block size wrap to the LSBs

**Element types**: B16 `(u16,u16)`, `(s16,u16)`, `(f16,u16)`, `(bf16,u16)`; on A6 also B8
`(u8,u8)`, `(s8,u8)`, `(f8e4m3,u8)`, `(f8e5m2,u8)`, `(f8e8m0,u8)`, `(f8e6m2,u8)`. No 32-bit type.

### When to Use

`vselrv2` is useful when you need per-block permutations — for example, rearranging
elements within each 32B block without affecting elements in other blocks. This is more
restrictive but potentially cheaper than `vselr` since the hardware only needs to route
within each block. **It is an A6-only instruction**: on A6 it runs on the SLIDE unit's own
queue (latency 10, throughput 1) where `vselr` is 13 / 4 — §4A has the use cases.

### Comparison

| Instruction | Scope | Element Range | Types | Queue · latency / throughput |
|------------|-------|:-------------:|-------|---|
| `vselr` | Entire VL | 0..VL_elems-1 | B8, B16, B32, f8 | A5: SLIDE on EXQ0 · 13 / 4; A6: LNQ · 13 / 4 |
| `vselrv2` (A6 only) | Per-block (32B) | 0..blk_elems-1 | B16; B8 on A6 | A6: LNQ · 10 / 1 |
| `vgather2` | Entire UB | Any UB address | B16, B32 | LSU · 28 / — |

### 4A. `vselrv2` on A6 — use cases

> **`vselrv2` is an A6-only instruction.** Do not spell it on A5. (The compiler header also declares the
> 16-bit forms under `__NPU_ARCH__ == 3510`; that guard is not a licence — the owner's word and the A6 ISA
> notes are what count.) Everything below is **compile-checked** on `dav-920r1-vec` (CANN 9.2.0-beta.2) and
> **not executed**: the box that wrote it has no A6 model. Cost figures are the documented ones of
> [../architecture/a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) §6: SLIDE unit, on A6 its own
> queue (LNQ / EXU2) — **latency 10, throughput 1**, against `vselr` 13 / 4 (one per four cycles) and no
> longer on the queue that issues ADD / MUL. So yes, it uses the slide unit, and it is the cheaper select-
> rearrange on A6; neither number was measured here.

**Header facts** (`__clang_cce_vector_intrinsics.h`, CANN 9.2.0-beta.2):

```cpp
void vselrv2(vector_T &dst, vector_T src0, vector_u8  idx);   // T = u8, s8, f8e4m3, f8e5m2, f8e8m0, f8e6m2  (A6 only)
void vselrv2(vector_T &dst, vector_T src0, vector_u16 idx);   // T = u16, s16, f16, bf16
```

No 32-bit element type: an `f32` register is driven through its 16-bit lanes (use case 4).
`dst[b*E + i] = src[b*E + idx[b*E + i]]` for every 32-byte block `b`, `E` = 16 (B16) or 32 (B8) elements.
The index register is a full vector: build it **once, outside the loop**. The integer ops take vector operands
only, so constants are broadcast registers; on A6 the shift amount of `vshr` / `vshl` is a vector of the same
unsigned type as the data.

```cpp
// lane position inside the block, for B16 (for B8: vci(vector_s8), mask 31)
vector_s16 vci_s16;  vci(vci_s16, (int16_t)0, INC_ORDER);
vector_u16 c15, c3, c1, im;
vbr(c15, (uint16_t)15); vbr(c3, (uint16_t)3); vbr(c1, (uint16_t)1);
vand(im, (vector_u16 &)vci_s16, c15, p16, MODE_ZEROING);       // im = lane mod 16
```

| # | use case | index (per block lane `i`) | build (B16 unless noted) | what it is for |
|---|---|---|---|---|
| 1 | **transpose 4×4 within each block** | `(i mod 4)·4 + i / 4` | `vand(t0, im, c3)` · `vshl(t0, t0, c2)` · `vshr(t1, im, c2)` · `vadd(idx, t0, t1)` | a 16-element tile transposed in place: the within-block half of a small-tile ND ↔ NZ / pair ↔ channel re-layout; the cross-block half is an `INTLV` store or a gather |
| 2 | **transpose 4×8 → 8×4 within each block** (B8) | `(i mod 4)·8 + i / 4` | as 1 with `vshl(t8a, t8a, c3_8)` (× 8) and `vshr(t8b, im8, c2_8)` | byte data: 32 bytes per block seen as 4 rows of 8 |
| 3 | **block broadcast (repetition)** | `0` | `vand(idx, im, zero)` | lane 0 of every block to all its lanes: **8 different broadcasts in one instruction** (B16), 16 for B8 — a per-group scale register from a packed table (use case 9) |
| 4 | **f32 block broadcast through the 16-bit lanes** | `i mod 2` | `vand(idx, im, c1)` | the `f32` value in bytes 0–3 of each block to every `f32` lane of that block: `E2B_B32` without a special-mode load |
| 5 | **upsample in a register** | `i / 2` (B16) · `i / 4` (B8) | `vshr(idx, im, c1)` · `vshr(idx, im8, c2_8)` | the `US_B16` / `US_B8` load pattern for data that is already in a register |
| 6 | **swap adjacent lanes** | `i ^ 1` | `vxor(idx, im, c1)` | pair order inside a 32-bit word (low / high halves of a packed pair), without a SLIDE op on the arithmetic queue |
| 7 | **block-local even / odd split**, and back | split: `(i mod 8)·2 + i / 8` · inverse: `i / 2 + 8·(i mod 2)` | split: `vand(t0, im, c7)`, `vshl(t0, t0, c1)`, `vshr(t1, im, c3)`, `vadd`; inverse: `vshr(t0, im, c1)`, `vand(t1, im, c1)`, `vshl(t1, t1, c3)`, `vadd` | de-interleave / interleave with period 16 — *not* the VL-wide even / odd split of `vdintlv` |
| 8 | **reverse a block** | `15 − i` | `vsub(idx, c15, im)` | mirror 16 elements |

**9. The layout use case — per-group scale broadcast without special-mode loads.** `E2B_B16` / `E2B_B32`
loads are special-mode loads: one port, one per cycle, and the linear dequantize loops are bound by them (8 per
256 values). On A6 the same register comes from a normal load plus one `vselrv2` on the LNQ, which those loops
leave idle:

```cpp
// scale table stored at a 32-byte stride: each scale in bytes 0..3 of its own block,
// group g covering the blocks of its 16-lane slice (2 blocks per f32 group of 32 lanes).
vector_u16 idx0;  vand(idx0, im, zero, p16, MODE_ZEROING);          // hoisted
vector_f32 sc;    vlds(sc, scaleTab, k, NORM);                     // normal load, 2 per cycle
vselrv2((vector_u16 &)sc, (vector_u16 &)sc, idx0);                 // every f32 lane of each block = its scale
vmul(d, d, sc, p32, MODE_ZEROING);
```

Issue bound per 256 values on A6 ([../performance/lowering-search/arch-paths.md](../performance/lowering-search/arch-paths.md)):
linear dequantize 8 → 4.8. The table is 8× the compact size (a scale every 32 bytes) and is written once
with LSU stores.

**Caveats.** Indices must stay in `0..E−1`: an index beyond the block "wraps to the LSBs" per §4 — not
verified here, do not depend on it. A `vselrv2` is not a cross-block gather: the widening idiom of
`S8ToS32Vselr*` (`vselr` with index `j mod n`) cannot be written with it. Every use case above is one
instruction **plus a hoisted index register**; an index that depends on data costs its own `vgather`.

**Probe** (local, never committed): `cce/a6/LsVar_Vselrv2Probe` — modes 1–10 check each table row against a
scalar reference, modes 20–25 time `vselrv2` (B16 independent / dependent chain, B8), `vselr`, and use case 9
against 512 `E2B_B16` loads. One run on an A6 box turns this section from compile-checked into measured.

---

## 5. Efficiency Considerations

### Compare+Select vs Predicated Operations

Sometimes you don't need `vsel` at all — a predicated operation achieves the same result:

```cpp
// Pattern A: compare → select (2 instructions)
vcmps_gt(preg, vreg_data, 0.0f, preg_all);
vsel(vreg_out, vreg_data, vreg_zero, preg);

// Pattern B: predicated abs (1 instruction, same result for "ReLU")
vmax(vreg_out, vreg_data, vreg_zero, preg_all);
```

Pattern B is always better when the conditional logic maps to a single instruction.
Use `vsel` only when you need to choose between **two independent sources**.

### vselr vs vgather2

| Factor | vselr | vgather2 |
|--------|-------|----------|
| Data source | Register | UB memory |
| Bank conflicts | None | Yes (index-dependent) |
| Latency | Lower (~5-10 cycles) | 18-50 cycles |
| Index range | 0..VL_elems | 0..UB_size |
| Use case | Intra-register permute | Arbitrary UB gather |

**Rule**: If the data is already in a register and you just need to rearrange it, `vselr`
is far cheaper than storing to UB and gathering back.

---

## Related Documents

→ [instruction-families.md](instruction-families.md) — Sub-unit and throughput/latency for all instructions
→ [predicate-patterns.md](predicate-patterns.md) — How to generate the predicates used with vsel
→ [reduce-patterns.md](reduce-patterns.md) — Reduce patterns that use compare+select for argmax/argmin
→ [index-generation-patterns.md](index-generation-patterns.md) — Building index vectors for vselr
