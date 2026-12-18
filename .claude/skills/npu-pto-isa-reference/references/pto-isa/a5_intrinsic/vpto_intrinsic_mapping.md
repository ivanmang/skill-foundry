# VPTO IR ↔ A5 Intrinsic ISA Mapping

> Cross-reference between the VPTO SSA IR design (`vpto-spec.md`) and the A5 intrinsic ISA (`a5_intrinsic_ir.md`).
> Updated: 2026-03-23

---

## 1. Sync & Resource Control

These ops exist only in VPTO (scalar-control domain). The intrinsic layer does not expose them — they are inserted by the compiler or handled by the runtime.

| VPTO IR Op | Covered ISA Mnemonics | Intrinsic Equivalent | Notes |
|---|---|---|---|
| `pto.vset_flag` | `SET_CROSS_CORE_V`, `SET_INTRA_BLOCK_V`, `SET_INTRA_BLOCKI_V` | — (none) | Scalar-side sync; no CCE builtin |
| `pto.vwait_flag` | `WAIT_FLAG_DEV_V`, `WAIT_FLAG_DEVI_V`, `WAIT_INTRA_BLOCK_V`, `WAIT_INTRA_BLOCKI_V` | — (none) | Scalar-side sync; no CCE builtin |
| `pto.vget_buf` | `GET_BUF_V`, `GET_BUFI_V` | — (none) | Buffer resource acquire |
| `pto.vrls_buf` | `RLS_BUF_V`, `RLS_BUFI_V` | — (none) | Buffer resource release |

---

## 2. Vector Thread & Loop Control

These ops model scalar-side launch and loop topology. The intrinsic layer handles them implicitly through the MicroAPI / kernel launch framework.

| VPTO IR Op | Covered ISA Mnemonics | Intrinsic Equivalent | Notes |
|---|---|---|---|
| `pto.vthread_fetch` | `VFI`, `VF`, `VF_SIMT`, `VFI_RU`, `VF_RU` | — (none) | Vector-thread launch |
| `pto.vparam_buffer` | `PUSH_PB`, `RELEASE_PBID` | — (none) | Parameter buffer push/release |
| `pto.vloop` | `VLOOPv2` | — (none) | Hardware counted loop |
| `pto.vaddr_gen` | `VAG` | areg setup via MicroAPI | Address generation: `Ad = Σ(const_k × i_k)` |
| `pto.vspr_store` | `SPRSTI`, `SPRSTS`, `SPRCLR` | — (none) | SPR store/clear (AR only) |
| `pto.vmove_ub` | `MOV_UB_TO_UB` | — (none) | UB-to-UB block move |

---

## 3. Vector Loads

| VPTO IR Op | Covered ISA Mnemonics | Intrinsic Equivalent | Math Definition |
|---|---|---|---|
| `pto.vlds` | `VLD`, `VLDS`, `VLDI` | `vld(base, offset, dist)` / `vlds(base, offset, dist)` | `∀i ∈ [0,N): dst[i] = UB[base + offset + f(i, DIST)]` where DIST selects NORM/BRC/US/DS/UNPK/DINTLV/SPLT |
| `pto.vldas` | `VLDA`, `VLDAS` | `vldas(ld_align, base)` | `align_state ← UB[floor(addr/32)*32], record addr mod 32` |
| `pto.vldus` | `VLDU`, `VLDUS`, `VLDUI` | `vldu(alignData, base)` | `dst = concat(align_buf[addr..ceil32], UB[ceil32..ceil32+VL-residual])` |
| `pto.vplds` | `PLDS` | `plds(base, offset, dist)` | NORM: load VL/8 bytes; US: load VL/16 bytes, dup each bit ×2; DS: load 2×VL/8, keep every other bit |
| `pto.vpld` | `PLD` | `pld(base, offset, dist)` | Same semantics as `pto.vplds`, index-style offset |
| `pto.vpldi` | `PLDI` | `pldi(base, offset, dist)` | Same semantics, immediate-scaled offset |
| `pto.vgatherb` | `VGATHERB` | `vgather2(base, index, mask)` | **⚠️ DIFFERENT OPS** — see Conflict C1 below |
| `pto.vsldb` | `VSLDB` | `vsldb(base, offset, blockStride, mask, mode)` | Per-block predicated load: if any pred bit in 32B slice is 1, load block; else zero |

### Load Distribution Modes (DIST token mapping)

| VPTO DIST | Intrinsic DIST | Math |
|---|---|---|
| `NORM` | `NORM` | `dst[i] = UB[addr + i × sizeof(T)]` |
| `BRC_B8/B16/B32` | `BRC_B8/B16/B32` | `dst[i] = UB[addr]` (broadcast single element) |
| `US_B8/B16` | `US_B8/B16` | `dst[2i] = dst[2i+1] = UB[addr + i × sizeof(T)]` (upsample / duplicate) |
| `DS_B8/B16` | `DS_B8/B16` | `dst[i] = UB[addr + 2i × sizeof(T)]` (downsample / skip) |
| `UNPK_B8/B16/B32` | `UNPK_B8/B16/B32` | `dst[i] = zero_extend(UB[addr + i × sizeof(T_narrow)])` (widen) |
| `DINTLV_B8/B16/B32` | `DINTLV_B8/B16/B32` | `dst0[i] = UB[addr + 2i × sz]; dst1[i] = UB[addr + (2i+1) × sz]` (deinterleave, dual-dest) |
| `SPLT4CHN_B8` etc. | `SPLT4CHN_B8` etc. | Channel-split (A5-specific) |

**Note:** VPTO explicitly states dual-destination distributions (DINTLV) are **outside this A5 profile**. The intrinsic layer supports them natively. This is a coverage gap in the VPTO spec.

---

## 4. Vector Stores

| VPTO IR Op | Covered ISA Mnemonics | Intrinsic Equivalent | Math Definition |
|---|---|---|---|
| `pto.vsts` | `VST`, `VSTI`, `VSTS` | `vst(src, base, offset, dist, mask)` / `vsts(...)` | `∀i where mask[i]: UB[base + offset + f(i, DIST)] = src[i]` |
| `pto.vpsts` | `PSTS` | `psts(src, base, offset, dist)` | Store predicate state (always b8) |
| `pto.vpst` | `PST` | `pst(src, base, offset, dist)` | NORM: store VL/8 bytes; PK: keep every other bit, store VL/16 bytes |
| `pto.vpsti` | `PSTI` | `psti(src, base, offset, dist)` | Immediate-offset predicate store |
| `pto.vsta` | `VSTA`, `VSTAI` | `vstas(st_align, base + len)` | Flush align tail to UB |
| `pto.vstas` | `VSTAS` | `vstas(...)` | Same flush, scalar register offset form |
| `pto.vstar` | `VSTAR` | — (no direct intrinsic) | Flush via base+AR addressing |
| `pto.vstu` | `VSTU`, `VSTUI` | `vstus(src, st_align, base)` (partial) | Stateful unaligned store with align chain |
| `pto.vstus` | `VSTUS` | `vstus(...)` | Variable-size unaligned store |
| `pto.vstur` | `VSTUR` | — (no direct intrinsic) | Register-update unaligned store via AR+SQZN |

### Store Distribution Modes (DIST token mapping)

| VPTO DIST | Intrinsic DIST | Math |
|---|---|---|
| `NORM_B8/B16/B32` | `NORM_B8/B16/B32` | `UB[base + i × sizeof(T)] = src[i]` |
| `PK_B16/B32` | `PK_B16/B32` | `UB[base + i × sizeof(T_narrow)] = truncate(src[i])` (narrowing pack) |
| `INTLV_B8/B16/B32` | `INTLV_B8/B16/B32` | `UB[2i×sz] = src0[i]; UB[(2i+1)×sz] = src1[i]` (dual-source interleave) |
| `MRG4CHN_B8` etc. | `MRG4CHN_B8` etc. | Channel-merge (A5-specific) |

---

## 5. Vector Arithmetic (Intrinsic-only — NOT in VPTO spec)

The VPTO spec explicitly states: **"Vector Arithmetic Inventory: No additional A5 VecCore instructions are listed in this category."** All arithmetic ops below exist only in the intrinsic layer and have no VPTO IR counterpart yet.

| Intrinsic | Math | A5 Types |
|---|---|---|
| `vadd(src0, src1, mask, mode)` | `dst[i] = src0[i] + src1[i]` | i8, u8, i16, u16, i32, u32, f16, f32, bf16, i64⁽ᵉ⁾, u64⁽ᵉ⁾ |
| `vsub(src0, src1, mask, mode)` | `dst[i] = src0[i] - src1[i]` | same as vadd |
| `vmul(src0, src1, mask, mode)` | `dst[i] = src0[i] × src1[i]` | i16, u16, i32, u32, f16, f32, bf16 (**not** i8/u8) |
| `vdiv(src0, src1, mask, mode)` | `dst[i] = src0[i] / src1[i]` | f16, f32 only |
| `vmax(src0, src1, mask, mode)` | `dst[i] = max(src0[i], src1[i])` | i8–i32, u8–u32, f16, f32, bf16 |
| `vmin(src0, src1, mask, mode)` | `dst[i] = min(src0[i], src1[i])` | same as vmax |
| `vand(src0, src1, mask, mode)` | `dst[i] = src0[i] & src1[i]` | all integer types |
| `vor(src0, src1, mask, mode)` | `dst[i] = src0[i] \| src1[i]` | all integer types |
| `vxor(src0, src1, mask, mode)` | `dst[i] = src0[i] ^ src1[i]` | all integer types |
| `vshl(src0, src1, mask, mode)` | `dst[i] = src0[i] << src1[i]` | integer types |
| `vshr(src0, src1, mask, mode)` | `dst[i] = src0[i] >> src1[i]` (arith/logic) | integer types |
| `vabs(src, mask, mode)` | `dst[i] = \|src[i]\|` | signed int, f16, f32 |
| `vneg(src, mask, mode)` | `dst[i] = -src[i]` | signed int, f16, f32 |
| `vnot(src, mask, mode)` | `dst[i] = ~src[i]` | integer types |
| `vrec(src, mask, mode)` | `dst[i] = 1/src[i]` | f16, f32 |
| `vsqrt(src, mask, mode)` | `dst[i] = √src[i]` | f16, f32 |
| `vrsqrt(src, mask, mode)` | `dst[i] = 1/√src[i]` | f16, f32 |
| `vexp(src, mask, mode)` | `dst[i] = eˢʳᶜ⁽ⁱ⁾` | f16, f32 |
| `vln(src, mask, mode)` | `dst[i] = ln(src[i])` | f16, f32 |
| `vcmp(src0, src1, mask, op)` | `dst[i] = (src0[i] op src1[i]) ? 1 : 0` | all types |
| `vsel(src0, src1, sel)` | `dst[i] = sel[i] ? src0[i] : src1[i]` | all types |
| `vrelu(src, mask, mode)` | `dst[i] = max(src[i], 0)` | f16, f32 |

**Scalar-vector variants** (`vadds`, `vsubs`, `vmuls`, `vmaxs`, `vmins`, etc.) follow the same math with `src1` replaced by a broadcast scalar.

**Fused ops** (`vaddrelu`, `vsubrelu`, `vaxpy`, `vaddreluconv_*`) combine arithmetic + activation + optional conversion in one instruction.

⁽ᵉ⁾ = software-emulated via 32-bit carry chains

---

## 6. Reduction & Compression

| VPTO IR Op | Covered ISA Mnemonics | Intrinsic Equivalent | Math Definition |
|---|---|---|---|
| `pto.vcadd` | `VCADD` | `vcadd(src, mask, mode)` | `dst[0] = Σ src[i] ∀i where mask[i]; dst[1..N-1] = 0` |
| `pto.vcmax` | `VCMAX` | `vcmax(src, mask, order)` | `dst[0] = max(src[i]) ∀i where mask[i]; dst[1..N-1] = 0` — **⚠️ see Conflict C2** |
| `pto.vcmin` | `VCMIN` | `vcmin(src, mask, order)` | `dst[0] = min(src[i]) ∀i where mask[i]; dst[1..N-1] = 0` — **⚠️ see Conflict C2** |
| `pto.vreduce_group` `mode=add32B` | `VCGADD` | `vcgadd(src, mask, mode)` | Per-DataBlock sum: `∀g∈[0,8): dst[g×K] = Σ src[g×K+i] where mask; dst[g×K+1..K-1] = 0` |
| `pto.vreduce_group` `mode=max32B` | `VCGMAX` | `vcgmax(src, mask, mode)` | Per-DataBlock max: `∀g∈[0,8): dst[g×K] = max(src[g×K..g×K+K-1] where mask)` |
| `pto.vreduce_group` `mode=min32B` | `VCGMIN` | `vcgmin(src, mask, mode)` | Per-DataBlock min: `∀g∈[0,8): dst[g×K] = min(src[g×K..g×K+K-1] where mask)` |
| `pto.vreduce_group` `mode=pair_add` | `VCPADD` | `vcpadd(src, mask, mode)` | Pairwise add: `dst[i] = src[2i] + src[2i+1]` (lower half) |
| `pto.vsqueeze` `mode=squeeze` | `VSQZ` | `vsqz(src, mask, store)` | Compress active lanes to front: `j=0; ∀i where mask[i]: dst[j++]=src[i]; SQZN=j×sizeof(T)` |
| `pto.vsqueeze` `mode=unsqueeze` | `VUSQZ` | `vusqz(mask)` | Prefix count: `dst[0]=0; dst[i]=dst[i-1]+(mask[i-1]?1:0)` |

### Reduction Identity Values

| Reduction | Integer Identity | FP Identity |
|---|---|---|
| vcadd (inactive lane) | 0 | +0 |
| vcmax (inactive lane) | type minimum value | -∞ |
| vcmin (inactive lane) | type maximum value | +∞ |

### Reduction Output Layout (DataBlock-wise)

```
vreg<64×f32>, K=8 elements/DataBlock, 8 DataBlocks:
  Input:  [DB0: a0..a7 | DB1: a8..a15 | ... | DB7: a56..a63]
  Output: [Σ(DB0), 0×7  | Σ(DB1), 0×7  | ... | Σ(DB7), 0×7 ]
Active result positions: dst[0], dst[8], dst[16], dst[24], dst[32], dst[40], dst[48], dst[56]
```

---

## 7. Type Conversion

| VPTO IR Op | Covered ISA Mnemonics | Intrinsic Equivalent | Control Fields |
|---|---|---|---|
| `pto.vcvt` | `VCVTFI` | `vcvtfi(src, mask, rnd)` | `ROUND_MODE`: R/A/F/C/Z |
| `pto.vcvt` | `VCVTIF` | `vcvtif(src, mask, rnd)` | `ROUND_MODE` |
| `pto.vcvt` | `VCVTFF` | `vcvtff(src, mask, rnd)` | `ROUND_MODE`, `PART_MODE` (EVEN/ODD) |
| `pto.vcvt` | `VCVTFF2` | `vcvtff(src, mask, rnd)` | For FP4 ↔ BF16 |
| `pto.vcvt` | `VCVTII` | `vcvtii(src, mask)` | `SAT_MODE`, `PART_MODE` |

### Conversion Pairs (A5 Profile)

**Float → Int (VCVTFI):**

| Conversion | Math | ROUND modes |
|---|---|---|
| f32 → s16 | `dst[i] = round(src[i])` clamped to [-32768, 32767] | R, A, F, C, Z |
| f32 → s32 | `dst[i] = round(src[i])` clamped to [-2³¹, 2³¹-1] | R, A, F, C, Z |
| f32 → s64 | `dst[i] = round(src[i])` clamped to [-2⁶³, 2⁶³-1] | R, A, F, C, Z |
| f16 → u8 | `dst[i] = round(src[i])` clamped to [0, 255] | R, A, F, C, Z |
| f16 → s8 | `dst[i] = round(src[i])` clamped to [-128, 127] | R, A, F, C, Z |
| f16 → s16 | `dst[i] = round(src[i])` | R, A, F, C, Z |
| f16 → s32 | `dst[i] = round(src[i])` | R, A, F, C, Z |
| f16 → s4 | `dst[i] = round(src[i])` clamped to [-8, 7] | R, A, F, C, Z |
| bf16 → s32 | `dst[i] = round(src[i])` | R, A, F, C, Z |

**Int → Float (VCVTIF):**

| Conversion | Math |
|---|---|
| s4 → f16 | `dst[i] = (f16)src[i]` |
| s4 → bf16 | `dst[i] = (bf16)src[i]` |
| u8 → f16 | `dst[i] = (f16)src[i]` |
| s8 → f16 | `dst[i] = (f16)src[i]` |
| s16 → f32 | `dst[i] = (f32)src[i]` |
| s16 → f16 | `dst[i] = (f16)src[i]` |
| s32 → f32 | `dst[i] = (f32)src[i]` |
| s64 → f32 | `dst[i] = (f32)src[i]` |

**Float → Float (VCVTFF):**

| Conversion | Math | Notes |
|---|---|---|
| f32 ↔ f16 | `dst[i] = convert(src[i])` | Width-changing: uses PART_EVEN / PART_ODD |
| f32 ↔ bf16 | `dst[i] = convert(src[i])` | Width-changing |
| f16 ↔ bf16 | `dst[i] = convert(src[i])` | Same width, reinterpret exponent/mantissa |
| f32 → HiF8 | `dst[i] = convert(src[i])` | Narrowing to 8-bit |
| f32 → e4m3 | `dst[i] = convert(src[i])` | FP8 |
| f32 → e5m2 | `dst[i] = convert(src[i])` | FP8 |
| HiF8 → f32/f16 | `dst[i] = convert(src[i])` | Widening from 8-bit |
| e4m3 → f32 | `dst[i] = convert(src[i])` | FP8 widening |
| e5m2 → f32 | `dst[i] = convert(src[i])` | FP8 widening |

**Float → Float 2 (VCVTFF2) — FP4:**

| Conversion | Notes |
|---|---|
| e2m1 ↔ bf16 | FP4 2-bit exponent, 1-bit mantissa |
| e1m2 ↔ bf16 | FP4 1-bit exponent, 2-bit mantissa |

**Int → Int (VCVTII):**

| Conversion | Math |
|---|---|
| u8 → u16/u32 | `dst[i] = zero_extend(src[i])` |
| s8 → s16/s32 | `dst[i] = sign_extend(src[i])` |
| u16 → u8 | `dst[i] = truncate(src[i])` with optional SAT |
| s16 → u8/s32/u32 | `dst[i] = convert(src[i])` with optional SAT |
| u32 → u8/u16/s16 | `dst[i] = truncate(src[i])` with optional SAT |
| s32 → u8/u16/s16/s64 | `dst[i] = convert(src[i])` with optional SAT |
| s64 → s32 | `dst[i] = truncate(src[i])` with optional SAT |
| s4 ↔ s16 | 4-bit signed ↔ 16-bit signed |

### Width-Changing Conversion Pattern

For narrowing (e.g. f32 → f16), the intrinsic uses a deinterleave + part-select pattern:

```
vlds(v_in0, v_in1, src, offset, DINTLV_B32)     // deinterleave
vcvt(v_out_even, v_in0, preg, R(), PART_EVEN)    // convert even part
vcvt(v_out_odd,  v_in1, preg, R(), PART_ODD)     // convert odd part
vor(v_result, v_out_even, v_out_odd, preg)        // merge halves
```

VPTO `pto.vcvt` uses the `part` attribute (`PART_MODE`) to express the same EVEN/ODD selection without the explicit deinterleave step.

---

## 8. Sort & Histogram

| VPTO IR Op | Covered ISA Mnemonics | Intrinsic Equivalent | Math Definition |
|---|---|---|---|
| `pto.vbitsort` | `VBS32` | — (no intrinsic listed) | Sort 32 proposals by score (descending). `{index, score}` pairs, 8B each. Equal scores → lower index wins. |
| `pto.vmrgsort4` | `VMS4v2` | `vmrgsort4(src0..3, count, config)` | 4-way merge-sort of sorted proposal lists. Equal scores → lower-numbered input list wins. |
| `pto.vhistogram` `mode=distribution` | `DHISTv2` | — (no intrinsic listed) | `∀bin: dst[bin] += count(src[i] == bin_value where mask[i])` |
| `pto.vhistogram` `mode=cumulative` | `CHISTv2` | — (no intrinsic listed) | Cumulative histogram for selected bin range |

---

## 9. Data Rearrangement (Intrinsic-only — NOT in VPTO spec)

These register-to-register data movement ops are in the intrinsic layer but have no VPTO counterpart.

| Intrinsic | Math | Notes |
|---|---|---|
| `vdup(scalar, mask)` | `dst[i] = scalar` | Broadcast scalar to all lanes |
| `vmov(src, mask)` | `dst[i] = src[i]` | Register copy |
| `vintlv(src0, src1)` | `dst = {src0[0], src1[0], src0[1], src1[1], ...}` | Register interleave |
| `vdintlv(src0, src1)` | `dst[0..N/2-1] = even(src); dst[N/2..N-1] = odd(src)` | Register deinterleave |
| `vslide(src0, src1, amt)` | Concatenate and extract window | Cross-vector shift |
| `vgather(src, index)` | `dst[i] = src[index[i] % N]` | In-register permute |

---

## 10. Predicate Operations (Intrinsic-only — NOT in VPTO spec)

Predicate generation and manipulation are handled by the intrinsic layer. VPTO represents predicates as opaque `!pto.mask` values produced/consumed by load/store families.

| Intrinsic | Math |
|---|---|
| `pge_bN(len)` | `dst[i] = (i < len)` — tail mask generation |
| `pset_bN(pat)` | ALL/ALLF/VLn/H/Q pattern |
| `pnot(src, mask)` | `dst[i] = ~src[i]` |
| `pand(src0, src1, mask)` | `dst[i] = src0[i] & src1[i]` |
| `por(src0, src1, mask)` | `dst[i] = src0[i] \| src1[i]` |
| `pxor(src0, src1, mask)` | `dst[i] = src0[i] ^ src1[i]` |
| `psel(src0, src1, sel)` | `dst[i] = sel[i] ? src0[i] : src1[i]` |

---

## 11. Conflicts & Contradictions

### C1: VGATHERB vs vgather2 — Different Operations

**VPTO** `pto.vgatherb` covers ISA mnemonic `VGATHERB` — a **block-gather** that loads 32-byte aligned blocks:

```
∀block i < active_lanes:
  block_addr[i] = source + offsets[i]   // offsets must be 32B-aligned
  dst_block[i] = UB[block_addr[i] : +32]
```

**Intrinsic** `vgather2` is an **element-gather** by per-lane index:

```
∀i ∈ [0, N) where mask[i]:
  dst[i] = UB[base + index[i] × sizeof(T)]
```

These are fundamentally different operations operating at different granularity (32B block vs single element). The VPTO spec does not expose an element-level gather. The intrinsic layer does not expose the block-level VGATHERB directly.

### C2: vcmax/vcmin Return Type Mismatch

**VPTO** `pto.vcmax` / `pto.vcmin` returns a single `!pto.vreg<NxT>`:

```
%result = pto.vcmax %input : !pto.vreg<NxT> -> !pto.vreg<NxT>
```

**Intrinsic** `vcmax` / `vcmin` returns **both value AND argmax/argmin index**:

```
vcmax(src, mask, order) → (vreg<N×T>, vreg<N×u32>)
  (maxVal, maxIdx) = argmax(src[0..N-1] where mask)
```

The VPTO IR loses the index result. If downstream code needs `argmax`, it cannot reconstruct it from the VPTO representation alone.

### C3: vreduce_group u8/s8 Inconsistency

**VPTO op description** for `pto.vreduce_group` claims `add32B`, `max32B`, `min32B` accept `u8, s8, u16, s16, u32, s32, f16, f32`.

**VPTO ISA inventory** lists `VCGADD/VCGMAX/VCGMIN` with types: `u16, s16, u32, s32, f16, f32` — **no u8/s8**.

**Intrinsic doc** also does not list i8/u8 for vcgadd/vcgmax/vcgmin.

**Verdict:** The VPTO op description over-claims u8/s8 support. The ISA inventory and intrinsic doc agree: group reduction is 16-bit minimum.

### C4: vcadd Result Width for 16-bit Inputs

**VPTO** says: "Frontends MUST preserve the ISA reduction width of the low lane; for example, 16-bit integer inputs reduce into the ISA 32-bit result width."

**Intrinsic** `vcadd` signature: `vcadd(src: vreg<N×T>, ...) → vreg<N×T>` — returns same type T.

These could be consistent if the intrinsic layer handles the widened accumulation internally and truncates back, but the VPTO spec's comment suggests the low lane should carry a 32-bit result even when the vector type is 16-bit. This needs clarification.

### C5: VSCATTER and VSSTB Missing from VPTO

**Intrinsic doc** includes:
- `vscatter(src, base, index, mask)` — indexed element store
- `vsstb(src, base, offset, blockStride, mask, mode)` — block-strided store

**VPTO store inventory** does NOT list `VSCATTER` or `VSSTB`. These operations have no VPTO IR representation.

### C6: DINTLV (Dual-Destination Load) Outside VPTO Profile

**VPTO** explicitly states: "Any dual-destination distribution is outside this A5 profile."

**Intrinsic** `vld(..., DINTLV_B8/B16/B32)` produces two destination vectors and is commonly used for AoS → SoA conversion and width-changing conversion patterns.

This is a significant coverage gap — the VPTO spec cannot represent one of the most common load patterns in real A5 kernels.

### C7: Predication Mode — MERGING vs MERGING_SRC0

**Intrinsic doc** (verified on A5 hardware, 2026-03):
- `ZEROING`: Native ✅
- `MERGING`: **Software-emulated** (overhead)
- `MERGING_SRC0`: Preferred native mode: `dst[i] = mask[i] ? op(src0[i], src1[i]) : src0[i]`

**VPTO** does not mention predication modes at all — the spec covers only memory/control/reduction ops which don't use predicated compute. When VPTO is extended to cover arithmetic, it will need to handle the MERGING_SRC0 distinction.

---

## 12. Coverage Summary

### What VPTO covers that intrinsics don't expose:

- Sync primitives (set_flag, wait_flag, get/rls_buf)
- Thread launch (vthread_fetch, vparam_buffer)
- Hardware loop (vloop/VLOOPv2)
- Address generation (vaddr_gen/VAG)
- SPR store/clear
- UB-to-UB move
- Block-gather (VGATHERB)
- Histogram (DHISTv2, CHISTv2)
- Bit-sort (VBS32)
- Stateful unaligned store chain (vstu/vstus/vstur/vsta/vstas/vstar with explicit SSA align state)

### What intrinsics cover that VPTO doesn't expose:

- **All vector arithmetic** (vadd, vsub, vmul, vdiv, vmax, vmin)
- **All bitwise ops** (vand, vor, vxor, vshl, vshr)
- **All unary ops** (vabs, vneg, vnot, vbcnt, vcls)
- **All transcendentals** (vrec, vsqrt, vrsqrt, vexp, vln)
- **Compare/select** (vcmp, vsel, vselr)
- **ReLU/fused ops** (vrelu, vlrelu, vaddrelu, vaxpy, vaddreluconv)
- **Scalar-vector ops** (vadds, vsubs, vmuls, etc.)
- **Data rearrangement** (vdup, vmov, vintlv, vdintlv, vslide, in-register vgather)
- **Predicate gen/manipulation** (pge, pset, pnot, pand, por, pxor, psel)
- **Scatter store** (vscatter)
- **Block-strided store** (vsstb)
- **Dual-destination loads** (DINTLV distributions)
- **Element-level gather** (vgather2)

---

*Document Version: 1.0*
*Updated: 2026-03-23*
*Sources: `vpto-spec.md` (2026-03-21), `a5_intrinsic_ir.md` v3.2 (2026-03-21)*
