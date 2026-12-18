# The SIMT D-Cache (A5 + A6)

> **Scope**: The SIMT engine's private data cache — geometry, coalescing, the tag/line-state
> machines, the miss path to DDR, reclaim, back-pressure into warp issue, hazards, and the
> A5→A6 delta. See [simt-model.md](simt-model.md) for the execution model (memory-map decode,
> LSU queues) and [simt-vs-simd.md](simt-vs-simd.md) for when this path beats the SIMD MTE/UB
> path.
>
> **Sources**: CA-model source (D-cache units, both archs), `[SIMT.DCACHE]` config sections,
> and `rvec.simt.dc.dump` logs. Unit nicknames used below: **CLC** = coalescer, **TRAM** = tag
> RAM pipeline, **MROB** = miss fifo (the MSHR), **BHU** = BIU handle (the GM/DDR engine),
> **DRCU** = reclaim unit, **DRAM** = line-state bookkeeping. All numbers are model values —
> verify against logs.

---

## 1. The big picture: the data array lives inside the UB

The single most important structural fact: **the D-cache data array is a carve-out of the
Unified Buffer, not a separate SRAM.** `SetShmemSz(shmemSz)` pins the cache lines just above the
SIMT shared-memory window, and every line's data address is `dcacheBase + idx·128`:

```
A6 UB (384 KB):  [0, 256 KB)  shmem (LDS/STS — non-cacheable shared window)
                 [256 KB, 384 KB)  D-cache line data (1024 × 128 B)
A5 UB (256 KB):  [0, 128 KB)  shmem
                 [128 KB, 256 KB)  D-cache line data
```

- Line capacity is `min(UB − shmem, max_dcu_sz)`, and `max_dcu_sz = 128 KB` in both archs —
  so the cache is 1024 lines regardless of UB growth (A6's bigger UB just moves the base).
- **The UB is NOT an L2 for this cache.** There is no second-level lookup: every true miss goes
  directly to GM (DDR) through the BHU; the `miss_fifo_ub` unit is merely the MROB's dedicated
  UB read port that returns filled-line data to the LSU (it exists in both A5 and A6 — the
  "A6-only" assumption is wrong).
- A miss completes only after both flags are collected: GM data arrived (`isMissRdBiuRsp_`) AND
  was refilled into the UB line (`isUbRefillRsp_`).
- The runtime knob is `SetShmemSz` — the SC can trade shmem vs cache capacity within the UB
  (A6 `shmem_sz=256KB` default out of `max_shmem_sz=352KB`, leaving 128KB of cache).

## 2. Geometry and address hashing (identical A5/A6)

| Parameter | Value | Config key |
|---|---|---|
| Line size | **128 B** (1 sector/line — sector logic degenerates) | `line_size` |
| Ways × sets | 4 ways × **64 sets per bank** | `way_num`, `set_num` |
| Banks | **4** tag/data banks | `bank_num` |
| Total | 4·64·4·128 B = **1024 lines = 128 KB** | `max_dcu_sz` |
| Line → bank | `cacheLineIdx % 4` | |
| Replacement | **true LRU** per set (PLRU implemented, disabled) | `tagram_lru_op=0` |

**Bank and set indices are wide XOR hashes, not bit slices** (bank: 2 bits XOR-tapped over
address bits 7–31; set: 6 bits over bits 9–47; tag = `addr >> 15`). Consequences:

- Contiguous 128 B-strided lines spread naturally across the 4 banks/64 sets.
- **Large power-of-2 strides (≥ 2 KB) correlate the XOR taps** and concentrate on one bank/set —
  the classic collision case (§9).
- `DCCI.ENTIRE` fans out 1024 per-way coReqs through the same pipeline (a deliberate
  full-invalidate sweep).

## 3. Request path

```
LSU (per-lane requests, inf depth 64, ≤ 2 warps in flight)
 └─ CLC coalescer: per-warp batching + line merge (§4) → per-bank send buffers
     └─ 1 coReq/bank/cycle → TRAM tag pipeline:
         STG0 (CLC→TRAM handoff, A6-only extra cycle)
         STG1 lookup (arbitration: DRCU > CL > idle-DRCU)
         STG4 → STG5 → STG6 tag check — hit/miss/fake-hit, alloc/evict select, LRU update
         C7RsStg (A6 result FIFO, depth 2, holds warp batches)
         C7 dispatch (1 significant issue/cycle, warp order enforced; hits are nop-issues)
             ├─ BPSQ  → UB port: hit data return / hit store write
             ├─ MROB  → miss fifo I0..I4 → miss_fifo_ub → UB read return
             ├─ BHU   → GM: prebuf → postbuf → DDR read (refill) / DDR write
             ├─ ALLOC → line allocation into tag + free list
             └─ EVICTFIFO → line disconnect → free list
```

Responses funnel back through the commit interface to the CLC, which replays each lane's
original request **in order** to the LSU.

## 4. The coalescer (CLC) — GPU-style warp coalescing

### 4.1 Merge rule

The LSU sends one request **per lane**. The CLC merges lanes into line-requests (coReqs) iff
**same bank AND same 128 B line index**, with byte-bitmask union:

```
merge condition: bitMaskDics[bank].count(addr >> 7)   // same bank, same line
   merged → union of byte masks; lane appended (ordered replay list)
   else   → new coReq for that line
```

Granularity is byte-level within the line; there is no sub-line sectoring (sector = line).
Partial-line accesses are fully supported — each coReq carries the per-lane request queue, the
byte bitmask, and (A6) per-lane addresses/IDs for the UB read/write masks.

### 4.2 Batch boundary — per instruction

A batch closes whenever a lane arrives from a **different instruction id, reduction group, or
memType (global/stack/shared)** — in practice one warp's memory instruction per batch
(`coalesce_depth·2 = 64` payload slots cover a 64-lane warp; at most 2 warps may be in flight
into the CLC). Interleaved single-lane memory instructions from different warps close a batch
per lane → at most 1 coReq/cycle and `dcu_clc_cflt` fires every cycle.

### 4.3 Injection rate — the bank rule

**One coReq per bank per cycle**: same-bank different-line requests serialize at 1/cycle (plain
queueing, no replay); cross-bank requests proceed in parallel (up to 4 line lookups/cycle).
While any bank's send buffer is non-empty, the CLC accepts nothing new (warp-serializing).
A6 additionally caps in-flight lines per batch at 4 (`cl_cflt_check_option=1`; A5 allowed 8).

### 4.4 Best and worst case

| Case | Cost |
|---|---|
| Fully coalesced (all lanes in 1–2 lines) | 1–2 coReqs, 1 tag lookup, on miss 1 GM fill, ~23-cycle pipelined hit |
| Fully scattered (every lane a distinct line) | 32 coReqs, injection ⌈N/4⌉ cycles, each miss = MROB entry + BHU entry + 128 B DDR burst (~360–550 cy each) |
| Scattered but **hitting** | merely slow to inject (⌈N/4⌉ cycles) |
| Scattered and **missing** | multiplies GM traffic by N — the throughput collapse case |

## 5. Tag check, line state, replacement

### 5.1 The four dispositions at STG6

| Condition | Disposition | Path |
|---|---|---|
| Set miss | `MISS` | allocate first invalid way; set full → replacement |
| READ, sectors data-ready | **HIT** | BPSQ only — a *nop-issue*, data always served from UB |
| READ, line allocated but fill in flight, clean | **FAKE_HIT** | MROB only — piggyback the in-flight fill (~100–550 cy) |
| READ, not ready and dirty | valid MISS | evict + refetch |
| WRITE, dirty line | HIT | merge into UB line |
| WRITE, clean line with `refCnt > 1` | valid MISS | other readers in flight (A6 also counts pending FAKE_HITs in the result FIFO) |
| Non-cacheable (`.nca`) | `LD_NCA/ST_NCA` | MROB+BHU direct, no allocate |

### 5.2 Line state

Per line (`cacheLineIdx`-keyed): valid/stack/global flags, dirty, **refCnt** (in-flight
readers), sector-valid set, byte-granular dirty set, tag address. `refCnt` saturates at
`max_ref_cnt` — **A6: 7, A5: 31** — at which point extra misses take a `FREE_CMD` fallback that
resets the count (churn). A5 had a second write-refcount (`wrefCnt`); it is **dead in A6**
(functions assert; evict dispatch types collapse 8 → 4).

Free-list: per-bank bitmap groups (`freelist_option=1`, `cl_group_num=32`).
**A6 requires free lines in ALL banks before any allocation** (result-FIFO batches can span
banks); A5 allocated per-bank.

### 5.3 Replacement and the eviction pipeline

Set-full miss → LRU victim → disconnect from tag → dispatch:

- clean victim → EVICTFIFO only (silent)
- dirty victim → EVICTFIFO + UB read + DDR write (writeback)

The disconnect→free pipeline: EVICTFIFO depth **24** (3 ports: TAGRAM/MROB/BHU, 1 push/port/cycle;
push-blocking margin A6 14 / A5 11 entries), then `rdy_delay=4` + `cl_free_delay=4` cycles — a
replaced line is unavailable for **~8+ cycles** even when clean. Replacement under pressure is
real cost, not a bookkeeping flip.

## 6. The miss path: MROB → BHU → DDR

### 6.1 MROB (the MSHR)

Single miss fifo (`missfifo_num=1`), depth `miss_fifo_len` **A6 384 / A5 256**, internal pipe
I0–I4 (issue fifo depth 4). One push per cycle; global gate at `len−1` refuses → C7 stalls →
TRAM backs up → CLC buffers fill → LSU blocks (the MSHR-full back-pressure chain). Under miss
storms the MROB RAM favors accepting new misses over returning data (write > read arbitration).

### 6.2 BHU (the GM engine)

```
C7 → M1 PreBuf (9 entries) → I1 PostBuf (A6 256 / A5 128 entries)
   → I2 → I3 (RD and WR issue FIFOs, depth 4 each)
   → I4: RD → DDR read request | clean write → fast-path (no DDR)
   → I5: WR → DDR write (write-ostd limit 32) → I6 responses
```

- **PostBuf** is the outstanding-GM-request tracker. Entries are chained by a **16-bit
  compressed address** (`bhu_comp_hash_op=2`; A6 adds `HASH_53_TO_16BIT` for reduction/atomic
  warpId folding): equal compAddr → same chain, **only the chain head may issue** — requests
  hashing to the same DDR channel serialize in order regardless of buffer depth.
- Issue eligibility: valid ∧ chain-head ∧ not-issued ∧ issue-FIFO not full ∧ write-data ready
  (2 cycles after the UB data arrives).
- Total GM outstanding ≤ `bhu_biu_rw_otsd` (**A6 256 / A5 128**).
- DDR transactions are full-line 128 B bursts; the BIU port is single
  (`simt_dcache_port_num=1`, 128 B width) — one GM port for the whole cache.
- Miss fill: GM data is **written into the UB line** (BHU UB-write, latency 6, with RMW merge
  for partial lines), then MROB's UB read returns it to the LSU.
- Write-through (STG) and dirty writebacks share the same BHU; the write ack path adds
  `vec_bresp_latency = 10`.

## 7. Latency budget

Front-end (CLC→C7) ≈ 8 cycles on A6 (STG0 handoff + 6 pipe stages + result FIFO) — A5 is one
cycle shorter (no STG0).

| Path | Budget | Total |
|---|---|---|
| **Load HIT** | 2 (inf/CLC) + 8 (TRAM) + 7 (UB read `SIMT_R`) + 6 (LSU→MRF `dc_rd_latency`) | **~23 cy** pipelined (measured ~19 on A5 logs); hits are nop-issues, so C7 is not the limiter |
| **Load MISS (cold, DDR)** | front-end ~10 + MROB ~5 + BHU ~5 + **DDR read 330–510** (`min_read_latency=330, diver=180`) + UB refill 6 + UB read 7 + LSU 6 | **~360–550 cy**, DDR-dominated |
| **FAKE_HIT** | miss minus the TRAM/alloc front-end | ~100–550 cy |
| **Store STG (write-through)** | UB write 3 (immediate, non-blocking) ∥ BHU write path ~350–530 to GM completion | non-blocking to the warp |
| **Store STK (write-back)** | zero until eviction; then the dirty-evict write path | |
| **Eviction** | disconnect + 8+ cycles to free list; dirty adds UB read + DDR write | |

DDR model: reads/writes 330–510 cycles randomized; L2-range addresses (below the DDR window)
resolve at ~216 cycles. Sustained GM bandwidth differs sharply: DDR `bandwidth_limit`
**A5 30 → A6 76** (~2.5×), L2 read BW 100 → 131 — A6 improves miss *throughput*, not latency.

## 8. Back-pressure: how the cache stalls warp issue

The 14-condition issue gate includes `dcache_entry_full` (bit 12) — the producer is the
top-level gate: when the **global free-line count hits zero**, the LSU stops issuing memory
instructions (this is the `dcu_cl_bp` PMU event). Two ways to get there:

1. **Eviction storm**: EVICTFIFO full → no line can be disconnected → nothing freed. Typically
   triggered by set thrash with dirty (stack) victims.
2. **refCnt saturation** locking all lines (A6's max 7 makes this far easier to hit than A5's 31).

The MSHR-full chain back-pressures identically: MROB full → C7 stalls → C6/C5/C4 hold → CLC
send buffers fill → LSU blocks. Measured in real kernels MSHR pressure is usually small
(1–5% of stalls) — scoreboard wait on the ~550-cycle misses dominates instead.

## 9. Hazards and pathological cases

| # | Hazard | Mechanism |
|---|---|---|
| 1 | **Set thrash** | > 4 hot lines per set → `TAGRAM_REPLACE_EVICT` per access; dirty stack victims add a BHU write + ~340–510 cy + EVICTFIFO occupancy each — the eviction-storm → `dcache_entry_full` loop |
| 2 | **Bank/set collisions** | power-of-2 strides ≥ 2 KB correlate the XOR taps → serialization on one bank (1 coReq/cycle) |
| 3 | **refCnt saturation** | > 7 (A6) concurrent tracked readers of one line → FREE_CMD churn |
| 4 | **DRCU lookup preemption** | bank free ≤ 8 (A6) → STG1 serves DRCU instead of lookups — latency spikes exactly when busiest |
| 5 | **C7 sig-issue serialization** | misses/allocs/evicts are warp-ordered *significant* issues (1/cycle); heavy missy batches hold C7; only hit nop-issues fill the gaps |
| 6 | **BHU channel chains** | same 16-bit compAddr → in-order chains; write-through storms bottleneck on `bus_write_port_num=1` |
| 7 | **UB port contention** | BHU refills contend with GSU/LSU UB traffic (shared ports; BHU read can block a GSU store port) |
| 8 | **Atomic throughput** | each ATOM lane is a significant issue + full RMW round trip (GM read → GM write) per line |
| 9 | **CLC batch churn** | interleaved single-lane memory instructions → 1 coReq/cycle, `dcu_clc_cflt` every cycle |

## 10. Write policy

| Space | Policy |
|---|---|
| **STK** (stack/spill) | `stk_wrmode=0` = **write-back** + allocate: dirty lines stay in cache, written to GM on evict |
| **STG** (global) | `stg_wrmode=1` = **write-through** + allocate: writes update the UB line (if present) AND always go to GM; no dirty global lines accumulate |
| Full-sector stores | a fully-written 128 B sector of a **missing** line needs no GM read (`DirtyFillRdy`) — a full-line store to a fresh line never fetches |

Loads allocate on miss (cacheable). `.nca` bypasses tags and allocation.

## 11. Reclaim (DRCU) — the background cleaner

Frees lines when per-bank free lists run low, with hysteresis:

| Threshold | A6 | A5 | Action |
|---|---|---|---|
| `frc_thr_low` | 10 | 40 | any bank free ≤ low → start cleaning |
| `frc_thr_hign` | 20 | 80 | any bank free ≥ high → stop (anti-oscillation) |
| `drcu_stall_clc_thr` | 8 | 25 | free ≤ thr → **preempt lookups at STG1** |

Victim scan: `reclaim_option=2` = strict in-order sweep over each bank's 256 entries (random
and round-robin-LRU options exist but are disabled); recently-accessed lines (`acc_bmp`) are
protected; DRCU ignores refcounts (`drcu_cnt_op=1`). Victims dispatch through the same
clean/dirty evict machinery. **A6 tolerates a nearly-full cache and preempts lookups much later
than A5** — tighter headroom management on the arch with the bigger UB.

## 12. Runtime configuration summary

Geometry and write policies are fixed; the live runtime knob is the **shmem↔cache split**:
`SetShmemSz` moves `dcacheBase` (SC-controlled; expert mode exposes the full UB as shmem on A6).
`StartVf/EndVf` no longer perform the A5 L2-hint VF check on A6.

## 13. Optimal access patterns (the checklist)

1. **Warp-contiguous, 128 B-aligned loads** — 1–2 coReqs/warp, hit path ~23 cy pipelined.
2. **Working set ≤ 128 KB** (1024 lines), ≤ 4 lines per XOR-hashed set — 100% hits, no
   replacement, no DRCU. Keep hot stack data small: stack is write-back and its dirty evictions
   are the expensive ones.
3. **Spread banks/sets**: contiguous data self-spreads; avoid ≥ 2 KB power-of-2 strides;
   interleave colliding arrays at odd offsets (`TAGRAM_REPLACE_EVICT` ≈ 0 is the target).
4. **Full-sector stores to fresh lines** — skips the fetch-on-write.
5. **STG for streamed output** (write-through, no dirty accumulation); STK/write-back only for
   in-cache reuse.
6. **< 7 concurrent same-line readers** (A6 refCnt cap).
7. **Miss concurrency within MROB 384 / postbuf 256** — sustained scattered-missing traffic
   saturates the single BIU port and the DDR bandwidth limit.
8. Avoid interleaving memory instructions from different warps (batch churn) and atomics in
   hot loops (1 sig-issue/lane + 2 GM round trips).

## 14. A5 → A6 delta

**Unchanged**: all geometry (128 B/4-way/64-set/4-bank/128 KB), write policies, true-LRU,
EVICTFIFO 24/4/4, PreBuf 9, comp-hash op, atomic sig-thread policy, UB DC-port latencies
(SIMT_R 7, SIMT_W 3, BHU_R 3, BHU_W 6), DDR read latency 330/180.

| Change | A5 → A6 | Impact |
|---|---|---|
| `miss_fifo_len` | 256 → **384** | +50% MSHR entries |
| `bhu_postbuf_depth` / `bhu_biu_rw_otsd` | 128/128 → **256/256** | 2× GM outstanding |
| DDR `bandwidth_limit` | 30 → **76** | ~2.5× sustained GM BW (latency unchanged) |
| `max_ref_cnt` | 31 → **7** | far earlier refCnt saturation |
| DRCU thresholds | 40/80/25 → **10/20/8** | much later cleaning, later lookup preemption |
| TRAM pipeline | STG1–STG8 (bypass stage) → **STG0–STG7 + C7RsStg result FIFO (depth 2)** | +1 CLC→TRAM cycle; warp-batch decoupling |
| C7 dispatch | simple → **warp-ordered sig-issue + nop-gap-fill + C3 bubble squeeze** | |
| `wrefCnt` | live | **dead** (evict dispatch 8→4 flavors) |
| MROB thread split | `mrob_thread_inner_split=1` | → `inter_thread_split` + `uop_split_order_reverse` (moved to the UB interface) |
| RWDB keys | explicit entry sizes | removed (per-ISA counters) |
| Allocation gating | per-bank | **all-banks-free required** |
| compAddr hash | up to op 4 | + `HASH_53_TO_16BIT` (op 5) |
| GSU refcount-dec latency | 3 | → 6 (EVICTFIFO margin 11 → 14) |
| Coalescer in-flight cap | 8 CL/batch | **4 CL/batch** (`cl_cflt_check_option=1`) |
| `lsu_idle_latency` | — | 4 (new) |

Structurally: A5 keeps the D-cache in a sibling unit directory with helper modules
(para/pmu/define/aux splits); A6 inlines everything into the SIMT unit (a 970-line define header
and a single large tag-RAM source). The algorithmic core (coalescer, line state, miss fifo,
BHU, reclaim) is 1:1 — the A6 work is pipeline restructuring, capacity scaling, and cleanup.

Do not conflate this cache with the cube/vector-core `[DCACHE]` block (64 B lines, 32 KB) — a
completely separate structure.

## 15. Log verification

- `rvec.simt.dc.dump`: per-cycle events — `tagRst:MISS|HIT|FAKE_HIT`, C7 dispatches, ALLOC/EVICT
  (`TAGRAM_REPLACE_EVICT`), DRCU activity, back-pressure (`TAGRAM_MROB_BP`,
  `TAGRAM_EVICTFIFO_BP`, `dcu_cl_bp`, `dcu_clc_cflt`).
- Stall side: `dcache_entry_full` (CheckBitMask bit 12) in `rvec.simt.ts{0-3}_log.dump`.
- Cross-checks: hits ≈ 23 cy end-to-end (subtract for A5's shorter front-end); cold misses
  360–550 cy; MSHR-full should stay ≈ 0 unless scattered-missing traffic saturates 384 entries.
