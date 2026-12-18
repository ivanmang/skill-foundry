# ExpandMixedKernel Pass

Expands mixed InCore functions into properly separated AIC (Cube) and AIV (Vector) kernel functions with TPUSH/TPOP-based inter-core data communication.

## Overview

After the `OutlineIncoreScopes` pass, InCore functions may contain a mixture of orchestration-level operations (scalar reads, sub-tensor views, control flow) and compute-level operations (matmul, element-wise arithmetic, reductions). These are called **mixed InCore functions**. They can arise from:

1. **`pl.auto_incore()` scope** — the automatic chunked-loop splitting + interchange + outlining pipeline produces mixed functions where data access and compute coexist.
2. **Manually written mixed InCore functions** — users may directly write InCore functions that combine orchestration and compute logic.

The `ExpandMixedKernel` pass runs **after `OutlineIncoreScopes`** and transforms these mixed InCore functions into separate AIC and AIV kernel functions connected by `tpush_to_aiv` / `tpush_to_aic` / `tpop_from_aic` / `tpop_from_aiv` instructions.

## Key Concepts

### IR Node Coloring

| Color | Meaning | Examples |
|---|---|---|
| **WHITE** | Shared infrastructure | `pl.parallel`, `pl.range`, constants, loop indices |
| **GREEN** | AIV (Vector core) | `tensor.view`, `tensor.read`, element-wise ops (`pl.sub`, `pl.mul`, `pl.exp`, `pl.row_max`, `pl.row_sum`) |
| **RED** | AIC (Cube core) | `tensor.matmul`, Cube-specific compute |

### InCoreFunctionGroup

New IR hierarchy node representing co-scheduled AIC + AIV kernels:

```
InCoreFunctionGroup
├── Function (type=InCore, core=AIC)     — Cube kernel
└── Function (type=InCore, core=AIV)     — Vector kernel (parameterized by AIV_IDX)
```

### Algorithm Steps

1. **Color IR nodes** (WHITE/GREEN/RED)
2. **Identify mixed kernels** (has both GREEN and RED)
3. **Create InCoreFunctionGroup** and duplicate into AIC/AIV kernels
4. **Insert pipe initialization** (`aic_initialize_pipe`, `aiv_initialize_pipe`)
5. **Insert TPUSH/TPOP at cross-color boundaries**
6. **Prune by color** (remove GREEN from AIC, RED from AIV)
7. **Dead code elimination**
8. **AIV dual-core split** (AIV_IDX = 0, 1)
9. **Output** expanded group

### AIV Split Decision (Correctness-First)

For each tensor, collect forbidden axes from reduction ops:

| Operation | Reduction Axis | Splittable Axes |
|---|---|---|
| `pl.row_max`, `pl.row_sum` | Last axis | All except last |
| Element-wise (`pl.sub`, `pl.mul`, `pl.exp`) | None | Any axis |
| Data access (`tensor.view`, `tensor.read`) | None | Any axis |

**If no safe split axis:** Use AIV_IDX predication (only AIV_IDX=0 executes).

### SPMD Kernel Launch

| DSL API | IR Instruction | Expansion |
|---|---|---|
| `pl.call(func, args)` | `call @func(args)` | 1 kernel |
| `pl.call_group(group, args)` | `call_group @group(args)` | 1 AIC + 2 AIV |
| `pl.call_spmd(func, args, spmd_size=N)` | `call_spmd_function` | N kernels |
| `pl.call_spmd_group(group, args, spmd_size=N)` | `call_spmd_group` | N × (1 AIC + 2 AIV) |

SPMD functions have `spmd_idx` and `spmd_size` as first two arguments (runtime ABI convention).

---

## Real-World Reference: PTO FA Performance Kernel

The `kernels/manual/a2a3/flash_atten/fa_performance_kernel.cpp` in pto-isa demonstrates a **manually written** AIC/AIV split kernel that the ExpandMixedKernel pass should generate automatically.

### Pipeline Structure

```
┌─────────────────────────────────────────────────────────────────────┐
│                    Flash Attention Pipeline                         │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  ┌──────────┐    qk_tile_fifo    ┌──────────┐    p_tile_fifo       │
│  │ QK Stage │ ───────────────► │ P Stage  │ ───────────────►      │
│  │  (CUBE)  │                   │  (VEC)   │                        │
│  │ matmul   │                   │ softmax  │                        │
│  │ Q × K^T  │                   │ row_max  │                        │
│  └──────────┘                   │ row_sum  │                        │
│       │                          │ exp      │                        │
│       │                          └──────────┘                        │
│       │                               │                              │
│       │                               │ exp_max_ififo               │
│       │                               ▼                              │
│       │                          ┌──────────┐    pv_tile_fifo       │
│       │                          │ PV Stage │ ───────────────►      │
│       │                          │  (CUBE)  │                        │
│       │                          │ matmul   │                        │
│       │                          │ P × V    │                        │
│       │                          └──────────┘                        │
│       │                               │                              │
│       │                               ▼                              │
│       │                          ┌──────────┐                        │
│       └─────────────────────────►│ GU Stage │ ──────► o_out         │
│                                  │  (VEC)   │                        │
│                                  │ rescale  │                        │
│                                  │ update   │                        │
│                                  └──────────┘                        │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

### Cross-Core Synchronization (TSync_Custom)

The kernel uses `TSync_Custom<ProducerOp, ConsumerOp>` for flag-based synchronization:

```cpp
// Direction inference from producer operation:
// TSTORE_C2GM → Cube produces (C2V direction)
// TSTORE_V2GM → Vector produces (V2C direction)

constexpr TSync_Custom<SyncOpType::TSTORE_C2GM, SyncOpType::TLOAD> qk2smSync = {BUF0_QK_READY};
constexpr TSync_Custom<SyncOpType::TSTORE_V2GM, SyncOpType::TLOAD> sm2pvSync = {BUF1_SM_READY};
constexpr TSync_Custom<SyncOpType::TSTORE_C2GM, SyncOpType::TLOAD> pv2guSync = {UPDATE_READY};
```

**Sync primitives:**
- `sync.record()` — Producer signals data ready
- `sync.wait()` — Consumer waits for data
- `sync.allocate()` — Producer waits for buffer space (backpressure)
- `sync.free()` — Consumer signals buffer available

### Global FIFOs for Data Transfer

```cpp
// FIFOs between stages (allocated in global memory)
__gm__ float *qk_tile_fifo;      // QK (Cube) → P (Vec) : fp32 matmul output
__gm__ half  *p_tile_fifo;       // P (Vec) → PV (Cube) : fp16 softmax output
__gm__ float *exp_max_ififo;     // P (Vec) → GU (Vec) : reduction results
__gm__ float *pv_tile_fifo;      // PV (Cube) → GU (Vec) : fp32 matmul output
```

### FFTS Flags for Cross-Core Events

```cpp
enum FftsBufferFlag : uint32_t {
    BUF0_QK_READY,    // Buffer 0: QK data ready (C2V)
    BUF0_SM_CONSUMED, // Buffer 0: Softmax consumed
    BUF1_SM_READY,    // Buffer 1: Softmax output ready (V2C)
    BUF1_SV_CONSUMED, // Buffer 1: SV consumed
    UPDATE_READY,     // Update stage ready
    UPDATE_CONSUMED,  // Update stage consumed
    CV_BLOCK_END = 7, // CV comm slot block end
};
```

### Dual Vector Core Split (VEC_CORES = 2)

```cpp
#define VEC_CORES 2

// Vector core workload split
constexpr uint32_t Vec_S0 = Cube_S0 / VEC_CORES;  // Half rows per Vec core

// Per-core offset
const size_t subblock_base_rows = 
    static_cast<size_t>(Cube_S0 / VEC_CORES) * static_cast<size_t>(get_subblockid());
```

### Core ID Communication (TSyncCVID)

```cpp
// Cube core writes its core_id to shared GM slot
// Vector cores read this to determine communication partner
int comm_slot = pto::TSYNC_CVID(block_idx, cv_comm_buf);
```

### Tile Types by Core

**Cube (AIC) tiles:**
```cpp
using TileMatQData = Tile<TileType::Mat, half, Cube_S0, HEAD_SIZE, ...>;  // Q matrix
using TileMatKData = Tile<TileType::Mat, half, HEAD_SIZE, Cube_S1, ...>;  // K matrix
using TileQKData = TileAcc<float, Cube_S0, Cube_S1, ...>;                 // QK accumulator
using TileMatPData = Tile<TileType::Mat, half, Cube_S0, Cube_S1, ...>;    // P matrix
using TileMatVData = Tile<TileType::Mat, half, Cube_S1, HEAD_SIZE, ...>;  // V matrix
using TilePVData = TileAcc<float, Cube_S0, HEAD_SIZE, ...>;               // PV accumulator
```

**Vector (AIV) tiles:**
```cpp
using TileDataF_T = Tile<TileType::Vec, float, Vec_S0, Tile_S1, ...>;     // Softmax input
using TileDataH_T = Tile<TileType::Vec, half, Vec_S0, Tile_S1, ...>;      // x_exp output
using ReduceTileF_T = Tile<TileType::Vec, float, SubblockRows, 1, ...>;   // row_max/row_sum
using TileOutGuT = Tile<TileType::Vec, float, VecGuRows, HEAD_SIZE, ...>; // GU output
```

### Mapping to ExpandMixedKernel Pass

| FA Kernel Manual Code | ExpandMixedKernel Generated |
|----------------------|----------------------------|
| `TSync_Custom::record()` | `tpush_to_aiv()` / `tpush_to_aic()` |
| `TSync_Custom::wait()` | `tpop_from_aic()` / `tpop_from_aiv()` |
| `qk_tile_fifo` / `pv_tile_fifo` | Ring buffer (GM_SLOT_BUFFER) |
| `get_subblockid()` | `AIV_IDX` parameter |
| `Cube_S0 / VEC_CORES` | AIV split axis=0 (rows / 2) |
| `ffts_cross_core_sync()` | Compiler-inserted flag ops |

### Key Insights from Manual Implementation

1. **Pipeline depth** — `qkPreloadNum` controls warmup depth (overlap vs FIFO footprint)
2. **Ping-pong buffers** — `srcVecTNBuffers`, `kMatTNBuffers`, etc. for latency hiding
3. **FIFO consumption sync** — Backpressure via `should_wait_consumption()` / `should_notify_consumption()`
4. **Accumulator ping-pong** — `assign_running_acc_tile()` toggles between 0x0 and 0x10000 addresses

---

## Related Documents

- [TPUSH/TPOP ISA Design](../pto-as/tpush_tpop_isa_design.md) — Ring buffer protocol, A3/A5 buffer placement, DSL grammar
- [PTO FA Performance Kernel](https://gitcode.com/ChanKaLok/pto-isa/blob/master/kernels/manual/a2a3/flash_atten/fa_performance_kernel.cpp)
- [TSync_Custom Implementation](https://gitcode.com/ChanKaLok/pto-isa/blob/master/include/pto/npu/a2a3/custom/TSync_Custom.hpp)
- [TSyncCVID Implementation](https://gitcode.com/ChanKaLok/pto-isa/blob/master/include/pto/npu/a2a3/custom/TSyncCVID.hpp)
