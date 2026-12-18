# TLOAD Instruction

Load data from global memory into a tile.

## Syntax

```cpp
TLOAD(tile, globalTensor);
```

## Layout Support

| Source Layout | Tile Layout | Supported |
|---------------|-------------|-----------|
| ND | ND | ✅ |
| DN | DN | ✅ |
| NZ | NZ | ✅ |
| ND | NZ | ✅ (Vec only via TLoadGm2L1Nd2nz) |
| DN | ZN | ✅ (Vec only) |

## Padding Behavior

When source data is smaller than tile dimensions, padding is applied:

```cpp
// In TLoadGm2ubNd2nd
if constexpr (TileData::PadVal != PadValue::Null) {
    ubPad = ubGapElement % blockSizeElem;
    set_mov_pad_val(GetPadValue<TileData>());
}
```

### Custom PadValue for TLOAD

```cpp
// Define tile with custom pad
constexpr PadValue PadCustomNeg1 = static_cast<PadValue>(0xBF80000000000001ULL);

using TileData = Tile<TileType::Vec, float, 128, 160, 
                      BLayout::RowMajor, -1, -1, 
                      SLayout::NoneBox, 512, 
                      PadCustomNeg1>;  // ← Custom pad for TLOAD

TileData tile(128, 127);  // validCol=127 < Cols=160
TLOAD(tile, globalSrc);   // Pads cols 127-159 with -1.0f
```

→ See [TFILLPAD](tfillpad.md) for custom PadValue encoding

## 32B Alignment

Columns must align to 32 bytes for optimal performance:

| Type | Bytes | Elements per 32B |
|------|-------|------------------|
| float | 4 | 8 |
| half | 2 | 16 |
| int8 | 1 | 32 |

**Unaligned columns trigger padding:**
- 127 cols × 4B = 508B → NOT aligned (pads to 128 cols)
- 128 cols × 4B = 512B → aligned

## Implementation Path

```
TLOAD(tile, global)
  → TLOAD_TILE_IMPL
    → TLoadGm2ub (Vec tiles)
      → TLoadGm2ubNd2nd (ND layout)
      → TLoadGm2ubDn2dn (DN layout)
      → TLoadGm2ubNz2nz (NZ layout)
    → TLoadGm2L1 (Mat tiles)
      → TLoadGm2L1Nd2nd
      → TLoadGm2L1Dn2dn
      → TLoadGm2L1Nz2nz
```

## Related

- → [TSTORE](../instructions/INDEX.md#roadmap-not-yet-documented) *(not yet documented — see Roadmap)*
- → [TFILLPAD](tfillpad.md)
- → [Memory Model](../architecture/memory-model.md)
