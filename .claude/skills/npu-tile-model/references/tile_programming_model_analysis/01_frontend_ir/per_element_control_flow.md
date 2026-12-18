# Per-Element Control Flow in AI/NN Workloads

Handling attention masks, sparsity, hash lookups, and other per-element conditionals in tile-based programming.

---

## 1. The Challenge

AI workloads increasingly need **per-element control flow**:

| Pattern | Example | Challenge |
|---------|---------|-----------|
| **Attention mask** | Causal mask, padding mask | Skip invalid positions |
| **Sparsity** | Sparse MoE, pruned weights | Skip zero values |
| **Hash lookup** | Embedding tables | Handle collisions |
| **Activation mask** | Dropout, ReLU | Conditional per-element |
| **Dynamic shapes** | Variable sequence length | Early exit |

Standard SIMD/SIMT approaches struggle:
- **Branching** causes divergence (SIMT) or scalar fallback (SIMD)
- **Gather/scatter** is expensive
- **Tile semantics** assume dense operations

---

## 2. Attention Masks

### 2.1 Causal Mask (Lower Triangular)

```
Q @ K^T produces:
┌─────────────────┐
│ ✓ ✗ ✗ ✗ ✗ ✗ ✗ ✗ │   ✓ = compute
│ ✓ ✓ ✗ ✗ ✗ ✗ ✗ ✗ │   ✗ = skip/mask
│ ✓ ✓ ✓ ✗ ✗ ✗ ✗ ✗ │
│ ✓ ✓ ✓ ✓ ✗ ✗ ✗ ✗ │
│ ✓ ✓ ✓ ✓ ✓ ✗ ✗ ✗ │
│ ✓ ✓ ✓ ✓ ✓ ✓ ✗ ✗ │
│ ✓ ✓ ✓ ✓ ✓ ✓ ✓ ✗ │
│ ✓ ✓ ✓ ✓ ✓ ✓ ✓ ✓ │
└─────────────────┘
```

### 2.2 Tile-Level Approaches

**Approach A: Skip full tiles**
```python
for tile_i in range(0, N, TILE):
    for tile_j in range(0, N, TILE):
        # Skip tiles that are fully masked
        if tile_j > tile_i + TILE:
            continue  # Entire tile is masked
        
        # Compute tile (may have partial mask)
        tile_qk = tile_matmul(Q[tile_i], K[tile_j].T)
        if tile_j == tile_i:
            # Diagonal tile: apply causal mask
            tile_qk = apply_causal_mask(tile_qk, tile_i, tile_j)
        tile_out[tile_i, tile_j] = tile_softmax(tile_qk)
```

**Approach B: Predicated compute**
```python
# Generate mask as tensor
mask = tril(ones(N, N))  # Lower triangular

# Use predicated operations
tile_qk = tile_matmul(Q, K.T)
tile_qk = tile_where(mask, tile_qk, -inf)  # Replace masked with -inf
tile_out = tile_softmax(tile_qk)  # -inf → 0 after softmax
```

### 2.3 Hardware Mapping

| Approach | GPU | TPU | VLIW (TPC/Hexagon) |
|----------|-----|-----|---------------------|
| **Skip tiles** | Thread block skip | Host control | Loop bound |
| **Predicated** | `__ballot_sync` | Mask to MXU | Predicate regs |
| **-inf masking** | Just compute | Just compute | Just compute |

**Flash Attention insight:** The `-inf` masking approach is often best — no control flow, just math.

---

## 3. Sparsity Patterns

### 3.1 Block Sparsity (MoE, Block-Sparse Attention)

```
Dense matrix:          Block-sparse (2x2 blocks):
┌────────────┐        ┌────────────┐
│ 1 2 3 4 5 6│        │ ■ ■ □ □ ■ ■│  ■ = dense block
│ 7 8 9 0 1 2│        │ ■ ■ □ □ ■ ■│  □ = zero block
│ 3 4 5 6 7 8│  →     │ □ □ ■ ■ □ □│
│ 9 0 1 2 3 4│        │ □ □ ■ ■ □ □│
│ 5 6 7 8 9 0│        │ ■ ■ □ □ ■ ■│
│ 1 2 3 4 5 6│        │ ■ ■ □ □ ■ ■│
└────────────┘        └────────────┘
```

**IR representation:**
```python
# Block-sparse format: list of (block_row, block_col, dense_data)
sparse_blocks = [
    (0, 0, tile_data_00),
    (0, 2, tile_data_02),
    (1, 1, tile_data_11),
    ...
]

# Sparse GEMM
for block_row, block_col, tile_A in sparse_blocks:
    tile_B = load_tile(B, block_col, :)
    tile_C[block_row] += tile_mma(tile_A, tile_B)
```

### 3.2 Fine-Grained Sparsity (2:4, N:M)

NVIDIA Ampere+ supports 2:4 structured sparsity:
```
Original:  [1.0, 0.0, 2.0, 0.0, 0.0, 3.0, 4.0, 0.0]
Sparse:    [1.0, 2.0, 3.0, 4.0] + metadata [0b0101, 0b0110]
           ↑ 4 values           ↑ 2-bit indices per value
```

**IR representation:**
```mlir
// MLIR sparse tensor
%sparse_A = sparse_tensor.convert %dense_A 
    : tensor<128x128xf16> to tensor<128x128xf16, #sparse<"2:4">>

// Sparse MMA (hardware accelerated)
%C = linalg.matmul ins(%sparse_A, %B) outs(%C)
```

### 3.3 Hash-Based Sparsity (SpGEMM)

For truly unstructured sparsity:
```python
# COO format: (row, col, value) triples
# Hash table maps (row, col) → bucket

def sparse_gemm(A_coo, B_csr, C_hash):
    for (i, k, a_val) in A_coo:
        for (j, b_val) in B_csr.row(k):
            key = hash(i, j)
            bucket = C_hash[key % NUM_BUCKETS]
            # Handle collision: linear probe or chaining
            while bucket.key != (i, j) and bucket.key != EMPTY:
                bucket = next_bucket(bucket)
            bucket.key = (i, j)
            bucket.value += a_val * b_val
```

**Challenge:** Hash collisions require per-element control flow!

---

## 4. Hash Table Operations

### 4.1 Embedding Lookups

```python
# Lookup table: vocab_size × embedding_dim
# Input: batch × seq_len of token IDs

def embedding_lookup(table, indices):
    # Naive: gather per-element
    return table[indices]  # → gather instruction
    
    # Tile-friendly: batch lookups
    unique_ids, inverse = unique(indices)
    unique_embeds = table[unique_ids]  # Fewer gathers
    return unique_embeds[inverse]      # Local shuffle
```

### 4.2 Hash Collision Handling

**Open addressing (linear probing):**
```python
def hash_lookup(table, key):
    idx = hash(key) % table_size
    while table[idx].key != key:
        if table[idx].key == EMPTY:
            return NOT_FOUND
        idx = (idx + 1) % table_size  # Probe next
    return table[idx].value
```

**Tile-parallel version:**
```python
def tile_hash_lookup(table, keys):  # keys: tile of N keys
    # Step 1: Initial hash
    indices = tile_hash(keys) % table_size
    results = tile_gather(table, indices)
    
    # Step 2: Check hits
    hits = tile_eq(results.key, keys)
    
    # Step 3: Probe misses (iterative)
    while not tile_all(hits):
        indices = tile_where(hits, indices, (indices + 1) % table_size)
        results = tile_gather(table, indices)
        hits = tile_or(hits, tile_eq(results.key, keys))
        hits = tile_or(hits, tile_eq(results.key, EMPTY))
    
    return tile_where(tile_eq(results.key, keys), 
                      results.value, 
                      NOT_FOUND)
```

### 4.3 Cuckoo Hashing (Bounded Probes)

```python
# Two hash functions, guaranteed O(1) lookup
def cuckoo_lookup(table1, table2, key):
    idx1 = hash1(key) % table_size
    if table1[idx1].key == key:
        return table1[idx1].value
    
    idx2 = hash2(key) % table_size
    if table2[idx2].key == key:
        return table2[idx2].value
    
    return NOT_FOUND
```

**Advantage:** Fixed 2 memory accesses → predictable latency → better scheduling

---

## 5. IR Representations

### 5.1 Predicated Operations (MLIR)

```mlir
// vector.mask wraps operations with predicate
%mask = arith.cmpi slt, %i, %bound : index
%result = vector.mask %mask {
  vector.load %mem[%i] : memref<1024xf32>, vector<16xf32>
} : vector<16xi1> -> vector<16xf32>
```

### 5.2 Sparse Tensors (MLIR)

```mlir
#CSR = #sparse_tensor.encoding<{
  dimLevelType = ["dense", "compressed"]
}>

func @sparse_add(%A: tensor<?x?xf32, #CSR>, 
                 %B: tensor<?x?xf32, #CSR>) -> tensor<?x?xf32, #CSR> {
  %C = sparse_tensor.add %A, %B : tensor<?x?xf32, #CSR>
  return %C
}
```

### 5.3 Control Flow in Linalg

```mlir
// linalg.generic with conditional body
linalg.generic {
  indexing_maps = [...],
  iterator_types = ["parallel", "parallel"]
} ins(%A, %mask : tensor<?x?xf32>, tensor<?x?xi1>) 
  outs(%C : tensor<?x?xf32>) {
^bb0(%a: f32, %m: i1, %c: f32):
  %r = scf.if %m -> f32 {
    %relu = arith.maxf %a, %zero : f32
    scf.yield %relu : f32
  } else {
    scf.yield %c : f32
  }
  linalg.yield %r : f32
}
```

---

## 6. Hardware Mechanisms

### 6.1 GPU (SIMT)

```cuda
// Warp-level predication
__device__ void masked_relu(float* data, bool* mask, int n) {
    int idx = threadIdx.x + blockIdx.x * blockDim.x;
    if (idx < n) {
        if (mask[idx]) {
            data[idx] = fmaxf(data[idx], 0.0f);
        }
    }
}

// Better: branchless
data[idx] = mask[idx] ? fmaxf(data[idx], 0.0f) : data[idx];
```

### 6.2 TPC (Predicate Registers)

```c
// TPC-C: 128-bit predicate register
bool256 pred = v_i32_cmp_less(indices, limit);
float256 result = v_f32_sel(pred, computed_values, fallback_values);
```

### 6.3 SVE (Per-Lane Predication)

```c
// ARM SVE: predicate-driven loads
svbool_t pg = svwhilelt_b32(i, n);
svfloat32_t va = svld1_f32(pg, &a[i]);  // Only load active lanes
svfloat32_t vb = svld1_f32(pg, &b[i]);
svfloat32_t vc = svadd_f32_m(pg, va, vb);  // Predicated add
svst1_f32(pg, &c[i], vc);
```

---

## 7. Best Practices

### 7.1 Choose the Right Granularity

| Pattern | Best Approach |
|---------|---------------|
| Block-sparse | Skip tiles |
| 2:4 sparsity | HW support (Ampere) |
| Causal mask | -inf masking or tile skip |
| Random sparse | Consider dense (if <90% sparse) |
| Hash lookup | Bounded probing (cuckoo) |

### 7.2 Avoid Control Flow When Possible

```python
# Bad: Per-element branch
for i in range(N):
    if mask[i]:
        out[i] = expensive_compute(data[i])
    else:
        out[i] = 0

# Good: Compute all, then mask
temp = expensive_compute(data)
out = where(mask, temp, 0)

# Best: If sparse, skip whole tiles
for tile_i in range(0, N, TILE):
    if tile_has_any_active(mask[tile_i:tile_i+TILE]):
        tile_out = tile_compute(tile_data)
        tile_out = tile_where(tile_mask, tile_out, 0)
```

### 7.3 Use Compile-Time Knowledge

```python
# If mask pattern known at compile time:
#pragma known_sparsity_pattern "block_diagonal_4x4"
for tile in block_diagonal_tiles:
    compute(tile)

# Generates specialized code without runtime checks
```

---

## Summary

| Control Flow Type | Tile Approach | HW Mapping |
|-------------------|---------------|------------|
| **Attention mask** | -inf + softmax | Just math |
| **Block sparsity** | Skip empty tiles | Loop bounds |
| **2:4 sparsity** | HW format | Sparse tensor core |
| **Fine sparsity** | Predicated ops | Predicate regs |
| **Hash collision** | Bounded probing | Gather + iterate |
| **Dynamic shape** | Guard + specialize | JIT or multi-kernel |
