# VSSTB UB Layout and TINSERT SPLIT2 Row-Split Issue

## Problem

When using `TINSERT<TInsertMode::SPLIT2>` with a CompactMode::RowPlusOne NZ tile whose data was filled by VSSTB mode 1 (2VSSTB), the `copy_ubuf_to_cbuf` inside TInsertSplitImpl used incorrect srcGap and source offset, causing the P×V matmul to produce completely wrong results.

## Root Cause

### VSSTB mode 1 (2VSSTB) stores data in a HALF-BLOCK UB layout, not the full NZ column layout.

Each VSSTB call stores `(ubN/2 + 1)` rows per NZ column with stride = `HalfRowsPlusOne × c0Size × sizeof(T)` between NZ columns. For half type with Cube_S1=128:

- HalfRowsPlusOne = 65 (64 data rows + 1 overlap/padding row)
- VSSTB half-block stride = 65 × 16 × 2 = 2080 bytes = 65 32-byte blocks
- Full NZ column stride = 129 × 16 × 2 = 4128 bytes = 129 32-byte blocks

The VSSTB half-block layout is "virtual" — the first VSSTB writes rows 0-64 (65 rows) of each NZ column contiguously, and the second VSSTB writes rows 64-128 (65 rows) contiguously starting at offset `Vec_S0 × HalfRowsPlusOne` half elements.

### Original TInsertSplitImpl<2> split by COLUMNS, not ROWS.

The original implementation split the totalBurstNum into two halves (first half of NZ columns, second half of NZ columns). But 2VSSTB requires splitting by ROWS (first 64 rows of all NZ columns, then second 64 rows of all NZ columns).

### Wrong srcGap calculation.

The initial fix used `SrcTileData::Rows - HalfRows = 129 - 64 = 65` as srcGap, assuming the real NZ column stride. But VSSTB stores data with half-block stride, so srcGap should be `HalfRowsPlusOne - HalfRows = 65 - 64 = 1`.

### Wrong source offset for second half.

The initial fix used `HalfRows × c0Size = 1024` half elements as the second half offset, assuming the real NZ column layout. But VSSTB stores data in half-block layout, so the second half offset should be `totalBurstNum × HalfRowsPlusOne × c0Size = 4 × 65 × 16 = 4160` half elements (= Vec_S0 × HalfRowsPlusOne).

## Fix

Modified `TInsertSplitImpl` in `TInsert.hpp` (line 283-295) to add a row-split path for `SplitCount == 2 && SrcTileData::Compact == CompactMode::RowPlusOne`:

```cpp
if constexpr (SplitCount == 2 && SrcTileData::Compact == CompactMode::RowPlusOne) {
    constexpr uint32_t HalfRows = SrcTileData::ValidRow / 2;
    constexpr uint32_t HalfRowsPlusOne = HalfRows + 1;
    uint16_t halfBurstLen = static_cast<uint16_t>((HalfRows * c0Size * typeSize) / BLOCK_BYTE_SIZE);
    uint16_t halfSrcGap = static_cast<uint16_t>(HalfRowsPlusOne - HalfRows);  // VSSTB half-block stride
    uint16_t halfDstGap = static_cast<uint16_t>(DstTileData::Rows - HalfRows);

    copy_ubuf_to_cbuf(dstAddr0, srcAddr, 0, totalBurstNum, halfBurstLen, halfSrcGap, halfDstGap);

    uint32_t halfSrcOffset = totalBurstNum * HalfRowsPlusOne * c0Size;  // VSSTB virtual layout offset
    uint32_t halfDstOffset = HalfRows * c0Size;
    copy_ubuf_to_cbuf(dstAddr0 + halfDstOffset, srcAddr + halfSrcOffset, 0, totalBurstNum, halfBurstLen,
                      halfSrcGap, halfDstGap);
}
```

### Key parameters

| Parameter | Value | Meaning |
|-----------|-------|---------|
| halfBurstLen | 64 blocks | 64 rows × 16 elements × 2 bytes / 32 = 2048 bytes per NZ column per half |
| halfSrcGap | 1 block | VSSTB half-block stride: 64 + 1 = 65 blocks = 2080 bytes (NOT 4128!) |
| halfDstGap | 64 blocks | L1 NZ column stride: 64 + 64 = 128 blocks = 4096 bytes |
| halfSrcOffset | 4160 half elements | Vec_S0 × HalfRowsPlusOne = 64 × 65 = 4160 (VSSTB virtual layout) |
| halfDstOffset | 1024 half elements | HalfRows × c0Size = 64 × 16 = 1024 (L1 row offset) |

## Comparison with 4VSSTB and copy_ubuf_to_gm_align_v2

### 4VSSTB TINSERT (standard, no split)

| Parameter | Value | Stride |
|-----------|-------|--------|
| burstLen | 128 | 128 rows × 16 el × 2 B / 32 = 128 blocks |
| srcGap | 1 | 128 + 1 = 129 blocks = 4128 B (full NZ column stride) |
| dstGap | 0 | 128 + 0 = 128 blocks = 4096 B (L1 NZ column stride) |

4VSSTB writes ALL 129 rows per NZ column in one VSSTB call, so the UB layout IS the full NZ column layout. srcGap=1 correctly skips the +1 padding row between NZ columns.

### 2VSSTB copy_ubuf_to_gm_align_v2 (INTERMEDIATE_CHECK)

| Parameter | Value | Stride |
|-----------|-------|--------|
| lenBurst | HalfRowsPlusOne × 32 = 2080 | 65 rows × 32 B = 2080 bytes per burst |
| burstSrcStride | HalfRowsPlusOne × 32 = 2080 | VSSTB half-block stride |
| burstDstStride | RowPlusOne × 32 = 4128 | Full NZ+1 column stride in GM |

This confirms the VSSTB half-block layout: source stride = 2080 bytes (not 4128).

## Test Results

- 2VSSTB 128³: all intermediate checks OK, O output OK ✓
- 2VSSTB 128,512,512,128,128,128: all intermediate checks OK, O output OK ✓

## Tags

`vsstb` `2vsstb` `tinsert` `split2` `row-split` `nz` `nz-plus-one` `ub-layout` `copy_ubuf_to_cbuf` `srcGap` `vsstb-half-block-stride`