# Int4b_t Multi-Row Test Failure: Row Stride Mismatch

## Context

As part of adding FP16↔S4 (`int4b_t`) conversion support to the A2/A3 NPU `TCvt.hpp`, we wrote test kernels that exercise the `TCVT` instruction on the simulator. The `int4b_t` type is a packed 4-bit signed integer (range [-8, 7]) defined in PTO as:

```cpp
struct int4b_t {
    uint8_t storage;
    int4b_t() = default;
    explicit int4b_t(int32_t value) : storage(static_cast<uint8_t>(value) & 0x0F) {}
    operator int8_t() const {
        return (storage & 0x08) ? static_cast<int8_t>(storage | 0xF0)
                                : static_cast<int8_t>(storage & 0x0F);
    }
};
```

Two elements are packed into one byte: the low nibble holds the first element, the high nibble holds the second. `sizeof(int4b_t) == 1`, but each logical element only occupies 4 bits (0.5 bytes).

### Why TLOAD/TSTORE Can't Use int4b_t Directly

The A2/A3 TLOAD implementation has a compile-time type whitelist (`CheckNormalTileData`) that restricts DMA-capable types to `int8_t`, `uint8_t`, `int16_t`, `uint16_t`, `int32_t`, `uint32_t`, `int64_t`, `uint64_t`, `half`, `bfloat16_t`, and `float`. `int4b_t` is absent. Additionally, all byte-size calculations in TLOAD/TSTORE use `sizeof(DType)`, which returns 1 for `int4b_t` — double the true per-element size of 0.5 bytes. This means even if the whitelist were bypassed, the DMA would transfer the wrong amount of data.

The workaround: use `uint8_t` tiles aliased to the same Unified Buffer (UB) address as the `int4b_t` tile. TCVT reads/writes via the `int4b_t` tile (the `vconv` intrinsics accept `void*` for the packed side), while TLOAD/TSTORE use the `uint8_t` tile for correct DMA transfers.

## Problem

When running multi-row int4b_t (S4) conversion tests on the A2/A3 simulator, single-row tests passed but all multi-row tests failed:

| Test Case | Direction | Result |
|-----------|-----------|--------|
| `case_fp16_s4_1x64` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_1x128` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_1x256` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_2x128` | FP16→S4 | **FAIL** (max diff: 249, err count: 64/128) |
| `case_fp16_s4_4x128` | FP16→S4 | **FAIL** (max diff: 251, err count: 190/256) |
| `case_fp16_s4_8x128` | FP16→S4 | **FAIL** (max diff: 252, err count: 446/512) |
| `case_s4_fp16_1x64` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_1x128` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_1x256` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_2x128` | S4→FP16 | **FAIL** (max diff: 51200, err count: 120/256) |
| `case_s4_fp16_4x128` | S4→FP16 | **FAIL** (max diff: 51200, err count: 358/512) |
| `case_s4_fp16_8x128` | S4→FP16 | **FAIL** (max diff: 51200, err count: 821/1024) |

Notice the pattern: roughly 50% of elements are wrong in each failing test, and the error scales linearly with the number of rows. This is a strong signal that row 0 is correct but all subsequent rows read from the wrong memory locations.

## Root Cause

The failure was caused by a **row stride mismatch** between the `int4b_t` tile used for TCVT and the `uint8_t` tile used for TLOAD/TSTORE.

### The Tile RowStride Rule

For `Tile<TileType::Vec, T, Rows, Cols, BLayout::RowMajor>`, the PTO tile system defines:

```cpp
// From pto_tile.hpp:
static constexpr int RowStride = BFractal_ == BLayout::RowMajor ? Cols : 1;
```

`RowStride` is in **elements**. The byte offset from one row to the next in UB memory is:

```
byte_stride = RowStride * sizeof(T) = Cols * sizeof(T)
```

### The Mismatch (Broken Code)

In the original kernel for FP16→S4 with `kTCols_ = 128`:

```cpp
// int4b_t tile: Cols=128, sizeof=1 → byte stride = 128 bytes between rows
using TileS4 = Tile<TileType::Vec, int4b_t, kTRows_, 128, BLayout::RowMajor>;

// uint8_t tile: Cols=64, sizeof=1 → byte stride = 64 bytes between rows
using TileDstBytes = Tile<TileType::Vec, uint8_t, kTRows_, 64, BLayout::RowMajor>;
```

The logic seemed reasonable: 128 int4 elements pack into 64 bytes, so the `uint8_t` tile should have 64 columns. But this creates a mismatch in how rows are spaced in UB memory.

Both tiles were assigned to the same UB address via `TASSIGN(..., 0x20000)`. After TCVT writes packed int4 data using the `TileS4` layout (RowStride = 128 bytes), the UB memory layout is:

```
UB Offset     Content                                    Byte Range
─────────     ──────────────────────────────────────     ──────────
0x20000       Row 0: 64 bytes of packed int4 data        [0x20000, 0x2003F]
0x20040       Row 0: 64 bytes unused (stride padding)    [0x20040, 0x2007F]
0x20080       Row 1: 64 bytes of packed int4 data        [0x20080, 0x200BF]
0x200C0       Row 1: 64 bytes unused (stride padding)    [0x200C0, 0x200FF]
0x20100       Row 2: 64 bytes of packed int4 data        [0x20100, 0x2013F]
  ...           ...
```

The 128-byte gap between rows exists because `TileS4` has `Cols=128` and `sizeof(int4b_t)=1`, so `RowStride = 128 bytes`. Even though only 64 bytes per row contain data, the tile reserves 128 bytes per row.

When TSTORE reads the same memory via the `uint8_t` tile (RowStride = 64 bytes), it interprets:

```
UB Offset     What TSTORE reads        What it actually contains
─────────     ────────────────         ────────────────────────
0x20000       → Row 0 (64 bytes)       ✓ Row 0 packed data (correct)
0x20040       → Row 1 (64 bytes)       ✗ Row 0 stride padding (WRONG!)
0x20080       → Row 2 (64 bytes)       ✗ Row 1 packed data (off by one row)
0x200C0       → Row 3 (64 bytes)       ✗ Row 1 stride padding (WRONG!)
```

Row 0 is always correct (both tiles agree on the starting address). But starting from Row 1, the `uint8_t` tile reads from the wrong offset, causing:
- Even-indexed rows: read packed data from the previous row → **stale/wrong data**
- Odd-indexed rows: read stride padding → **garbage data**

This explains the ~50% error rate and why single-row tests passed (with only one row, the stride is never exercised).

### Error Magnitude Explanation

- **FP16→S4 failures** had `max diff ≈ 250` because the golden data and actual output are packed `uint8_t` bytes (range 0–255). Reading garbage or wrong-row data produces byte-level differences up to 255.
- **S4→FP16 failures** had `max diff = 51200` because the output is `fp16` values. When the TLOAD reads packed bytes from the wrong UB offset, the `vconv_s42f16` intrinsic unpacks garbage nibbles into fp16, producing wildly wrong floating-point values.

## Solution

Use a **dynamic** `uint8_t` tile with `Cols = kTCols_` (matching the int4b_t tile's column count) but `validCols = kTCols_ / 2` (the actual packed byte count per row):

```cpp
constexpr int kPackedCols = kTCols_ / 2;  // 128 elements → 64 packed bytes

// RowStride = kTCols_ (128) elements × sizeof(uint8_t) = 128 bytes
// This matches TileS4's byte stride exactly
using TileDstBytes = Tile<TileType::Vec, uint8_t, kTRows_, kTCols_, BLayout::RowMajor, -1, -1>;
TileDstBytes dstBytesTile(kTRows_, kPackedCols);  // validCols = 64
```

The last two template parameters (`-1, -1`) make this a dynamic tile, where `validRows` and `validCols` are set at construction time rather than compile time.

Now the UB memory layout is consistent across both tiles:

```
UB Offset     TileS4 view                  TileDstBytes view (validCols=64)
─────────     ──────────────────────       ──────────────────────────────
0x20000       Row 0: 128 bytes (stride)    Row 0: 64 valid + 64 gap (ubGap)
0x20080       Row 1: 128 bytes (stride)    Row 1: 64 valid + 64 gap (ubGap)
0x20100       Row 2: 128 bytes (stride)    Row 2: 64 valid + 64 gap (ubGap)
```

### How TSTORE Handles the Gap

The A2/A3 TSTORE DMA computes a UB gap parameter:

```cpp
// From TStore.hpp:
ubGap = (TileData::Cols - validCol) * sizeof(DType) >> SHIFT_BLOCK_BYTE;
//     = (128 - 64) * 1 >> 5
//     = 64 >> 5
//     = 2 (blocks of 32 bytes)
```

The DMA engine reads `validCol` (64) bytes from UB for each burst, then skips `ubGap` (2 × 32 = 64) bytes before reading the next row. This produces contiguous output in global memory with no gaps — exactly what we want.

### The S4→FP16 Direction

The same fix applies in reverse. For TLOAD of packed int4 bytes:

```cpp
// Before (broken): Cols=64, byte stride=64
using TileSrcBytes = Tile<TileType::Vec, uint8_t, kTRows_, kTCols_ / 2, BLayout::RowMajor>;

// After (fixed): Cols=128, byte stride=128, validCols=64
using TileSrcBytes = Tile<TileType::Vec, uint8_t, kTRows_, kTCols_, BLayout::RowMajor, -1, -1>;
TileSrcBytes srcBytesTile(kTRows_, kPackedCols);
```

TLOAD similarly uses the UB gap to place each row's 64 bytes at 128-byte intervals in UB, matching the `int4b_t` tile layout that `vconv_s42f16` expects.

## Results After Fix

All 12 tests pass with exact byte-for-byte matches:

| Test Case | Direction | Result |
|-----------|-----------|--------|
| `case_fp16_s4_1x64` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_1x128` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_1x256` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_2x128` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_4x128` | FP16→S4 | PASS (max diff: 0) |
| `case_fp16_s4_8x128` | FP16→S4 | PASS (max diff: 0) |
| `case_s4_fp16_1x64` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_1x128` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_1x256` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_2x128` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_4x128` | S4→FP16 | PASS (max diff: 0) |
| `case_s4_fp16_8x128` | S4→FP16 | PASS (max diff: 0) |

## Key Takeaways

1. **Row stride alignment is critical when aliasing tiles.** When two tiles of different types share a UB address, ensure that `Cols * sizeof(T)` produces the same byte stride for both. If it doesn't, multi-row operations will read/write from wrong offsets.

2. **Single-row tests are insufficient for stride bugs.** The stride is only exercised when there are multiple rows. Always test with multi-row shapes (≥2 rows) to catch this class of bug.

3. **Sub-byte types break the `sizeof` assumption.** For `int4b_t`, `sizeof` returns 1 but the true element size is 0.5 bytes. Any tile aliased to an `int4b_t` tile must use the `int4b_t` tile's `Cols` value (not the packed byte count) to get the same row spacing.

4. **Dynamic tiles solve the gap problem.** PTO's dynamic tile mechanism (`-1, -1` template parameters with runtime `validCols`) combined with the DMA engine's `ubGap` handling provides a clean way to transfer partial rows without disturbing the overall memory layout.
