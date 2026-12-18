# VPTO Instruction Use Cases — Tile Op ISA Decomposition Patterns

> How high-level PTO tile operations (`pto.t*`) decompose into VPTO ISA instructions.
> Each use case documents the ISA "trick" that makes the tile op efficient on A5.
>
> Source: `PTOToA5VMLowering.cpp` (PTOAS), `a5_intrinsic_ir.md`, tile op test samples.
>
> Updated: 2026-03-23

---

## Table of Contents

- [UC1: tcvt — Type Conversion via Load/Store Distribution Modes](#uc1-tcvt--type-conversion-via-loadstore-distribution-modes)
- [UC2: trowsum — Row Reduction via Cross-Lane Reduce + Scalar Store](#uc2-trowsum--row-reduction-via-cross-lane-reduce--scalar-store)
- [UC3: trowmax / trowmin — Row Extremum with vcmax/vcmin](#uc3-trowmax--trowmin--row-extremum-with-vcmaxvcmin)
- [UC4: tcolsum / tcolmax / tcolmin — Column Reduction via Row-Loop Accumulation](#uc4-tcolsum--tcolmax--tcolmin--column-reduction-via-row-loop-accumulation)
- [UC5: trowexpand — Scalar Broadcast via vdup](#uc5-trowexpand--scalar-broadcast-via-vdup)
- [UC6: trowexpandmul / trowexpanddiv / trowexpandsub — Fused Broadcast-Compute](#uc6-trowexpandmul--trowexpanddiv--trowexpandsub--fused-broadcast-compute)
- [UC7: tgather — Element-Level Indexed Load via VGATHER2](#uc7-tgather--element-level-indexed-load-via-vgather2)
- [UC8: tgatherb — Block-Level Gather via VGATHERB](#uc8-tgatherb--block-level-gather-via-vgatherb)
- [UC9: tscatter — Element-Level Indexed Store via VSCATTER](#uc9-tscatter--element-level-indexed-store-via-vscatter)
- [UC10: Load/Store Distribution Mode Tricks — Quick Reference](#uc10-loadstore-distribution-mode-tricks--quick-reference)
- [Compile & Verification Plan](#compile--verification-plan)

---

## UC1: tcvt — Type Conversion via Load/Store Distribution Modes

**Tile op:** `pto.tcvt(src, dst, rmode)`

**Why it matters:** Type conversion on A5 is not a simple element-wise `vcvt`. The hardware has no direct "load f16, store f32" path — instead, the programmer must exploit **load-side UNPACK** and **store-side PART_EVEN/ODD + VOR merge** to change element widths during the load/store step.

### Pattern A: Widening — f16 → f32 (or bf16 → f32)

The key trick is **VLD with `UNPK_B16`**: the load path zero-extends each 16-bit element to 32-bit in hardware, avoiding explicit unpack instructions.

```
// ISA decomposition (per vector chunk):
vlds  v_src, UB[offset], UNPK_B16      // load 16-bit, widen to 32-bit in-flight
vcvt  v_dst, v_src, PART_EVEN          // convert widened data → f32
vsts  v_dst, UB[dst_offset], NORM      // store 32-bit result
```

**Math:**
```
∀ chunk c ∈ [0, total_elements / vec_width):
  offset = c × vec_width
  v_wide = zero_extend_16to32(UB_src[offset .. offset+vec_width/2])   // UNPK_B16
  v_f32  = float_convert(v_wide, f16→f32)                             // vcvt PART_EVEN
  UB_dst[offset .. offset+vec_width] = v_f32
```

**ISA trick:** `UNPK_B16` on the load path does the widening for free — no extra ALU cycle.

### Pattern B: Narrowing — f32 → bf16 (or f32 → f16)

The key trick is **split-lane conversion**: load two separate f32 vectors (lower half and upper half of a tile row), convert each to bf16 using `PART_EVEN` and `PART_ODD`, then **VOR** to merge. This is needed because `vcvt` produces a half-width result that occupies only even or odd lanes.

```
// ISA decomposition (per vector chunk):
vlds  v_lo, UB[offset], NORM           // load lower f32 chunk
vlds  v_hi, UB[offset + vec_width], NORM  // load upper f32 chunk
vcvt  v_odd,  v_hi, rmode, RS_ENABLE, PART_ODD    // upper → odd bf16 lanes
vcvt  v_even, v_lo, rmode, RS_ENABLE, PART_EVEN   // lower → even bf16 lanes
vor   v_merged, v_even, v_odd          // merge even+odd into one bf16 vector
vsts  v_merged, UB[dst_offset], NORM   // store packed bf16
```

**Math:**
```
∀ chunk c:
  v_lo = UB_src[c × 2W .. c × 2W + W]          // W = f32 vector width
  v_hi = UB_src[c × 2W + W .. c × 2W + 2W]
  v_even[0,2,4,...] = bf16(v_lo[0,1,2,...])      // PART_EVEN
  v_odd[1,3,5,...]  = bf16(v_hi[0,1,2,...])      // PART_ODD
  v_merged = v_even | v_odd                      // VOR merge
  UB_dst[c × W .. c × W + W] = v_merged
```

**ISA trick:** `PART_EVEN/ODD` with `RS_ENABLE` + `VOR` merges two half-width results into a single packed vector. This avoids needing a dedicated pack instruction.

### Pattern C: Same-width rounding — f32 → f32

Uses `vtrc` (truncate/round) — no width change, no load/store tricks needed.

```
vlds  v_src, UB[offset], NORM
vtrc  v_dst, v_src, ROUND_MODE
vsts  v_dst, UB[dst_offset], NORM, pred_all
```

### Example: Continuous f16 Storage After vcvtff

Lok's use case: "vcvtff produces 4B (f32 result), use store unpack to write 2B (f16) continuously."

This maps to Pattern B (narrowing). After `vcvtff` produces f32 in VRF, the narrowing store pattern (`PART_EVEN/ODD + VOR`) packs f16 results into half the UB space. The `VST PK_B16` mode is the store-side dual of load `UNPK_B16`:

```
// Alternative: if hardware supports VST PK_B16 directly
vcvtff v_f32, v_f16_src, ROUND         // f16→f32 compute in VRF (4B per element)
vsts   v_f32, UB[offset], PK_B16       // store-side pack: write as 2B/element
```

**Verification note:** Whether `PK_B16` is available as a store mode on A5 needs confirmation against the actual hardware spec. The PTOAS lowering currently uses the `PART_EVEN/ODD + VOR` pattern instead.

---

## UC2: trowsum — Row Reduction via Cross-Lane Reduce + Scalar Store

**Tile op:** `pto.trowsum(src, dst, tmp)` — reduce each row of a tile to a single scalar sum.

**ISA decomposition:**

```
∀ row r ∈ [0, valid_rows):
  acc = vbr(0.0)                                    // broadcast 0 → full vector
  ∀ chunk c ∈ [0, ⌈valid_cols / vec_width⌉):
    remaining = valid_cols - c × vec_width
    pred = pset(remaining)                           // mask tail elements
    v_src = vlds(UB[r × row_stride + c × vec_width], NORM)
    v_partial = vcadd(v_src, pred, MODE_ZEROING)     // cross-lane sum within vector
    acc = vadd(acc, v_partial)                        // accumulate across chunks
  vsts(acc, UB_dst[r × dst_stride], NORM, pred_lane0) // store only lane 0
```

**ISA tricks:**
1. **`vcadd` with `MODE_ZEROING`** — per-DataBlock cross-lane reduction. Inactive lanes (beyond valid columns) produce zero, not garbage.
2. **`vadd` accumulation** — since `vcadd` produces a per-DataBlock result (sum in element 0 of each 32B DataBlock), `vadd` combines partial sums across column chunks.
3. **Single-lane predicated store** — `pred_lane0` (only bit 0 set) writes one scalar per row to the 32×1 destination tile.

**Output width remark:** For `u16`/`s16` inputs, `vcadd` widens the result to `u32`/`s32` (stored in the low lane). For `u32`/`s32`/`f16`/`f32` inputs, the output type matches the input.

**Note:** `tmp` tile is required by the PTO tablegen definition but is **unused** in the A5VM lowering path.

---

## UC3: trowmax / trowmin — Row Extremum with vcmax/vcmin

**Tile op:** `pto.trowmax(src, dst, tmp)` / `pto.trowmin(src, dst, tmp)`

Identical structure to `trowsum` except:

| Component | trowsum | trowmax | trowmin |
|-----------|---------|---------|---------|
| Init value | `0.0` | `-∞` | `+∞` |
| Cross-lane reduce | `vcadd` | `vcmax` | `vcmin` |
| Chunk accumulate | `vadd` | `vmax` | `vmin` |

**ISA trick:** Same as UC2 — the init value (`-∞` or `+∞`) ensures any real data wins the comparison on the first chunk. `MODE_ZEROING` on the reduce op prevents uninitialized lanes from corrupting the result.

---

## UC4: tcolsum / tcolmax / tcolmin — Column Reduction via Row-Loop Accumulation

**Tile op:** `pto.tcolsum(src, dst, tmp)` — reduce each column to a single scalar.

### Non-binary path (simple column reduce)

```
∀ chunk c ∈ [0, ⌈valid_cols / vec_width⌉):
  acc = vlds(UB_src[0 × row_stride + c × vec_width], NORM)   // first row as init
  ∀ row r ∈ [1, valid_rows):
    v_row = vlds(UB_src[r × row_stride + c × vec_width], NORM)
    acc = vadd(acc, v_row)                                     // or vmax/vmin
  vsts(acc, UB_dst[c × vec_width], NORM, pred_all)
```

**ISA trick:** Column reduction is a **scalar loop over rows** with **vector-wide `vadd/vmax/vmin`**. Each loop iteration processes one full vector's worth of columns simultaneously — the vector parallelism is along the column axis.

### Binary path (tcolsum with bias/accumulation)

When `isBinary=true`, uses `tmp` as scratch for pairwise tree reduction:

```
// Phase 1: pairwise add adjacent rows → tmp
∀ pair (r, r+1):
  v0 = vlds(UB_src[r × stride])
  v1 = vlds(UB_src[(r+1) × stride])
  v_sum = vadd(v0, v1)
  vsts(v_sum, UB_tmp[pair × stride])

// Phase 2: tree-fold in tmp until one row remains
// Phase 3: final vadd with bias → dst
```

**ISA trick:** Tree reduction with explicit `tmp` buffering — needed when accumulating into an existing bias vector (the `dst` already contains data that must be added to the column sum).

---

## UC5: trowexpand — Scalar Broadcast via vdup

**Tile op:** `pto.trowexpand(src, dst)` — broadcast a 32×1 column to fill a 32×32 tile.

```
∀ row r:
  v_src = vlds(UB_src[r × stride], NORM)           // load one vector (only lane 0 matters)
  v_brc = vdup(v_src, POS_LOWEST, MODE_ZEROING)    // broadcast lane 0 → all lanes
  ∀ chunk c:
    vsts(v_brc, UB_dst[r × stride + c × vec_width], NORM, pred_all)
```

**ISA trick:** `vdup` with `POS_LOWEST` replicates element 0 across the entire vector register. `MODE_ZEROING` clears any lanes beyond the broadcast source. One load + one `vdup` serves all column chunks per row.

---

## UC6: trowexpandmul / trowexpanddiv / trowexpandsub — Fused Broadcast-Compute

**Tile ops:** `pto.trowexpandmul(base, expand, dst)` etc.

Two sub-patterns depending on the `expand` operand shape:

### Pattern A: Row-shaped expand (valid_cols = 32/elem_bytes)

```
∀ row r, chunk c:
  v_base = vlds(UB_base[r × stride + c × vec_width], NORM)
  v_expand = vlds(UB_expand[r × stride], BLK)       // BLK = block broadcast
  v_result = vmul(v_base, v_expand)                  // or vdiv, vsub
  vsts(v_result, UB_dst[...], NORM, pred_all)
```

**ISA trick:** `VLD BLK` mode broadcasts a block of scalars across the vector — hardware does the replication during load, no explicit `vdup` needed. More efficient than separate load + broadcast.

### Pattern B: Column-shaped expand (32×1)

```
∀ row r:
  vldas(align_buf, UB_expand[r × stride])           // set up unaligned load
  v_scalar = vldus(align_buf, UB_expand[r × stride]) // unaligned scalar load
  v_brc = vdup(v_scalar, POS_LOWEST, MODE_ZEROING)  // broadcast
  ∀ chunk c:
    v_base = vlds(UB_base[...], NORM)
    v_result = vmul(v_base, v_brc)
    vsts(v_result, UB_dst[...], NORM, pred_all)
```

**ISA trick:** Unaligned load (`vldas`/`vldus`) + `vdup` for column-shaped expand. The `vldas`/`vldus` pair handles arbitrary byte alignment of the scalar source.

---

## UC7: tgather — Element-Level Indexed Load via VGATHER2

**Tile op:** `pto.tgather(src, dst, indices=idx_tile)`

```
∀ row r, chunk c:
  v_idx = vlds(UB_idx[r × stride + c × vec_width], NORM)   // load index vector
  v_data = vgather2(UB_src, v_idx)                           // indexed gather
  pred = pset(active_lanes)
  vsts(v_data, UB_dst[...], NORM, pred)                      // masked store
```

**Math:**
```
∀i ∈ [0, active_lanes): dst[i] = UB_src[indices[i] × sizeof(T)]
```

**ISA trick:** `VGATHER2` performs per-element indexed access from UB in a single instruction. ~28 cycles latency (vs ~9 for `VLD`), but avoids the software loop that would be needed to emulate it.

**Mask gather variant:** When `maskPattern=P1111` (no indices), falls back to simple `vlds` + predicated `vsts` — essentially a masked copy.

---

## UC8: tgatherb — Block-Level Gather via VGATHERB

**Tile op:** `pto.tgatherb(src, dst, offsets)`

```
∀ row r, chunk c:
  v_offsets = vlds(UB_offsets[...], NORM)
  v_block_idx = v_offsets / (32 / elem_bytes)        // convert byte offsets → block indices
  v_data = vgatherb(UB_src, v_block_idx)              // block-level gather
  vsts(v_data, UB_dst[...], NORM, pred_all)
```

**ISA trick:** `VGATHERB` gathers at **DataBlock granularity** (32B blocks), not individual elements. Offset vector contains block indices, not byte addresses. Used when the access pattern has block-aligned regularity.

**Key distinction from UC7:** `VGATHERB` ≠ `VGATHER2`. Different ISA instructions with different addressing models (block vs element). See vpto-spec-changelog C1.

---

## UC9: tscatter — Element-Level Indexed Store via VSCATTER

**Tile op:** `pto.tscatter(src, dst, indices)`

```
∀ row r, chunk c:
  v_data = vlds(UB_src[r × stride + c × vec_width], NORM)
  v_idx  = vlds(UB_idx[r × stride + c × vec_width], NORM)
  pred = pset(active_lanes)
  vscatter(UB_dst, v_idx, v_data, pred)               // indexed scatter
```

**Math:**
```
∀i ∈ [0, active_lanes): UB_dst[indices[i] × sizeof(T)] = src[i]
```

**ISA trick:** `VSCATTER` is the store-side dual of `VGATHER2` — per-element indexed write. Lane mask prevents out-of-bounds writes for tail columns.

---

## UC10: Load/Store Distribution Mode Tricks — Quick Reference

These modes are the core ISA "tricks" that tile ops exploit. Each mode changes how data flows between UB and VRF during a single `VLD`/`VST` instruction.

### Load Modes

| Mode | What it does | Used by |
|------|-------------|---------|
| `NORM` | Contiguous load, natural element size | All ops (default) |
| `UNPK_B16` | Load 16-bit, zero-extend to 32-bit in VRF | `tcvt` f16→f32, bf16→f32 |
| `UNPK_B8` | Load 8-bit, zero-extend to 16-bit in VRF | `tcvt` i8→i16 |
| `BLK` | Broadcast a block of scalars across vector | `trowexpandmul/div/sub` (row expand) |
| `BRC_B16/B32` | Broadcast single element to all lanes | Scalar broadcast loads |
| `US_B16` | Upsample: duplicate each element to 2 lanes | Upsample patterns |
| `DS_B16` | Downsample: skip every other element | Downsample patterns |
| `DINTLV_B32` | Deinterleave into 2 dst regs (even/odd split) | `tcvt` narrowing (f32→f16) |

### Store Modes

| Mode | What it does | Used by |
|------|-------------|---------|
| `NORM` | Contiguous store, natural element size | All ops (default) |
| `PK_B16` | Pack 32-bit VRF → 16-bit UB (narrowing store) | `tcvt` f32→f16 (if supported) |
| `PK_B8` | Pack 16-bit VRF → 8-bit UB | `tcvt` i16→i8 |
| `INTLV_B32` | Interleave 2 src regs into one contiguous store | Dual-source interleave store |
| `MRG_B16/B32` | Merge store (partial update) | Selective tile update |

### Key Design Principle

> **Width changes live in the load/store path, not in the ALU.**
> 
> A5 VecCore ALU operates on fixed 256B vectors. When element types change width
> (e.g., f16↔f32), the load/store distribution mode handles the widening/narrowing
> as data moves between UB (byte-addressed) and VRF (element-addressed).
> This is why `tcvt` decomposes into load+convert+store rather than a standalone
> convert instruction.

---

## Compile & Verification Plan

### Phase 1: VPTO Spec Validation (Documentation)

| # | Task | Method | Status |
|---|------|--------|--------|
| 1.1 | Verify each use case ISA sequence against `a5_intrinsic_ir.md` | Manual cross-reference | TODO |
| 1.2 | Confirm `PK_B16` store mode availability on A5 | Check hardware spec / CCE headers | TODO |
| 1.3 | Verify `vcadd` output widening rules match spec | Compare `vpto-spec-draft.md` C4 remark with hardware | TODO |
| 1.4 | Confirm `VGATHERB` block size assumptions (32B) | Check `a5_intrinsic_ir.md` §5.4 | TODO |
| 1.5 | Review DINTLV dual-dest encoding in vpto-spec | Cross-check with `vpto-spec-draft.md` pto.vlds_dual | TODO |

### Phase 2: PTOAS Lowering Compile Tests

Each tile op should compile through the full PTOAS pipeline:
`PTO IR → A5VM IR → EmitC → CCE kernel`

| # | Test | Input | Expected Output | Status |
|---|------|-------|-----------------|--------|
| 2.1 | `tcvt` f16→f32 | 32×32 f16 tile | 32×32 f32 tile with `UNPK_B16` in IR | TODO |
| 2.2 | `tcvt` f32→bf16 | 32×32 f32 tile | 32×16 bf16 tile with `PART_EVEN/ODD + VOR` | TODO |
| 2.3 | `trowsum` f32 | 32×32 f32 tile | 32×1 f32 tile with `vcadd + vadd` | TODO |
| 2.4 | `trowmax` f16 | 32×32 f16 tile | 32×1 f16 tile with `vcmax + vmax` | TODO |
| 2.5 | `tcolsum` f32 | 32×32 f32 tile | 1×32 f32 tile with row-loop `vadd` | TODO |
| 2.6 | `tcolsum` f32 binary | 32×32 + bias | 1×32 f32 tile with tree reduce | TODO |
| 2.7 | `tgather` f32 | 32×32 + indices | Gathered tile with `VGATHER2` | TODO |
| 2.8 | `tgatherb` u32 | 32×32 + block offsets | Gathered tile with `VGATHERB` | TODO |
| 2.9 | `tscatter` f32 | Data + indices + dst | Scattered result with `VSCATTER` | TODO |
| 2.10 | `trowexpand` f32 | 32×1 col | 32×32 broadcast tile with `vdup` | TODO |
| 2.11 | `trowexpandmul` f32 | 32×32 base + 32×1 expand | Element-wise product with `BLK` load | TODO |

### Phase 3: NPU Simulation Verification

Run on A5 NPU simulator (`run_st.py` framework):

| # | Test | Input Data | Golden Reference | Metrics | Status |
|---|------|-----------|-----------------|---------|--------|
| 3.1 | `tcvt` roundtrip | Random f32 → f16 → f32 | Max ULP error ≤ 1 | Correctness, latency | TODO |
| 3.2 | `trowsum` accuracy | Random 32×32 f32 | NumPy `np.sum(axis=1)` | Max abs error < ε | TODO |
| 3.3 | `trowmax` correctness | Random 32×32 f16 | NumPy `np.max(axis=1)` | Exact match | TODO |
| 3.4 | `trowmin` correctness | Random 32×32 f16 | NumPy `np.min(axis=1)` | Exact match | TODO |
| 3.5 | `tcolsum` accuracy | Random 32×32 f32 | NumPy `np.sum(axis=0)` | Max abs error < ε | TODO |
| 3.6 | `tgather` correctness | Known pattern + indices | Manual golden | Exact match | TODO |
| 3.7 | `tscatter` correctness | Known pattern + indices | Manual golden | Exact match | TODO |
| 3.8 | `trowexpandmul` | Broadcast * matrix | NumPy broadcasting | Max abs error < ε | TODO |

### Phase 4: End-to-End Kernel Validation

Compose tile ops into real kernels and validate:

| # | Kernel | Tile Ops Used | Reference |
|---|--------|---------------|-----------|
| 4.1 | Softmax | `trowmax` + `tsub` + `texp` + `trowsum` + `trowexpanddiv` | PyTorch `F.softmax` |
| 4.2 | LayerNorm | `trowsum` + `trowexpandsub` + `tmul` + `trowsum` + `trowexpandmul` | PyTorch `F.layer_norm` |
| 4.3 | MatMul post-process | `tcvt`(f32→f16) + `tcolsum`(bias add) | NumPy reference |
| 4.4 | Attention QK | `tgather` + `tmul` + `trowsum` | Manual golden |
| 4.5 | FlashAttention | Full pipeline from PTOAS `test/samples/FlashAttention/` | PyTorch reference |
| 4.6 | FFN | Full pipeline from PTOAS `test/samples/FFN/` | PyTorch reference |

### Phase 5: Performance Benchmarking

| # | Metric | Method | Target |
|---|--------|--------|--------|
| 5.1 | Per-instruction latency | NPU sim cycle count | Match `a5_vld_latency_report.md` |
| 5.2 | Tile op throughput | End-to-end kernel cycles / elements | Compare with CCE baseline |
| 5.3 | VLD/VST distribution mode overhead | Compare NORM vs UNPK vs BLK | Document mode cost |
| 5.4 | VGATHER2 vs contiguous VLD | Latency ratio | Expect ~3× (28cy vs 9cy) |

### Verification Infrastructure

**Existing tools:**
- `run_st.py` — NPU simulation test harness (in PTOAS `test/` and npu_skills `verification/`)
- `run_all_a5_tests.sh` — batch verification script
- CPU sim mode — fast functional correctness check before NPU sim

**Test data generation:**
- Random tensors with known seeds for reproducibility
- Edge cases: all-zeros, all-ones, denormals, NaN, ±∞, max/min type values
- Tile boundary cases: valid_shape < physical_shape (predicate masking correctness)

---

## Appendix: Tile Op → ISA Summary Table

| Tile Op | Main ISA Ops | Key DIST Modes | Latency Notes |
|---------|-------------|----------------|---------------|
| `tcvt` (widen) | VLD `UNPK_B16` + VCVT `PART_EVEN` + VST | UNPK_B16 | VLD=9cy |
| `tcvt` (narrow) | 2× VLD + 2× VCVT `PART_EVEN/ODD` + VOR + VST | NORM | 2 loads + 2 converts |
| `tcvt` (same-width) | VLD + VTRC + VST | NORM | Simplest |
| `trowsum` | VBR + VLD + VCADD + VADD + VST(1-lane) | NORM | VCADD per-DB reduce |
| `trowmax/min` | VBR + VLD + VCMAX/VCMIN + VMAX/VMIN + VST(1-lane) | NORM | Same structure as rowsum |
| `tcolsum/max/min` | VLD + VADD/VMAX/VMIN (row loop) + VST | NORM | O(rows) vector ops |
| `trowexpand` | VLD + VDUP + VST | NORM | 1 load per row |
| `trowexpandmul` | VLD `BLK` + VLD + VMUL + VST | BLK | HW broadcast |
| `tgather` | VLD (idx) + VGATHER2 + VST | NORM | ~28cy gather |
| `tgatherb` | VLD (offsets) + VGATHERB + VST | NORM | Block-level |
| `tscatter` | VLD (data) + VLD (idx) + VSCATTER | NORM | Indexed write |

---

*Document Version: 1.0*
*Updated: 2026-03-23*
