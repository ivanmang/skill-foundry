# VST Distribution Modes Reference

Complete reference for all `DistVST` enum values used with `vsts` / `vst` vector store intrinsics.
Every store writes from VRF (Vector Register File) to UB (Unified Buffer).

> **Compiler header**: `__clang_cce_vector_intrinsics.h` — `enum class DistVST { ... }`
> **VL (Vector Length)**: 256 bytes. Element counts per VL: 64 × B32, 128 × B16, 256 × B8.
> **Block**: 32 bytes. 8 blocks per VL.

---

## Key Rule: Stores Have Predicates

Unlike loads, **stores take a predicate register** (`Pg`) that controls which elements are
actually written. This is critical for partial-VL writes (e.g., last iteration with fewer
valid elements).

```cpp
vsts(src_reg, dst_ptr, count, NORM_B32, preg_b32_all, POST_UPDATE);
//                                      ^^^^^^^^^^^^ predicate required
```

---

## Quick Reference Table

| DistVST Mode | Element Width | Packing Ratio | Summary |
|-------------|:---:|:---:|---------|
| `NORM_B8` | B8 | 1:1 | Contiguous B8 store, 256 bytes |
| `NORM_B16` | B16 | 1:1 | Contiguous B16 store, 256 bytes |
| `NORM_B32` | B32 | 1:1 | Contiguous B32 store, 256 bytes |
| `ONEPT_B8` | B8 | — | Single-point B8 store |
| `ONEPT_B32` | B32 | — | Single-point B32 store |
| `PK_B16` | B16 | 2:1 (B32→B16) | Pack: 64 × B32 → 128 B of B16 |
| `PK_B32` | B32 | 2:1 (B32→B16) | Pack: 64 × B32 → 128 B output |
| `PK_B64` | B64 | 2:1 (B64→B32) | Pack: 32 × B64 → 128 B of B32 |
| `PK4_B32` | B32 | 4:1 (B32→B8) | Pack: 64 × B32 → 64 B of B8 |
| `INTLV_B8` | B8 | interleave | Interleave into 2-dest store |
| `INTLV_B16` | B16 | interleave | Interleave into 2-dest store |
| `INTLV_B32` | B32 | interleave | Interleave into 2-dest store |
| `MRG2CHN_B8` | B8 | merge 2ch | Merge 2 interleaved B8 channels |
| `MRG2CHN_B16` | B16 | merge 2ch | Merge 2 interleaved B16 channels |
| `MRG4CHN_B8` | B8 | merge 4ch | Merge 4 interleaved B8 channels |

---

## Detailed Mode Descriptions

### NORM_BX — Normal Contiguous Store (X = 8, 16, 32)

```cpp
vsts(src_reg, dst_ptr, count, NORM_B32, preg, POST_UPDATE);
vsts(src_reg, dst_ptr, count, NORM_B16, preg, POST_UPDATE);
vsts(src_reg, dst_ptr, count, NORM_B8, preg, POST_UPDATE);
```

Stores one full VL (256 bytes) to UB. The `count` parameter controls the stride for
`POST_UPDATE`. The predicate controls which elements are actually written.

**Important**: NORM stores always operate on a full 256-byte VL. Even `NORM_B8` writes
256 bytes = 256 × B8 elements. The `_B8/_B16/_B32` suffix indicates the **element granularity**
of the predicate, not the number of bytes stored.

**Live example** — softmax store of f16 result:
```cpp
vsts(vb16_out0, (__ubuf__ half *&)dst_ptr, ubN, NORM_B16, preg_b16_all, POST_UPDATE);
```

→ See [exu_softmax_bench](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp) line 164.

---

### PK_BX — Pack Stores (2:1 narrowing)

```cpp
vsts(src_reg, dst_ptr, count, PK_B32, preg, POST_UPDATE);   // B32→B16
vsts(src_reg, dst_ptr, count, PK_B16, preg, POST_UPDATE);   // B16→B8
vsts(src_reg, dst_ptr, count, PK_B64, preg, POST_UPDATE);   // B64→B32
```

Pack (narrow) each element to half its width during the store:

| Variant | VRF Element | UB Element | Bytes Written |
|---------|:----------:|:----------:|:------------:|
| `PK_B16` | B16 | B8 | 128 B |
| `PK_B32` | B32 | B16 | 128 B |
| `PK_B64` | B64 | B32 | 128 B |

The store writes **half the VL** in bytes (128 B instead of 256 B) because each element
is narrowed by 2×.

**Use case**: FP8 output packing after quantization — `vcvt` produces B32 results that
are packed to B16 FP8 output.

→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — `CalcQuantizedFP8Values_Unroll2` uses `PK_B32` for FP8 output.

---

### PK4_B32 — Quad-Pack Store (4:1 narrowing)

```cpp
vsts(src_reg, dst_ptr, count, PK4_B32, preg, POST_UPDATE);
```

Packs each B32 element down to B8 (4:1 ratio). 64 × B32 → 64 × B8 = 64 bytes written.

**Use case**: E8M0 exponent output in MXFP8 quantization.

→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — E8M0 exponent packing.
→ See [architecture/isa-reference.md](../architecture/isa-reference.md) — `PK4_B32` store encoding.

---

### INTLV_BX — Interleave Stores (X = 8, 16, 32)

```cpp
vsts(src_even, src_odd, dst_ptr, count, INTLV_B32, preg, POST_UPDATE);
```

The dual of DINTLV loads. Takes two source registers and interleaves their elements
during the store:

```
src_even: [a0  a2  a4  ...]
src_odd:  [a1  a3  a5  ...]
UB:       [a0  a1  a2  a3  a4  a5  ...]    (interleaved)
```

Writes 2 VLs (512 bytes) to UB.

**Use case**: Reassembling data that was previously split by DINTLV loads.

---

### MRG2CHN_BX / MRG4CHN_B8 — Merge Channel Stores

```cpp
vsts(src_reg, dst_ptr, count, MRG2CHN_B16, preg, POST_UPDATE);
vsts(src_reg, dst_ptr, count, MRG2CHN_B8, preg, POST_UPDATE);
vsts(src_reg, dst_ptr, count, MRG4CHN_B8, preg, POST_UPDATE);
```

The dual of SPLT2CHN/SPLT4CHN loads. Merges interleaved channel data back into
sequential block layout during the store.

**Use case**: Output of `vcvt` type conversion — after converting with even/odd (or 4-way)
channels, merge the channels back into contiguous block layout.

---

### Scalar/Buffered Stores — vstus / vstas

These are not part of the `DistVST` enum but are essential companion intrinsics:

```cpp
vstus(ureg, count, src_vreg, dst_ptr, POST_UPDATE);  // unbuffered scalar store
vstas(ureg, dst_ptr, offset, POST_UPDATE);            // flush accumulated buffer
```

`vstus` stores a small number of elements (typically from a cross-lane reduce result)
into a streaming buffer. `vstas` flushes the accumulated buffer to UB.

**Critical pattern**: After a series of `vcmax`/`vcadd` (which produce scalar-like outputs),
use `vstus` to accumulate results, then `vstas` to flush.

```cpp
for (int i = 0; i < rows; ++i) {
    vcmax(v_max, v_data, preg, MODE_ZEROING);
    vstus(ureg, 1, v_max, max_ptr, POST_UPDATE);
}
vstas(ureg, max_ptr, 0, POST_UPDATE);
mem_bar(VST_VLD);
```

→ See [exu_softmax_bench](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp) lines 105-109.
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — `AbsReduceMax` uses `vstus`/`vstas` for group-max accumulation.

---

## Pattern: Explicit DN Packing for MX-Group Outputs

When a downstream consumer (e.g. cube/MMAD with MX scales) requires a **DN-ordered**
narrowing-pack output (MX groups contiguous along rows), do **not** use a
per-iteration `PK*_BN` store loop. That emits ND byte order (lane-minor groups)
and only happens to produce the right layout if a compile-time peephole fuses
the multiple stores into a single packed one — which is fragile and silently
breaks across compiler versions.

**Anti-pattern** (relies on compiler peephole, ND byte order without it):

```cpp
for (uint16_t i = 0; i < NUM_CHUNKS; ++i) {
    /* …compute vb32_chunk_byte… */
    vsts(vb32_chunk_byte, expPtr, i * elemPerVL / 4, PK4_B32, preg);   // ← danger
}
```

**Correct pattern** — pack in registers, single `NORM_BN` store:

```cpp
vector_s32 vb32_packed;
vbr(vb32_packed, 0);

for (uint16_t i = 0; i < NUM_CHUNKS; ++i) {
    /* …compute vb32_chunk_byte (low byte holds the value)… */
    vshls((vector_u32 &)vb32_chunk_byte, (vector_u32 &)vb32_chunk_byte,
          static_cast<int>(i * 8), preg, MODE_ZEROING);
    vor(vb32_packed, vb32_packed, vb32_chunk_byte, preg);
}
vsts(vb32_packed, expPtr, 0, NORM_B32, preg);
```

Resulting per-B32 word: `byte0=chunk0[lane], byte1=chunk1[lane], byte2=chunk2[lane],
byte3=chunk3[lane]` — i.e. MX groups stride along rows (DN-consistent).

This pattern generalises to any `B32 → 4×B8` or `B32 → 2×B16` (use `PK_B32` shifts
of 0/16) narrowing where the consumer expects row-contiguous groups. The ND
counterpart — where `PK4_B32` directly *is* the correct emission — applies only
when the downstream consumer reads ND-ordered (column-stride) groups.

**Diagnostic fingerprint** when this rule is violated: output is the transpose
of the expected layout, e.g. `FAIL[r·N+c] = PASS[(2r + 1{c≥N/2})·N + (c mod N/2)]`
for a 64-byte-half rotation.

→ Full case study: [`performance/case-studies/fa-mxfp8-dn-softmax-fusion.md`](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md) §9c.

---

## Load ↔ Store Mode Duality

| Load Mode | Store Dual | Pattern |
|-----------|-----------|---------|
| `DINTLV_BX` | `INTLV_BX` | Split even/odd ↔ Merge even/odd |
| `UNPK_BX` | `PK_BX` | Widen (½ VL → full) ↔ Narrow (full → ½ VL) |
| `UNPK4_B8` | `PK4_B32` | Quad-repeat ↔ Quad-pack |
| `SPLT2CHN_BX` | `MRG2CHN_BX` | Channel split ↔ Channel merge |
| `SPLT4CHN_B8` | `MRG4CHN_B8` | 4-channel split ↔ 4-channel merge |
| `NORM` | `NORM_BX` | Contiguous ↔ Contiguous |
| `BRC_BX` | — | Broadcast (no store dual) |
| `E2B_BX` | — | Element-to-block (no store dual) |
| `BLK` | — | Block broadcast (no store dual) |

---

## ECC Read-Modify-Write Penalty

When writing with a predicate that does not cover a full 32-byte block, the hardware
performs a **read-modify-write** (RMW) on the affected UB block: it reads the existing
block, modifies only the predicated bytes, and writes back. This adds latency.

To avoid RMW overhead:
- Align store addresses to 32-byte boundaries
- Prefer full-block predicates when possible
- If partial writes are unavoidable, batch them to minimize RMW frequency

→ See [performance/prediction.md](../performance/prediction.md) for ECC RMW impact on cycle estimation.
→ See [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) for UB bank conflict model.

---

## Related Documents

→ [load-dist-modes.md](load-dist-modes.md) — Load distribution modes (the read-side complement)
→ [architecture/isa-reference.md](../architecture/isa-reference.md) — How store modes appear in simulator log dumps
→ [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.3 — VST throughput/latency (9 cycles)
→ [debugging/ub-predicate-debugging.md](../debugging/ub-predicate-debugging.md) — Debugging predicate/store issues
