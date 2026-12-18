# Case 06: Matmul Data Path — A3 vs A5 Layout

This case demonstrates the full matmul data flow through the memory hierarchy:
```
GM → L1 (Mat) → L0A/L0B (Left/Right) → TMATMUL → L0C (Acc) → GM
```

## Files
- `matmul_simple.pto` - Simple 32x32 matmul
- `output_a3.cce` / `output_a5.cce` - Generated CCE
- `full_ir_dump_a3.txt` / `full_ir_dump_a5.txt` - All passes

## Key Observation

When using `memref.alloc()` without explicit `tile_buf_config`, the compiler uses **default layouts** which happen to be the same for both architectures in this simple case.

The **architecture-specific layout differences** are visible when:
1. Using `pto.alloc_tile` with explicit BLayout (see Case 05)
2. The pass `InferPTOLayout` propagates layout based on target arch

## Matmul Memory Flow

```
┌─────────────────────────────────────────────────────────┐
│                      Global Memory                       │
│   A[32x32]           B[32x32]           C[32x32]        │
└─────────┬─────────────────┬─────────────────┬───────────┘
          │ TLOAD           │ TLOAD           │ TSTORE
          ▼                 ▼                 ▲
┌─────────────────────────────────────────────────────────┐
│                    L1 (Mat)                             │
│   a_l1[32x32]       b_l1[32x32]                         │
└─────────┬─────────────────┬─────────────────────────────┘
          │ TMOV            │ TMOV
          ▼                 ▼
┌──────────────────┐ ┌────────────────────────────────────┐
│  L0A (Left)      │ │  L0B (Right)     L0C (Acc)         │
│  a_l0a[32x32]    │ │  b_l0b[32x32]    c_l0c[32x32]      │
└────────┬─────────┘ └────────┬────────────────┬──────────┘
         │                    │                │
         └─────────> TMATMUL <─────────────────┘
```

## Generated Code Structure

Both A3 and A5 generate:
```cpp
// Tile allocations
Tile<TileType::Mat, half, 32, 32, BLayout::RowMajor, ...> a_l1, b_l1;
Tile<TileType::Left, half, 32, 32, BLayout::RowMajor, ...> a_l0a;
Tile<TileType::Right, half, 32, 32, BLayout::RowMajor, ...> b_l0b;
Tile<TileType::Acc, float, 32, 32, BLayout::RowMajor, ...> c_l0c;

// Operations
TLOAD(a_l1, gm_A);
TLOAD(b_l1, gm_B);
TMOV(a_l0a, a_l1);  // L1 → L0A (layout conversion if needed)
TMOV(b_l0b, b_l1);  // L1 → L0B (layout conversion if needed)
TMATMUL(c_l0c, a_l0a, b_l0b);  // Cube compute
TSTORE(gm_C, c_l0c);
```

## Memory Planning Results

| Buffer | Memory | Offset | Size |
|--------|--------|--------|------|
| a_l1 | L1 | 0 | 2048 B |
| b_l1 | L1 | 2048 | 2048 B |
| a_l0a | L0A | 0 | 2048 B |
| b_l0b | L0B | 0 | 2048 B |
| c_l0c | L0C | 0 | 4096 B |

## See Also

- **Case 05** (`05_left_blayout_a3_vs_a5/`) — Shows explicit BLayout differences with `pto.alloc_tile`
