# Why Tile Representation is Better

Understanding why tile-based programming models dominate modern AI compilers.

---

## 1. The Problem with Scalar/Element-Wise Thinking

### Scalar IR Example (Naive)
```python
# Element-wise: O(N) instructions, no locality
for i in range(N):
    for j in range(M):
        C[i,j] = A[i,j] + B[i,j]
```

**Problems:**
- Loop overhead dominates compute
- No data reuse visible to compiler
- Memory bandwidth bound (each element loaded once, used once)
- Scheduling nightmare (millions of tiny ops)

---

## 2. The Tile Abstraction

### Tile IR Example
```python
# Tile-wise: O(N/TILE_M × M/TILE_N) coarse-grained ops
for i in range(0, N, TILE_M):
    for j in range(0, M, TILE_N):
        tile_C = LOAD_TILE(C[i:i+TILE_M, j:j+TILE_N])
        tile_A = LOAD_TILE(A[i:i+TILE_M, j:j+TILE_N])
        tile_B = LOAD_TILE(B[i:i+TILE_M, j:j+TILE_N])
        tile_C = TILE_ADD(tile_A, tile_B)
        STORE_TILE(C[i:i+TILE_M, j:j+TILE_N], tile_C)
```

**Benefits:**
- **Fewer instructions** — 1 TILE_ADD vs TILE_M×TILE_N scalar adds
- **Explicit reuse** — Tile lives in register file/scratchpad
- **Memory coalescing** — LOAD_TILE → single DMA/TMA request
- **Easier scheduling** — Coarse-grained DAG, clear dependencies

---

## 3. Key Properties of Tile Representation

### 3.1 Explicit Locality Hierarchy

```
┌─────────────────────────────────────────────┐
│                Global Memory                │ ← Large, slow (HBM)
└─────────────────────────────────────────────┘
                    ↓ LOAD_TILE
┌─────────────────────────────────────────────┐
│              Shared Memory / L1             │ ← Tile-sized (64KB-256KB)
└─────────────────────────────────────────────┘
                    ↓ LOAD_SUBTILE
┌─────────────────────────────────────────────┐
│            Register File / ACC              │ ← Matrix registers (MMA)
└─────────────────────────────────────────────┘
```

Tiles make the memory hierarchy **explicit in IR**:
```mlir
// MLIR example
%tile = memref.load %gmem[%i, %j] : memref<128x128xf16, #gpu.address_space<global>>
%smem = memref.alloc() : memref<128x128xf16, #gpu.address_space<workgroup>>
memref.copy %tile, %smem
%reg = vector.load %smem[%c0, %c0] : memref<..>, vector<16x16xf16>
```

### 3.2 Reuse Analysis Becomes Trivial

**Scalar:**
```
A[i][k] reused across j=0..M? 
  → Need polyhedral analysis / loop dependence
  → Complex for non-affine access
```

**Tile:**
```
tile_A loaded once, used for TILE_N iterations of j-loop
  → Explicitly visible in IR
  → No analysis needed
```

### 3.3 Scheduling Granularity

| Representation | # Ops (1024×1024 GEMM) | DAG Complexity |
|---------------|------------------------|----------------|
| Scalar | ~2 billion | Intractable |
| Vector (256-wide) | ~16 million | Hard |
| Tile (128×128) | ~512 | Easy |

---

## 4. Tile Operations Map to Hardware

### 4.1 Tensor Cores (NVIDIA)
```
TILE_MMA(A[16×16], B[16×16], C[16×16])
  → HMMA.16816.F16 instruction
  → Single 1-cycle throughput op
```

### 4.2 Systolic Arrays (TPU/Gaudi)
```
TILE_MATMUL(A[128×128], B[128×128])
  → Feeds systolic array
  → 128 cycles to drain
```

### 4.3 VLIW Vector Units (Hexagon HVX, TPC)
```
TILE_ADD(A[1024], B[1024])
  → Vector ops across 4 VLIW slots
  → 1024/128 = 8 cycles
```

---

## 5. Per-Element Control Flow in Tiles

### Problem: Attention Masks, Sparsity

```python
# Scalar thinking:
for i, j in range(N, M):
    if mask[i, j]:
        out[i, j] = softmax(qk[i, j])
    else:
        out[i, j] = 0
```

### Solution: Predicated Tile Ops

```python
# Tile thinking:
tile_mask = LOAD_TILE(mask[...])      # 0/1 mask
tile_qk = LOAD_TILE(qk[...])
tile_out = TILE_SELECT(tile_mask, 
                       TILE_SOFTMAX(tile_qk), 
                       TILE_ZEROS())
```

**Hardware mapping:**
- GPU: Use predicated instructions, ballot
- TPU: Mask fed to MXU
- VLIW: Predicate registers per-lane

### Sparsity Patterns

```python
# Block-sparse (BSR): Tiles are dense, skip empty blocks
for block_i, block_j in sparse_pattern:
    tile_A = LOAD_TILE(A[block_i, :])
    tile_B = LOAD_TILE(B[:, block_j])
    tile_C += TILE_MMA(tile_A, tile_B)
```

**Key insight:** Sparsity at **tile granularity** maps efficiently to HW. Per-element sparsity requires gather/scatter or structured patterns.

---

## 6. Comparison: Vector vs Tile

| Aspect | Vector (SIMD) | Tile (Block) |
|--------|---------------|--------------|
| **Shape** | 1D (length N) | 2D+ (M×N×...) |
| **Reuse** | Implicit in loop | Explicit in type |
| **Memory** | Load/store per-element | Load/store whole tile |
| **Scheduling** | Per-instruction | Per-tile-operation |
| **Hardware** | ALU lanes | MMA units, systolic arrays |

### Example: Matrix Multiply

**Vector IR:**
```
for i in 0..M:
  for j in 0..N:
    vec_c = vector.splat 0.0 : vector<Kxf32>
    for k in 0..K step VEC_LEN:
      vec_a = vector.load A[i, k:k+VEC_LEN]
      vec_b = vector.load B[k:k+VEC_LEN, j]
      vec_c += vec_a * vec_b  # Element-wise
    C[i, j] = vector.reduce_add vec_c
```

**Tile IR:**
```
for i in 0..M step TILE_M:
  for j in 0..N step TILE_N:
    tile_c = tile.zeros [TILE_M, TILE_N]
    for k in 0..K step TILE_K:
      tile_a = tile.load A[i:i+TILE_M, k:k+TILE_K]
      tile_b = tile.load B[k:k+TILE_K, j:j+TILE_N]
      tile_c = tile.mma tile_a, tile_b, tile_c  # Single op!
    tile.store C[i:i+TILE_M, j:j+TILE_N], tile_c
```

**Tile version:**
- Explicit 2D structure → matches HW
- tile.mma → single tensor core instruction
- Clear memory access pattern → better prefetching

---

## 7. Real-World Tile DSLs

| DSL | Tile Abstraction | Target |
|-----|------------------|--------|
| **Triton** | `tl.load()`, `tl.dot()` | NVIDIA GPU |
| **Mojo** | `Tile[M, N, dtype]` | Multi-target |
| **TVM TIR** | `tir.block`, `tir.match_buffer` | Multi-target |
| **MLIR Linalg** | `linalg.generic`, tile + fuse | Multi-target |
| **Halide** | `realize`, `compute_at` | CPU/GPU/FPGA |

---

## 8. When Tiles Don't Help

1. **Irregular access patterns** — Hash tables, graphs, trees
2. **Very small problems** — Tile overhead > benefit
3. **Non-tensor data** — Strings, linked structures
4. **Dynamic shapes** — Unknown tile size at compile time

**Solutions:**
- Padding + masking for small/dynamic
- Specialized kernels for irregular
- Fall back to scalar/vector for non-tensor

---

## Summary

| Property | Scalar | Vector | Tile |
|----------|--------|--------|------|
| **Locality** | None | Implicit | Explicit |
| **Reuse** | Hard to analyze | Medium | Trivial |
| **HW Mapping** | Poor | Good | Excellent |
| **Scheduling** | Intractable | Hard | Easy |
| **Expressiveness** | High | Medium | Medium |

**Tile wins for AI workloads** because:
1. GEMM/Conv dominate compute
2. Hardware has tile-sized compute units
3. Memory bandwidth is the bottleneck
4. Explicit locality enables optimization
