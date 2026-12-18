# Case 03: Left BLayout Parser (A5)

This case demonstrates cube left operand (L0A) memory handling with BLayout configuration.

## Files
- `input.pto` - Matrix operations with left operand layout
- `output.cce` - CCE with Tile template instantiation
- `full_ir_dump.txt` - Complete IR dump

## Key Concepts

### Address Spaces
- `#pto.address_space<mat>` → L1 buffer (`__cbuf__`)
- `#pto.address_space<left>` → L0A cube left (`__ca__`)

### BLayout Configuration
```mlir
{config = #pto.tile_buf_config<
  blayout=#pto.blayout<col_major>,  // Block layout: column-major
  slayout=#pto.slayout<row_major>,  // Sub-block layout: row-major
  s_fractal_size=512,               // Fractal size
  pad=#pto.pad_value<null>          // No padding
>}
```

### Generated CCE Tile Templates
```cpp
// L1 tile (Mat) - ColMajor block layout
Tile<TileType::Mat, float, 32, 32, BLayout::ColMajor, 32, 32, 
     SLayout::RowMajor, 512, PadValue::Null> v4;

// L0A tile (Left) - RowMajor block layout  
Tile<TileType::Left, float, 32, 32, BLayout::RowMajor, 32, 32,
     SLayout::RowMajor, 512, PadValue::Null> v5;
```

## Memory Hierarchy
```
Mat (L1 __cbuf__) ──TEXTRACT──> Left (L0A __ca__) ──TMATMUL──> ...
```
