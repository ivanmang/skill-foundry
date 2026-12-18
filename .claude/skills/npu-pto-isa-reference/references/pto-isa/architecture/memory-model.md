# NPU Memory Model

On-chip memory hierarchy for Ascend NPUs.

## Memory Regions

| Region | Full Name | Purpose | Tile Type |
|--------|-----------|---------|-----------|
| UB | Unified Buffer | Vector operations, temporary data | Vec |
| L1 | Level 1 Buffer | Matrix operations, larger tiles | Mat |
| L0A | L0 Buffer A | Left matrix operand for TMATMUL | Left |
| L0B | L0 Buffer B | Right matrix operand for TMATMUL | Right |
| L0C | L0 Buffer C | Accumulator for TMATMUL results | Acc |

## Memory Sizes by Architecture

### A2A3 (Ascend910B / Ascend910C)

| Region | Size |
|--------|------|
| UB | 192KB |
| L1 | 512KB |
| L0A | 64KB |
| L0B | 64KB |
| L0C | 128KB |

### A5 (Ascend950)

| Region | Size |
|--------|------|
| UB | 256KB |
| L1 | 512KB |
| L0A | 64KB |
| L0B | 64KB |
| L0C | 256KB |

## TASSIGN Mapping

`TASSIGN(tile, addr)` maps tiles to memory regions by TileType:

```cpp
void TASSIGN_IMPL(TileT& tile, uint64_t addr) {
    void* basePtr = mem.GetBufferForTileType(TileT::Loc);
    tile.data_ = static_cast<uint8_t*>(basePtr) + addr;
}
```

| TileType | Maps to |
|----------|---------|
| `TileType::Vec` | UB |
| `TileType::Mat` | L1 |
| `TileType::Left` | L0A |
| `TileType::Right` | L0B |
| `TileType::Acc` | L0C |

## CPU Simulator Implementation

### NPUMemoryModel Singleton

```cpp
class NPUMemoryModel {
    std::vector<uint8_t> ubBuffer_;   // UB
    std::vector<uint8_t> l1Buffer_;   // L1
    std::vector<uint8_t> l0aBuffer_;  // L0A
    std::vector<uint8_t> l0bBuffer_;  // L0B
    std::vector<uint8_t> l0cBuffer_;  // L0C
    
    static NPUMemoryModel& Instance() {
        thread_local NPUMemoryModel instance;  // Per-thread!
        return instance;
    }
};
```

### Thread Isolation

**Critical:** Each simulated AICore needs isolated memory.

On real hardware: Each core has physically separate UB/L0.

On CPU sim: Use `thread_local` for NPUMemoryModel instance.

```
┌──────────────┐  ┌──────────────┐  ┌──────────────┐
│  Thread 0    │  │  Thread 1    │  │  Thread N    │
│  (Core 0)    │  │  (Core 1)    │  │  (Core N)    │
│              │  │              │  │              │
│ thread_local │  │ thread_local │  │ thread_local │
│ NPUMemory    │  │ NPUMemory    │  │ NPUMemory    │
│ ┌─────────┐  │  │ ┌─────────┐  │  │ ┌─────────┐  │
│ │UB/L1/L0 │  │  │ │UB/L1/L0 │  │  │ │UB/L1/L0 │  │
│ └─────────┘  │  │ └─────────┘  │  │ └─────────┘  │
│   ISOLATED   │  │   ISOLATED   │  │   ISOLATED   │
└──────────────┘  └──────────────┘  └──────────────┘
```

→ See [Journey: CPU Sim TASSIGN Aliasing](../journeys/cpusim-tassign-aliasing.md)

## Tile Aliasing

Multiple tiles can point to the same memory region:

```cpp
TileVec tile1, tile2;

TASSIGN(tile1, 0x0000);    // UB offset 0
TASSIGN(tile2, 0x0000);    // Same UB offset!

// Operations on tile1 affect tile2's data
TLOAD(tile1, src);         // Loads to UB[0]
// tile2 now "sees" the loaded data
```

## 32B Alignment

Data should align to 32 bytes for optimal performance:

| Type | Size | Elements per 32B |
|------|------|------------------|
| int8 | 1B | 32 |
| half/bf16 | 2B | 16 |
| float | 4B | 8 |
| int64/double | 8B | 4 |

## Related

- → [TASSIGN Instruction](../instructions/tassign.md)
- → [TLOAD Instruction](../instructions/tload.md)
- → [A2A3 Architecture](a2a3.md)
- → [A5 Architecture](a5.md)
