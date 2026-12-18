# Predicate Patterns on A5 — Static and Dynamic

Predicates control which lanes of a vector operation are active. Choosing between static
(compile-time) and dynamic (run-time) predicates has a significant performance impact.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)

---

## Static vs Dynamic — Summary

| Predicate Type | Generation | Cost | Loop Behavior |
|---------------|------------|------|---------------|
| **Static** (`pset_bX`) | Once, before loop | 0 per iteration | Pattern fixed at compile time |
| **Dynamic** (`plt_bX`) | Every iteration | 1 SLIDE + scalar write per call | Counter decrements each call |

**Rule of thumb**: Always prefer static predicates. Dynamic predicates are only needed when
the number of active lanes changes across iterations (e.g., tail handling in loops with
non-VL-aligned counts).

---

## 1. Static Predicates (pset)

### CCE Interface

```cpp
vector_bool pset_b8(pattern);    // 256 lanes (B8)
vector_bool pset_b16(pattern);   // 128 lanes (B16)
vector_bool pset_b32(pattern);   //  64 lanes (B32)
```

### PTO Wrappers

The PTO library provides type-dispatching helpers that call the appropriate `pset_bX`
based on element type size:

```cpp
// In utils.hpp — dispatches pset based on sizeof(T)
template <typename T, typename U>
MaskReg PSetWithType(U dist) {
    if constexpr (sizeof(T) == 4) return pset_b32(dist);
    else if constexpr (sizeof(T) == 2) return pset_b16(dist);
    else if constexpr (sizeof(T) == 1) return pset_b8(dist);
}

// In TFillPad.hpp — identical implementation under different name
template <typename T, typename U>
MaskReg PSetTyped(U dist) { /* same dispatch */ }
```

Both are equivalent — use whichever is available in your compilation context. The pattern
argument is one of the `PAT_*` constants.

### Available Patterns

| Pattern | Bits Set | Description | Available for |
|---------|----------|-------------|---------------|
| `PAT_ALL` | All 1s | Every lane active | B8, B16, B32 |
| `PAT_ALLF` | All 0s | No lane active | B8, B16, B32 |
| `PAT_VL1` | `[0]` | Only first element | B8, B16, B32 |
| `PAT_VL2` | `[0:1]` | First 2 elements | B8, B16, B32 |
| `PAT_VL3` | `[0:2]` | First 3 elements | B8, B16, B32 |
| `PAT_VL4` | `[0:3]` | First 4 elements | B8, B16, B32 |
| `PAT_VL8` | `[0:7]` | First 8 elements | B8, B16, B32 |
| `PAT_VL16` | `[0:15]` | First 16 elements | B8, B16, B32 |
| `PAT_VL32` | `[0:31]` | First 32 elements | B8, B16 (B32 VL = 64) |
| `PAT_VL64` | `[0:63]` | First 64 elements | B8, B16 (= PAT_ALL for B32) |
| `PAT_VL128` | `[0:127]` | First 128 elements | B8 only (= PAT_ALL for B16) |
| `PAT_H` | Lower half | First VL/2 elements | B8, B16, B32 |
| `PAT_Q` | Lower quarter | First VL/4 elements | B8, B16, B32 |
| `PAT_M3` | Multiples of 3 | `i % 3 == 0` positions set | B8, B16, B32 |
| `PAT_M4` | Multiples of 4 | `i % 4 == 0` positions set | B8, B16, B32 |

The `PAT_*` constants are `constexpr` typed tokens defined at lines 226–256 of the
compiler header. Each corresponds to an enum value from `enum class Pat` (lines 42–58):
`ALL=0, VL1=1, VL2=2, VL3=3, VL4=4, VL8=5, VL16=6, VL32=7, VL64=8, VL128=9, M3=10, M4=11, H=12, Q=13, ALLF=15`.

→ Real usage: `TQuant.hpp` — `PSetTyped<T>(PAT_ALL)` for full-VL operations,
  `pset_b32(PAT_VL8)` for partial block masks, `pset_b16(PAT_VL16)` for half-block.
→ Real usage: `TGather.hpp` — `pset_b32(PAT_H)` for half-width gather predicates.
→ Real usage: `TMov.hpp` — `pset_b16(PAT_VL16)` for first-block index construction.

---

## 2. Predicate Interleave/Deinterleave (pintlv / pdintlv)

Generate complex predicate patterns from simpler ones by interleaving or deinterleaving.

### Signatures

```cpp
void pintlv_b8(vector_bool &dst0, vector_bool &dst1, vector_bool src0, vector_bool src1);
void pintlv_b16(vector_bool &dst0, vector_bool &dst1, vector_bool src0, vector_bool src1);
void pintlv_b32(vector_bool &dst0, vector_bool &dst1, vector_bool src0, vector_bool src1);

void pdintlv_b8(vector_bool &dst0, vector_bool &dst1, vector_bool src0, vector_bool src1);
void pdintlv_b16(vector_bool &dst0, vector_bool &dst1, vector_bool src0, vector_bool src1);
void pdintlv_b32(vector_bool &dst0, vector_bool &dst1, vector_bool src0, vector_bool src1);
```

### PTO Wrapper

```cpp
// TGather.hpp — type-dispatching pintlv
template <typename T>
void PIntlvWithType(MaskReg &dst0, MaskReg &dst1, MaskReg src0, MaskReg src1) {
    if constexpr (sizeof(T) == 4) pintlv_b32(dst0, dst1, src0, src1);
    else if constexpr (sizeof(T) == 2) pintlv_b16(dst0, dst1, src0, src1);
    else if constexpr (sizeof(T) == 1) pintlv_b8(dst0, dst1, src0, src1);
}
```

### Building Repeating Patterns

The key technique is interleaving `PAT_ALL` (all 1s) with `PAT_ALLF` (all 0s) to create
alternating masks:

```cpp
// Generate P0101... pattern (alternating lanes active)
MaskReg pg_all = PSetWithType<T>(PAT_ALL);    // 1111...
MaskReg pg_none = PSetWithType<T>(PAT_ALLF);  // 0000...
MaskReg mask_0101, mask_1010;
PIntlvWithType<T>(mask_0101, mask_1010, pg_all, pg_none);
// mask_0101 = 0,1,0,1,0,1,...  (even positions active)
// mask_1010 = 1,0,1,0,1,0,...  (odd positions active)
```

Nest interleaves to create wider patterns:

```cpp
// Generate P0001... pattern (every 4th lane active)
PIntlvWithType<T>(mask_0101, mask_1010, pg_all, pg_none);  // step 1: even/odd
PIntlvWithType<T>(mask_0001, mask_0010, mask_0101, pg_none);  // step 2: every-4th
```

→ Real usage: `TGather.hpp` — builds `P0101`, `P1010`, `P0001`, `P0010`, `P0100`, `P1000`
  mask patterns for strided gather operations. See the `MaskPattern` enum and `GetMaskPred`
  function which covers all these cases.

### Predicate Deinterleave for Packing

`pdintlv` separates interleaved predicate bits — commonly used after `TCmp`/`TCmps` when
compare results from two B32 VLs need to be packed into a single B8 predicate for storage:

```cpp
// Pack two B32 compare predicates into contiguous B8 storage
vcmp_gt(preg1, vreg_a, vreg_b, preg_b32);  // 64 bits
vcmp_gt(preg2, vreg_c, vreg_d, preg_b32);  // 64 bits
pdintlv_b8(preg_packed, preg_unused, preg1, preg2);
psts(preg_packed, dst_ptr, offset, PK);     // store packed predicate
```

→ Real usage: `TCmp.hpp`, `TCmps.hpp` — `pdintlv_b8` before `psts` for predicate packing.

### Predicate Algebra (pand / por / pxor / pnot)

Additional predicate manipulation instructions for combining masks:

```cpp
pand(dst, src0, src1);          // dst = src0 & src1
por(dst, src0, src1);           // dst = src0 | src1
pxor(dst, src0, src1);          // dst = src0 ^ src1
pnot(dst, src, active_mask);    // dst = ~src & active_mask
```

Useful for masking out specific lanes or combining conditions:

```cpp
// Mask that is active for valid rows but NOT for padding rows
MaskReg preg_total = CreatePredicate<uint16_t>(totalCount);
MaskReg preg_valid = CreatePredicate<uint16_t>(validCount);
MaskReg preg_pad;
pnot(preg_pad, preg_valid, preg_total);  // pad lanes = total - valid
vsts(vreg_zero, ptr, 0, NORM_B16, preg_pad);  // zero-fill pad region
```

→ Real usage: `TMov.hpp` — `pnot` to compute padding mask for ZZ layout padding.

---

## 3. Dynamic Predicates (plt / CreatePredicate)

Dynamic predicates use the `plt_bX` instruction which generates a predicate from a
scalar counter, optionally decrementing it with `POST_UPDATE`.

### CCE Interface

```cpp
// Without post-update (V210 legacy)
vector_bool plt_b8(uint32_t scalar);
vector_bool plt_b16(uint32_t scalar);
vector_bool plt_b32(uint32_t scalar);

// With POST_UPDATE — decrements scalar by VL_elems after generating mask
vector_bool plt_b8(uint32_t &scalar, POST_UPDATE);    // scalar -= 256
vector_bool plt_b16(uint32_t &scalar, POST_UPDATE);   // scalar -= 128
vector_bool plt_b32(uint32_t &scalar, POST_UPDATE);   // scalar -= 64
```

`POST_UPDATE` semantics: the first `min(scalar, VL_elems)` lanes are set to 1, the rest
are 0. Then `scalar` is decremented by VL_elems. This means:
- If `scalar >= VL_elems`: all lanes active, scalar decremented by VL_elems
- If `0 < scalar < VL_elems`: first `scalar` lanes active, scalar becomes 0 (or negative)
- If `scalar == 0`: no lanes active

### PTO Wrapper: CreatePredicate

```cpp
// common.hpp — generates PLT with POST_UPDATE, element-size dispatched
template <typename T>
MaskReg CreatePredicate(uint32_t &scalar) {
    if constexpr (sizeof(T) == 1) return plt_b8(scalar, POST_UPDATE);
    else if constexpr (sizeof(T) == 2) return plt_b16(scalar, POST_UPDATE);
    else if constexpr (sizeof(T) == 4) return plt_b32(scalar, POST_UPDATE);
}
```

### The Counter-Copy Pitfall

`POST_UPDATE` **writes back** to the scalar variable. If you need the original count
elsewhere (e.g., for a second pass over the same data), you must copy it first:

```cpp
uint32_t count = totalElements;
uint32_t countCopy = count;  // SAVE before PLT destroys it

// First pass: PLT decrements count to 0
for (...) {
    MaskReg preg = CreatePredicate<T>(count);  // count -= VL each iteration
    // ... process ...
}

// Second pass: use the saved copy
count = countCopy;
for (...) {
    MaskReg preg = CreatePredicate<T>(count);
    // ... process ...
}
```

### Performance Impact: The Softmax Fusion Case Study

The [FA softmax fusion analysis](../performance/case-studies/fa-softmax-fusion.md) provides
the clearest evidence of dynamic predicate overhead.

**Unfused softmax** (5 tile macros, each with its own VF):
- Each tile macro expansion calls `CreatePredicate` in its inner loop
- **165 scalar instructions** per VF (address calcs + PLT counter management)
- **4,730 SU (scalar unit) instructions** total across all VFs
- **132 cycles** of `idu_ports_stall.asu` (scalar unit port contention)

**Fused softmax** (single `__VEC_SCOPE__` with register-resident loops):
- Uses `POST_UPDATE` on load/store pointers instead of PLT for iteration control
- **8 scalar instructions** per VF (95% reduction)
- **568 SU instructions** total (88% reduction)
- **4 cycles** of ASU contention (97% reduction)

**Key takeaway**: PLT with POST_UPDATE is expensive not because of the PLT instruction
itself (1 cycle), but because:
1. It requires **scalar register management** (copy, decrement, branch on zero)
2. Each VF expansion duplicates the PLT setup overhead
3. Scalar instructions compete for the scalar unit port with address calculations

### When Dynamic Predicates Are Necessary

Dynamic predicates are unavoidable when:
- Processing a non-VL-aligned element count in a loop (tail handling)
- The number of active lanes varies per iteration
- You need both "full" and "tail" masks in the same loop

The optimal pattern minimizes PLT calls by using **full-VL iterations** with a static
`PAT_ALL` predicate for the main loop body, and a single dynamic predicate only for
the final tail iteration:

```cpp
// GOOD: static predicate for main loop, dynamic only for tail
MaskReg preg_full = PSetWithType<T>(PAT_ALL);
uint32_t remaining = totalElements;
uint16_t fullIters = remaining / VL_elems;
uint16_t tailElems = remaining % VL_elems;

for (uint16_t i = 0; i < fullIters; ++i) {
    vlds(vreg, src, VL_elems, NORM, POST_UPDATE);
    // ... compute with preg_full (static) ...
    vsts(vreg, dst, VL_elems, NORM_BX, preg_full, POST_UPDATE);
}
if (tailElems > 0) {
    MaskReg preg_tail = CreatePredicate<T>(remaining);  // dynamic, once
    vlds(vreg, src, VL_elems, NORM);
    // ... compute with preg_tail ...
    vsts(vreg, dst, VL_elems, NORM_BX, preg_tail);
}

// BAD: dynamic predicate every iteration
uint32_t count = totalElements;
while (count > 0) {
    MaskReg preg = CreatePredicate<T>(count);  // PLT + scalar decrement EVERY iteration
    vlds(vreg, src, VL_elems, NORM, POST_UPDATE);
    // ... compute with preg ...
    vsts(vreg, dst, VL_elems, NORM_BX, preg, POST_UPDATE);
}
```

The "BAD" pattern is simpler to write but pays ~3-5 scalar instruction overhead per
iteration for the PLT counter management. For tight loops over large tiles, this overhead
compounds significantly.

---

## 4. Predicate Load/Store (plds / psts)

Predicates can be loaded from and stored to UB, useful for externally-computed masks
(e.g., attention masks, padding masks):

```cpp
void plds(vector_bool &dst, __ubuf__ uint32_t *src, uint32_t offset, plds_mode);
void psts(vector_bool src, __ubuf__ uint32_t *dst, uint32_t offset, psts_mode);
```

→ Real usage: `TSel.hpp` — `plds(maskReg, mask, offset, pldsMode)` to load per-row
  selection masks from UB before `vsel`.

---

## 5. Decision Guide

```
Need predicate?
│
├─ Pattern known at compile time?
│   ├─ Yes → pset_bX(PAT_*) — zero-cost static predicate
│   │   ├─ Need alternating/periodic pattern?
│   │   │   └─ pintlv/pdintlv from PAT_ALL + PAT_ALLF
│   │   ├─ Need first N elements?
│   │   │   └─ PAT_VLN (if N in {1,2,3,4,8,16,32,64,128})
│   │   ├─ Need half/quarter?
│   │   │   └─ PAT_H / PAT_Q
│   │   └─ Need every 3rd/4th?
│   │       └─ PAT_M3 / PAT_M4
│   │
│   └─ No → plt_bX (dynamic)
│       ├─ Use POST_UPDATE to auto-decrement counter
│       ├─ Save counter copy if needed for second pass
│       └─ Prefer static for main loop, dynamic only for tail
│
└─ Need to combine/modify predicates?
    ├─ pand/por/pxor/pnot — bitwise predicate algebra
    └─ pintlv/pdintlv — interleave/deinterleave for pattern construction
```

---

## Related Documents

→ [instruction-families.md](instruction-families.md) — Sub-unit classification for predicate instructions
→ [compare-select-patterns.md](compare-select-patterns.md) — Compare instructions generate predicates
→ [broadcast-duplicate-patterns.md](broadcast-duplicate-patterns.md) — vdup uses predicates
→ [../performance/case-studies/fa-softmax-fusion.md](../performance/case-studies/fa-softmax-fusion.md) —
  Quantified PLT overhead (95% scalar reduction with fusion)
→ [../architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — SLIDE sub-unit details
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) — §6 (static-preg main loop + dynamic-preg tail) and §7 (PLT as an ASU/scalar-cost source) consolidate this doc's §3
