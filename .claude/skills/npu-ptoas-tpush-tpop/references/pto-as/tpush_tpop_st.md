---
name: pto-tpush-tpop-st
description: TPushPop ST development Process for PTO. Covers both A5 direct paths (VEC_FIFO/MAT_FIFO) and A2/A3 GM_FIFO paths. Provides data flow patterns, synchronization mechanisms, API usage, and common pitfalls for Cube-Vector coordination.
---

# TPushPop ST Development Process

> **Architecture reference**: For full ring buffer ISA design, slot allocation, and 1:1 vs 1:2 AIV modes, see [tpush_tpop_isa_design.md](tpush_tpop_isa_design.md). This document focuses on the ST implementation workflow.

## Overview

TPushPop ST enables coordinated data transfer between Cube and Vector cores through FIFO-based synchronization. This guide covers:

- **A2/A3 GM Path**: GM_FIFO with Global Memory as intermediate storage
- **A5 Direct Path**: VEC_FIFO (C2V) and MAT_FIFO (V2C) without GM intermediate
- **Synchronization**: Cross-core coordination via intra_block signals

## Architecture Comparison

| Feature | A2/A3 (GM_FIFO) | A5 (Direct Path) |
|---------|-----------------|------------------|
| Data Path | L0C → GM → UB/L1 | L0C → UB / UB → L1 |
| Transfer API | TSTORE + TLOAD | TMOV / TINSERT |
| FIFO Type | GM_FIFO | VEC_FIFO / MAT_FIFO |
| Consumer Pop | Loads from GM | No-op (data in place) |
| TFREE Behavior | Auto-called | Manual call required |
| Memory Usage | Uses GM buffer | Uses UB/L1 only |
| Latency | Higher | Lower |

## FIFO Types

### GM_FIFO (A2/A3)
- **Storage**: Global Memory
- **Producer**: Writes to GM via TSTORE
- **Consumer**: Loads from GM via TLOAD
- **Use Case**: A2/A3 architecture

### VEC_FIFO (A5 C2V)
- **Storage**: Unified Buffer (UB)
- **Producer**: Cube core writes via TMOV
- **Consumer**: Vector core reads directly from UB
- **Use Case**: A5 Cube-to-Vector transfer

### MAT_FIFO (A5 V2C)
- **Storage**: L1 (Cube local memory)
- **Producer**: Vector core writes via TINSERT
- **Consumer**: Cube core reads directly from L1
- **Use Case**: A5 Vector-to-Cube transfer

## Synchronization Operations

| Operation | Signal Pipe | Description |
|-----------|-------------|-------------|
| `TSTORE_C2GM` | PIPE_FIX (Cube) | Cube stores to GM |
| `TSTORE_V2GM` | PIPE_MTE3 (Vector) | Vector stores to GM |
| `TMOV_C2UB` | PIPE_FIX → PIPE_V | Cube writes to UB |
| `TINSERT_V2L1` | PIPE_MTE3 → PIPE_MTE1 | Vector writes to L1 |
| `TLOAD` | PIPE_MTE2 | Load from GM |

## Data Flow Patterns

### C2V (Cube-to-Vector)

#### A2/A3 GM Path (GM_FIFO)

```
Cube Core:
  L0C (accTile)
    ↓ TPUSH (TSTORE_C2GM via PIPE_FIX)
  GM (fifoMem)

Vector Core (×2):
  GM (fifoMem)
    ↓ TPOP (TLOAD via PIPE_MTE2)
  UB (vecTile)
    ↓ Vector ops → TSTORE → GM
```

**Key Points:**
- Producer: `TSyncOpType::TSTORE_C2GM`
- Consumer: `TSyncOpType::TLOAD`
- TPOP loads from GM to UB
- TFREE auto-called when `isFree=true`

#### A5 Direct Path (VEC_FIFO)

```
Cube Core:
  GM → L1 → L0A/L0B → TMATMUL → L0C (accTile)
    ↓ TPUSH (TMOV_C2UB via PIPE_FIX)
  UB (VEC_FIFO)

Vector Core (×2):
  UB (data already in place)
    ↓ TPOP (no-op)
  Vector ops (TADD, etc.) → TSTORE → GM
```

**Key Points:**
- Producer: `TSyncOpType::TMOV_C2UB`
- Consumer: `TSyncOpType::NONE`
- TPOP does nothing - data already in UB
- **Must call TFREE manually** after consuming

### V2C (Vector-to-Cube)

#### A2/A3 GM Path (GM_FIFO)

```
Vector Core (×2):
  UB (dequantTile, RowMajor)
    ↓ TPUSH (TSTORE_V2GM via PIPE_MTE3)
  GM (fifoMem)

Cube Core:
  GM (fifoMem)
    ↓ TPOP (TLOAD via PIPE_MTE2)
  L1 (bMatTile)
    ↓ TMOV → RightTile → TMATMUL → GM
```

**Key Points:**
- Producer: `TSyncOpType::TSTORE_V2GM`
- Consumer: `TSyncOpType::TLOAD`
- No ND→NZ conversion needed (GM handles layout)
- TPOP loads from GM to L1
- TFREE auto-called when `isFree=true`

#### A5 Direct Path (MAT_FIFO)

```
Vector Core (×2):
  GM → UB (dequantTile, RowMajor)
    ↓ TMOV (ND→NZ conversion)
  UB (dequantTileNZ, ColMajor NZ)
    ↓ TPUSH (TINSERT_V2L1 via PIPE_MTE3)
  L1 (MAT_FIFO)

Cube Core:
  L1 (data already in place)
    ↓ TPOP (no-op)
  TMOV → RightTile → TMATMUL → GM
```

**Key Points:**
- Producer: `TSyncOpType::TINSERT_V2L1`
- Consumer: `TSyncOpType::NONE`
- Requires ND→NZ conversion via TMOV
- TPOP does nothing - data already in L1
- **Must call TFREE manually** after consuming

## API Usage

### A2/A3 GM Path

#### TPipe Definition

```cpp
// C2V: Cube → Vector
using VecTile = Tile<TileType::Vec, float, VEC_M, TILE_N, BLayout::RowMajor, VEC_M, TILE_N>;
using AccTile = TileAcc<float, CASE_TILE_M, TILE_N, CASE_TILE_M, TILE_N>;

using MatPipe = TPipe<FLAG_ID, FIFOType::GM_FIFO, FIFO_DEPTH, FIFO_PERIOD, AccTile, VecTile>;

// V2C: Vector → Cube
using VecTileProd = Tile<TileType::Vec, float, HALF_TILE_K, TILE_N, BLayout::RowMajor, HALF_TILE_K, TILE_N>;
using MatTileCons = Tile<TileType::Mat, float, TILE_K, TILE_N, BLayout::ColMajor, TILE_K, TILE_N, SLayout::RowMajor, 512>;

using MatPipe = TPipe<FLAG_ID, FIFOType::GM_FIFO, FIFO_DEPTH, FIFO_PERIOD, VecTileProd, MatTileCons>;
```

#### Constructor with GM Memory

```cpp
// Allocate GM memory for FIFO (externally)
__gm__ float *fifoMem;

// For C2V: Consumer uses local UB
constexpr uint32_t localFiFoBase = 0x0;
MatPipe mPipe(fifoMem, localFiFoBase);

// For V2C: Consumer uses local L1
constexpr uint32_t localFiFoBase = 0x20000;
MatPipe mPipe(fifoMem, localFiFoBase);
```

#### Producer (A2/A3)

```cpp
// === Simplified - use defaults ===
// tile_id=0 (auto-incremented), isAllocate=true, isRecord=true
TPUSH(tile, mPipe);

// === Manual control - for finer synchronization ===
mPipe.prod.setTileId(tile_id, 0);
mPipe.prod.setAllocateStatus(tile_id >= FIFO_DEPTH);  // Startup protection: skip wait on first tiles
mPipe.prod.setRecordStatus(true);
TPUSH(tile, mPipe);
```

**Manual Control Parameters:**
- `setTileId(tile_id, 0)`: Set tile index (auto-incremented after TPUSH)
- `setAllocateStatus(tile_id >= FIFO_DEPTH)`: Skip waiting on first FIFO_DEPTH tiles (buffer initially empty)
- `setRecordStatus(true)`: Signal consumer that data is ready

#### Consumer (A2/A3)

```cpp
// === Simplified - use defaults ===
// tile_id=0 (auto-incremented), isWait=true, isFree=true
// Note: TFREE is auto-called when isFree=true and pop() returns true
TPOP(tile, mPipe);

// === Manual control - for finer synchronization ===
mPipe.cons.setTileId(tile_id, 0);
mPipe.cons.setWaitStatus(true);
mPipe.cons.setFreeStatus(tile_id + FIFO_DEPTH < NUM_TILES);
TPOP(tile, mPipe);
```

**Manual Control Parameters:**
- `setTileId(tile_id, 0)`: Set tile index (auto-incremented after TPOP)
- `setWaitStatus(true)`: Wait for producer's ready signal
- `setFreeStatus(tile_id + FIFO_DEPTH < NUM_TILES)`: Signal free to producer after last tile

### A5 Direct Path

#### TPipe Definition

```cpp
// C2V: Cube → Vector
using VecTileHalf = Tile<TileType::Vec, float, VEC_M, TILE_N, BLayout::RowMajor, VEC_M, TILE_N>;
using AccTile = TileAcc<float, CASE_TILE_M, TILE_N, CASE_TILE_M, TILE_N>;

using MatPipe = TPipe<
    FLAG_ID,                        // Flag ID
    FIFOType::VEC_FIFO,             // FIFO type
    FIFO_DEPTH,                     // FIFO depth (e.g., 2 for double buffer)
    FIFO_PERIOD,                    // Sync period (usually 1)
    AccTile,                        // Producer tile
    VecTileHalf,                    // Consumer tile
    TSyncOpType::TMOV_C2UB,         // Producer op
    TSyncOpType::NONE,              // Consumer op
    VecCubeRatio::V2C1_VECS         // Vector:Cube ratio
>;

// V2C: Vector → Cube
using VecTileNZ = Tile<TileType::Vec, float, HALF_TILE_K, TILE_N,
                       BLayout::ColMajor, HALF_TILE_K, TILE_N, SLayout::RowMajor, 512>;
using MatTileCons = Tile<TileType::Mat, float, TILE_K, TILE_N,
                         BLayout::ColMajor, TILE_K, TILE_N, SLayout::RowMajor, 512>;

using MatPipe = TPipe<
    FLAG_ID,                        // Flag ID
    FIFOType::MAT_FIFO,             // FIFO type
    FIFO_DEPTH,                     // FIFO depth
    FIFO_PERIOD,                    // Sync period
    VecTileNZ,                      // Producer tile (NZ format)
    MatTileCons,                    // Consumer tile
    TSyncOpType::TINSERT_V2L1,      // Producer op
    TSyncOpType::NONE,              // Consumer op
    VecCubeRatio::V2C1_VECS         // Vector:Cube ratio
>;
```

#### FIFO Memory Allocation

**Key Concept:** TPush/TPop internally handles FIFO depth. You only need to:
1. Provide a single tile type (not an array)
2. Pass the base address for the FIFO memory region
3. Ensure the memory region has enough space for `FIFO_DEPTH × tileSize`

```cpp
// C2V: Single tile with base address
VecTileHalf vecFifoTile;
MatPipe mPipe((uint32_t)0x0);  // Base address in UB

// V2C: Single tile with base address
MatTileCons matFifoTile;
MatPipe mPipe((uint32_t)0x10000);  // Base address in L1
```

**Memory Requirements:**
- Base address region must accommodate `FIFO_DEPTH × tileSize` bytes
- TPush/TPop calculates internal offset: `tile_id % fifoDepth × tileSize`
- No need to manage FIFO slot selection manually

#### Producer (A5)

```cpp
// Use defaults (tile_id=0, isAllocate=true, isRecord=true)
// tile_id auto-incremented after each TPUSH
TPUSH(tile, mPipe);
```

#### Consumer (A5)

```cpp
// TPOP does nothing for direct path - data already in UB/L1
// TPush/TPop handles FIFO slot selection internally
TPOP(tile, mPipe);

// Process data with the tile...

// MUST manually free the FIFO after consuming
// (pop() returns false for direct path, so TFREE is not auto-called)
if (tile_id + FIFO_DEPTH < NUM_TILES) {
    TFREE(mPipe);
}
```

## Synchronization Mechanism

### Signal Flow

```
Producer                          Consumer
   │                                 │
   │  allocate()                     │
   │  ←── wait flag_id+1 ────────────│  (wait for free signal)
   │                                 │
   │  push() + record()              │
   │  ─── set flag_id ─────────────→│  (signal ready)
   │                                 │
   │                                 │  wait()
   │                                 │  (wait for ready)
   │                                 │
   │                                 │  pop()
   │                                 │
   │                                 │  free() / TFREE()
   │  ←── set flag_id+1 ────────────│  (signal free)
   │                                 │
```

### Flag ID Rules

| Flag | Purpose | Sender | Waiter |
|------|---------|--------|--------|
| `flag_id` | Ready signal | Producer | Consumer |
| `flag_id + 1` | Free signal | Consumer | Producer |
| `flag_id + 16` | VC1 Ready | Producer | Consumer |
| `flag_id + 17` | VC1 Free | Consumer | Producer |

### Pipe Mapping for Cross-Core

| Producer Pipe | Consumer Pipe | Architecture |
|---------------|---------------|--------------|
| PIPE_FIX | PIPE_MTE2 | A2/A3 C2V GM |
| PIPE_MTE3 | PIPE_MTE2 | A2/A3 V2C GM |
| PIPE_FIX | PIPE_V | A5 C2V |
| PIPE_MTE3 | PIPE_MTE1 | A5 V2C |

## Common Issues and Solutions

### Issue 1: Do I need setEntryOffset on consumer side?

**Answer: No.** For direct paths (VEC_FIFO/MAT_FIFO), TPOP does nothing. The `entryOffset` is only used by the producer side's `subblock_base_rows` calculation.

### Issue 2: How to handle FIFO tile dimensions?

**Answer:**
- **VEC_FIFO (C2V)**: Producer and Consumer tiles have same dimensions
- **MAT_FIFO (V2C)**:
  - Producer: `VecTileNZ [HALF_TILE_K × TILE_N]` (per Vector Core)
  - Consumer: `MatTileCons [TILE_K × TILE_N]` (full L1 tile)
  - Split M mode auto-handles dual-core merge

### Issue 3: Does TMOV ND→NZ transpose the matrix?

**Answer: No.** `TMovToVecNd2Nz` only changes memory layout (RowMajor → ColMajor NZ), preserving `[row, col]` semantics. Dimensions stay the same.

### Issue 4: When should I use manual control instead of defaults?

**Answer:** Use manual control when you need:
- **Startup protection**: `setAllocateStatus(tile_id >= FIFO_DEPTH)` skips waiting on first tiles (buffer initially empty)
- **Sparse synchronization**: Control when to wait/signal for performance optimization
- **Custom tile indexing**: Reset or skip specific tile indices

### Issue 5: How to handle dual Vector Cores?

**Answer:**
- Use `VecCubeRatio::V2C1_VECS` ratio
- Split M or Split N mode auto-enabled
- `get_subblockid()` returns current Vector Core ID (0 or 1)
- `subblock_base_rows = VecM * get_subblockid()` calculates offset

### Issue 6: Why does A2/A3 need localFiFoBase?

**Answer:** GM_FIFO uses GM for storage, but consumer tiles need a local UB/L1 address. `localFiFoBase` specifies where TLOAD loads the data to.

### Issue 7: Do I need an array of tiles for FIFO_DEPTH > 1?

**Answer: No.** TPush/TPop internally handles FIFO slot management:
- Create a single tile (not an array)
- Pass the base address to TPipe constructor
- TPush calculates: `entryBase = (tile_id % fifoDepth) × tileSize`
- Memory region at base address must have `fifoDepth × tileSize` bytes

## Key Files

| File | Description |
|------|-------------|
| `include/pto/npu/a2a3/TPush.hpp` | A2/A3 TPush implementation |
| `include/pto/npu/a5/TPush.hpp` | A5 TPush implementation |
| `include/pto/npu/a5/TPop.hpp` | A5 TPop implementation |
| `include/pto/npu/a5/TMov.hpp` | TMOV (includes ND→NZ) |
| `include/pto/npu/a5/custom/TInsertCustom.hpp` | TINSERT implementation |
| `include/pto/common/fifo.hpp` | FIFO type definitions |

## Test Examples

| Example | Path |
|---------|------|
| A2/A3 C2V TPushPop | `tests/npu/a2a3/src/st/testcase/tpushpop_cv/` |
| A2/A3 V2C TPushPop | `tests/npu/a2a3/src/st/testcase/tpushpop_vc/` |
| A5 C2V TPushPop | `tests/npu/a5/src/st/testcase/tpushpop_cv/` |
| A5 V2C TPushPop | `tests/npu/a5/src/st/testcase/tpushpop_vc/` |
| TMOV ND→NZ | `tests/npu/a5/src/st/testcase/tmov_ub2l1/` |

## Quick Reference

### Default Values (A2/A3 and A5)

Both architectures use the same default values:

#### Producer Defaults
```cpp
tile_id = 0        // Auto-incremented after TPUSH
isAllocate = true  // Auto-wait for free signal
isRecord = true    // Auto-signal ready
```

#### Consumer Defaults
```cpp
tile_id = 0        // Auto-incremented after TPOP
isWait = true      // Auto-wait for ready signal
isFree = true      // Auto-free enabled
```

### Key Difference: TFREE Behavior

| Architecture | pop() Returns | TFREE Behavior |
|--------------|---------------|----------------|
| A2/A3 GM_FIFO | `true` | Auto-called when `isFree=true` |
| A5 Direct Path | `false` | **Must call TFREE() manually** |

### Manual Control (Both Architectures)

For finer synchronization control:

```cpp
// Producer - manual control
mPipe.prod.setTileId(tile_id, 0);
mPipe.prod.setAllocateStatus(tile_id >= FIFO_DEPTH);  // Startup protection
mPipe.prod.setRecordStatus(true);
TPUSH(tile, mPipe);

// Consumer - manual control
mPipe.cons.setTileId(tile_id, 0);
mPipe.cons.setWaitStatus(true);
mPipe.cons.setFreeStatus(tile_id + FIFO_DEPTH < NUM_TILES);
TPOP(tile, mPipe);
```

**Startup Protection Explained:**
- `setAllocateStatus(tile_id >= FIFO_DEPTH)` prevents waiting on first `FIFO_DEPTH` tiles
- First tiles can proceed immediately because buffer is initially empty
- After `FIFO_DEPTH` tiles, producer must wait for consumer to free the buffer

## Environment Compatibility

**Current Environment**: A5/A3 servers, CANN 8.5.0

Always verify API/method compatibility with the target environment.