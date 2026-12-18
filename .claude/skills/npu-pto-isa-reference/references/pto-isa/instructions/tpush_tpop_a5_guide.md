<!--
Copyright (c) 2025 Huawei Technologies Co., Ltd.
This program is free software, you can redistribute it and/or modify it under the terms and conditions of
CANN Open Software License Agreement Version 2.0 (the "License").
Please refer to the License for details. You may not use this file except in compliance with the License.
THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
See LICENSE in the root of the software repository for the full text of the License.
-->

# TPUSH / TPOP / TFREE Usage Guide (A5)

This document summarizes how to use `TPUSH`, `TPOP`, and `TFREE` on the A5 AI Core, based on the
`tpushpop_cv` (Cube → Vector) and `tpushpop_vc` (Vector → Cube) test cases.

---

## 1. Overview

`TPUSH` / `TPOP` / `TFREE` implement a **hardware FIFO** (ring buffer) between the Cube engine and
Vector engine of an A5 AI Core. One side **produces** data into the FIFO and the other side
**consumes** it.

| Instruction | Who calls it | What it does |
|-------------|-------------|--------------|
| `TPUSH`     | Producer    | Writes a tile into the next FIFO slot and signals the consumer |
| `TPOP`      | Consumer    | Waits for data and reads the tile from the FIFO slot |
| `TFREE`     | Consumer    | Releases the FIFO slot so the producer can reuse it |

---

## 2. TPipe — the FIFO object

```cpp
#include <pto/common/fifo.hpp>

using MyPipe = TPipe<
    FlagID,          // uint8_t  – intra-block flag base ID (e.g. 0)
    Direction,       // uint8_t  – communication direction (see §2.1)
    SlotSize,        // uint32_t – bytes per FIFO slot = TileSize in bytes
    SlotNum,         // uint32_t – number of FIFO slots (FIFO depth, typically 2)
    LocalSlotNum,    // uint32_t – local slot count (default = 2)
    EN_UNIT_FLAG     // bool     – enable unit-flag mode (default = false)
>;

// Construct with global-memory buffer, C2V consumer base, V2C consumer base
MyPipe pipe((__gm__ void *)gmBuffer, c2vConsBase, v2cConsBase);
```

### 2.1 Direction values

| Direction constant      | Value | Meaning |
|------------------------|-------|---------|
| `Direction::DIR_C2V`   | 1     | Cube is producer → Vector is consumer |
| `Direction::DIR_V2C`   | 2     | Vector is producer → Cube is consumer |
| `Direction::DIR_BOTH`  | 3     | Bidirectional (MAT-FIFO) |
| `Direction::DIR_C2V_GM`| 5     | C2V via Global Memory |
| `Direction::DIR_V2C_GM`| 6     | V2C via Global Memory |

### 2.2 Slot size

`SlotSize` must equal the **total byte size of one full consumer tile**:

```cpp
// C2V: consumer tile is VecTileHalf (VEC_M × VEC_N × sizeof(OutT))
constexpr uint32_t SLOT_SIZE = sizeof(OutT) * VEC_M * VEC_N;

// V2C: consumer tile is the assembled Mat tile (TILE_K × TILE_N × sizeof(OutT))
constexpr uint32_t SLOT_SIZE = TILE_K * TILE_N * sizeof(OutT);
```

### 2.3 Constructor arguments

| Argument        | C2V (`DIR_C2V`)             | V2C (`DIR_V2C`)             |
|-----------------|-----------------------------|-----------------------------|
| `gmBuffer`      | Not used (pass `0x0`)       | Not used (pass `0x0`)       |
| `c2vConsBase`   | UB base address for Vec consumer | Not used (pass `0x0`)  |
| `v2cConsBase`   | Not used (pass `0x0`)       | L1 base address for Cube consumer (e.g. `0x10000`) |

---

## 3. TileSplitAxis

When two vector cores share a single logical tile, the split axis determines how the tile is
partitioned:

| Enum                             | Split dimension | Who gets what |
|----------------------------------|-----------------|---------------|
| `TileSplitAxis::TILE_NO_SPLIT`   | No split        | Single core handles the whole tile |
| `TileSplitAxis::TILE_UP_DOWN`    | Rows            | Vec0 gets top half, Vec1 gets bottom half |
| `TileSplitAxis::TILE_LEFT_RIGHT` | Columns         | Vec0 gets left half, Vec1 gets right half |

The `SplitAxis` template parameter is passed to `TPUSH`, `TPOP`, and `TFREE` and controls how
the internal ring buffer assembles / disassembles the tile between the two cores.

---

## 4. Tile Type Requirements

### 4.1 C2V (Cube → Vector): `DIR_C2V`

| Side        | Tile type for TPUSH/TPOP | Layout |
|-------------|--------------------------|--------|
| **Cube (producer)** | `TileAcc<OutT, M, N>` (accumulator result) | `BLayout::ColMajor, SLayout::RowMajor` |
| **Vector (consumer)** | `Tile<TileType::Vec, OutT, ConsM, ConsN, BLayout::RowMajor, ConsM, ConsN>` | Row-major ND |

The library internally converts the Acc tile into a Vec tile using `TMOV_IMPL` with the
appropriate `AccToVecMode` (`DualModeSplitM` for `TILE_UP_DOWN`, `DualModeSplitN` for
`TILE_LEFT_RIGHT`). The consumer tile dimensions depend on `SplitAxis`:

```
TILE_UP_DOWN:    ConsM = ProdM / 2,  ConsN = ProdN
TILE_LEFT_RIGHT: ConsM = ProdM,      ConsN = ProdN / 2
```

### 4.2 V2C (Vector → Cube): `DIR_V2C`

| Side        | Tile type for TPUSH/TPOP | Layout |
|-------------|--------------------------|--------|
| **Vector (producer)** | `Tile<TileType::Vec, OutT, PROD_K, PROD_N, BLayout::ColMajor, PROD_K, PROD_N, SLayout::RowMajor, 512>` | NZ fractal |
| **Cube (consumer)** | `PopTile = Tile<TileType::Mat, OutT, ALIGNED_K, ALIGNED_N, BLayout::ColMajor, TILE_K, TILE_N, SLayout::RowMajor, 512>` | NZ fractal, **aligned outer dims** |

The library internally uses `TINSERT_IMPL<NZ>` to assemble partial vector tiles into the full
L1 Mat tile. The consumer tile must use **aligned outer dimensions** (`ALIGNED_K`, `ALIGNED_N`)
computed as:

```cpp
constexpr uint32_t blockAlign = C0_SIZE_BYTE / sizeof(InT);  // e.g. 32/4 = 8 for float
constexpr uint32_t ALIGNED_K  = CeilAlign(TILE_K, blockAlign);
constexpr uint32_t ALIGNED_N  = CeilAlign(TILE_N, blockAlign);

using PopTile = Tile<TileType::Mat, OutT,
    ALIGNED_K, ALIGNED_N,       // outer (aligned) dimensions
    BLayout::ColMajor,
    TILE_K, TILE_N,              // inner (valid) dimensions
    SLayout::RowMajor, 512>;
```

> **Important:** Use `PopTile` (aligned outer dims) for TPOP, **not** `MatTileCons`
> (which has equal inner and outer dims). Using an unaligned consumer tile will cause a
> `TMOV` layout mismatch error when moving the popped tile into a `TileRight` for `TMATMUL`.

#### Producer tile dimensions (V2C)

Each vector core pushes a sub-tile. The pushed tile size depends on `SplitAxis`:

```
TILE_UP_DOWN:    PROD_K = TILE_K / VEC_CORES,  PROD_N = TILE_N
TILE_LEFT_RIGHT: PROD_K = TILE_K,               PROD_N = TILE_N / VEC_CORES
```

---

## 5. Alignment Constraints for Producer Tiles (V2C)

For the vector-side `QuantTile` / `VecTileNZ` (producer tiles in NZ or ND format), the
following 32-byte alignment rule applies:

| Layout | Requirement |
|--------|-------------|
| `BLayout::RowMajor`, `SLayout::NoneBox` | `Cols × sizeof(T) % 32 == 0` |
| `BLayout::ColMajor`, `SLayout::NoneBox` | `Rows × sizeof(T) % 32 == 0` |
| Any `SLayout != NoneBox` (NZ fractal)   | `Cols % InnerCols == 0` and `Rows % InnerRows == 0` |

**Consequence for `TILE_LEFT_RIGHT` with small element types:**

With `TILE_N = 32` and `TILE_LEFT_RIGHT`, `PROD_N = 16`. For `int8_t` (1 byte):
`16 × 1 = 16 bytes` — **fails** the 32-byte alignment.
For `int16_t` (2 bytes): `16 × 2 = 32 bytes` — **passes**.

**Solution:** For `int8_t` with `TILE_LEFT_RIGHT`, use `N = 64` so that `PROD_N = 32`
and `32 × 1 = 32 bytes` satisfies the alignment constraint.

---

## 6. Instruction Signatures

```cpp
// TPUSH — producer pushes one tile into the FIFO
template <typename Pipe, typename TileProd, TileSplitAxis Split>
void TPUSH(Pipe &pipe, TileProd &tile);

// TPOP — consumer pops one tile from the FIFO
template <typename Pipe, typename TileCons, TileSplitAxis Split>
void TPOP(Pipe &pipe, TileCons &tile);

// TFREE — consumer releases the FIFO slot after use
template <typename Pipe, TileSplitAxis Split>
void TFREE(Pipe &pipe);
```

- `Pipe`      — the `TPipe<...>` type (must match between producer and consumer)
- `TileProd`  — producer tile type (`TileAcc` for C2V; `VecTileNZ` for V2C)
- `TileCons`  — consumer tile type (`VecTile` for C2V; `PopTile` for V2C)
- `Split`     — `TileSplitAxis::TILE_NO_SPLIT`, `TILE_UP_DOWN`, or `TILE_LEFT_RIGHT`

---

## 7. Complete Patterns

### 7.1 C2V Pattern (Cube → Vector)

```cpp
// ── Shared type definitions ─────────────────────────────────────────────────
using AccTile     = TileAcc<OutT, CASE_TILE_M, TILE_N, CASE_TILE_M, TILE_N>;
using VecTileHalf = Tile<TileType::Vec, OutT, VEC_M, VEC_N, BLayout::RowMajor, VEC_M, VEC_N>;

using MatPipe = TPipe<FLAG_ID, Direction::DIR_C2V,
                      sizeof(OutT) * VEC_M * VEC_N, FIFO_DEPTH>;
MatPipe mPipe((__gm__ void *)0x0, /*c2vConsBase=*/0x0, /*v2cConsBase=*/0x0);

VecTileHalf vecFifoTile;   // consumer tile — declared before the DAV_VEC block

// ── Cube side (producer) ─────────────────────────────────────────────────────
if constexpr (DAV_CUBE) {
    AccTile accTile;
    TASSIGN(accTile, 0x0);
    // ... TLOAD / TMOV / TMATMUL ...

    // Push Acc tile into FIFO; library splits it for Vec consumers
    TPUSH<MatPipe, AccTile, SplitAxis>(mPipe, accTile);
}

// ── Vector side (consumer) ───────────────────────────────────────────────────
if constexpr (DAV_VEC) {
    TASSIGN(vecFifoTile, /*ubAddress=*/0x0);

    // Pop the half-tile assigned to this subblock
    TPOP<MatPipe, VecTileHalf, SplitAxis>(mPipe, vecFifoTile);

    // ... compute with vecFifoTile (e.g. TADD) ...

    // Release the FIFO slot for reuse
    TFREE<MatPipe, SplitAxis>(mPipe);
}
```

**Global memory offset for TILE_LEFT_RIGHT (Vec consumer):**
```cpp
size_t offset;
if constexpr (SplitAxis == TileSplitAxis::TILE_UP_DOWN) {
    offset = (m_tile * CASE_TILE_M + subBlockIdx * VEC_M) * TILE_N;
} else { // TILE_LEFT_RIGHT
    offset = m_tile * CASE_TILE_M * TILE_N + subBlockIdx * VEC_N;
}
```

---

### 7.2 V2C Pattern (Vector → Cube)

```cpp
// ── Shared type definitions ─────────────────────────────────────────────────
using VecTileNZ = Tile<TileType::Vec, OutT,
    PROD_K, PROD_N, BLayout::ColMajor, PROD_K, PROD_N, SLayout::RowMajor, 512>;

constexpr uint32_t blockAlign = C0_SIZE_BYTE / sizeof(InT);
constexpr uint32_t ALIGNED_K  = CeilAlign(TILE_K, blockAlign);
constexpr uint32_t ALIGNED_N  = CeilAlign(TILE_N, blockAlign);

using PopTile = Tile<TileType::Mat, OutT,
    ALIGNED_K, ALIGNED_N,          // aligned outer dims (required for TMOV → RightTile)
    BLayout::ColMajor,
    TILE_K, TILE_N,                 // valid inner dims
    SLayout::RowMajor, 512>;

using MatPipe = TPipe<FLAG_ID, Direction::DIR_V2C,
                      TILE_K * TILE_N * sizeof(OutT), FIFO_DEPTH>;
MatPipe mPipe((__gm__ void *)0x0, /*c2vConsBase=*/0x0, /*v2cConsBase=*/0x10000);

// ── Vector side (producer) ───────────────────────────────────────────────────
if constexpr (DAV_VEC) {
    VecTileNZ dequantTileNZ;
    TASSIGN(dequantTileNZ, 0x18000);
    // ... TLOAD / TDEQUANT / TMOV(dequantTileNZ, dequantTile) ...

    // Push NZ tile into FIFO; library calls TINSERT_IMPL<NZ> to assemble Mat tile
    TPUSH<MatPipe, VecTileNZ, SplitAxis>(mPipe, dequantTileNZ);
}

// ── Cube side (consumer) ─────────────────────────────────────────────────────
if constexpr (DAV_CUBE) {
    PopTile matFifoTile;       // must be declared inside DAV_CUBE (after PopTile type is defined)
    RightTile bTile;
    TASSIGN(bTile, 0x0);

    // Pop the assembled Mat tile from FIFO
    TPOP<MatPipe, PopTile, SplitAxis>(mPipe, matFifoTile);

    // Convert to RightTile for TMATMUL (TExtractToB handles NZ transposition)
    TMOV(bTile, matFifoTile);

    // Release the FIFO slot
    TFREE<MatPipe, SplitAxis>(mPipe);

    // ... TMATMUL(accTile, aTile, bTile) ...
}
```

**Global memory offset for TILE_LEFT_RIGHT (Vec producer):**
```cpp
size_t quantBOffset;
if constexpr (SplitAxis == TileSplitAxis::TILE_UP_DOWN) {
    quantBOffset = (k_tile * TILE_K + subBlockIdx * PROD_K) * TILE_N;
} else { // TILE_LEFT_RIGHT: same K rows, different column range
    quantBOffset = k_tile * TILE_K * TILE_N + subBlockIdx * PROD_N;
}
```

---

## 8. Synchronization Summary

### C2V flag pattern

```
Cube (producer)          Vector (consumer)
────────────────         ─────────────────
set_flag(PIPE_M, PIPE_FIX, EVENT_ID0)
wait_flag(PIPE_M, PIPE_FIX, EVENT_ID0)
TPUSH → set_intra_block(PIPE_FIX, FlagID)
                         set_intra_block(PIPE_FIX, FlagID)   ← signals "slot free" back
TPOP ← wait_intra_block(PIPE_FIX, FlagID)
                         TPOP receives data
                         TFREE → set_intra_block(PIPE_FIX, FlagID+1)
TPUSH.allocate ← wait_intra_block(PIPE_FIX, FlagID+1)       ← Cube waits for both Vec0/Vec1
```

### V2C flag pattern

```
Vector (producer)        Cube (consumer)
─────────────────        ───────────────
set_flag(PIPE_V, PIPE_MTE3, EVENT_ID0)
wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID0)
TPUSH → set_intra_block(PIPE_MTE3, FlagID)
                         TPOP ← wait_intra_block(PIPE_MTE3, FlagID)
                         TPOP receives data
                         TFREE → set_intra_block(PIPE_MTE3, FlagID+1)
TPUSH.allocate ← wait_intra_block(PIPE_MTE3, FlagID+1)
```

---

## 9. Common Pitfalls

| Pitfall | Symptom | Fix |
|---------|---------|-----|
| Using `MatTileCons` (equal inner/outer dims) instead of `PopTile` (aligned outer dims) for TPOP in V2C | `TMOV(bTile, matFifoTile)` link / compile error with mismatched layouts | Always use `PopTile` with `ALIGNED_K`/`ALIGNED_N` outer dims |
| Declaring `PopTile matFifoTile` before the `using PopTile = ...` type alias | `unknown type name 'PopTile'` | Move the variable declaration to inside the `if constexpr (DAV_CUBE)` block, after all type aliases |
| `int8_t` producer tile with `TILE_LEFT_RIGHT` and `TILE_N = 32` | `static_assert: Cols * sizeof(T) % 32 != 0` | Use `N ≥ 64` so `PROD_N = 32` and `32 × sizeof(int8_t) = 32 bytes` |
| Forgetting `TFREE` after `TPOP` | Ring buffer stalls: producer never gets its slot back | Always call `TFREE<Pipe, SplitAxis>(pipe)` after consuming the tile |
| Wrong `FlagID` offset | Silent data corruption or deadlock | Use `FlagID = 0` and leave at least 2 flag IDs free per pipe (the library uses `FlagID` and `FlagID + 1`). Reserve additional `FlagID + 16` for the second vector core in split modes. |
| `c2vConsBase` and `v2cConsBase` addressing overlap | Tile data corruption | `c2vConsBase` addresses UB (vector-side), `v2cConsBase` addresses L1 (cube-side); they are in different address spaces and can both start at 0 in their respective spaces, **or** can be distinct offsets within the same address space if the hardware maps them together. |

---

## 10. Quick Reference

```cpp
// C2V: Cube pushes AccTile → Vec pops VecTile
TPUSH<MatPipe, AccTile,     SplitAxis>(mPipe, accTile);
TPOP <MatPipe, VecTileHalf, SplitAxis>(mPipe, vecFifoTile);
TFREE<MatPipe,              SplitAxis>(mPipe);

// V2C: Vec pushes VecTileNZ → Cube pops PopTile (aligned Mat tile)
TPUSH<MatPipe, VecTileNZ, SplitAxis>(mPipe, dequantTileNZ);
TPOP <MatPipe, PopTile,   SplitAxis>(mPipe, matFifoTile);
TFREE<MatPipe,            SplitAxis>(mPipe);
// After TPOP, move to RightTile for TMATMUL:
TMOV(bTile, matFifoTile);  // TExtractToB handles the NZ layout transposition
```
