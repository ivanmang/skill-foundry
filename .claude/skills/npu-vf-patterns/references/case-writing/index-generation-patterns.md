# Index Generation Patterns on A5

Creating index vectors for gather/scatter, address computation, and data layout
transformation. The core instruction is `vci` (Vector Create Index), combined with
scalar-vector arithmetic (`vadds`/`vmuls`) to build complex indexing patterns.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)

---

## 1. VCI — Vector Create Index

Fills a vector register with consecutive integers starting from a given value, in
ascending or descending order.

### Signature

```cpp
template <class T = IncOrderType>
void vci(vector_s8 &dst,  int8_t  start, T order = INC_ORDER);
void vci(vector_s16 &dst, int16_t start, T order = INC_ORDER);
void vci(vector_s32 &dst, int32_t start, T order = INC_ORDER);

// Float variants (when supported):
void vci(vector_f16 &dst, half start,  T order = INC_ORDER);
void vci(vector_f32 &dst, float start, T order = INC_ORDER);
```

**Order**: `INC_ORDER` (ascending) or `DEC_ORDER` (descending).

**Output**:
- `INC_ORDER`: `dst[i] = start + i`  (for B32: `start, start+1, ..., start+63`)
- `DEC_ORDER`: `dst[i] = start - i`  (for B32: `start, start-1, ..., start-63`)

| Property | Value |
|----------|-------|
| Sub-unit | MOV |
| Throughput | 1 cycle |
| Latency | ~5 cycles |
| Dual-issue | Yes (MOV round-robins EXQ0 ⇄ EXQ1) |

### Element Counts per Type

| Type | Elements / VL | Range per vci call |
|------|:------------:|:------------------:|
| B8 (int8) | 256 | `start` to `start+255` (wraps at ±128) |
| B16 (int16) | 128 | `start` to `start+127` |
| B32 (int32) | 64 | `start` to `start+63` |

---

## 2. Building Complex Index Patterns

`vci` alone produces linear sequences. Combine with scalar-vector arithmetic to build
strided, periodic, or composite index patterns.

### 2a. Strided Index: `vci + vmuls`

```cpp
// Indices: 0, P, 2P, 3P, ..., 15P (stride = P)
vector_u16 vbase;
vci((vector_s16 &)vbase, 0, INC_ORDER);          // [0, 1, 2, ..., 127]
vmuls(vbase, vbase, P, preg_blk, MODE_ZEROING);  // [0, P, 2P, ..., 15P, 0, 0, ...]
// Apply PAT_VL16 mask to zero out positions beyond 15
```

→ Real usage: `TMov.hpp` — base index for ND→ZZ transformation: `base[q] = q·P`.

### 2b. Offset Sequence: `vci` with Non-Zero Start

```cpp
// For row-block rb: offsets start at rb * 16 * P
vci((vector_s16 &)voff, (int16_t)(rb * 16 * P), INC_ORDER);
// voff = [rb*16*P, rb*16*P+1, rb*16*P+2, ...]
```

→ Real usage: `TMov.hpp` — per-row-block offset table for ZZ gather.

### 2c. Byte-Lane Extraction: `vci + vmuls` for vselr

When converting B32 → B8, each useful byte is at position `4*i`. Build the
extraction index:

```cpp
vector_u8 v_idx;
vci((vector_s8 &)v_idx, (int8_t)0, INC_ORDER);        // [0, 1, 2, ..., 255]
vmuls((vector_s16 &)v_idx, (vector_s16 &)v_idx, (int16_t)4, preg_idx);
// v_idx = [0, 4, 8, 12, ..., 252, ...]
// Use with vselr to pack every 4th byte
```

→ Real usage: `TCvt.hpp` — byte packing after `vcvt PART_P0` for 32→8 bit conversion.

### 2d. Composite Patterns: Two-Component Index Decomposition

The most powerful technique: decompose a complex index formula into **base** + **offset**
components, compute each with `vci + vmuls`, then combine with `vadd`.

The ND→ZZ transformation in `TMov.hpp` is the canonical example.

---

## 3. Case Study: ND→ZZ Index Construction (TMov.hpp)

### The Problem

Transform an ND-layout matrix (row-major) into ZZ layout (16×16 blocks in Z-fractal
order) for the Cube unit. Each output position $j$ in ZZ order maps to source index:

$$
\text{idx}[j] = \underbrace{q \cdot P}_{\text{base}} + \underbrace{16 \cdot r_b \cdot P + p}_{\text{offset}}
$$

where $q$ = intra-block row (0..15), $P$ = column-pair count, $r_b$ = row-block index,
$p$ = pair index within the row-block.

### Key Insight: Base Is Block-Periodic, Offset Is Block-Uniform

- **Base** `q·P` only depends on the 16 intra-block rows → **one block** (32B for B16),
  **replicated** to all 8 blocks in a VL using `BLK` load dist
- **Offset** `16·r_b·P + p` is constant across a block's 16 rows → **one value per block**,
  **broadcast** using `E2B_B16` load dist

### Implementation (from TMov.hpp GenerateB8IndicesZZToUB)

**Step 1: Build base vector** — `vci + vmuls`, store to UB

```cpp
const uint16_t P = groupedCols / 2;
vector_u16 vb16_base;
MaskReg preg_blk = pset_b16(PAT_VL16);  // first 16 elements only

vci((vector_s16 &)vb16_base, 0, INC_ORDER);        // [0, 1, 2, ..., 127]
vmuls(vb16_base, vb16_base, P, preg_blk, MODE_ZEROING);  // [0, P, 2P, ..., 15P, 0, ...]
vsts(vb16_base, basePtr, 0, NORM_B16, preg_blk);   // store 1 block to UB
```

**Step 2: Build offset table** — `vci` per row-block, streamed to UB via `vstus`

```cpp
vector_align ureg_align;
for (uint16_t rb = 0; rb < rowBlockCount; ++rb) {
    vci((vector_s16 &)vb16_off, (int16_t)(rb * 16 * P), INC_ORDER);
    // vb16_off = [rb*16*P, rb*16*P+1, rb*16*P+2, ...]
    // vstus streams P elements (one per column pair) into the offset buffer
    vstus(ureg_align, (uint32_t)P, vb16_off, offWr, POST_UPDATE);
}
vstus(ureg_align, (uint32_t)blkElem, vb16_off, offWr, POST_UPDATE);
vstas(ureg_align, offWr, 0, POST_UPDATE);  // flush alignment register
mem_bar(VST_VLD);
```

**Step 3: Hot loop** — load base (BLK) + offset (E2B_B16), vadd, gather

```cpp
vlds(vb16_base_blk, basePtr, 0, BLK);  // replicate 1 block → 8 blocks in VL
MaskReg preg_full = pset_b16(PAT_ALL);

for (uint16_t i = 0; i < fullIters; ++i) {
    vlds(vb16_blk_off, offRd, blksPerVL, E2B_B16, POST_UPDATE);
    // Each of 8 offsets broadcast to its 16-element block
    vadd(vb16_idx, vb16_blk_off, vb16_base_blk, preg_full, MODE_ZEROING);
    // Combined: idx[j] = base[q] + offset[rb,p] — 128 complete gather indices
    vgather2(vb16_gathered, srcPtr_b16, vb16_idx, preg_full);
    vsts(vb16_gathered, dstPtr_b16, vlElem, NORM_B16, preg_full, POST_UPDATE);
}
// Tail handling with CreatePredicate for non-8-aligned block counts
```

### Why This Is Optimal

| Metric | Naive (1 block/gather) | V4a (8 blocks/gather) |
|--------|:---------------------:|:---------------------:|
| Gathers for 64×640 (P=10, 40 blocks) | 40 | 5 |
| Cycles (GSU @ ~10 cyc/gather) | ~400 | ~50 |
| Utilization | 12.5% of VL | 100% of VL |

The GSU processes full-VL gathers at ~10 cycles each. The two-component decomposition
ensures every lane in the 128-element VL carries a useful gather index, achieving the
hardware limit of $\lceil N_{\text{blk}} / 8 \rceil$ gathers.

---

## 4. Other Index Generation Patterns

### 4a. Gather Offset for Strided Access (TGather.hpp)

```cpp
// Generate gather indices for B32 elements at stride S:
// idx = [0, S, 2S, 3S, ...] in B32 units
vector_u32 vb32_idx;
vci((vector_s32 &)vb32_idx, 0, INC_ORDER);     // [0, 1, 2, ..., 63]
vmuls(vb32_idx, vb32_idx, S, preg, MODE_ZEROING);  // [0, S, 2S, ..., 63S]
vgather2(vreg_out, ubBase, vb32_idx, preg);
```

→ Real usage: `TGather.hpp` — arbitrary-stride gather from UB.

### 4b. Tile Index Vector for TCI (Tci.hpp)

The PTO `TCI` tile operation writes ascending/descending index vectors to a tile in UB:

```cpp
// Write row-wise ascending indices to a tile
for (uint16_t row = 0; row < rows; ++row) {
    vci((vector_s32 &)vreg_idx, (int32_t)(row * cols), INC_ORDER);
    vsts(vreg_idx, dstPtr, row * cols, NORM_B32, preg, POST_UPDATE);
}
```

→ Real usage: `Tci.hpp` — creates index tiles for scatter/gather setup.

### 4c. RNG Counter Lanes (TRandom.hpp)

```cpp
// Each lane gets a unique counter for parallel RNG:
vector_u32 vb32_ctr;
vci((vector_s32 &)vb32_ctr, 0, INC_ORDER);  // lane IDs as initial counters
```

### 4d. Concat Offset Vectors (TConcat.hpp)

```cpp
// Build per-segment offset for concatenation of variable-length segments
vector_u16 offsets;
vci((vector_s16 &)offsets, (int16_t)segment_start, INC_ORDER);
vadds(offsets, offsets, (uint16_t)base_offset, preg);
```

---

## 5. Pattern Construction Cheat Sheet

| Desired Pattern | Recipe |
|----------------|--------|
| `[0, 1, 2, ..., N-1]` | `vci(v, 0, INC_ORDER)` |
| `[N-1, N-2, ..., 0]` | `vci(v, N-1, DEC_ORDER)` |
| `[0, S, 2S, ..., (N-1)S]` | `vci(v, 0, INC_ORDER)` then `vmuls(v, v, S, preg)` |
| `[base, base+S, base+2S, ...]` | `vci(v, 0, INC_ORDER)` then `vmuls(v, v, S, preg)` then `vadds(v, v, base, preg)` |
| `[a, a, ..., a]` (broadcast) | `vbr(v, a)` — not vci, use [broadcast-duplicate](broadcast-duplicate-patterns.md) |
| Block-periodic + block-uniform composite | `vci + vmuls` for base, `vci` per block for offset, `vadd` to combine (see ND→ZZ above) |
| Byte lanes `[0, 4, 8, ...]` | `vci(v, 0)` then `vmuls(v, v, 4, preg)` — for vselr byte packing |

### Combining Patterns

Multiple vci-based patterns can be combined via `vadd`/`vor`/`vand` to build composite
indices. The key optimization principle: **decompose the index formula** into components
that align with hardware load distribution modes (`BLK`, `E2B_BX`, `BRC_BX`) to maximize
VL utilization per gather.

---

## 6. Efficiency Considerations

### vci + vmuls vs Manual Loop

Building index vectors with `vci + vmuls` is **always** preferable to element-by-element
scalar construction:

| Approach | Instructions | Cycles |
|----------|:-----------:|:------:|
| `vci + vmuls` | 2 | ~10 |
| Scalar loop (64 elements for B32) | 64+ | 64+ |

### Index Reuse

If the same index pattern is used across multiple iterations (e.g., the BLK-replicated
base in ND→ZZ), **store it to UB once** and load it each iteration. The load is 1 cycle;
recomputing `vci + vmuls` is 2+ cycles.

### vgather2 Throughput

The GSU has a **4-entry timing buffer**. Each full-VL gather takes ~10 cycles and occupies
the GSU pipeline. The maximum gather throughput is 1 gather per ~10 cycles. This makes
index construction overhead negligible compared to gather latency — spend more instructions
to **pack more useful indices per VL** to reduce total gather count.

---

## Related Documents

→ [instruction-families.md](instruction-families.md) — GSU throughput/latency, MOV sub-unit
→ [compare-select-patterns.md](compare-select-patterns.md) — vselr uses vci-based indices
→ [strided-unaligned-access.md](strided-unaligned-access.md) — vstus/vldus for unaligned offset writes
→ [../pto-isa/instructions/tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — Full ND→ZZ math
