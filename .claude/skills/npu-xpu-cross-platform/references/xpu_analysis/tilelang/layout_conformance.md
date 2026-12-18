# TileLang Layout Conformance: Tile→Thread Mapping Rules

This document explains how TileLang ensures valid thread assignment when lowering tile operations to CUDA.

---

## The Core Question

When we write:
```python
with T.Kernel(M, threads=THREADS) as bx:
    row = T.alloc_fragment((N,), "float32")
    T.copy(X[bx, 0:N], row)
```

How does TileLang guarantee that `N` elements can be safely distributed across `THREADS` threads without cross-thread conflicts?

---

## The Rule: Contiguous Slices Only

**Each thread MUST access a contiguous slice of the fragment.**

| Access Pattern | Valid? | Why |
|---------------|--------|-----|
| `row[tx*4 : tx*4+4]` (contiguous) | ✅ Yes | Each thread owns non-overlapping consecutive elements |
| `row[i*2]` (strided) | ❌ No | Thread 0 touches [0,2,4,6], thread 1 touches [1,3,5,7] — interleaved! |
| `row[i] + row[i+1]` (neighbor access) | ❌ No | Thread would access another thread's element |

---

## Experimental Validation

### Test 1: Normal Contiguous Access ✅

```python
@T.prim_func
def normal_access(X: T.Buffer((M, N), "float32"), Y: T.Buffer((M, N), "float32")):
    with T.Kernel(M, threads=4) as bx:
        row = T.alloc_fragment((16,), "float32")
        T.copy(X[bx, 0:16], row)  # 16 elements / 4 threads = 4 per thread
        T.copy(row, Y[bx, 0:16])
```

**Generated CUDA:**
```cpp
float row[4];  // 4 elements per thread
*(float4*)(row + 0) = *(float4*)(X + blockIdx.x * 16 + threadIdx.x * 4);
*(float4*)(Y + blockIdx.x * 16 + threadIdx.x * 4) = *(float4*)(row + 0);
```

Each thread loads/stores its own contiguous slice. No conflicts.

---

### Test 2: Strided Access ❌ COMPILE ERROR

```python
@T.prim_func
def strided_access(X: T.Buffer((M, N), "float32"), Y: T.Buffer((M, N), "float32")):
    with T.Kernel(M, threads=4) as bx:
        row = T.alloc_fragment((16,), "float32")
        T.copy(X[bx, 0:16], row)
        for i in T.Parallel(8):
            row[i * 2] = row[i * 2] + 1.0  # Stride-2 access!
        T.copy(row, Y[bx, 0:16])
```

**Result:**
```
Error: Check failed: (analyzer_->CanProveEqual(abs(source->scale), 1)) is false
```

The `LayoutInference` pass detects that `i * 2` has stride 2 (not 1), which would cause cross-thread access. **Compilation fails.**

---

### Test 3: Reduction Across All Elements ✅

```python
@T.prim_func
def reduce_all(X: T.Buffer((M, N), "float32"), Y: T.Buffer((M,), "float32")):
    with T.Kernel(M, threads=4) as bx:
        row = T.alloc_fragment((16,), "float32")
        out = T.alloc_fragment((1,), "float32")
        T.copy(X[bx, 0:16], row)
        T.reduce_sum(row, out, dim=0, clear=True)  # Sum ALL 16 elements
        Y[bx] = out[0]
```

**Generated CUDA:**
```cpp
float row[4];
float out[1];

// Load (each thread gets 4 elements)
*(float4*)(row + 0) = *(float4*)(X + blockIdx.x * 16 + threadIdx.x * 4);

// Phase 1: Local reduction (thread-private)
out[0] = 0.0f;
for (int rv = 0; rv < 4; ++rv) {
    out[0] = out[0] + row[rv];  // Only accesses own row[0:4]
}

// Phase 2: Cross-thread sync
out[0] = tl::AllReduce<tl::SumOp, 4, 1, 0>::run(out[0]);
//                              ↑ 4 threads participate

Y[blockIdx.x] = out[0];
```

**Key insight:** No thread directly reads another thread's data. Each thread sums its local slice, then `AllReduce` combines the partial sums via shared memory.

---

## Where Conformance is Enforced

| Pass | Role |
|------|------|
| **Pass 8: LayoutInference** | Annotates each buffer/loop with thread distribution (`layout_map`) |
| **Pass 9: LowerTileOp** | **Rejects invalid patterns** — checks `abs(scale) == 1` for loop indices |

The check happens in `LowerTileOp`:
```cpp
// From layout_inference.cc
CHECK(analyzer_->CanProveEqual(abs(source->scale), 1))
    << "Non-unit stride access detected";
```

If the loop index has a non-unit coefficient (stride ≠ 1), compilation fails.

---

## Cross-Block Access: Never Allowed

```python
with T.Kernel(M, threads=THREADS) as bx:
    # bx = blockIdx.x — indexes DIFFERENT rows
    T.copy(X[bx, 0:N], row)      # Row bx
    T.copy(X[bx+1, 0:N], row2)   # Row bx+1 — DIFFERENT block's data!
```

This would require block `bx` to read block `bx+1`'s data — **not allowed** in CUDA's execution model. TileLang enforces this by design:
- `bx` is the block's identity
- Each block processes its own row(s) independently

---

## Summary: The Conformance Rules

1. **T.copy**: Thread `tx` loads/stores `[tx * chunk_size : (tx+1) * chunk_size]` — contiguous
2. **T.Parallel loops**: Iterations distributed contiguously — stride MUST be 1
3. **T.reduce**: Local reduction per thread, then `AllReduce` for cross-thread aggregation
4. **Cross-block**: Never — `bx` strictly partitions work

The compiler **rejects at compile time** any pattern that would cause cross-thread data races.

---

## NPU Implications

For Ascend/A2A3 style NPUs:

| GPU Concept | NPU Equivalent |
|-------------|----------------|
| `threadIdx.x` contiguous slice | Core's local UB partition |
| `AllReduce` via shared memory | Cross-core sync primitives (set/wait flags) |
| Stride-1 enforcement | SIMD lane alignment requirements |
| Block independence | Cluster independence in multi-core execution |

The same principle applies: **tile operations must map cleanly to per-core (per-thread) slices** without cross-unit data dependencies during compute.
