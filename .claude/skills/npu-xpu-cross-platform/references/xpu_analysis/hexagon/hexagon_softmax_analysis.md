# Hexagon Softmax Compilation Analysis: PTO-Style Stages vs Fused

## Key Question
Can LLVM reschedule PTO-style "whole-tile per stage" code into efficient inner loops without register spills?

## Test Cases

### 1. Dynamic Size (`softmax_tiled.c`)
```c
void softmax_staged(..., int rows, int cols) {
    stage1_rowmax(row_max, input, rows, cols);     // Whole tile
    stage2_sub_exp(scratch, input, row_max, ...);  // Whole tile
    stage3_rowsum(row_sum, scratch, rows, cols);   // Whole tile
    stage4_div(output, scratch, row_sum, ...);     // Whole tile
}
```

### 2. Fixed Size (`softmax_fixed.c`)
```c
#define ROWS 4
#define COLS 128  // 4 HVX vectors per row

void softmax_fixed_staged(Tile output, const Tile input, Tile scratch) {
    // Same 4 stages, but fixed sizes
}
```

---

## Compilation Results

### Dynamic Size Analysis

**Vectorization:**
```
stage1_rowmax (inner loop): vectorized width=32, interleaved=2 ✓
stage2_sub_exp: "vectorization not beneficial" — interleaved only
stage3_rowsum (inner loop): vectorized width=32, interleaved=2 ✓
stage4_div (inner loop): vectorized width=32, interleaved=1 ✓
```

**Loop Structure (not fused!):**
```
softmax_staged:
  loop1 (rows)          ← Stage 1: row max
    loop0 (cols)
  :endloop1
  
  loop1 (rows)          ← Stage 2: sub+exp (separate!)
    loop0 (cols)
  :endloop1
  
  ... Stage 3, 4 as separate loop nests
```

**Stack Usage:**
- `stage1_rowmax`: `allocframe(r29,#512)` — 512 bytes
- `softmax_staged`: `allocframe(r29,#768)` — 768 bytes

**Spills:**
```asm
vmem(r29+#2) = v0.new   ; Vector spill to stack
vmem(r29+#1) = v0.new
```
Some spills occur, but manageable.

---

### Fixed Size Analysis

**Full Unroll Disaster:**

| Function | Stack Allocation |
|----------|------------------|
| `softmax_fixed_staged` | `allocframe(r29,#5248)` = **5KB** |
| `softmax_fixed_fused` | `allocframe(r29,#4992)` = **5KB** |

**What happened:**
1. LLVM fully unrolled all loops (4 rows × 128 cols)
2. All 512 intermediate floats = 16 HVX vectors live simultaneously
3. Per stage: input(16) + output(16) + row_max(1) = 33+ vectors needed
4. HVX has only 32 registers → massive spills!

**Spill pattern (hundreds of lines):**
```asm
vmem(r29+#2) = v0.new
v0 = vmem(r29+#2)
vmem(r29+#2) = v0.new
v0 = vmem(r29+#2)
... (repeated hundreds of times)
```

---

## Key Findings

### 1. Loop Fusion: NOT Performed
LLVM **does not fuse** the separate stage loops into a single pass per row.

```
Expected (fused):
  for row:
    max = reduce(input[row])
    exp_sum = 0
    for col:
      exp_val = exp(input[row][col] - max)
      scratch[row][col] = exp_val
      exp_sum += exp_val
    for col:
      output[row][col] = scratch[row][col] / exp_sum

Actual (separate):
  for row:              ; Stage 1
    for col: find max
  for row:              ; Stage 2
    for col: exp
  for row:              ; Stage 3
    for col: sum
  for row:              ; Stage 4
    for col: div
```

### 2. Full Unroll + Register Pressure
Fixed-size tiles trigger full unrolling, which **kills register allocation**:
- 4×128 = 512 elements = 16 HVX vectors per array
- Multiple arrays live → exceeds 32 HVX registers
- Result: 5KB stack frames, constant spill/reload

### 3. Why Habana TPC / NPU Approach Works
NPU compilers use:
- **Explicit register allocation** with spill-to-L1 (not stack)
- **Tiled execution** with small working sets
- **Loop tiling passes** that create inner loops with bounded live ranges
- **Modulo scheduling** only on inner loops (not full unroll)

---

## Recommendations for NPU-Style Compilation

### 1. Prevent Full Unroll
```c
#pragma nounroll  // Prevent LLVM from full unroll
for (int r = 0; r < ROWS; r++) { ... }
```
Or use variable loop bounds to prevent compile-time unrolling.

### 2. Use Explicit Tiling
Instead of whole-tile ops, write already-tiled code:
```c
void softmax_tiled_inner(float* row_out, const float* row_in, int cols) {
    // Process one row at a time
    float max_val = row_in[0];
    for (int c = 1; c < cols; c++) max_val = fmax(max_val, row_in[c]);
    
    float sum = 0;
    for (int c = 0; c < cols; c++) {
        row_out[c] = expf(row_in[c] - max_val);
        sum += row_out[c];
    }
    
    float inv_sum = 1.0f / sum;
    for (int c = 0; c < cols; c++) row_out[c] *= inv_sum;
}
```

### 3. NPU Compiler Needs Custom Passes
Standard LLVM cannot:
- Fuse producer-consumer loop nests across function calls
- Tile outer loops to bound register pressure
- Allocate to explicit L1/UB memory hierarchy

This is why PTO/TPC/TPU have custom compiler passes!

---

## Files on pto-b10

```
~/hexagon_ir_analysis/
├── softmax_tiled.c       # Dynamic size version
├── softmax_tiled.s       # Assembly (moderate spills)
├── softmax_fixed.c       # Fixed 4x128 version
├── softmax_fixed.s       # Assembly (5KB stack, massive spills!)
└── softmax_tiled.ll      # LLVM IR
```

---

## Summary

| Aspect | Dynamic Size | Fixed Size |
|--------|--------------|------------|
| Loop unroll | Partial (vectorized) | Full unroll |
| Stack frame | 512-768 bytes | **5KB** |
| Spills | Moderate | **Massive** |
| Loop fusion | No | No |
| Usable for NPU | Maybe | No |

**Conclusion:** LLVM cannot automatically transform PTO-style whole-tile code into efficient tiled execution. NPU compilers need custom tiling and register allocation passes.
