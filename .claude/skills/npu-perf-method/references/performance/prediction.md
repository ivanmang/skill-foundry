# A5 Performance Prediction and Bottleneck Analysis

Systematic methodology for predicting vector kernel performance and diagnosing bottlenecks
on the A5 (Ascend910_9599) architecture. Includes roofline model, cycle estimation formulas,
worked examples, and VF bottleneck analysis methodology.

**Related documents:**
- [A5 Core Architecture](../architecture/a5-core.md) — Memory hierarchy, MTE bandwidths, data flow paths
- [Vector Pipeline Model](../architecture/a5-vector-pipeline.md) — Pipeline stages, EXU throughput/latency tables
- [Validated Results](validated-results.md) — Profiling data across 14+ kernels
- [Companion tool](predictor.py) — Python predictor for automated cycle estimation

---

## 8. Performance Prediction Methodology

### 8.1 Roofline Model for Vector Unit

The vector unit has three fundamental limits (the actual limit is `min` of all three roofs):

**Compute roof (EXU peak):**
```
Peak EXU compute = 2 EXUs × 1 instr/cycle/EXU × 256B/instr ÷ sizeof(dtype)
  fp32: 2 × 64 = 128 elements/cycle
  fp16: 2 × 128 = 256 elements/cycle
  int8: 2 × 256 = 512 elements/cycle
```
But this is only achievable for dual-issuable instructions (ADD, MUL, LNEXP, MOV, LUT). SLIDE ops get half: 64 fp32/cyc max.

**UB memory roof:**
```
VLD throughput:  2 loads/cycle × 256B = 512 B/cycle (read)
VST throughput:  1 store/cycle × 256B = 256 B/cycle (write)
```

**MTE roof (GM ↔ UB):**
```
MTE2 (GM→UB): effective ~17-28 B/cycle depending on transfer size (see architecture/a5-core.md §2)
MTE3 (UB→GM): effective ~17-28 B/cycle depending on transfer size
DDR sustained:  ~30 B/cycle (peak, limited by DDR bandwidth_limit)
```
This is typically the outermost bottleneck for large data transfers.

### 8.2 Cycle Estimation Formula

For a kernel with N elements, performing operation OP:

```
VF_overhead = 44 + max_instruction_latency_in_loop
MTE2_cycles = 381 + mte2_bytes / 29.5
MTE3_cycles = 284 + mte3_bytes / 30.2
VEC_busy    = n_iterations × per_iter_cycles + VF_overhead
```

**Scalar overhead model (replaces a single constant):**

The time outside MTE2/VEC/MTE3 is not a fixed constant — it depends on kernel structure:

```
Scalar overhead components:
  block_dispatch     ≈ 200 cyc   block_start → first scalar instruction
  scalar_addr_setup  ≈ 150 cyc   address calculations, parameter setup
  mte_cmd_issue      ≈  50 cyc   per MTE DMA command issued (n_mte2 + n_mte3)
  sync_barrier       ≈  50 cyc   per set_flag/wait_flag pair
  vf_param_copy      =  11 cyc   TDE_SREG_LATENCY (fixed)
  teardown           ≈ 100 cyc   block_end processing
```

**Single-buffer kernels** (e.g., TADD — MTE2 → VEC → MTE3 sequential):
```
Total = scalar_overhead + MTE2_cycles + VEC_busy + MTE3_cycles + stall_cycles

scalar_overhead ≈ block_dispatch + scalar_addr_setup
                 + n_mte_cmds × mte_cmd_issue
                 + n_sync_barriers × sync_barrier
                 + vf_param_copy + teardown
               ≈ 200 + 150 + 3×50 + 2×50 + 11 + 100 ≈ 761 cycles

(Observed: ~905-911 for TADD. The ~150-cycle gap is from L2/DDR first-access
latency and scalar pipeline bubbles — varies per kernel.)
```

**Double-buffer (ping-pong) kernels** (e.g., Flash Attention):

In double buffering, data is divided into **2 independent batches** processed
simultaneously. **Any unit can be hidden under any other unit:**
- MTE2 under VEC, MTE3 under CUBE, CUBE under VEC, MTE2 under MTE3, etc.
- The key constraint: the two batches must use **independent memory regions** so
  there are no data hazards between the overlapped operations.

```
Timeline for 2-tile ping-pong (tile A and tile B use separate UB regions):

  Step 0:  MTE2(A)                                    ← exposed startup
  Step 1:  MTE2(B)  ||  VEC(A)                        ← overlapped
  Step 2:  MTE3(A)  ||  VEC(B)                        ← overlapped
  Step 3:            MTE3(B)                           ← exposed drain

Each overlapped step takes: max(per_tile_MTE2, per_tile_VEC, per_tile_MTE3)
Total ≈ startup + n_overlapped_steps × max(phases) + drain + overhead

For larger kernels with many tiles, the startup/drain cost is amortized:
  Total ≈ n_tiles × max(MTE2_per_tile, VEC_per_tile, MTE3_per_tile)
```

This means the scalar overhead is largely hidden — it runs during the overlapped
phases. The predictor uses `double_buffered=True` to switch to this model.

Stall_cycles = bank_conflicts + RAW_hazards + queue_full_stalls + ECC_penalties

The per-iteration cycles are determined by the **bottleneck resource**:
```
per_iter = max(
    compute_cycles_per_iter,    # from EXU sub-unit throughputs (simd_busy)
    load_cycles_per_iter,       # from LSU (VLD throughput)
    store_cycles_per_iter,      # from LSU (VST throughput)
    gather_cycles_per_iter      # from GSU (bank-conflict dependent)
) + loop_overhead              # ~5 cycles (see Section 8.4 for derivation)
```

**SFU (if used):** SFU is a completely separate unit that runs in **parallel** with EXU/LSU/GSU.
It does NOT compete for EXU execution resources and does NOT affect the per-iteration cycle
formula above. SFU only shares the front-end dispatch path (IFU→IDU→OOO→ISU).
When a kernel uses SFU instructions: `total_vec = max(exu_total, sfu_total) + overhead`.
SFU cycles are tracked separately via `rvec_veccore0_sfu_busy_cycle`.

### 8.3 Bottleneck Analysis Decision Tree

```
1. Does the kernel use SFU instructions (VNCHWCONV, VBS32, VMS4)?
   → YES: SFU is a completely separate unit, running in parallel with EXU.
   → SFU does NOT affect EXU throughput/latency (only dispatch slot is shared).
   → SFU cycles come from sfu_busy_cycle, not simd_busy_cycle.

2. Does the kernel use VGATHER2/VSCATTER?
   → YES: Latency is dominated by UB bank conflicts, not EXU compute.
   → Analyze the index pattern to estimate bank conflict rate.
   → GSU throughput: ~1 gather per 10-28 cycles depending on index pattern.

3. Is the kernel compute-bound or memory-bound?
   → Compute arithmetic intensity (AI) = FLOPs / bytes_transferred
   → Compare with roofline crossover point

4. If compute-bound:
   → Which sub-unit is the bottleneck?
   → Can instructions dual-issue? (SLIDE = EXQ0 only, no dual-issue)
   → What is the throughput of the limiting instruction?
   → LNEXP instructions (VEXP, VDIV, VLOG, VEXPDIF): throughput=4 (FP32), throughput=8 (FP16) per EXQ. Latencies: VEXP=13, VEXPDIF=15/16, VDIV=16, VLOG=17. Dual-issue across EXQ0/EXQ1.

5. If memory-bound:
   → Is it load-bound or store-bound?
   → VLD: 2/cycle, VST: 1/cycle → stores are almost always the bottleneck
   → Are there bank conflicts? (check address patterns)
   → Is the MTE2/MTE3 path the real bottleneck? (GM ↔ UB transfer)

6. Pipeline hazards:
   → RAW dependencies with LNEXP instructions (13-17 cycle latency, throughput=4 FP32 / 8 FP16 per EXQ)
   → EXQ depth (13) — can stall if many instructions in flight
   → SHQ depth (58) — unlikely bottleneck, but stores/gathers share it
```

### 8.4 Common Patterns and Their Expected Performance

#### Pattern A: Simple element-wise binary op (VADD, VMUL, VSUB)
```
Kernel: for each row: VLD src0, VLD src1, VADD, VST dst

The hardware loop body (after IFU unrolling) contains these instructions per iteration:
  VLD Vd[0]     (load src0)
  VLD Vd[1]     (load src1)
  PLT Pd[1]     (predicate for VADD)
  VADD Vd[0]    (the actual add)
  VST Vd[0]     (store result)
  SNOP          (scalar nop, alignment)
  SMOV          (scalar register copy for loop counter)
  VLOOP         (loop branch)

At the ISU, these dispatch in 3 groups per iteration:
  Group 1 (cycle N):   VLD×2 + VST (from prev iter) + SNOP + PLT + VADD(prev)
  Group 2 (cycle N+1): VLOOP + SMOV
  Group 3 (cycles N+2..N+5): pipeline bubble (3 cycles) — the OOO/ISU cannot
    start the next iteration's loads until the previous VADD's result register
    is renamed and the VST can be scheduled. The VADD latency (4 cycles)
    creates a dependency chain that prevents full overlap.

Steady-state: 6 cycles/iteration (validated against simulator)

For 64×64 fp32 (64 iterations × 256B/iter):
  Compute = 64 iter × 6 cyc = 384 cycles
  + VF overhead = ~40 cycles
  + Pipeline drain = ~11 cycles
  Total VF ≈ ~435 cycles (simulator measured: vf_execute_time=435)
  + MTE2 (2×64×64×4 = 32KB) = ~128 cycles (overlapped with VF if double-buffered)
  + MTE3 (64×64×4 = 16KB) = ~128 cycles
```

#### Pattern B: Unary transcendental (VEXP, VLOG, VDIV)
```
Kernel: for each row: VLD src, <OP>, VST dst

CRITICAL: ALL LNEXP instructions have throughput=4 (FP32) / 8 (FP16) per EXQ.
In PTO macro loops, this is hidden by loop overhead. In hand-fused kernels, LNEXP
becomes the dominant bottleneck (e.g., 128 vexp × thpt=4 / 2 EXQs = 256 cycles).

Hardware loop body (after IFU unrolling):
  VLD Vd[0]     (load src)
  PLT Pd[1]     (predicate)
  VEXP Vd[0]    (or VDIV, VLN)
  VST Vd[0]     (store result)
  SNOP + SMOV + VLOOP (overhead)

Steady-state: 6 cycles/iteration (VALIDATED - same as VADD!)

For 64×64 fp32 (64 iterations):
  TEXP:   64 × 6 + ~59 overhead = 443 VEC cycles  (measured: 443)
  TDIV:   64 × 6 + ~61 overhead = 445 VEC cycles  (measured: 445)
  TLOG:   64 × 6 + ~61 overhead = 445 VEC cycles  (measured: 445)

For TRECIP (1.0/x, implemented as VDUPS + VDIV):
  Extra VDUPS per iteration adds 1 cycle → 7 cycles/iteration
  64 × 7 + ~60 overhead = 508 VEC cycles  (measured: 508)
```

#### Pattern C: Gather operation (VGATHER2)
```
VGATHER2 is a GSU instruction — totally different from EXU compute.
Latency is controlled by the INDEX PATTERN and resulting bank conflicts.

Per-gather (single-instruction latency):
  Best case (no bank conflicts): ~18 cycles (pipeline minimum)
  Typical (moderate conflicts): ~27-28 cycles (observed in sim)
  Worst case (all indices in same bank group): ~50 cycles

The index vector determines which UB addresses are accessed simultaneously.
More scattered indices across bank groups = fewer conflicts = faster.
Sequential indices = likely more conflicts = slower.
```

##### Total GSU cost across many gathers (validated model)

The per-gather latency above is a *single-instruction* figure. For total kernel
GSU cost across many gathers, the GSU **pipelines** across gathers, so the simple
`num_gathers × per_gather_latency` overcounts. The validated total-cost model
(within 5% of PMU `c_stat_ub_gsu_busy` across B8/B16/B32 ND→ZN kernels at
64×64 and 128×128) has two mechanisms:

```
gsu_busy = max(dispatch_time, bank_drain_total)

  dispatch_time = total_requests / 0.97          # 1 request/cycle sustained
  bank_drain_total = num_gathers × bank_drain_per_gather
  bank_drain_per_gather = ceil(max_per_bank / 2) # 2 reads/bank/cycle

  total_requests = num_gathers × requests_per_gather
  requests_per_gather = elemsPerVL / coalesce    # GSU coalesces contiguous runs
```

**Coalescing.** The GSU bundles contiguous-element runs in the index pattern into
single UB read requests. Measured coalesce factor: **4 elements/request for B16/B32**
(all shapes); **4 for B8 at narrow cols, dropping to 2 when cols ≥ 128** (the 4-byte
B8 per-row run becomes sub-line and the GSU splits it). A pattern with longer
contiguous runs coalesces more and issues fewer requests.

**Dispatch rate.** Reads issue at ~1 request/cycle (measured 0.95–0.99 reqs/tick
sustained in `rvec.GSU.dump`). This is the throughput limiter when bank drain is
small (the common case).

**Bank conflicts.** Bank id = `(byte_addr >> 3) & 0xF` (8-byte subbank line,
16 bank groups), 2 reads/bank/cycle. Per-gather drain = `ceil(max_per_bank / 2)`.
Conflicts only add to `gsu_busy` when `bank_drain_per_gather > requests_per_gather`
— i.e. when so many requests land on one bank that the drain exceeds the dispatch
window. At small/medium cols this never happens; at wide cols (≥128) or with
pathological single-bank index patterns, bank drain dominates.

| Case | gathers | reqs/gather | total_reqs | bank_drain | dominates | gsu_busy |
|------|--------:|------------:|-----------:|-----------:|-----------|---------:|
| B16 64×64 | 32 | 32 | 1024 | 32×2=64 | dispatch | 1024 |
| B16 128×128 | 128 | 32 | 4096 | 128×4=512 | dispatch | 4096 |
| B32 128×128 | 256 | 16 | 4096 | 256×4=1024 | dispatch | 4096 |
| B8 128×128 | 128 | 64 | 8192 | 128×16=2048 | bank | 8192 |

Use `estimate_gather_cycles_validated()` in `predictor.py` (pass the per-gather index
vector) to compute this; the older `estimate_gather_cycles_from_conflict_rate()` remains
as a per-gather-latency fallback when no index pattern is available.

#### Pattern D: Reduce operation (VCADD/VROWSUM — SLIDE unit)
```
Kernel: VLD src, VCADD (row reduce), VST scalar result
SLIDE unit: EXQ0 only, NO dual-issue, serialized

This is often the bottleneck when mixed with other compute.
A VCADD on EXQ0 blocks other SLIDE ops but allows ADD/MUL on EXQ1.
SFU instructions use a separate execution unit entirely (not EXU).

NOTE on EXQ imbalance: because SLIDE always pins to EXQ0, SLIDE-heavy
kernels (TQUANT, TROWMAX, softmax max/sum passes) always bias EXQ0.
The per-FU round-robin toggle (see architecture/a5-vector-pipeline.md
§1 "EXQ Allocation: Per-FU Round-Robin") only balances ADD/MUL/LNEXP.
Check the split with:
  grep -c 'EXQ0.*ISU_ISSUE' core0.veccore0.rvec.ISU.dump
  grep -c 'EXQ1.*ISU_ISSUE' core0.veccore0.rvec.ISU.dump
If ratio >1.4x, look for EXQ0_ALMOST_FULL stalls (reason r=12 in
rvec.simd.isu.PERF.dump) — consider moving SLIDE ops earlier so they
overlap with more ADD/MUL traffic on EXQ1.
```

#### Pattern E: SFU operation (VNCHWCONV — completely separate unit)
```
Kernel: VNCHWCONV (NCHW→NZ conversion)
SFU pipeline: ~21 cycles per operation (NCHW pipe: 2+13+2+4+2=23 stages)
SFU is a completely separate unit from EXU — NOT an EXU sub-unit.
SFU execution does NOT affect EXU/LSU/GSU throughput or latency.
SFU only shares the front-end dispatch path (IFU→IDU→OOO→ISU),
meaning it takes a dispatch slot but nothing else.

SFU busy cycles are tracked separately in core0_summary_log:
  rvec_veccore0_sfu_busy_cycle (NOT simd_busy_cycle)

If a kernel does EXU compute + VNCHWCONV, total time ≈ max(EXU time, SFU time).
```

---


## 9. Worked Examples from Existing Logs

### 9.1 TADD float 64×64 (from `verification/logs/tadd_float_64x64/`)

From `instr_log.dump`, the steady-state loop body per iteration:
```
[cycle N  ] RV_PLT      (predicate setup)
[cycle N+1] RV_VADD F32 (compute)
[cycle N+1] RV_VLOOPv2  (loop control)
[cycle N+1] RV_SNOP     (scalar NOP)
[cycle N+2] RV_VLD      (load src0 next row)
[cycle N+2] RV_VST      (store prev result)
[cycle N+2] RV_SMOV     (scalar move)
[cycle N+3] RV_VLD      (load src1 next row)
```

**Observed: 6 cycles per loop iteration** (ticks 2896→2902→2908... = delta of 6).

This means: 64 rows × 6 cycles = 384 cycles for the compute phase. With VF overhead, total kernel ≈ 2800-3000 ticks (includes MTE2 data transfer from GM to UB + MTE3 UB to GM).

### 9.2 TGATHER float (from `verification/logs/tgather_float/`)

From `instr_log.dump`, VGATHER2 appears at irregular intervals — this is because the latency depends on the specific bank conflict pattern for each gather's index vector:
```
[6120] RV_VGATHER2  (ID 130)
[6165] RV_VGATHER2  (ID 158) → delta = 45 cycles (high bank conflicts)
[6186] RV_VGATHER2  (ID 158) → delta = 21 cycles (moderate conflicts)
[6195] RV_VGATHER2  (ID 174) → delta = 9 cycles (low conflicts)
```

In `ub.rd_log.dump`, VGATHER2 generates **individual element reads** (one address per element), each accessing potentially different bank groups. The varying inter-gather intervals directly reflect different bank conflict rates from different index patterns.

### 9.3 TQUANT FP32 128×128 MXFP8 (from simulator run)

**Summary log metrics:**
```
kernal total ticks : 5502
simd_busy_cycle    : 1078
sfu_busy_cycle     : 0
scalar_busy_cycle  : 1634
```

TQUANT is a multi-phase algorithm:
1. **AbsReduceMax** — find group-wise (32 elements) absolute maximum
2. **ExtractExponentAndScaling** — extract E8M0 exponents and compute FP32 scaling factors
3. **CalcQuantizedFP8Values** — multiply by scaling factor and convert FP32→E4M3

**Phase 1 — AbsReduceMax (opt path, 128×128 = 16384 elements, 256-aligned):**

The optimized FP32 path uses DINTLV_B32 loads (splitting 128 elements across 2 VREGs per load pair), VABS, VCGMAX (group-max with 8 elements/group), and VSTUI/VSTA (accumulate stores).

From `instr_log.dump`, the steady-state loop body per iteration:
```
[3830] RV_VLD      (DINTLV_B32, load 128 elements → 2 VREGs)
[3830] RV_PLT      (predicate for iteration N)
[3831] RV_VLD      (second half of DINTLV pair)
[3832] RV_VABS_FP  (abs of first VREG)
[3833] RV_VABS_FP  (abs of second VREG)
[3834] RV_VABS_FP  (third VREG from next pair)
[3837] RV_VCGMAX   (group max — SLIDE, EXQ0 only)
[3837] RV_VLD      (next iteration's load — overlaps with VCGMAX!)
[3840] RV_VSTUI    (accumulate group max to ustores buffer)
```

**Observed: ~7 cycles per loop iteration** (ticks 3830→3837→3844 = deltas of 7).

The VCGMAX (SLIDE, EXQ0-only) is the serialization point — it cannot dual-issue with other SLIDE ops. However, the VLD for the next iteration issues in parallel with VCGMAX, hiding load latency.

**Phase 3 — CalcQuantizedFP8Values:**

The FP32→E4M3 conversion uses RV_VCVT_F2F, which **dual-issues** (part=0 on one EXQ, part=1 on the other):
```
[4489] RV_VCVT_F2F part=1 + RV_VCVT_F2F part=0  (both retire same cycle!)
[4491] RV_VCVT_F2F part=1 + RV_VCVT_F2F part=0  (2 cycles later)
```

Each pair converts 64 FP32 elements to 64 FP8 values. Steady-state throughput: **~2 cycles per 64 FP32→FP8 conversions** (dual-issued VCVT F2F).

**VSTUI/VSTA (Accumulate Store) Pattern:**

The opt AbsReduceMax uses VSTUI (accumulate into an internal store buffer) instead of regular VST. After N accumulations, VSTA flushes the buffer to UB:
```
[3869] RV_VSTUI  addr=0x20120, offset=32   ← accumulate group max
[3879] RV_VSTUI  addr=0x20140, offset=32
...
[3932] RV_VSTUI  addr=0x20200, offset=32   ← 8th accumulation
[3932] RV_VSTA   addr=0x100, stride=2      ← flush to UB
```

VSTUI writes to a small internal buffer (not directly to UB), so it doesn't consume UB write bandwidth per call. VSTA performs the actual UB write of all accumulated values. The buffer capacity appears to be 8 entries for the FP32 opt path.

---


## 10. VF Bottleneck Analysis Methodology

To optimize a kernel, you must identify which resource is the **bottleneck** in the innermost VF loop. The pipeline can execute loads, stores, compute, and scalar ops concurrently — the slowest category determines iteration time. This section provides a systematic methodology with two worked examples.

### 10.1 Step-by-Step Bottleneck Analysis

**Step 1: Identify the loop body.** From the IFU dump, find the `RV_VLOOPv2` for the innermost loop and extract `instrNum` and `iterNum`. List all instructions in one iteration.

**Step 2: Categorize instructions** into pipeline categories:

| Category | Instruction types | Theoretical max throughput |
|----------|-------------------|---------------------------|
| **LD** (loads) | `RV_VLD` | 2 VLDs/cycle (via LDQ, `max_ld_iss_width=2`) |
| **EX** (compute) | `RV_VADD`, `RV_VMUL`, `RV_PLT`, `RV_VABS`, ... | 2 instrs/cycle (dual-issue EXU0+EXU1) |
| **SLIDE** (reductions) | `RV_VDINTLV`, `RV_VCGMAX`, `RV_VCADD`, ... | 1 instr/cycle (EXQ0 only) |
| **ST** (stores) | `RV_VST`, `RV_VSTUI` | 1 store/cycle (`max_st_iss_width=1`) |
| **ASU** (scalar) | `RV_SMOV`, `RV_SNOP`, `RV_SADD` | 1 instr/cycle (`max_asu_disp_num=1`), latency=1 |

**Step 3: Compute theoretical minimum per iteration** for each category:
```
LD_min  = ceil(num_loads / 2)
EX_min  = ceil(num_ex_instrs / 2)     (non-SLIDE computes, dual-issued)
SLIDE_min = num_slide_instrs × throughput_per_slide
ST_min  = num_stores × 1
ASU_min = num_scalar_instrs × 1       (but runs in parallel with VEC)
```

**Step 4: Identify dependencies.** The critical path through the dependency graph determines the actual iteration time. Common patterns:
- **VLD → VADD** (data dependency): VADD must wait for VLD data (VLD latency ~5-7 cycles from LSU issue to data ready)
- **VADD → VST** (data dependency): VST must wait for VADD result (VADD latency = 6 cycles in EXU)
- **VDINTLV → VMAX → VCGMAX → VSTUI** (serial chain): each depends on the previous

**Step 5: Check ISU stall reasons** in the ISU STALL dump and perf PMU to identify the actual bottleneck:

| Stall Reason | Meaning | Indicates |
|-------------|---------|-----------|
| `SRC_NOT_READY_VREG` | Waiting for VREG producer | **Data dependency bound** |
| `SRC_NOT_READY_PREG` | Waiting for predicate producer | Predicate chain |
| `EXQ_ISSUED_CNT_LIMIT` | EXQ full (13 entries) | **EXQ saturation** |
| `DST_PORT_LIMIT` | Write port contention | Register pressure |
| `VALU_THRPUT_CFLT` | Same sub-unit throughput conflict | Sub-unit bottleneck |
| `VALU_RESC_CFLT` | Sub-unit resource conflict | Hardware resource limit |
| `SHQ_TO_EXQ0_ISSUE_LIMIT` | SHQ→EXQ0 dispatch limit (1/cyc) | **SLIDE serialization** |
| `ST_ISSUED_CNT_LIMIT` | Store queue issue limit | Store-bound |

**Step 6: Use perf PMU counters** (enabled via `perf_event_log = true` in config). Key counters:

| PMU Counter | What it tells you |
|-------------|-------------------|
| `c_cycle_shq_ex_src_bound_by_ld` | Cycles EX instrs waited for load data — **LD→EX dependency** |
| `c_cycle_phy_vreg_stall` | Cycles stalled on physical VREG exhaustion — **register pressure** |
| `c_slot_idu_not_disp.vec_stall` | Dispatch slots lost to VEC pipeline backpressure |
| `c_instr_exq{0,1}_fu_{addconv,mul,slide,...}` | Per-FU instruction counts — utilization balance |
| `c_exq{0,1}_empty` | Cycles EXQ was empty — indicates EXU underutilization |
| `c_shq_st_issue_eq1` | Cycles exactly 1 store issued — store throughput |
| `c_ldq_ld_issue_eq2` | Cycles 2 loads issued — peak LD throughput achieved |

### 10.2 Example: TADD 64×64 fp32 (Simple — Dependency-Bound)

**Loop body** (from IFU dump, `instrNum=5`, inner loop `iterNum=1` with outer `iterNum=64`):
```
RV_VLD  (load src0 row)         → LDQ
RV_VLD  (load src1 row)         → LDQ
RV_PLT  (set predicate mask)    → SHQ → EXQ
RV_VADD (dst = src0 + src1)     → SHQ → EXQ   [depends on both VLDs + PLT]
RV_VST  (store result to UB)    → SHQ → STU    [depends on VADD]
```
Plus ASU per iteration: `RV_SMOV` + `RV_SNOP` (address update, 1 cycle each, parallel with VEC)

**Theoretical minimums:**
| Category | Count | Min cycles | Notes |
|----------|-------|-----------|-------|
| LD | 2 | 1 | 2 VLDs/cycle |
| EX | 2 (PLT + VADD) | 1 | dual-issue PLT→EXU0, VADD→EXU1 |
| ST | 1 | 1 | 1 VST/cycle |
| **Total (no deps)** | | **1** | All categories fit in 1 cycle |

**But the dependency chain forces serialization:**
```
VLD[0] ──┐
VLD[1] ──┤ (5 cycles VLD latency)
PLT   ───┤
         ▼
       VADD ─── (6 cycles EXU latency)
         ▼
        VST
```
The critical path is `VLD issue → data ready → VADD issue → VADD result → VST can issue`.

**Observed from ISU trace:** VLD pairs issue every 6 cycles (2662→2668→2674→...). VADD wakes up exactly when VLD data becomes ready (ISU log shows `SRC_NOT_READY_VREG` for 4 cycles then `ISU_WAKEUP_READY`). PLT and VADD dual-issue to EXU0/EXU1 in the same cycle. VST issues 6 cycles after VADD.

**Result: 6 cycles/iteration.** 64 iterations × 6 = 384 cycles. Measured `simd_busy_cycle = 435` (384 + 51 VF overhead).

**PMU confirmation:**
- `c_cycle_shq_ex_src_bound_by_ld = 256` — 256 of 435 busy cycles, the EX pipe was waiting on LD data
- `c_stat_ldu_blocked = 64` — LDU was blocked 64 cycles (1 per iteration, from VLD→VADD→VST dependency)
- `c_exq0_empty = 371`, `c_exq1_empty = 371` — EXQs were idle 85% of the time (very underutilized)
- ISU stalls: 128× `SRC_NOT_READY_VREG` (VADD waiting on VLD, VST waiting on VADD), 0× any queue stall

**Bottleneck: VLD-to-VADD data dependency.** The EXU is severely underutilized. Optimization: if the kernel could overlap more independent compute work (e.g. processing 2 rows in parallel), the dependency would be hidden.

### 10.3 Example: TMOV_ZZ 64×64 fp32 (Complex — Multi-Constraint)

TMOV_ZZ is a multi-VF kernel (3 VFs). VF1 (main compute, 419 of 630 `simd_busy` cycles) has a complex nested loop structure:
- Outer loop: 2 iterations, 20 instrs/iter
  - Inner loop: 8 iterations, 16 instrs/iter (the hot loop)

**Inner loop body** (16 instructions per iteration):
```
RV_VLD      (dual-dst DINTLV_B32: loads 2 VREGs)    → LDQ
RV_VLD      (dual-dst DINTLV_B32: loads 2 VREGs)    → LDQ
RV_PLT ×4   (predicate masks)                        → SHQ → EXQ
RV_VABS_FP ×4  (absolute value)                      → SHQ → EXQ  [depend on VLDs]
RV_VMAX ×3  (element-wise max)                        → SHQ → EXQ  [depend on VABS results]
RV_VDINTLV  (deinterleave — SLIDE, EXQ0 only)        → SHQ → EXQ0 [depends on VMAX]
RV_VCGMAX   (group max — SLIDE, EXQ0 only)           → SHQ → EXQ0 [depends on VDINTLV]
RV_VSTUI    (accumulate store)                        → SHQ → STU  [depends on VCGMAX]
```

**Theoretical minimums:**
| Category | Count | Min cycles | Notes |
|----------|-------|-----------|-------|
| LD | 2 (dual-dst) | 2 | 1 VLD/cycle (dual-dst occupies 2 LD slots) |
| EX (non-SLIDE) | 11 (4 PLT + 4 VABS + 3 VMAX) | 6 | ceil(11/2) with dual-issue |
| SLIDE | 2 (VDINTLV + VCGMAX) | 2 | EXQ0 only, 1/cycle, but latency 10+12=22 |
| ST | 1 | 1 | |
| **Total (no deps)** | | **6** | EX-bound theoretically |

**But the deep dependency chain dominates:**
```
VLD[0] (dual-dst) ───┐
VLD[1] (dual-dst) ───┤ (5 cycle VLD latency)
PLT ×4            ───┤
                     ▼
VABS ×4 ─────────────┤ (4 cycle latency each)
                     ▼
VMAX ×3 ─────────────┤ (5 cycle latency each)
                     ▼
VDINTLV ─────────────┤ (10 cycle latency, EXQ0 only)
                     ▼
VMAX ────────────────┤ (5 cycle latency)
                     ▼
VCGMAX ──────────────┤ (12 cycle latency, EXQ0 only)
                     ▼
VSTUI
```
Critical path through one iteration: ~40+ cycles. But **pipelining across iterations** hides most of this — the next iteration's VLDs issue while the current iteration is still computing.

**Observed iteration spacing: 7 cycles** (from ISU trace, VLD pairs at 2111→2118→2125→2132...).

**PMU counter analysis (VF1, 419 busy cycles):**
- `c_cycle_phy_vreg_stall = 105` — **25% of time stalled on register pressure!** (68 physical VREGs not enough for deep pipeline)
- `c_slot_idu_not_disp.vec_stall = 662` — many dispatch slots lost to VEC backpressure
- `c_cycle_idu_instr_stall.uop_split = 68` — micro-op splitting overhead (dual-dst loads)
- `c_cycle_idu_ports_stall.vec = 31` — VEC dispatch port contention
- `c_stat_exq0_busy = 144` vs `c_stat_exq1_busy = 131` — EXQ0 busier (SLIDE ops)
- `c_instr_exq0_fu_slide = 18` vs `c_instr_exq1_fu_slide = 0` — all SLIDE on EXQ0

**ISU stall breakdown:**
| Stall | Count | % of stalls | Impact |
|-------|-------|------------|--------|
| `SRC_NOT_READY_VREG` | 547 | 68% | Data dependencies (VLD→VABS→VMAX→VDINTLV chain) |
| `EXQ_ISSUED_CNT_LIMIT` | 155 | 19% | EXQ depth=13 saturated — too many in-flight instructions |
| `DST_PORT_LIMIT` | 104 | 13% | Write port contention from high instruction density |
| `SRC_NOT_READY_PREG` | 81 | | Predicate chains |
| `SHQ_TO_EXQ0_ISSUE_LIMIT` | 74 | | SLIDE serialization on EXQ0 |
| `VALU_THRPUT_CFLT` | 32 | | Same-subunit throughput conflicts |

**Bottleneck: Multi-constraint.** Unlike TADD's single bottleneck, TMOV_ZZ is limited by:
1. **Data dependency chain** (68% of stalls) — the deep VLD→VABS→VMAX→VDINTLV→VCGMAX chain
2. **Register pressure** (105 cycles VREG stall) — 16 instructions with many live VREGs exhaust the 68 physical registers
3. **SLIDE serialization** — VDINTLV and VCGMAX must both go through EXQ0

**Optimization opportunities:**
- Reduce register pressure by splitting the loop body (fewer live VREGs per iteration)
- If possible, replace VDINTLV+VCGMAX with non-SLIDE alternatives to enable EXQ1 usage
- Pre-compute predicates outside the loop to remove PLT instructions from the critical path

### 10.4 ASU Overhead in Loop Bodies

The ASU runs in parallel with VEC compute. In simple loops (TADD), ASU adds `RV_SMOV` + `RV_SNOP` per iteration (2 cycles, fully hidden by the 6-cycle VEC iteration). In complex loops (TMOV_ZZ), ASU executes `RV_SADD` + `RV_SMOV` between outer loop iterations (~2-3 cycles, amortized over 8 inner iterations).

**When ASU becomes a bottleneck:** Only if the loop body has many scalar instructions relative to VEC instructions (rare), or if scalar register dependencies (`idu_sreg_stall`) block IDU dispatch. Check `c_cycle_idu_ports_stall.asu` in the PMU — for TADD this is 0, for TMOV_ZZ it's 12 cycles (negligible vs 419 busy cycles).

### 10.5 Enabling Detailed Profiling

To get the full set of profiling data (ASU dump, ISU STALL, perf PMU counters), configure the simulator:

```toml
# In 1982_cloud_config.toml [LOG] section:
file_print_level = 1          # 0=trace, 1=debug, 2=info (default). Use 1 for ASU/IDU/OOO dumps.
perf_event_log   = true       # Enables perf_pmu.log and perf_pmu_per_vf.log
```

**New log files with debug logging:**

| Log File | Content | Size @ debug |
|----------|---------|-------------|
| `core0.veccore0.rvec.ASU.dump` | ASU instruction recv/retire timing, register commits | ~90 KB |
| `core0.veccore0.rvec.IDU.dump` | IDU dispatch decisions, dispatch buffer fullness, block reasons | ~360 KB |
| `core0.veccore0.rvec.OOO.dump` | Register renaming, VREG/PREG allocation/free tracking | ~260 KB |
| `core0.veccore0.rvec.simd.isu.STALL.dump` | Per-cycle stall reasons with **exact producer dependency** (which instruction is blocking) | ~35 KB |
| `core0.veccore0.rvec.simd.isu.PERF.dump` | ISU stall reason index map + per-cycle stats | ~110 KB |
| `core0.veccore0.rvec.simd.depmgr.dump` | Dependency manager: instruction ordering, scalar register scoreboard | ~156 KB |
| `0.core0.veccore0.perf_pmu.log` | **PMU performance counters** (200+ counters covering all pipeline stages) | ~12 KB |
| `0.core0.veccore0.perf_pmu_per_vf.log` | Same PMU counters **per VF** — essential for multi-VF kernels | ~varies |
| `core0.veccore0_su_perf_summary_log` | Main scalar unit PMU (icache miss, LD hazard, branch stalls) | ~3 KB |

**Warning:** Debug logging increases simulation time ~4× (35s vs 8s for TADD 64×64). Trace level (0) can make it 10×+ slower.

---


## 12. Quick Reference Card

| Metric | fp32 | fp16 | int8 |
|--------|------|------|------|
| VREG elements | 64 | 128 | 256 |
| Peak EPC (dual-issue EXU) | 128/cyc | 256/cyc | 512/cyc |
| Peak EPC (single EXU) | 64/cyc | 128/cyc | 256/cyc |
| VLD bandwidth | 512 B/cyc | 512 B/cyc | 512 B/cyc |
| VST bandwidth | 256 B/cyc | 256 B/cyc | 256 B/cyc |
| UB size | 256 KB | 256 KB | 256 KB |
| UB banks | 16 | 16 | 16 |
| EXQ depth | 13 per queue | 13 per queue | 13 per queue |
| LDQ depth | 24 | 24 | 24 |
| SHQ depth | 58 | 58 | 58 |

| Overhead | Cycles |
|----------|--------|
| VF start+end | ~30-50 |
| SREG copy (TDE) | ~11 |
| L2 read latency | 216+ |
| DDR read latency | 330+ |
| Bank conflict (per conflict) | +1 |
| ECC RMW penalty (per unaligned store) | +3-5 |
| VGATHER2 pipeline minimum | 18 |
| VGATHER2 typical (moderate conflicts) | 27-28 |

| Unit | Cycle Counter | Independent? |
|------|---------------|-------------|
| EXU (SIMD) | `rvec_veccore0_simd_busy_cycle` | Main compute cycles |
| SFU | `rvec_veccore0_sfu_busy_cycle` | **Separate** from EXU |
| Kernel total | `kernal total ticks` | End-to-end wall time |
| System total | `system total ticks` | Including dispatch overhead |

---


## 14. Known Limitations and TODOs

- [x] **LNEXP throughput validated** — ALL LNEXP ops have throughput=4 (FP32), throughput=8 (FP16) per EXQ. Latencies: VEXP=13, VEXPDIF=15 (FP32-in)/16 (FP16-in), VDIV=16, VLN=17 cycles (start→retire). Dual-issue across EXQ0/EXQ1. LNEXP is part of EXU, not SFU.
- [x] **Core instruction latencies validated** — VADD(6), VMUL(7), VSUB(6), PLT(5), VABS(4), VSEL(5), VCMP(5), VMOV(5), VDUPS(5), VSQRT(16) confirmed from profiling.
- [x] **ASU (Auxiliary Scalar Unit) analyzed** — ASU instructions (SMOV, SNOP, SADD, SADDI, SMOVK, SEND) all have 1-cycle latency. ASU runs in parallel with VEC, limited to 1 dispatch/cycle. Dump requires `file_print_level ≤ 1`.
- [x] **VF bottleneck analysis methodology** — documented with TADD (dependency-bound) and TMOV_ZZ (multi-constraint: deps + register pressure + SLIDE serialization) examples.
- [x] **Perf PMU counters documented** — 200+ counters available with `perf_event_log = true`, covering all pipeline stages. Per-VF breakdown available.
- [x] **IPC definition corrected** — IPC counts only RVEC_EX instructions (not LD/ST/SU). Max theoretical IPC = 2.
- [x] **Physical register tracking documented** — OOO.dump (debug level) shows `preg avail` and `vreg_avail` per instruction per cycle.
- [x] **Scalar overhead model** — replaced empirical constant (910) with architectural component breakdown (block_dispatch + addr_setup + MTE_cmds + sync + DDR_first_access + teardown ≈ 881).
- [x] **Diverse kernel validation** — 14 different kernels tested, mean prediction error 4.3%.
- [x] **Flash Attention analyzed** — full debug dumps (275 files). Real bottleneck: MTE2 on AIC (55.6%), VEC compute on AIV (75.5%). PLT instructions = 40.7% of VEC. FIXP→UB 4× BW asymmetry. See [case-studies/fa-pipeline-bottleneck.md](case-studies/fa-pipeline-bottleneck.md).
- [ ] **IFU loop fusion analysis** — need to capture `simd rvec ifu` logs to document fusion behavior.
- [ ] **Bank conflict model needs validation** — run VGATHER2 with known address patterns to confirm bank group mapping under `ub_area_reduce`.
- [ ] **ECC RMW penalty measurement** — run stores at 1B, 2B, 4B alignments to quantify exact penalty.
- [ ] **SFU instruction timing** — no test case produced SFU busy cycles (sfu_busy=0 for all tested ops). SFU handles VBS32, VNCHWCONV, VMS4, UB-to-UB copy.
- [ ] **Cross-EXU bypass benefit** — `no_cross_exq_bypass = false` means WB-to-bypass forwarding works across EXQs. Need to measure actual benefit.
- [ ] **SLIDE ops precise timing** — VCADD, VCMAX, VINTLV, VDINTLV throughput/latency need dedicated tests (TMOV_ZZ shows VDINTLV latency ~10, VCGMAX ~12 from ISU trace).

