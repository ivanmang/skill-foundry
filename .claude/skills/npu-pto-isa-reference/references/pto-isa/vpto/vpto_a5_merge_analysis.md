# VPTO-Spec ↔ A5 Intrinsic IR Merge Analysis

> Comparing [vpto-spec.md](https://github.com/mouliangyu/PTOAS/blob/feature-vpto-backend/docs/vpto-spec.md) (2026-03-20) with [a5_intrinsic_ir.md](../a5_intrinsic/a5_intrinsic_ir.md) (v3.2, 2026-03-21)
>
> **Goal:** Merge A5 intrinsic knowledge into vpto-spec.md, using `pto.*` naming throughout.
>
> **Convention:** vpto-spec is the **base**. A5 intrinsic doc provides **semantics + HW detail** to fill in.

---

## Part I: Architecture Overview — Differences & Mismatches

### 1.1 Target Architecture Naming

| Aspect | vpto-spec.md | a5_intrinsic_ir.md | Status |
|--------|-------------|-------------------|--------|
| Architecture name | "Ascend 950" | "Ascend A5 (NPU_ARCH 3101)" | **MISMATCH** — need to confirm if these are the same chip or A5 is the vector core within 950 |
| Core reference | "Vector Core" | "A5 Vector Unit" / "c310-vec" | **MISMATCH** — naming convention |
| Source | PTO compiler IR design | CANN 9.0.0-alpha.1 `__clang_cce_vector_intrinsics.h` | Different layers |

**Decision needed:** Is "A5" the vector core inside "Ascend 950"? If so, vpto-spec targets the full chip while a5_intrinsic targets just the vector execution unit. Naming should be unified.

---

### 1.2 Microarchitecture Detail

| Feature | vpto-spec.md | a5_intrinsic_ir.md |
|---------|-------------|-------------------|
| Execution model | "Decoupled Access-Execute (DAE)" | "Multi-issue, Out-of-Order (OOO)" |
| Register renaming | Not mentioned | "Hardware register renaming for WAR/WAW" |
| Vector length | `N * bitwidth(T) = 2048` (256 bytes) | "Fixed 256 bytes per vector register" |
| DataBlock concept | Not mentioned | "32 bytes — atomic unit for group reduction" |
| Issue width | Not mentioned | "Multiple vector operations per cycle" |
| Pipeline | "Three primary hardware pipelines (MTE2, Vector, MTE3)" | "Deep pipeline with forwarding" |

**Mismatch:** vpto-spec describes the **system-level** DAE model (scalar + MTE2 + vector + MTE3). a5_intrinsic describes the **vector-core-internal** microarchitecture (OOO, renaming, multi-issue). These are complementary, not contradictory.

**Merge recommendation:** Add a5_intrinsic's microarch detail under a new subsection within vpto-spec's "Getting Started" or as an appendix, since it's HW implementation detail that compiler engineers need for performance tuning.

---

### 1.3 Register File & Type System

| Concept | vpto-spec.md | a5_intrinsic_ir.md |
|---------|-------------|-------------------|
| Vector register | `!pto.vreg<NxT>` (opaque typed) | `vreg<N×T>` with DataBlock layout diagram |
| Predicate/Mask | `!pto.mask` (opaque, no type parameter) | `preg<N×iK>` with explicit bits-per-element (1/2/4/8 bits) |
| Align state | `!pto.align` (opaque SSA value) | `ld_align<8xfp32>` / `st_align<8xfp32>` (32B each) |
| Address register | Not modeled (uses `!llvm.ptr<AS>` + offset) | `areg` (32-bit) with isolation groups (A/B/C) + auto-update |

**Key mismatches:**
- **Mask typing:** vpto-spec's `!pto.mask` has a TODO for carrying data-type info. a5_intrinsic provides the answer: predicate width depends on element type (b8→1bit, b16→2bit, b32→4bit, b64→8bit, only LSB is mask bit).
- **areg:** a5_intrinsic's areg isolation (vlda/vsta vs vldu/vstu vs others can't share aregs) has no representation in vpto-spec. The SSA pointer model abstracts this away, but it's a real HW constraint.
- **DataBlock:** Critical for understanding group reduction semantics. vpto-spec doesn't mention it.

**Merge recommendation:**
- Fill in `!pto.mask` TODO with a5_intrinsic's predicate model
- Add DataBlock concept to vpto-spec (needed for `pto.vcgadd` etc. if those get added)
- areg isolation can remain HW-internal (vpto-spec abstracts it correctly)

---

### 1.4 Memory Model & Address Spaces

| Aspect | vpto-spec.md | a5_intrinsic_ir.md |
|--------|-------------|-------------------|
| Address spaces | AS0-AS8 (GM, MAT, LEFT, RIGHT, ACC, VEC, BIAS, SCALING) | GM + UB only |
| UB size | Not specified | 256KB on A5 |
| Data flow | GM → UB → compute → UB → GM (via MTE2/MTE3) | GM →(DMA/MTE)→ UB →(VLD)→ VRF →(compute)→ VRF →(VST)→ UB →(DMA)→ GM |
| Load/store patterns | Covered via dist tokens (NORM, BLK, DINTLV, UNPK, etc.) | Full table: contiguous, strided, block-strided, unaligned, broadcast, pack/unpack, interleave, gather/scatter, squeeze/expand |

**Key mismatch:**
- vpto-spec has AS2-AS5 (Matrix/L0A/L0B/L0C), AS7 (BIAS), AS8 (SCALING) — these relate to the Cube (matrix) unit, not covered in a5_intrinsic at all
- a5_intrinsic's squeeze/expand (vsqz/vusqz) pattern not mentioned in vpto-spec's load/store modes
- a5_intrinsic mentions UB is "also called vecTile" — might help clarify AS6 = VEC

**Merge recommendation:** a5_intrinsic's memory hierarchy diagram and load/store pattern table add useful context. The AS2-8 spaces are Cube-side and outside a5_intrinsic's scope.

---

### 1.5 Synchronization Model

| Mechanism | vpto-spec.md | a5_intrinsic_ir.md |
|-----------|-------------|-------------------|
| Inter-pipe sync | `pto.set_flag` / `pto.wait_flag` (PIPE_MTE2 ↔ PIPE_V ↔ PIPE_MTE3) | Not covered |
| Intra-pipe barriers | `pto.pipe_barrier` | `mem_bar(VV_ALL \| VST_VLD \| VLD_VST)` |
| Buffer management | `pto.get_buf` / `pto.rls_buf` | Not covered |

**Key mismatch:**
- vpto-spec models **inter-pipeline** sync (MTE2↔Vector↔MTE3). a5_intrinsic models **intra-vector-pipe** memory barriers (UB address aliasing).
- These are **different levels** — both needed. vpto-spec is missing `mem_bar` (or it maps to `pto.pipe_barrier`?).

**Decision needed:** Does `pto.pipe_barrier "PIPE_V"` correspond to `mem_bar(VV_ALL)`? Or is mem_bar a separate op that needs to be added to vpto-spec?

---

### 1.6 Predication Model

| Aspect | vpto-spec.md | a5_intrinsic_ir.md |
|--------|-------------|-------------------|
| Predication modes | Not documented (ops just take `!pto.mask` operand) | ZEROING (native HW), MERGING (SW-emulated, slow), MERGING_SRC0 (native, preferred) |
| Mode attribute | `"MODE"` token exists in vmula, but TODO for others | All compute + load/store ops support `mode: Mode` |

**Key mismatch:** vpto-spec has no predication mode documentation. a5_intrinsic has hardware-verified info:
- ZEROING = native, zero-cost
- MERGING = SW-emulated, avoid in hot loops
- MERGING_SRC0 = native, preferred alternative

**Merge recommendation:** Add predication mode semantics to vpto-spec. This is performance-critical knowledge.

---

### 1.7 Execution Scope (__VEC_SCOPE__)

| Aspect | vpto-spec.md | a5_intrinsic_ir.md |
|--------|-------------|-------------------|
| Vector Function launch | Detailed: `scf.for` with `llvm.loop.aivector_scope`, non-blocking fork, parameter buffering, launch overhead | Not covered |
| Scalar-Vector interface | Described (decoupled, parallel execution) | Not covered |

**No mismatch** — vpto-spec is strictly richer here. a5_intrinsic operates at a lower level within the VF scope.

---

### Part I Summary

| # | Topic | Verdict | Action |
|---|-------|---------|--------|
| 1 | Arch naming (950 vs A5) | **CONFIRM** | Decide unified naming |
| 2 | Microarch (OOO, renaming, DataBlock) | **COMPLEMENT** | Add to vpto-spec as HW detail appendix |
| 3 | Mask typing | **FILL TODO** | Use a5_intrinsic's preg model to define `!pto.mask` data type |
| 4 | areg isolation | **ABSTRACTED** | vpto-spec correctly abstracts; note in HW appendix |
| 5 | Address spaces | **SUPERSET** | vpto-spec covers more (Cube-side); a5_intrinsic adds UB size |
| 6 | Sync: mem_bar vs pipe_barrier | **CONFIRM** | Clarify if mem_bar maps to pipe_barrier or needs new op |
| 7 | Predication modes | **FILL TODO** | Add ZEROING/MERGING/MERGING_SRC0 semantics |
| 8 | VEC_SCOPE / DAE | **NO CONFLICT** | vpto-spec is already comprehensive |

**History:**
- a5_intrinsic_ir.md was written bottom-up from CANN header files + HW verification on A5 silicon
- vpto-spec.md was written top-down as a compiler IR spec for the PTOAS backend
- They model the same hardware at different abstraction levels
- Merging fills vpto-spec's TODOs with verified HW semantics from a5_intrinsic

---

## Part II: Notation Convention — VPTO MLIR Style

Following vpto-spec.md's MLIR convention. Below is the unified notation reference.

### Core Types

- `!pto.vreg<NxT>` — vector register, N lanes of element type T, `N * bitwidth(T) = 2048`
- `!pto.mask` — predicate register (256-bit, per-lane enable/disable)
- `!pto.align` — alignment carrier state (SSA value, not payload data)
- `!llvm.ptr<AS>` — memory pointer with address space (AS=1 for GM, AS=6 for UB)
- `index` — MLIR index type (used for lane counts, offsets)
- `i32`, `i64` — scalar integer types
- `T` — element type placeholder (f32, f16, bf16, i32, i16, i8, etc.)

### Element Types

- **Float:** `f32`, `f16`, `bf16`, `f8e4m3`, `f8e5m2`, `f8e8m0`, `f4e2m1`, `f4e1m2`
- **Integer:** `i8`, `u8` (= `i8` unsigned), `i16`, `u16`, `i32`, `u32`, `i64`, `u64`

### MLIR Op Syntax Pattern

```mlir
// Unary
%result = pto.<op> %input : !pto.vreg<NxT> -> !pto.vreg<NxT>

// Binary
%result = pto.<op> %lhs, %rhs : !pto.vreg<NxT>, !pto.vreg<NxT> -> !pto.vreg<NxT>

// Vec-Scalar
%result = pto.<op> %input, %scalar : !pto.vreg<NxT>, T -> !pto.vreg<NxT>

// Load
%result = pto.vlds %source[%offset] {dist = "DIST"} : !llvm.ptr<6> -> !pto.vreg<NxT>

// Store
pto.vsts %value, %destination[%offset] {dist = "DIST"} : !pto.vreg<NxT>, !llvm.ptr<6>

// Compare (produces mask)
%mask = pto.vcmp %lhs, %rhs, %seed, "CMP_MODE" : !pto.vreg<NxT>, !pto.vreg<NxT>, !pto.mask -> !pto.mask

// Conversion
%result = pto.vcvt %input {round_mode = "R", sat = "RS_ENABLE", part = "PART_EVEN"} : !pto.vreg<NxT0> -> !pto.vreg<NxT1>
```

### String-Encoded Attributes

- **Distribution:** `NORM`, `BLK`, `DINTLV_B8/B16/B32`, `UNPK_B16`, `INTLV_B8/B16/B32`, `PK`, `US`, `DS`, `BDINTLV`
- **Predicate patterns:** `PAT_ALL`, `PAT_ALLF`, `PAT_H`, `PAT_Q`, `PAT_VL1`..`PAT_VL128`, `PAT_M3`, `PAT_M4`
- **Compare modes:** `eq`, `ne`, `lt`, `le`, `gt`, `ge`
- **Rounding:** `ROUND_R` (nearest-even), `ROUND_A` (away-from-zero), `ROUND_F` (floor), `ROUND_C` (ceil), `ROUND_Z` (truncate), `ROUND_O`
- **Saturation:** `RS_ENABLE`, `RS_DISABLE`
- **Part:** `PART_EVEN`, `PART_ODD`, `LOWER`, `HIGHER`
- **Mode:** `MODE_ZEROING`, `MODE_MERGING`, `MODE_UNKNOWN`
- **Stride:** `STRIDE_S3_B16`, `STRIDE_S4_B64`, `STRIDE_S8_B32`, `STRIDE_S2_B64`, `STRIDE_VSST_S8_B16`
- **Store mode:** `POST_UPDATE`, `NO_POST_UPDATE`
- **Pipes:** `PIPE_MTE2`, `PIPE_V`, `PIPE_MTE3`

### C-Style Semantics Convention

For each ISA op below, semantics are expressed as C code operating on the vector as an array:

```c
// Convention:
//   dst[N], src0[N], src1[N]  — vector register contents
//   mask[N]                    — per-lane predicate (0 or 1)
//   N = lane count (64 for f32, 128 for f16, 256 for i8, etc.)
```

---

## Part III: ISA Instruction Mapping — Section by Section

Each section maps vpto-spec categories to a5_intrinsic ops, provides C semantics, and lists mismatches.

---

### Section 1: Sync And Buffer Control

#### Ops in vpto-spec

| VPTO Op | C Semantics | CCE Builtin |
|---------|-------------|-------------|
| `pto.set_flag` | `set_flag(src_pipe, dst_pipe, event_id);` | `__builtin_cce_set_flag` |
| `pto.wait_flag` | `wait_flag(src_pipe, dst_pipe, event_id);` | `__builtin_cce_wait_flag` |
| `pto.pipe_barrier` | `pipe_barrier(pipe);` | `__builtin_cce_pipe_barrier` |
| `pto.get_buf` | `get_buf(pipe, buf_id, mode);` | `__builtin_cce_get_buf` |
| `pto.rls_buf` | `rls_buf(pipe, buf_id, mode);` | `__builtin_cce_rls_buf` |

#### Ops in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO Name | C Semantics |
|-------------|-------------------|-------------|
| `mem_bar(VV_ALL)` | `pto.mem_bar "VV_ALL"` | `mem_bar(MEM_TYPE);  // Fence: all prior V ops complete before subsequent V ops` |
| `mem_bar(VST_VLD)` | `pto.mem_bar "VST_VLD"` | `// Fence: all prior vector stores visible before subsequent vector loads` |
| `mem_bar(VLD_VST)` | `pto.mem_bar "VLD_VST"` | `// Fence: all prior vector loads complete before subsequent vector stores` |
| `vnop()` | `pto.vnop` | `__asm__ volatile("vnop");` |

**MISMATCH:**
- `mem_bar` is **missing** from vpto-spec. It's required for correctness when UB addresses alias within the vector pipe.
- `vnop` is missing from vpto-spec.

**Decision needed:** Is `pto.pipe_barrier "PIPE_V"` equivalent to `mem_bar(VV_ALL)`? If not, `pto.mem_bar` needs to be added.

---

### Section 2–3: Copy Programming & Transfers

These are **vpto-spec only** — a5_intrinsic doesn't cover DMA/copy ops. No merge needed.

| VPTO Op | Purpose |
|---------|---------|
| `pto.set_loop*_stride_outtoub` | Configure GM→UB DMA strides |
| `pto.set_loop*_stride_ubtoout` | Configure UB→GM DMA strides |
| `pto.set_loop_size_*` | Configure DMA burst count |
| `pto.copy_gm_to_ubuf` | GM → UB transfer |
| `pto.copy_ubuf_to_ubuf` | UB → UB copy |
| `pto.copy_ubuf_to_gm` | UB → GM transfer |

**No mismatch.** a5_intrinsic operates below the DMA layer.

---

### Section 4: Vector, Predicate And Align Loads

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vlds` (NORM) | `vld` / `vlds` | `for (int i = 0; i < N; i++) dst[i] = UB[base + offset + i * sizeof(T)];` |
| `pto.vlds` (BLK) | `vsldb` | `// Block-strided load for 2D tile access` |
| `pto.vlds` (DINTLV_B32) | `vld` DINTLV_B32 | `for (int i = 0; i < 64; i++) dst[i] = UB[base + 8*i];  // even 32-bit elements` |
| `pto.vlds` (UNPK_B16) | `vld` UNPK_B16 | `for (int i = 0; i < 64; i++) dst_i32[i] = (uint32_t)UB_i16[base + 2*i];  // 16→32 zero-extend` |
| `pto.vldas` | `vldas` | `align_state = UB[base + offset];  // Prime alignment buffer` |
| `pto.vldus` | `vldu` | `dst = combine(align_state, UB[base + offset]);  // Unaligned load using align state` |
| `pto.vplds` | `plds` | `mask = UB_mask[base + offset];  // Load predicate with scalar offset` |
| `pto.vpld` | `pld` | `mask = UB_mask[base + areg_offset];  // Load predicate with areg` |
| `pto.vpldi` | `pldi` | `mask = UB_mask[base + imm_offset];  // Load predicate with immediate` |
| `pto.vldx2` | `vld` DINTLV_* | `// Dual load: deinterleave into low/high vectors` |
| `pto.vgather2` | `vgather2` | `for (int i = 0; i < N; i++) if (i < active_lanes) dst[i] = UB[base + offsets[i] * sizeof(T)];` |
| `pto.vsld` | `vlds` (strided) | `// Strided load with fixed stride pattern` |
| `pto.vsldb` | `vsldb` | `for (int i = 0; i < N; i++) if (mask[i]) dst[i] = UB[base + block_offset(i, stride)];` |

#### Ops in vpto-spec NOT in a5_intrinsic

| VPTO Op | Purpose | Status |
|---------|---------|--------|
| `pto.vgatherb` | Byte-granularity gather | **EXTRA in vpto-spec** — may be v310-specific variant |
| `pto.vgather2_bc` | Gather with broadcast + mask conditioning | **EXTRA in vpto-spec** |

#### Ops/modes in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO | C Semantics |
|-------------|--------------|-------------|
| `vld` BRC_B8/B16/B32 | `pto.vlds {dist="BRC_B32"}` | `for (int i = 0; i < N; i++) dst[i] = UB[base];  // Broadcast single element` |
| `vld` US_B8/B16 | `pto.vlds {dist="US_B8"}` | `for (int i = 0; i < N/2; i++) { dst[2*i] = dst[2*i+1] = UB[base + i]; }  // Upsample` |
| `vld` DS_B8/B16 | `pto.vlds {dist="DS_B8"}` | `for (int i = 0; i < N; i++) dst[i] = UB[base + 2*i];  // Downsample` |
| `vld` SPLT4CHN_B8 | `pto.vlds {dist="SPLT4CHN_B8"}` | `// Split 4-channel interleaved (RGBA → R plane)` |
| `vld` SPLT2CHN_B8/B16 | `pto.vlds {dist="SPLT2CHN_B8"}` | `// Split 2-channel interleaved` |

**MISMATCH:**
- vpto-spec `pto.vlds` dist tokens only allow `NORM | BLK | DINTLV_B32 | UNPK_B16`
- a5_intrinsic supports many more dist modes: BRC_*, US_*, DS_*, SPLT*, UNPK_B8/B32, DINTLV_B8/B16
- `pto.vldx2` dist tokens (`DINTLV_B8 | DINTLV_B16 | DINTLV_B32 | BDINTLV`) cover some of the dual-load DINTLV modes

**Decision needed:** Should the dist token set for `pto.vlds` be expanded to include BRC, US, DS, SPLT modes? Or are these handled differently in vpto-spec?

---

### Section 5: Materialization And Predicate Construction

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vdup` | `vdup` | `for (int i = 0; i < N; i++) dst[i] = scalar_or_src[position];` |
| `pto.vpset_b8` | `pset_b8` | `mask = pattern_mask(PAT);  // e.g., PAT_ALL → all 1s` |
| `pto.vpset_b16` | `pset_b16` | `mask = pattern_mask_b16(PAT);` |
| `pto.vpset_b32` | `pset_b32` | `mask = pattern_mask_b32(PAT);` |
| `pto.vpge_b8` | `pge_b8` | `for (int i = 0; i < 256; i++) mask[i] = (i < len);  // Tail mask` |
| `pto.vpge_b16` | `pge_b16` | `for (int i = 0; i < 128; i++) mask[i] = (i < len);` |
| `pto.vpge_b32` | `pge_b32` | `for (int i = 0; i < 64; i++) mask[i] = (i < len);` |
| `pto.vppack` | `ppack` | `// Narrowing pack of predicate register` |
| `pto.vpunpack` | `punpack` | `// Widening unpack of predicate register` |

#### Ops in vpto-spec NOT in a5_intrinsic

| VPTO Op | Purpose | Status |
|---------|---------|--------|
| `pto.vbr` | Scalar-to-vector broadcast/materialization | **EXTRA in vpto-spec** — may be a lowering-time construct |

#### Ops in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO | C Semantics |
|-------------|--------------|-------------|
| `vdupi` | `pto.vdupi` | `for (int i = 0; i < N; i++) dst[i] = (T)immediate;  // Immediate broadcast` |
| `pand` | `pto.vpand` | `for (int i = 0; i < N; i++) if (mask[i]) dst[i] = src0[i] & src1[i];` |
| `por` | `pto.vpor` | `for (int i = 0; i < N; i++) if (mask[i]) dst[i] = src0[i] | src1[i];` |
| `pxor` | `pto.vpxor` | `for (int i = 0; i < N; i++) if (mask[i]) dst[i] = src0[i] ^ src1[i];` |
| `pmov` | `pto.vpmov` | `for (int i = 0; i < N; i++) if (mask[i]) dst[i] = src[i];` |
| `pintlv` | `pto.vpintlv` | `// Full predicate interleave (both halves)` |
| `pdintlv` | `pto.vpdintlv` | `// Full predicate deinterleave (both halves)` |
| `pslide` | `pto.vpslide` | `// Predicate slide/shift` |

**MISMATCH:**
- vpto-spec has `pto.vpnot` and `pto.vpsel` for predicate manipulation
- a5_intrinsic has a richer set: pand, por, pxor, pmov, pintlv, pdintlv, pslide
- vpto-spec has `pto.vpdintlv_b8` and `pto.vpintlv_b16` (partial: specific byte widths), a5_intrinsic has generic pintlv/pdintlv

---

### Section 6: Unary Vector Ops

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics | A5 Types |
|---------|-------------|-------------|----------|
| `pto.vabs` | `vabs` | `for (int i = 0; i < N; i++) dst[i] = (src[i] < 0) ? -src[i] : src[i];` | i8-i32, f16, f32 |
| `pto.vexp` | `vexp` | `for (int i = 0; i < N; i++) dst[i] = expf(src[i]);` | f16, f32 |
| `pto.vln` | `vln` | `for (int i = 0; i < N; i++) dst[i] = logf(src[i]);` | f16, f32 |
| `pto.vsqrt` | `vsqrt` | `for (int i = 0; i < N; i++) dst[i] = sqrtf(src[i]);` | f16, f32 |
| `pto.vrec` | `vrec` | `for (int i = 0; i < N; i++) dst[i] = 1.0f / src[i];` | f16, f32 |
| `pto.vrelu` | `vrelu` | `for (int i = 0; i < N; i++) dst[i] = (src[i] > 0) ? src[i] : 0;` | f16, f32 |
| `pto.vnot` | `vnot` | `for (int i = 0; i < N; i++) dst[i] = ~src[i];` | all int types |
| `pto.vcadd` | `vcadd` | `T sum = 0; for (int i = 0; i < N; i++) sum += src[i]; dst[0] = sum; memset(&dst[1], 0, (N-1)*sizeof(T));` | i16-i64, f16, f32 |
| `pto.vcmax` | `vcmax` | `T mx = -INF; int idx = 0; for (int i = 0; i < N; i++) if (src[i] > mx) { mx = src[i]; idx = i; } dst_val[0] = mx; dst_idx[0] = idx;` | i16-i32, f16, f32 |
| `pto.vcmin` | `vcmin` | `T mn = INF; int idx = 0; for (int i = 0; i < N; i++) if (src[i] < mn) { mn = src[i]; idx = i; } dst_val[0] = mn; dst_idx[0] = idx;` | i16-i32, f16, f32 |
| `pto.vbcnt` | `vbcnt` | `for (int i = 0; i < N; i++) dst[i] = __builtin_popcount(src[i]);` | all int types |
| `pto.vcls` | `vcls` | `for (int i = 0; i < N; i++) dst[i] = count_leading_sign_bits(src[i]);` | all int types |

#### Ops in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO | C Semantics | A5 Types |
|-------------|--------------|-------------|----------|
| `vneg` | `pto.vneg` | `for (int i = 0; i < N; i++) dst[i] = -src[i];` | i8-i32, f16, f32 |
| `vrsqrt` | `pto.vrsqrt` | `for (int i = 0; i < N; i++) dst[i] = 1.0f / sqrtf(src[i]);` | f16, f32 |
| `vcgadd` | `pto.vcgadd` | see below | i16-i32, f16, f32 |
| `vcgmax` | `pto.vcgmax` | see below | i16-i32, f16, f32 |
| `vcgmin` | `pto.vcgmin` | see below | i16-i32, f16, f32 |
| `vcpadd` | `pto.vcpadd` | see below | f16, f32 |
| `vmov` | `pto.vmov` | `for (int i = 0; i < N; i++) if (mask[i]) dst[i] = src[i];` | all |

**Group Reduction (vcgadd) — Per-DataBlock semantics:**

```c
// vcgadd: sum reduction within each 32-byte DataBlock independently
// For vreg<64xf32>: K=8 elements per DataBlock, 8 DataBlocks
int K = 256 / sizeof(T) / 8;  // elements per DataBlock
for (int g = 0; g < 8; g++) {
    T sum = 0;
    for (int i = 0; i < K; i++)
        if (mask[g*K + i]) sum += src[g*K + i];
    dst[g*K] = sum;
    for (int i = 1; i < K; i++) dst[g*K + i] = 0;
}
// Output positions for f32: dst[0], dst[8], dst[16], dst[24], dst[32], dst[40], dst[48], dst[56]
```

**Prefix Sum (vcpadd):**

```c
// vcpadd: inclusive prefix sum (scan)
dst[0] = src[0];
for (int i = 1; i < N; i++)
    dst[i] = dst[i-1] + src[i];
```

**MISMATCH SUMMARY:**
- `vneg`, `vrsqrt`: Common unary ops **missing** from vpto-spec
- `vcgadd/vcgmax/vcgmin`: Group (per-DataBlock) reductions **missing** — these are distinct from vcadd/vcmax/vcmin
- `vcpadd`: Prefix sum **missing**
- `vmov`: Vector move **missing** (may map to a copy pattern in MLIR?)

---

### Section 7: Binary Vector Ops

#### Matched Ops — All 1:1

| VPTO Op | a5 Intrinsic | C Semantics | A5 Types |
|---------|-------------|-------------|----------|
| `pto.vadd` | `vadd` | `for (int i = 0; i < N; i++) dst[i] = src0[i] + src1[i];` | i8-i64, f16, bf16, f32 |
| `pto.vsub` | `vsub` | `for (int i = 0; i < N; i++) dst[i] = src0[i] - src1[i];` | i8-i64, f16, bf16, f32 |
| `pto.vmul` | `vmul` | `for (int i = 0; i < N; i++) dst[i] = src0[i] * src1[i];` | i16-i32, f16, bf16, f32 (NOT i8) |
| `pto.vdiv` | `vdiv` | `for (int i = 0; i < N; i++) dst[i] = src0[i] / src1[i];` | f16, f32 only |
| `pto.vmax` | `vmax` | `for (int i = 0; i < N; i++) dst[i] = (src0[i] > src1[i]) ? src0[i] : src1[i];` | i8-i32, f16, bf16, f32 |
| `pto.vmin` | `vmin` | `for (int i = 0; i < N; i++) dst[i] = (src0[i] < src1[i]) ? src0[i] : src1[i];` | i8-i32, f16, bf16, f32 |
| `pto.vand` | `vand` | `for (int i = 0; i < N; i++) dst[i] = src0[i] & src1[i];` | all int types |
| `pto.vor` | `vor` | `for (int i = 0; i < N; i++) dst[i] = src0[i] \| src1[i];` | all int types |
| `pto.vxor` | `vxor` | `for (int i = 0; i < N; i++) dst[i] = src0[i] ^ src1[i];` | all int types |
| `pto.vshl` | `vshl` | `for (int i = 0; i < N; i++) dst[i] = src0[i] << src1[i];` | all int types |
| `pto.vshr` | `vshr` | `for (int i = 0; i < N; i++) dst[i] = src0[i] >> src1[i];  // arithmetic for signed, logical for unsigned` | all int types |

**No mismatches.** Full 1:1 correspondence.

---

### Section 8: Vec-Scalar Ops

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vadds` | `vadds` | `for (int i = 0; i < N; i++) dst[i] = src[i] + scalar;` |
| `pto.vmuls` | `vmuls` | `for (int i = 0; i < N; i++) dst[i] = src[i] * scalar;` |
| `pto.vmaxs` | `vmaxs` | `for (int i = 0; i < N; i++) dst[i] = (src[i] > scalar) ? src[i] : scalar;` |
| `pto.vmins` | `vmins` | `for (int i = 0; i < N; i++) dst[i] = (src[i] < scalar) ? src[i] : scalar;` |
| `pto.vlrelu` | `vlrelu` | `for (int i = 0; i < N; i++) dst[i] = (src[i] >= 0) ? src[i] : alpha * src[i];` |
| `pto.vshls` | `vshls` | `for (int i = 0; i < N; i++) dst[i] = src[i] << scalar;` |
| `pto.vshrs` | `vshrs` | `for (int i = 0; i < N; i++) dst[i] = src[i] >> scalar;` |

#### Ops in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO | C Semantics |
|-------------|--------------|-------------|
| `vsubs` | `pto.vsubs` | `for (int i = 0; i < N; i++) dst[i] = src[i] - scalar;` |
| `vands` | `pto.vands` | `for (int i = 0; i < N; i++) dst[i] = src[i] & scalar;` |
| `vors` | `pto.vors` | `for (int i = 0; i < N; i++) dst[i] = src[i] \| scalar;` |
| `vxors` | `pto.vxors` | `for (int i = 0; i < N; i++) dst[i] = src[i] ^ scalar;` |

**MISMATCH:** `vsubs`, `vands`, `vors`, `vxors` are **missing** from vpto-spec.

---

### Section 9: Carry, Compare And Select

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vaddc` | `vaddc` | `for (int i = 0; i < N; i++) { uint64_t r = (uint64_t)src0[i] + src1[i]; dst[i] = (T)r; carry[i] = (r >> bitwidth); }` |
| `pto.vsubc` | `vsubc` | `for (int i = 0; i < N; i++) { dst[i] = src0[i] - src1[i]; borrow[i] = (src0[i] < src1[i]); }` |
| `pto.vaddcs` | `vaddcs` | `// Add with carry-in and carry-out` |
| `pto.vsubcs` | `vsubcs` | `// Subtract with borrow-in and borrow-out` |
| `pto.vsel` | `vsel` | `for (int i = 0; i < N; i++) dst[i] = mask[i] ? src0[i] : src1[i];` |
| `pto.vselr` | `vselr` | `for (int i = 0; i < N; i++) dst[i] = mask[i] ? src1[i] : src0[i];  // Reversed` |
| `pto.vcmp` | `vcmp` | `for (int i = 0; i < N; i++) if (seed_mask[i]) dst_mask[i] = (src0[i] CMP src1[i]);` |
| `pto.vcmps` | `vcmps` | `for (int i = 0; i < N; i++) if (seed_mask[i]) dst_mask[i] = (src[i] CMP scalar);` |
| `pto.vpnot` | `pnot` | `for (int i = 0; i < N; i++) if (mask[i]) dst[i] = ~src[i];` |
| `pto.vpsel` | `psel` | `for (int i = 0; i < N; i++) dst[i] = sel[i] ? src0[i] : src1[i];` |

#### Ops in vpto-spec NOT in a5_intrinsic

| VPTO Op | Purpose |
|---------|---------|
| `pto.vselrv2` | Select reverse v2 variant — **not documented in a5_intrinsic** |

#### Ops in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO | C Semantics |
|-------------|--------------|-------------|
| `vprelu` | `pto.vprelu` | `for (int i = 0; i < N; i++) dst[i] = (src[i] >= 0) ? src[i] : alpha_vec[i] * src[i];  // Parametric ReLU` |

**Minor mismatch:** `vprelu` (vector-alpha leaky relu) missing from vpto-spec. `vlrelu` (scalar-alpha) is present.

---

### Section 10: Pairing And Interleave

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vintlv` | `vintlv` | `// Interleave: dst = {src0[0], src1[0], src0[1], src1[1], ...}` |
| `pto.vdintlv` | `vdintlv` | `// Deinterleave: even elements → low, odd → high` |

#### Ops in vpto-spec NOT in a5_intrinsic

| VPTO Op | Purpose |
|---------|---------|
| `pto.vintlvv2` | Partial interleave with LOWER/HIGHER selection |
| `pto.vdintlvv2` | Partial deinterleave with LOWER/HIGHER selection |
| `pto.vpdintlv_b8` | Predicate deinterleave (b8-specific) |
| `pto.vpintlv_b16` | Predicate interleave (b16-specific) |

#### Ops in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO | C Semantics |
|-------------|--------------|-------------|
| `vslide` | `pto.vslide` | `// Concatenate src0+src1 and extract N-element window at offset amt` |
| `vsld` (single-src) | `pto.vsld_shift` | `// Single-source slide (shift with zero fill)` |
| `vsqz` | `pto.vsqz` | `int j = 0; for (int i = 0; i < N; i++) if (mask[i]) dst[j++] = src[i]; while (j < N) dst[j++] = 0;  // Compress` |
| `vusqz` | `pto.vusqz` | `// Expand: scatter front elements to mask-active positions` |
| `vgather` (reg) | `pto.vgather_reg` | `for (int i = 0; i < N; i++) dst[i] = src[index[i] % N];  // In-register permute (NOT memory gather)` |
| `vtranspose` | `pto.vtranspose` | `// In-register transpose with configurable pattern` |
| `vpack` | `pto.vpack` | `// Narrowing pack: two wide vectors → one narrow vector` |
| `vsunpack` | `pto.vsunpack` | `// Sign-extending unpack: narrow → wide (half)` |
| `vzunpack` | `pto.vzunpack` | `// Zero-extending unpack: narrow → wide (half)` |

**MISMATCH — significant:**
- `vslide`, `vsqz/vusqz`, `vtranspose`, `vgather` (in-register permute), `vpack/vsunpack/vzunpack` are all **missing** from vpto-spec
- Note: vpto-spec's `pto.vgather2` is a **memory** gather. a5_intrinsic's `vgather` (register permute) is a completely different operation
- Note: vpto-spec's `pto.vsld` is a **strided load**. a5_intrinsic's `vsld` is a **single-source slide/shift** — name collision!

---

### Section 11: Conversion, Index And Sort

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vcvt` | `vcvt`/`vcvtff`/`vcvtfi`/`vcvtif` | `for (int i = 0; i < N; i++) dst[i] = convert(src[i], T_src, T_dst, round_mode);` |
| `pto.vmrgsort4` | `vmrgsort4` | `// Merge-sort 4 pre-sorted input vectors` |

#### Ops in vpto-spec NOT in a5_intrinsic

| VPTO Op | Purpose |
|---------|---------|
| `pto.vtrc` | Float truncation/rounding to integer-valued float |
| `pto.vci` | Lane index generation (`dst[i] = base_index + i`) |
| `pto.vbitsort` | Bit-level sorting |

#### A5 Conversion Details for vpto-spec

```c
// Float-Float conversions (vcvtff):
//   f32 ↔ f16, f32 ↔ bf16, f16 ↔ bf16

// Float-Int conversions (vcvtfi):
//   f16 → i16, f16 → i32, f32 → i16, f32 → i32, bf16 → i32

// Int-Float conversions (vcvtif):
//   i16 → f16, i32 → f32

// Round modes: R (nearest-even), A (away), F (floor), C (ceil), Z (truncate)

// Width-changing conversion pattern (narrowing, e.g. f32 → f16):
//   vcvt(dst, src, mask, ROUND_R, RS_ENABLE, PART_EVEN);  // even elements
//   vcvt(dst, src, mask, ROUND_R, RS_ENABLE, PART_ODD);   // odd elements
//   vor(result, even_result, odd_result, mask);            // merge
```

**No major mismatch** for conversions — vpto-spec's `pto.vcvt` with round_mode/sat/part attributes covers the a5_intrinsic conversion model.

---

### Section 12: Extended Arithmetic

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vmull` | `vmull` | `for (int i = 0; i < 64; i++) { int64_t r = (int64_t)src0_i32[i] * (int64_t)src1_i32[i]; dst_lo[i] = (int32_t)(r & 0xFFFFFFFF); dst_hi[i] = (int32_t)(r >> 32); }` |

#### Ops in vpto-spec NOT in a5_intrinsic

| VPTO Op | Purpose |
|---------|---------|
| `pto.vmula` | Multiply-accumulate: `acc + lhs * rhs` with MODE_ZEROING/MERGING |

#### Ops in a5_intrinsic NOT in vpto-spec

| a5 Intrinsic | Proposed VPTO | C Semantics |
|-------------|--------------|-------------|
| `vaddrelu` | `pto.vaddrelu` | `for (int i = 0; i < N; i++) dst[i] = max(src0[i] + src1[i], 0);` |
| `vsubrelu` | `pto.vsubrelu` | `for (int i = 0; i < N; i++) dst[i] = max(src0[i] - src1[i], 0);` |
| `vaxpy` | `pto.vaxpy` | `for (int i = 0; i < N; i++) dst[i] = alpha * src0[i] + src1[i];` |
| `vaddreluconv_f322f16` | `pto.vaddreluconv` | `for (int i = 0; i < 64; i++) dst_f16[i] = f32_to_f16(max(src0[i] + src1[i], 0));` |
| `vaddreluconv_f162s8` | `pto.vaddreluconv` | `// Fused: add + relu + convert f16→i8` |
| `vmulconv_f162s8` | `pto.vmulconv` | `// Fused: mul + convert f16→i8` |

**MISMATCH — significant:**
- Fused ops (`vaddrelu`, `vsubrelu`, `vaxpy`, `vaddreluconv_*`, `vmulconv_*`) are all **missing** from vpto-spec
- These are A5-specific HW-fused operations — important for performance

---

### Section 13–14: Stores

#### Matched Ops

| VPTO Op | a5 Intrinsic | C Semantics |
|---------|-------------|-------------|
| `pto.vsts` | `vst`/`vsts` | `for (int i = 0; i < N; i++) UB[base + offset + i*sizeof(T)] = src[i];` |
| `pto.vscatter` | `vscatter` | `for (int i = 0; i < N; i++) if (i < active) UB[base + offsets[i]*sizeof(T)] = src[i];` |
| `pto.vpsts` | `psts` | `UB_mask[base + offset] = mask_reg;` |
| `pto.vpst` | `pst` | `UB_mask[base + areg_offset] = mask_reg;` |
| `pto.vpsti` | `psti` | `UB_mask[base + imm_offset] = mask_reg;` |
| `pto.vstx2` | `vst` INTLV_* | `// Dual interleaved store (SoA → AoS)` |
| `pto.vsstb` | `vsstb` | `// Block-strided store` |
| `pto.vsta` / `pto.vstas` / `pto.vstar` | `vstas` | `// Alignment state store/flush` |
| `pto.vpstu` / `pto.vstu` / `pto.vstus` / `pto.vstur` | `vstus`/`vstu` | `// Stateful unaligned store with SSA state threading` |

#### Store dist modes in a5_intrinsic NOT in vpto-spec

| a5 Mode | Purpose |
|---------|---------|
| `NORM_B8/B16/B32` | Normal contiguous (different byte widths) — vpto-spec has generic NORM |
| `PK_B16/PK_B32` | Pack/narrowing store (32→16, 64→32) |
| `MRG4CHN_B8` | Merge 4 planes into interleaved (e.g. R,G,B,A → RGBA) |
| `MRG2CHN_B8/B16` | Merge 2 planes into interleaved |

**MISMATCH:**
- vpto-spec `pto.vsts` dist tokens not fully enumerated
- a5_intrinsic's MRG (channel merge) store modes not in vpto-spec
- `pto.vsts_pred` (predicated store with active_lanes) in vpto-spec but not clearly in a5_intrinsic

---

## Grand Summary: ISA Coverage Matrix

### Ops in BOTH (1:1 match) — 50+ ops

All binary arithmetic, basic unary, core load/store, compare/select, carry ops, interleave/deinterleave, conversion, sort, and widening multiply match perfectly.

### Ops in vpto-spec ONLY — 12 ops

| VPTO Op | Category | Notes |
|---------|----------|-------|
| `pto.vbr` | Materialization | Lowering construct? |
| `pto.vgatherb` | Load | Byte gather variant |
| `pto.vgather2_bc` | Load | Broadcast-conditioned gather |
| `pto.vselrv2` | Select | Reverse select v2 |
| `pto.vintlvv2` | Interleave | Partial interleave |
| `pto.vdintlvv2` | Interleave | Partial deinterleave |
| `pto.vtrc` | Conversion | Truncate/round |
| `pto.vci` | Index | Lane index generation |
| `pto.vbitsort` | Sort | Bit-level sort |
| `pto.vmula` | Extended | Multiply-accumulate |
| `pto.vsts_pred` | Store | Predicated store |
| Copy/DMA ops (6) | Memory | GM↔UB transfers |

### Ops in a5_intrinsic ONLY — 25+ ops

| Category | Missing Ops | Priority |
|----------|------------|----------|
| **Unary** | `vneg`, `vrsqrt` | **HIGH** — common ops |
| **Reduction** | `vcgadd`, `vcgmax`, `vcgmin` (group/DataBlock) | **HIGH** — needed for softmax, attention |
| **Reduction** | `vcpadd` (prefix sum) | **MEDIUM** |
| **Data Movement** | `vslide`, `vsld` (shift), `vsqz`/`vusqz`, `vtranspose`, `vgather` (reg permute) | **HIGH** — core data rearrangement |
| **Pack/Unpack** | `vpack`, `vsunpack`, `vzunpack` | **MEDIUM** |
| **Vec-Scalar** | `vsubs`, `vands`, `vors`, `vxors` | **LOW** — can compose from binary ops |
| **Fused** | `vaddrelu`, `vsubrelu`, `vaxpy`, `vaddreluconv_*`, `vmulconv_*` | **MEDIUM** — perf optimization |
| **Predicate** | `pand`, `por`, `pxor`, `pmov`, `pslide` | **MEDIUM** |
| **Misc** | `vmov`, `vdupi`, `vprelu` | **LOW** |
| **Sync** | `mem_bar`, `vnop` | **HIGH** — correctness |

### Name Collisions

| Name | vpto-spec meaning | a5_intrinsic meaning | Resolution |
|------|------------------|---------------------|------------|
| `vsld` | **Strided load** from UB | **Single-source slide** (shift with zero fill) | Need different names: `pto.vsld` = strided load, `pto.vshift`? = slide |
| `vgather` | **Memory** gather (from UB) | **In-register** permute (lookup table) | Need different names: `pto.vgather2` = memory, `pto.vperm`? = register |

---

## Merge Action Items (For Lok's Confirmation)

1. **Architecture naming:** Unify "Ascend 950" vs "A5" — propose: "Ascend 950 A5 Vector Core"?
2. **mem_bar:** Add `pto.mem_bar` or confirm `pto.pipe_barrier` covers it?
3. **vneg, vrsqrt:** Add to Section 6 (Unary)?
4. **vcgadd/vcgmax/vcgmin:** Add to Section 6 with DataBlock semantics? Or new section?
5. **vslide, vsqz, vtranspose, vpack:** Add to Section 10 (Pairing/Interleave) or new "Data Rearrangement" section?
6. **vsubs, vands, vors, vxors:** Add to Section 8 (Vec-Scalar)?
7. **Fused ops (vaddrelu, vaxpy, etc.):** Add new Section 12.5 or extend Section 12?
8. **Predicate ops (pand, por, pxor):** Add to Section 9 alongside vpnot/vpsel?
9. **Load dist modes (BRC, US, DS, SPLT, MRG):** Expand dist token sets?
10. **Name collisions (vsld, vgather):** Confirm naming resolution?
11. **Predication modes (ZEROING/MERGING/MERGING_SRC0):** Add to vpto-spec type system or as per-op attribute?
12. **DataBlock concept:** Add to Core Types or architecture section?

---

*Document Version: 1.0*
*Generated: 2026-03-24*
*Sources: vpto-spec.md (2026-03-20), a5_intrinsic_ir.md v3.2 (2026-03-21)*
