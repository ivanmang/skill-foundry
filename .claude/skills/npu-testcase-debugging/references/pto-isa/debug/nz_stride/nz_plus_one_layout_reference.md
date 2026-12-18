# NZ and NZ+1 Data Layout Reference

## Overview

NZ (Narrow-Z) and NZ+1 are memory layout formats used in Ascend NPU flash-attention kernels for storing the softmax output P matrix. They reorganize the ND (Normal Data) S0×S1 matrix into **NZ columns** of 16 elements wide, which matches the hardware C0 alignment width.

## ND Layout (Starting Point)

The softmax output P is an **S0 × S1** matrix. In ND layout:

- Element at row `r`, column `c`: index = `r * S1 + c`
- Example: S0=128, S1=512 → 128×512 = 65536 elements

## NZ Layout

NZ format reorganizes the S0×S1 matrix into **NZ columns** of 16 elements wide. Each NZ column contains all S1 rows for its group of 16 S0-dimension entries.

### Conversion (Python reference from `gen_data.py:40-46`)

```python
nz_data = nd.reshape(M, N//16, 16).transpose(1, 0, 2).reshape(N//16, M * 16)
```

### Structure

| Dimension | Meaning | Example (S0=128, S1=512) |
|-----------|---------|---------------------------|
| `S0/16` | Number of NZ columns | 8 |
| `S1` | Rows per NZ column | 512 |
| `16` | Elements per row (fixed, = C0 width) | 16 |

Result shape: `(S0/16, S1 * 16)` — e.g., `(8, 8192)`.

### Flat byte layout

```
NZ_col0: [row0_el0..15, row1_el0..15, ..., row511_el0..15]   = 512 × 16 = 8192 elements = 16384 bytes
NZ_col1: [row0_el0..15, row1_el0..15, ..., row511_el0..15]   = 8192 elements = 16384 bytes
...
NZ_col7: [row0_el0..15, ...]                                  = 8192 elements = 16384 bytes
```

- Each NZ column: **S1 × 16** elements = **S1 × 32 bytes**
- Stride between NZ columns: **S1 × 32 bytes** = 16384 bytes (for S1=512)

## NZ+1 Layout

NZ+1 adds **one extra row** per NZ column, making each column `(S1+1)` rows instead of `S1`. The extra row (row index `S1`) is initialized to zeros.

### Conversion (Python reference from `gen_data.py:48-57`)

```python
nzplus_one_array = np.zeros((N//16, M + 1, 16), dtype=nd_array.dtype)
# Fill rows 0..M-1 from nz_data; row M remains zeros
```

Input is `soft.T` (shape S1×S0), so result shape is `(S0/16, S1+1, 16)`.

### Structure

| Dimension | Meaning | Example (S0=128, S1=512) |
|-----------|---------|---------------------------|
| `S0/16` | Number of NZ columns (same as NZ) | 8 |
| `S1+1` | Rows per NZ column (**one more than NZ**) | 513 |
| `16` | Elements per row (same as NZ) | 16 |

Result: 8 × 513 × 16 = **65664 elements** = **131328 bytes**.

### Flat byte layout

```
NZ_col0: [row0_el0..15, ..., row511_el0..15, row512_el0..15(ZEROS)] = 513 × 16 = 8208 el = 16416 bytes
NZ_col1: [row0_el0..15, ..., row512_el0..15(ZEROS)]               = 8208 el = 16416 bytes
...
NZ_col7: [row0_el0..15, ..., row512_el0..15(ZEROS)]               = 8208 el = 16416 bytes
```

- Each NZ column: **(S1+1) × 16** elements = **(S1+1) × 32 bytes** = 16416 bytes (for S1=512)
- Stride between NZ columns: **(S1+1) × 32 bytes**

### Golden file

`p_t_nz_plus_one.bin` is generated from `soft.T` (shape S1×S0), yielding shape `(S0/16, S1+1, 16)`.

**Important**: The golden has **one "+1" row per NZ column at position S1** (the very end of all S1 data rows). Row S1 is always zeros.

## Kernel NZ+1 Layout (nzConvBuffer in UB)

The kernel's nzConvBuffer stores **per-tile** NZ+1 data, not the full-matrix NZ+1 layout. Each tile covers a Cube_S1 chunk of the S1 dimension.

### Tile type definition (`fa_performance_dn_kernel.cpp:1083-1085`)

```cpp
constexpr uint32_t NzBufRows = Cube_S1 + 1;  // 129 for Cube_S1=128
using TileDataH_NZ_T = Tile<TileType::Vec, half, NzBufRows, Vec_S0, BLayout::ColMajor, Cube_S1, Vec_S0,
                            SLayout::RowMajor, 512, PadValue::Null, CompactMode::RowPlusOne>;
```

### Structure per sub_col per vec core

| Dimension | Value | Meaning |
|-----------|-------|---------|
| NzBufRows | Cube_S1 + 1 = 129 | Rows per NZ column (**one extra row after this tile's data**) |
| Vec_S0 | Cube_S0 / VEC_CORES / kTileFactor | NZ columns per vec core (4 for typical config) |
| 16 | 16 | Elements per row |

UB layout: `[NZ_col0_row0..128, NZ_col1_row0..128, NZ_col2_row0..128, NZ_col3_row0..128]`

= 4 NZ columns × 129 rows × 16 elements = **8256 elements** per vec core per sub_col.

### Key difference from golden NZ+1

| Aspect | Golden `p_t_nz_plus_one.bin` | Kernel nzConvBuffer (per tile) |
|--------|-------------------------------|-------------------------------|
| Rows per NZ column | S1+1 = 513 | Cube_S1+1 = 129 |
| Position of "+1" row | Row S1 (very end, e.g., row 512) | Row Cube_S1 (per-tile, e.g., row 128) |
| "+1" row content | Zeros | May contain vsstb overflow data |
| Total elements | S0/16 × (S1+1) × 16 = 65664 | S0/16 × (Cube_S1+1) × 16 = 16512 (per tile) |

**For single-tile cases** (S1 = Cube_S1), these coincide — the "+1" row is at the same position.

**For multi-tile cases** (S1 > Cube_S1), they differ: golden has "+1" row at position S1, kernel has "+1" rows at position Cube_S1 per tile. The golden's row at position `ti*Cube_S1 + Cube_S1` is the **start of the next tile's data**, not the "+1" row.

## GM (p_fifo) NZ+1 Layout

The kernel writes nzConvBuffer data to p_fifo via `copy_ubuf_to_gm_align_v2`. GM layout per sub_col per tile:

```
[NZ_col(vc0,chunk0): 129×16, NZ_col(vc0,chunk1): 129×16, NZ_col(vc0,chunk2): 129×16, NZ_col(vc0,chunk3): 129×16,
 NZ_col(vc1,chunk0): 129×16, NZ_col(vc1,chunk1): 129×16, NZ_col(vc1,chunk2): 129×16, NZ_col(vc1,chunk3): 129×16]
```

Total per sub_col per tile: **CUBE_S0 × NzBufRows = 128 × 129 = 16512 elements** (8 NZ columns × 2064 elements each).

### Offset computation (`fa_performance_dn_kernel.cpp:802-807`)

```cpp
__gm__ half *p_ptr_nz = p_tile_fifo
    + buf_idx * kTileFactor * Cube_S0 * RowPlusOne      // tile offset within FIFO block
    + sub_col * Cube_S0 * RowPlusOne                     // sub_col offset within tile
    + get_subblockid() * Vec_S0 * RowPlusOne;            // vec core offset within sub_col
```

Where `RowPlusOne = Cube_S1 + 1 = 129`.

### p_fifo block stride

```cpp
constexpr size_t p_fifo_block_stride =
    qkp_tile_fifo_size * Cube_S0 * kTileFactor * NzBufRows;  // NZ+1 format
```

Each block occupies `kFaCvFifoSize × CUBE_S0 × kTileFactor × (Cube_S1+1)` half elements.

## `copy_ubuf_to_gm_align_v2` Parameters

### Function signature

```cpp
copy_ubuf_to_gm_align_v2(dst, src, skip, nBurst, lenBurst, gap, burstDstStride, burstSrcStride)
```

| Parameter | Meaning | Type |
|-----------|---------|------|
| `dst` | GM destination pointer | `__gm__ half*` |
| `src` | UB source pointer | `__ubuf__ half*` |
| `skip` | Skip elements before starting (always 0) | uint32_t |
| `nBurst` | Number of DMA bursts (= number of NZ columns) | uint32_t |
| `lenBurst` | Bytes per burst | uint32_t |
| `gap` | Gap between elements within burst (always 0) | uint32_t |
| `burstDstStride` | Byte stride between bursts in GM | uint64_t |
| `burstSrcStride` | Byte stride between bursts in UB | uint32_t |

### 4VSSTB variant (single call, all 129 rows)

```cpp
copy_ubuf_to_gm_align_v2(p_ptr_nz, nzConvBuffer.data(), 0, VecChunks,
    RowPlusOne * 32, 0, RowPlusOne * 32, RowPlusOne * 32);
```

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `nBurst` | VecChunks = 4 | 4 NZ columns per vec core |
| `lenBurst` | RowPlusOne × 32 = 4128 | Full 129-row column per burst |
| `burstDstStride` | RowPlusOne × 32 = 4128 | NZ+1 column width in GM |
| `burstSrcStride` | RowPlusOne × 32 = 4128 | NZ+1 column width in UB |

### 2VSSTB variant (two calls, half-blocks)

**Copy 1** (rows 0–64):

```cpp
constexpr uint32_t HalfRowsPlusOne = Cube_S1 / 2 + 1;  // = 65
copy_ubuf_to_gm_align_v2(p_ptr_nz, nzConvBuffer.data(), 0, VecChunks,
    HalfRowsPlusOne * 32, 0, RowPlusOne * 32, HalfRowsPlusOne * 32);
```

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `nBurst` | VecChunks = 4 | 4 NZ columns |
| `lenBurst` | (S1/2+1) × 32 = 2080 | Half-block: 65 rows per burst |
| `burstDstStride` | RowPlusOne × 32 = 4128 | **Full NZ+1 column width** (CRITICAL!) |
| `burstSrcStride` | (S1/2+1) × 32 = 2080 | UB half-block stride |

**Copy 2** (rows 64–128):

```cpp
copy_ubuf_to_gm_align_v2(p_ptr_nz + Cube_S1 / 2 * 16,
    nzConvBuffer.data() + Vec_S0 * HalfRowsPlusOne, 0, VecChunks,
    HalfRowsPlusOne * 32, 0, RowPlusOne * 32, HalfRowsPlusOne * 32);
```

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `dst offset` | Cube_S1/2 × 16 = 1024 half elements | Skip first 64 rows in each GM NZ column |
| `src offset` | Vec_S0 × (S1/2+1) = 64×65 = 4160 half elements | Second half-block start in UB |
| `nBurst` | VecChunks = 4 | 4 NZ columns |
| `lenBurst` | (S1/2+1) × 32 = 2080 | Half-block: 65 rows per burst |
| `burstDstStride` | RowPlusOne × 32 = 4128 | **Full NZ+1 column width** (CRITICAL!) |
| `burstSrcStride` | (S1/2+1) × 32 = 2080 | UB half-block stride |

### Critical rule for burstDstStride

**`burstDstStride` must always be `RowPlusOne × 32`** (the full NZ+1 column width in GM). Never use the vsstb half-block stride `(S1/2+1) × 32` as `burstDstStride`. Using the half-block stride causes the second copy's bursts to skip only 2080 bytes between NZ columns instead of 4128, resulting in overlap that destroys the first copy's data in NZ columns 1–3. See [nz_plus_one_stride_issue.md](nz_plus_one_stride_issue.md) for the detailed bug analysis.

## Comparison Strategy (main.cpp INTERMEDIATE_CHECK)

When comparing p_fifo NZ+1 data against golden `p_t_nz_plus_one.bin`:

### Golden slicing per tile per NZ column

Golden layout: `(S0/16) NZ columns, each (S1+1) × 16 elements`.
For tile `ti`, block `b`, sub_col `sc`, NZ column `nz_c` within vec core `vc`:

```cpp
golden_nz_col = b * (CUBE_S0/16) + vc * VecChunks + nz_c;
golden_off = golden_nz_col * (S1+1) * 16 + (ti * TILE_S1 + sc * CUBE_S1) * 16;
```

This extracts rows `[ti*TILE_S1+sc*Cube_S1 .. ti*TILE_S1+sc*Cube_S1+Cube_S1-1]` (128 data rows) from the golden's S1+1 rows per NZ column.

### Skip the "+1" row

**Only compare the first Cube_S1 rows per NZ column** (the actual data rows). Skip the "+1" row (row Cube_S1 in p_fifo, row S1 in golden) because:

1. For multi-tile cases, the golden's row at position `ti*Cube_S1 + Cube_S1` is the **start of the next tile's data**, not the "+1" row
2. The kernel's "+1" row at position Cube_S1 may contain vsstb overflow data, while the golden's "+1" row at position S1 is zeros

```cpp
constexpr size_t DataRowElems = CUBE_S1 * 16;  // = 2048 (128 data rows × 16 elements)
for (size_t nz_c = 0; nz_c < NzColsTotal; ++nz_c) {
    size_t nz_off = p_off_nz + nz_c * NzBufRowElems;
    cmp_buf(&exp_p[nz_off], &got_p[nz_off], DataRowElems,
            "p_fifo_nz_plus_one nz_col" + std::to_string(nz_c));
}
```

### Summary table

| Layout | NZ columns | Rows/column | Stride between columns | Extra row position | Total per NZ column |
|--------|-----------|-------------|----------------------|-------------------|---------------------|
| **ND** | S0 (as rows) | S1 (as cols) | S1 elements | None | S1 |
| **NZ** | S0/16 | S1 | S1 × 32 bytes | None | S1 × 16 = 8192 el |
| **NZ+1 (golden)** | S0/16 | S1+1 | (S1+1) × 32 bytes | Row S1 (zeros) | (S1+1) × 16 = 8208 el |
| **NZ+1 (kernel per-tile)** | S0/16 | Cube_S1+1 | (Cube_S1+1) × 32 bytes | Row Cube_S1 (data) | (Cube_S1+1) × 16 = 2064 el |

## Tags

`nz` `nz-plus-one` `layout` `stride` `vsstb` `copy_ubuf_to_gm_align_v2` `dma` `softmax` `flash-attention` `golden-comparison` `data-layout`