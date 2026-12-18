# A2A3 `TPipe` / `TPUSH` / `TPOP` User Guide

This guide summarizes how to use `TPipe`, `TPUSH`, and `TPOP` on A2A3 based on:

- `include/pto/npu/a2a3/TPush.hpp`
- `include/pto/npu/a2a3/TPop.hpp`
- `tests/npu/a2a3/src/st/testcase/tpushpop_cv*`
- `tests/npu/a2a3/src/st/testcase/tpushpop_vc*`

## Overview

On A2A3, `TPipe` is a cross-core FIFO abstraction between Cube and Vector.

- `TPUSH` is called by the producer side.
- `TPOP` is called by the consumer side.
- The FIFO payload lives in GM on A2A3.
- The consumer may also use a local double buffer for the popped tile.
- Cross-core handshaking uses FFTS sync and `wait_flag_dev()`, so the kernel must provide a valid FFTS base address.

There are two common directions:

- `Direction::DIR_C2V`: Cube produces, Vector consumes.
- `Direction::DIR_V2C`: Vector produces, Cube consumes.

There is also `Direction::DIR_V2C_CTRL` for control-signal style communication.

## Basic FIFO Model

The A2A3 `TPipe` template is:

```cpp
template <uint8_t FlagID, uint8_t DirType, uint32_t SlotSize, uint32_t SlotNum,
          uint32_t LocalSlotNum = 2, bool EN_UNIT_FLAG = false>
struct TPipe;
```

Meaning:

- `FlagID`: base sync flag ID used by producer/consumer handshake.
- `DirType`: communication direction.
- `SlotSize`: byte size of one FIFO slot in GM.
- `SlotNum`: FIFO depth in GM.
- `LocalSlotNum`: consumer local double-buffer depth, default `2`.
- `EN_UNIT_FLAG`: enables final-store unit flag path for supported cases.

Internally, `TPipe` owns:

- a GM slot buffer base
- a consumer local buffer base for `C2V`
- a consumer local buffer base for `V2C`
- producer state: `tileIndex`, `entryOffset`, enable/disable allocate/record
- consumer state: `tileIndex`, `entryOffset`, enable/disable wait/free

For A2A3, the producer writes into GM and the consumer loads back from GM.

## Required Initialization

### 1. Set FFTS base address

A2A3 cross-core FIFO sync depends on FFTS. Before using `TPipe`, set the FFTS base:

```cpp
set_ffts_base_addr((uint64_t)ffts_addr);
```

In the tests, the host gets this address with:

```cpp
uint64_t ffts{0};
uint32_t fftsLen{0};
rtGetC2cCtrlAddr(&ffts, &fftsLen);
```

If this is not set, `ffts_cross_core_sync()` / `wait_flag_dev()` will not synchronize correctly.

### 2. Allocate GM FIFO memory

For GM-backed FIFO payloads, host code must allocate:

```cpp
fifo_bytes = SlotNum * SlotSize
```

Examples from tests:

- `tpushpop_cv`: `fifoFileSize = 2 * 16 * 32 * sizeof(float)`
- `tpushpop_vc`: `fifoFileSize = 2 * 64 * N * sizeof(float)`

The GM pointer is passed into the pipe constructor.

### 3. Choose local consumer buffer bases

The popped tile may be assigned into local consumer memory.

Examples:

- `DIR_C2V` example uses local vec FIFO base `0x0`
- `DIR_V2C` example uses local cube-side mat FIFO base `0x20000`

The base address must not overlap other local tiles in the same core memory space.

## Producer/Consumer Lifecycle

### `TPUSH`

From `TPUSH_IMPL`:

1. `allocate()`: wait until producer has free FIFO space
2. `push(...)`: write current tile into GM slot
3. increment producer `tileIndex`
4. `record()`: signal consumer that data is ready

### `TPOP`

From `TPOP_IMPL`:

1. `wait()`: wait until producer has published data
2. `pop(...)`: load tile from GM slot into consumer tile/local buffer
3. increment consumer `tileIndex`
4. `free()`: signal producer that this slot can be reused

### `TFREE`

On A2A3, `TFREE_IMPL()` is a no-op in `TPop.hpp`.

That means:

- the normal free action already happens inside `TPOP`
- you should not expect a separate `TFREE` call to release FIFO state on A2A3

## Direction Semantics

### `DIR_C2V`

Use when Cube produces an `Acc` tile and Vector consumes a `Vec` tile.

Implementation behavior:

- producer side pushes with `pushAcc2GMFiFo()`
- consumer side pops with `popVecTileFromGMFiFo()`
- record path uses `ffts_cross_core_sync(PIPE_FIX, ...)`
- free path is issued by the Vector side on `PIPE_MTE2`

Typical testcase:

- `tpushpop_cv`

Typical dataflow:

1. Cube computes `TMATMUL(accTile, ...)`
2. Cube calls `TPUSH<MatPipe, AccTile, SplitAxis>(mPipe, accTile)`
3. Vector calls `TPOP<MatPipe, VecTileHalf, SplitAxis>(mPipe, vecTileHalf)`
4. Vector does `TADD` with bias and stores output

### `DIR_V2C`

Use when Vector produces a `Vec` tile and Cube consumes a `Mat` tile.

Implementation behavior:

- producer side pushes with `pushVec2GMFiFo()`
- consumer side pops with `popMatTileFromGMFiFo()`
- record path uses `ffts_cross_core_sync(PIPE_MTE3, ...)`
- free path is issued by the Cube side on `PIPE_MTE2`

Typical testcase:

- `tpushpop_vc`

Typical dataflow:

1. Vector loads quantized B, scale, offset
2. Vector dequantizes into a `Vec` tile
3. Vector calls `TPUSH<MatPipe, VecTileProd, SplitAxis>(mPipe, dequantTile)`
4. Cube calls `TPOP<MatPipe, PopTile, SplitAxis>(mPipe, bMatTile)`
5. Cube converts popped tile to `RightTile` and runs `TMATMUL`

## Slot Size Rules

`SlotSize` is in bytes and should describe the full FIFO slot payload in GM, not just one subcore fragment.

### In `tpushpop_cv`

The pipe is:

```cpp
using MatPipe = TPipe<FLAG_ID, Direction::DIR_C2V,
                      CASE_TILE_M * TILE_N * sizeof(OutT), FIFO_DEPTH>;
```

Why:

- Cube produces a full `AccTile` of shape `CASE_TILE_M x TILE_N`
- even when Vector later consumes split halves, the GM slot still stores the full logical tile

### In `tpushpop_vc`

The pipe is:

```cpp
using MatPipe = TPipe<FLAG_ID, Direction::DIR_V2C,
                      TILE_K * TILE_N * sizeof(OutT), FIFO_DEPTH>;
```

Why:

- Vector produces data that Cube later consumes as a full `TILE_K x TILE_N` mat tile
- split modes only affect which part each Vec subcore writes or reads, not the full slot size

## Split Modes

The testcases demonstrate three split modes:

- `TileSplitAxis::TILE_NO_SPLIT`
- `TileSplitAxis::TILE_UP_DOWN`
- `TileSplitAxis::TILE_LEFT_RIGHT`

### `TILE_NO_SPLIT`

One logical tile is transferred without row/column partitioning.

Observed in:

- `tpushpop_cv_nosplit`
- `tpushpop_vc_nosplit`

Use this when one consumer/producer side should handle the full tile.

### `TILE_UP_DOWN`

Split along rows.

Meaning:

- for `DIR_C2V`, Vector subcores consume upper/lower row blocks
- for `DIR_V2C`, Vector subcores produce upper/lower row blocks

Address behavior in A2A3 implementation:

- producer/consumer subcore offset is `subblockid * rows_per_half * cols * sizeof(T)`

Examples:

- `tpushpop_cv`: `VEC_M = CASE_TILE_M / 2`, `VEC_N = TILE_N`
- `tpushpop_vc`: `PROD_K = TILE_K / 2`, `PROD_N = TILE_N`

### `TILE_LEFT_RIGHT`

Split along columns.

Meaning:

- for `DIR_C2V`, Vector subcores consume left/right column blocks
- for `DIR_V2C`, Vector subcores produce left/right column blocks

Address behavior in A2A3 implementation:

- producer/consumer subcore offset is `subblockid * cols_per_half * sizeof(T)`

Examples:

- `tpushpop_cv`: `VEC_M = CASE_TILE_M`, `VEC_N = TILE_N / 2`
- `tpushpop_vc`: `PROD_K = TILE_K`, `PROD_N = TILE_N / 2`

## Memory Layout Expectations

### `DIR_C2V`: Cube `Acc` -> Vector `Vec`

Producer tile:

- usually `TileAcc<OutT, M, N, ...>`

Consumer tile:

- usually `Tile<TileType::Vec, OutT, vec_m, vec_n, BLayout::RowMajor, ...>`

The consumer local tile base is assigned by `TPOP` using:

```cpp
fifo.C2V_CONSUMER_BUF +
(tileIndex % LOCAL_SLOT_NUM) * ConsM * ConsN * sizeof(T)
```

### `DIR_V2C`: Vector `Vec` -> Cube `Mat`

Producer tile:

- usually `Tile<TileType::Vec, T, prod_m, prod_n, BLayout::RowMajor, ...>`

Consumer tile:

- usually `Tile<TileType::Mat, T, K, N, BLayout::ColMajor, ..., SLayout::RowMajor, 512>`

The consumer local tile base is assigned by `TPOP` using:

```cpp
fifo.V2C_CONSUMER_BUF +
(tileIndex % LOCAL_SLOT_NUM) * ConsM * ConsN * sizeof(T)
```

## Usage Pattern 1: Cube -> Vector (`tpushpop_cv`)

This testcase is the reference for Cube-produced matmul results consumed on Vector.

### Pipe declaration

```cpp
using AccTile = TileAcc<OutT, CASE_TILE_M, TILE_N, CASE_TILE_M, TILE_N>;
using VecTileHalf = Tile<TileType::Vec, OutT, VEC_M, VEC_N, BLayout::RowMajor, VEC_M, VEC_N>;
using MatPipe = TPipe<FLAG_ID, Direction::DIR_C2V, CASE_TILE_M * TILE_N * sizeof(OutT), FIFO_DEPTH>;
MatPipe mPipe((__gm__ void *)(uint64_t)fifoMem, 0x0, localFiFoBase);
```

### Producer side

```cpp
TMATMUL(accTile, aTile, bTile);
TPUSH<MatPipe, AccTile, SplitAxis>(mPipe, accTile);
```

### Consumer side

```cpp
TPOP<MatPipe, VecTileHalf, SplitAxis>(mPipe, vecTileHalf);
TLOAD(biasTile, globalBias);
TADD(outTile, vecTileHalf, biasTile);
TSTORE(globalOut, outTile);
```

Notes:

- `fifoMem` must be large enough for the full `AccTile` slots
- bias/output addressing changes with split mode
- `TILE_UP_DOWN` uses row offsets
- `TILE_LEFT_RIGHT` uses column offsets while keeping full row stride

## Usage Pattern 2: Vector -> Cube (`tpushpop_vc`)

This testcase is the reference for Vector-produced dequantized tiles consumed on Cube.

### Pipe declaration

```cpp
using VecTileProd = Tile<TileType::Vec, OutT, PROD_K, PROD_N, BLayout::RowMajor, PROD_K, PROD_N>;
using PopTile = Tile<TileType::Mat, OutT, ALIGNED_K, ALIGNED_N,
                     BLayout::ColMajor, TILE_K, TILE_N, SLayout::RowMajor, 512>;
using MatPipe = TPipe<FLAG_ID, Direction::DIR_V2C, TILE_K * TILE_N * sizeof(OutT), FIFO_DEPTH>;
MatPipe mPipe((__gm__ void *)fifoMem, 0x0, localFiFoBase);
```

### Producer side

```cpp
TLOAD(quantTile, globalQuantB);
TLOAD(scaleTile, globalScale);
TLOAD(offsetTile, globalOffset);
TDEQUANT(dequantTile, quantTile, scaleTile, offsetTile);
TPUSH<MatPipe, VecTileProd, SplitAxis>(mPipe, dequantTile);
```

### Consumer side

```cpp
TPOP<MatPipe, PopTile, SplitAxis>(mPipe, bMatTile);
TMOV(bTile, bMatTile);
TMATMUL(accTile, aTile, bTile);
```

Notes:

- `TILE_UP_DOWN` splits along K rows
- `TILE_LEFT_RIGHT` splits along N columns
- for left-right split, the global row stride stays `TILE_N`
- `int8` left-right tests use `N=64` so the half tile still satisfies alignment

## Host-Side Checklist

When writing a new A2A3 testcase with `TPipe`:

1. Allocate and pass FFTS base address from `rtGetC2cCtrlAddr`.
2. Allocate GM FIFO memory sized as `depth * slot_size`.
3. Choose `DIR_C2V` or `DIR_V2C` based on producer/consumer.
4. Choose `SlotSize` for the full logical tile in GM.
5. Choose `SplitAxis` based on whether you want row split, column split, or no split.
6. Make sure global tensor strides keep the full logical matrix width for left-right split cases.
7. Reserve non-overlapping local bases for consumer buffers and normal working tiles.

## Practical Rules

- Use `DIR_C2V` for Cube `Acc` -> Vector `Vec`.
- Use `DIR_V2C` for Vector `Vec` -> Cube `Mat`.
- On A2A3, `TPipe` payload transfer is GM-backed, not direct local-memory FIFO.
- `SlotSize` must match the full logical tile in bytes.
- Split mode changes subcore offsets, not the meaning of the full GM slot.
- `TPOP` already performs the load and consumer tile assignment.
- `TFREE` is effectively a no-op on A2A3; the release happens as part of `TPOP`.
- Always set FFTS base before using the pipe.

## Minimal Templates

### Cube -> Vector

```cpp
using AccTile = TileAcc<float, M, N, M, N>;
using VecTile = Tile<TileType::Vec, float, VecM, VecN, BLayout::RowMajor, VecM, VecN>;
using Pipe = TPipe<0, Direction::DIR_C2V, M * N * sizeof(float), 2>;

Pipe pipe((__gm__ void *)fifoMem, 0x0, 0x0);

// Cube
TPUSH<Pipe, AccTile, TileSplitAxis::TILE_UP_DOWN>(pipe, accTile);

// Vector
TPOP<Pipe, VecTile, TileSplitAxis::TILE_UP_DOWN>(pipe, vecTile);
```

### Vector -> Cube

```cpp
using VecTile = Tile<TileType::Vec, float, ProdK, ProdN, BLayout::RowMajor, ProdK, ProdN>;
using MatTile = Tile<TileType::Mat, float, K, N, BLayout::ColMajor, K, N, SLayout::RowMajor, 512>;
using Pipe = TPipe<0, Direction::DIR_V2C, K * N * sizeof(float), 2>;

Pipe pipe((__gm__ void *)fifoMem, 0x0, 0x20000);

// Vector
TPUSH<Pipe, VecTile, TileSplitAxis::TILE_UP_DOWN>(pipe, vecTile);

// Cube
TPOP<Pipe, MatTile, TileSplitAxis::TILE_UP_DOWN>(pipe, matTile);
```
