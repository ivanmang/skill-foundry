# SIMT Execution Model (A5 + A6) — The Vector-Thread Engine

> **Scope**: The SIMT (Single Instruction Multiple Thread) engine inside the Ascend vector core —
> warps, threads, the MRF register file, warp scheduling, the SIMT VALU pipeline, divergence, sync,
> and the complete A5→A6 delta. This is the SIMT counterpart of
> [a6-vector-pipeline.md](a6-vector-pipeline.md) / [a5-vector-pipeline.md](a5-vector-pipeline.md).
> Memory-hierarchy internals (D-cache, coalescing, UB interface) are in [simt-dcache.md](simt-dcache.md);
> the SIMD-vs-SIMT efficiency comparison is in [simt-vs-simd.md](simt-vs-simd.md).
>
> **Sources**: cycle-accurate CA model source (`pem/unit/simt/*`, both archs), CA config files
> (`[SIMT.*]` sections), the SIMT ISA user guides (V310 for A5 / V920 for A6), the SIMT VALU
> latency workbook, CCE SIMT intrinsic headers, and real `rvec.simt.*.dump` logs.
> Latency/throughput numbers are model values — **always verify against real sim logs**
> (`rvec.simt.ts*_log.dump`, `rvec.simt.exu*.dump`, `rvec.simt.dc.dump`).

---

## 1. What SIMT Is: The Second Engine in the Vector Core

### 1.1 Engine placement

The vector core (rvec top, `PemRvecTop`) hosts **sibling engines**:

```
                    ┌────────────────────────────────────┐
                    │           PemRvecTop                │
                    │                                     │
   SC-side ────────▶│  simdCa_ (PemSimd)   SIMD engine    │── EXU0/EXU1(/EXU2) ──▶ VRF ─▶ UB
                    │  simtCa_ (PemSimt)   SIMT engine    │── 4× WSU+VALU+LSU ──▶ MRF ─▶ D-cache
                    │  sfuCa_              SFU            │
                    │                                     │
                    │  one shared icache (PemSimtICache)  │
                    └────────────────────────────────────┘
```

- **SIMD** (`simdCa_`) executes vector-function (VF) bodies with whole-vector instructions
  (RV_VADD etc., 256 B per vreg) on the EXU pipeline.
- **SIMT** (`simtCa_`) executes *the same VF bodies* as CUDA-style thread programs: the same
  instruction stream is fetched, but each instruction is a **warp-wide** op over 32 per-thread
  registers.
- Both engines share **one icache** (`PemSimtICache`, class lives in the simt unit); SIMT has its
  own D-cache, LSU, and register file (MRF).
- SIMT is enabled by `[ARCH].simt_flag_en = 1` (both A5 and A6 — architectural constant).

### 1.2 Time-multiplexed execution (critical)

**The two engines are mutually exclusive in time — they never run concurrently.** The dispatch
guards in the rvec top are symmetric:

| Transition | Guard (source-verified, identical A5/A6) |
|---|---|
| SC → SIMD (`SendSimdInstr`) | blocked while `simtIssIdle_ > 0 \|\| simtExeIdle_ > 0` (any SIMT instr in flight) |
| SC → SIMT (`SendSimtInstr`) | blocked while any SIMD instruction is in flight |

Consequences:

- A vector core alternates between SIMD phases and SIMT phases; there is no
  instruction-level interleave and no shared issue bandwidth.
- **SIMT never "adds" throughput to SIMD** — a region is either SIMD or SIMT. Speedups come from
  doing a *region* more efficiently in one mode than the other (see [simt-vs-simd.md](simt-vs-simd.md)).
- Switching between modes costs a mode transition (§1.3); ping-ponging per-tile destroys both.

### 1.3 Entry and exit: FORK and JOIN are ISA instructions

| Direction | Mechanism | Detail |
|---|---|---|
| Scalar → SIMT | **`VF_SIMT`** (VF-fetch, SIMT dispatch form) | sets thread-block dims + per-thread register count, starts a SIMT VF body |
| SIMD → SIMT | **`RV_FORK`** | a SIMD-stream instruction, retired in the SIMD IFU under `canExecFork_()`, calls `simtCa_->PushIsa` — switches the *running* VF body to SIMT mode |
| SIMT → SIMD | **`SIMT_JOIN`** (per-warp) | sets the warp's `joinEntry_` bit and `joinPc_ = pc+8`, then `EndWarp(warpId_)`; the VF joins back to SIMD only when **all** thread schedulers (`ts_`) are idle |

The per-warp JOIN means warps can finish independently; the SIMD engine resumes once every warp
has joined. `SIMT_JOIN` is visible in instr-mix logs as `SIMT_JOIN`.

### 1.4 Compiler-level view

- CCE exposes SIMT kernels as `__simt_vf__` functions, launched from scalar (`__tf__`) host code:
  ```cpp
  __simt_vf__ LAUNCH_BOUND(1024) void my_kernel(__gm__ float* out, __gm__ const float* in) {
      uint32_t tx = threadIdx.x;      // lane in warp (0..31)
      uint32_t ty = threadIdx.y;      // warp id
      ...
  }
  __tf__ void host(...) {
      cce::async_invoke<my_kernel>(cce::dim3{32, kWarps}, args...);  // dim3.x=lanes, dim3.y=warps
      pipe_barrier(PIPE_ALL);                                         // scalar waits for SIMT completion
  }
  ```
- The PTO compiler-level form is `pto.vthread_fetch` with `dispatch = "simt"` (maps to `VF_SIMT`).
- A SIMT launch has a fixed overhead of **~1,100 cycles** on A5 (warp configuration + first
  barrier + cold D-cache startup, CA-measured). Amortize it across enough work (measured
  crossover: SIMT beats a DMA baseline at batch ≥ 3–4 for a small embedding kernel).

---

## 2. Execution Geometry: Threads, Warps, Blocks

### 2.1 The warp

| Property | Value | Source |
|---|---|---|
| Warp width | **32 threads** (`WARPSZ=32`, `[SIMT.ARCH].thread_num=32`) | ISA guide + config |
| `LANEID` | `vthreadID % 32`, 5-bit SPR | ISA guide |
| `LANEMASK_{EQ,LE,LT,GE,GT}` | 32-bit per-thread SPRs (active-lane masks) | ISA guide |
| Warp ID | `TID / 32` | ISA guide |
| No warp-id SPR exists — lane identity only via `laneid()` / lanemasks | | CCE headers |

### 2.2 Thread blocks and IDs

- 3-D thread block: `VTHREADDIM/VTHREADID.{x,y,z}`, each axis 12-bit; **x is the fastest axis**
  (contiguous x = contiguous lanes = coalesced memory).
- `TID = x + y·dimx + z·dimx·dimy`; `WarpID = TID/32`.
- Grid layer: `BLOCKDIM/BLOCKID` (block index in grid), `SUBBLOCKDIM/SUBBLOCKID` (SubGrid), all
  SC-configured before kernel launch.
- Scheduling entity around blocks: A5 uses FFTS (`FFTS_THREAD_DIM/ID`); A6 replaces cross-core FFTS
  with **intra-block sync** (`set_intra_block`/`wait_intra_block`, `[ARCH].wait_intra_block_en=1`,
  backed by the A6-only `[HSCB]` hardware sync-control buffer: cross-core rd/wr latency 20/15 cy,
  buffer latency 10 cy).
- CCE builtins: `threadIdx/blockDim/blockIdx/gridDim` (per-axis X/Y/Z forms); A6 adds the
  flat-TID `TID_mx/my` magic-divisor SPR pair for cheap `TID → (x,y,z)` decomposition.

### 2.3 Capacity

| Parameter | A5 | A6 |
|---|---|---|
| SIMT cores per AI Core (`[SIMT.SYS].num_cores` = `[ARCH].vec_core_num`) | **2** | **1** |
| Max warps per SIMT core (`max_warp_num`) | 64 | 64 |
| Threads per core | 2048 | 2048 |
| **SIMT threads per AI Core** | **4096** | **2048** |
| Issue schedulers per core (`issue_num`) | 4 | 4 |

### 2.4 Launch bounds and occupancy (the MRF partition rule)

Per-thread register count is a **power of 2 chosen at launch** (VFSIMT/FORK). The resident-warp
count follows from the MRF partition formula (source-verified in the MRF unit):

```
warpNum = total_reg_num / issue_num / 4 / 32 / regs_per_thread
        = 131072 / 4 / 4 / 32 / regs = 256 / regs_per_thread,   capped at 64
```

| regs/thread | resident warps (per scheduler ÷4) | occupancy |
|---:|---:|---:|
| 4 | 64 (16/sched) | 100% |
| 8 | 32 (8/sched) | 50% |
| 16 | 16 (4/sched) | 25% |
| 32 | 8 (2/sched) | 12.5% |
| 64 | 4 (1/sched) | 6.25% |

`LAUNCH_BOUND(N)` trades registers against warps (CA-verified on A5):
`LAUNCH_BOUND(1024)` → 32 GPRs/thread, up to 32 warps; `LAUNCH_BOUND(512)` → 64 GPRs/thread,
up to 16 warps. Register pressure spills to the per-warp stack and is expensive: one measured case
(32-GPR config + an 8-element local array → 33 GPRs) showed **SIMT_busy +30%**.

### 2.5 Retirement

- `END` is **per-thread** (predicable); a warp retires when all 32 lanes have ENDed.
- The whole VF retires when **every** thread has ENDed.
- `SIMT_JOIN` (§1.3) is the mode-switch exit; SIMT context (MRF contents) is **not preserved**
  across VFs (A6 additionally *resets* the MRF on VF entry, `[SIMT.REG].VF_reset_MRF_option=1`).

---

## 3. The MRF — SIMT Register File (and VRF Comparison)

### 3.1 ISA-visible registers

| Class | Range | Width | Notes |
|---|---|---|---|
| General (MRF) | `R0–R127` | 32-bit per thread | `R127 = RZ` constant-zero; count per thread = power of 2 set at launch; 64-bit operands = even-ID pairs, 128-bit = multiple-of-4 quads; narrow results zero-extend |
| Predicates | `P0–P7` | 1-bit per thread | `P7 = PT` (always-true); per-thread activity bits = the EXEC MASK source |
| Scalar (RO) | `S0–S59` (A5: S0–S63) | 16-bit | scalar-unit → SIMT, source-only, at most one per instruction |
| Scalar GPRs | `X0–X31` | 64-bit | scalar-unit registers feeding SIMT |
| SPRs | 29 storage slots in the model (0x0–0x1C), 22 ISA-visible | 32-bit | read via `S2R`/`S2RL`; 5 classes: global (BLOCKDIM/ID, VTHREADDIM, COREID, VECCOREID, SUBBLOCK*, FFTS*, SYS_VA_BASE, WARP_STACK_SIZE), per-warp (PC, DVG_STACK_SZ/BASE), per-thread (VTHREADID = `warpId<<5 \| lane` since ISA ≥ 11.9.3), per-lane (LANEID, 5 LANEMASKs), CLOCK |
| A limited-entry "register cache" must be drained at CALL/RET | | | ISA guide |

### 3.2 Microarchitecture (identical geometry A5/A6)

| Property | Value | Config key |
|---|---|---|
| Total MRF SRAM per SIMT core | **128 KB** (`total_reg_num = 131072` bytes) | `[SIMT.ARCH].total_reg_num` |
| Per scheduler (÷ `issue_num=4`) | **32 KB** | (matches FPGA `MAX_MRF_SIZE = 0x8000`) |
| SRAM banks | **2** | `[SIMT.REG].sram_bank_num` |
| LSU write ports into MRF | 2 request queues (BPSQ/MROB), 1 physical write (`lsu_write_option=1`) | `[SIMT.REG].lsu_wr_port`, `lsu_write_option` |
| D-cache → MRF read latency | 6 cycles | `dc_rd_latency` |
| D-cache → MRF write latency | 2 cycles | `dc_wr_latency` |
| Arch reg limits | r≤127 (+RZ), p≤7 (+PT) | `max_r_reg_num`, `max_p_reg_num` |
| Scalar reg limit | A5: 64 → A6: **60** | `max_s_reg_num` |
| Write option | single-port style | `lsu_write_option = 1` |

Reads are served through **2 read banks per scheduler** (PMU counters `MRF_READ_BANK0/1`).
**Bank mapping = register-index parity** (`bank = idx % 2`, proven at every call site:
`RdBitMapGen`, `WbBitMapGen`, `SendWrReq`, LSU PBLSQ read path):
even registers → bank 0, odd → bank 1, identically for all accessors.

**Read scheduling (`rdSplitCyc_`) — the bank-conflict rule:**

- One read per bank per cycle; sources on **different** banks read in the same cycle
  (2 reads/cycle) → `rdSplitCyc_ = 0` → no stall.
- 2 sources on the **same** bank → cycles 0,1 → `rdSplitCyc_ = 1`; 3 same-bank → 2.
- **64-bit pairs (`Rn`+`Rn+1`) are even+odd → always on different banks → never split.**
- 4-source IMAD/FFMA (`Rk`+`Rk1`): the Rk pair is forced to a later cycle (≥1) — never cycle 0.
- DVG-pipe instructions read strictly serially, 1 register per cycle.
- **After issuing an instruction with `rdSplitCyc_ = k`, the ENTIRE scheduler cannot issue for
  k cycles** (next issue at T+k+1) — the stall hits all 8 slots, every pipe. `k=0` sustains
  1 instr/cycle. **`SIMT_IMAD` with an immediate operand always costs ≥1 stall cycle.**
- The scheduler-level read-port check (`MRFRegRdBusy_`) is a single OR over both banks — more
  conservative than the physical 2-port structure: cross-instruction bank-parallel reads are not
  admitted even though one instruction can read both banks in the same cycle.

**Write scheduling:**

- EXU/DVG writes: 1 per bank per cycle, **reserved at issue time** at
  `wbCyc = rdSplitCyc + latency` (dual-dst writes land on consecutive cycles, each on its own
  bank — the even dst goes first, one cycle earlier).
- LSU load writes: 2 request queues (BPSQ fast-path port 0, MROB port 1) but
  `lsu_write_option=1` = **one shared physical write port** core-wide, **MROB prioritized over
  BPSQ**; a write is admitted only if no EXU/DVG write to that bank is reserved exactly 4 cycles
  ahead (`wrBank_[bank].test(4)`).
- DVG-pipe writes **broadcast to both banks** and block D-cache reads for 2 cycles.
- LSU/DCU reads of the MRF are additionally gated by "no EXU/DVG read on that bank this cycle"
  (`canDcuAccess`) and the DVG in-flight block; D-cache read latency into MRF = 6, write = 2.

### 3.3 Dependency pools — there is NO register renaming

`[SIMT.ARCH]` carries `total_phy_v_reg = 26`, `total_phy_p_reg = 32`, `total_sb = 32` — but these
are **dead config keys**: no code in the SIMT unit references them (their comments describe a
256-bit-element physical-register scheme that this model does not implement). The live scheme:

- **No renaming anywhere** — MRF addresses are architectural `(bundleId, regIdx, lane)`.
- RAW/ordering via the **per-warp scoreboard**: 4 scb IDs × 3-bit counters (§4.4).
- Structural hazards via **RSU/MRF time bitmaps** (§4.3 conditions 5–9).
- Value forwarding via the **4-stage bypass table** (`WB_R0/R1/R2/ALU` taps).
- WAR hazards are **only logged** (`WAR_MRF_` timestamps, no stall) — verification aid.

### 3.4 MRF vs VRF (the SIMD register file)

| Property | **VRF (SIMD)** | **MRF (SIMT)** |
|---|---|---|
| Register width | **256 B** — one full vector (`vreg_length=256`; 64 fp32 / 128 fp16 / 256 int8 elements) | **32-bit per thread** |
| Arch names | 128 vregs | 128 (`R0–R127`, R127=RZ) |
| Programming model | whole-vector ops (one instr = one 256 B vector result) | per-thread regs; one instr = 32 lanes × 32-bit results |
| Total storage | 68 phys × 256 B ≈ **17.4 KB** rename pool (+32 preg) | **128 KB** per SIMT core (32 KB/scheduler) |
| Banks | port-limited (no bank config) | **2 SRAM banks** per scheduler partition |
| Read path | 4 vreg read ports (`ex_vreg_rd_pt_num=4`) | 2 read banks + bypass occupying rd port (`bypass_occupy_rd_port=true`, `wb_rd0_bypass_enable=true`) |
| Write ports | 1/EXQ (A6 `[1,1,1]` per EXQ0/EXU1/LNQ; A5 1 in dual-issue) | 2 LSU write ports + EXU writeback |
| Dependency tracking | vreg/preg scoreboards (`vreg_avail`, `c_cycle_phy_vreg_stall`) | per-warp scoreboard + wait bitmask (§4.4) |
| Allocation | per-VF static | per-warp chunk at launch: `warps = 256/regs` (§2.4) |
| Persistence | per VF | **not preserved between VFs**; A6 resets on entry (`VF_reset_MRF_option=1`) |
| Typical hazards | `SRC_NOT_READY_VREG`, `DST_PORT_LIMIT`, 3-src stall | MRF rd/wr bank conflicts gate issue; read-split serialization |

**Why the difference matters**: SIMD amortizes one instruction over 256 B of data — register
*bytes per instruction* are huge, so a small file suffices. SIMT runs one instruction per 32
lanes × 4 B = 128 B, but keeps **32 independent warp contexts live** for latency hiding, so the
file is 7× larger and *partitioned per warp*.

---

## 4. The Warp Scheduler (WSU)

### 4.1 Four schedulers per core

`issue_num = 4` — four thread schedulers (`ts0..ts3`), one per MRF quarter. Aggregate peak issue
rate = **4 IPC** (1 per scheduler per cycle). Naming note: "WSU" in PMU counter names means the
thread scheduler itself; the `pem_simt_wsu_irs` module (A6 splits it out; A5 folds it into the
scheduler) is the per-slot **instruction-fetch buffer** (IRS, 2 × 16 B per warp) plus the
round-robin L0-request arbiter — one fetch request per cycle per scheduler, with the shared L0
pre-filter (§5.1), not a second scheduler.

### 4.2 Warp → scheduler assignment (fixed at fork)

Each warp is **permanently assigned to one scheduler** at creation (`GenSimtTask` at VF start):
`warpId = 4·bundleId + schId`, where bundleId ∈ [0,16) is the warp's slot within its scheduler
and schId ∈ [0,4). The MRF is indexed by `bundleId`, not global warpId. A warp never migrates
between schedulers; 16 bundles × 4 schedulers = 64 warps.

### 4.3 The per-cycle issue algorithm (per scheduler)

```
for each of the 8 L1 slots (parallel):
    1. Wake          — sleeping warps wake when their stall counters expire
    2. Decode        — pull instruction from the warp's IRS (2×16B fetch buffer)
    3. uop build     — RSU assigns latency, FU, MRF/PRF bank bitmaps
    4. hazard screen — the 14-condition check (§4.4); pass → enter the single-entry RS
arbitrate over ready slots (§4.5) → issue exactly ONE instruction per scheduler per cycle
```

At issue the scheduler: increments the scoreboard (`rscb`/`wscb`), ORs the RSU busy bitmap,
sets MRF bank occupancy bitmaps, increments the warp's exec token, advances the PC, and routes
by pipe: `RVECLP → DVG`, `RVECEX → EXU`, LD/ST → PBLSQ, control → other queues.

### 4.4 The 14-condition warp issue gate (CheckBitMask)

A warp instruction issues only when **all 14 conditions** hold — this is the definitive stall
taxonomy, logged per cycle per scheduler in `rvec.simt.ts{0-3}_log.dump`:

| Bit | Condition (log name) | Meaning |
|---:|---|---|
| 0 | `wp_exec_work` | warp has work to execute |
| 1 | `vthreadID_calculate` | vthread ID computed |
| 2 | `stall_cyc_zero` | per-warp stall counter expired |
| 3 | `scb_zero_ind` | scoreboard: no pending dependency |
| 4 | `scb_otsd_overflow` | scoreboard outstanding not overflowed |
| 5 | `MRF_rd_no_conflict` | MRF read bank conflict-free |
| 6 | `PRF_rd_no_conflict` | predicate RF read conflict-free |
| 7 | `MRF_wr_no_conflict` | MRF write conflict-free |
| 8 | `PRF_wr_no_conflict` | predicate RF write conflict-free |
| 9 | `resource_no_conflict` | EXU/pipe resource free |
| 10 | `stack_not_sleep` | not stalled on the hardware stack |
| 11 | `membar_not_sleep` | not stalled on a memory barrier |
| 12 | `dcache_entry_full` | D-cache MSHR/entry NOT full (memory back-pressure gates issue) |
| 13 | `rd_split_entry_full` | read-split queue NOT full (MRF serialization saturation) |

Stall-bit grouping used in CA analyses: bits 2–0 pipeline/setup, bit 3 **scoreboard** (memory
wait), bits 5–8 register file, bit 9 EXU, bit 12 MSHR, bit 13 read-split.

### 4.5 Arbitration policy

`gto_arb_switch = 0` (both archs) = **greedy round-robin**: the scan starts *at the last
winning slot*, so one ready warp issues back-to-back until it stalls. Mode 1 = strict
round-robin; mode ≥ 2 = lowest-exec-token-first.

The **exec token** (12-bit per warp, compare at LSB 3) counts *issued instructions* (not age);
when a token crosses `exec_token_threshold = 2048` the arbiter rebias forces a switch — warp
monopolization is bounded. L2-parked warps' tokens freeze while parked.

### 4.6 Preemption (L1 ↔ L2 warp swap) and the scoreboard

Every cycle each scheduler attempts `SwapL1L2Warp`: the **lowest-exec-token AWAKE L2 warp** may
swap in, evicting a **sleeping** L1 warp to an L2 slot. The swap costs a 1-cycle cooldown plus
scoreboard-copy latency (`l2_copy_scb_latency`: A5 6 → A6 4) and an IRS flush+refetch. Warps at a
barrier or membar are never swapped and never auto-woken.

**Scoreboard semantics (hardware side)**: each warp has 4 scb IDs × 3-bit counters. At issue,
`rscb`/`wscb` fields increment the counters; they decrement 3 cycles after the LSU read / write
completes. Issue requires `(scbMask & waitBitMask) == 0` — the compiler's wait bitmask must
intersect zero pending scoreboard state. The OTSD mechanism caps **6 outstanding LD/ST per
scb-id** (bit 4 of the issue gate, `scb_otsd_overflow`). WAR hazards are only logged, never
stalled.

### 4.7 The software scheduling contract (compiler side)

The ISA is **software-scheduled** — the compiler (not hardware reordering) encodes dependency
waits per instruction:

| Mechanism | Use | Rule (ISA guide) |
|---|---|---|
| `stall_cyc` | "issuing delay of the next instruction" — fixed-latency dependencies | producer with known latency → consumer sets stall_cyc = latency |
| `wait_bitmask` (scoreboard) | **variable-latency ops only** (LDG/STG, ATOM) | producer of unknown latency → consumer waits on the scoreboard bit |
| `yield` | "software warp swap control" — on every instruction | compiler can hand the scheduler to another warp; **all 18 128-bit encodings (ATOM, FP-imm variants, IMAD.X, IADD.X(imm), ISETP(imm), IMNMX(imm), LOP3(+imm), CALLI) hard-wire yield=1** |
| `NOP` | pads stall_cyc overflow | when the required delay exceeds the field |
| branches | must set `stall_cyc` = own latency | MUFU ops are fixed-latency (no scoreboard) |

Register-cache entries must be freed before CALL/RET, and a register drain is required before
any divergent branch. The hardware gate (§4.4) and this software contract meet at issue.

### 4.8 The Utilization Paradox (measured)

The SIMT engine counts "busy" whenever **any** warp issues any instruction — including an LDG
that immediately stalls ~550 cycles. Measured case: 98.4% SIMT utilization with only 1.13×
speedup over a DMA baseline (memory-latency-bound). **High SIMT busy% ≠ throughput** — always
pair utilization with the stall mix (scoreboard share) and aggregate IPC.

---

## 5. Pipeline and Functional Units

### 5.1 Front-end (fetch hierarchy, source-verified)

```
per warp: IRS (2 × 16 B entries = 2–4 instrs, PC at 16B granularity)
   │  one L0 request per cycle per scheduler (round-robin over the 8 slots)
   ▼
L0 pre-filter: 8 × 64 B = 512 B ([SIMT.L0], A6) — 1-cycle response, 4 read ports
   │  miss →
L0 MISQ: 4 entries, 1 icache request/cycle, per-warp fetch locks
   │  miss →
shared vector icache: 8 KB, 2-way, 128 B lines on A6 (16 KB / 4-way on A5), shared SIMD/SIMT
   │  miss → BIU (128 B/cycle, 16 outstanding)   [merge_ic_dc_biu_port=true]
```

- Filter-hit fetch-to-issue ≈ **4–5 cycles**; icache-hit adds ~3.
- **Peek prefetch** (A6, at VF start): the MISQ prefetches sequential 128 B lines up to
  `min(VF code range, 1 KB hold window (8 lines), 4 KB page boundary)`; the stream resets to
  follow demand misses.
- A5 replaces the L0 pre-filter with a 16×8 instruction-buffer FIFO (64 B/cycle write BW,
  4-line prefetch, 10 A5-only IFU keys).
- Decode: `BundleSlot::L1WsWork` decodes each 8 B/16 B instruction (bit 0 of word 0 = 128-bit
  instruction flag), builds a uop, the RSU assigns latency/FU/bank bitmaps, then the 14-condition
  hazard screen (§4.3); PC advances by the instruction size.
- IFU → scheduler start: `task_start_latency = 7`; `vthreadid_dop = 8`, `total_vthread_calc = 4`,
  `hold_range = 8`, `memory_range = 4096`.
- The uop carries `rdSplitCyc_` (MRF read-split serialization) and its issue slot id; a decoded
  instruction waits in a single-entry reservation station (`rs_size=2`, `rs_wr_width=16`) until
  all hazard checks pass.

### 5.2 Pipe-start offsets

- `S2R`/`S2RL`/DVG instructions: pipe starts **+1 cycle** after WSU issue.
- Other EXU instructions: pipe starts **+4 cycles** after WSU issue (preceded by
  `EXU_DE → RD0 → RD1`).

### 5.3 FU inventory (from the SIMT VALU model)

| FU | Instrs | Latency (pipe) | Throughput | Key instructions |
|---|---|---|---|---|
| **ADD_CONV** | 22 | 3–8 | 1–4 | FADD, FSETP, FMNMX, F2F/F2I/I2F/F2FV2, IADD(.X), ISETP, IMNMX, LEA(.HI.X) |
| **MUL** | 19 | 5–8 | 1–4 | FMUL, FFMA, FMULSCVT, IMUL.*, IMAD.* |
| **MOV** | 16 | 3–4 | 1–2 | LOP3/PLOP3, SHF/SHFI, MOV/MOVI, SEL, PRMT, P2R/R2P, CLZ/POPC/BREV |
| **LNEXP** | 8 | 12–20 | 2–8 | MUFU.LN/SQRT/EXP, FEXPDIF, FDIV |
| **LUT** | 2 | — | — | (only unsupported ops — unused) |
| **SLIDE** | 6 | 7–20 | 1–8 | SHFL, VOTE(.BALLOT), REDUX.* |
| **SPR** | 2 | 6–7 | 1–2 | S2R, S2RL |
| **DVG** | 9 | 2–12 | 1–3 | START/END_DVG, BRANCH(_IND), CALL/CALLI/CALL_IND, RET, END |

Cross-reference to the SIMD view: **ADD_CONV/MOV/MUL ↔ SIMD EXU0/EXU1 (EXQ); LNEXP + SLIDE ↔
EXU2/LNQ** — the same physical unit families serve both engines (never simultaneously, §1.2).

**EXU structure** (4 instances, one per scheduler — NOT the SIMD EXQ/EXU set):

```
RdSplit (MRF bank split, 0..k cycles) → RdStage (WB_R0/R1/R2 bypass taps) → AluStage → retire at fullLatency
```

The latency/throughput model lives in a compiled-in table (206 entries, VALU INFO v0.8.6 on A6,
`valu_option=0`; 9→0 marks the A5→A6 table switch): per entry `ValuInfo{latency, fullLatency =
latency+3, per-unit 64-cycle bitmap, aluBypass}` over 21 unit categories; an unknown opcode
raises an exception. **No dual issue** — 1 instruction per cycle per scheduler; the
`WSU_DPM_ISSUE` PMU counter counts issues whose pipe is one of RVECEX/RVECLP/RVECST/RVECLD (the
dual-pipe-mux stream), not dual issue.

### 5.4 Latency conventions (VALU workbook rules)

- `Latency` counts from the **last cycle the last source is read** (EXU convention; DVG
  convention counts from first read → 3 cycles *more*).
- `FULL_LATENCY` = issue → result writable: EXU rows = Lat + 3; `END`/`END_DVG` (and
  START_DVG/RET) additionally +1 (next instruction wakes only after the `DVG_EXE` stage).
- `Throughput` = minimum re-issue interval (cycles per instruction; 1 = fully pipelined).
- Immediate/sreg sources are muxed onto VALU rsrc inputs **inside the lane** — `(imm)` forms
  share the register form's timing exactly.

### 5.5 Key latencies (A6 numbers; A5 deltas in §9)

**Arithmetic / logic (per-lane):**

| Instruction | FULL_LAT / TP | | Instruction | FULL_LAT / TP |
|---|---|---|---|---|
| FADD f16 / f32 | 7 / 1 | | IADD / IADD.X | 6 / 1 |
| FMUL f16 | 8 / 1 | | ISETP / FSETP | 6 / 1 |
| FFMA f16 | 9 / 1 | | LOP3 / PLOP3 | 6 / 1 |
| FMNMX / IMNMX | 6 / 1 | | SHF / SHF_B64 | 6 / 1 |
| IMAD / IMAD.X | 9 / 2 | | LEA(.HI.X) | 7 / 1 |
| IMAD.HI / IMAD.WIDE | 11 / 4 | | F2F / F2I / I2F | 7–11 / 1–4 |
| F2FV2 bf16x2→e2m1x2 (A6 new) | 8 / 2 | | SEL / MOV / PRMT | 6 / 1 |
| MUFU.LN f32 / f16 / f16x2 | 18 / 19 / 23 · TP 4/4/8 | | MUFU.SQRT f32/f16/f16x2 | 17/18/22 · TP 4/4/8 |
| MUFU.EXP f16 / f16x2 / f32 | 15 / 17 / 16 · TP 2/4/4 | | FDIV f32/f16/f16x2 | 17/18/22 · TP 4/4/8 |
| FEXPDIF f16 / f16x2 | 17 / 19 · TP 2/4 | | IDIV, MUFU.RSQRT/REC | **unsupported** |

**Warp-collective (all on SLIDE):**

| Instruction | FULL_LAT / TP | Notes |
|---|---|---|
| `SHFL` | 21 / 8 | 8-cycle crossbar drain (`SLIDE_XBAR_MAIN` occupied 8 cy); dst = rreg + preg |
| `VOTE` / `VOTE.BALLOT` | 10 / 1 | |
| `REDUX.ADD` f32 / f16 / u32 | 21 / 23 / 16 · TP 2 | dual-VALU cascade; **one instruction = whole-warp reduction** |
| `REDUX.MAX/MIN` f16/u32 | 16 / 2 | |

`REDUX` is the SIMT superpower vs SIMD reductions: a 32-lane sum is **one instruction, no
barrier, no cross-warp traffic** (vs SIMD's vcgmax cascade chains).

**Control flow / SPR (DVG unit):**

| Instruction | FULL_LAT / TP | | Instruction | FULL_LAT / TP |
|---|---|---|---|---|
| START_DVG | 3 / 1 | | BRANCH | 5 / 1 |
| END_DVG | 6 / 1 | | BRANCH_IND | 8 / 3 |
| CALL / CALLI | 9 / 2 | | CALL_IND | 12 / 3 |
| RET | 8 / 1 | | END | 9 / 1 |
| S2R | 6 / 1 (A5: 9/2) | | S2RL | 7 / 2 (A5: 10/2) |

### 5.6 Forwarding / bypass

- **WB→GRP_IMUX tap**: only ADD_CONV/MUL/MOV producers forward to ADD_CONV/MUL/MOV consumers.
  LNEXP/LUT/SLIDE producers forward to nobody at this tap (their results appear later).
- **WB→RD0/RD1/RD2 tap**: full matrix — all FUs forward to all FUs.
- With no conflict bubble, a dependent instruction may issue at **N+2** (ref_conflict note).

### 5.7 Per-FU canonical pipelines (ASIC model)

```
ADD_CONV : RD_IN → GRP_IMUX(BPS) → E1 → GRP_OMUX → WB                (INT: no E1)
MUL      : RD_IN → GRP_IMUX(BPS) → MUL_E1 → E2 → GRP_OMUX → WB
MULA(FFMA/IMAD): RD_IN → MUL GRP_IMUX → MUL_E1 → ADD_CONV GRP_IMUX → ADD_CONV_E1 → GRP_OMUX → WB
MOV      : RD_IN → MOV(BPS) → MOV_GRP_OMUX → WB
LNEXP div: RD_IN → SRC_COLLECT → MUL0_E0/E1 → MUL_MID → MUL1_E0/E1 → POST → SHIFT_RND → DST_COLLECT×4 → GRP_OMUX → WB
LNEXP exp(HP, A6): RD_IN → SRC_COLLECT → HP_MUL{0,1,2}_PRE{0,1} → HP_POST → DST_COLLECT×2 → …
SLIDE shfl: RD_IN → GRP_IMUX → SFU_IMUX → IMUX → XBAR_MAIN(2c) → SQZ_XBAR_OUT×8 → OMUX → SFU_OMUX → [DUAL_DST1] → GRP_OMUX×2 → WB
REDUX   : ADD_CONV group collects → SLIDE_REDUX_CLT → SLIDE int/fp add ST1/ST2 cascade → OMUX
DVG     : DVG_EXE ↔ DVG_RAM_RD/WR (divergence-stack RAM), DVG_ACTIVE_SEL, DVG_LDU/LANE (in-lane delivery)
SPR(S2R): DVG_EXU_DE → SPR_VTD_CLT → DVG_LDU → DVG_LDU_1 → DVG_LANE → DVG_LANE_1 (borrows LDU write port)
```

---

## 6. Divergence, Predication, Control Flow

### 6.1 Predication

- **Every** SIMT instruction is predicated (`PG=1` across the whole VALU table) via a predicate
  register + `PEX` modifier — inactive lanes are masked off without a branch.
- Predicate ops: `FSETP/ISETP` (compare → pred), `PLOP3` (3-input pred logic), `P2R/R2P`
  (pack/unpack pred ↔ rreg with byte-select), `SEL` (predicated select), carry in/out via `IADD.X`,
  `LEA`.
- The per-thread activity bits form the warp **EXEC MASK**.

### 6.2 The divergence stack (DVG)

SIMT divergence is **explicit** — the compiler emits region markers, the DVG unit (4 instances,
one per scheduler) maintains a stack per warp. Stack entries are `{pc, execMask, type}`:

| Event | Stack action | Effect |
|---|---|---|
| `START_DVG` | push PLACE HOLDER {EXEC MASK} | begin a potentially-divergent region |
| divergent `BRANCH` (partial) | push DVG entry {fall-through pc+8, `~activeMask & execMask`} | execute taken path first |
| `END_DVG` | pop | if DVG entry → run the non-taken path; if PLACE HOLDER → **reconverge at END_DVG+8** |
| uniform branch | **no entry** | no divergence cost |
| `BRANCH_IND`/`CALL_IND` | (must be warp-uniform) | hardware requires uniform target; CALL_IND forces the first-active-thread's target if divergent (do not rely on it) |
| `CALL`/`CALLI` | push + write return address to `R1,R0` (hardwired) | `RET` jumps to `(R1:R0) & ~7` |

Hardware: 16 SRAM stack entries per warp (`stack_entry_num=16`), spill region
`stack_base = 0xA0000 + warpId·4096`, 6 spill records × 128 B, 1 outstanding; stack-full sleeps
the warp. If a warp's whole EXEC MASK goes inactive it ends early. The compiler's divergence
intrinsics (`llvm.hivm.simt.if/else/loop/end.cf`) insert the markers; reconvergence is at
END_DVG+8 (**immediate-post-dominator style, software-guided**), not at the closing brace of a
high-level `if`.

### 6.3 Cost model

Divergence costs are the DVG latencies (§5.5): START_DVG 3, END_DVG 6, BRANCH 5 per taken path —
plus the lost efficiency of masked lanes. Keep branches warp-uniform where possible: a uniform
branch pushes nothing and costs its 5-cycle latency only.

---

## 7. Synchronization and Atomics

### 7.1 Barriers

| Mechanism | Semantics | Cost |
|---|---|---|
| `BAR.THREAD_BLOCK` (→ `__sync_workitems()` / `__syncthreads`) | one implicit **whole-VF** barrier, warp-granular: every non-exited warp must arrive; also an execution fence; excludes exited warps; no barrier IDs | ~200 cycles + jitter (CA-measured A5) |
| `MEMBAR` (→ `__threadfence`/`__fence_workitems`) | per-thread memory ordering fence | stalls the issuing warp (`membar_not_sleep` gate) |
| `__threadfence_block` / `__fenceblock_workitems` | block-scoped fence | |

A measured barrier-free alternative: single-warp reductions via `REDUX.*` (§5.5) — at 1 warp per
position, a whole dot product completes with **zero** barriers where the naive mapping needs one
`__sync_workitems` per output.

### 7.2 Atomics and reductions

- ISA: `ATOM` (cas/exch/add/min/max, integer, returns old value, `.G` global / `.S` shared) and
  `RED` (add/min/max, int + f16/bf16/f32) — warp/block-scope RED ops exist in the backend IR.
- CCE surface: `atomicCAS/Exch/Add/Sub/Min/Max/And/Or/Xor/Inc/Dec` on u32/s32/u64/s64/f32, in
  `__gm__` and `__ubuf__` variants. Hardware covers ATOM+RED for the core ops; **And/Or/Xor/Inc/Dec
  are compiler CAS loops** (soft).
- LSU atomic hardware: `atom_unit_fifo = 64`, request merging (`atomic_option = 0` reqMerge),
  A6 sets per-thread op order high→low (`atomg/atoms_op_thread_option = 0`).

### 7.3 Cross-core (intra-block) sync

A5: FFTS-based (`FFTS_THREAD_DIM/ID`). A6: `set_intra_block`/`wait_intra_block` backed by the
`[HSCB]` hardware sync-control buffer (cross-core read 20 / write 15 cycles, buffer latency 10) —
same mechanism the SIMD side uses (`wait_intra_block_en=1`).

---

## 8. Memory System Overview

Deep-dive in [simt-dcache.md](simt-dcache.md). Summary:

### 8.1 Address-space decode (49-bit SYS_VA_BASE relative)

| Region | Offset window | Backing | Caching |
|---|---|---|---|
| **Shared** | `+0x80000 .. +0x100000` | the UB (physically) | **non-cacheable**; size = min(UB, SC-set `KIS_SIMT_UB_SIZE`) unless expert mode |
| **Stack** | `+0x100000 .. +0x1000000` | global memory | cacheable: `LDK` read-allocate / `STK` write-back; per-warp lane-interleaved; per-thread stack = WarpStackSize/32 = 128 B |
| **Global** | everything else | DDR via D-cache | `LDG .ca` read-allocate; `STG .ca` write-through; rich L2 hints (victim/persistent/reduce) |

### 8.2 Quick numbers (A5 CA-measured; D-cache geometry same in A6)

| Metric | Value |
|---|---|
| D-cache | 128 KB, 1024 lines × 128 B, 4-way, 4 banks, LRU — **data array is a UB carve-out** |
| D-cache HIT | **~19 cycles** measured (A5) / ~23 derived (A6 adds a pipeline cycle) |
| Cold MISS (GM round trip) | **~360–550 cycles** (DDR 330–510 dominates) |
| FAKE_HIT (piggyback on in-flight MISS) | ~100–550 cycles |
| MSHR (MROB miss fifo) | **384 entries** (A6) / 256 (A5); misses rarely the limiter: 1–5% of stalls measured |
| GM return-path ceiling | **~25 B/cycle** aggregate (measured 24.82) |
| UB SIMT read / write latency | 7 / 3 cycles (`SIMT_R`, `SIMT_W` — both archs) |
| SIMT LSU queues | AGU queue 10, UWDB 12 × 128 B, 2 write ports |

---

## 9. A5 vs A6: The Complete SIMT Delta

### 9.1 Structural (unit inventory)

**A6 adds** (new units/files): dedicated instruction buffer (`pem_simt_ib`), instruction parser
(`pem_simt_parser`), warp-scheduling unit (`pem_simt_wsu_irs`), and the whole D-cache unit set
integrated into `simt/` (`pem_simt_dc_*`: coalescer, tag RAM, line state, miss FIFO (+UB
variant), reclaim, BIU handle) — in A5 the D-cache lives in a separate `simt_dc/` directory.
**A5-only** (dropped/merged): separate PC-generate unit (`pem_simt_pcg`), the UB/GSU interface
file (`pem_simt_ub_gsu`).

The SIMT instruction table grew **4.7×** A5→A6 (model header size 34 KB → 161 KB) — A6 SIMT is a
major expansion, not a port.

### 9.2 Config deltas (the important keys)

| Area | A5 | A6 | Impact |
|---|---|---|---|
| SIMT cores | 2 | **1** | 4096 → 2048 threads per AI Core |
| BIU `simt_dcache_port_num` | 2 | **1** | halved D-cache→BIU ports (icache/dcache/mte 3→2 too) |
| UB total | 256 KB / 16 banks (8 B subbank) | **384 KB / 32 banks (16 B subbank)** | SIMT_R/W latency unchanged (7/3) |
| D-cache `miss_fifo_len` | 256 | **384** | +50% outstanding misses |
| D-cache reclaim | frc_thr 40/80, drcu_stall 25, max_ref 31 | **10/20, 8, 7** | far tighter thresholds: A6 tolerates a nearly-full cache (A5 cleans earlier, keeps more headroom); refCnt saturates 4× sooner |
| BHU postbuf / biu_rw_otsd | 128 / 128 | **256 / 256** | deeper BIU handling |
| `[SIMT.L0]` | — | **new**: 8 × 64 B = 512 B L0 pre-filter + 4-entry MISQ | replaces A5's 16×8 ibuf FIFO + prefetch (10 A5-only IFU keys) |
| ISA | v11.7.6 (valu_option 9) | **v11.9.7** (valu_option 0, VALU INFO v0.8.6) | |
| `retire_delay` | 5 | 6 | |
| `max_s_reg_num` | 64 | **60** | −4 scalar regs |
| `VF_reset_MRF_option` | — | 1 | MRF reset on VF entry |
| Scheduler | l2_copy_scb 6 | **4**; + reservation station (rs 2×16 B); `redux_stall_switch` | |
| Split behavior | `mrob_thread_inner_split=1` (+16-entry rwdb pools) | **`inter_thread_split=true` + `uop_split_order_reverse=true`** | A6 splits memory requests across threads, not within |
| Exceptions | — | `excp_IllData_Enable=1` | illegal-data detection |
| Intra-block sync | FFTS | **`[HSCB]`** + `wait_intra_block_en=1` | replaces cross-core FFTS |

MRF banks, ports, capacities, D-cache geometry (128 B/4-way/64-set/4-bank/128 KB), LSU queue
depths, warp/slot counts — **all identical**.

### 9.3 Instruction/latency changes (VALU-table diff)

| Change | A5 → A6 |
|---|---|
| New | **F2FV2** (bf16x2→e2m1x2, MX-FP8 convert, 8/2); **FEXPDIF f16** (17/2), **f16x2** (19/4) |
| Dropped | none |
| `MUFU.EXP` f16 | 17→15 (TP 4→2); f16x2 21→17 (TP 8→4) — new 7-stage HP polynomial |
| `IADD`/`IADD.X` | 7→6, TP 2→1 (fully pipelined; `_INT_0`→`_INT_0_FULL`) |
| `LEA` family | 8→7, TP 2→1 |
| `CLZ`/`POPC`/`BREV` | LUT→MOV (5→6; LUT freed) |
| `SHF` family | MUL_VSHF→MOV (frees MUL slots) |
| `SHFL` | 20→21 (explicit 8-cycle crossbar drain; TP 8 unchanged) |
| `REDUX.*` | single→**dual-VALU cascade** (`_DUAL_VC` + `SLIDE_REDUX_CLT`); latencies unchanged |
| `S2R`/`S2RL` | 9→6 (TP 2→1) / 10→7 — in-lane SPR read path shortened |
| New micro-units | `DUAL_DST1` (2nd dst port), `LNEXP_HP_MUL0-2_PRE0/1`+`POST`, `LNEXP_F16_SUB`, `SLIDE_REDUX_CLT` |

### 9.4 Verdict

Register file and D-cache *capacity geometry* are unchanged; the A5→A6 SIMT story is:
**halved core count and BIU ports, doubled UB, deeper/tighter memory buffers, a new L0 fetch
pre-filter, faster integer/EXP/SPR paths, MX-FP8 conversion, and ISA v11.9.7.**

---

## 10. Log-Based Verification

### 10.1 SIMT dump inventory (per core, per vector core)

`rvec.simt.*.dump`: `ts{0-3}_log` (schedulers), `exu{0-3}` (EXUs), `dvg{0-3}`, `reg{0-3}.{log,
rd_log,wr_log}` (MRF partitions), `mrf.log`, `spr.log`, `dc`, `lsu`, `ifu_log`, `gsu`, `ubitf`.

Header fields: `core, subcore, start, tick, kernelId, blkID, blkDim, rtsqId, streamId, taskId,
subtaskId, threadId` — block/task/stream IDs are first-class in SIMT.

### 10.2 Extraction formulas (CA-analysis practice)

| Metric | Formula |
|---|---|
| Kernel ticks | `core0_summary_log` → `busy_ticks` |
| Instructions issued | `grep -c ') issue'` summed over `ts{0-3}_log.dump` |
| LDG count | `grep -c 'SIMT_LDG.*issue'` over ts dumps |
| Active cycles | last − first CheckBitMask timestamp in `ts0_log.dump` |
| D-cache events | `grep -c "tagRst:MISS\|FAKE_HIT\|HIT"` in `dc.dump` |
| Stall mix | parse the 14-bit CheckBitMask per cycle, count per category, sum 4 schedulers |
| GM bandwidth | LDGs × 128 B / mean cycles (ceiling ≈ 25 B/cy) |
| Aggregate IPC | issues / cycles (peak 4.0 = 4 schedulers) |

### 10.3 PMU counters

`rvec_veccore0_simt_busy_cycle` (engine busy — mind §4.8), `MRF_READ_BANK0/1` (per scheduler),
WSU issue/warp/PC counters, `WSU_DPM_ISSUE` (counts when the issuing pipe is one of
RVECEX/RVECLP/RVECST/RVECLD).

### 10.4 Instruction names in mixes

`SIMT_LDG/STG` (global), `SIMT_LDK/STK` (stack = spill traffic), `SIMT_IMAD`, `SIMT_IADD(_I)`,
`SIMT_PLOP3`, `SIMT_LN` (exp/ln), `SIMT_NOP`, `SIMT_JOIN` — from `exu{0-3}.dump`
(unique `(SIMT_*, ID)` pairs) and `lsu.dump` (`ISSUE_INSTR`).
