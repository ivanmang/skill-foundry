# TASSIGN Instruction

Assign a tile to a specific memory address in the shared buffer.

## Syntax

```cpp
TASSIGN(tile, address);
```

## Behavior

### On Real NPU Hardware
- Maps tile to physical address in on-chip memory
- Multiple tiles can alias same memory region
- Operations on aliased tiles affect same underlying data

### On CPU Simulator
- Redirects tile's `data_` pointer to shared buffer
- Buffer selected by TileType:

| TileType | Buffer | Size (A2A3) | Size (A5) |
|----------|--------|-------------|-----------|
| Vec | UB | 192KB | 256KB |
| Mat | L1 | 512KB | 512KB |
| Left | L0A | 64KB | 64KB |
| Right | L0B | 64KB | 64KB |
| Acc | L0C | 128KB | 256KB |

## Implementation Details

### Tile Data Pointer

```cpp
// pto_tile.hpp
template<...>
class Tile {
    DType* data_;                         // Active storage pointer
    DType internalStorage_[Rows * Cols];  // Fallback storage
    
    Tile() : data_(internalStorage_) {}   // Init to internal
};
```

### TASSIGN Redirect

```cpp
// TAssign.hpp
template<typename TileT>
void TASSIGN_IMPL(TileT& tile, uint64_t addr) {
    auto& mem = NPUMemoryModel::Instance();
    void* basePtr = mem.GetBufferForTileType(TileT::Loc);
    tile.data_ = reinterpret_cast<typename TileT::DType*>(
        static_cast<uint8_t*>(basePtr) + addr
    );
}
```

## Multi-Core Considerations

**⚠️ Thread Isolation Required**

Each simulated AICore needs its own memory buffers. The NPUMemoryModel uses `thread_local`:

```cpp
static NPUMemoryModel& Instance() {
    thread_local NPUMemoryModel instance;  // Per-thread!
    return instance;
}
```

Without this, concurrent kernel tasks corrupt each other's data.

→ See [Journey: CPU Sim TASSIGN Aliasing](../journeys/cpusim-tassign-aliasing.md)

## Usage Pattern

```cpp
// Declare tiles
TileVec vecTile;
TileMat matTile;

// Assign to specific offsets in shared buffer
TASSIGN(vecTile, 0);        // UB offset 0
TASSIGN(matTile, 0x1000);   // L1 offset 4096

// Operations now use shared buffer
TLOAD(vecTile, globalSrc);  // Loads to UB
TSTORE(globalDst, vecTile); // Stores from UB
```

## Important Notes

1. **If using TASSIGN, ALL tiles must be TASSIGN'd** - no mixing
2. Tiles without TASSIGN use private `internalStorage_`
3. Address is offset within the buffer, not absolute

## Related

- → [Memory Model](../architecture/memory-model.md)
- → [TLOAD](tload.md)
- → [TSTORE](../instructions/INDEX.md#roadmap-not-yet-documented) *(not yet documented — see Roadmap)*
