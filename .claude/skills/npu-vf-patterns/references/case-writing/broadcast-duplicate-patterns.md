# Broadcasting and Duplication Patterns on A5

Multiple ways to fill a vector register with a single value. The choice between them
depends on whether the value is a compile-time constant, a runtime scalar, or an element
from another vector register, and whether predication is needed.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)

---

## Summary Table

| Instruction | Source | Predicated? | Sub-Unit | Thpt | Lat | Best For |
|-------------|--------|:-----------:|----------|:----:|:---:|----------|
| `vbr` | Compile-time immediate | No | MOV | 1 | 5 | Constants (masks, zeros, sentinels) |
| `vdups` / `vdup(scalar)` | Runtime scalar | Yes | MOV | 1 | 3 | Scalar broadcast with lane masking |
| `vdup(vec, POS_LOWEST)` | Vector register (lane 0) | Yes | **SLIDE** | 1 | **10** | Broadcast first element of a result |
| `vdup(vec, POS_HIGHEST)` | Vector register (last lane) | Yes | **SLIDE** | 1 | **10** | Broadcast last element |
| `vlds BRC_BX` | UB memory (1 element) | No | LSU | 1/cyc | 9-10 | Broadcast from UB (1-element aligned) |

> **CRITICAL**: `vdup(vec, POS_LOWEST/HIGHEST)` is a **SLIDE** instruction (EXQ0 only, NO dual-issue, latency 10).
> `vdups(scalar)` / `vdup(scalar)` is a **MOV** instruction (dual-issue 2/cyc, latency 3).
> These are fundamentally different sub-units — do not conflate them in roofline analysis.

---

## 1. vbr — Broadcast Immediate (Most Efficient)

Fills the entire VL with a compile-time constant. No predicate, no scalar register needed.

### Signature

```cpp
void vbr(vector_T &dst, scalar_type src);
```

Supported types: `u8`/`s8`/`u16`/`s16`/`u32`/`s32`/`f16`/`f32`/`bf16`/`f8e4m3`/`f8e5m2`/`f8e8m0`.

### When to Use

- **Zero vectors**: `vbr(vzero, 0);` — simplest way to create a zero register
- **Bit masks**: `vbr(vmask, 0x7F800000);` — IEEE-754 exponent mask for fp32
- **Constants**: `vbr(vone, 0x3F800000);` — float 1.0
- **Sentinel values**: `vbr(vnan, 0xFF);` — NaN exponent byte

### Why vbr Is Preferred Over vdup for Constants

1. **No predicate register needed** — saves a predicate register and the `pset` instruction
2. **No scalar register needed** — the immediate is encoded in the instruction
3. **Same sub-unit and latency** as `vdup` (MOV, 5 cycles)
4. **Works without any prior setup** — can appear at the very start of a VF

The main limitation: `vbr` fills **all lanes** unconditionally. If you need partial lanes
filled, use `vbr` followed by a predicated operation, or use `vdup` with a mask.

→ Real usage: `TQuant.hpp` — `vbr` for exponent masks, NaN sentinels, limit constants.
→ Real usage: `TMov.hpp` — `vbr(vb16_zero, 0)` for padding zeros.
→ Real usage: `TRowReduceIdx.hpp` — `vbr` to initialize running max/min accumulators.
→ Real usage: `TGather.hpp` — `vbr` for offset constants in index computation.

---

## 2. vdup — Broadcast from Vector or Scalar (Predicated)

`vdup` has three forms, all predicated with `MODE_ZEROING` or `MODE_MERGING`.

### 2a. Scalar Broadcast (vdups)

```cpp
void vdup(vector_T &dst, scalar_type src, vector_bool mask, mode_type mode);
// dst[i] = mask[i] ? src : (mode == ZEROING ? 0 : dst[i])
```

Use when you need to broadcast a **runtime** scalar value (not known at compile time)
and need predicate control:

```cpp
// Broadcast scalar threshold to only active lanes
vdup(vreg_threshold, threshold_val, preg_active, MODE_ZEROING);
```

→ Real usage: `TSels.hpp` — `vdup(vregScalar, scalar, pReg, MODE_ZEROING)` before `vsel`.
→ Real usage: `TExpandS.hpp` — scalar expansion to vector for binary ops.

### 2b. Broadcast from Lowest Position (vdup POS_LOWEST)

```cpp
void vdup(vector_T &dst, vector_T src, vector_bool mask, POS_LOWEST, mode_type mode);
// dst[i] = mask[i] ? src[0] : (mode == ZEROING ? 0 : dst[i])
```

Broadcasts **element 0** (the lowest-index lane) of a source vector to all active lanes:

```cpp
// After vcmax produces scalar result at lane 0, broadcast to entire VL
vcmax(vreg_max, vreg_data, preg_all, MODE_ZEROING);  // max in lane 0
vdup(vreg_brc_max, vreg_max, preg_all, POS_LOWEST, MODE_ZEROING);
// Now all lanes contain the row max
```

→ Real usage: `TRowExpand.hpp` — broadcast first element of an unaligned load to all lanes.

### 2c. Broadcast from Highest Position (vdup POS_HIGHEST / vdupm)

```cpp
void vdup(vector_T &dst, vector_T src, vector_bool mask, POS_HIGHEST, mode_type mode);
// dst[i] = mask[i] ? src[VL-1] : ...
```

Less common, but useful when a reduce or scan produces a result at the last lane.

### MODE_ZEROING vs MODE_MERGING

| Mode | Behavior for inactive lanes | Use case |
|------|:---------------------------:|----------|
| `MODE_ZEROING` | Zeroed | Default — clean output with zeros outside mask |
| `MODE_MERGING` | Preserved from dst | When you want to keep prior values in unmasked lanes |

---

## 3. BRC Load — Broadcast from UB

When the value to broadcast is in **UB memory** (not a register), use the `BRC_BX` load
distribution mode. This loads 1 element from UB and broadcasts it to all VL lanes:

```cpp
vlds(vreg_brc, ptr, offset, BRC_B32, POST_UPDATE);
// Loads 1 fp32 element from ptr + offset, broadcasts to all 64 lanes
```

| Property | Value |
|----------|-------|
| Alignment | 1 element (not 32B like NORM) |
| Unit | LSU (load path) |
| Latency | 9-10 cycles |

**BRC vs vbr+vdup decision**:
- Value in UB → `BRC_BX` load (single instruction, no intermediate register)
- Compile-time constant → `vbr` (no memory access needed)
- Runtime scalar → `vdup` with scalar (no memory access needed)
- Result from a prior computation (in register) → `vdup POS_LOWEST`

→ See [load-dist-modes.md](load-dist-modes.md) for BRC_B8/B16/B32 alignment details.
→ Real usage: `exu_softmax_bench_kernel.cpp` — `vlds(brc_max, max_ptr, 1, BRC_B32, POST_UPDATE)`
  to broadcast each row's max for the exp subtraction.

---

## 4. Efficiency Comparison and Patterns

### Pattern: Initialize + Accumulate (Reduce Init)

```cpp
// Option A: vbr for compile-time min-float init (BEST for constants)
vbr(vreg_running_max, 0xFF800000);  // -Inf in fp32 hex

// Option B: vdup for runtime init
vdup(vreg_running_max, init_value, preg_all, MODE_ZEROING);

// Then accumulate across rows:
for (row = 0; row < M; ++row) {
    vlds(vreg_row, src, row * N, NORM);
    vmax(vreg_running_max, vreg_running_max, vreg_row, preg_all);
}
```

### Pattern: Scalar Broadcast for Scaling

```cpp
// If scale is in UB (common after reduce):
vlds(vreg_scale, scale_ptr, 0, BRC_B32);  // 1 load, broadcast

// If scale is a runtime scalar parameter:
vdup(vreg_scale, scale_param, preg_all, MODE_ZEROING);

// If scale is a compile-time constant (e.g., 1/sqrt(d)):
vbr(vreg_scale, 0x3D000000);  // 1/128 in fp32

// Then apply: vmuls is even better for scalar × vector
vmuls(vreg_out, vreg_data, scale_param, preg);  // no broadcast needed!
```

### When vmuls/vadds Is Better Than Broadcast + vmul/vadd

If you just need `vector * scalar` or `vector + scalar`, use the scalar-vector instructions
directly — they avoid the broadcast entirely:

```cpp
// BAD: 2 instructions (broadcast + multiply)
vbr(vreg_scale, scale_const);
vmul(vreg_out, vreg_data, vreg_scale, preg);

// GOOD: 1 instruction (scalar-vector multiply)
vmuls(vreg_out, vreg_data, scale_const, preg);
```

`vmuls`/`vadds`/`vsubs` take a scalar operand directly. Use broadcast only when the
scalar value will be reused across many different vector operations.

---

## 5. Performance Notes

All broadcast/duplicate instructions use the **MOV** sub-unit (except BRC loads which
use LSU). MOV round-robins between EXQ0 and EXQ1, so broadcasts dual-issue with ADD,
MUL, and LNEXP instructions.

In a typical loop body, broadcasts are usually setup operations done **before** the loop
or **once per iteration** at the start. The key optimization is to avoid per-iteration
broadcasts when a single pre-loop broadcast suffices.

The softmax fusion case study shows the impact clearly: the unfused path requires separate
VFs to load scalars (max, scale) from UB, while the fused path uses `BRC_B32` loads
inline within the loop, eliminating VF overhead entirely.

→ See [fa-softmax-fusion.md](../performance/case-studies/fa-softmax-fusion.md) — 66% SIMD reduction
  from fusing broadcast + compute into single VF.

---

## Related Documents

→ [load-dist-modes.md](load-dist-modes.md) — BRC_BX load modes for UB-based broadcast
→ [instruction-families.md](instruction-families.md) — MOV sub-unit details, vmuls/vadds signatures
→ [predicate-patterns.md](predicate-patterns.md) — Predicate setup for vdup masks
→ [index-generation-patterns.md](index-generation-patterns.md) — vci for index vector creation
