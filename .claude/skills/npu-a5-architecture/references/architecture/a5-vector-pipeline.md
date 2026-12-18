# A5 Vector Unit Pipeline Model

Detailed micro-architecture model for the A5 (Ascend910_9599) vector pipeline.
Covers IFU → IDU → OOO → ISU → EXU/LSU/GSU pipeline stages, instruction throughput/latency,
the Unified Buffer (UB) memory model, and the separate SFU unit.

**Related documents:**
- [A5 Core Architecture](a5-core.md) — Full AI Core (AIC/AIV), memory hierarchy, MTE bandwidths
- [Performance Prediction](../performance/prediction.md) — Roofline model, cycle estimation, bottleneck analysis
- [Validated Results](../performance/validated-results.md) — Profiling data across 14+ kernels
- [Companion tool](../performance/predictor.py) — Python predictor for automated cycle estimation

---

## 1. Pipeline Stages

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                        VECTOR FUNCTION (VF)                                        │
│  VF entry overhead: ~30-50 cycles (parameter buffer copy + VF start)               │
│  VF exit overhead:  ~30-50 cycles                                                   │
├──────────┬───────────┬──────────┬────────────┬─────────────────────────────────────┤
│   IFU    │    IDU    │   OOO   │    ISU     │   EXU0 / EXU1 / LSU / GSU          │
│ Fetch &  │ Dispatch  │ Register│  Issue to  │   Execute & Writeback               │
│ Decode   │ to queues │ Rename  │  units     │   + SFU (separate unit, parallel)   │
└──────────┴───────────┴──────────┴────────────┴─────────────────────────────────────┘
```

### 1.1 IFU (Instruction Fetch Unit)

The IFU is responsible for fetching instructions from ICache, decoding them, managing hardware loops, and feeding them to the IDU. It is the first stage of the pipeline.

**Responsibilities:**
- Instruction prefetch from ICache
- Address generation for branch targets
- Hardware loop decoding (`RV_VLOOPv2` — loop control)
- Branch instruction jump and execution
- **Hard-unroll** of innermost loop body instructions in a hardware loop

| Parameter | Value | Source |
|-----------|-------|--------|
| Instruction buffer size | 32 entries | `instr_buffer_size = 32` |
| Max instructions to IDU/cycle | 6 | `max_instr_to_idu = 6` |
| Max hardware loop layers | 4 | `max_loop_layer = 4` (in SIMD.IFU) |
| ICache size (vec) | 16 KB | `aiv_ic_size = 16384` |
| ICache line size | 128 B | `ic_line_size = 128` |
| ICache ways | 4 | `aiv_asso_num = 4` |
| ICache outstanding | 16 | `ic_max_otsd_num = 16` |
| ICache fetch size | 8 instructions | `icache_fetch_size = 8` |
| Scalar reg copy latency (TDE) | 11 cycles | `tde_sreg_latency = 11` |
| VF queue depth | 32 | `vf_queue_depth = 32` |
| Peek queue depth | 10 | `peek_queue_depth = 10` |
| Prefetch trigger | 64 | `prefetch_trigger_times = 64` |
| VF early fetch | true | `vf_early_fetch = true` |

**VF startup cost:** With `num_sreg_to_copy = 32` and `para_write_size = 32`, copying parameters takes ~11 cycles (TDE latency). Combined with VF setup/teardown, expect **~30-50 cycle overhead per VF invocation**.

**Hardware loops (`RV_VLOOPv2`):** The IFU hard-unrolls the innermost loop body. Each `RV_VLOOPv2` specifies `instr_num` (instructions in the loop body) and iteration count. The IFU replays these instructions without re-fetching from ICache. Up to 4 nesting levels are supported.

**Loop fusion:** The compiler can fuse multiple loops and VFs together. Check fusion status via `simd rvec ifu` log. Look for `RV_VLOOPv2` entries with `layer` field — `layer: 0001` means innermost loop.

### 1.2 IDU (Instruction Dispatch Unit) and ASU (Auxiliary Scalar Unit)

The IDU receives decoded instructions from the IFU and dispatches them into either the **OOO engine** (for vector instructions) or the **auxiliary scalar unit (ASU)** — a small scalar processing unit embedded inside the vector unit for address calculations, loop control, and flag operations.

**The ASU is NOT the main scalar unit (SU).** The SU sits outside the vector unit and orchestrates MTE transfers, VF launches, and synchronization. The ASU is a lightweight scalar engine *inside* the RVEC pipeline that handles scalar operations within VF bodies — things like loop index updates (`RV_SADD`, `RV_SADDI`), address register copies (`RV_SMOV`, `RV_SMOVI`, `RV_SMOVK`), no-ops (`RV_SNOP`), memory barriers (`RV_SMEM_BAR`), and VF completion signals (`RV_SEND`).

| Parameter | Value | Source |
|-----------|-------|--------|
| IB buffer depth | 12 (including 6-entry dispatch window) | `idu_ib_buf_depth = 12` |
| Max total dispatch/cycle | 6 | `max_total_disp_num = 6` |
| Max ASU dispatch/cycle | 1 | `max_asu_disp_num = 1` |
| Max LDQ dispatch/cycle | 5 | `max_ldq_disp_num = 5` |
| Max EXQ dispatch/cycle | 2 (dual-issue) | `max_exq_disp_num = 2` |
| Max SHQ dispatch/cycle | 5 | `max_shq_disp_num = 5` |
| IDU→ISU delay | 1 cycle | `delay_isu2idu = 1` |
| OOO→IDU delay | 1 cycle | `delay_ooo2idu = 1` |

**Key insight:** Up to 6 instructions can be dispatched per cycle total, but at most 2 can go to the EXQ (execution queues). This means **dual-issue of vector compute instructions** is the maximum compute throughput per cycle.

**ASU characteristics (validated from profiling):**

| Parameter | Value | Source |
|-----------|-------|--------|
| ASU dispatch/cycle | 1 | `max_asu_disp_num = 1` |
| IDU→ASU outstanding | 1 | `idu_to_asu_ostd = 1` |
| ASU instruction latency | 1 cycle (all observed) | ASU dump: `latency:1` for SMOV, SMOVI, SNOP, SADD, SEND |
| ASU scalar registers | Sd[64]-Sd[69+] | Separate from main SU registers (X0-X31) |

**ASU log** (`core0.veccore0.rvec.ASU.dump`, requires `file_print_level ≤ 1`): Shows each ASU instruction's recv→retire timing and scalar register commit tracking. PERF lines have format:
```
[PERF] [cycle] ASU instr_name <name> instr_id <id> PC <pc> recv <recv_cycle>
```

**ASU in loop body:** In TADD's inner loop, the ASU executes `RV_SMOV` (copy loop address) and `RV_SNOP` (no-op, 1 cycle padding) per iteration, running in parallel with VEC instructions. In TMOV_ZZ, the ASU executes `RV_SADD`/`RV_SMOV` between outer loop iterations to update base addresses. Since `idu_to_asu_ostd = 1` and latency is always 1 cycle, the ASU is almost never the bottleneck — but it does consume 1 IDU dispatch slot per scalar instruction.

### 1.3 OOO (Out-of-Order Engine)

The OOO handles **register renaming** for VEC instructions — mapping architectural VREGs to a larger pool of physical VREGs to eliminate false dependencies (WAR, WAW hazards). After renaming, instructions are dispatched into the appropriate ISU queue.

| Parameter | Value | Source |
|-----------|-------|--------|
| Physical VREG count | 68 | `phy_vreg_num = 68` |
| Physical PREG count | 32 | `phy_preg_num = 32` |
| VREG length | 256 bytes | `vreg_length = 256` |
| IDU→OOO outstanding | 5 | `idu_to_ooo_ostd = 5` |
| OOO→LDQ outstanding | 5 | `ooo_to_ldq_ostd = 5` |
| OOO→EXQ outstanding | 2 | `ooo_to_exq_ostd = 2` |
| OOO→SHQ outstanding | 5 | `ooo_to_shq_ostd = 5` |

**VREG = 256 bytes.** For fp32, one VREG holds 64 elements. For fp16, 128 elements. For int8, 256 elements.

The OOO has 68 physical VREGs for 32 architectural VREGs (plus 4 hidden rename slots), giving enough rename capacity to keep multiple iterations of a hardware loop in flight simultaneously.

**Physical register availability tracking (from `core0.veccore0.rvec.OOO.dump`, debug level):**

The OOO dump shows per-instruction and per-cycle register availability, which is critical for diagnosing register pressure:
```
[debug] 2661 reset ooo.vrat size:0, preat size:0, vfreelist size:68, pfreelist size:32,
[debug] 2661Physical Regs. instr:0x13b3b714 preg avail=32, vreg_avail=68
[debug] 2661Physical Regs. instr:0x13b3b718 preg avail=32, vreg_avail=67
[debug] 2661Physical Regs. instr:0x13b3b720 preg avail=31, vreg_avail=66
[debug] 2661 after send instrs to isu, preg avail=31, vreg_avail=65
[info]  2674 send_stat_to_idu, ooo_stat=(preg freed num:0, vreg freed num:2) preg avail num:29 vreg avail num:61
```

Key fields:
- `vreg_avail`: number of free physical VREGs (starts at 68, decreases as instructions allocate)
- `preg_avail`: number of free physical PREGs (starts at 32)
- `vfreelist size`: same as vreg_avail at reset
- `send_stat_to_idu`: periodic report to IDU of freed registers (IDU uses this to throttle dispatch)
- `[REMAP DST]`: shows exact logical→physical mapping: `instr.name=RV_VADD (logical: 0, physical: 2), # of rest=65`

When `vreg_avail` drops to 0, the pipeline stalls with `c_cycle_phy_vreg_stall` (visible in PMU counters). For complex kernels like TMOV_ZZ with 16+ live VREGs, this can become a significant bottleneck.

### 1.4 ISU (Instruction Issue Unit)

The ISU is the critical scheduling stage. It holds instructions in queues and issues them to execution resources when operands are ready and the target unit is available.

**Queue structure:**

| Queue | Depth | Purpose | Target Unit | Max issue width |
|-------|-------|---------|-------------|-----------------|
| **SHQ** | 58 | **ALL instructions land here first** (shared queue). Compute instructions wait for source operands, then move to EXQ0/EXQ1. Stores/gathers/scatters issue directly from SHQ to LSU/GSU. | SHQ→EXQ0/EXQ1, LSU (STU), GSU | varies |
| **EXQ0** | 13 | Vector compute (issued from SHQ) | EXU0 | 1/cycle |
| **EXQ1** | 13 | Vector compute (issued from SHQ) | EXU1 | 1/cycle |
| **LDQ** | 24 | Loads (separate path, not through SHQ) | LSU (LDU) | 2/cycle |

*The SHQ is the central staging area. Compute instructions enter SHQ with their EXQ tag already assigned (see allocation rules below), wait for source operands to become ready, then move to the assigned EXQ. Stores, gathers, and scatters (`stq_depth = 0`, `ga_enter_shq = true`) also use SHQ but issue directly to LSU/GSU without going through an EXQ.*

**Issue widths and constraints:**

| Parameter | Value | Notes |
|-----------|-------|-------|
| Max LD issue width | 2 | `max_ld_iss_width = 2` — 2 loads/cycle from LDQ |
| Max GA issue width | 1 | `max_ga_iss_width = 1` — 1 gather/cycle |
| Max ST issue width | 1 | `max_st_iss_width = 1` — 1 store/cycle |
| EXQ0 issue width | 1 | `exq0_iss_width = 1` — 1 compute instr/cycle from EXQ0 |
| EXQ1 issue width | 1 | `exq1_iss_width = 1` — 1 compute instr/cycle from EXQ1 |
| SHQ→EXQ0 issue width | 1 | `shq2exq0_iss_width = 1` |
| SHQ→EXQ1 issue width | 1 | `shq2exq1_iss_width = 1` |
| Decode + congruence | 2 cycles | `exq_decode_and_congruence = 2` |

### EXQ Allocation: Per-FU Round-Robin

Every vector-compute instruction is **statically tagged** with a destination queue — `EXU0` or `EXU1` — at the `ISU_RECV` stage. This tag is visible in the logs:

```
[info] [2631] [SHQ] [ISU_RECV] instr_name RV_VABS_FP instr_id 178 ... pipe RVECEX EXU1 ...
[info] [2631] [SHQ] [ISU_RECV] instr_name RV_VABS_FP instr_id 179 ... pipe RVECEX EXU0 ...
[info] [2632] [SHQ] [ISU_RECV] instr_name RV_VABS_FP instr_id 182 ... pipe RVECEX EXU1 ...
[info] [2632] [SHQ] [ISU_RECV] instr_name RV_VABS_FP instr_id 184 ... pipe RVECEX EXU0 ...
```

The tag (`EXU0` / `EXU1` on the `ISU_RECV` line in `core0.veccore0.rvec.ISU.dump`) is the **flag** showing which EXQ the instruction was allocated to. Once tagged, the instruction stays on that queue — the ISU never re-steers it.

**Three config knobs drive the allocation:**

| Knob (from `1982_cloud_config.toml`) | Value on A5 | Meaning |
|--------------------------------------|-------------|---------|
| `issue_option` | `3` | Allocation strategy: *group by functional unit, alternate EXQ0/EXQ1 within each group* (other options: `0` = exq0 only, `1` = global round-robin, `2` = random, `4` = by SHQ entry idx) |
| `exq_fu_alloc_option` | `[2, 2, 2, 2, 2, 0, 0]` | Per-FU legality: `0` = EXQ0 only, `1` = EXQ1 only, `2` = either. Order = `[ADD_CONV, MUL, MOV, LUT, LNEXP, SLIDE, SFU]` |
| `exq_fu_alloc_init_status` | `[1, 1, 1, 1, 1, 1, 1]` | Initial toggle bit per FU group: `>0` ⇒ **EXQ1 first**, `0` ⇒ EXQ0 first |

| Functional Unit | Alloc Option | Meaning |
|-----------------|-------------|---------|
| ADD_CONV | 2 | Round-robin EXQ0 ⇄ EXQ1 |
| MUL | 2 | Round-robin EXQ0 ⇄ EXQ1 |
| MOV | 2 | Round-robin EXQ0 ⇄ EXQ1 |
| LUT | 2 | Round-robin EXQ0 ⇄ EXQ1 |
| LNEXP | 2 | Round-robin EXQ0 ⇄ EXQ1 |
| **SLIDE** | **0** | **EXQ0 only — no round-robin** |
| SFU | 0 | Front-end dispatch slot only (SFU executes on its own unit, not EXU) |

### How the Round-Robin Works

1. **One toggle bit per FU group.** The hardware keeps **seven independent toggle bits** (one for each FU class above). They do **not** interact — a MUL toggle is independent of an ADD toggle.
2. **Alternate on each new instruction of that group.** When a new ADD-family instruction is decoded, the current ADD toggle picks the EXQ, then flips. Next ADD gets the opposite EXQ, etc.
3. **Initial state = EXQ1 first.** Because `exq_fu_alloc_init_status = [1,1,…]`, every group starts on EXQ1. The *very first* ADD after boot goes to EXQ1, the second to EXQ0, the third to EXQ1, and so on.
4. **SLIDE and SFU never toggle.** Alloc option `0` pins them to EXQ0 (SLIDE) or the SFU unit (SFU); the init-status bit is ignored for these classes.
5. **State is preserved across instructions.** The toggle is global to the FU group — it is *not* reset per VF. Thus a VCVT (ADD group), a VSUB (ADD group), and a VABS_FP (ADD group) all share one toggle and alternate among themselves.

**Worked example from TQUANT (`div_tquant_mxfp8_64x128/core0.veccore0.rvec.ISU.dump`):**

| id | Instr | Group | Allocated EXQ | Toggle state before | Toggle state after |
|----|-------|-------|---------------|--------------------:|------------------:|
| 178 | VABS_FP | ADD | **EXU1** | 1 (init) | 0 |
| 179 | VABS_FP | ADD | **EXU0** | 0 | 1 |
| 182 | VABS_FP | ADD | **EXU1** | 1 | 0 |
| 184 | VABS_FP | ADD | **EXU0** | 0 | 1 |
| 187 | VMAX | ADD | **EXU1** | 1 | 0 |
| 189 | VMAX | ADD | **EXU0** | 0 | 1 |
| 191 | VDINTLV | SLIDE | **EXU0** (pinned) | — | — |
| 193 | VMAX | ADD | **EXU1** | 1 | 0 |
| 195 | VCGMAX | SLIDE | **EXU0** (pinned) | — | — |

Note how VDINTLV and VCGMAX do **not** perturb the ADD toggle — the next VMAX (193) continues the ADD rotation from where VMAX (189) left it.

### Why EXQ0 Still Sees More Load (the "EXQ1 bias" mentioned by users is only initial)

Although the toggle favors EXQ1 *at boot*, SLIDE/reduction-heavy kernels load EXQ0 more because SLIDE is pinned to EXQ0. Measured on the same TQUANT run:

| Metric | EXQ0 | EXQ1 |
|--------|:----:|:----:|
| Total `ISU_ISSUE` count | **850** | 584 |
| Peak queue occupancy (from `rvec.simd.idu.TRACE.dump`) | 8 | 4 |
| Most-common occupancy (`USED` line) | `exq0=7, exq1=2` | |

So the real picture on A5 is:
- **Short single-FU bursts (≤2 instructions):** EXQ1 wins (init-status bias) ⇒ *slight* EXQ1 preference.
- **Long sustained bursts:** Perfect 50/50 split across EXQ0/EXQ1 per FU group.
- **Any kernel that uses SLIDE/reduce ops:** EXQ0 builds up a queue tail because those instructions cannot be moved. This can produce the `EXQ0_ALMOST_FULL` / `SHQ_TO_EXQ0_ISSUE_LIMIT` stall reasons (codes r=12, r=14 in `rvec.simd.isu.PERF.dump`), while EXQ1 sits idle.

**Diagnosis recipe (using the flag):**
```bash
# 1. Count per-EXQ issues (is the split ~50/50 or skewed?)
grep -c 'EXQ0.*ISU_ISSUE' core0.veccore0.rvec.ISU.dump
grep -c 'EXQ1.*ISU_ISSUE' core0.veccore0.rvec.ISU.dump

# 2. Show the alloc sequence for a single FU group
grep -E '\[SHQ\] \[ISU_RECV\].*RV_VADD_FP' core0.veccore0.rvec.ISU.dump \
  | sed -E 's/.*instr_name (\S+) instr_id (\S+).* (EXU[01]).*/\1 id=\2 -> \3/'

# 3. Look for queue-full stalls that indicate imbalance
grep -E 'EXQ0_ALMOST_FULL|SHQ_TO_EXQ0_ISSUE_LIMIT' core0.veccore0.rvec.simd.isu.STALL.dump
```

**Critical:** SLIDE instructions (vcadd, vcmax, vpack, intlv/dintlv, reduce ops) can only issue on EXQ0. This means they **cannot dual-issue** with each other. However, while a SLIDE runs on EXQ0, an ADD/MUL/LNEXP instruction can still run on EXQ1 in the same cycle.

**SFU dispatch:** SFU instructions (VNCHWCONV, VBS32, VMS4) flow through the same front-end pipeline (IFU→IDU→OOO→ISU) and consume a dispatch slot, but execute on the **completely separate SFU unit** — not on EXU. SFU execution does not affect EXU throughput or latency; only the dispatch slot is shared. See [§3. SFU](#3-sfu-special-function-unit--separate-from-exu) for details.

**Operand forwarding (bypass network):**

| Forwarding Path | Min Interval | Delta | Effective |
|-----------------|-------------|-------|-----------|
| Back-to-back (B2B) | 1 cycle | 2 | Producer result available 2 cycles early |
| Writeback-to-bypass | 2 cycles | 1 | Result available 1 cycle early |
| Register RW bypass | 3 cycles | 0 | Direct register file access |
| Cross-EXQ bypass | Enabled | — | `no_cross_exq_bypass = false` |

This means a consumer instruction can read a producer's result **before** the producer fully retires, reducing effective RAW hazard stalls.

---

## 2. Execution Units (EXU0 and EXU1)

Each EXU is a **cluster of independent sub-unit pipelines** that execute in parallel.
An instruction occupies its sub-unit for `throughput` cycles, blocking other instructions
of the **same sub-unit on the same EXU**, but instructions on **different sub-units**
run simultaneously — like separate assembly lines in the same factory.

### 2.0 The Instruction Lifecycle (OOO → SHQ → EXQ → EXU → retire)

Every vector-compute instruction passes through these stages:

```
OOO (rename) → SHQ (wait for sources) → EXQ0 or EXQ1 (wait for sub-unit) → EXU (execute) → retire
```

1. **OOO (Out-of-Order rename):** Virtual registers are mapped to physical registers.
   The instruction is placed into the SHQ with its EXQ tag already assigned.
2. **SHQ (Shared Queue, depth 58):** The instruction **waits here for all source operands
   to become ready**. This is typically the dominant wait. For example, a `vadd` consuming
   a `vexpdif` result may sit in SHQ for 50+ cycles until the vexpdif retires.
3. **EXQ (Execution Queue, depth 13 per EXU):** After sources are ready, the instruction
   moves to its assigned EXQ0 or EXQ1. Here it may wait a few more cycles for:
   - `SRC_NOT_READY_VREG` — bypass result not yet visible (1–2 cycles)
   - `VALU_THRPUT_CFLT` — same sub-unit on this EXU is still busy (throughput conflict)
   - `VALU_RESC_CFLT` — sub-unit resource conflict
   - `DST_PORT_LIMIT` — writeback port contention with another retiring instruction
4. **EXU (execution):** The instruction enters the sub-unit pipeline. Execution time is
   fixed by the sub-unit design (= the "latency" in the table below) and is **independent
   of how long the instruction waited in queues**.
5. **Retire:** Result is written to the physical register file and becomes available
   to dependent instructions via the bypass network.

**Log files showing each stage:**

| Stage | Log file | Key line pattern |
|-------|----------|-----------------|
| OOO rename | `rvec.OOO.dump` | `RENAME` lines with virtual → physical reg mapping |
| SHQ arrival | `rvec.ISU.dump` | `[SHQ] [ISU_RECV] ... EXU0/EXU1` tag |
| SHQ → EXQ issue | `rvec.ISU.dump` | `[SHQ] [ISU_ISSUE] ... src_rdy <tick>` |
| EXQ stalls | `rvec.ISU.dump` | `[EXQ0/1] [ISU_WAKEUP_BLOCK] REASON:...` |
| EXQ issue | `rvec.ISU.dump` | `[EXQ0/1] [ISU_ISSUE]` |
| EXU exec | `rvec.EXU.dump` | `[PERF] [<start_tick>] EXU ... retire <end_tick>` |
| Retire | `rvec.ISU.dump` | `[EXQ0/1] [ISU_RETIRE]` |

### 2.0a PMU counters: `busy` vs `fly` vs `exq_busy`

There are three commonly confused "busy" counters per EXU:

| Counter | What it measures | Meaning |
|---------|-----------------|---------|
| `c_stat_exq0_busy` | Cycles where EXQ0 has **at least one instruction sitting in it** | Queue occupancy — includes wait time. Does NOT mean execution. |
| `c_busy_exu0_fu_X` | Cycles where sub-unit X's pipeline is **actively processing** on EXU0 | **Throughput cost** — how long the pipeline slot is blocked. |
| `c_fly_exu0_fu_X` | Sum of (retire − start) for every instruction of sub-unit X on EXU0 | **Latency cost** — total time results are in-flight (not yet available). |

**Key relationships:**
- `busy ≤ fly` always (throughput ≤ latency)
- `sum(all busy) >> exq_busy` because sub-units overlap within one EXU
- `fly / count = average per-instruction latency`
- `busy / count = average per-instruction throughput`

**Example from the softmax benchmark (64×128):**
- `c_stat_exq0_busy = 257` but `sum(c_busy_exu0_fu_*) = 2,038`
- Ratio = 7.9× — meaning on average ~8 sub-unit pipelines are active per cycle on EXU0
- This proves the EXU is a **parallel cluster**, not a single-issue bottleneck

### 2.0b Can different sub-units run in parallel on the SAME EXU?

**Yes.** Proven from logs:
```
[2899] EXU RV_VCADD  id=504  retire 2920  exu_id:0   ← SLIDE sub-unit
[2900] EXU RV_VADD   id=502  retire 2906  exu_id:0   ← ADD sub-unit
```
VCADD (SLIDE) and VADD (ADD) overlap for 6 cycles on the same EXU0. They use different
sub-unit pipelines and do not interfere.

**What CANNOT overlap:** Two instructions on the **same sub-unit** on the same EXU.
If `vcadd id=504` occupies the SLIDE pipeline on EXU0, then `vcadd id=507` must wait
until SLIDE has pipeline capacity — this is the `VALU_THRPUT_CFLT` stall.

### 2.1 Sub-Unit Inventory

| Sub-Unit | Instructions | Dual-issue? | Notes |
|----------|-------------|-------------|-------|
| **ADD** (ADD_CONV) | VADD, VSUB, VCVT, VCMP, VSEL, VMAX, VMIN, VABS, VNEG, VAND, VOR, VXOR, VNOT, VSHL, VSHR, VREM | Yes (EXQ0+EXQ1) | Workhorse unit for most element-wise ops |
| **MUL** | VMUL, VMADD, VMLA | Yes (EXQ0+EXQ1) | Multiply and fused multiply-add |
| **MOV** | VMOV | Yes (EXQ0+EXQ1) | Register-to-register moves |
| **LUT** | VLUT (lookup table ops) | Yes (EXQ0+EXQ1) | Table lookup |
| **LNEXP** | VEXP, VLOG, VDIV, VRECIP, VRSQRT, VSQRT, VEXPDIF | Yes (EXQ0+EXQ1) | Transcendentals — thpt=4 FP32, thpt=8 FP16 |
| **SLIDE** | VCADD, VCMAX, VCMIN, VROWSUM, VPACK, VINTLV, VDINTLV, VSQZ, VUSQZ, reduce ops | **EXQ0 only** | Cross-lane shuffle/reduce/squeeze ops |

### 2.2 Throughput vs Latency — What They Mean

Each instruction has two key parameters:
- **Throughput (T):** Cycles before the **same sub-unit on the same EXU** can accept the next instruction. This is the pipeline initiation interval for that sub-unit. A MUL can still issue the very next cycle on the same EXU if the ADD sub-unit is free, even if an ADD instruction is still in flight.
- **Latency (L):** Cycles from instruction start in EXU to result available in the EXU register file (not end-to-end pipeline latency). This determines how soon a dependent instruction can read the result.

**Example:** If VADD has throughput=1 and latency=4:
- You can issue a new VADD every cycle on the same EXU (throughput=1)
- But the result is available after 4 cycles, so a dependent instruction (e.g., VMUL dst, add_result, ...) must wait 4 cycles minus bypass delta

### 2.3 Instruction Throughput and Latency Table

All values below are **validated from simulator profiling** (April 2026 batch run).

| Instruction | Dtype | Throughput (cyc) | EXU start→retire (cyc) | Sub-Unit | Notes |
|-------------|-------|:----------------:|:----------------------:|----------|-------|
| **RV_VADD** | F32 | 1 | 6 | ADD | Validated: 64x64 TADD, VEC=435 |
| **RV_VADD** | S32 | 1 | 6 | ADD | **Validated: same thpt/lat as F32** (int32 TADD VEC=435) |
| **RV_VADD** | S16 | 1 | 6 | ADD | **Validated: same thpt/lat as F32** (int16 TADD VEC=435) |
| **RV_VSUB** | F32 | 1 | 6 | ADD | Validated: 64x64 TSUB, VEC=435 (identical to TADD) |
| **RV_VMUL** | F32 | 1 | 7 | MUL | Validated: 64x64 TMUL, VEC=436 |
| **RV_VMUL** | S32 | 1 | 7 | MUL | **Validated: same thpt/lat as F32** (int32 TMUL VEC=436) |
| **RV_VMADD** | F32 | 1 | 7 | MUL | Fused multiply-add: `Vd = Vn * Vd + Vm` (dst is both multiplicand and output) |
| **RV_VMLA** | F32 | 1 | 7 | MUL | Multiply-accumulate, same sub-unit as VMUL |
| **RV_VCVT** | F32→F16 | 1 | 6 | ADD | Conversion uses ADD sub-unit |
| **RV_VCMP** | F32 | 1 | 5 | ADD | VCMPS_LT observed in TSQRT |
| **RV_VSEL** | F32 | 1 | 5 | ADD | Observed in TSQRT |
| **RV_VMAX** | F32 | 1 | 5 | ADD | Observed in TMOV_ZZ |
| **RV_VMIN** | F32 | 1 | 5 | ADD | |
| **RV_VABS** | F32 | 1 | 4 | ADD | VABS_FP observed in TMOV_ZZ |
| **RV_VNEG** | F32 | 1 | 5 | ADD | |
| **RV_VAND** | F32 | 1 | 5 | ADD | Vector AND |
| **RV_VOR** | B32 | 1 | 5 | ADD | Bitwise OR (validated: in TSQRT) |
| **RV_VXOR** | F32 | 1 | 5 | ADD | Vector XOR |
| **RV_VNOT** | F32 | 1 | 5 | ADD | Vector NOT |
| **RV_VSHL** | F32 | 1 | 5 | ADD | Vector shift left |
| **RV_VSHR** | F32 | 1 | 5 | ADD | Vector shift right |
| **RV_POR** | B8 | 1 | **6** | ADD | Predicate OR (validated: EXU lat=6, higher than other B8 ops) |
| **RV_VEXP** | F32 | **4** | **13** | LNEXP | **thpt=4 per EXQ** (blocks LNEXP sub-unit for 4 cycles). Dual-issues across EXQ0/EXQ1. FP16: thpt=8. |
| **RV_VEXP** | F16 | **8** | — | LNEXP | FP16 variant: thpt=8 per EXQ (blocks LNEXP for 8 cycles). |
| **RV_VLN** (VLOG) | F32 | **4** | **17** | LNEXP | Same thpt=4 as VEXP. |
| **RV_VDIV** | F32 | **4** | **16** | LNEXP | Same thpt=4 as VEXP. FP16: thpt=8. |
| **RV_VDIV** | F16 | **8** | — | LNEXP | FP16 variant: thpt=8 per EXQ. |
| **RV_VRECIP** | F32 | 4 | 16 (via VDIV) | LNEXP | Implemented as VDUPS(1.0)+VDIV. 64x64 TRECIP VEC=508. |
| **RV_VSQRT** | F32 | 4 | **16** | LNEXP | TSQRT kernel uses ~20 instructions/iteration (Newton-Raphson), so VEC=1412. |
| **RV_VRSQRT** | F32 | 4 | ~16 | LNEXP | Expected similar to VSQRT. |
| **RV_VMOV** | - | 1 | 5 | MOV | Register move (validated: in TSQRT) |
| **RV_VDUPS** | B32 | 1 | 5 | MOV | Scalar broadcast to VREG (validated: in TRECIP, TSQRT) |
| **RV_VLUT** | - | 1 | 5 | LUT | Table lookup |
| **RV_PLT** | B32 | 1 | 5 | ADD | Predicate set (validated) |
| **RV_PSET** | B8/B32 | 1 | 5 | ADD | Predicate set-all (validated: in TSQRT, TMOV_ZZ) |
| **RV_VCMPS_EQ** | U32 | 1 | 5 | ADD | Compare equal, unsigned (validated: in TSQRT) |
| **RV_VMULS** | F32 | 1 | 7 | MUL | Scalar-vector multiply (validated: in TSQRT) |
| **RV_VEXPDIF** | F32 | **4** | **15** | LNEXP | Fused exp(a−b). **Same thpt=4 as VEXP.** Latency=15 (FP32 in), 16 (FP16 in, auto-converts to FP32, 64 elem/VL). Both dual-issue across EXQ0/EXQ1. |
| **RV_VCGMAX** | F32 | ~1 | **15** | SLIDE | EXQ0 only. **Validated latency from exu_softmax_bench.** |
| **RV_VCMAX** | F32 | ~1 | **15** | SLIDE | EXQ0 only. **Validated: start→retire=15 from exu_softmax_bench.** |
| **RV_VCADD** | F32 | ~1 | **21** | SLIDE | EXQ0 only. Cross-lane reduce-add. **Validated: start→retire=21 from exu_softmax_bench.** |
| **RV_VCVT_F2F** | F32→E4M3 | 1 | 6 | ADD | Confirmed dual-issue |
| **RV_VSTUI** | B32 | 1 | 9 | LSU | Accumulate store |
| **RV_VSTA** | — | 1 | 9 | LSU | Flush ustores buffer |
| **RV_VSQZ** | B8/B16/B32 | **5** | **15** | SLIDE | Squeeze: compress active lanes to front, write SQZN. EXQ0 only. Optional STORE_REG hint for vstus chain. |
| **RV_VUSQZ** | B8/B16/B32 | **5** | **15** | SLIDE | Unsqueeze/expand: prefix count of active predicate bits. EXQ0 only. |
| **RV_VSSTB** | B8/B16/B32 | 1 | 9 | LSU | Block-strided store: 8×32B blocks with configurable block_stride. For ND→NZ conversion. |
| **SLIDE ops** | varies | ~1 | 15–21 | SLIDE | EXQ0 only. Can issue ~1/cycle but pipeline occupancy (busy/count) averages ~4.5 |

### 2.4 LNEXP Throughput: thpt=4 (FP32) / thpt=8 (FP16), Dual-Issue Across EXQ0/EXQ1

**All LNEXP instructions (VEXP, VLN, VDIV, VSQRT, VRECIP, VRSQRT, VEXPDIF) have throughput=4 on each EXQ for FP32, and throughput=8 for FP16.** This means the LNEXP sub-unit on a single EXU is occupied for 4 (or 8) cycles per instruction. With dual-issue across EXQ0 and EXQ1, the effective FP32 throughput is **1 LNEXP op every 2 cycles**.

**Latency summary (corrected):**
- **vexp FP32: latency = 13 cycles** (NOT 15 as previously documented)
- **vexpdif FP32 input: latency = 15 cycles** (2 extra cycles for fused subtract)
- **vexpdif FP16 input: latency = 16 cycles** (auto-converts to FP32 internally, consumes 64 elements/VL not 128)
- **vdiv FP32: latency = 16 cycles**
- **FP16 vexp, vdiv: throughput = 8** (LNEXP sub-unit occupied for 8 cycles per instruction per EXQ)

**Why PTO macro profiling didn't reveal thpt=4:** In PTO macro loops (TEXP, TDIV, TLOG), each iteration has a VLD→compute→VST dependency chain with a single compute instruction. The VLD latency (~9 cycles) and the 4-instruction loop body (VLD+PLT+VEXP+VST) create enough pipeline bubbles that the LNEXP thpt=4 is hidden by other overhead. The measured VEC≈443 for TEXP matches VEC≈435 for TADD because both are bottlenecked by the same loop structure overhead, not by compute throughput.

**When LNEXP thpt=4 matters:** In hand-fused kernels with unrolled loops and register-resident data (no load-compute-store dependency chain), LNEXP becomes the dominant bottleneck. For example, in fused DN softmax with 128 rows:
- 128 VEXP × 4 thpt / 2 EXQs = **256 LNEXP cycles** (bottleneck)
- 128 stores × 1/cycle = 128 store cycles
- 256 ADD ops / 2 = 128 ADD cycles

**Consequence for prediction:** For fused kernels, always account for LNEXP thpt=4 (FP32) or thpt=8 (FP16). For PTO macro loops with 1 LNEXP per iteration, the loop structure overhead dominates and LNEXP cost is effectively hidden.

### 2.5 End-to-End Latency Model

The EXU "start→retire" times measured in the EXU dump represent the cycle span from when the instruction enters the EXU pipeline to when its result is available. The full pipeline latency from IFU pop to register file writeback is longer.

**Validated EXU start→retire latencies (from profiling):**
- **VADD F32:** 6 cycles
- **VMUL F32:** 7 cycles
- **VSUB F32:** 6 cycles
- **VEXP F32:** 13 cycles
- **VDIV F32:** 16 cycles
- **VLN F32:** 17 cycles
- **VSQRT F32:** 16 cycles
- **PLT B32:** 5 cycles
- **VABS F32:** 4 cycles
- **VSEL B32:** 5 cycles
- **VMOV:** 5 cycles
- **VDUPS B32:** 5 cycles

With back-to-back forwarding (`b2b_fwd_min_intvl = 1, delta = 2`), a dependent instruction can receive its source operand **2 cycles before writeback** completes, reducing effective RAW hazard.

**Key: throughput determines loop performance, not latency.** Since ALL instructions above have throughput=1, the loop's per-iteration cost is determined by the number of instructions per iteration and the dispatch/issue overhead, NOT by individual instruction latencies.

### 2.6 Dtype-Specific Behavior

**Validated finding:** For VADD and VMUL, integer types (S32, S16) have **identical throughput and latency** to their floating-point counterparts on A5:

| Instruction | Dtype | Throughput | Latency | VEC busy (64x64) | Notes |
|-------------|-------|:----------:|:-------:|:-----------------:|-------|
| VADD | F32 | 1 | 6 | 435 | baseline |
| VADD | S32 | 1 | 6 | 435 | identical to F32 |
| VADD | S16 | 1 | 6 | 435 | identical (but 2x elements/VREG) |
| VMUL | F32 | 1 | 7 | 436 | baseline |
| VMUL | S32 | 1 | 7 | 436 | identical to F32 |

**Note on int16:** While VEC busy is the same (64 iterations × 6 cyc/iter = 384 + 51 overhead = 435), the total kernel ticks are lower (2902 vs 3696 for TADD) because int16 data is half the size, resulting in faster MTE transfers.

**Caveat:** Some integer instructions (especially on other architectures or for specialized operations like integer division) may have throughput=2 or higher latencies. Always validate against the simulator when working with a new instruction/dtype combination.

### 2.7 ISU Stall Analysis — Understanding VF Performance Gaps

The ISU logs reveal why instructions stall before issue. Understanding these stall reasons is critical for predicting performance of complex kernels where the simple per-iteration model breaks down.

**ISU stall reasons observed in profiling:**

| Stall Reason | Meaning | Typical Cause | Mitigation |
|-------------|---------|---------------|------------|
| **SRC_NOT_READY_VREG** | Source VREG not yet produced | Data dependency on VLD or prior compute | Increase distance between producer/consumer |
| **SRC_NOT_READY_PREG** | Source predicate register not ready | VDIV/VEXP waiting for PLT result | Predicate set earlier in the loop body |
| **EXQ_ISSUED_CNT_LIMIT** | EXQ full (depth=13) | Too many instructions in flight | Reduce instructions per iteration |
| **SHQ_TO_EXQ0_ISSUE_LIMIT** | SHQ→EXQ0 dispatch at capacity | shq2exq0_iss_width=1 | Spread work across both EXQs |
| **SHQ_TO_EXQ1_ISSUE_LIMIT** | SHQ→EXQ1 dispatch at capacity | shq2exq1_iss_width=1 | Same as above |
| **DST_PORT_LIMIT** | VREG write port busy | ex_vreg_wr_pt_num=1 (dual-issue) | Only 1 VREG write/cycle in dual-issue mode |
| **STALL_BY_3SRC_VREG** | 3-source VREG operand stall | ex_vreg_rd_pt_num=4, instruction has 3 VREGs | Hardware constraint, unavoidable |
| **VALU_RESC_CFLT** | ALU resource conflict | Two instructions need same functional unit | Use different sub-units |
| **MOV_FU_INPUT_CFLT** | MOV unit input conflict | Multiple MOV instructions in same cycle | Spread MOV ops across iterations |
| **SEND_BARRIER** | VF end barrier | Always 1 per VF — this is normal | N/A |

**Stall counts from profiling (64x64 kernels):**

| Kernel | SRC_NOT_READY_VREG | SRC_NOT_READY_PREG | EXQ_ISSUED_CNT | DST_PORT_LIMIT | Other |
|--------|:------------------:|:------------------:|:--------------:|:--------------:|:-----:|
| TADD   | 128 | 0 | 0 | 0 | 0 |
| TEXP   | 128 | 0 | 0 | 0 | 0 |
| TRECIP | 144 | 64 | 0 | 16 | 0 |
| TSQRT  | 1864 | 154 | 548 | 244 | 164 |

**Key insight:** Simple kernels (TADD, TEXP) only stall on data dependencies (SRC_NOT_READY_VREG = 2 per iteration: VADD waits for VLD, VST waits for VADD). Complex kernels (TSQRT with ~20 instructions/iteration) hit multiple stall types — register pressure, EXQ fullness, write port limits — which collectively add significant overhead. This is why TSQRT VEC=1412 despite VSQRT having the same throughput=1 as VADD.

**IDU dispatch constraint:** IDU can dispatch at most **6 instructions/cycle** to ISU (`max_total_disp_num = 6`). For kernels with many instructions per iteration, this dispatch bandwidth can become a secondary bottleneck.

---

## 3. SFU (Special Function Unit) — Separate from EXU

The SFU is a **completely independent execution unit**, NOT a sub-unit inside the EXU. It has its own:
- Pipeline stages (separate from EXU pipeline)
- Cycle counter: `rvec_veccore0_sfu_busy_cycle` (separate from `simd_busy_cycle`)
- UB access paths (with its own bank addressing scheme)

**Why this distinction matters:** SFU execution does **not** affect the throughput or latency of any EXU, LSU, or GSU instruction. The only shared resource is the front-end dispatch path (IFU→IDU→OOO→ISU) — SFU instructions take a dispatch slot but nothing else. When a kernel uses both EXU and SFU instructions, the two units run fully in parallel. The kernel's total vec time ≈ `max(simd_busy, sfu_busy) + pipeline_overhead`, NOT their sum. If your kernel is SFU-bound, optimizing EXU instructions won't help.

| Parameter | Value | Source |
|-----------|-------|--------|
| NCHW pipe latency | [2, 13, 2, 4, 2] (5 stages, total=23) | `nchw_pipe_latency` |
| VBS32 latency | 18 cycles | `vbs32_latency = 18` |
| VBS32 throughput | 16 cycles | `vbs32_thrput = 16` |
| VMS4 ibuf latency | 8 cycles | `vms4_ibuf_latency = 8` |
| VMS4 retire latency | 10 cycles | `vms4_retire_latency = 10` |
| VNCHWCONV retire latency | 9 cycles | `vnchwconv_retire_latcy = 9` (TSU section) |
| VNCHWCONV write latency | 21 cycles | `vnchwconv_wr_latency = 21` (TSU section) |
| VNCHWCONV read bank count | 4 banks | `vnchwconv_rd_bank_num = 4` |
| Max RD blocks (NCHW) | 16 | `nchw_max_rd_blk = 16` |
| Max WR blocks (NCHW) | 8 | `nchw_max_wr_blk = 8` |
| No-access latency | 3 cycles | `no_access_latency = 3` |

**SFU instructions and their behavior:**
- **VNCHWCONV**: NCHW format conversion (e.g., NCHW→NZ). Reads from UB via its own bank scheme (`ub_access_para = [8, 8, 3, 7]`), processes through a 5-stage pipeline, writes back. Total ~21 cycles per operation.
- **VBS32**: 32-bit bit shuffle. Throughput = 16 cycles, latency = 18 cycles.
- **VMS4**: Data rearrangement. Uses an internal buffer (15 entries, 8-cycle latency). Retire latency = 10 cycles.

**SFU UB access is independent from LSU UB access.** The SFU has its own read and write ports to UB with its own bank addressing:
```
SFU ub_access_para = [8, 8, 3, 7]
  bank_id:  bit[8]       (1 bit)
  bank_bg:  bits[7:3]    (5-bit bankgroup)
```

---

## 4. Load/Store Unit (LSU)

The LSU handles all contiguous load/store operations between UB and the vector register file.

| Parameter | Value | Source |
|-----------|-------|--------|
| LDU read reg latency | 1 cycle | `ldu_rd_reg_latency = 1` |
| STU read reg latency | 2 cycles | `stu_rd_reg_latency = 2` |
| LDU timing buffer depth | 2 | `ldu_time_buf_depth = 2` |
| STU timing buffer depth | 6 | `stu_time_buf_depth = 6` |
| Max block number | 8 | `max_blk_num = 8` |
| Single-issue VLDU | true | `single_issue_vldu = true` (port 0 only) |
| Single-issue VLD | true | some dist modes go to port 0 only |

**Load throughput:** Up to 2 loads/cycle from LDQ (`max_ld_iss_width = 2`), but `single_issue_vldu = true` means special distribution modes (VLDU/VLDUS/VLDUI, E2B, UPK4, BRC) go to LDU port 0 only, limiting those to 1/cycle.

**Store throughput:** 1 store/cycle max (`max_st_iss_width = 1`). **Stores often become the bottleneck** in sustained compute loops. This is because in a typical load-compute-store pattern, 2 loads can issue simultaneously but only 1 store per cycle, so the store port limits sustained throughput.

**Observed latencies (issue → retire):**
- **VLD (NORM):** 9-10 cycles
- **VST (NORM_B32):** 9 cycles

---

## 5. Gather/Scatter Unit (GSU) — Bank-Conflict Dominated

The GSU is a **fundamentally different** paradigm from the LSU. While LSU performs contiguous, regular-pattern loads/stores (one 256B block per VLD), the GSU performs **indexed access** — each element in the vector may come from a different, arbitrary address in UB. This makes the GSU's performance almost entirely determined by **UB bank conflicts** from the index pattern.

### 5.1 GSU Architecture

| Parameter | Value | Source |
|-----------|-------|--------|
| Gather instruction buf | 2 entries | `instr_buf_depth = [2, 1, 1]` (gather, scatter, TSU) |
| Scatter instruction buf | 1 entry | |
| Input parallelism | 128 elements/cycle | `input_parallelism = 128` |
| Processing parallelism | 64 elements/cycle | `paralleism = 64` |
| Bank count (GSU view) | 32 | `bank_num = 32` |
| Element size | 2 bytes | `gsu_element_size = 2` |
| Timing buffer depth | 4 | `timing_buffer_depth = 4` |
| Scatter timing buf depth | 6 | `scatter_timing_buffer_depth = 6` |
| SMEM_BAR barriers both | true | `barrier_stu_gsu_both = true` |

### 5.2 GSU Pipeline Stages

```
pipe_stage_latency = [1, 5, 1, 1, 0, 2, 5, 2, 1]
                      INTF VX I0 I1 I2RD I2WR MX RDB WB
Total minimum pipeline latency: 18 cycles
```

| Stage | Latency | Purpose |
|-------|---------|---------|
| INTF | 1 | Interface / instruction receive |
| VX | 5 | Index decode and address generation |
| I0 | 1 | Index processing stage 0 |
| I1 | 1 | Index processing stage 1 |
| I2RD | 0 | UB read initiation |
| I2WR | 2 | UB write / data merge |
| MX | 5 | Data mux / bank conflict resolution |
| RDB | 2 | Read data buffer |
| WB | 1 | Writeback to register file |

### 5.3 Why Gather Latency Is Index-Pattern Dependent

For a VGATHER2 with 64 fp32 elements:
1. Each element's address is decoded from the index vector
2. These addresses map to potentially **different** bank groups in UB
3. The GSU can process 64 elements per cycle, but **bank conflicts serialize accesses**

**Bank conflict scenario:** If 4 elements all map to the same bank group, and the bank group can only serve 2 reads/cycle, then 2 cycles are needed instead of 1. The more the index pattern concentrates on few bank groups, the worse the performance.

**Best case (no bank conflicts):** 64 elements / 64 parallel = 1 cycle for the data access phase → total ~18 cycles (pipeline only).

**Worst case (all elements in same bank group):** 64 elements / 2 reads per cycle per bank group = 32 extra cycles → total ~50 cycles.

**Observed VGATHER2 latency:** 27-28 cycles from issue to retire. This is consistent with moderate bank conflict rates on typical index patterns.

### 5.4 Predicting Gather Performance from Index Patterns

To estimate VGATHER2 cycles for a specific index pattern:

```python
def predict_gather_cycles(indices, dtype_bytes=4):
    """Predict VGATHER2 cycles from the index vector."""
    PIPELINE_BASE = 18  # minimum pipeline latency
    MAX_READS_PER_BG_PER_CYCLE = 2
    
    # Map each index to its bank group (using UB address decoding)
    bg_counts = {}
    for idx in indices:
        addr = idx * dtype_bytes
        # With ub_area_reduce: bank_id = bits[6:3], align_addr = bits[17:7]
        bank_group = (addr >> 3) & 0xF  # 4-bit bank ID in GSU view
        bg_counts[bank_group] = bg_counts.get(bank_group, 0) + 1
    
    # Bank conflicts: max accesses to any single bank group
    max_per_bg = max(bg_counts.values()) if bg_counts else 0
    conflict_cycles = max(0, max_per_bg - MAX_READS_PER_BG_PER_CYCLE)
    
    return PIPELINE_BASE + conflict_cycles
```

### 5.5 GSU UB Address Scheme

The GSU uses a different address decomposition than the LSU:

```
GSU ub_access_para = [0, 2, 3, 6, 7, 17]
  bank_addr: bits[2:0]    (within-bank address, 3 bits → 8B granularity)
  bank_id:   bits[6:3]    (4-bit bank ID → 16 banks from GSU perspective)
  align_addr: bits[17:7]  (aligned address)
```

This means the GSU sees UB as having finer-grained bank interleaving (8B lines vs 32B for LSU), which affects how index patterns create bank conflicts.

---

## 6. Unified Buffer (UB) Memory Model

### 6.1 UB Architecture

The UB is the central on-chip SRAM that all units access. Understanding its banking structure is essential for predicting bank conflict penalties.

| Parameter | Value | Source |
|-----------|-------|--------|
| **Total size** | 256 KB (262144 B) | `total_size = 262144` |
| **Line size** | 32 B | `buffer_line_size = 32` |
| **Subbank line size** | 8 B | `subbank_line_size = 8` |
| **Total banks** | 16 | `buffer_bank_count = 16` |
| **Bank groups** | 8 | `bank_group_number = 8` |
| **Banks per group** | 2 | `bank_num_in_group = 2` |
| **Bank ID bit offset** | bit 8 | `bank_id_offset = 8` |
| **Area-reduce mode** | true | `ub_area_reduce = true` (32 bankgroups, 8B bank_line) |
| **ECC enabled** | yes | `ecc = 1` |
| **ECC byte alignment** | 4 B | `ecc_byte = 4` |
| **STU ECC byte** | 4 B | `stu_ecc_byte = 4` |
| **Bank conflict check** | enabled | `bank_conflict_chk = 1` |
| **Crossbar conflict check** | enabled | `xbar_conflict_chk = true` |

### 6.2 UB Address Decoding (18-bit address)

The standard (non-area-reduce) address layout:

```
Bit layout of 18-bit UB address:
┌────────────┬─────────┬──────────────┬─────────────────┐
│  Address   │ Bank ID │ Bank Group   │  32B Offset     │
│  in bank   │ (1 bit) │   ID (3 bit) │  (5 bits)       │
│  bits[17:9]│ bit[8]  │ bits[7:5]    │  bits[4:0]      │
└────────────┴─────────┴──────────────┴─────────────────┘
```

**With `ub_area_reduce = true` (active on this config):** The actual layout uses 32 bank groups with 8B bank lines instead of the default 8 groups with 32B lines. This is confirmed by the GSU access parameters:

```
GSU ub_access_para = [0, 2, 3, 6, 7, 17]  (area_reduce mode)
  bank_addr: bits[2:0]    (within-bank address, 8B granularity)
  bank_id:   bits[6:3]    (4-bit bank ID → 16 banks)
  align_addr: bits[17:7]  (aligned address)
```

### 6.3 Bank Conflict Rules

Each bank group can handle per cycle:
- **2 read operations**, OR
- **1 read + 1 write operation**
- **NOT 2 writes** — this causes a bank conflict

**Bank conflict stall = 1 cycle** per conflict.

**When conflicts occur:**
1. **Two VLD instructions** reading from the same bank group in the same cycle → conflict if same bank group
2. **VLD + VST** targeting the same bank group → allowed (1 read + 1 write), but 2 writes = conflict
3. **VGATHER2** accessing scattered addresses — each element read hits a potentially different bank group, causing frequent conflicts when indices cluster
4. **SFU + LSU** simultaneously accessing the same bank group (SFU has its own UB port)

### 6.4 UB Read/Write Latencies by Port

| Port | Read Latency | Write Latency |
|------|-------------|---------------|
| LSU_R (VLD) | 3 cycles | - |
| LSU_W (VST) | - | 2 cycles |
| GSU_R (gather) | 6 cycles | - |
| GSU_W (gather WB) | - | 2 cycles |
| VEC_SU_R | 5 cycles | - |
| VEC_SU_W | - | 2 cycles |
| MTE_R | 5 cycles | - |
| MTE_W | - | 2 cycles |
| EXU writeback | 4 cycles (`exu_wb_latency`) | - |

### 6.5 ECC Penalty for Unaligned Stores

When a store is **not 4-byte aligned** (`ecc_byte = 4`), the ECC mechanism triggers a **read-modify-write (RMW)** cycle:

1. Read the existing 4B-aligned word from UB
2. Modify the target bytes
3. Recompute ECC and write back

**Estimated penalty: 3-5 extra cycles per unaligned store operation.** This is controlled by:
- `bhu_rd_block_rmw = true`: BHU read blocks during RMW
- `alloc_rwdb_at_i3 = true`: RMW data buffer allocated at pipeline stage I3
- `rwdb_ent_num = 12`: 12 RMW data buffer entries

**Rule of thumb:** Always ensure store addresses are 4B-aligned to avoid ECC RMW penalties. For B16 (half) data, pack stores to 4B boundaries. For B8 data, pack to 4B boundaries.

---

