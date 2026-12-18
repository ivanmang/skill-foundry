# Next-Gen BMU Design: Dynamic Slot Allocation for TPUSH/TPOP

## Overview

This document analyzes limitations in the current TPUSH/TPOP ring buffer design and explores next-generation BMU (Buffer Management Unit) hardware enhancements to enable dynamic slot allocation, variable message sizes, and runtime inter-process communication.

---

## Current Design Limitations

### 1. Fixed Slot Size → Memory Wastage

The current design uses a **fixed `SLOT_SIZE`** for all ring buffer slots, determined at kernel initialization. This works well when all transferred tiles have uniform size, but causes wastage in heterogeneous workloads.

**Example: Flash Attention**

```
┌───────────────────────────────────────────────────────────────┐
│  Flash Attention Data Flow (Cube → Vector → Cube)            │
├───────────────────────────────────────────────────────────────┤
│                                                               │
│  Stage 1: QK^T Matmul                                         │
│  ┌─────────┐                                                  │
│  │ Cube    │ ──── QK output ────▶  Vector (softmax)           │
│  └─────────┘      (S0, S1)                                    │
│                   size: S0 * S1 * sizeof(T)                   │
│                                                               │
│  Stage 2: PV Matmul                                           │
│  ┌─────────┐                                                  │
│  │ Cube    │ ◀──── PV output ────  Vector (post-softmax)      │
│  └─────────┘      (S0, head_dim)                              │
│                   size: S0 * head_dim * sizeof(T)             │
│                                                               │
└───────────────────────────────────────────────────────────────┘
```

| Transfer | Dimensions | Typical Size (S0=128, S1=128, head=64, fp16) |
|----------|------------|----------------------------------------------|
| QK output | (S0, S1) | 128 × 128 × 2 = **32 KB** |
| PV output | (S0, head_dim) | 128 × 64 × 2 = **16 KB** |

**Problem**: With fixed `SLOT_SIZE`, we must use `max(32KB, 16KB) = 32KB` for all slots. PV transfers waste 50% of each slot.

```
Current Fixed-Size Ring Buffer:

    ┌─────────────────────────────────────────────────────────────┐
    │  slot[0]     slot[1]     slot[2]     slot[3]     ...        │
    │  [  32KB  ]  [  32KB  ]  [  32KB  ]  [  32KB  ]              │
    └─────────────────────────────────────────────────────────────┘
                              ▲
                              │
    QK transfer: uses full 32KB ✓
    PV transfer: uses only 16KB, wastes 16KB ✗
```

### 2. Single FIFO per Direction

Current design allows only **one ring buffer per direction** (C2V or V2C). This means:

- All C2V transfers share the same FIFO
- All V2C transfers share the same FIFO
- Cannot have separate channels for different tile types

This simplifies memory reuse (one contiguous buffer) but limits flexibility for multi-stage pipelines where different stages have different data sizes.

### 3. Static Scheduling Constraints

The current design assumes **static scheduling** where:

- Cube and Vector kernels have pre-determined push/pop sequences
- Both sides must maintain synchronized counters
- No runtime decisions about which data to transfer

**Challenge with separate scalar cores**: Cube and Vector have independent scalar units executing statically scheduled programs. To maintain synchronized counters:

- Push instructions need to encode expected pop behavior
- Pop instructions need to know push sizes
- Both programs must agree on the same counter state

### 4. Dynamic Scheduling Limitations (FA4 Case)

Advanced algorithms like FA4 require **dynamic control flow**:

```
FA4 Dynamic Skip Pattern:

    for each kv_block:
        score = compute_attention_score()
        if score < threshold:
            SKIP this block (no GU compute)
            keep partial_sum in local buffer
        else:
            do full GU compute
            update output
```

**Current limitation**: The static push/pop model cannot express "skip this transfer" at runtime.

**A5 workaround**: Use SSBUF (Shared Scalar Buffer) for inter-process communication:
- Vector writes "skip" flag to SSBUF
- Cube reads SSBUF to decide control flow

**But this creates bubbles**:
- Scalar must wait for Vector pipe compute to complete
- Then read SSBUF
- Then decide next action
- Hard to overlap with preloading

```
Timeline with SSBUF-based dynamic control:

    Vector:  [compute score]──▶[write SSBUF]
                                    │
    Scalar:        [wait]◀──────────┘──▶[read SSBUF]──▶[branch]
                     ▲                                    │
                     │ bubble                             ▼
    Cube:    [stall]─┴─────────────────────────────▶[execute based on branch]
```

---

## Proposed Solution: Dynamic Slot Allocation

### Core Idea

Replace fixed-size slots with **variable-size messages** and a **byte-based producer/consumer queue**:

```
Dynamic Allocation Ring Buffer:

    ┌───────────────────────────────────────────────────────────────────┐
    │  msg0      msg1          msg2    msg3       msg4                  │
    │  [16KB]    [32KB      ]  [0]     [16KB]     [32KB      ]          │
    │  ├────┤    ├──────────┤  │       ├────┤     ├──────────┤          │
    │  PV        QK             skip    PV        QK                    │
    └───────────────────────────────────────────────────────────────────┘
         ▲                      ▲
         │                      │
    Variable size           Zero-byte message = "skip" signal
```

### Hardware Interface

**Producer side (push)**:
```cpp
void bmu_push(void* data, uint32_t num_bytes);
// num_bytes can be 0 for "skip" signal
```

**Consumer side (peek/pop)**:
```cpp
uint32_t bmu_peek();  // Returns num_bytes of next message (0 = skip)
void* bmu_pop();      // Returns pointer to data, advances consumer pointer
```

### Inferring 1:N Vector Ratio

When consumer receives a non-zero message, it can **infer the AIV split ratio** from the byte count:

```cpp
uint32_t bytes = bmu_peek();
if (bytes == 0) {
    // Skip signal — no data this iteration
    handle_skip();
} else if (bytes == FULL_TILE_SIZE) {
    // 1:1 mode — full tile to single AIV
    process_full_tile(bmu_pop());
} else if (bytes == HALF_TILE_SIZE) {
    // 1:2 mode — this AIV receives half
    process_half_tile(bmu_pop());
}
```

---

## Implementation Challenges

### Challenge 1: Tracking Per-Slot Sizes (15-Slot Limit)

The SET intra-block synchronization primitive uses a **4-bit counter**, limiting max outstanding slots to **15**.

**Current approach**: Fixed slot size → only need slot count, not per-slot sizes.

**Dynamic approach**: Need to track size of each of the 15 possible outstanding slots:

```cpp
struct DynamicRingBuffer {
    // Slot size array — 15 entries max
    uint32_t slot_sizes[15];
    
    // Producer state
    uint32_t producer_ptr;      // Byte offset into buffer
    uint32_t producer_slot_idx; // Which slot (0..14)
    
    // Consumer state
    uint32_t consumer_ptr;      // Byte offset into buffer
    uint32_t consumer_slot_idx; // Which slot (0..14)
    
    // Total buffer
    uint8_t buffer[TOTAL_BUFFER_SIZE];
};
```

**Complexity**: Scalar core must maintain `slot_sizes[]` array and synchronize between Cube and Vector programs.

### Challenge 2: Synchronized Counters Across Cores

With separate scalar cores for Cube and Vector, both must agree on:

1. Current slot index
2. Size of each slot
3. Producer/consumer pointers

**Static schedule approach**:
- Compiler pre-computes push/pop sizes
- Both programs embed the same size sequence
- No runtime communication needed

**Dynamic schedule approach**:
- Push instruction must communicate size to consumer
- Options:
  - Encode size in flag signaling (complex)
  - Store size in shared memory (SSBUF on A5)
  - BMU hardware tracks sizes internally (proposed)

### Challenge 3: Reverse Dependency Wait

Consumer must wait for producer to fill data **before** popping. With variable sizes:

```
Problem: How does consumer know when "enough" data is ready?

    Producer: push(32KB) → push(16KB) → push(0) → ...
    Consumer: pop() expects ???KB — how to match?
```

**Solution A: Size-aware signaling**
- Each push signals both "ready" flag AND message size
- Consumer reads size before waiting for full data

**Solution B: BMU internal queue**
- BMU hardware maintains queue of {ptr, size} entries
- Producer: `bmu_push(data, size)` enqueues entry
- Consumer: `bmu_peek()` returns size from queue head

### Challenge 4: Dynamic Control Flow Bubbles

Even with dynamic slot allocation, runtime decisions create bubbles:

```
Dynamic Skip with BMU Queue:

    Vector:  [compute]──▶[bmu_push(0)]──▶[bmu_push(data)]
                              │
    BMU:          [enqueue(0)]──▶[enqueue(data)]
                              │
    Cube:   [bmu_peek()==0]◀──┘──▶[skip]──▶[bmu_peek()>0]──▶[process]
                ▲
                │ still need to peek before deciding
```

**Mitigation strategies**:

1. **Speculative execution**: Cube starts preloading assuming non-skip, aborts if skip
2. **Lookahead peek**: BMU provides `bmu_peek_n(n)` to see next N message sizes
3. **Out-of-order consumption**: Consumer can peek ahead and reorder processing

---

## Proposed BMU Hardware Enhancements

### Enhancement 1: Message Queue with Size Tracking

```
┌─────────────────────────────────────────────────────────────────┐
│  BMU Hardware                                                   │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Message Queue (15 entries max):                                │
│  ┌──────────────────────────────────────────────────────┐       │
│  │ idx │ ptr    │ size   │ ready │                      │       │
│  ├─────┼────────┼────────┼───────┤                      │       │
│  │  0  │ 0x0000 │ 32768  │   ✓   │ ◀── consumer_head    │       │
│  │  1  │ 0x8000 │ 16384  │   ✓   │                      │       │
│  │  2  │ 0xC000 │     0  │   ✓   │ ← skip message       │       │
│  │  3  │ 0xC000 │ 32768  │   ✓   │                      │       │
│  │  4  │ 0x14000│ 16384  │   ◯   │ ◀── producer_tail    │       │
│  │ ... │        │        │       │                      │       │
│  └──────────────────────────────────────────────────────┘       │
│                                                                 │
│  Data Buffer (contiguous, wraps):                               │
│  ┌──────────────────────────────────────────────────────┐       │
│  │ [msg0: 32KB] [msg1: 16KB] [msg3: 32KB] [msg4: ...]   │       │
│  └──────────────────────────────────────────────────────┘       │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Enhancement 2: Hardware Interface

| Instruction | Description | Return |
|-------------|-------------|--------|
| `BMU_PUSH(src, size)` | Enqueue message of `size` bytes from `src`. If `size==0`, enqueue skip signal. | — |
| `BMU_PEEK()` | Return size of next message without consuming. Blocks if queue empty. | `uint32_t size` |
| `BMU_PEEK_NONBLOCK()` | Return size or -1 if queue empty. | `int32_t size` |
| `BMU_POP()` | Return pointer to message data, advance consumer head. | `void* ptr` |
| `BMU_PEEK_N(n)` | Return array of next N message sizes (for lookahead). | `uint32_t[n]` |
| `BMU_SKIP()` | Discard next message without reading data. | — |

### Enhancement 3: Zero-Copy with Dynamic Sizes

For A5-style zero-copy, the BMU manages the consumer's SRAM buffer with variable-size allocation:

```
Consumer SRAM Buffer (managed by BMU):

    ┌────────────────────────────────────────────────────────────────┐
    │  [msg0: 32KB]  [msg1: 16KB]  [free]  [msg3: 32KB]  [free...]   │
    │  ├───────────┤ ├──────────┤          ├───────────┤             │
    │  │           │ │          │          │           │             │
    │  consumed    │ │ current  │          │ incoming  │             │
    │  (can free)  │ │ (in use) │          │ (ready)   │             │
    └────────────────────────────────────────────────────────────────┘
```

**Free list management**: BMU tracks free regions and coalesces on `BMU_FREE(ptr)`.

### Enhancement 4: Bidirectional Queue Support

For bidirectional C2V + V2C, BMU provides two independent queues:

```cpp
// C2V direction (Cube produces, Vector consumes)
BMU_PUSH_C2V(src, size);
size = BMU_PEEK_C2V();
ptr = BMU_POP_C2V();

// V2C direction (Vector produces, Cube consumes)
BMU_PUSH_V2C(src, size);
size = BMU_PEEK_V2C();
ptr = BMU_POP_V2C();
```

Each direction has its own 15-entry queue and buffer space.

---

## Dynamic Scheduling with BMU

### FA4 Dynamic Skip Pattern

With the proposed BMU enhancements:

```cpp
// Vector kernel (producer)
for (int kv_block = 0; kv_block < num_blocks; kv_block++) {
    float score = compute_attention_score(Q, K[kv_block]);
    
    if (score < threshold) {
        // Skip this block — push zero-byte message
        BMU_PUSH_V2C(nullptr, 0);
    } else {
        // Compute and push result
        Tile result = compute_softmax_pv(score, V[kv_block]);
        BMU_PUSH_V2C(result.data, result.size_bytes());
    }
}

// Cube kernel (consumer)
for (int kv_block = 0; kv_block < num_blocks; kv_block++) {
    uint32_t msg_size = BMU_PEEK_V2C();
    
    if (msg_size == 0) {
        // Skip signal received
        BMU_SKIP_V2C();
        // Keep partial_sum in local buffer, no update
    } else {
        // Received PV output
        Tile* pv = (Tile*)BMU_POP_V2C();
        accumulate_output(partial_sum, pv);
        BMU_FREE_V2C(pv);  // Release slot
    }
}
```

### Reducing Bubbles with Lookahead

```cpp
// Cube kernel with lookahead
uint32_t sizes[4];
BMU_PEEK_N_V2C(4, sizes);  // Peek next 4 messages

// Speculatively preload based on lookahead
for (int i = 0; i < 4; i++) {
    if (sizes[i] > 0) {
        prefetch_accumulator_state(i);
    }
}

// Then process
for (int i = 0; i < 4; i++) {
    if (sizes[i] == 0) {
        BMU_SKIP_V2C();
    } else {
        process_with_preloaded_state(BMU_POP_V2C(), i);
    }
}
```

---

## 2D Tile Shape (M, N) in Push/Pop Interface

### The Problem: Size Alone is Ambiguous

With only `num_bytes`, the consumer cannot distinguish between different tile shapes that have the same total size:

```
Same 16KB, different shapes:

    Case A: (128, 64) × fp16 = 16KB     Case B: (64, 128) × fp16 = 16KB
    ┌────────────────────────────┐      ┌──────────────┐
    │                            │      │              │
    │   M=128 rows               │      │   M=64 rows  │
    │                            │      │              │
    │   N=64 cols                │      │              │
    │                            │      │   N=128 cols │
    └────────────────────────────┘      │              │
                                        │              │
                                        └──────────────┘
```

**Why this matters for cut-M / cut-N inference:**

When producer splits a tile and sends halves to different AIVs, consumer must know **which axis was cut**:

```
Original tile (128, 128):

    Cut-M (rows):                       Cut-N (cols):
    ┌─────────────────────┐             ┌──────────┬──────────┐
    │ upper (64, 128)     │ → AIV0      │ left     │ right    │
    ├─────────────────────┤             │ (128,64) │ (128,64) │
    │ lower (64, 128)     │ → AIV1      │ → AIV0   │ → AIV1   │
    └─────────────────────┘             └──────────┴──────────┘

Both produce 16KB halves — but shape and memory layout differ!
```

### Solution: Pass (M, N) in Push Interface

Extend `BMU_PUSH` to include 2D shape:

```cpp
// Option A: Explicit M, N parameters
void BMU_PUSH(void* src, uint16_t M, uint16_t N, uint8_t dtype_size);
// Total bytes = M * N * dtype_size

// Option B: Packed descriptor
struct TileDesc {
    uint16_t M;           // rows
    uint16_t N;           // cols
    uint8_t  dtype_size;  // bytes per element (1, 2, 4)
    uint8_t  flags;       // reserved
};
void BMU_PUSH(void* src, TileDesc desc);
```

Consumer peek returns shape info:

```cpp
// Option A: Multiple return values
void BMU_PEEK(uint16_t* M, uint16_t* N, uint8_t* dtype_size);

// Option B: Return descriptor
TileDesc BMU_PEEK();
```

### Cut-M / Cut-N Inference

With (M, N) available, consumer can infer the cut axis:

```cpp
TileDesc desc = BMU_PEEK_C2V();

if (desc.M == 0 && desc.N == 0) {
    // Skip signal
    BMU_SKIP_C2V();
    return;
}

// Compare against expected full tile shape
if (desc.M == FULL_M && desc.N == FULL_N) {
    // 1:1 mode — full tile
    mode = MODE_FULL;
} else if (desc.M == FULL_M / 2 && desc.N == FULL_N) {
    // Cut-M: I got upper or lower half (rows halved)
    mode = MODE_CUT_M;
    my_portion = (my_aiv_idx == 0) ? UPPER : LOWER;
} else if (desc.M == FULL_M && desc.N == FULL_N / 2) {
    // Cut-N: I got left or right half (cols halved)
    mode = MODE_CUT_N;
    my_portion = (my_aiv_idx == 0) ? LEFT : RIGHT;
}

// Now consumer knows exact shape and can compute correctly
Tile* tile = BMU_POP_C2V();
tile->M = desc.M;
tile->N = desc.N;
process_tile(tile, mode, my_portion);
```

### Hardware Queue with Shape Tracking

```
┌─────────────────────────────────────────────────────────────────┐
│  BMU Message Queue (15 entries)                                 │
├─────────────────────────────────────────────────────────────────┤
│  ┌───────────────────────────────────────────────────────────┐  │
│  │ idx │ ptr    │  M   │  N   │ dtype │ total_bytes │ ready │  │
│  ├─────┼────────┼──────┼──────┼───────┼─────────────┼───────┤  │
│  │  0  │ 0x0000 │  128 │  128 │   2   │    32768    │   ✓   │  │
│  │  1  │ 0x8000 │  128 │   64 │   2   │    16384    │   ✓   │  │
│  │  2  │ 0xC000 │    0 │    0 │   0   │        0    │   ✓   │  │ ← skip
│  │  3  │ 0xC000 │   64 │  128 │   2   │    16384    │   ✓   │  │ ← cut-M
│  │ ... │        │      │      │       │             │       │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

### Trade-offs

| Approach | Pros | Cons |
|----------|------|------|
| **Size only** | Simple HW, single 32-bit field | Cannot infer cut axis; consumer must know a priori |
| **Size + (M, N)** | Full shape inference, flexible | 3 extra fields per queue entry (M, N, dtype) |
| **Size + cut_axis flag** | Minimal overhead (2 bits) | Only works for 2-way splits, not arbitrary shapes |

### Recommendation

For next-gen BMU, **include (M, N, dtype_size) in the push/peek interface**:

1. **Flexibility**: Supports arbitrary tile shapes, not just halves
2. **Self-describing**: Consumer doesn't need compile-time shape knowledge
3. **Future-proof**: Enables dynamic tile sizing (e.g., variable sequence lengths)
4. **Overhead**: ~6 bytes per queue entry (uint16 M, uint16 N, uint8 dtype, uint8 flags) — acceptable for 15-entry queue

Skip signal encoding: `(M=0, N=0, dtype_size=0)` → total_bytes=0, unambiguous skip.

---

## 1:N Vector Ratio Inference

When Cube pushes to N Vector cores with tile splitting, BMU can encode the split in message sizes:

```cpp
// Cube push with 1:2 split (half to each AIV)
void tpush_to_aiv_dynamic(Tile* tile, TileSplitAxis split) {
    if (split == TILE_NO_SPLIT) {
        // 1:1 mode — full tile to AIV0
        BMU_PUSH_C2V_AIV0(tile->data, tile->full_size());
        BMU_PUSH_C2V_AIV1(nullptr, 0);  // AIV1 gets skip
    } else {
        // 1:2 mode — half to each
        BMU_PUSH_C2V_AIV0(tile->upper_half(), tile->half_size());
        BMU_PUSH_C2V_AIV1(tile->lower_half(), tile->half_size());
    }
}

// Vector pop — infer mode from size
void tpop_from_aic_dynamic(Tile* tile) {
    uint32_t size = BMU_PEEK_C2V();
    
    if (size == 0) {
        // This AIV is not participating this round
        BMU_SKIP_C2V();
        return;
    }
    
    tile->data = BMU_POP_C2V();
    tile->size = size;
    
    // Infer: am I getting full tile or half?
    if (size == FULL_TILE_SIZE) {
        tile->mode = MODE_1_TO_1;
    } else if (size == HALF_TILE_SIZE) {
        tile->mode = MODE_1_TO_2;
    }
}
```

---

## Summary: Current vs. Next-Gen BMU

| Aspect | Current Design | Next-Gen BMU |
|--------|----------------|--------------|
| **Slot size** | Fixed at init | Variable per message |
| **Tile shape** | Implicit (compile-time) | Explicit (M, N, dtype) per message |
| **FIFO count** | 1 per direction | 1 per direction (but variable-size messages) |
| **Max outstanding** | `SLOT_NUM` (4 or 8) | 15 messages (4-bit counter limit) |
| **Skip signal** | Not supported | Zero-byte message (M=0, N=0) |
| **Size tracking** | Not needed | HW queue tracks per-message (M, N, dtype) |
| **Cut-M/Cut-N inference** | Compile-time SPLIT param | Runtime: compare received (M,N) vs expected full shape |
| **Dynamic control** | SSBUF-based (SW) | BMU_PEEK returns shape, enables branching |
| **1:N inference** | Compile-time SPLIT param | Runtime shape-based inference |
| **Bubble mitigation** | Limited | Lookahead peek, speculative preload |

---

## Open Questions

1. **Buffer fragmentation**: With variable sizes, how to handle fragmentation? Options:
   - Compaction on free
   - Allocate from free list (like malloc)
   - Restrict to power-of-2 sizes

2. **15-slot limit**: Is 15 messages sufficient for deep pipelining? If not:
   - Larger counter (5-bit → 31 slots)
   - Multiple logical queues sharing physical buffer

3. **Zero-copy lifetime**: When does consumer call `BMU_FREE`? 
   - Current `tfree` model works, but with variable sizes the free must also specify size or rely on HW tracking.

4. **Cross-AIV coordination**: In 1:2 mode, both AIVs receive different messages. How to synchronize if one finishes before the other?

5. **Error handling**: What if producer pushes faster than buffer capacity? Block, drop, or error flag?

6. **2D shape overhead vs. flexibility**: Is (M, N, dtype) per message worth the 6-byte overhead per queue entry? Alternatives:
   - Pre-register tile shapes at init, push only shape_id (2-bit for 4 shapes)
   - Fixed aspect ratios (always square, or always 2:1)
   - Separate "shape change" message when dimensions change

---

## Conclusion

The current fixed-slot TPUSH/TPOP design is simple but wastes memory in heterogeneous workloads like Flash Attention. A next-gen BMU with:

- **Variable-size message queue** (up to 15 entries)
- **Zero-byte skip signals** for dynamic control
- **Hardware size tracking** (no scalar bookkeeping)
- **Lookahead peek** for bubble mitigation

...would enable efficient dynamic scheduling while maintaining the producer-consumer synchronization model. The key hardware additions are a per-message size field in the queue and a `BMU_PEEK()` instruction that returns size before committing to consume.

---

## References

- → [TPUSH/TPOP ISA Design v3.1](tpush_tpop_isa_design.md)
- → [Cluster ID Mapping Appendix](appendix_cluster_id_mapping.md)
