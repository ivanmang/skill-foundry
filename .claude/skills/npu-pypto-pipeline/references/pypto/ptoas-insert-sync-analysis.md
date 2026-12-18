# PTOAS InsertSync Pass Analysis (A5 Architecture)

## 1. Overview

The `PTOInsertSync` pass in PTOAS automatically inserts synchronization primitives (`set_flag`/`wait_flag`/`pipe_barrier`) between PTO IR operations based on data dependencies and pipeline assignments. This document focuses on **A5 architecture** specifics.

---

## 2. Core Terminology

### 2.1 Node (InstanceElement)

A **Node** represents a single schedulable operation in the synchronization IR. Each PTO instruction becomes one node.

**Node Types:**
| Type | Description | Example |
|------|-------------|---------|
| `COMPOUND` | Actual compute/transfer instruction | `pto.tload`, `pto.tadd`, `pto.tmatmul` |
| `LOOP` | Loop boundary marker | `LOOP_BEGIN`, `LOOP_END` with begin/end indices |
| `BRANCH` | Branch boundary marker | `scf.if` begin/else/end |
| `PLACE_HOLDER` | Virtual node for sync analysis | Else block placeholder |

### 2.2 SyncGroup (Dependency Group)

A **SyncGroup** represents a producer-consumer dependency that requires synchronization. Each group tracks:
- Source pipeline (producer)
- Destination pipeline (consumer)
- Buffer/memory dependency (via alias analysis)
- Dependency type (RAW, WAR, WAW)

**SyncGroup Count:** Number of unique dependency edges found during analysis.

### 2.3 ActiveOp (Active Synchronization Operation)

An **ActiveOp** is a sync operation that survives redundancy elimination and gets emitted to the final IR.

**ActiveOp Types:**
| Type | Instruction | Description |
|------|-------------|-------------|
| `set` | `pto.set_flag` | Producer signals completion |
| `wait` | `pto.wait_flag` | Consumer waits for signal |
| `barrier` | `pto.pipe_barrier` | Pipeline barrier (single pipe or ALL) |
| `blockSet` | `set_intra_block` | Inter-core set (AIC↔AIV) |
| `blockWait` | `wait_intra_block` | Inter-core wait (AIC↔AIV) |
| `blockAll` | Block barrier | Full inter-core barrier |

**ActiveOp Stats Format:**
```
activeOps=N (set=X, wait=Y, barrier=Z, blockSet=A, blockWait=B, blockAll=C)
```

---

## 3. InsertSync Pass Phases

The pass runs in 5 phases, each producing debug output:

### Phase 1: After Translator
Builds the node list from PTO IR operations:
```
// === [PTOInsertSync Debug] After Translator === //
// nodes=21, syncGroups=0, activeOps=0
[   0] COMPOUND pto.texpands [PIPE_V]
[   1] LOOP LOOP_BEGIN (begin=1, end=8)
  [   2] COMPOUND pto.tload [PIPE_MTE2]
  [   3] COMPOUND pto.tcvt [PIPE_V]
...
```

### Phase 2: After Analysis
Dependency analysis finds required syncs:
```
// === [PTOInsertSync Debug] After Analysis === //
// nodes=21, syncGroups=19, activeOps=26 (set=7, wait=7, barrier=12, ...)
[   2] COMPOUND pto.tload [PIPE_MTE2]
  PRE : wait_flag <PIPE_V -> PIPE_MTE2> idx=5 forEnd=8 eventIdNum=2
  POST: set_flag <PIPE_MTE2 -> PIPE_V> idx=0
```

### Phase 3: After Sync Motion
Optimizes sync placement (hoisting/sinking):
- Moves syncs out of loops when safe
- Coalesces redundant syncs

### Phase 4: After Remove Redundant Sync
Eliminates unnecessary syncs based on dominance analysis.

### Phase 5: After EventId Allocation
Assigns hardware event IDs (0-7 per pipeline pair):
```
// === [PTOInsertSync Debug] After EventId Allocation === //
[   2] COMPOUND pto.tload [PIPE_MTE2]
  PRE : wait_flag <PIPE_V -> PIPE_MTE2> idx=5 forEnd=8 eventIdNum=2 eventIds=[0,1]
  POST: set_flag <PIPE_MTE2 -> PIPE_V> idx=0 eventIds=[0]
```

**Key Fields:**
- `eventIdNum=2`: Uses 2 event IDs for double-buffering in loop
- `eventIds=[0,1]`: Specific IDs assigned
- `forEnd=8`: Loop end node index (for loop-scoped syncs)

---

## 4. A5 Vector Pipeline Sync (NO pipe_barrier(PIPE_V) Needed!)

### 4.1 VF Block Implicit Dependency

On **A5**, vector operations are grouped into **VF (Vector Function) blocks** by the compiler. Within a single VF block:

- **Dependencies are automatically maintained** by hardware instruction ordering
- **NO `pipe_barrier(PIPE_V)` is needed** between consecutive vector ops
- Compiler fuses multiple TADDs/TMULs/etc. into one VF block for efficiency

```cpp
// These are fused into ONE VF block - no sync needed between them!
TADD(dst, src0, src1);   // VF instruction 1
TMUL(dst2, dst, src2);   // VF instruction 2 (reads dst written by #1)
TADD(dst3, dst2, src3);  // VF instruction 3 (reads dst2 written by #2)
// Hardware maintains RAW dependency within VF block
```

**Key Finding (from EPC benchmarks):**
- 10 chained TADDs → fused into 1 VF block → 59.2 cycles total (vs 435×10 = 4350 if separate)
- `pipe_barrier(PIPE_ALL)` forces VF boundary, breaking fusion

### 4.2 UB→UB Dependency: mem_bar(VST_VLD)

For **UB-to-UB** data dependency **within** a VF block where the pto-isa library implementation internally uses a temporary buffer (e.g., `TColSum` uses intermediate UB storage), the library adds `mem_bar()` manually:

```cpp
// Inside TColSum implementation (pto-isa library)
// Uses tmp buffer for partial reduction, needs mem_bar for correctness
// ... vector store to tmp ...
mem_bar(VST_VLD);   // UB→UB RAW dependency
// ... vector load from tmp ...
```

**mem_bar types:**
| Type | Usage |
|------|-------|
| `VST_VLD` | Vector Store → Vector Load (UB→UB RAW) |
| `VLD_VST` | Vector Load → Vector Store (UB→UB WAR) |

**Found in pto-isa A5:**
```cpp
// TColSum.hpp — uses tmp buffer for column reduction
mem_bar(VST_VLD);

// TConcat.hpp — concatenates tiles via intermediate storage
mem_bar(VST_VLD);

// TMov.hpp — UB-to-UB copy
mem_bar(VST_VLD);

// TPartBinOps.hpp — partial tile operations
mem_bar(VST_VLD);
```

**Note:** If two separate VFs both touch the same UB region, compiler auto-fusion handles the dependency. The `mem_bar` is only needed when a **single VF's implementation** uses internal tmp buffers.

### 4.3 When pipe_barrier IS Still Needed

`pipe_barrier` is needed for **cross-pipeline** sync (not V→V):

| Barrier Type | Usage |
|--------------|-------|
| `pipe_barrier[PIPE_MTE3]` | Wait for previous TSTORE to complete |
| `pipe_barrier[PIPE_ALL]` | Full sync (all pipelines) at kernel end |

---

## 5. Event ID Allocation (set_flag/wait_flag)

### 5.1 Mechanism: Event Queue

`set_flag`/`wait_flag` uses an **event queue** mechanism:

- `set_flag(src_pipe, dst_pipe, event_id)` — Enqueue event to the queue
- `wait_flag(src_pipe, dst_pipe, event_id)` — Dequeue event (blocks if queue empty)
- **Queue-based:** FIFO ordering, can have multiple outstanding events per ID

Each pipeline pair (src, dst) has **8 hardware event IDs** (0-7):

```cpp
// Event pool key = (dst << 8) | src + 1
int ScopePair(const SyncOperation *s) {
    auto srcT = static_cast<unsigned>(s->GetActualSrcPipe());
    auto dstT = static_cast<unsigned>(s->GetActualDstPipe());
    return static_cast<int>(((dstT << 8U) | srcT) + 1U);
}
```

### 5.2 Loop Double-Buffering Pattern

For loops, the pass allocates 2 IDs per dependency for ping-pong buffering:

```mlir
// Before loop: pre-signal both IDs
pto.set_flag[<PIPE_V>, <PIPE_MTE2>, <EVENT_ID0>]
pto.set_flag[<PIPE_V>, <PIPE_MTE2>, <EVENT_ID1>]

scf.for %i = 0 to 64 step 1 {
    // Compute which ID to use this iteration
    %idx = arith.remui %i, 2 : index  // 0 or 1
    
    // Wait for previous iteration's buffer to be free
    pto.wait_flag[<PIPE_V>, <PIPE_MTE2>, <EVENT_ID0>]  // or ID1 based on idx
    pto.tload ...
    pto.set_flag[<PIPE_MTE2>, <PIPE_V>, <EVENT_ID0>]
    
    pto.wait_flag[<PIPE_MTE2>, <PIPE_V>, <EVENT_ID0>]
    pto.tcvt ...
    pto.set_flag[<PIPE_V>, <PIPE_MTE2>, <EVENT_ID0>]   // Signal buffer free
}

// After loop: drain remaining signals
pto.wait_flag[<PIPE_V>, <PIPE_MTE2>, <EVENT_ID0>]
pto.wait_flag[<PIPE_V>, <PIPE_MTE2>, <EVENT_ID1>]
```

### 5.3 Forward vs backward: different pipeline pairs (not “8 IDs total”)

**Hardware rule:** Event IDs are allocated per **directed** pipeline pair `(src_pipe, dst_pipe)`. The PTOAS scope key is `((dst << 8) | src) + 1`, so **the same two pipes in opposite order are two different pools**:

| Logical edge | Producer → Consumer | Pool size |
|--------------|----------------------|-----------|
| “Backward” (buffer free for next load) | `PIPE_V` → `PIPE_MTE2` | **8 IDs** (0–7) |
| “Forward” (load finished, data ready for V) | `PIPE_MTE2` → `PIPE_V` | **8 IDs** (0–7) |

So between **MTE2** and **V** you do **not** share one global set of eight tokens across both directions. You get **up to eight concurrent event IDs per direction** on that link, independently.

**Implication for preload / multi-buffer:**

- **Up to 8 concurrent “data ready” signals** after `TLOAD` (all on **`MTE2 → V`**) can each use a distinct `EVENT_ID0`…`EVENT_ID7` — **yes**, the hardware allows eight in-flight completions on that pair.
- **Separately**, **up to eight concurrent “UB slot free” signals** before the next `TLOAD` (all on **`V → MTE2`**) can use **their own** eight IDs.

**Why deep prefetch still hits pressure:** PTOAS often allocates **two** `V → MTE2` IDs per buffer for **loop-scoped** double-buffering (`eventIdNum=2` in debug). Then four input buffers already consume **8** IDs on **`V → MTE2`** alone; a fifth concurrent buffer needs a fallback (`pipe_barrier`) even though **`MTE2 → V`** might still have free IDs. Exhaustion is **per pair**, and the compiler’s **loop doubling** multiplies **`V → MTE2`** usage first in the verified 5-buffer test (Section 8.3).

**Design takeaway:** Treat **load-side** (MTE2↔V on **input** UB tiles) and **store-side** (V↔MTE3 on **output** UB tiles) as **different dependency chains**. Using one index `b` for both `buf[b]` and `out[b]` in the same loop is fine logically, but **sync resources** should not be “reused” across **MTE2→V→compute→MTE3** as if it were one stage — otherwise the schedule collapses toward **serializing** “preload → compute → store” per iteration. Prefer **separate ID or buffer-id namespaces** for **input** vs **output** buffers (e.g. `in_buf[b]` vs `out[b]` event/buffer IDs) so MTE2, vector compute, and MTE3 can stay software-pipelined.

### 5.4 Event ID Pressure Example

From `decode_projection_incore_0.pto` (RMSNorm kernel):

| Pipeline Pair | IDs Used | Purpose |
|---------------|----------|---------|
| V → MTE2 | 0, 1, 2 | Loop 1 double-buffer + inter-loop |
| MTE2 → V | 0, 1, 2 | Load→Compute deps in both loops |
| V → MTE3 | 0 | Compute→Store |
| MTE3 → MTE2 | 0, 1 | Store→Load WAR in loop 2 |

**Max IDs per pair: 3** (well under 8 limit)

### 5.5 PTO-AS source: `GetEventIdNum`, `eventIdNum = 2`, and `PIPE_ALL` fallback

This section matches the **checked-out PTO-AS tree** (e.g. `~/PTOAS-official` on build servers). There is **no** literal `if (n_buffer == 5)`; pressure comes from **`eventIdNum`** × **number of concurrent syncs** per pipeline pair.

**Where `eventIdNum` is chosen (analysis phase)**

- **File:** `lib/PTO/Transforms/InsertSync/InsertSyncAnalysis.cpp`
- **`InsertSyncAnalysis::GetEventIdNum(DepBaseMemInfoPairVec)`** returns **`2`** if **either** side of a dependency is **VEC** or **MAT** (on-chip local), else **`1`**:

```cpp
int InsertSyncAnalysis::GetEventIdNum(const DepBaseMemInfoPairVec &depBaseMemInfosVec) {
  for (const auto &pair : depBaseMemInfosVec) {
    bool isLocalA =
        pair.first && (pair.first->scope == pto::AddressSpace::MAT ||
                       pair.first->scope == pto::AddressSpace::VEC);
    bool isLocalB =
        pair.second && (pair.second->scope == pto::AddressSpace::MAT ||
                        pair.second->scope == pto::AddressSpace::VEC);
    if (isLocalA || isLocalB) return 2;
  }
  return 1;
}
```

- **`InsertSyncOperation`** assigns that to both **`setOp`** and **`waitOp`** only when the sync is **loop-scoped** (`forEndIndex.has_value()`):

```cpp
if (forEndIndex.has_value()) {
  int eventIdNum = GetEventIdNum(depBaseMemInfosVec);
  setOp->eventIdNum = eventIdNum;
  waitOp->eventIdNum = eventIdNum;
}
```

So **UB-heavy preload** inside a `scf.for` typically gets **`eventIdNum = 2`** per inserted edge — the **“ping-pong”** behavior is **encoded here**, not by counting “how many buffers” in the schedule.

**Where the hardware pool and fallback are implemented (allocation phase)**

- **File:** `include/PTO/Transforms/InsertSync/SyncEventIdAllocation.h` — `constexpr const uint kTotalEventIdNum = 8;`
- **File:** `lib/PTO/Transforms/InsertSync/SyncEventIdAllocation.cpp` — static **`reservedEventIdNum`** may reduce the compiler-visible range on some pairs (e.g. reserve **1** id on **`MTE2 → V`** → **7** usable indices).
- **`SetEventId`**: if **`GetAvailableEventId`** cannot satisfy **`sync->eventIdNum`**, it **returns without filling `eventIds`**.
- **`Allocate()`** ends with **`ChangeNoEventIdSyncToPipeAll()`** (comment in source: downgrade when still no id): for **`SET_EVENT`** with **empty `eventIds`**, the paired **wait** is turned into a **`PIPE_BARRIER`** with **`PIPE_ALL`** via **`SyncOperation::SetPipeAll()`** (`lib/PTO/Transforms/InsertSync/SyncCommon.cpp`).

That is what shows up in **InsertSync debug / MLIR** as **`pipe_barrier` / `PIPE_ALL`** when the **8 (or 7) id budget** is exhausted — **not** a separate “n > 4 buffer” rule in the analysis pass.

### 5.6 Five-buffer preload: five *event* IDs can be enough; buffer IDs are not mandatory for “fixing 5”

**Hardware:** Up to **8** event ids **per directed pipeline pair** (minus any **pair-specific reservation**). A **static preload wave** with **five** distinct UB buffers could in principle use **five** different event indices on **`V → MTE2`** (and similarly on other edges) **if** lifetimes are scheduled so that **one id per buffer** suffices — **5 < 8**, so **event-based** sync **can** encode that pattern **without** reaching for **buffer ids**.

**What goes wrong today:** **`GetEventIdNum` → 2** for typical **VEC/MAT** loop deps makes the allocator request **two** ids per **loop-scoped** `set`/`wait` pair. Then **5 buffers × 2 = 10** id-slots of demand on a single pair **before** reservations → **exhaustion** and **`ChangeNoEventIdSyncToPipeAll`**. That is a **compiler policy** (always **2** for those scopes), **not** proof that **five** concurrent buffers **require** ten hardware tokens in every schedule.

**Buffer ids (`get_buf` / `rls_buf`, 32-wide pool):** Use them when you want **explicit acquire/release**, **clear naming of dependency scope**, or **patterns** that map better to **buffer tokens** than to **pair-scoped event queues**. They are **not** strictly required **only** because **`n = 5`** — the more direct fix for **preload-in-a-loop** is **schedule-aware** **`eventIdNum`** (e.g. **1** for a full wave, or **per-buffer** ids without the **2×** default) inside **InsertSync**, as discussed with PTO-AS maintainers.

---

## 6. A5 Block Sync (set_intra_block/wait_intra_block)

**IMPORTANT:** Block sync (inter-core AIC↔AIV) uses a **completely different mechanism** from set_flag/wait_flag:

| Feature | set_flag/wait_flag | set_intra_block/wait_intra_block |
|---------|-------------------|----------------------------------|
| **ID Pool** | 8 IDs (0-7) per pipeline pair | **16 IDs per direction** (C↔V0, C↔V1) |
| **Scope** | Intra-core (within same AI core) | **Inter-core** (AIC↔AIV) |
| **Mechanism** | **Event queue** (FIFO) | **4-bit semaphore counter** (0-15) |
| **Max Outstanding** | Queue depth | **15 slots** (4-bit counter limit) |
| **Used by** | TLOAD/TSTORE/compute sync | **TPUSH/TPOP/TFREE** |

### 6.1 Mechanism: 4-bit Semaphore Counter

Each block sync ID has a **4-bit counter** (values 0-15):
- `set_intra_block(pipe, id)` — **Increment** counter (producer signals data ready)
- `wait_intra_block(pipe, id)` — **Decrement** counter (blocks if counter == 0)
- Maximum outstanding: **15 slots** per semaphore ID

```
Semaphore value range: 0-15

    - Value 0: No slots available (consumer blocks on wait_intra_block)
    - Value 1-15: N slots available
    - Maximum outstanding per direction: 15
```

### 6.2 Block Sync ID Layout (Split 1:2 / Combine 2:1)

**A5 supports:**
- **Split 1:2 (C→V):** Cube sends to **both** Vec0 and Vec1 simultaneously
- **Combine 2:1 (V→C):** Both Vec0 and Vec1 send to Cube (Cube waits for both)

**16 IDs total** shared across the cluster (not per Vec core):

**TPUSH/TPOP ID allocation (per bidirectional FIFO):**
| ID | Direction | Purpose |
|----|-----------|---------|
| FlagID | C→V | Cube signals data ready (broadcast to V0+V1) |
| FlagID+1 | C→V | Vector signals slot free to Cube |
| FlagID+2 | V→C | Vector signals data ready (combine from V0+V1) |
| FlagID+3 | V→C | Cube signals slot free to Vector |

**Bidirectional FIFO capacity:**
- 4 IDs per bidirectional FIFO
- 16 IDs total → **max 4 bidirectional FIFOs** per cluster

### 6.3 Block Sync Pipelines (NOT PIPE_S!)

On A5, `tpush`/`tpop` inter-core sync uses **actual data movement pipelines**:

| Direction | Transfer Type | Producer Pipe | Consumer Pipe |
|-----------|---------------|---------------|---------------|
| C2V (Cube→Vec) | L0C→UB (TMOV) | **PIPE_FIX** | **PIPE_V** |
| C2V_GM | L0C→GM→UB | PIPE_FIX | PIPE_MTE2 |
| V2C (Vec→Cube) | UB→L1 (TINSERT) | **PIPE_MTE3** | **PIPE_MTE1** |
| V2C_GM | UB→GM→L1 | PIPE_MTE3 | PIPE_MTE2 |
| V2C_CTRL | Control signal | PIPE_S | PIPE_S |

### 6.4 pto-isa A5 TPush/TPop Implementation

From `~/pto-isa/include/pto/npu/a5/TPush.hpp`:

```cpp
// Producer::record() - Signal data ready (increment semaphore)
template <TileSplitAxis Split>
PTO_INTERNAL void record() const {
    if constexpr (is_c2v) {
#ifdef __DAV_CUBE__
        // Cube → Vec: Cube sets on PIPE_FIX
        set_intra_block(PIPE_FIX, FlagID);
        set_intra_block(PIPE_FIX, FlagID + VEC_CORE_ID_OFFSET);  // +16 for Vec1
#endif
    } else if constexpr (is_v2c_gm || is_v2c_mat) {
        // Vec → Cube: Vec sets on PIPE_MTE3
        set_intra_block(PIPE_MTE3, FlagID);
    }
}

// Consumer::wait() - Wait for data (decrement semaphore, block if 0)
template <TileSplitAxis Split>
PTO_INTERNAL void wait() const {
    if constexpr (is_c2v_ub) {
#ifdef __DAV_VEC__
        // Vec waits on PIPE_V
        wait_intra_block(PIPE_V, FlagID);
#endif
    } else if constexpr (is_v2c_mat) {
#ifdef __DAV_CUBE__
        // Cube waits on PIPE_MTE1
        wait_intra_block(PIPE_MTE1, FlagID);
        wait_intra_block(PIPE_MTE1, FlagID + VEC_CORE_ID_OFFSET);
#endif
    }
}

// Consumer::free() - Signal buffer released (increment semaphore)
template <TileSplitAxis Split>
PTO_INTERNAL void free() const {
    if constexpr (is_c2v_ub) {
#ifdef __DAV_VEC__
        set_intra_block(PIPE_V, FlagID + 1);  // Free signal
#endif
    } else if constexpr (is_v2c_gm || is_v2c_mat) {
#ifdef __DAV_CUBE__
        set_intra_block(PIPE_MTE1, FlagID + 1);  // Free signal
#endif
    }
}
```

---

## 7. Qwen3 Decode Incore Function Analysis

### 7.1 decode_projection_incore_0 (RMSNorm - Vector Only)

**Input:** `decode_projection_incore_0.pto`  
**Type:** AIV (Vector kernel)  
**Kernel Kind:** `vector`

**Node/SyncGroup/ActiveOp Progression:**

| Phase | Nodes | SyncGroups | ActiveOps (set/wait/barrier) |
|-------|-------|------------|------------------------------|
| After Translator | 21 | 0 | 0 (0/0/0) |
| After Analysis | 21 | 19 | 26 (7/7/12) |
| After Sync Motion | 21 | 19 | 26 (7/7/12) |
| After Remove Redundant | 21 | 19 | 26 (7/7/12) |
| After EventId Allocation | 21 | 23 | 34 (11/11/12) |

**Note:** EventId Allocation adds 4 extra set/wait pairs for loop pre-signaling.

### 7.2 IR Node List with Sync Annotations

```
[   0] COMPOUND pto.texpands [PIPE_V]
       PRE: set_flag[V->MTE2, ID0]     // Pre-signal loop 1
       PRE: set_flag[V->MTE2, ID1]     // Double-buffer
       PRE: set_flag[MTE3->MTE2, ID0]  // Pre-signal loop 2
       PRE: set_flag[MTE3->MTE2, ID1]  // Double-buffer

[   1] LOOP LOOP_BEGIN (begin=1, end=8) -- sq_sum reduction loop
  [   2] COMPOUND pto.tload [PIPE_MTE2]
         PRE : wait_flag[V->MTE2] eventIds=[0,1]   // Wait for UB buffer free
         POST: set_flag[MTE2->V, ID0]              // Signal load complete
  [   3] COMPOUND pto.tcvt [PIPE_V]
         PRE : wait_flag[MTE2->V, ID0]             // Wait for load
         POST: set_flag[V->MTE2] eventIds=[0,1]   // Signal UB consumed
  [   4] COMPOUND pto.tmul [PIPE_V]
  [   5] COMPOUND pto.trowsum [PIPE_V]
  [   6] COMPOUND pto.tadd [PIPE_V]
  [   7] COMPOUND pto.tmov [PIPE_V]
[   8] LOOP LOOP_END
       POST: set_flag[V->MTE2, ID2]                // Inter-loop sync

[   9] COMPOUND pto.tmuls [PIPE_V]
[  10] COMPOUND pto.tadds [PIPE_V]
[  11] COMPOUND pto.trsqrt [PIPE_V]

[  12] LOOP LOOP_BEGIN (begin=12, end=20) -- normalization loop
       PRE : wait_flag[V->MTE2, ID2]               // Wait for inter-loop
  [  13] COMPOUND pto.tload [PIPE_MTE2] -- hidden_states
         PRE : wait_flag[MTE3->MTE2] eventIds=[0,1] // Wait for prev store
         POST: set_flag[MTE2->V, ID1]
  [  14] COMPOUND pto.tcvt [PIPE_V]
         PRE : wait_flag[MTE2->V, ID1]
  [  15] COMPOUND pto.tload [PIPE_MTE2] -- gamma weights
         POST: set_flag[MTE2->V, ID2]
  [  16] COMPOUND pto.trowexpandmul [PIPE_V]
  [  17] COMPOUND pto.tcolexpandmul [PIPE_V]
         PRE : wait_flag[MTE2->V, ID2]             // Wait for gamma load
  [  18] COMPOUND pto.tcvt [PIPE_V]
         POST: set_flag[V->MTE3, ID0]              // Signal compute done
  [  19] COMPOUND pto.tstore [PIPE_MTE3]
         PRE : wait_flag[V->MTE3, ID0]
         PRE : pipe_barrier[MTE3->MTE3]            // WAW on output
         POST: set_flag[MTE3->MTE2] eventIds=[0,1] // Signal store done
[  20] LOOP LOOP_END
       POST: pipe_barrier[PIPE_ALL]                // Tail barrier
       POST: wait_flag[V->MTE2, ID0]               // Drain loop 1
       POST: wait_flag[V->MTE2, ID1]
       POST: wait_flag[MTE3->MTE2, ID0]            // Drain loop 2
       POST: wait_flag[MTE3->MTE2, ID1]
```

### 7.3 Event ID Usage by Pipeline Pair

| Pipeline Pair | Max IDs | IDs Used | Usage Pattern |
|---------------|---------|----------|---------------|
| V → MTE2 | 8 | 3 | 0,1 (loop1 double-buf), 2 (inter-loop) |
| MTE2 → V | 8 | 3 | 0 (loop1), 1,2 (loop2 double-buf) |
| V → MTE3 | 8 | 1 | 0 (compute→store) |
| MTE3 → MTE2 | 8 | 2 | 0,1 (store→load double-buf) |

**Conclusion:** Max 3 IDs per pair, well under 8-ID limit.

---

## 8. Performance Risks and Analysis

### 8.1 Risk: Event ID Exhaustion (set_flag/wait_flag)

**Problem:** With only **8 IDs per pipeline pair**, aggressive loop unrolling can exhaust IDs.

**Detailed Example: 16x Unroll Exhaustion**

```
Original loop (double-buffer with 2 IDs):
for i in range(N):
    wait_flag[V->MTE2, ID_0/1]   // Alternating IDs
    buf = tload(src[i])
    set_flag[MTE2->V, ID_0/1]
    wait_flag[MTE2->V, ID_0/1]
    out = compute(buf)
    set_flag[V->MTE2, ID_0/1]

After 16x unroll (PROBLEMATIC):
for i in range(0, N, 16):
    // Iteration 0
    wait_flag[V->MTE2, ID_0]
    buf0 = tload(src[i+0])
    set_flag[MTE2->V, ID_0]     // ID 0 lifetime: tload → compute
    
    // Iteration 1
    wait_flag[V->MTE2, ID_1]
    buf1 = tload(src[i+1])
    set_flag[MTE2->V, ID_1]     // ID 1 lifetime overlaps with ID 0!
    
    ...
    
    // Iteration 8 - EXHAUSTION!
    wait_flag[V->MTE2, ID_8]     // ❌ ID 8 doesn't exist (max is 7)
    buf8 = tload(src[i+8])
    
    // Now compute all 16 buffers
    wait_flag[MTE2->V, ID_0]
    out0 = compute(buf0)
    ...
```

**Why 16x fails:** Each unrolled iteration creates a concurrent lifetime for MTE2→V:
- Iteration 0: ID 0 (tload_0 → compute_0)
- Iteration 1: ID 1 (tload_1 → compute_1)
- ...
- Iteration 7: ID 7 (tload_7 → compute_7)
- Iteration 8: **No ID available!** All 8 IDs have active lifetimes

**Fallback Behavior:**
```
// PTOAS inserts pipe_barrier to reclaim IDs
for i in range(0, N, 16):
    // Batch 1: unroll 8x (uses IDs 0-7)
    buf0-7 = tload(src[i+0..7])
    out0-7 = compute(buf0-7)
    pipe_barrier[PIPE_ALL]      // ← Serializes, reclaims all IDs
    
    // Batch 2: unroll 8x (reuses IDs 0-7)
    buf8-15 = tload(src[i+8..15])
    out8-15 = compute(buf8-15)
```

**Performance Impact:** `pipe_barrier[PIPE_ALL]` stalls all pipelines (~50-100 cycles), breaking the unroll benefit.

**In Qwen3:** K-loop=20 iterations with double-buffer → only 2-3 IDs per pair → **No exhaustion risk**

### 8.2 Risk: Block Sync FIFO Exhaustion

**Block sync provides max 4 bidirectional FIFOs** (16 IDs ÷ 4 IDs per FIFO).

**When is 4 FIFOs NOT enough?**

Consider a deep mixed pipeline like **FlashAttention-Grouped (FAG)** with 5 matmuls:

```
C → V → C → V → C → V → C → V → C → V
│   │   │   │   │   │   │   │   │   │
MM1→Act→MM2→Act→MM3→Act→MM4→Act→MM5→Out
```

If all 5 matmul stages need **concurrent** C↔V communication:
- MM1 output: C→V FIFO #1
- MM2 input: V→C FIFO #1
- MM2 output: C→V FIFO #2
- ...
- MM5 output: C→V FIFO #5 → **Exceeds 4 FIFOs!**

**However:** In practice, **memory reuse** eliminates this risk:
- Each stage waits for previous stage to complete before consuming/producing
- TPUSH/TPOP are sequential, not concurrent
- Same FIFO IDs are reused across stages

**FlashAttention actual pattern:**
```
// Stage 1: Q×K^T
tpush(Q_normalized);           // V→C, FIFO 0
tpop(Q_normalized);            // C receives
matmul(QK_scores);
tpush(QK_scores);              // C→V, FIFO 1
tpop(QK_scores);               // V receives, FIFO 1 now FREE
softmax(attention_weights);
tpush(attention_weights);      // V→C, reuse FIFO 0 (Q_normalized done)
...
```

**Conclusion:** Sequential stage execution with memory reuse keeps FIFO usage ≤ 2 concurrent at any time → **No exhaustion risk in practice**

### 8.3 Risk: Multi-Buffer Prefetch and PTOAS `eventIdNum=2` Policy

**Problem Statement:**

The 5-buffer test case (`test/samples/Sync/prefetch_5buf_exhaustion.pto`) demonstrates event ID exhaustion, but the **root cause is NOT simply "5 > 4 buffers"**. The exhaustion occurs because:

1. **PTOAS `GetEventIdNum()` returns 2** for any loop-scoped dependency involving VEC or MAT address spaces (§5.5)
2. **5 buffers × 2 IDs = 10 IDs needed** on `V→MTE2` alone
3. **Only 8 IDs available** per directed pipeline pair

**Key Insight:** In theory, 5 buffers could fit within 8 event IDs if each buffer used only **1 ID**. The `eventIdNum=2` policy (for double-buffering within loops) is what causes the overflow.

#### Why `eventIdNum=2`?

From `InsertSyncAnalysis.cpp`:
```cpp
int InsertSyncAnalysis::GetEventIdNum(const DepBaseMemInfoPairVec &depBaseMemInfosVec) {
  for (const auto &pair : depBaseMemInfosVec) {
    bool isLocalA = pair.first && (pair.first->scope == pto::AddressSpace::MAT ||
                                    pair.first->scope == pto::AddressSpace::VEC);
    bool isLocalB = pair.second && (pair.second->scope == pto::AddressSpace::MAT ||
                                     pair.second->scope == pto::AddressSpace::VEC);
    if (isLocalA || isLocalB) return 2;  // ← Always 2 for UB/L0
  }
  return 1;
}
```

This is a **conservative policy** to support ping-pong buffering within loops — iteration N uses ID0 while iteration N+1 uses ID1. However, for a **preload wave** (all loads before any compute), this doubles the ID pressure unnecessarily.

#### 5-Buffer Test Case Analysis

**Test Pattern:**
```
scf.for %i = 0 to 10 {
    // Prefetch wave: 5 concurrent loads
    tload → buf0, buf1, buf2, buf3, buf4
    
    // Compute wave: 5 computes (after all loads)
    tadd(buf0), tadd(buf1), ... tadd(buf4)
    
    // Store wave: 5 stores
    tstore(out0), tstore(out1), ... tstore(out4)
}
```

**ID Allocation Breakdown:**

| Buffer | `eventIdNum` | V→MTE2 IDs Consumed | Cumulative |
|--------|--------------|---------------------|------------|
| buf0   | 2            | ID0, ID1            | 2          |
| buf1   | 2            | ID2, ID3            | 4          |
| buf2   | 2            | ID4, ID5            | 6          |
| buf3   | 2            | ID6, ID7            | 8 ← **MAX** |
| buf4   | 2            | **NONE LEFT**       | FALLBACK   |

**PTOAS Fallback:** When no IDs are available, `ChangeNoEventIdSyncToPipeAll()` converts the `wait_flag` to `pipe_barrier<PIPE_ALL>`.

#### What Actually Happens in Generated Code

From PTOAS debug output:
```
[   5] COMPOUND pto.tload [PIPE_MTE2]
  PRE : pipe_barrier <PIPE_ALL -> PIPE_ALL>   ← Fallback inserted here
  POST: set_flag <PIPE_MTE2 -> PIPE_V> eventIds=[4]
```

**Performance Impact:**
- `pipe_barrier[PIPE_ALL]` drains all pipelines (~50-100 cycles)
- Inserted 2× per loop iteration (once for load, once for compute)
- Breaks the software pipeline — no overlap between iterations

#### Clarification: 5 Buffers CAN Work Without Buffer IDs

**Hardware reality:** 8 event IDs per directed pair is enough for 5 buffers **if** the compiler used `eventIdNum=1`:

| Scenario | IDs Needed | Fits in 8? |
|----------|------------|------------|
| 5 buf × `eventIdNum=2` | 10 | ❌ No |
| 5 buf × `eventIdNum=1` | 5 | ✅ Yes |
| 8 buf × `eventIdNum=1` | 8 | ✅ Yes |

The overflow is a **compiler policy issue**, not a fundamental hardware limitation.

#### Practical Guidance

**When PTOAS will trigger fallback:**
- N > 4 buffers with default `eventIdNum=2` → guaranteed overflow
- Any loop-scoped sync with VEC/MAT scope gets `eventIdNum=2`

**Current Qwen3 Status:** Uses 2-buffer double-buffering, max 3 IDs per pair → **No risk**

**Workarounds:**
1. **Keep ≤ 4 buffers** in loop with default PTOAS settings
2. **Explicit barriers** between buffer batches to reclaim IDs
3. **Use buffer IDs** (`get_buf`/`rls_buf`) for explicit control (see Section 10)
4. **Propose PTOAS enhancement:** Schedule-aware `eventIdNum` that recognizes preload waves

#### ⚠️ Note on PTOAS Fallback Correctness

The fallback mechanism (`pipe_barrier<PIPE_ALL>`) is **correct but suboptimal**:
- Ensures no data races across iterations
- But serializes the pipeline, negating multi-buffer benefits

The earlier version of this document noted a potential bug where the barrier was "missing" — this was traced to PTOAS relying on the function-end tail barrier. The generated code IS correct (no data corruption), just slow.

---

## 9. Issue: MTE3 WAW Over-Serialization (Aliasing Analysis Gap)

In the 5-buffer test case output, we observe `pipe_barrier(PIPE_MTE3)` between every store:

```cpp
wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
pipe_barrier(PIPE_MTE3);   // ← Is this necessary?
TSTORE(v23, v29);

pipe_barrier(PIPE_MTE3);   // ← Every store has a barrier!
wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID1);
TSTORE(v23, v30);
// ... same pattern for all 5 stores
```

### 9.1 Why the Barriers?

PTOAS sees all 5 stores writing to the same destination view (`%dst_pt` / `%subview_1`):
```mlir
pto.tstore ins(%out0) outs(%subview_1)  // same dst
pto.tstore ins(%out1) outs(%subview_1)  // same dst
pto.tstore ins(%out2) outs(%subview_1)  // same dst
pto.tstore ins(%out3) outs(%subview_1)  // same dst
pto.tstore ins(%out4) outs(%subview_1)  // same dst
```

Since they share the same `subview_1`, PTOAS conservatively assumes **WAW (Write-After-Write)** hazard and inserts MTE3 barriers to serialize them.

### 9.2 The Problem: Missing Aliasing Analysis

In the test case, the stores **actually don't overlap** because:
- Each store writes the same output (overwriting for testing)
- In real kernels with different offsets, stores may be completely non-overlapping

**If the output regions are disjoint (like restrict pointers):**
```
out0 → dst[0:64, 0:64]
out1 → dst[64:128, 0:64]
out2 → dst[128:192, 0:64]
out3 → dst[192:256, 0:64]
out4 → dst[256:320, 0:64]
```

Then **NO WAW hazard exists** and barriers are unnecessary!

### 9.3 Current PTOAS Behavior

PTOAS's aliasing analysis appears to be conservative:
- Same `memref` base → assume may alias
- No offset/range analysis to prove non-overlap
- Result: **over-serialization** of MTE3 pipeline

### 9.4 Proposed Improvements

1. **Offset-based aliasing analysis:**
   ```mlir
   // Prove non-overlap by tracking partition_view offsets
   %pt0 = pto.partition_view %src, offsets = [0, 0], sizes = [64, 64]
   %pt1 = pto.partition_view %src, offsets = [64, 0], sizes = [64, 64]
   // [0:64] and [64:128] don't overlap → no WAW
   ```

2. **restrict/noalias annotations:**
   ```mlir
   // Mark pointers as non-aliasing
   func.func @kernel(%arg0: !pto.ptr<f32> {pto.noalias}, 
                     %arg1: !pto.ptr<f32> {pto.noalias})
   ```

3. **Dynamic range tracking:**
   - Track symbolic ranges through affine expressions
   - Prove disjointness at compile time

### 9.5 Performance Impact

For 5 stores with `pipe_barrier(PIPE_MTE3)`:
- Each barrier drains MTE3 pipeline (~20-50 cycles)
- Total overhead: **100-250 cycles per loop iteration**
- With proper aliasing analysis: **0 cycles** (fully pipelined stores)

---

## 10. Proposal: Buffer-ID Based Sync for A5

### 10.1 Motivation: Why Consider Buffer IDs?

The current `set_flag`/`wait_flag` mechanism works well for simple double-buffering but has **ergonomic and complexity issues** for control flow and multi-buffer patterns:

| Challenge | Event-ID Mechanism | Impact |
|-----------|-------------------|--------|
| Pre-loop priming | Must `set_flag` for every reverse dependency before loop | Complex boilerplate |
| Post-loop draining | Must `wait_flag` for every outstanding signal after loop | Easy to miss, causes hangs |
| Control flow (if/else) | Must track which IDs were signaled on each path | Error-prone |
| ID management | Per-direction, per-pair (8 × N pairs) | Mental overhead |

### 10.2 Key Benefits of Buffer-ID Approach

The buffer-ID mechanism (`get_buf`/`rls_buf`) offers significant advantages:

1. **Easier control flow sync insertion** — no priming/draining needed for loops or branches
2. **Single ID for forward AND reverse dependency** — one buffer ID handles both RAW and WAR
3. **Global 32-ID pool** — simpler allocation than per-pair × per-direction event IDs

### 10.3 Hardware Mechanism: Global Buffer IDs

A5 provides **32 global buffer IDs** with acquire/release semantics:

```cpp
get_buf<PIPE>(id);   // Acquire: Block until previous stage released this ID
rls_buf<PIPE>(id);   // Release: Signal this stage is done with the ID
```

**How it works:**
- Each buffer ID tracks a **producer-consumer handshake**
- `get_buf` on consumer blocks until producer's `rls_buf`
- **No separate forward/reverse signaling** — one ID tracks the buffer lifecycle

### 10.4 Comparison: Event IDs vs Buffer IDs

| Aspect | Event IDs (set_flag/wait_flag) | Buffer IDs (get_buf/rls_buf) |
|--------|-------------------------------|------------------------------|
| **ID Pool** | 8 per directed pair (e.g., V→MTE2 has 8, MTE2→V has separate 8) | **32 global** |
| **Forward dep (RAW)** | `set_flag[MTE2→V]` + `wait_flag[MTE2→V]` | `rls_buf<MTE2>(id)` + `get_buf<V>(id)` |
| **Reverse dep (WAR)** | Separate `set_flag[V→MTE2]` + `wait_flag[V→MTE2]` | **Same** `rls_buf<V>(id)` + `get_buf<MTE2>(id)` |
| **Pre-loop priming** | **Required** — must signal reverse deps before first iter | **Not needed** |
| **Post-loop draining** | **Required** — must consume outstanding signals | **Not needed** |
| **Control flow** | Must balance set/wait on all paths | Natural acquire/release scoping |
| **Cognitive load** | High (track direction × pair × ID) | Lower (track buffer lifecycle) |

### 10.5 Example: Control Flow Without Priming/Draining

**Event-ID approach (current):**
```cpp
// Pre-loop: MUST prime reverse dependencies
set_flag(PIPE_V, PIPE_MTE2, EVENT_ID0);  // buf0 reverse
set_flag(PIPE_V, PIPE_MTE2, EVENT_ID1);  // buf1 reverse

for (int i = 0; i < N; i++) {
    int id = i % 2;
    
    // Wait for buffer to be free (reverse dep)
    wait_flag(PIPE_V, PIPE_MTE2, id == 0 ? EVENT_ID0 : EVENT_ID1);
    TLOAD(buf[id], src);
    // Signal load complete (forward dep)
    set_flag(PIPE_MTE2, PIPE_V, id == 0 ? EVENT_ID0 : EVENT_ID1);
    
    // Wait for load (forward dep)
    wait_flag(PIPE_MTE2, PIPE_V, id == 0 ? EVENT_ID0 : EVENT_ID1);
    TADD(out, buf[id], buf[id]);
    // Signal buffer free (reverse dep)
    set_flag(PIPE_V, PIPE_MTE2, id == 0 ? EVENT_ID0 : EVENT_ID1);
}

// Post-loop: MUST drain outstanding signals
wait_flag(PIPE_V, PIPE_MTE2, EVENT_ID0);
wait_flag(PIPE_V, PIPE_MTE2, EVENT_ID1);
```

**Buffer-ID approach (proposed):**
```cpp
// No priming needed!

for (int i = 0; i < N; i++) {
    int id = i % 2;
    
    // Acquire buffer (blocks if consumer still using)
    get_buf<PIPE_MTE2>(id);
    TLOAD(buf[id], src);
    rls_buf<PIPE_MTE2>(id);  // Release to consumer
    
    // Acquire buffer (blocks until producer released)
    get_buf<PIPE_V>(id);
    TADD(out, buf[id], buf[id]);
    rls_buf<PIPE_V>(id);     // Release back to producer
}

// No draining needed!
```

### 10.6 Control Flow: If/Else Example

**Event-ID complexity:**
```cpp
// Must ensure balanced signaling across branches
if (condition) {
    wait_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);
    process_path_A();
    set_flag(PIPE_V, PIPE_MTE2, EVENT_ID0);
} else {
    // ⚠️ Must STILL signal even if not using buffer!
    // Otherwise next iteration's wait_flag deadlocks
    wait_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);
    set_flag(PIPE_V, PIPE_MTE2, EVENT_ID0);  // "Pass through" signal
}
```

**Buffer-ID simplicity:**
```cpp
if (condition) {
    get_buf<PIPE_V>(0);
    process_path_A();
    rls_buf<PIPE_V>(0);
}
// No else needed — buffer ID only acquired when actually used
```

### 10.7 5-Buffer Pattern with Buffer IDs

The 5-buffer case from §8.3 becomes straightforward:

```cpp
for (int i = 0; i < 10; i++) {
    // Prefetch 5 buffers — each uses one ID (0-4)
    for (int b = 0; b < 5; b++) {
        get_buf<PIPE_MTE2>(b);
        TLOAD(buf[b], src[b]);
        rls_buf<PIPE_MTE2>(b);
    }
    
    // Compute 5 buffers
    for (int b = 0; b < 5; b++) {
        get_buf<PIPE_V>(b);
        TADD(out[b], buf[b], buf[b]);
        rls_buf<PIPE_V>(b);
    }
    
    // Store 5 outputs
    for (int b = 0; b < 5; b++) {
        get_buf<PIPE_MTE3>(b);
        TSTORE(dst[b], out[b]);
        rls_buf<PIPE_MTE3>(b);
    }
}
```

**ID usage:** 5 IDs (0-4) from 32 global pool — no exhaustion, no fallback.

### 10.8 When Buffer IDs Excel

| Scenario | Why Buffer IDs Help |
|----------|---------------------|
| **Control flow (if/else/loops)** | No priming/draining — sync is scoped to actual buffer use |
| **N > 4 buffering** | 32 global IDs vs 8 per pair; single ID per buffer |
| **Complex multi-stage pipelines** | One ID tracks buffer through MTE2 → V → MTE3 |
| **Dynamic buffer counts** | Easier to scale — just use IDs 0..N-1 |

### 10.9 When Event IDs May Still Be Preferred

| Scenario | Why Event IDs Work Fine |
|----------|------------------------|
| **Simple 2-buffer ping-pong** | Well-understood, lower latency |
| **Straight-line code (no branches)** | Priming/draining is mechanical |
| **Performance-critical inner loops** | Slightly lower sync overhead |
| **Existing PTOAS codegen** | Already supported and debugged |

### 10.10 Input vs Output Buffer ID Namespaces

For software-pipelined kernels (overlapping load, compute, store):

```
┌──────────────────────────────────────────────────────────────┐
│ Separate namespaces prevent serialization:                   │
│                                                              │
│   Input IDs (0-N):    MTE2 → V (input tiles)                │
│   Output IDs (N-2N):  V → MTE3 (output tiles)               │
│                                                              │
│ If shared: load[i+1] blocks on store[i] completing          │
│ If split: load[i+1] can overlap with store[i]               │
└──────────────────────────────────────────────────────────────┘
```

**Recommendation:** Use different ID ranges for input and output buffers to maximize pipeline overlap.

### 10.11 Hardware Constraints

Even with 32 buffer IDs, deep pipelines can exhaust resources:

| Pipeline Stage | Buffer IDs Needed |
|----------------|-------------------|
| GM → L1 (A tiles) | 2-4 per concurrent load |
| GM → L1 (B tiles) | 2-4 per concurrent load |
| L1 → L0A/L0B | 1-2 per matmul input |
| L0C → UB (results) | 1-2 per output tile |
| UB → GM (stores) | 1-2 per concurrent store |

**Cube matmul example:** 4 A-tiles + 4 B-tiles + 2 accumulators + 2 outputs = **12 IDs** — fits in 32.

**Mitigation for complex kernels:**
- Phase boundaries with explicit sync
- Reuse IDs after barriers
- Split into sub-kernels

### 10.12 Proposed PTOAS Enhancement

To support buffer-ID based sync in PTOAS:

**New CLI flag:**
```bash
ptoas --pto-sync-mode=buffer  # Use get_buf/rls_buf
ptoas --pto-sync-mode=event   # Use set_flag/wait_flag (default)
ptoas --pto-sync-mode=auto    # Choose based on analysis
```

**Auto mode heuristics:**
- Control flow present → prefer buffer IDs
- Buffer count > 4 in loop → prefer buffer IDs
- Simple 2-buffer pattern → use event IDs

**InsertSync pass changes:**
1. Track buffer lifecycle instead of event lifetimes
2. No `eventIdNum=2` multiplication
3. Emit `get_buf`/`rls_buf` instead of `set_flag`/`wait_flag`
4. Skip priming/draining generation

### 10.13 Current Status

| Feature | Status |
|---------|--------|
| Hardware support (A5) | ✅ Available |
| AscendC API | ✅ `get_buf`/`rls_buf` intrinsics |
| PTOAS InsertSync | ❌ Not yet implemented |
| Auto selection | ❌ Proposed |

### 10.14 Summary: Key Benefits of Buffer-ID Approach

1. **No priming/draining** — eliminates common source of deadlock bugs
2. **Single ID for forward + reverse deps** — simpler mental model  
3. **32 global IDs** — more headroom than 8 per pair
4. **Natural control flow scoping** — sync tied to buffer usage, not code paths
5. **Easier multi-buffer patterns** — N buffers need N IDs, not 2×N

**Reference (PyPTO → PTOAS matmul chain):** See `npu_skills_local/pypto/ptoas_e2e_pipeline.md` — example `set_flag`/`wait_flag` on **`MTE2→MTE1`** and **`MTE1→M`** around `tmov`/`tmatmul`.


## 11. Summary Comparison: set_flag vs set_intra_block

| Feature | set_flag/wait_flag | set_intra_block/wait_intra_block |
|---------|-------------------|----------------------------------|
| **ID Count** | 8 per pipeline pair | 16 total (max 4 bidirectional FIFOs) |
| **Scope** | Intra-core | Inter-core (AIC↔AIV) |
| **Mechanism** | **Event queue** (FIFO) | **4-bit semaphore** (counter 0-15) |
| **Max Outstanding** | Queue depth | 15 (4-bit counter limit) |
| **Pipeline Attachment** | src_pipe → dst_pipe | Actual data movement pipe |
| **Exhaustion Fallback** | `pipe_barrier[PIPE_ALL]` | `block_barrier_all()` |
| **Used By** | TLOAD, TSTORE, compute | TPUSH, TPOP, TFREE |

---

## 12. Compile and Debug Commands

```bash
# Compile with InsertSync debug (A5, level3)
~/PTOAS-official/build/tools/ptoas/ptoas \
    --pto-arch=a5 \
    --pto-level=level3 \
    --enable-insert-sync \
    --pto-insert-sync-debug=2 \
    -o output.cpp input.pto 2>&1 | tee sync_log.txt

# Parse key stats
grep -E "nodes=|syncGroups=|activeOps=" sync_log.txt

# Debug levels:
#   0 = off
#   1 = phase markers + final stats
#   2 = set_flag/wait_flag insertion trace (recommended)
#   3 = full trace (dep checking, alias analysis)
```

---

## 13. Summary

| Term | Definition |
|------|------------|
| **Node** | One PTO instruction in sync IR (COMPOUND/LOOP/BRANCH) |
| **SyncGroup** | A producer-consumer dependency requiring sync |
| **ActiveOp** | A sync op surviving redundancy elimination |
| **set_flag/wait_flag** | Intra-core sync, 8 IDs per pipeline pair, **event queue** |
| **set_intra_block/wait_intra_block** | Inter-core sync (AIC↔AIV), 16 IDs, **4-bit semaphore counter** |
| **mem_bar(VST_VLD)** | A5 UB→UB memory barrier (used by pto-isa library for internal tmp buffers) |
| **VF Block** | Vector Function block - compiler-fused vector ops with implicit dependency |

**Key Findings for A5:**
1. **NO pipe_barrier(PIPE_V) needed** — VF blocks maintain dependency automatically
2. **UB→UB dependency** — handled by VF fusion or `mem_bar()` in pto-isa library internals
3. **set_flag/wait_flag:** Event queue mechanism, **8 IDs per directed pipeline pair** — `MTE2→V` and `V→MTE2` are **two** pools (not eight shared across both)
4. **set_intra_block/wait_intra_block:** 4-bit semaphore counter (0-15), 16 IDs total, max 4 bidirectional FIFOs
5. **Block sync:** Split 1:2 (C→V) and combine 2:1 (V→C) supported
6. **ID exhaustion risks:** 16x unroll, multi-buffer prefetch (PTOAS may use 2× IDs per buffer on `V→MTE2`), concurrent FIFOs; **32 buffer IDs** can still be tight on **multi-hop cube** pipelines

---

## 14. References

- **PTOAS Source:** `~/PTOAS-official/lib/PTO/Transforms/InsertSync/`
  - `InsertSyncAnalysis.cpp` — Dependency analysis
  - `SyncEventIdAllocation.cpp` — Event ID assignment
  - `SyncCommon.h` — Core data structures
- **pto-isa A5:** `~/pto-isa/include/pto/npu/a5/TPush.hpp`, `TPop.hpp`
- **Cluster ID Mapping:** `~/npu_skills/pto-as/appendix_cluster_id_mapping.md`
- **TPUSH/TPOP Design:** `~/npu_skills/pto-as/tpush_tpop_next_gen_bmu.md`
- **PyPTO → PTOAS matmul / pipe sync example:** `pypto/ptoas_e2e_pipeline.md`
- **Test Sample:** `~/PTOAS-official/test/samples/Sync/decode_projection_incore_0.pto`
