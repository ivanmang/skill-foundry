# NZ+1 Stride Mismatch in `copy_ubuf_to_gm_align_v2` for 2VSSTB Softmax

## Summary

When using the 2VSSTB (2-way vsstb) variant for softmax DN fusion output, the `copy_ubuf_to_gm_align_v2` GM destination stride (`burstDstStride`) must match the **full NZ+1 column width** (`RowPlusOne * 32`), not the **half-block vsstb width** (`(S1/2+1) * 32`). Using the vsstb half-block stride causes the second copy's DMA bursts to overwrite the first copy's data in NZ columns 1-3, destroying their rows 0-63.

## Context

- **Kernel**: `softmax_dn_s0_64_2vsstb.h` — flash attention streaming softmax (DN layout, S1=128, S0=64, 2vsstb variant)
- **Architecture**: A5 (Ascend950PR_9599)
- **Data format**: x_exp output stored in NZ+1 (NZ plus-one) format: `(H//16)` NZ columns, each with `(S1+1)` rows and 16 half-precision elements per row
- **VSSTB config**: `((ubN/2 + 1) << 16) | 1u` — writes 1 NZ column of 65 rows per vsstb call (half-block: rows 0-64)
- **Copy strategy**: Two `copy_ubuf_to_gm_align_v2` calls — first writes rows 0-64, second writes rows 64-128

## Root Cause

The `copy_ubuf_to_gm_align_v2` function signature is:

```cpp
copy_ubuf_to_gm_align_v2(dst, src, skip, nBurst, lenBurst, gap, burstDstStride, burstSrcStride)
```

| Parameter   | Meaning                           |
|-------------|-----------------------------------|
| `nBurst`    | Number of DMA bursts (NZ columns) |
| `lenBurst`  | Bytes per burst                   |
| `burstDstStride` | Byte stride between bursts in GM  |
| `burstSrcStride` | Byte stride between bursts in UB  |

### Bug (before fix)

```cpp
// WRONG: burstDstStride = vsstb half-block stride = 2080
copy_ubuf_to_gm_align_v2(
    dst5Global.data(), dst5Tile.data(), 0, S0 / 16,
    (S1 / 2 + 1) * 32, 0, (S1 / 2 + 1) * 32, (S1 / 2 + 1) * 32);
```

All four stride parameters were set to `(S1/2+1)*32 = 65*32 = 2080` bytes.

### Why this is wrong

In GM, the NZ+1 layout has 4 columns each of width `RowPlusOne * 16 * 2 = 129 * 32 = 4128` bytes:

```
GM layout (NZ+1):
NZ_col0: bytes 0    .. 4127   (129 rows * 16 elements * 2 bytes)
NZ_col1: bytes 4128 .. 8255
NZ_col2: bytes 8256 .. 12383
NZ_col3: bytes 12384 .. 16511
```

With `burstDstStride = 2080`, the second copy writes its 4 bursts at:

```
Burst 0: GM byte 2048  (correct: row 64 of NZ_col0)
Burst 1: GM byte 2048 + 2080 = 4128  (WRONG: overwrites NZ_col1 rows 0-63!)
Burst 2: GM byte 2048 + 2*2080 = 6208 (overwrites NZ_col2 rows 0-63)
Burst 3: GM byte 2048 + 3*2080 = 8288 (overwrites NZ_col3 rows 0-63)
```

The second copy's Burst 1 starts at byte 4128, which is exactly the start of NZ_col1 — completely overwriting the first copy's NZ_col1 rows 0-63. Same for NZ_col2 and NZ_col3. Only NZ_col0 survives because its first half (bytes 0-2047) is outside the second copy's write range.

### Fix (after fix)

```cpp
// CORRECT: burstDstStride = RowPlusOne * 32 = 4128 (NZ+1 column width)
//          burstSrcStride = (S1/2+1) * 32 = 2080 (UB vsstb half-block stride)
copy_ubuf_to_gm_align_v2(
    dst5Global.data(), dst5Tile.data(), 0, S0 / 16,
    (S1 / 2 + 1) * 32, 0, RowPlusOne * 32, (S1 / 2 + 1) * 32);
copy_ubuf_to_gm_align_v2(dst5Global.data() + S1 / 2 * 16, dst5Tile.data() + (S1 / 2 + 1) * S0, 0, S0 / 16,
    (S1 / 2 + 1) * 32, 0, RowPlusOne * 32, (S1 / 2 + 1) * 32);
```

Key change: `burstDstStride` changed from `(S1/2+1)*32` to `RowPlusOne*32`, while `burstSrcStride` stays at `(S1/2+1)*32`.

Now the second copy's bursts land at:

```
Burst 0: GM byte 2048              (NZ_col0 row 64 — correct)
Burst 1: GM byte 2048 + 4128 = 6176 (NZ_col1 row 64 — correct, no overlap!)
Burst 2: GM byte 2048 + 2*4128 = 10304 (NZ_col2 row 64 — correct)
Burst 3: GM byte 2048 + 3*4128 = 14432 (NZ_col3 row 64 — correct)
```

## Diagnostic Method

### Step 1: Identify the error pattern

Run the test and observe the first error index. For this case, the first error was at `idx: 0x2064`:

```
idx: 0x2064, exp->13859, act->13434, diff->425
```

Index 2064 = `129 * 16 = RowPlusOne * 16`, which is exactly the boundary between NZ_col0 and NZ_col1 in the NZ+1 format. This immediately suggests a GM layout stride issue — data in NZ_col0 is correct, but NZ_col1 onwards is corrupted.

### Step 2: Compare golden vs actual per NZ column

Write a Python script to split the golden and actual output into NZ columns and compare:

```python
import numpy as np

golden = np.fromfile("golden_x_exp_nz_plus_one.bin", dtype=np.uint16)
actual = np.fromfile("output_x_exp.bin", dtype=np.uint16)

nz_cols = 4  # H//16 = 64//16
row_plus_one = 129  # S1+1
elements_per_col = row_plus_one * 16  # 2064

for col in range(nz_cols):
    start = col * elements_per_col
    end = start + elements_per_col
    g = golden[start:end]
    a = actual[start:end]
    errors = np.sum(g != a)
    print(f"NZ_col{col}: {errors} errors out of {elements_per_col} elements")
```

Expected result for the bug:
```
NZ_col0: 0 errors (completely correct)
NZ_col1: ~2003 errors (rows 0-63 destroyed)
NZ_col2: ~2006 errors (rows 0-63 destroyed)
NZ_col3: all zeros (completely overwritten)
```

### Step 3: Verify vsstb computation is correct

Check that rows 64-128 (the second half written by the second copy) match the golden perfectly. If they do, the vsstb computation and UB data are correct — only the GM layout is broken.

### Step 4: Trace the DMA stride

Compare `burstDstStride` against the NZ+1 GM column width:
- `burstDstStride = (S1/2+1)*32 = 2080` (vsstb half-block stride)
- `NZ+1 column width = RowPlusOne*32 = 4128`

Since `2080 < 4128`, the second copy's bursts skip only 2080 bytes between NZ columns instead of 4128, causing overlap and data corruption.

### Step 5: Fix and verify

Change `burstDstStride` to `RowPlusOne * 32` in both `copy_ubuf_to_gm_align_v2` calls. Keep `burstSrcStride` at `(S1/2+1)*32` since the UB vsstb output uses 65-row half-blocks. Re-run the test to confirm all NZ columns pass.

## General Rule

When using multi-pass `copy_ubuf_to_gm_align_v2` for NZ+1 format output:

| Parameter        | Value                                          | Reason                                        |
|------------------|------------------------------------------------|-----------------------------------------------|
| `lenBurst`       | `(half_rows + 1) * 32`                         | Each pass writes one half-block of rows       |
| `burstDstStride` | `RowPlusOne * 32` (= `(full_rows + 1) * 32`)   | GM NZ+1 columns are full-width; bursts must skip entire columns |
| `burstSrcStride` | `(half_rows + 1) * 32`                         | UB vsstb blocks are half-width; source stride matches vsstb config |

**Never use the vsstb half-block stride as the GM destination stride.** The GM stride must reflect the full NZ+1 column width to avoid inter-column overlap when writing multiple half-blocks.

## Tags

`nz` `nz-plus-one` `stride` `vsstb` `copy_ubuf_to_gm_align_v2` `dma` `softmax` `flash-attention` `2vsstb` `overlap` `gm-layout`