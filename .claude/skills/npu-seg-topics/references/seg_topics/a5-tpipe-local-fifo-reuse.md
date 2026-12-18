# A5 `TPipe` Local FIFO Reuse Analysis

## Scope

This note summarizes how to reuse the local FIFO buffers used by `TPipe` in
`include/pto/npu/a5/TPush.hpp` when a kernel defines multiple `TPipe` instances.

This document only discusses `TPipe`. It intentionally ignores `TMPipe`.

## Key Observation

`TPipe` does not allocate or own UB/L1 local memory by itself. It only stores base addresses passed in through
the constructor and then uses those addresses during `TPUSH` / `TPOP`.

So local FIFO reuse should be solved at the **buffer base assignment layer**, not by changing the producer or
consumer transfer logic.

## What the Code Does Today

`TPipe` binds the local FIFO bases through its constructor:

```cpp
PTO_INTERNAL explicit TPipe(__gm__ void *GM_SLOT_BUFFER, uint32_t C2V_CONSUMER_BUF, uint32_t V2C_CONSUMER_BUF)
    : fifo(GM_SLOT_BUFFER, C2V_CONSUMER_BUF, V2C_CONSUMER_BUF), prod(), cons()
{
    if constexpr (IsNoSplit) {
        cons.template free<TileSplitAxis::TILE_NO_SPLIT>();
    } else {
        cons.template free<TileSplitAxis::TILE_UP_DOWN>();
    }
}
```

The underlying `RingFIFO` is also only a holder of raw base pointers:

```cpp
template <int SlotSize, int SlotNum, int LocalSlotNum>
struct RingFIFO {
    __gm__ void *GM_SLOT_BUFFER = nullptr;
    uint32_t C2V_CONSUMER_BUF = 0x0;
    uint32_t V2C_CONSUMER_BUF = 0x0;

    PTO_INTERNAL RingFIFO(__gm__ void *gmSlotBuf, uint32_t c2vConsBuf, uint32_t v2cConBuf)
        : GM_SLOT_BUFFER(gmSlotBuf), C2V_CONSUMER_BUF(c2vConsBuf), V2C_CONSUMER_BUF(v2cConBuf)
    {}
};
```

The producer writes directly into the bound local FIFO region:

```cpp
TASSIGN(vecTile, (uint64_t)(fifo.C2V_CONSUMER_BUF + entryBase + entryOffset));
TMOV_IMPL<TileCons, TileProd, AccToVecMode::SingleModeVec0>(vecTile, tile);
```

The consumer also reads by directly rebinding to the same local region:

```cpp
uint64_t localTileBase = fifo.C2V_CONSUMER_BUF + entryBase + entryOffset;
TASSIGN_IMPL(tile, localTileBase);
```

This means multiple `TPipe` objects can reuse the same UB or L1 memory region, but only if their lifetimes do
not overlap in a conflicting way.

## Safe Reuse Rule

Reuse of one UB or L1 local FIFO region across multiple `TPipe` instances is safe only when all of the following
conditions hold:

1. The pipes are used in different execution phases.
2. The previous pipe has completed its producer/consumer handshake.
3. The shared memory region is large enough for the largest pipe bound to it.

The main risk is not aliasing of pointer values. The real risk is **overlapping lifetime** of FIFO producers or
consumers accessing the same local storage concurrently.

## Why Overlapping Lifetime Is Dangerous

`TPipe` constructor and destructor already participate in synchronization:

```cpp
PTO_INTERNAL explicit TPipe(__gm__ void *GM_SLOT_BUFFER, uint32_t C2V_CONSUMER_BUF, uint32_t V2C_CONSUMER_BUF)
    : fifo(GM_SLOT_BUFFER, C2V_CONSUMER_BUF, V2C_CONSUMER_BUF), prod(), cons()
{
    // consumer free on construct
}

PTO_INTERNAL ~TPipe()
{
    // producer allocate on destruct
}
```

So if two `TPipe` objects share the same local FIFO base and both remain live at the same time, their ownership of
that memory becomes unclear even if the kernel "intends" to use them sequentially.

## Recommended Solution

### 1. Use one shared UB/L1 arena per kernel

Instead of giving each `TPipe` a dedicated local FIFO buffer, define:

- one shared UB arena for C2V local FIFO use
- one shared L1 arena for V2C local FIFO use

Each `TPipe` receives a slice of that arena.

### 2. Reuse by phase, not by permanent pipe ownership

The best model is phased execution:

- Phase A constructs and uses a set of pipes
- Phase A completes all waits/frees
- the same UB/L1 region is then rebound to Phase B pipes

This avoids simultaneous ownership of the same local FIFO memory.

### 3. Size shared memory by max, not by sum

If pipes are never active concurrently, the required shared local FIFO size is:

- `max(required_ub_bytes(pipe_i))`
- `max(required_l1_bytes(pipe_i))`

not the sum across all pipes in the kernel.

For `TPipe`, the natural estimate is:

- UB bytes for C2V local FIFO: `SlotSize * SlotNum`
- L1 bytes for V2C local FIFO: `SlotSize * SlotNum`

If multiple pipes reuse the same region sequentially, reserve enough space for the largest one.

## Recommended Programming Pattern

### Good pattern: phase-scoped pipes

```cpp
{
    PipeA pipeA(gmA, sharedUbBase, sharedL1Base);
    // use pipeA
}

{
    PipeB pipeB(gmB, sharedUbBase, sharedL1Base);
    // reuse the same shared local FIFO base
}
```

This is safe because only one pipe owns the shared local FIFO region at a time.

### Bad pattern: overlapping pipe objects

```cpp
PipeA pipeA(gmA, sharedUbBase, sharedL1Base);
PipeB pipeB(gmB, sharedUbBase, sharedL1Base);
```

This is unsafe unless there is a very strict external guarantee that the two pipes will never overlap in producer,
consumer, constructor, or destructor activity. In practice, this pattern should be avoided.

## Suggested API Improvement

To support local FIFO reuse cleanly, the best enhancement is to separate:

- local memory planning
- pipe binding

### A. Add local memory requirement traits

Add a compile-time helper that tells how much UB/L1 local FIFO space a `TPipe` needs.

Example:

```cpp
template <typename Pipe>
struct PipeLocalMemRequirement {
    static constexpr uint32_t kUbBytes = /* ... */;
    static constexpr uint32_t kL1Bytes = /* ... */;
};
```

This makes it easy to size a shared kernel-level arena.

### B. Add a small shared local FIFO arena helper

Example:

```cpp
struct LocalFiFoArena {
    uint32_t ubBase;
    uint32_t l1Base;
    uint32_t ubOffset;
    uint32_t l1Offset;

    PTO_INTERNAL uint32_t AllocUb(uint32_t bytes, uint32_t align = 32);
    PTO_INTERNAL uint32_t AllocL1(uint32_t bytes, uint32_t align = 32);
    PTO_INTERNAL void ResetUb();
    PTO_INTERNAL void ResetL1();
};
```

This helper does not need to know anything about `TPUSH` or `TPOP`. It only manages local address slices.

### C. Optionally add rebind interfaces to `TPipe`

If long-lived pipe objects are desired, rebinding the local FIFO base is cleaner than reconstructing all pipes.

Possible interfaces:

```cpp
PTO_INTERNAL void BindC2VLocalBuffer(uint32_t ubBase);
PTO_INTERNAL void BindV2CLocalBuffer(uint32_t l1Base);
PTO_INTERNAL void BindLocalBuffers(uint32_t ubBase, uint32_t l1Base);
```

These interfaces would simply update:

- `fifo.C2V_CONSUMER_BUF`
- `fifo.V2C_CONSUMER_BUF`

No change is needed to the producer or consumer transfer logic.

## Minimal-Change Solution

If the goal is to reuse local FIFO memory with minimal framework changes, the simplest solution is:

1. Keep `TPipe`, `TPUSH`, and `TPOP` unchanged.
2. Add a kernel-level UB/L1 shared arena helper.
3. Construct `TPipe` objects only inside the phase that uses them.
4. Reuse the same UB/L1 base addresses for later phases after the previous pipe scope ends.

This gives memory reuse without touching the existing FIFO synchronization and transfer behavior.

## Recommended Long-Term Solution

For a cleaner reusable design, implement:

1. `PipeLocalMemRequirement<Pipe>`
2. `LocalFiFoArena`
3. phase-local `TPipe` construction using arena slices
4. optional `BindC2VLocalBuffer()` / `BindV2CLocalBuffer()` APIs

This keeps the current `TPUSH` / `TPOP` logic stable while making local FIFO reuse explicit and safe.

## Summary

The right way to reuse pipe local FIFO memory for multiple `TPipe` instances is:

- do not treat UB/L1 FIFO memory as owned by each pipe
- treat UB/L1 FIFO memory as a shared kernel-level resource
- bind `TPipe` instances to slices of that shared resource
- reuse the same slice only across non-overlapping phases

So the solution should be built around **shared local-memory planning and phase-scoped pipe binding**, not around
changing the core producer/consumer behavior in `TPush.hpp`.

## Example Kernel Usage

The following example shows the intended usage model:

- reserve one shared UB region for C2V local FIFO
- reserve one shared L1 region for V2C local FIFO
- construct two `TPipe` instances sequentially
- reuse the same UB/L1 bases in different phases

```cpp
using PipeA = pto::TPipe<
    0,                              // FlagID
    pto::Direction::DIR_C2V,        // Cube -> Vec through local UB FIFO
    32 * 64,                        // SlotSize in bytes
    2,                              // SlotNum
    2,                              // LocalSlotNum
    false,                          // IsNoSplit
    false>;                         // EN_UNIT_FLAG

using PipeB = pto::TPipe<
    4,                              // FlagID
    pto::Direction::DIR_V2C,        // Vec -> Cube through local L1 FIFO
    32 * 64,                        // SlotSize in bytes
    2,                              // SlotNum
    2,                              // LocalSlotNum
    false,                          // IsNoSplit
    false>;                         // EN_UNIT_FLAG

AICORE void KernelMain(__gm__ void* gmBufA, __gm__ void* gmBufB)
{
    // Shared local-memory plan for this kernel.
    // In a real kernel these bases come from the kernel's UB/L1 allocation scheme.
    uint32_t sharedUbBase = /* shared UB base address */;
    uint32_t sharedL1Base = /* shared L1 base address */;

    // Phase A: use PipeA on the shared local FIFO region.
    {
        PipeA pipeA(gmBufA, sharedUbBase, sharedL1Base);

        // Example:
        // TPUSH_IMPL(accTileA, pipeA);
        // TPOP_IMPL(vecTileA, pipeA);
        //
        // All producer/consumer work that uses pipeA must finish in this scope.
    }

    // Phase B: reuse the same local FIFO region for PipeB.
    {
        PipeB pipeB(gmBufB, sharedUbBase, sharedL1Base);

        // Example:
        // TPUSH_IMPL(vecTileB, pipeB);
        // TPOP_IMPL(matTileB, pipeB);
        //
        // pipeB reuses the same shared UB/L1 addresses after pipeA is out of scope.
    }
}
```

### Notes for this example

- `sharedUbBase` and `sharedL1Base` are shared resources at kernel scope, not dedicated allocations per pipe.
- `PipeA` and `PipeB` must not be active on the same shared local FIFO region at the same time.
- Reuse is safe because the two pipes are constructed in different scopes and therefore in different execution
  phases.
- If two pipes may overlap in execution, they must use different UB/L1 regions.
