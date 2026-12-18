# TPUSH/TPOP Design Journey: Cross-Core Communication in PyPTO 3.0

## The Core Problem

In PyPTO 3.0, the compiler splits Cube and Vector operations into **separate InCore kernels** running on **separate cores** with **independent control flows**. These cores need to exchange tile data efficiently.

```
┌─────────────────────── Cluster ───────────────────────┐
│                                                       │
│  ┌──────────┐                          ┌──────────┐   │
│  │  Vector 0 │    separate SU/CF       │          │   │
│  └──────────┘    separate schedules    │   Cube   │   │
│  ┌──────────┐                          │          │   │
│  │  Vector 1 │                         │          │   │
│  └──────────┘                          └──────────┘   │
│                                                       │
│  Problem: How do they share tile data?                │
└───────────────────────────────────────────────────────┘
```

**Key challenge**: When PyPTO's `SplitCubeVector` pass separates code, the resulting Cube and Vector loops are **scheduled independently**. They need a way to:

1. Pass tiles between cores (data movement)
2. Synchronize in-order (flow control)
3. Handle the 1:2 Cube:Vector ratio (layout transformation)

## The Solution: TPUSH/TPOP with Ring Buffer FIFO

```
Producer (Cube)                Consumer (Vector)
┌────────────────┐             ┌────────────────┐
│ for tile in    │             │ for tile in    │
│   tiles:       │             │   tiles:       │
│   compute(tile)│             │   tpop(tile)   │
│   tpush(tile)  │────FIFO────▶│   process(tile)│
└────────────────┘             └────────────────┘
                    ▲
                    │
        Multi-slot ring buffer with
        hardware flag synchronization
```

### Why Ring Buffer?

- **Decouples producer/consumer speeds** — producer can push up to 8 tiles ahead
- **Hardware flags for sync** — SET/WAIT primitives, no software locks
- **In-order delivery** — round-robin tag ensures FIFO semantics

## The Key Design Question: Where to Put Access Info?

When we have 1:2 Cube:Vector ratio, the Cube tile must be **split** (C2V) or **combined** (V2C). This layout information must be conveyed somehow.

### Option A: In FIFO Init

```cpp
// Option A: split axis in initialization
aic_initialize_pipe(DIR_C2V, SLOT_SIZE, ..., TILE_UP_DOWN);
aiv_initialize_pipe(DIR_C2V, SLOT_SIZE, ..., TILE_UP_DOWN);

// Instructions are simple
tpush_to_aiv(tile);
tpop_from_aic(tile);
```

**Pros**: Simpler instruction encoding  
**Cons**: Less flexibility — locked to one split mode per pipe

### Option B: Per-Instruction (Chosen)

```cpp
// Option B: split axis per instruction
aic_initialize_pipe(DIR_C2V, SLOT_SIZE, ...);
aiv_initialize_pipe(DIR_C2V, SLOT_SIZE, ...);

// Instructions specify split
tpush_to_aiv(tile, TILE_UP_DOWN);
tpop_from_aic(tile, TILE_UP_DOWN);
```

**Pros**: Per-operation flexibility  
**Cons**: Slightly larger instruction encoding

**Why we chose Option B**: The split axis is fundamentally a **per-operation property**, not a per-pipe property. Different loop iterations could theoretically use different splits (though rare).

## The 1:2 Layout Problem

With 1 Cube and 2 Vector cores, a Cube tile must map to Vector tiles:

```
TILE_UP_DOWN:                   TILE_LEFT_RIGHT:

Cube Tile [16, 128]:            Cube Tile [16, 128]:
┌───────────────────┐           ┌──────────┬──────────┐
│ upper [8, 128]    │ → AIV0    │ left     │ right    │
├───────────────────┤           │[16, 64]  │[16, 64]  │
│ lower [8, 128]    │ → AIV1    │→ AIV0    │→ AIV1    │
└───────────────────┘           └──────────┴──────────┘
```

**Why this matters**: Each Vector kernel needs to know which portion it handles. Without knowing `UP_DOWN` vs `LEFT_RIGHT`, the Vector code can't compute correctly.

## Platform-Specific Implementation

The split/combine logic location differs by platform:

| Platform | `tpush` | `tpop` | Ring Buffer Location |
|----------|---------|--------|---------------------|
| **A5** | Does split/combine (direct write to consumer SRAM) | Sync-only (zero-copy) | Consumer's UB/L1 |
| **A2A3** | Simple write to GM | Does split/combine (strided load from GM) | Global Memory |

```
A5: Producer splits, consumer zero-copies
    Cube ──[split]──▶ Vector UB ──[zero-copy]──▶ Vector uses

A2A3: Producer writes raw, consumer combines
    Cube ──[raw]──▶ GM ──[strided load + combine]──▶ Vector uses
```

**Why different?** On A5, direct SRAM-to-SRAM DMA is possible. On A2A3, everything goes through GM anyway, so the consumer can do the combine during load (better for GM access patterns).

## Flow Control for 1:2 Mode

### C2V (Cube → Vectors)

```
Cube:
    WAIT free[AIV0]:tag    // Wait BOTH free
    WAIT free[AIV1]:tag
    DMA upper → AIV0
    DMA lower → AIV1
    SET ready[AIV0]:tag    // Signal BOTH ready
    SET ready[AIV1]:tag

AIV0:                       AIV1:
    WAIT ready[AIV0]:tag       WAIT ready[AIV1]:tag
    use upper half             use lower half
    SET free[AIV0]:tag         SET free[AIV1]:tag
```

### V2C (Vectors → Cube)

```
AIV0:                       AIV1:
    WAIT free[AIV0]:tag        WAIT free[AIV1]:tag
    DMA half → L1+0            DMA half → L1+offset
    SET ready[AIV0]:tag        SET ready[AIV1]:tag

Cube:
    WAIT ready[AIV0]:tag   // Wait BOTH ready
    WAIT ready[AIV1]:tag
    use combined tile
    SET free[AIV0]:tag     // Signal BOTH free
    SET free[AIV1]:tag
```

## 1:1 Mode Default

For simpler workloads using only one Vector core:

- `TILE_NO_SPLIT` — **AIV0 by default**
- Forward compatible — when upgrading to 1:2, AIV0's role stays the same, AIV1 is added

## Summary: The Key Insight

**The fundamental issue** is that PyPTO 3.0 creates **separated Cube/Vector schedules** with **independent control flows**. The `tpush`/`tpop` instructions serve as **explicit synchronization points** where:

1. Data transfers between cores
2. In-order sequence is maintained via FIFO tags
3. Layout transformation (1:2 split/combine) happens

**The split axis must be specified per-instruction** because each Vector kernel needs to know which portion of data it handles — without this, compute code cannot be correct.

```
PyPTO Mixed Kernel
       │
       ▼ SplitCubeVector pass
┌──────┴──────┐
│             │
▼             ▼
Cube Loop     Vector Loop(s)
│             │
│   tpush ────┼──── tpop
│   tpush ────┼──── tpop
│             │
└─────────────┘
        ▲
        │
    FIFO ring buffer with
    TILE_UP_DOWN or TILE_LEFT_RIGHT
```

## Version

- **Design**: v2.1 (2026-03-16)
- **Key decisions**: Split axis per-instruction, AIV0 default for 1:1, platform-specific tpush/tpop implementation
