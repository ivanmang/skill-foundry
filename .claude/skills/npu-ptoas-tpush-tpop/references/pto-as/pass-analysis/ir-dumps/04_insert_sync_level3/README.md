# Case 04: Insert Sync (Level 3)

This case demonstrates automatic synchronization insertion at level 3 compilation.

## Files
- `input.pto` - Dynamic shape tensor operations
- `output.cce` - CCE with sync barriers
- `full_ir_dump.txt` - Complete IR dump

## Level 3 Features

Level 3 enables automatic synchronization analysis and insertion:
- Memory dependency tracking
- Pipe-based synchronization (MTE, Vector, Cube)
- Event-based cross-pipe sync

## Dynamic Shape Handling

```mlir
// 5D tensor reinterpret with dynamic sizes
%reinterpret_cast = memref.reinterpret_cast %arg0 to 
  offset: [0], 
  sizes: [%c1, %c1, %c16, %c1024, %c1024], 
  strides: [%c1048576, %c1048576, %c1048576, %c1024, %c1] 
  {layout = #pto.layout<nd>}

// Subview with runtime-determined bounds
%subview = memref.subview %reinterpret_cast[0,0,0,0,0] 
  [%arg2, %arg3, %arg4, %arg5, %arg6] [1,1,1,1,1]
```

## Generated CCE Pattern
```cpp
// Dynamic GlobalTensor construction
using GTShape = pto::Shape<1, 1, 16, 1024, 1024>;
using GTStride = pto::Stride<1048576, 1048576, 1048576, 1024, 1>;
GT v = GT(ptr, GTShape(), GTStride());
TLOAD(tile, v);
```
