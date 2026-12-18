# TileLang Layout & Reduce Lowering: How Register Fusion is Determined

This document explains how TileLang decides whether intermediate values stay in registers (fused) or need cross-thread synchronization.

## The Key Question

In this code:
```python
# Local max
max_x[0] = T.float16("-inf")
for rv in T.unroll(8):
    max_x[0] = T.max(max_x[0], x[rv])  # ← Why can x[rv] stay in registers?

# Exp computation  
for i in T.unroll(2):
    exp_x[i*4 : i*4+4] = T.exp2(x[i*4 : i*4+4] * scale - max_x[0] * scale)
    # ↑ Why can we access x[] directly without cross-thread sync?
```

**Answer:** The `Fragment` layout tells us that each thread owns its own slice of the data. The compiler proves this at layout inference time.

---

## Step 1: Fragment Layout Creation

When you write `T.alloc_fragment([1024], T.float16)`, TileLang creates a **Fragment** layout.

From `layout.cc`:
```cpp
// Fragment contains:
// - input_size_: logical shape [1024]
// - forward_index_: how to map logical index → physical index
// - forward_thread_: how to map logical index → thread ID
// - replicate_extent_: how many times each thread sees the same value
```

The `T.parallel(1024)` loop tells TileLang how threads map to elements:

```cpp
// From parallel.cc - ParallelOpNode constructor:
void ParallelOpNode::RecordBufferAccess(const Buffer &buffer,
                                        const Array<PrimExpr> &indices,
                                        bool is_write) {
  // Records: buffer x is accessed at indices [j] in T.parallel(1024)
}
```

---

## Step 2: LayoutInference Pass

`layout_inference.cc` propagates layout constraints:

```cpp
// LayoutInference infers:
// - x has layout Fragment(shape=[1024], forward_thread=j % 128)
// - This means: element x[j] belongs to thread (j % 128)
// - With 128 threads, each thread owns 8 elements: x[tx*8 : tx*8+8]
```

The key insight: **Fragment's `forward_thread` expression determines ownership.**

For `T.parallel(1024)` with 128 threads:
```
forward_thread(j) = j % 128

Thread 0 owns: j where (j % 128) == 0  →  j ∈ {0, 128, 256, 384, 512, 640, 768, 896}
                                         (but with 1024 elements, this is j ∈ {0..7} after layout transform)
```

---

## Step 3: LowerTileOp - The Reduce Lowering

From `reduce.cc` - the critical code:

```cpp
Stmt ReduceOpNode::Lower(const LowerArgs &T, arith::Analyzer *analyzer) const {
  // Get the source layout
  auto src_layout = T.layout_map[this->src].as<Fragment>().value();
  
  // Compute the REDUCER layout (what thread owns which reduction output)
  auto red_layout = ComputeReducerLayout(src_layout, dim);
  
  // ...
  
  // KEY DECISION POINT: Does reduction need cross-thread communication?
  auto src_thread = src_layout->ForwardThread(src_vars, {});
  auto iter_sum = arith::NormalizeToIterSum(src_thread, ToVMap(src_vars), analyzer);
  
  for (const auto &iter_split : iter_sum->args) {
    auto mark = iter_split->source->source.as<Var>();
    if (mark.value().same_as(src_vars[this->dim]->var)) {
      // This is the reduce dimension!
      auto scale = as_const_int(iter_split->scale);
      auto extent = as_const_int(iter_split->extent);
      
      if (*extent == 1)
        continue;  // ← No cross-thread reduction needed!
      
      // extent > 1 means multiple threads have partial results
      int reducing_threads = (*extent) * (*scale);
      
      // Generate AllReduce call
      ss << "tl::AllReduce<" << this->MakeCodegenReducer() << ", "
         << reducing_threads << ", ...>::run";
    }
  }
}
```

### The Key Formula

```cpp
// src_thread = src_layout->ForwardThread(indices)
// This gives: threadIdx = f(i, j, k, ...)

// NormalizeToIterSum decomposes this into:
// threadIdx = Σ (source_var * scale) + offset

// For reduce along dimension `dim`:
// - If the reduce variable appears with extent > 1 in threadIdx formula
//   → Multiple threads have different parts of the reduction
//   → Need AllReduce
// - If extent == 1
//   → Each thread has all the data it needs
//   → Pure local reduction (register only)
```

---

## Step 4: Concrete Example - Softmax

### Input Layout Analysis

```python
x = T.alloc_fragment([1024], T.float16)  # 1024 elements
# with T.Kernel(M, threads=128)

# Layout inference determines:
# forward_thread(j) = j // 8  (128 threads, 8 elements each)
# OR equivalently: thread tx owns x[tx*8 : tx*8+8]
```

### Reduce Max Analysis

```python
T.reduce_max(x, max_x, dim=0, clear=True)
# Reduce all 1024 elements to 1 scalar
```

The compiler analyzes:
```cpp
// src_layout: Fragment([1024], forward_thread = j // 8)
// reduce dim = 0 (the only dimension)

// Decompose forward_thread:
// threadIdx = j // 8
// = j * (1/8)
// After normalization: source=j, scale=1, extent=128

// extent=128 > 1 → Need cross-thread AllReduce!
```

**Generated code:**
```cpp
// Step 1: Local reduction (each thread reduces its 8 elements)
max_x[0] = -inf;
for (int rv = 0; rv < 8; rv++) {  // UNROLLED - stays in registers!
    max_x[0] = max(max_x[0], x[rv]);
}

// Step 2: Cross-thread reduction (128 threads combine results)
max_x[0] = tl::AllReduce<MaxOp, 128, 1, 0>::run(max_x[0], workspace);
```

### Why x[rv] Stays in Registers

The loop `for rv in T.unroll(8)` iterates over **local** indices only:
- `rv ∈ {0, 1, 2, 3, 4, 5, 6, 7}`
- These are indices into the **per-thread** buffer `x[8]`
- No other thread accesses these elements

The compiler **proves** this by checking:
```cpp
// forward_thread(logical_index) = logical_index // 8
// For thread tx:
//   tx owns logical indices {tx*8, tx*8+1, ..., tx*8+7}
//   mapped to local indices {0, 1, ..., 7}
// 
// The rv loop ONLY accesses local indices 0-7
// → No cross-thread access → Pure register operations
```

---

## Step 5: Exp Computation (No Reduction)

```python
for j in T.Parallel(1024):
    exp_x[j] = T.exp2(x[j] * scale - max_x[0] * scale)
```

This is NOT a reduction - it's a parallel map. The compiler:

1. **Checks layout:** `x` and `exp_x` have same layout (both Fragment([1024]))
2. **Lowers T.Parallel:** Each thread processes its own elements

```cpp
// After LowerTileOp:
for (int i = 0; i < 2; i++) {      // UNROLLED
    for (int vec = 0; vec < 4; vec++) {  // VECTORIZED
        int local_idx = i * 4 + vec;
        // x[local_idx] is OWNED by this thread (proven by layout)
        // max_x[0] was just computed (in register)
        // exp_x[local_idx] will be OWNED by this thread
        exp_x[local_idx] = exp2(x[local_idx] * scale - max_x[0] * scale);
    }
}
```

**Why no sync needed between max reduction and exp:**
- `max_x[0]` is a **replicated** scalar (all threads have same value after AllReduce)
- `x[local_idx]` is thread-local
- `exp_x[local_idx]` is thread-local
- Pure register-to-register computation!

---

## Step 6: Sum Reduction

```python
T.reduce_sum(exp_x, sum_exp_x, dim=0, clear=True)
```

Same analysis as max:
```cpp
// exp_x layout: Fragment([1024], forward_thread = j // 8)
// extent = 128 > 1 → Need AllReduce

// Generated:
sum_exp_x[0] = 0.0f;
for (int rv = 0; rv < 8; rv++) {  // UNROLLED - registers only
    sum_exp_x[0] += exp_x[rv];
}
sum_exp_x[0] = tl::AllReduce<SumOp, 128>::run(sum_exp_x[0], workspace);
```

---

## Summary: The Decision Tree

```
┌─────────────────────────────────────────────────────────────┐
│ T.reduce(src, dst, op, dim)                                  │
└─────────────────────────────┬───────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│ Analyze src_layout->ForwardThread(indices)                   │
│ Decompose into: threadIdx = Σ (var_i * scale_i)             │
└─────────────────────────────┬───────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│ Find the reduce variable in the sum                          │
│ Check its extent in the thread mapping                      │
└─────────────────────────────┬───────────────────────────────┘
                              │
              ┌───────────────┴───────────────┐
              │                               │
              ▼                               ▼
┌─────────────────────────┐     ┌─────────────────────────────┐
│ extent == 1              │     │ extent > 1                   │
│                          │     │                              │
│ Each thread has ALL data │     │ Data split across threads   │
│ for its reduction        │     │                              │
│                          │     │                              │
│ → Local loop only        │     │ → Local loop                 │
│ → Pure register ops      │     │   + AllReduce<Op, N>::run()  │
│ → No sync needed         │     │   + Shared memory workspace  │
└─────────────────────────┘     └─────────────────────────────┘
```

---

## Key Code Locations

| File | Function | Purpose |
|------|----------|---------|
| `reduce.cc` | `ReduceOpNode::Lower()` | Main reduce lowering logic |
| `reduce.cc` | `ComputeReducerLayout()` | Compute output layout after reduction |
| `layout.cc` | `Fragment::ForwardThread()` | Map logical index → thread ID |
| `parallel.cc` | `ParallelOpNode::RecordBufferAccess()` | Track buffer access patterns |
| `layout_inference.cc` | `InferLayout()` | Propagate layout constraints |

---

## Practical Example: What Gets Fused

```python
# FUSED (all in registers):
for j in T.Parallel(1024):
    exp_x[j] = exp2(x[j] - max_x)    # x → exp_x, same layout
    
for j in T.Parallel(1024):
    y[j] = exp_x[j] / sum_x          # exp_x → y, same layout

# NOT FUSED (needs sync):
T.reduce_max(x, max_x)    # Cross-thread reduction
T.reduce_sum(exp_x, sum_x)  # Cross-thread reduction
```

The pattern is:
- **Element-wise ops on same-layout fragments:** Always fused (registers)
- **Reductions within single thread's elements:** Fused (registers)
- **Reductions across threads:** Need AllReduce (shared memory + sync)

---

## Experimental Validation: Layout Order Test (Mar 19, 2026)

We tested whether 2D fragment layouts could eliminate cross-thread AllReduce.

### Test Setup
```python
M, N = 128, 1024
THREADS = 128  # 8 elements per thread
```

### Test Cases

**Case 1: 1D Fragment [1024], reduce all**
```python
x = T.alloc_fragment((N,), "float16")  # [1024]
T.copy(X[bx, 0:N], x)
T.reduce_max(x, max_x, dim=0)
```
**Result:** `AllReduce<MaxOp, 128, 1, 0>` — all 128 threads, stride=1

**Case 2: 2D Fragment [8, 128], reduce dim=0 (expected LOCAL)**
```python
x = T.alloc_fragment((8, THREADS), "float16")  # [8, 128]
for i in T.Parallel(8):
    for j in T.Parallel(THREADS):
        x[i, j] = X[bx, i * THREADS + j]
T.reduce_max(x, col_max, dim=0)  # reduce along rows
```
**Expected:** Each thread owns one column (8 elements), reduce should be local.
**Actual Result:** `AllReduce<MaxOp, 128, 16, 0>` — **STILL has AllReduce!** (stride=16)

**Case 3: 2D Fragment [8, 128], reduce dim=1**
```python
T.reduce_max(x, row_max, dim=1)  # reduce along columns
```
**Result:** `AllReduce<MaxOp, 16, 1, 0>` — 16 threads participate

### Analysis of Unexpected Result (Case 2)

The nested `T.Parallel` loops create a 2D thread mapping:
```cpp
// forward_thread(i, j) for x[i, j]:
// - i ∈ [0, 8), j ∈ [0, 128)
// - Thread mapping depends on how ParallelOpNode combines the loops

// TileLang's analysis finds:
// reduce dim=0 (i dimension) has extent > 1 in thread space
// Because: thread binding covers BOTH i and j dimensions
```

Even though we intuitively expect "thread j owns column j", TileLang's `ComputePlanCandidate()` maps threads across the full 2D space, resulting in:
- Each output `col_max[j]` needs contributions from multiple threads
- Hence `AllReduce<128, 16, 0>` — strided reduction

### AllReduce Template Parameters
```cpp
tl::AllReduce<Op, N, stride, offset>
```
| Parameter | Meaning |
|-----------|---------|
| N | Number of threads participating |
| stride | Thread stride (e.g., 16 means threads 0,16,32,... form one group) |
| offset | Starting thread offset |

### Key Finding

**TileLang ALWAYS inserts AllReduce when the reduce dimension's extent > 1 in the thread mapping formula, regardless of how data is laid out in the 2D fragment.**

The 2D layout changes the *stride pattern* of AllReduce, but doesn't eliminate it:
- 1D [1024]: `AllReduce<128, 1, 0>` — contiguous threads
- 2D [8,128] dim=0: `AllReduce<128, 16, 0>` — strided by 16
- 2D [8,128] dim=1: `AllReduce<16, 1, 0>` — only 16 threads per row group

### Implications for NPU Compiler Design

For NPU-style "each core/lane reduces its local tile" without cross-core sync:
1. **Can't rely on layout inference alone** — TileLang's SIMT model distributes data across threads
2. **Need explicit "local-only reduce" primitive** — e.g., `T.local_reduce()` that generates only the local loop
3. **Alternative:** Use `threads=1` per block (defeats GPU parallelism, but forces local reduce)

---

## For NPU Compiler Design

The same principle applies to NPU compilers:

1. **Layout annotation:** Track which core/lane owns which data
2. **Reduction analysis:** Decompose the iteration space vs owner mapping
3. **Decision:**
   - `extent == 1` → Local accumulator (UB/VF)
   - `extent > 1` → Cross-core reduction (L1 + sync primitives)

For A2A3/PTO:
- Local reduction → `VCADD` with accumulator in VF
- Cross-core reduction → `VSET/VWAIT` synchronization + `VREDUCE` on L1
