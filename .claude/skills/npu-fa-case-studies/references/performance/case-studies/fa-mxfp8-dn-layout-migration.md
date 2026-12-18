# FA MXFP8 DN-Native TQuant: Tile Layout Migration

## Overview

This document describes the full FlashAttention data flow for both the FP16 and MXFP8 DN kernels, and the tile layout changes needed to eliminate TTRANS from the MXFP8 pipeline.

## 1. FA Pipeline Architecture

### 1.1 Common Structure (both FP16 and MXFP8)

The DN FlashAttention kernel has four main compute phases:

1. **compute_qk** — QK matmul (cube): Q×K^T → L0C accumulator → TMOV to UB (`qkVecTile`, DN format)
2. **compute_p** — Softmax (vec): softmax on qkVecTile → produces P tile in UB → TSTORE to GM (or TMOV+TINSERT to L1)
3. **compute_pv** — PV matmul (cube): P×V → L0C accumulator → TMOV to UB or TSTORE to GM
4. **compute_gu** — Global update (vec): accumulate running output with exp_max rescaling

The P tile flows from **vec (UB)** to **cube (L1)** via one of two paths:
- **GM path** (default, FIFO_MODE=2): TSTORE UB→GM, then TLOAD GM→L1
- **UB→L1 path** (FIFO_MODE=1): TMOV UB→nzConvBuffer (NZ format), then TINSERT into L1

### 1.2 FP16 DN Tile Declarations (reference — everything is DN)

```
// Vec tiles (UB) — all DN (Tile_S1 × Vec_S0 = 128 × 64)
TileDataF_T  = Tile<Vec, float, Tile_S1, Vec_S0, RowMajor, Tile_S1, Vec_S0>     // f32 softmax work
TileDataH_T  = Tile<Vec, half,  Tile_S1, Vec_S0, RowMajor, Tile_S1, Vec_S0>     // x_exp output

// NZ conversion buffer — DN oriented (NzBufRows=Cube_S1+1, cols=Vec_S0)
TileDataH_NZ_T = Tile<Vec, half, Cube_S1+1, Vec_S0, ColMajor, Cube_S1, Vec_S0,
                       SLayout::RowMajor, 512, PadValue::Null, CompactMode::RowPlusOne>

// Mat tiles (L1) — P uses RowMajor + SLayout::ColMajor
TileMatPData = Tile<Mat, half, Cube_S0, Cube_S1, RowMajor, Cube_S0, Cube_S1, SLayout::ColMajor, 512>

// GlobalTensor for P in GM — Layout::DN
GlobalXexpTileT = GlobalTensor<half, Shape<1,1,1,Cube_S1,Cube_S0>, Stride<1,1,1,1,Cube_S0>, Layout::DN>

// Sub-tiles in compute_p — DN (Cube_S1 × Vec_S0)
TileDataH_Sub_ND = Tile<Vec, half, Cube_S1, Vec_S0, RowMajor, Cube_S1, Vec_S0>
GlobalPTileHalfSub = GlobalTensor<half, Shape<1,1,1,Cube_S1,Vec_S0>, Stride<1,1,1,Cube_S0,1>>
```

### 1.3 MXFP8 Current Tile Declarations (ND — needs changing)

```
// Vec tiles (UB) — input is DN, but FP8 output is ND!
TileDataF_T    = Tile<Vec, float, Tile_S1, Vec_S0, RowMajor, Tile_S1, Vec_S0>   // DN (128×64) ✓
TileDataFP8_T  = Tile<Vec, int8_t, Vec_S0, Tile_S1, RowMajor, Vec_S0, Tile_S1>  // ND (64×128) ✗

// NZ buffer — ND oriented (NzBufRows, cols=Cube_S1)
TileDataH_NZ_T = Tile<Vec, fp8, NzBufRows, Cube_S1, ColMajor, Vec_S0, Cube_S1,
                       SLayout::RowMajor, fractalABSize, PadValue::Null, CompactMode::RowPlusOne>

// Mat tiles (L1) — ColMajor + SLayout::RowMajor (OPPOSITE of FP16!)
TileMatPData = Tile<Mat, fp8, Cube_S0, Cube_S1, ColMajor, Cube_S0, Cube_S1, SLayout::RowMajor>

// GlobalTensor for P — Layout::ND
GlobalXexpTileT = GlobalTensor<fp8, TileShape2D<fp8, Cube_S0, Cube_S1, Layout::ND>, ..., Layout::ND>

// P scale — Layout::MX_A_ND
GlobalPScaleT = GlobalTensor<e8m0, TileShape2D<e8m0, Cube_S0, Scale_S1, Layout::MX_A_ND>, ..., Layout::MX_A_ND>

// Sub-tiles — ND (Vec_S0 × Cube_S1)
TileDataFP8_Sub_ND = Tile<Vec, fp8, Vec_S0, Cube_S1, RowMajor, Vec_S0, Cube_S1>
GlobalPTileFP8Sub  = GlobalTensor<fp8, Shape<1,1,1,Vec_S0,Cube_S1>, Stride<1,1,1,Cube_S1,1>>
```

## 2. Required Changes (ND → DN)

### 2.1 Main tile: `TileDataFP8_T`
```
BEFORE: Tile<Vec, int8_t, Vec_S0, Tile_S1, RowMajor, Vec_S0, Tile_S1>  // 64×128 ND
AFTER:  Tile<Vec, int8_t, Tile_S1, Vec_S0, RowMajor, Tile_S1, Vec_S0>  // 128×64 DN
```

### 2.2 Cube P mat tile: `TileMatPData`
```
BEFORE: Tile<Mat, fp8, Cube_S0, Cube_S1, ColMajor, Cube_S0, Cube_S1, SLayout::RowMajor>
AFTER:  Tile<Mat, fp8, Cube_S0, Cube_S1, RowMajor, Cube_S0, Cube_S1, SLayout::ColMajor>
```
(Match FP16 pattern — commented-out RowMajor version already exists at line 1325-1326)

### 2.3 P scale mat tile: `TileMatPScaleData`
```
BEFORE: Tile<Mat, e8m0, Cube_S0, Scale_S1, RowMajor, Cube_S0, Scale_S1, SLayout::RowMajor, 32>
AFTER:  Tile<Mat, e8m0, Cube_S0, Scale_S1, ColMajor, Cube_S0, Scale_S1, SLayout::ColMajor, 32>
```
(Match the Q-scale pattern which uses ColMajor for BLayout)

### 2.4 GlobalXexpTileT (compute_pv, P TLOAD from GM)
```
BEFORE: Layout::ND
AFTER:  Layout::DN (commented-out DN version already exists at line 612-613!)
```

### 2.5 GlobalPScaleT (compute_pv, P scale TLOAD)
```
BEFORE: Layout::MX_A_ND
AFTER:  Layout::MX_A_DN
```

### 2.6 NZ conversion buffer: `TileDataH_NZ_T`
```
BEFORE: Tile<Vec, fp8, NzBufRows, Cube_S1, ColMajor, Vec_S0, Cube_S1, RowMajor, fractalABSize, ...>
AFTER:  Tile<Vec, fp8, NzBufRows, Vec_S0, ColMajor, Cube_S1, Vec_S0, RowMajor, fractalABSize, ...>
```
(Match FP16: cols=Vec_S0, valid rows=Cube_S1)

### 2.7 Sub-tiles in compute_p (both UB→L1 and GM paths)
```
BEFORE: TileDataFP8_Sub_ND = Tile<Vec, fp8, Vec_S0, Cube_S1, RowMajor, Vec_S0, Cube_S1>
AFTER:  TileDataFP8_Sub_ND = Tile<Vec, fp8, Cube_S1, Vec_S0, RowMajor, Cube_S1, Vec_S0>

BEFORE: GlobalPTileFP8Sub = GlobalTensor<fp8, Shape<1,1,1,Vec_S0,Cube_S1>, Stride<1,1,1,Cube_S1,1>>
AFTER:  GlobalPTileFP8Sub = GlobalTensor<fp8, Shape<1,1,1,Cube_S1,Vec_S0>, Stride<1,1,1,Cube_S0,1>>
```

### 2.8 TINSERT coordinates (UB→L1 path)
```
BEFORE: TINSERT(pMatTile, nzConvBuffer, row_idx, col_idx)  // row_idx=row_offset, col_idx=sub_col*Cube_S1
AFTER:  TINSERT(pMatTile, nzConvBuffer, 0, col_offset)     // col_offset=Vec_S0*get_subblockid() (match FP16)
```

### 2.9 Softmax macro: remove TTRANS
- Delete `TileDataS1_ND` type alias
- Delete `TASSIGN(exp_ND, 223U * 1024U)`
- Delete `TTRANS(exp_ND, input_x, input_x)`
- Call `TQUANT` on `input_x` directly (DN-ordered)
- Use `scaling_alias` with `TileDataS1` (not `TileDataS1_ND`)

### 2.10 E8/Scale tiles — flat buffers, no layout change needed
`TileDataE8_T` (1 × 256), `TileScaling_T` (4 × 128), `TileMaxF_T` (1 × 256) are 1D/flat and don't depend on 2D tile layout.

## 3. Golden Script Impact

The golden `gen_data.py` writes P as `(S0, S1)` row-major FP8+scales. For intermediate checks, the host `main.cpp` reconstructs per-tile P from the golden using:
- `p_ptr_sub = p_ptr + sub_col * Cube_S1 * Cube_S0` (offset calculation)
- GlobalTensor shapes that match the device tile layout

When switching to DN layout, the GlobalTensor shapes in the intermediate check blocks must also be updated to DN. The golden P data itself (`p.bin`) may need reordering if the comparison code assumes ND layout when reconstructing per-veccore sub-tiles.
