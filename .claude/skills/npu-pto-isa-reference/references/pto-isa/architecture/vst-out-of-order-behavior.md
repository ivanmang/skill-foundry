# VST Out-of-Order Behavior

Hardware vector store (VST) instructions with overlapping destinations can execute out of order, causing intermittent data corruption on NPU.

---

## Table of Contents

1. [Symptom](#symptom)
2. [Root Cause](#root-cause)
3. [Reproduction](#reproduction)
4. [Solutions](#solutions)
5. [Summary](#summary)

---

## Symptom

When running on hardware (NPU), random zeros intermittently appear in the output of vector store (VST) operations. The issue is **non-deterministic** — the output may be correct on some runs and contain unexpected zeros on others.

This is **not limited to any single vector instruction** (e.g., VSELR). Any vector instruction whose result is written back via VST is affected if the subsequent stores have overlapping destinations.

---

## Root Cause

On hardware, VST instructions that write to **overlapping memory regions** can be executed **out of order**. The hardware pipeline does not guarantee that consecutive VST instructions complete in program order when their destination addresses overlap.

When two or more VST instructions target overlapping addresses:

1. A later VST may commit its result before an earlier one.
2. An earlier VST may then overwrite part of the valid data with stale or zero-initialized values.
3. Because pipeline scheduling is timing-dependent, the corruption is **intermittent** — it depends on runtime conditions such as memory bus contention and pipeline occupancy.

```
Program order         Actual execution (hardware)
──────────────        ──────────────────────────────
VST A → UB[0:64]     VST B → UB[32:96]   ← commits first
VST B → UB[32:96]    VST A → UB[0:64]    ← commits second, overwrites UB[32:64]
                                             with stale/zero data
```

---

## Reproduction

Issue multiple vector operations whose VST destinations overlap in memory and run repeatedly on hardware:

```cpp
// Two stores with overlapping UB destinations
TileVec<half, 4, 16> tile_a, tile_b;
TASSIGN(tile_a, 0x0000);   // UB offset 0
TASSIGN(tile_b, 0x0040);   // UB offset 64 — overlaps with tile_a

// Vector ops + stores — ordering not guaranteed on HW
VADD(tile_a, src0, src1);  // result stored via VST to UB[0:128]
VADD(tile_b, src2, src3);  // result stored via VST to UB[64:192]
// UB[64:128] is the overlapping region — may contain zeros
```

Some runs will produce correct results; others will show random zeros in the overlapping region.

---

## Solutions

### Option 1: Insert a Memory Barrier (`mem_bar`)

Place a `mem_bar` instruction between VST operations that may overlap. This forces the hardware to complete all preceding memory operations before issuing subsequent ones, restoring correct ordering.

```
VST ...   // first store
mem_bar   // enforce completion before next store
VST ...   // second store (overlapping region)
```

**Trade-off:** `mem_bar` stalls the pipeline and may reduce performance.

### Option 2: Eliminate Store Overlap (Preferred)

Reorganize register allocation (preg assignment) so that consecutive VST instructions write to **non-overlapping** memory regions. When there is no address overlap between stores, out-of-order completion is harmless because each store writes to an independent location.

```cpp
// Non-overlapping destinations — safe regardless of execution order
TileVec<half, 4, 16> tile_a, tile_b;
TASSIGN(tile_a, 0x0000);   // UB[0:128]
TASSIGN(tile_b, 0x0100);   // UB[256:384] — no overlap
```

This is the preferred solution as it avoids the performance penalty of memory barriers while preserving correctness.

---

## Summary

| Aspect | Detail |
|--------|--------|
| **Affected instructions** | All vector instructions whose results are written via VST |
| **Trigger condition** | Multiple VST instructions with overlapping destination addresses |
| **Symptom** | Intermittent random zeros in output |
| **Root cause** | Hardware out-of-order execution of overlapping stores |
| **Fix (correctness)** | Insert `mem_bar` between overlapping VST operations |
| **Fix (performance)** | Ensure VST destinations do not overlap by adjusting preg allocation |

## Related

- → [Memory Model](memory-model.md)
- → [A5 Architecture](a5.md)
- → [TASSIGN Instruction](../instructions/tassign.md)
