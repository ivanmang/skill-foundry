# Case 05: Left BLayout — A3 vs A5 Architecture Comparison

This case demonstrates how PTO-AS infers and propagates layout information differently based on target architecture (A3 vs A5).

## Files
- `input_a3.pto` / `input_a5.pto` - PTO-IR inputs with architecture-specific layouts
- `output_a3.cce` / `output_a5.cce` - Generated CCE code
- `full_ir_dump_a3.txt` / `full_ir_dump_a5.txt` - Complete IR dumps

## Key Concept: BLayout in Cube Architecture

The Cube unit (matmul engine) requires specific data layouts for left (L0A) and right (L0B) operands. Different architectures have different requirements:

| Architecture | Mat (L1) BLayout | Left (L0A) BLayout | Stride Pattern |
|--------------|------------------|--------------------|--------------------|
| **A3** | RowMajor | ColMajor | strided<[8, 32]> |
| **A5** | ColMajor | RowMajor | strided<[32, 16]> |

## Layout Terminology

- **NZ Layout (RowMajor):** Normal Z-order, rows stored consecutively
- **ZZ Layout (ColMajor):** Z-Z order, columns stored consecutively

## Input PTO-IR Comparison

### A3 Input (`input_a3.pto`)
```mlir
%src = pto.alloc_tile : !pto.tile_buf<loc=mat, ..., blayout=row_major, slayout=col_major>
%dst = pto.alloc_tile : !pto.tile_buf<loc=left, ..., blayout=col_major, slayout=row_major>
```

### A5 Input (`input_a5.pto`)
```mlir
%src = pto.alloc_tile : !pto.tile_buf<loc=mat, ..., blayout=col_major, slayout=row_major>
%dst = pto.alloc_tile : !pto.tile_buf<loc=left, ..., blayout=row_major, slayout=row_major>
```

## Generated CCE Comparison

### A3 CCE
```cpp
// Mat tile: RowMajor block, ColMajor sub-block
Tile<TileType::Mat, float, 32, 32, BLayout::RowMajor, 32, 32, SLayout::ColMajor, 512, PadValue::Null> v4;

// Left tile: ColMajor block, RowMajor sub-block (ZZ layout for matmul left operand)
Tile<TileType::Left, float, 32, 32, BLayout::ColMajor, 32, 32, SLayout::RowMajor, 512, PadValue::Null> v5;

TEXTRACT(v5, v4, 0, 0);  // L1 → L0A with layout conversion
```

### A5 CCE
```cpp
// Mat tile: ColMajor block, RowMajor sub-block
Tile<TileType::Mat, float, 32, 32, BLayout::ColMajor, 32, 32, SLayout::RowMajor, 512, PadValue::Null> v4;

// Left tile: RowMajor block, RowMajor sub-block (NZ layout for matmul left operand)
Tile<TileType::Left, float, 32, 32, BLayout::RowMajor, 32, 32, SLayout::RowMajor, 512, PadValue::Null> v5;

TEXTRACT(v5, v4, 0, 0);  // L1 → L0A with layout conversion
```

## Memory Layout Visualization

### A3: L0A expects ZZ (ColMajor) layout
```
L1 (Mat) [RowMajor]          L0A (Left) [ColMajor]
┌─────────────────┐          ┌─────────────────┐
│ R0  →  →  →  → │          │ C0  ↓  ↓  ↓  ↓ │
│ R1  →  →  →  → │   ──>    │ C1  ↓  ↓  ↓  ↓ │
│ R2  →  →  →  → │          │ C2  ↓  ↓  ↓  ↓ │
│ ...            │          │ ...            │
└─────────────────┘          └─────────────────┘
stride<[32, 8]>              stride<[8, 32]>
```

### A5: L0A expects NZ (RowMajor) layout
```
L1 (Mat) [ColMajor]          L0A (Left) [RowMajor]
┌─────────────────┐          ┌─────────────────┐
│ C0  ↓  ↓  ↓  ↓ │          │ R0  →  →  →  → │
│ C1  ↓  ↓  ↓  ↓ │   ──>    │ R1  →  →  →  → │
│ C2  ↓  ↓  ↓  ↓ │          │ R2  →  →  →  → │
│ ...            │          │ ...            │
└─────────────────┘          └─────────────────┘
stride<[8, 32]>              stride<[32, 16]>
```

## Why This Matters

PTO-AS must understand the target architecture's hardware constraints to:

1. **Infer correct layouts:** The compiler knows A3 cube expects ZZ for left operand, A5 expects NZ
2. **Generate correct strides:** Memory access patterns differ based on layout
3. **Insert conversions:** If source layout doesn't match destination, insert TMOV/TEXTRACT with conversion
4. **Validate compatibility:** Catch layout mismatches at compile time

## Pass Flow

```
pto.alloc_tile  ──InferPTOLayout──>  pto.bind_tile + config attrs
                                            │
                                            v
                                     PTOPlanMemory
                                            │
                                            v
                                  AllocToPointerCast
                                            │
                                            v
                                        PTOToEmitC
                                            │
                                            v
                              Tile<..., BLayout::XXX, ...>
```

The `tile_buf_config` attribute propagates through all passes, ensuring layout information is preserved and correctly encoded in the final CCE Tile template parameters.
