# VPTO Instruction Use Case Plan — Per-ISA Coverage & Gap Analysis

> For each VPTO instruction in `vpto-spec.md`: what user-facing examples we should
> provide, what complex patterns are missing, and priority for coverage.
>
> Updated: 2026-03-23 (v1.1 — updated with pto-isa lib source references)

---

## Coverage Legend

| Symbol | Meaning |
|--------|---------|
| **HAS** | PTOAS test sample exists or example in spec |
| **NEED** | Use case needed — not yet covered |
| **GAP** | Entire instruction family missing from VPTO spec |
| **P0** | Must have (core user pattern) |
| **P1** | Should have (common composition pattern) |
| **P2** | Nice to have (advanced/niche) |

---

## 1. Sync & Resource Control

### `pto.vset_flag` / `pto.vwait_flag`

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 1.1 | MTE↔Vector pipe double buffer | P0 | HAS (Sync/) | SET_FLAG + WAIT_FLAG for GM→UB→VRF pipeline. See `TSync.hpp` `Event<SrcOp,DstOp>` template with `set_flag`/`wait_flag` for pipe pairs. |
| 1.2 | All-core sync (mode 0) | P1 | HAS (a2a3 FA) | `SET_CROSS_CORE_V` is for mode-0 all C/V cores sync, not intra-block. Example in `pto-isa/kernels/manual/a2a3/flash_atten/fa_performance_kernel.cpp` using `TSyncCVID` for cross-die core slot mapping. |
| 1.3 | Intra-block C↔V sync | P0 | HAS (a5 FA) | A5 recommended pattern: `set_intra_block`/`wait_intra_block` for C→V and V→C data handoff. See `TSync_Custom.hpp` (`record`/`wait`/`allocate`/`free` with PIPE_FIX/PIPE_MTE2/PIPE_MTE3 + flag_id pairs). A5 FA kernel in `pto-isa/kernels/manual/a5/flash_atten/` uses this wrapper for QK→softmax→PV pipeline. |

### `pto.vget_buf` / `pto.vrls_buf`

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 1.4 | Buffer-ID ping-pong | P1 | NEED | GET_BUF → compute → RLS_BUF for multi-buffered UB pipelines |

**Source references for sync patterns:**
- `pto-isa/include/pto/npu/a5/TSync.hpp` — `Event<SrcOp,DstOp>` template, pipe mapping, cross-core detection (`IsCrossCoreEvent` for TMOV_A2V/V2M/TEXTRACT_V2M)
- `pto-isa/include/pto/npu/a5/custom/TSync_Custom.hpp` — `TSync_Custom<ProducerOp,ConsumerOp>` with C2V/V2C inference, forward dependency (`record`/`wait`) and backward dependency (`allocate`/`free`)
- `pto-isa/include/pto/npu/a5/custom/TSyncCVID.hpp` — FFTS event IDs 12-15 reserved for CV comm, core/die slot mapping
- `pto-isa/kernels/manual/a2a3/flash_atten/fa_performance_kernel.cpp` — full FA pipeline with all sync patterns (QK→softmax→PV→GU)
- `pto-isa/kernels/manual/a5/flash_atten/` — A5 variant (symlinks + local softmax, builds with `dav-c310`)

---

## 2. Vector Thread & Loop Control

### `pto.vthread_fetch` / `pto.vparam_buffer` / `pto.vloop`

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 2.1 | Simple VF launch with param push | — | DEFER | Still under discussion whether to expose to programmer. Compiler auto-generates VF/PB/VLOOP from `vf_scope`. |
| 2.2 | Nested VLOOP (2-level tile iteration) | — | DEFER | Same — compiler decides VLOOPv2 vs software loop. |
| 2.3 | VF_SIMT dispatch | — | DEFER | Same — not user-exposed currently. |
| 2.4 | Multi-push PB sequence (>4 params) | — | DEFER | Same — auto-captured by compiler. |

**Decision (from Lok):** Not exposing these to programmer right now. Still under discussion. The pto-isa lib uses `__VEC_SCOPE__` / `__tf__` which the compiler lowers to VF/PB/VLOOP automatically. Skip for now.

### `pto.vaddr_gen`

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 2.5 | 2D tile iteration with VAG | P1 | DEFER | No explicit VAG usage found in `pto-isa/include/pto/npu/a5/` headers — compiler handles address generation. Rely on compiler to lower address patterns to VAG. |
| 2.6 | Strided access with POST_UPDATE | P1 | HAS (a5 lib) | POST_UPDATE used in `TRowReduce.hpp` (`vlds` with `POST_UPDATE`), `TCvt.hpp`, `TGather.hpp`, `TBinOp.hpp`, `TColExpand.hpp`, `TSort32.hpp`, `TFillPad.hpp`, `TCmp.hpp`, `TCmps.hpp`, `TMov.hpp`. Two variants exist: `VFIMPL_DEFAULT` (with POST_UPDATE) and `VFIMPL_2D_NO_POST_UPDATE` (explicit offset calculation). |

### `pto.vspr_store` / `pto.vmove_ub`

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 2.7 | AR/SPR clear for side-effect reset | P1 | NEED | SPRCLR at kernel start to ensure clean alignment state. Simple boilerplate pattern. |
| 2.8 | UB-to-UB copy for sort padding | P1 | HAS (a5 lib) | `copy_ubuf_to_ubuf` in `TSort32.hpp` (copy src row to tmp for unaligned-tail padding before `vbitsort`) and `TMrgSort.hpp` (copy sorted result from tmp back to dst). |

**Source references for UB-to-UB:**
- `TSort32.hpp:91,144` — `copy_ubuf_to_ubuf(tmpPtr, srcPtr + ...)` for unaligned tail handling
- `TMrgSort.hpp:54` — `copy_ubuf_to_ubuf(dstPtr, tmpPtr, ...)` for merge result writeback

---

## 3. Vector Loads

### `pto.vlds` (VLD/VLDS/VLDI)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 3.1 | Contiguous load (NORM) | P0 | HAS (VectorAddition/) | Basic `vlds %src[%off] {dist="NORM"}` |
| 3.2 | Broadcast load (BRC_B32) | P0 | NEED | Load scalar, broadcast to all 64 f32 lanes — used in scalar×vector multiply |
| 3.3 | Widening load (UNPK_B16) | P0 | HAS (Cvt/) | f16→f32 widening: load 128 f16 elements as 64 f32 in VRF |
| 3.4 | Widening load (UNPK_B8) | P1 | NEED | i8→i16 widening: load 256 bytes as 128 i16 |
| 3.5 | Upsample load (US_B16) | P1 | NEED | Duplicate each f16 element to 2 lanes — used in bilinear interpolation |
| 3.6 | Downsample load (DS_B16) | P1 | NEED | Skip every other element — used in strided convolution |
| 3.7 | Channel split (SPLT4CHN_B8) | P2 | NEED | RGBA→R extraction for image processing |
| 3.8 | Channel split (SPLT2CHN_B16) | P2 | NEED | Complex→real extraction |

**Complex composition examples needed:**

| # | Use Case | Priority | Status | Description |
|---|----------|----------|--------|-------------|
| 3.9 | `tcvt` f32→bf16 via DINTLV + PART + VOR | P0 | HAS (Cvt/) | Full narrowing pattern: 2× VLD, 2× VCVT, VOR, VST |
| 3.10 | `tcvt` f16→f32 via UNPK + PART_EVEN | P0 | HAS (Cvt/) | Full widening pattern |
| 3.11 | Broadcast-multiply pattern | P0 | NEED | BRC_B32 load scalar + VMUL with matrix row — building block for GEMV |
| 3.12 | Row broadcast via BLK load in `trowexpandmul` | P1 | HAS (Rowexpandmul/) | VLD BLK for row-shaped broadcast |

### `pto.vlds_dual` (DINTLV)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 3.13 | AoS→SoA deinterleave (DINTLV_B16) | P0 | NEED | Split interleaved complex f16 into real + imag vectors |
| 3.14 | Narrowing prep (DINTLV_B32 for f32→f16) | P0 | HAS (in tcvt) | Load 2 f32 vectors, convert to bf16 PART_EVEN/ODD |
| 3.15 | Image channel split (DINTLV_B8) | P2 | NEED | RG→R,G for 2-channel image data |

### `pto.vldas` / `pto.vldus` (Unaligned Load)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 3.16 | Unaligned vector load stream | P0 | NEED | `vldas` init → `vldus` chain for non-32B-aligned data |
| 3.17 | Sliding window / convolution | P1 | NEED | `vldas` + repeated `vldus` with stride < VL for overlapping windows |

### `pto.vplds` / `pto.vpld` / `pto.vpldi` (Predicate Load)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 3.18 | Load predicate from precomputed mask | P0 | NEED | PLDS NORM for boundary masking |
| 3.19 | Upsample predicate (PLD US) | P2 | NEED | Widen i16 mask → i32-granularity predicate |

### `pto.vgatherb` (Block Gather)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 3.20 | Block-level gather for transposed tile access | P1 | HAS (Gatherb/) | Gather non-contiguous 32B blocks from UB |
| 3.21 | LUT via block gather | P2 | NEED | Each block offset selects a different table row |

### `pto.vgather2` (Element Gather)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 3.22 | Element-level indexed load | P0 | HAS (Gather/) | `tgather` → VGATHER2 for sparse access |
| 3.23 | Permutation / shuffle via VGATHER2 | P1 | NEED | Index vector defines arbitrary lane reordering |
| 3.24 | Histogram bin reverse-lookup | P2 | NEED | Gather values by bin assignment indices |

### `pto.vsldb` (Block-Strided Load)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 3.25 | 2D block access with non-unit stride | P1 | NEED | Load non-contiguous 32B blocks with block_stride ≠ 32 |
| 3.26 | Column extraction from 2D tile | P1 | NEED | blk_stride = row_bytes to extract one column |

---

## 4. Vector Stores

### `pto.vsts` (VST/VSTI/VSTS)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 4.1 | Contiguous store (NORM_B32) | P0 | HAS (VectorAddition/) | Basic `vsts %v, %dst[%off] {dist="NORM_B32"}` |
| 4.2 | Narrowing store (PK_B16) | P0 | NEED | Store f32 VRF as f16 in UB — the "store unpack" trick for tcvt |
| 4.3 | Narrowing store (PK_B32) | P1 | NEED | Store i64 VRF as i32 in UB |
| 4.4 | Channel merge (MRG4CHN_B8) | P2 | NEED | R,G,B,A planes → RGBA interleaved output |
| 4.5 | Channel merge (MRG2CHN_B16) | P2 | NEED | Real+imag → complex interleaved |
| 4.6 | Predicated store for boundary masking | P0 | NEED | `vsts %v, %dst[%off], pred` where pred masks last-block tail elements |

**Complex composition examples needed:**

| # | Use Case | Priority | Status | Description |
|---|----------|----------|--------|-------------|
| 4.7 | `tcvt` f32→f16 continuous store | P0 | NEED | After `vcvtff` produces 4B result, `VST PK_B16` writes 2B continuously — verify PK_B16 vs PART+VOR tradeoff |
| 4.8 | Predicated single-lane store for reduction | P0 | HAS (Rowsum/) | `vsts` with pred_lane0 to store row reduction scalar |

### `pto.vsts_dual` (INTLV)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 4.9 | SoA→AoS interleave store (INTLV_B16) | P0 | NEED | Write real + imag vectors as interleaved complex f16 |
| 4.10 | Dual-channel image output (INTLV_B8) | P2 | NEED | Merge R,G channels into RG interleaved |

### `pto.vpsts` / `pto.vpst` / `pto.vpsti` (Predicate Store)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 4.11 | Store computed predicate to UB | P1 | NEED | Save comparison result mask for reuse |
| 4.12 | Predicate pack store (PK) | P2 | NEED | PST PK to compress predicate for compact storage |

### `pto.vscatterb` (Element Scatter)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 4.13 | Scatter store for sparse update | P1 | HAS (Scatter/) | Write to non-contiguous UB locations by index |
| 4.14 | Scatter with conflict resolution | P2 | NEED | Two lanes target same address — highest index wins |

### `pto.vsstb` (Block-Strided Store)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 4.15 | 2D block write with stride | P1 | NEED | Store counterpart of `pto.vsldb` |
| 4.16 | Column write to 2D tile | P1 | NEED | blk_stride = row_bytes to write one column |

### Unaligned Stores (`pto.vstu`, `pto.vstus`, `pto.vstur`, `pto.vsta`, `pto.vstas`, `pto.vstar`)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 4.17 | Unaligned store stream (full SSA chain) | P0 | HAS (in spec) | `vldas → vstu → vstus → vstur → vsta` chain example |
| 4.18 | Squeeze + unaligned store for compaction | P1 | NEED | VSQZ → VSTUR for variable-length packed output |

---

## 5. Reduction, Conversion & Sort

### `pto.vcadd` (Cross-Lane Sum)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.1 | Full-vector sum | P0 | HAS (Rowsum/) | `vcadd` for trowsum — single scalar result in lane 0 |
| 5.2 | Masked partial sum | P0 | NEED | `vcadd` with tail predicate for non-VL-aligned data |
| 5.3 | Multi-chunk reduction with vadd | P0 | HAS (Rowsum/) | vcadd per chunk + vadd across chunks |
| 5.4 | u16 input → u32 output widening demo | P1 | NEED | Show accumulator widening: 128 u16 elements → u32 sum |

### `pto.vcmax` / `pto.vcmin` (Cross-Lane Max/Min + Argmax/Argmin)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.5 | Argmax for top-k | P0 | NEED | `vcmax` returns both max value AND index — show both outputs |
| 5.6 | Softmax numerator (row max for stability) | P0 | HAS (Rowmax/) | trowmax uses vcmax in reduction loop |
| 5.7 | Argmin for nearest-neighbor search | P1 | NEED | `vcmin` with index output for distance-based lookup |

### `pto.vreduce_group` (Per-DataBlock Reduction)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.8 | Per-DataBlock sum (VCGADD) for partial softmax | P0 | NEED | 8 independent sums within one vector — useful for 8-row batch softmax |
| 5.9 | Per-DataBlock max (VCGMAX) for block-wise normalization | P1 | NEED | 8 independent max values for per-block scaling |
| 5.10 | Pairwise add (VCPADD) for tree reduction | P1 | NEED | Repeated VCPADD for O(log N) full reduction |
| 5.11 | VCGADD + element 0 extraction for trowsum | P0 | HAS (Rowsum/) | DataBlock sums → extract element 0 per block |

### `pto.vsqueeze` (VSQZ/VUSQZ)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.12 | Stream compaction (squeeze) | P0 | NEED | Compare → predicate → VSQZ → VSTUR for filtering |
| 5.13 | Prefix-count for expand (unsqueeze) | P1 | NEED | VUSQZ to compute scatter indices from predicate |
| 5.14 | Dynamic-length store via squeeze+SQZN | P1 | NEED | VSQZ sets SQZN → VSTUR stores exactly SQZN bytes |

### `pto.vcvt` (Type Conversion)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.15 | f32→f16 narrowing (VCVTFF) | P0 | HAS (Cvt/) | Full pattern with PART_EVEN/ODD |
| 5.16 | f16→f32 widening (VCVTFF) | P0 | HAS (Cvt/) | UNPK_B16 + VCVT PART_EVEN |
| 5.17 | f32→bf16 narrowing | P0 | HAS (Cvt/) | Same split-lane pattern as f32→f16 |
| 5.18 | f32→i32 quantization (VCVTFI) | P0 | NEED | Float to int with rounding mode — post-training quantization |
| 5.19 | i8→f16 dequantization (VCVTIF) | P0 | NEED | Int to float — weight dequant before GEMM |
| 5.20 | f32→FP8 (e4m3/e5m2) | P1 | NEED | FP8 quantization for inference — A5 FP8 Extension |
| 5.21 | FP4 (e2m1/e1m2) ↔ bf16 | P2 | NEED | Ultra-low precision for weight storage |
| 5.22 | i16→i32 widening (VCVTII) | P1 | NEED | Integer promotion for accumulation |
| 5.23 | Chained cvt: i8 → f16 → compute → f16 → i8 | P0 | NEED | Full quant/dequant compute pipeline |

### `pto.vbitsort` (VBS32)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.24 | Top-32 selection by score | P1 | HAS (Sort32/) | Sort 32 {index, score} proposals descending |
| 5.25 | Multi-pass top-K with repeat_times | P2 | NEED | repeat_times > 1 for sorting multiple groups |

### `pto.vmrgsort4` (VMS4v2)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.26 | 4-way merge sort for beam search | P1 | HAS (Mrgsort/) | Merge 4 pre-sorted candidate lists |
| 5.27 | Multi-stage sort: VBS32 → VMS4v2 | P1 | NEED | Compose bitsort + mergesort for large-N top-K |

### `pto.vhistogram` (DHISTv2/CHISTv2)

| # | Use Case | Priority | Status | Notes |
|---|----------|----------|--------|-------|
| 5.28 | Distribution histogram for quantization calibration | P1 | NEED | DHISTv2 to count per-bin frequencies of u8 tensor |
| 5.29 | Cumulative histogram for percentile/CDF | P2 | NEED | CHISTv2 for cumulative distribution |

---

## 6. MISSING from VPTO Spec — ISA Families with GAP

These are A5 VecCore instructions present in `a5_intrinsic_ir.md` but **not yet covered** by any `pto.v*` op in the VPTO spec. Each gap needs a decision: add to spec, or leave as tile-op-only / compiler-internal.

### 6.1 Vector Arithmetic (entire category missing)

The VPTO spec says "No additional A5 VecCore instructions are listed in this category." These are all present in the intrinsic ISA:

| ISA Mnemonic | Intrinsic | Use Case | Priority |
|-------------|-----------|----------|----------|
| `VADD` | `vadd` | Element-wise add | **P0** — most basic compute op |
| `VSUB` | `vsub` | Element-wise subtract | **P0** — subtract for residuals |
| `VMUL` | `vmul` | Element-wise multiply | **P0** — scaling, attention scores |
| `VDIV` | `vdiv` | Element-wise divide | P1 — normalization |
| `VMAX` | `vmax` | Element-wise max | P0 — ReLU, clamp |
| `VMIN` | `vmin` | Element-wise min | P0 — clamp |
| `VAND` | `vand` | Bitwise AND | P1 — masking |
| `VOR` | `vor` | Bitwise OR | P0 — used in narrowing convert merge |
| `VXOR` | `vxor` | Bitwise XOR | P1 |
| `VSHL` | `vshl` | Shift left | P2 |
| `VSHR` | `vshr` | Shift right | P2 |
| `VABS` | `vabs` | Absolute value | P1 — distance computation |
| `VNEG` | `vneg` | Negate | P1 |

**Impact:** Without vector arithmetic in the VPTO spec, users cannot write any compute kernels at the `pto.v*` level. They must use tile ops (`pto.t*`) which compose these internally. **This is the single largest gap.**

### 6.2 Unary Math (transcendental)

| ISA Mnemonic | Use Case | Priority |
|-------------|----------|----------|
| `VEXP` | Exponential (softmax, GELU) | P0 |
| `VLN` | Natural log (cross-entropy) | P0 |
| `VSQRT` | Square root (LayerNorm) | P1 |
| `VRSQRT` | Reciprocal sqrt (normalization) | P1 |
| `VRECIP` | Reciprocal (fast divide) | P1 |

### 6.3 Compare & Select

| ISA Mnemonic | Use Case | Priority |
|-------------|----------|----------|
| `VCMP` | Vector compare → predicate | P0 — branch-free control flow |
| `VSEL` | Select by predicate (ternary) | P0 — conditional assignment |

### 6.4 Data Rearrangement

| ISA Mnemonic | Use Case | Priority |
|-------------|----------|----------|
| `VDUP` | Scalar broadcast to vector | P0 — used in trowexpand |
| `VMOV` | Vector register move | P1 |
| `VINTLV` | In-register interleave | P1 |
| `VSLIDE` | Lane shift / slide | P1 — sliding window patterns |
| `VTRANSPOSE` | Register-level transpose | P0 — layout conversion |
| `VNCHWCONV` | Layout conversion (NCHW↔NHWC) | P1 — image format conversion |

### 6.5 Fused Operations

| ISA Mnemonic | Use Case | Priority |
|-------------|----------|----------|
| `VADDRELU` | Add + ReLU fused | P1 — activation fusion |
| `VAXPY` | a×x + y (scalar-vector FMA) | P0 — BLAS-1, bias add |
| `VMULSCVT` | Multiply + scale + convert | P1 — quantized inference |

### 6.6 Predicate Logic

| ISA Mnemonic | Use Case | Priority |
|-------------|----------|----------|
| `PGE` / `PGT` / `PLE` / `PLT` | Predicate from comparison | P0 |
| `PSET` | Set predicate pattern | P0 — build masks for tail handling |
| `PMOV` | Predicate move | P1 |
| `PSEL` | Predicate select | P1 |
| `PPACK` / `PUNPACK` | Predicate compress/expand | P1 |
| `PDINTLV` | Predicate deinterleave | P2 |

---

## 7. Complex Composition Patterns — Missing Examples

These are multi-instruction patterns that combine VPTO ISA ops to implement
common ML/HPC operations. They should be documented as "recipes" showing
how to compose the primitives.

**Existing pto-isa lib examples to draw from:**
- `pto_macro_fa_softmax.hpp` — streaming FA softmax: `TROWMAX` → `TROWEXPANDSUB` → `TMULS` → `TEXP` → `TROWSUM` → `TRESHAPE` + `TCVT`
- `pto_macro_fa_gu.hpp` — GU update: `TROWEXPANDMUL` → `TADD` → `TROWEXPANDDIV`
- `pto_macro_matmul.hpp` — matmul pipeline: `TEXTRACT` → `TMATMUL` / `TMATMUL_ACC` with ping-pong
- `TSort32.hpp` — unaligned tail handling: `copy_ubuf_to_ubuf` → `vlds` → `vdup` (pad with -inf, `MODE_MERGING`) → `vsts` → `vbitsort`
- `TRowReduce.hpp` — row reduction: `vbr` (init) → `vlds` → `vcadd`/`vcmax`/`vcmin` → `vadd`/`vmax`/`vmin` → `vsts` (1-lane pred)

| # | Pattern | VPTO Ops Involved | Status | Priority |
|---|---------|-------------------|--------|----------|
| 7.1 | **Softmax** (row-wise) | `vcmax` → `vsub`(GAP) → `vexp`(GAP) → `vcadd` → `vdiv`(GAP) | HAS (tile-level in `pto_macro_fa_softmax.hpp`) | P0 |
| 7.2 | **LayerNorm** | `vcadd` (mean) → `vsub`(GAP) → `vmul`(GAP) → `vcadd` (var) → `vrsqrt`(GAP) → `vmul`(GAP) | NEED | P0 |
| 7.3 | **ReLU** | `vcmp`(GAP) → `vsel`(GAP) or `vmax`(GAP) with zero | NEED (tile-level: `TRELU` exists in a5 lib) | P0 |
| 7.4 | **GELU** | `vmul`(GAP) → `vexp`(GAP) → `vadd`(GAP) → `vmul`(GAP) | NEED | P1 |
| 7.5 | **Quantize** (f32→i8) | `vcmax` → `vdiv`(GAP) → `vmul`(GAP) → `vcvtfi` → `vsts PK_B16` | NEED | P0 |
| 7.6 | **Dequantize** (i8→f16) | `vlds UNPK_B8` → `vcvtif` → `vmul`(GAP) scale | NEED | P0 |
| 7.7 | **Scatter-add** (sparse update) | `vgather2` → `vadd`(GAP) → `vscatterb` | NEED | P1 |
| 7.8 | **Stream compaction** | `vcmp`(GAP) → `vsqueeze` → `vstur` → `vstar` | NEED | P1 |
| 7.9 | **Top-K pipeline** | `vbitsort` → `vmrgsort4` (multi-stage) | HAS (tile-level in `TSort32.hpp` + `TMrgSort.hpp`) | P1 |
| 7.10 | **Transpose + compute** | `vtranspose`(GAP) → `vmul`(GAP) → `vcadd` | NEED (tile-level: `TTRANS` in a5 lib) | P1 |
| 7.11 | **Mixed-precision GEMV accumulation** | `vlds UNPK_B16` (f16→f32) → `vmul`(GAP) → `vcadd` → `vcvt` (f32→f16) | NEED | P0 |
| 7.12 | **AoS↔SoA layout transform** | `vlds_dual DINTLV` → process → `vsts_dual INTLV` | NEED | P1 |
| 7.13 | **FP8 inference pipeline** | `vcvt` (fp8→f16) → compute → `vcvt` (f16→fp8) | NEED | P1 |
| 7.14 | **FA C↔V pipeline sync** | `TSync_Custom` record/wait/allocate/free for QK→softmax→PV→GU | HAS (`fa_performance_kernel.cpp`) | P0 |
| 7.15 | **Sort with unaligned tail padding** | `copy_ubuf_to_ubuf` → `vlds` → `vdup` (-inf, `MODE_MERGING`) → `vsts` → `vbitsort` | HAS (`TSort32.hpp`) | P1 |

---

## 8. Coverage Summary

### By VPTO Spec Section

| Section | Total Ops | Has Example | Deferred | Needs Example | Has GAP |
|---------|-----------|-------------|----------|---------------|---------|
| 1. Sync & Resource Control | 4 | 3 | 0 | 1 | 0 |
| 2. Thread & Loop Control | 6 | 1 | 4 | 1 | 0 |
| 3. Loads | 10 | 4 | 0 | 6 | 0 |
| 4. Stores | 12 | 2 | 0 | 10 | 0 |
| 5. Reduction/Convert/Sort | 8 | 4 | 0 | 4 | 0 |
| **Subtotal (in spec)** | **40** | **14** | **4** | **22** | **0** |
| 6. Vector Arithmetic | 0 | 0 | 0 | 0 | 13 |
| 6. Unary/Transcendental | 0 | 0 | 0 | 0 | 5 |
| 6. Compare/Select | 0 | 0 | 0 | 0 | 2 |
| 6. Data Rearrange | 0 | 0 | 0 | 0 | 6 |
| 6. Fused Ops | 0 | 0 | 0 | 0 | 3 |
| 6. Predicate Logic | 0 | 0 | 0 | 0 | 6 |
| **Subtotal (GAP)** | **0** | **0** | **0** | **0** | **35** |
| **TOTAL** | **40** | **14** | **4** | **22** | **35** |

### Priority Distribution

| Priority | Has Example | Deferred | NEED | GAP | Total |
|----------|-------------|----------|------|-----|-------|
| P0 | 6 | 4 | 11 | 15 | 36 |
| P1 | 5 | 1 | 8 | 14 | 28 |
| P2 | 3 | 0 | 3 | 6 | 12 |

### Top 5 Blockers for User-Facing Examples

1. **Vector arithmetic ops missing from spec** — can't write any element-wise compute at `pto.v*` level
2. **Compare + select missing** — can't do conditional operations (ReLU, clamp, masking)
3. **Transcendental ops missing** — can't do softmax, GELU, ln, exp at vector level
4. **VST PK_B16 example missing** — the "store unpack" trick for continuous f16 storage needs verification
5. **Composition patterns partially available at tile level** — softmax and sort patterns exist in pto-isa lib but need VPTO-level equivalents

---

## 9. pto-isa Lib Source Index

Reference paths on pto-b10 (`~/pto-isa/`) for existing implementations:

### Tile Op Headers (`include/pto/npu/a5/`)

| Header | ISA Ops Used | Key Patterns |
|--------|-------------|--------------|
| `TSync.hpp` | `set_flag`/`wait_flag`, `set_intra_block`/`wait_intra_block` | `Event<SrcOp,DstOp>` template, pipe mapping, cross-core detection |
| `custom/TSync_Custom.hpp` | `set_intra_block`/`wait_intra_block` | C↔V sync with forward/backward dependency (record/wait/allocate/free) |
| `custom/TSyncCVID.hpp` | FFTS events 12-15 | Core/die slot mapping for cross-core CV comm |
| `TRowReduce.hpp` | `vbr`, `vlds`, `vcadd`/`vcmax`/`vcmin`, `vadd`/`vmax`/`vmin`, `vsts` | Row reduction with POST_UPDATE vs NO_POST_UPDATE variants |
| `TCvt.hpp` | `vlds UNPK`, `vcvt PART_EVEN/ODD`, `vor`, `vsts` | Widening/narrowing patterns (1799 lines, comprehensive) |
| `TSort32.hpp` | `vbitsort`, `copy_ubuf_to_ubuf`, `vlds`, `vdup`, `vsts` | UB→UB copy for unaligned tail padding |
| `TMrgSort.hpp` | `vmrgsort4`, `copy_ubuf_to_ubuf` | 4-way merge with UB→UB writeback |
| `TGather.hpp` | `vgather2`, `vgather2_bc` | Element gather with POST_UPDATE |
| `TGatherB.hpp` | `vgatherb` | Block gather |
| `TScatter.hpp` | `vscatter` | Element scatter |
| `TLoad.hpp` / `TStore.hpp` | `vlds`/`vsts` all DIST modes | Load/store with ND/DN/NZ layout support |
| `TBinOp.hpp` | `vadd`/`vsub`/`vmul`/`vdiv`/`vmax`/`vmin` | Element-wise binary ops with POST_UPDATE |
| `TUnaryOp.hpp` | `vexp`/`vln`/`vsqrt`/`vrsqrt`/`vrecip`/`vabs`/`vneg` | Unary math ops |
| `common.hpp` | `CreatePredicate`, `GetByteSize` | Utility functions for mask creation |

### Kernel Examples (`kernels/manual/`)

| Path | Description |
|------|-------------|
| `a2a3/flash_atten/fa_performance_kernel.cpp` | Full FA pipeline with all sync (QK→softmax→PV→GU) |
| `a2a3/flash_atten/pto_macro_fa_softmax.hpp` | Streaming softmax: TROWMAX → TROWEXPANDSUB → TMULS → TEXP → TROWSUM |
| `a2a3/flash_atten/pto_macro_fa_gu.hpp` | GU update: TROWEXPANDMUL → TADD → TROWEXPANDDIV |
| `a2a3/flash_atten/pto_macro_matmul.hpp` | Matmul pipeline with ping-pong and TEXTRACT/TMATMUL |
| `a5/flash_atten/` | A5 variant (symlinks + local softmax, `dav-c310` target) |

### Test Cases (`tests/npu/a5/src/st/testcase/`)

97 test directories covering all tile ops. Key ones with ISA pattern examples:
`tcvt/`, `trowsum/`, `tgather/`, `tgatherb/`, `tscatter/`, `tsort32/`, `tmrgsort/`, `trowexpand*/`, `tcol*/`

---

## 10. Proposed Action Plan

### Phase 1: Close Arithmetic GAP (P0)

Add `pto.v*` spec entries for: `vadd`, `vsub`, `vmul`, `vmax`, `vmin`, `vor`,
`vexp`, `vln`, `vcmp`, `vsel`, `vdup`, `vtranspose`, `vaxpy`.

Reference: `TBinOp.hpp`, `TUnaryOp.hpp` in the pto-isa lib show exactly how
these ISA ops are used.

### Phase 2: P0 Use Cases with Source References (11 items)

Write examples for the 11 P0 NEED items using pto-isa lib as source:
broadcast loads, narrowing stores (PK_B16), argmax/argmin usage, squeeze,
FP8/FP4 conversion, quantization pipeline.

### Phase 3: Composition Recipes from FA Kernel (P0)

Document the composition patterns already working in the FA kernel:
- Softmax → extract from `pto_macro_fa_softmax.hpp`
- C↔V sync pipeline → extract from `fa_performance_kernel.cpp` + `TSync_Custom.hpp`
- Sort + pad → extract from `TSort32.hpp`

### Phase 4: P1 Use Cases + Remaining GAPs

Cover P1 items and remaining architectural gaps (predicate logic, fused ops,
data rearrangement).

### Verification Approach

For each use case example:

1. **Write VPTO IR** — the `pto.v*` sequence as an `.mlir` snippet
2. **Compile through PTOAS** — verify it lowers to valid A5VM IR
3. **Cross-check with pto-isa lib** — verify pattern matches existing HPP implementation
4. **Run existing ST tests** — `tests/npu/a5/src/st/testcase/` already has 97 test suites
5. **NPU sim golden test** — compare against NumPy/PyTorch reference

---

---

## 11. AscendC / MicroAPI Cross-Reference (dav_c310)

> Source: `/usr/local/Ascend/cann/arm64-linux/ascendc/include/basic_api/impl/dav_c310/`
> and `highlevel_api/impl/` on pto-b10.
>
> These show how AscendC's user-facing API maps down to the same ISA ops that
> VPTO must cover. Each AscendC API call is a use case pattern for VPTO.

### Basic API → ISA Mapping (dav_c310 impl)

| AscendC Basic API | ISA Ops Used | VPTO Status | Use Case Insight |
|-------------------|-------------|-------------|-----------------|
| `Add`/`Sub`/`Mul`/`Div`/`Max`/`Min` | `vadd`/`vsub`/`vmul`/`vdiv`/`vmax`/`vmin` | **GAP** | All via MicroAPI binary template |
| `AddRelu`, `SubRelu` | `vadd`/`vsub` + `vmax` (fused) | **GAP** | Fused activation — single ISA op `VADDRELU` |
| `FusedMulAdd`, `MulAddDst` | `vmul` + `vadd` (or `vaxpy`) | **GAP** | BLAS-1 FMA pattern |
| `Exp`, `Ln` | `vexp`, `vln` | **GAP** | With `SpecificMode` for precision variants |
| `Abs`, `Not`, `Neg` | `vabs`, `vnot`, `vneg` | **GAP** | |
| `Sqrt`, `Rsqrt` | `vsqrt`; Rsqrt = `Compare` + `Sqrt` + `Div` + `Select` | **GAP** | Rsqrt is software sequence, not single ISA |
| `Reciprocal` | `Duplicate(1.0)` + `Div` | **GAP** | No dedicated ISA — emulated via div |
| `Compare` (LT/GT/EQ/LE/GE/NE) | `vcmp` → predicate | **GAP** | Predicate output, used with `Select` |
| `Select` | `vsel` | **GAP** | Ternary select by predicate mask |
| `Duplicate` | `vdup` / `vbr` | **GAP** | Scalar → vector broadcast |
| `Cast` / `Truncate` | `vcvt*` + UNPK/PK dist | In spec (`pto.vcvt`) | Already covered |
| `DataCopy` (aligned) | `vlds`/`vsts` + DIST modes | In spec | All DIST modes documented |
| `DataCopyGather` | `vgather2` | In spec (`pto.vgather2`) | |
| `DataCopyScatter` | `vscatter` | In spec (`pto.vscatterb`) | |
| `Transpose` | `vtranspose` + `scatter_vnchwconv_*` | **GAP** | Explicit ISA: `VTRANSPOSE`, `VNCHWCONV` |
| `BlockReduceSum/Max/Min` | `vcgadd`/`vcgmax`/`vcgmin` | In spec (`pto.vreduce_group`) | |
| `WholeReduceSum/Max/Min` | `vcadd`/`vcmax`/`vcmin` | In spec (`pto.vcadd`/`vcmax`/`vcmin`) | |
| `PairReduceSum` | `vcpadd` | In spec (`pto.vreduce_group pair_add`) | |
| `Interleave`/`DeInterleave` | `vintlv`/`vdintlv` | **GAP** | In-register rearrangement |
| `And`/`Or`/`Xor` | `vand`/`vor`/`vxor` | **GAP** | Bitwise ops |
| `ShiftRight`/`ShiftLeft` | `vshr`/`vshl` | **GAP** | |
| `Muls`/`Adds` | `vmuls`/`vadds` (scalar-vector) | **GAP** | Scalar broadcast + op in one |
| `CreateMask`/`UpdateMask`/`MoveMask` | `pset`/`plt`/`pmov` | **GAP** | Predicate construction |
| `MaskPack`/`MaskUnPack` | `ppack`/`punpack` | **GAP** | Predicate compress/expand |
| `PipeBarrier` | `pipe_barrier` | In spec (sync) | |
| `DataCopy` + `BRC_B32/B8` | `vld` + BRC dist | In spec (`pto.vlds`) | |
| `DataCopy` + `UNPK/PK` | `vld`/`vst` + UNPK/PK dist | In spec | |
| `GatherMask` | `vgather2` on mask data | **GAP** | Used in sort/dequant for index compaction |
| `Histogram` | `DHISTv2` | In spec (`pto.vhistogram`) | |
| `copy_ubuf_to_ubuf` | `MOV_UB_TO_UB` | In spec (`pto.vmove_ub`) | |

### Highlevel API → Composition Patterns

| Highlevel API | Underlying Ops | VPTO Status | Notes |
|--------------|---------------|-------------|-------|
| **GELU** | `Abs` → `Muls` → `Exp` → `Adds` → `Div` → `Adds` → `Mul` | **GAP** (needs arith+exp+div) | tanh-style approx |
| **FastGelu** | `Muls` → `Abs` → `Mins` → `MulAddDst` → `Mul` | **GAP** | Piecewise polynomial |
| **Softmax** | `WholeReduceMax` → `Sub` → `Exp` → `WholeReduceSum` → `Div` | **GAP** (needs arith) | Available at tile level in FA |
| **LayerNorm** | `Add` (fold) → `WholeReduceSum` → `Muls` (mean) → `Select` (bcast) → `Sub` → `Mul` → `WholeReduceSum` (var) → `Rsqrt` → `Mul` → `Add` | **GAP** | Complex multi-op |
| **TopK** | `vbitsort` → `vmrgsort4` + mask-counter mode | Partially in spec (sort ops) | Missing `PSET`/`PMOV` |
| **Radix Sort** | `ShiftRight` → `Histogram` → prefix sum → `GatherMask` → `ClearSpr<AR>` | Partially in spec | Missing shift/gather-mask |
| **Quant** (int8) | `Muls` → `Cast` → `Pack` (+ `DIST_PACK_B16` store) | Partially in spec (`vcvt`) | Missing scalar-vector `Muls` |
| **Dequant** (int32→fp) | `Cast` → `GatherMask` → `Mul` | Partially in spec | Missing arith |
| **Confusion Transpose** | `Arange` → `Muls`/`Div`/`Add` (index gen) → `DataCopyGather` → `DataCopyUnAlign` | Partially in spec (gather) | Missing arith for index gen |
| **TransData 5HD** | `Duplicate` (pad) → `DataCopy` (block) → `TransDataTo5HD` | **GAP** | Dedicated intrinsic |

---

## 12. Final P0 / P1 / P2 Use Case Tally

> **v1.3 update:** Per Lok's feedback, `vadd/vsub/vmul/vmax/vmin` and `vexp/vln`
> are straightforward and downgraded from P0 to "self-explanatory — no use case
> needed." Use case drafts for compare+select, transpose, predicate ops, and the
> 8 P0 examples are in `vpto-use-cases-draft.md`.

### What's already covered (HAS / DEFER / DRAFTED)

| Category | Count | Examples |
|----------|-------|---------|
| Sync (flag/intra-block) | 3 | TSync, TSync_Custom, FA kernel |
| Thread/Loop (deferred) | 4 | VF/PB/VLOOP — compiler handles |
| Loads (various DIST) | 4 | NORM, UNPK, DINTLV, gather |
| Stores | 2 | NORM, predicated |
| Post-update patterns | 1 | TRowReduce, TCvt etc. |
| UB-to-UB | 1 | TSort32, TMrgSort |
| Reductions | 4 | vcadd, vcmax, vcmin, vreduce_group |
| Conversion | 3 | f16↔f32, bf16↔f32, f32→f32 round |
| Sort | 2 | vbitsort, vmrgsort4 |
| FA composition | 2 | Softmax (tile), C↔V sync pipeline |
| **Newly drafted (v1.3)** | **15** | See `vpto-use-cases-draft.md` |
| **Total HAS/DEFER/DRAFTED** | **41** | |

### Newly drafted use cases (v1.3) — pending review

| # | Use Case | Ops Used | Doc Section |
|---|----------|----------|-------------|
| 1 | ReLU (cmp+sel) | `vcmps_lt`, `vsel`, `vdup`, `pset` | §1.1 |
| 2 | Clamp (range limit) | `vcmps_lt/gt`, `vsel`, `vdup` | §1.2 |
| 3 | Rsqrt (zero-guard) | `vcmps_eq`, `vsqrt`, `vdiv`, `vsel` | §1.3 |
| 4 | Tile compare (TCmp) | `plt`, `vlds`, `vcmp_*`, `psts PK` | §1.4 |
| 5 | Tile select (TSel) | `plds US`, `pintlv`, `punpack`, `vsel` | §1.5 |
| 6 | Triangular mask (TTri) | `vci`, `vcmps_lt`, `vsel`, `vbr` | §1.6 |
| 7 | NCHW↔NHWC transpose | `scatter_vnchwconv_bN`, `set_va_reg_sb` | §2.1 |
| 8 | In-register transpose | `vtranspose` | §2.2 |
| 9 | Broadcast load | `vbr`, `vdup`, `vlds BLK`, `E2B_B16/B32` | §4 |
| 10 | Narrowing store | `vsts PK_B16` | §5 |
| 11 | Argmax/argmin | `vcmax` (val+idx), `vcmps`, `vsel` | §6 |
| 12 | Squeeze/GatherMask | `GatherMask`, `ClearSpr AR` | §7 |
| 13 | Quantize (f16→s8) | `vmuls`, `vcvt`, `vsts PK_B8` | §8 |
| 14 | Dequantize (s8→f16) | `vlds UNPK_B8`, `vcvt`, `vmuls`, `vadds` | §9 |
| 15 | Predicated load/store | `plt POST_UPDATE`, `vlds`, `vsts` | §11 |

### What's still missing (after v1.3 draft)

#### Self-explanatory — spec GAP but no use case needed

| # | Category | Items | Notes |
|---|----------|-------|-------|
| 1 | Basic vector arithmetic | `vadd`, `vsub`, `vmul`, `vmax`, `vmin` (5) | Directly understandable |
| 2 | Transcendental | `vexp`, `vln` (2) | Directly understandable |
| 3 | Bitwise (for convert merge) | `vor` (1) | Used in TCvt narrowing |
| 4 | Scalar-vector ops | `vaxpy` (1) | Standard FMA |
| — | **Subtotal** | **9 ops** | Still need spec entries, just no use case doc |

#### P0 — Remaining (4 items, down from 23)

| # | Category | Missing Items |
|---|----------|--------------|
| 1 | Unaligned load stream example | Draft exists (§10) but needs ST |
| 2 | Predicate psts/plds/pintlv/punpack | Draft exists (§3.3-3.4) but needs spec entry |
| 3 | Confusion transpose (gather-based) | Draft exists (§2.3) but needs ST |
| 4 | `pset`/`plt` spec entries | Used everywhere but not in VPTO spec yet |

#### P1 — Should Have (19 items, unchanged)

| # | Category | Missing Items |
|---|----------|--------------|
| 1 | More arithmetic | `vdiv` (1 op) |
| 2 | More bitwise | `vand`, `vxor`, `vshl`, `vshr` (4 ops) |
| 3 | Unary math | `vsqrt`, `vrsqrt`, `vrecip`, `vabs`, `vneg` (5 ops) |
| 4 | Data rearrangement | `vmov`, `vintlv`, `vslide`, `vnchwconv` (4 ops) |
| 5 | Fused ops | `vaddrelu`, `vmulscvt` (2 ops) |
| 6 | Predicate logic | `pmov`, `psel`, `ppack`/`punpack` (3 ops) |

#### P2 — Nice to Have (9 items, unchanged)

| # | Category | Missing Items |
|---|----------|--------------|
| 1 | Predicate | `pdintlv` (1 op) |
| 2 | Channel ops | SPLT4CHN, SPLT2CHN loads, MRG channel stores (3 modes) |
| 3 | FP4/FP8 | `vcvtff2` for e2m1/e1m2 (1 op) |
| 4 | Histogram | DHISTv2/CHISTv2 examples (2 examples) |
| 5 | Misc | Cumulative histogram, image channel split (2 examples) |

### Grand Total (updated v1.3)

| Priority | Covered | Self-Explanatory | Drafted | Still Missing | Total |
|----------|---------|-----------------|---------|---------------|-------|
| **P0** | 14 | 9 ops | 15 examples | 4 items | **42** |
| **P1** | 8 | 0 | 0 | 19 ops | **27** |
| **P2** | 4 | 0 | 0 | 9 items | **13** |
| **Total** | **26** | **9** | **15** | **32** | **82** |

### Recommended Next Steps

1. **Review `vpto-use-cases-draft.md`** — 15 drafted use cases ready for Lok's review
2. **Add 9 self-explanatory ops to VPTO spec** — `vadd/vsub/vmul/vmax/vmin/vor/vexp/vln/vaxpy` (no use case doc needed)
3. **Add 4 remaining P0 spec entries** — `pset/plt/vtranspose` + predicate store/load
4. **Run ST coverage** on drafted examples using existing `tests/npu/a5/src/st/testcase/`

---

*Document Version: 1.3*
*Updated: 2026-03-23*
