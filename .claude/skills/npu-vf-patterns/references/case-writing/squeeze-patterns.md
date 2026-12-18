# Squeeze / Expand Patterns (VSQZ / VUSQZ)

How to use the VSQZ (vector squeeze) instruction to compact active elements under a
predicate mask, and how to chain it with `vstus`/`vstur` for variable-length packed output.

> **Prerequisites**:
> - [Instruction Families](instruction-families.md) — FU throughput/latency
> - [Predicate Patterns](predicate-patterns.md) — predicate generation from vcmp
> - [Store Dist Modes](store-dist-modes.md) — unaligned store patterns
> - [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md) — pipeline model

---

## 1. VSQZ (Vector Squeeze / Compress)

### What It Does

`vsqz` packs the active elements (where the predicate is 1) to the front of the
destination register, zeroing the remaining lanes. It also writes the total byte count
of surviving elements into the `SQZN` hardware SPR (Special Purpose Register).

### Semantics

```c
// VSQZ semantics
int j = 0;
for (int i = 0; i < N; i++) {
    if (mask[i]) {
        dst[j++] = src[i];
    }
}
while (j < N) {
    dst[j++] = 0;       // zero-fill remaining lanes
}
SQZN = j_before_zero_fill * sizeof(T);   // byte count of surviving elements
```

**Example (FP32, VL=64 elements):**
```
src  = [A, B, C, D, E, F, G, H, ...]   (64 elements)
mask = [1, 0, 1, 1, 0, 0, 1, 0, ...]

dst  = [A, C, D, G, ..., 0, 0, 0, 0]   (active elements packed to front)
SQZN = 4 * sizeof(float) = 16           (4 active elements × 4 bytes each)
```

### Instruction Parameters

| Parameter | Description |
|-----------|-------------|
| `dst` | Destination vector register (packed result) |
| `src` | Source vector register (input data) |
| `mask` | Predicate register — active lanes are packed |
| `store_hint` | Hardware hint flag (`#st`). When set, SQZN value is queued for a subsequent `vstur`/`vstus` to know how many bytes to store |
| `element_type` | `b8`, `b16`, or `b32` — lane width for packing |

### Throughput and Latency

| Metric | Value |
|--------|-------|
| **Throughput** | **5 cycles** per EXQ |
| **Latency** | **15 cycles** |
| **Sub-unit** | SLIDE (EXQ0 only — **no dual-issue with other SLIDE ops**) |

Since VSQZ uses the SLIDE sub-unit on EXQ0 only, it cannot dual-issue with other
SLIDE operations (vcmax, vcadd, vintlv, etc.). Plan accordingly in fused loops.

### CCE Intrinsic Interface

From the compiler header (`__clang_cce_vector_intrinsics.h`):

```cpp
// Basic squeeze (no store hint)
RegTensor<T> vsqz(RegTensor<T> src, vector_bool mask);

// Squeeze with store hint — queues SQZN for next vstur/vstus
RegTensor<T> vsqz(RegTensor<T> src, vector_bool mask, STORE_REG);

// Read SQZN value (byte count of surviving elements)
uint32_t sqzn_bytes = GetSpr<AR>();
uint32_t elem_count = sqzn_bytes / sizeof(T);
```

The `STORE_REG` variant (also referred to as `GatherMaskMode::STORE_REG` in AscendC)
queues the SQZN byte count for a later `vstur` store, which uses it to know exactly
how many bytes to write to UB. This avoids an explicit `GetSpr<AR>()` + size calculation.

---

## 2. VUSQZ (Vector Unsqueeze / Expand / Prefix Count)

### What It Does

`vusqz` computes a **prefix count** of active predicate bits. This tells you, for each
lane, how many active elements precede it — useful for computing scatter indices.

### Semantics

```c
// VUSQZ semantics
dst[0] = 0;
for (int i = 1; i < N; i++) {
    dst[i] = dst[i-1] + (mask[i-1] ? 1 : 0);
}
```

**Example:**
```
mask = [1, 0, 1, 1, 0, 0, 1, 0]
dst  = [0, 1, 1, 2, 3, 3, 3, 4]
```

This is the inverse index map of squeeze — `dst[i]` tells you which position in the
squeezed output element `i` would go to.

---

## 3. Squeeze + Unaligned Store Pipeline

The canonical use case for VSQZ is **stream compaction**: filter elements matching a
condition and write only the matching elements to a contiguous output buffer.

### The Problem

After `vsqz`, you have a packed register with a variable number of valid elements.
You need to store exactly those elements to UB without gaps and without overwriting
adjacent data. Standard `vsts` writes a full VL (256B) — too much.

### The Solution: VSQZ → VSTUR Chain

The hardware `store_hint` mechanism connects VSQZ directly to `vstur` (or `vstus`):

1. **VSQZ with STORE_REG**: Packs elements AND queues the byte count (SQZN)
2. **VSTUR/VSTUS**: Reads the queued SQZN to store exactly that many bytes

```cpp
// Stream compaction: filter values > threshold
__VEC_SCOPE__ {
    __ubuf__ float *src_ptr = input_base;
    __ubuf__ float *dst_ptr = output_base;
    StAlignReg st_align;      // alignment state for unaligned store chain
    vector_bool preg_all = pset_b32(PAT_ALL);
    
    for (uint16_t i = 0; i < num_vls; ++i) {
        RegTensor<float> v_data;
        vlds(v_data, src_ptr, elemPerVL, NORM, POST_UPDATE);
        
        // Generate predicate: which elements pass the filter?
        vector_bool mask = vcmps_gt(v_data, threshold, preg_all);
        
        // Squeeze: pack passing elements + queue byte count
        RegTensor<float> v_packed = vsqz(v_data, mask, STORE_REG);
        
        // Store exactly SQZN bytes (only the packed elements)
        vstus(st_align, v_packed, dst_ptr, POST_UPDATE);
    }
    
    // Flush remaining alignment buffer
    vstas(st_align, dst_ptr, 0, POST_UPDATE);
}
```

### Critical Ordering Rule

When using `store_hint = true` (STORE_REG mode):
- Each `vsqz(..., STORE_REG)` queues ONE SQZN value
- Each subsequent `vstur`/`vstus` consumes ONE queued SQZN value
- The number of VSQZ-with-hint calls MUST match the number of consuming stores
- A `vstur`/`vstus` MUST appear between consecutive VSQZ-with-hint calls
- Violating this ordering causes **hardware deadlock**

```
// CORRECT:
vsqz(..., STORE_REG);   // queues SQZN[0]
vstus(...);              // consumes SQZN[0]
vsqz(..., STORE_REG);   // queues SQZN[1]
vstus(...);              // consumes SQZN[1]

// WRONG — deadlock:
vsqz(..., STORE_REG);   // queues SQZN[0]
vsqz(..., STORE_REG);   // queues SQZN[1] — but SQZN[0] not consumed yet!
vstus(...);              // undefined behavior
```

---

## 4. Manual Byte Count (Without Store Hint)

If you need the element count for logic other than an immediate store, use the
non-STORE_REG variant and read SQZN manually:

```cpp
// Squeeze without store hint
ClearSpr<AR>();                              // reset SQZN counter
RegTensor<float> v_packed = vsqz(v_data, mask);

// Read surviving element count
uint32_t sqzn_bytes = GetSpr<AR>();
uint32_t num_active = sqzn_bytes / sizeof(float);

// Use num_active for custom logic (e.g., conditional branching, partial stores)
if (num_active > 0) {
    // Store only num_active elements worth of data
    // ...
}
```

---

## 5. Common Use Cases

### 5.1 TopK / Sort Filtering

After a sort pass, squeeze elements that pass a threshold:

```cpp
vector_bool mask = vcmps_gt(v_sorted, cutoff, preg_all);
RegTensor<float> v_top = vsqz(v_sorted, mask, STORE_REG);
vstus(st_align, v_top, out_ptr, POST_UPDATE);
```

### 5.2 NaN/Inf Filtering

Remove NaN/Inf values before further computation:

```cpp
// NaN check: x != x is true only for NaN
vector_bool nan_mask = vcmps_ne(v_data, v_data, preg_all);
// Invert: keep non-NaN elements
vector_bool valid_mask;
pxor(valid_mask, preg_all, nan_mask);
RegTensor<float> v_clean = vsqz(v_data, valid_mask, STORE_REG);
vstus(st_align, v_clean, out_ptr, POST_UPDATE);
```

### 5.3 Sparse Activation (ReLU + Compaction)

After ReLU, squeeze only the non-zero (activated) elements:

```cpp
// ReLU: zero out negatives
vector_bool pos_mask = vcmps_gt(v_data, 0.0f, preg_all);
RegTensor<float> v_relu;
vsel(v_relu, v_data, v_zero, pos_mask);

// Pack only non-zero elements
RegTensor<float> v_sparse = vsqz(v_relu, pos_mask, STORE_REG);
vstus(st_align, v_sparse, out_ptr, POST_UPDATE);
```

### 5.4 Conditional Downsample (Pattern-Based Squeeze)

Use fixed predicate patterns for deterministic downsampling:

```cpp
// Select every other element (stride-2 downsample)
// Pattern: 0x5555... → even lanes active
vector_bool even_mask = pset_b32(PAT_VL128);  // lower half
RegTensor<float> v_down = vsqz(v_data, even_mask);
// v_down now has 32 elements packed into lower half of register
```

---

## 6. Performance Considerations

### Pipeline Impact

| Aspect | Impact |
|--------|--------|
| Sub-unit | SLIDE (EXQ0 only) |
| Throughput | 5 cycles — cannot issue another SLIDE for 5 cycles |
| Latency | 15 cycles — dependent instructions wait 15 cycles |
| Dual-issue | **Cannot** dual-issue with other SLIDE ops (vcmax, vcadd, etc.) |
| **Can** dual-issue with | ADD, MUL, LNEXP (on EXQ1), LSU operations |

### Optimization Tips

1. **Interleave with non-SLIDE ops**: Put ADD/MUL/LSU instructions between consecutive
   VSQZ calls to hide the 5-cycle throughput and 15-cycle latency.

2. **Batch compares before squeezes**: Generate all predicates first (vcmp uses ADD),
   then do all squeezes. This avoids SLIDE↔ADD alternation stalls.

3. **Pre-compute predicates statically**: If the squeeze pattern is known at compile
   time (e.g., every-other-element), use `pset` once before the loop instead of
   `vcmp` per iteration.

4. **Avoid consecutive VSQZ**: Two back-to-back VSQZ calls have a minimum interval
   of 5 cycles (throughput-limited). If you need multiple squeezes, interleave
   loads/computes between them.

---

## 7. Instruction Entry for Reference Tables

Add to instruction-families.md and pipeline tables:

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Description |
|-----------|-----------|----------|:----:|:---:|-------------|
| `vsqz` | RV_VSQZ | SLIDE | **5** | **15** | Compress active lanes to front, write SQZN (byte count) to SPR. EXQ0 only. |
| `vusqz` | RV_VUSQZ | SLIDE | **5** | **15** | Prefix count of active predicate bits. EXQ0 only. |

---

## Related Documents

→ [Predicate Patterns](predicate-patterns.md) — generating predicates with vcmp
→ [Store Dist Modes](store-dist-modes.md) — unaligned stores (vstus/vstas)
→ [Strided/Unaligned Access](strided-unaligned-access.md) — vstus/vstur chain patterns
→ [Instruction Families](instruction-families.md) — complete instruction reference
→ [Squeeze-Scatter TopK Pattern](squeeze-scatter-topk-pattern.md) — VSQZ NO_STORED + VSCATTER for bounded-K compaction
→ [A5 Vector Pipeline](../architecture/a5-vector-pipeline.md) — SLIDE sub-unit, EXQ0 only
→ [VPTO Intrinsic Mapping](../pto-isa/a5_intrinsic/vpto_intrinsic_mapping.md) — VSQZ formal semantics
→ [VPTO Use Cases](../pto-isa/a5_intrinsic/vpto-use-cases-draft.md) §7 — squeeze/GatherMask examples
