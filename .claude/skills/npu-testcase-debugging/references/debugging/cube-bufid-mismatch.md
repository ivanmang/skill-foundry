# Debugging: Cube Buffer-ID Sync Failures

> **Contributor**: AI assistant (2026-04-21)  
> **SoC**: A5 (Ascend950PR_9599)  
> **Testcase**: `cube_matmul_4buf` — `CubeMatmul4BufTest.case_f16_32x1024_1024x256`

---

## Symptom Profile

| Indicator | Value |
|-----------|-------|
| CPU sim | ✅ PASS (stubs are no-ops) |
| A5 sim | ❌ FAIL |
| bad count | ~50% of output elements |
| max diff | 10–15× expected values |
| kernel hangs? | No — completes in normal cycle count |
| First few outputs | Some correct, most wrong |

This pattern — **CPU passes, A5 sim fails with ~50% bad elements and no hang** — is the fingerprint of a **silent sync bug**: the wrong pipeline stage is guarding a shared resource, so the hardware executes CUBE operations with stale or partially-written data.

---

## Step 1: Confirm CPU vs A5 Divergence

Run CPU sim first:
```bash
python3 tests/run_cpu.py --testcase cube_matmul_4buf --clean --verbose
```

If CPU passes but A5 fails, the issue is in the NPU sync (get_buf/rls_buf), not in the math.

---

## Step 2: Run A5 Sim and Check Output

```bash
# Build
python3 tests/script/build_st.py -r sim -v a5 -t cube_matmul_4buf

# Ensure data files exist
cp tests/cpu/st/testcase/cube_matmul_4buf/CubeMatmul4BufTest.case_f16_32x1024_1024x256/*.bin \
   tests/npu/a5/src/st/build/bin/CubeMatmul4BufTest.case_f16_32x1024_1024x256/

# Run
cd tests/npu/a5/src/st/build/bin
LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$ASCEND_HOME_PATH/tools/simulator/Ascend950PR_9599/lib:$ASCEND_HOME_PATH/lib64 \
  ./cube_matmul_4buf
```

Key output fields:
- `max diff` — should be < 0.01 for f16 matmul
- `bad count` — should be 0
- `Total tick` — if much lower than expected, CUBE may have been skipped

---

## Step 3: Read the Cube Instruction Log

The most informative log for get_buf/rls_buf issues:

```
tests/npu/a5/src/st/build/core0.cubecore0.instr_log.dump
```

Search for GET_BUF and RLS_BUF:
```bash
grep -i 'GET_BUF\|RLS_BUF\|MMAD' core0.cubecore0.instr_log.dump
```

### What to look for

**Healthy pattern** (iter 0, buf 0):
```
[tick A]  GET_BUF  PIPE:MTE2, bufId:0, cnt:0        ← MTE2 acquires L1 slot 0
[tick B]  RLS_BUF  PIPE:MTE2, bufId:0, cnt:0        ← L1 written, MTE1 can read (B >> A)
[tick C]  GET_BUF  PIPE:MTE1, bufId:0, cnt:1        ← MTE1 acquires L1 slot 0 (C ≈ B)
[tick D]  GET_BUF  PIPE:MTE1, bufId:4, cnt:0        ← MTE1 acquires L0 slot 4 (WAR)
[tick E]  RLS_BUF  PIPE:MTE1, bufId:0, cnt:1        ← L1 released back to MTE2
[tick F]  RLS_BUF  PIPE:MTE1, bufId:4, cnt:0        ← L0 written, CUBE can read (F >> D)
[tick G]  GET_BUF  PIPE:CUBE, bufId:4, cnt:1        ← CUBE acquires L0 slot 4 (G ≈ F)
[tick H]  GET_BUF  PIPE:CUBE, bufId:8, cnt:0        ← CUBE acquires L0C (H ≈ G)
[tick I]  MMAD     ...                               ← CUBE runs (I >> G, H)
[tick J]  RLS_BUF  PIPE:CUBE, bufId:4, cnt:1        ← L0 released to MTE1
[tick J]  RLS_BUF  PIPE:CUBE, bufId:8, cnt:0        ← L0C released to FIXPIPE
```

**Red flag — speculative C_BUF_ID acquisition:**
```
[tick 1115]  GET_BUF  PIPE:MTE2, bufId:0, cnt:0     ← iter 0 just started loading
[tick 1138]  GET_BUF  PIPE:MTE2, bufId:1, cnt:0
[tick 1255]  GET_BUF  PIPE:CUBE, bufId:8, cnt:1     ← ⚠️ iter 1 C_BUF_ID acquired ALREADY
[tick 1284]  GET_BUF  PIPE:CUBE, bufId:8, cnt:2     ← ⚠️ iter 2 C_BUF_ID acquired
[tick 1847]  RLS_BUF  PIPE:MTE2, bufId:0, cnt:0     ← iter 0 L1 data ONLY NOW ready
```
This means C_BUF_ID=8 was satisfied immediately (bufId:8 was free), but the L0A/B data for those iterations isn't loaded yet. The CUBE will run on stale L0A/B data.

**Root cause:** `get_buf<PIPE_M>(C_BUF_ID)` appeared *before* `get_buf<PIPE_M>(id_l0)` in source, allowing hardware to satisfy them out of intended order.

---

## Step 4: Check the TSTORE Pipe

`TSTORE` of an `AccTile` (L0C → GM) is executed by **FIXPIPE**, not MTE3.

Check the instr log for the store:
```bash
grep -i 'FIXP\|FIX\|STORE\|MTE3' core0.cubecore0.instr_log.dump | tail -10
```

If you see the store happening but the final `GET_BUF PIPE:MTE3` was the guard, that guard is silently ignored — the store runs without waiting.

**Correct guard:**
```cpp
get_buf(PIPE_FIX, C_BUF_ID, 0);
TSTORE(dstGlobal, cTile);       // AccTile → uses FIXPIPE
rls_buf(PIPE_FIX, C_BUF_ID, 0);
```

---

## Step 5: Verify get_buf Order Within PIPE_M

Within the same pipeline (e.g., `PIPE_M`), `get_buf` calls are serialized in program order. **The order matters:**

```cpp
// ✅ CORRECT — id_l0 blocks first, C_BUF_ID can only be acquired after
get_buf(PIPE_M, id_l0,   0);   // wait for L0A/B data
get_buf(PIPE_M, C_BUF_ID, 0);  // wait for L0C to be free

// ❌ WRONG — C_BUF_ID may be free immediately; CUBE runs before L0A/B is ready
get_buf(PIPE_M, C_BUF_ID, 0);  // satisfied immediately (L0C just freed)
get_buf(PIPE_M, id_l0,   0);   // blocks, but CUBE hasn't started yet — too late
```

---

## Step 6: Checklist

- [ ] L1 and L0 tile slots use **different** buffer ID ranges (e.g., L1: 0–3, L0: 4–7)
- [ ] L0C accumulator uses a **dedicated** buffer ID (e.g., 8)
- [ ] `TSTORE(dstGlobal, cTile)` (AccTile) is guarded with `PIPE_FIX`, not `PIPE_MTE3`
- [ ] `get_buf<PIPE_M>(id_l0)` appears **before** `get_buf<PIPE_M>(C_BUF_ID)` in source
- [ ] All `get_buf`/`rls_buf` calls are wrapped in `#ifndef __PTO_AUTO__` guards
- [ ] CPU sim passes (validates math correctness, not sync)
- [ ] A5 sim passes with golden comparison (validates sync + math)

---

## Reference

- Correct kernel: `tests/npu/a5/src/st/testcase/cube_matmul_4buf/cube_matmul_4buf_kernel.cpp`
- Full get_buf/rls_buf reference: `pypto/bufid-cube-sync.md`
- General testcase debug workflow: `debugging/testcase-debugger.md`
