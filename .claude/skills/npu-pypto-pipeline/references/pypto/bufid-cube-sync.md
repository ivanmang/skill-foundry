# Buffer-ID Sync for Cube Matmul Kernels

> **Status**: Validated on A5 (Ascend950PR) simulator, 2026-04-21  
> **Reference kernel**: `tests/npu/a5/src/st/testcase/cube_matmul_4buf/cube_matmul_4buf_kernel.cpp`  
> **Branch**: `ptoas-small-tile-st`

---

## 1. Cube Pipeline Stages and Memory Levels

A cube matmul kernel traverses four pipeline stages, each owning a distinct memory level:

```
GM
 │  MTE2 (DMA load)
 ▼
L1   ← aMatTile / bMatTile
 │  MTE1 (L1→L0 move)
 ▼
L0A / L0B   ← aTile (LeftTile) / bTile (RightTile)
 │  CUBE / PIPE_M (TMATMUL / TMATMUL_ACC)
 ▼
L0C   ← cTile (AccTile)
 │  FIXPIPE / PIPE_FIX (TSTORE of AccTile → GM)
 ▼
GM
```

**Critical:** `TSTORE` of an `AccTile` uses **FIXPIPE** (`PIPE_FIX`), NOT MTE3. Using `PIPE_MTE3` for the L0C guard is a silent bug — it does not protect the accumulator.

---

## 2. Correct Pipeline Pairs for get_buf / rls_buf

Each memory level requires two pipeline roles: **producer** (writer) and **consumer** (reader).

| Memory Level | Tiles | IDs | Producer pipe | Consumer pipe |
|---|---|---|---|---|
| L1 | aMatTile, bMatTile | 0–3 | `PIPE_MTE2` | `PIPE_MTE1` |
| L0A / L0B | aTile (LeftTile), bTile (RightTile) | 4–7 | `PIPE_MTE1` | `PIPE_M` |
| L0C | cTile (AccTile) | 8 | `PIPE_M` | `PIPE_FIX` |

**Rule:** `rls_buf<PRODUCER>(id)` signals that the producer is done. `get_buf<CONSUMER>(id)` blocks until the producer released it. The hardware resolves both RAW and WAR dependencies via program order.

---

## 3. Full Sync Pattern (4-buffer K-loop)

```cpp
constexpr int NUM_BUFS    = 4;
constexpr int L0_ID_OFFSET = 4;   // L0A/B IDs: 4,5,6,7
constexpr int C_BUF_ID    = 8;    // L0C accumulator ID

for (uint32_t k = 0; k < K_ITERS; k++) {
    int id_l1 = k % NUM_BUFS;          // L1 slot ID: 0,1,2,3
    int id_l0 = id_l1 + L0_ID_OFFSET;  // L0 slot ID: 4,5,6,7

    // --- MTE2: GM → L1 ---
    // WAR: wait until MTE1 has consumed this L1 slot (on k>=NUM_BUFS)
    get_buf(PIPE_MTE2, id_l1, 0);
    TLOAD(aMatTile[id_l1], src0Global);
    TLOAD(bMatTile[id_l1], src1Global);
    // RAW: signal L1 data ready for MTE1
    rls_buf(PIPE_MTE2, id_l1, 0);

    // --- MTE1: L1 → L0A/B ---
    // RAW: wait until MTE2 has written L1 data
    get_buf(PIPE_MTE1, id_l1, 0);
    // WAR: wait until CUBE has consumed this L0A/B slot
    get_buf(PIPE_MTE1, id_l0, 0);
    TMOV(aTile[id_l1], aMatTile[id_l1]);
    TMOV(bTile[id_l1], bMatTile[id_l1]);
    // WAR: signal L1 slot free for MTE2 to reuse
    rls_buf(PIPE_MTE1, id_l1, 0);
    // RAW: signal L0A/B data ready for CUBE
    rls_buf(PIPE_MTE1, id_l0, 0);

    // --- CUBE: TMATMUL / TMATMUL_ACC ---
    // RAW: wait until MTE1 has written L0A/B data
    get_buf(PIPE_M, id_l0, 0);
    // WAR: wait until FIXPIPE has consumed L0C (only relevant after final store)
    //      For in-loop accumulation this is always free (FIXPIPE only runs post-loop)
    get_buf(PIPE_M, C_BUF_ID, 0);
    if (k == 0) {
        TMATMUL(cTile, aTile[id_l1], bTile[id_l1]);
    } else {
        TMATMUL_ACC(cTile, cTile, aTile[id_l1], bTile[id_l1]);
    }
    // WAR: signal L0A/B slot free for MTE1 to reuse
    rls_buf(PIPE_M, id_l0, 0);
    // RAW: signal L0C updated (FIXPIPE can now read it)
    rls_buf(PIPE_M, C_BUF_ID, 0);
}

// --- FIXPIPE: L0C → GM ---
// RAW: wait until CUBE has written final L0C result
get_buf(PIPE_FIX, C_BUF_ID, 0);
TSTORE(dstGlobal, cTile);   // AccTile store → uses FIXPIPE
rls_buf(PIPE_FIX, C_BUF_ID, 0);
```

**With `__PTO_AUTO__` defined** (auto-scheduling mode), all `get_buf`/`rls_buf` calls must be wrapped in `#ifndef __PTO_AUTO__` guards — the compiler inserts sync automatically.

---

## 4. Common Bugs and Their Symptoms

### Bug 1: Wrong pipe for L0C store guard (`PIPE_MTE3` instead of `PIPE_FIX`)

```cpp
// ❌ WRONG — TSTORE of AccTile uses FIXPIPE, not MTE3
get_buf(PIPE_MTE3, C_BUF_ID, 0);
TSTORE(dstGlobal, cTile);
rls_buf(PIPE_MTE3, C_BUF_ID, 0);

// ✅ CORRECT
get_buf(PIPE_FIX, C_BUF_ID, 0);
TSTORE(dstGlobal, cTile);
rls_buf(PIPE_FIX, C_BUF_ID, 0);
```

**Symptom:** A5 sim FAILS with ~50% bad elements, max diff ~10–15× expected. CPU sim PASSES (stubs are no-ops). Cycle count looks normal (not a hang).

---

### Bug 2: Same buffer ID for L1 and L0 tiles

```cpp
// ❌ WRONG — same ID for both L1 and L0 slots
int id = k % NUM_BUFS;   // used for both L1 and L0
get_buf(PIPE_MTE1, id, 0);  // L1 RAW
get_buf(PIPE_MTE1, id, 0);  // L0 WAR ← same ID! collides with L1
```

**Fix:** Offset L0 IDs: `int id_l0 = id_l1 + NUM_BUFS;`

---

### Bug 3: C_BUF_ID speculative acquisition by future iterations

If `rls_buf<PIPE_M>(C_BUF_ID)` is inside the loop and `C_BUF_ID` is a single shared ID, future loop iterations can `get_buf<PIPE_M>(C_BUF_ID)` before their L0A/B data (id_l0) is ready, because `C_BUF_ID` becomes free as soon as the previous iteration releases it — independently of whether the new iteration's MTE1→L0 transfer is complete.

**This is NOT a bug in the pattern above** because `get_buf<PIPE_M>(id_l0)` precedes `get_buf<PIPE_M>(C_BUF_ID)` in program order, and PIPE_M serializes them. The hardware will stall `get_buf<PIPE_M>(C_BUF_ID)` until `get_buf<PIPE_M>(id_l0)` is satisfied first.

**It BECOMES a bug** if `get_buf<PIPE_M>(C_BUF_ID)` is placed *before* `get_buf<PIPE_M>(id_l0)` in the source — the hardware can then satisfy C_BUF_ID speculatively (it was just released) before L0A/B data arrives.

---

## 5. Dependency Graph Summary

```
Iteration k:
  MTE2 ──rls(id_l1)──► MTE1 ──rls(id_l0)──► CUBE ──rls(C_BUF_ID)──► FIXPIPE (post-loop)
   ▲                     ▲                    ▲
   │  get(id_l1) WAR     │  get(id_l0) WAR    │  get(C_BUF_ID) WAR (from FIXPIPE)
   └── MTE1 ─────────────┘── CUBE ────────────┘
```

- **RAW** (forward): producer `rls` → consumer `get`
- **WAR** (backward): consumer `rls` → producer `get` (next iteration reuse)

---

## 6. Buffer ID Pool Allocation (4-buffer example)

```
ID 0  — L1 slot 0 (aMatTile0 / bMatTile0): MTE2 ↔ MTE1
ID 1  — L1 slot 1 (aMatTile1 / bMatTile1): MTE2 ↔ MTE1
ID 2  — L1 slot 2 (aMatTile2 / bMatTile2): MTE2 ↔ MTE1
ID 3  — L1 slot 3 (aMatTile3 / bMatTile3): MTE2 ↔ MTE1
ID 4  — L0A/B slot 0 (aTile0/bTile0): MTE1 ↔ PIPE_M
ID 5  — L0A/B slot 1 (aTile1/bTile1): MTE1 ↔ PIPE_M
ID 6  — L0A/B slot 2 (aTile2/bTile2): MTE1 ↔ PIPE_M
ID 7  — L0A/B slot 3 (aTile3/bTile3): MTE1 ↔ PIPE_M
ID 8  — L0C accumulator (cTile): PIPE_M ↔ PIPE_FIX
```

Total: 9 IDs out of 32 available in the global pool.

---

## 7. Contrast with set_flag / wait_flag

| Aspect | set_flag / wait_flag | get_buf / rls_buf |
|--------|---------------------|-------------------|
| RAW dep | `set_flag(PROD→CONS)` + `wait_flag(PROD→CONS)` | `rls_buf<PROD>(id)` + `get_buf<CONS>(id)` |
| WAR dep | Separate `set_flag(CONS→PROD)` + `wait_flag(CONS→PROD)` | Same ID: `rls_buf<CONS>(id)` + `get_buf<PROD>(id)` |
| ID budget | 8 per directed pair; 5-buf needs 10 → overflow | 32 global; no pair scoping |
| Loop priming | Need to pre-issue N-1 set_flags before loop | No priming needed |
| Speculative risk | None — directional flags serialize strictly | Yes — must order get_buf calls correctly within same PIPE |
