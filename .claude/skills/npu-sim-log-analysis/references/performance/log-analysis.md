# A5 Simulator Log Analysis

Guide to analyzing Ascend A5 (Ascend910_9599, codename 1982) simulator logs for performance debugging and functional verification.

## Architecture Context

Each AI Core has **1 AIC (Cube)** sub-core and **2 AIV (Vector)** sub-cores that run independently. Logs are organized per sub-core: `cubecore0` for AIC, `veccore0`/`veccore1` for the two AIVs.

To enable dump output, set `CAMODEL_LOG_PATH=<output_dir>` before running the simulator binary.

## When to Use

- Performance bottleneck identification
- Pipeline stall analysis (RVEC, CUBE, MTE, FIXP)
- PMU counter interpretation
- Cross-core communication debugging (SSBUF, event flags)
- GM buffer data extraction

## Log File Reference

### Core Log Files

| File | Sub-core | Description | Key Content |
|------|----------|-------------|-------------|
| `core0_summary_log` | All | Main summary log | `kernel_ticks`, per-unit busy cycles, completion status (`done++++`) |
| `core0.veccore0_su_perf_summary_log` | AIV0 | Vec0 scalar PMU | Scalar stalls, busy cycles, MTE2/MTE3 busy |
| `core0.veccore1_su_perf_summary_log` | AIV1 | Vec1 scalar PMU | Scalar stalls, busy cycles |
| `core0.cubecore0_su_perf_summary_log` | AIC | Cube scalar PMU | Scalar stalls, busy cycles, FIXP busy |
| `core0.ssb.wr_log.dump` | Cross-core | SSBUF write log | Vec→Cube control messages |
| `core0.ssb.rd_log.dump` | Cross-core | SSBUF read log | Cube reading Vec messages |
| `core0.biu.bwif.wr_log.dump` | BIU | BIU bus write log | GM buffer data |

### Instruction-Level Logs (require `file_print_level ≤ 1` in `1982_cloud_config.toml`)

| File | Sub-core | Description |
|------|----------|-------------|
| `core0.veccore0.instr_log.dump` | AIV0 | Instruction **retirement** log — cycle when instruction finishes (VLD data arrives, VADD retires). **VF lines include `vf_execute_time` and `vf_real_execute_time`** |
| `core0.veccore0.instr_popped_log.dump` | AIV0 | Instruction **dispatch** log — cycle when instruction enters IFU. ~7-9 cycles before retirement |
| `core0.cubecore0.instr_log.dump` | AIC | Cube instruction **retirement** log — when MMAD/FIXP/MTE1 finishes |
| `core0.cubecore0.instr_popped_log.dump` | AIC | Cube instruction **dispatch** log |

### RVEC Pipeline Dumps (AIV, require `file_print_level ≤ 1`)

| File | Unit | Key Content |
|------|------|-------------|
| `core0.veccore0.rvec.EXU.dump` | EXU0/EXU1 | Per-instruction start/retire cycle, sub-unit (ADD/MUL/LNEXP/SLIDE) |
| `core0.veccore0.rvec.ISU.dump` | ISU | Instruction issue timing, queue occupancy, **per-instruction `EXU0`/`EXU1` allocation tag on `ISU_RECV` lines** — see `architecture/a5-vector-pipeline.md` §1 "EXQ Allocation: Per-FU Round-Robin" |
| `core0.veccore0.rvec.LSU.dump` | LSU | Load/store UB access, bank conflicts |
| `core0.veccore0.rvec.GSU.dump` | GSU | Gather/scatter bank-conflict analysis |
| `core0.veccore0.rvec.ASU.dump` | ASU | Scalar unit instructions (SMOV, SADD, SNOP) |
| `core0.veccore0.rvec.IDU.dump` | IDU | Dispatch decisions, dispatch width per cycle |
| `core0.veccore0.rvec.OOO.dump` | OOO | Register renaming, `vreg_avail`/`preg_avail` per cycle |
| `core0.veccore0.rvec.simd.ifu.dump` | IFU | Fetch, hardware loops, VLOOPv2 parameters |
| `core0.veccore0.rvec.simd.isu.STALL.dump` | ISU | Stall reasons per cycle (SRC_NOT_READY, EXQ_LIMIT, etc.) |
| `core0.veccore0.rvec.simd.isu.PERF.dump` | ISU | Performance counters per issue queue |
| `core0.veccore0.rvec.simd.depmgr.dump` | DependencyMgr | RAW/WAW dependency tracking |
| `core0.veccore0.rvec.simd.idu.TRACE.dump` | IDU | Per-cycle dispatch trace |

### PMU Counters (require `perf_event_log = true`)

| File | Scope | Key Content |
|------|-------|-------------|
| `0.core0.veccore0.perf_pmu.log` | AIV0 | 200+ counters: dispatch counts, stall cycles, queue depths |
| `0.core0.veccore0.perf_pmu_per_vf.log` | AIV0 | Same counters broken down per VF block |

### AIC (Cube) Specific Logs

| File | Unit | Key Content |
|------|------|-------------|
| `core0.cubecore0.cube.dump` | CUBE | Matmul operation timing, L0A/L0B/L0C access |
| `core0.cubecore0.mte.dump` | MTE1 | L1→L0A/L0B transfer timing |
| `core0.cubecore0.fixp.dump` | FIXP | L0C→OUT/L1/UB conversion timing |
| `core0.cubecore0.ccu.dump` | CCU | Command/control unit scheduling |

### Key Performance Indicators

| Metric | Source | Description |
|--------|--------|-------------|
| `kernal total ticks` | `core0_summary_log` | End-to-end kernel wall-clock cycles (primary metric) |
| `rvec_veccore0_simd_busy_cycle` | `core0_summary_log` | EXU pipeline active cycles (ADD/MUL/LNEXP/SLIDE sub-units). Includes icache prefetch |
| `rvec_veccore0_sfu_busy_cycle` | `core0_summary_log` | SFU active cycles (VBS32/VNCHWCONV/VMS4). **Separate** from EXU |
| `mte2_veccore0_su_busy_cycle` | `core0_summary_log` | MTE2 (GM→UB for AIV) active cycles |
| `mte3_veccore0_su_busy_cycle` | `core0_summary_log` | MTE3 (UB→GM for AIV) active cycles |
| `CCU.scalar_veccore0_su_busy_cycle` | `core0_summary_log` | Scalar unit active cycles (address calc, loop control) |
| `fixp_cubecore0_busy_cycle` | `core0_summary_log` | FIXP pipe active cycles (L0C→OUT/L1/UB conversion) |
| `scalar_wait_sync_stall` | `*_su_perf_summary_log` | Sync wait cycles (`wait_flag`/`wait_intra_block`) |
| `bar_all_stall` | `*_su_perf_summary_log` | Pipeline barrier wait (inter-pipe sync) |
| `vec_payloadQ_stall` | `*_su_perf_summary_log` | Vec payload queue backpressure |
| `cube_payloadQ_stall` | `*_su_perf_summary_log` | Cube payload queue backpressure |
| `c_slot_idu_disp_rvecex` | `perf_pmu.log` | Total RVEC_EX instructions dispatched (EXU compute only) |
| `c_cycle_phy_vreg_stall` | `perf_pmu.log` | Stall cycles from physical VREG exhaustion |
| `c_cycle_shq_ex_src_bound_by_ld` | `perf_pmu.log` | Cycles where store/exec waited for load data (LD→EX dependency) |

## Problem → Log Mapping

### Performance Issues

| Problem | Check These Logs | Key Fields |
|---------|------------------|------------|
| High kernel_ticks | `*_su_perf_summary_log` | All stall counters |
| Unknown bottleneck | `*_su_perf_summary_log` | Compare stall values |
| Control overhead | `*_su_perf_summary_log` | `scalar_wait_sync_stall`, `scalar_busy` |
| Memory bottleneck | `*_su_perf_summary_log` | `MTE2 busy`, `MTE3 busy` |
| Compute bottleneck | `*_su_perf_summary_log` | `SIMD busy`, `FIXP busy` |

### Synchronization Issues

| Problem | Check These Logs | Key Fields |
|---------|------------------|------------|
| Cross-core deadlock | `ssb.wr_log.dump`, `ssb.rd_log.dump` | Message sequence |
| Barrier stall | `*_su_perf_summary_log` | `bar_all_stall` |
| Sync wait too long | `*_su_perf_summary_log` | `scalar_wait_sync_stall` |
| Producer/consumer mismatch | `ssb.wr_log.dump` vs `ssb.rd_log.dump` | Message count parity |

### Data Flow Issues

| Problem | Check These Logs | Key Fields |
|---------|------------------|------------|
| GM output incorrect | `biu.bwif.wr_log.dump` | Buffer addresses and data |
| Payload queue stall | `*_su_perf_summary_log` | `*_payloadQ_stall` |
| Buffer corruption | `biu.bwif.wr_log.dump` | Sequential write pattern |

### Timing Analysis

| Problem | Check These Logs | Key Fields |
|---------|------------------|------------|
| Instruction timing | `instr_log.dump`, `instr_popped_log.dump` | Timestamp, cycle count |
| VF block latency | `instr_log.dump` (grep VF) | `vf_execute_time`, `vf_real_execute_time` (excl. icache prefetch) |
| Pipeline overlap | `instr_log.dump` (multiple units) | Cross-unit timing |
| Critical path | `*_su_perf_summary_log` | `kernel_ticks` per subcore |

> **VF latency**: For accurate per-VF compute latency (excl. icache prefetch), use `vf_real_execute_time` from VF PUSHQ lines in `instr_log.dump`, not `simd_busy_cycle` from `core0_summary_log`. See [VF Latency Extraction](vf-latency.md).

## PMU Stall Analysis

### Common Stall Types

| Stall Type | Cause | Optimization Direction |
|------------|-------|----------------------|
| `scalar_wait_sync_stall` | `wait_intra_block` / sync primitive | Overlap with compute, reduce sync frequency |
| `bar_all_stall` | Pipeline barrier sync | Reduce cross-pipe dependencies |
| `vec_payloadQ_stall` | Vec consumer backpressure | Increase buffer sizes or reduce producer rate |
| `cube_payloadQ_stall` | Cube consumer backpressure | Balance Cube/Vec pipeline stages |
| `icache_miss` | Instruction cache miss | Code size reduction |
| `ld_hazard` | Load dependency | Schedule reordering |

### Bottleneck Pattern Analysis

Compare stall distributions between baseline and optimized versions:

```
Baseline:
  vec_payloadQ_stall: 15000  ← Primary bottleneck
  bar_all_stall: 12000
  scalar_wait_sync_stall: 0

After optimization:
  vec_payloadQ_stall: 0      ← Resolved
  bar_all_stall: 2000        ← Reduced
  scalar_wait_sync_stall: 28000  ← NEW bottleneck emerged
```

**Analysis principle:** When old bottleneck resolves, secondary stalls may become visible. Net benefit = (old stall reduction) - (new stall increase).

## Analysis Techniques

### Timeline Extraction

Use instruction logs to build timing diagram:

```bash
# Parse Cube and Vec instruction logs
python3 scripts/pipeline_log_analysis.py \
    --device-addrs build/device_addrs.toml \
    --cube-start build/core0.cubecore0.instr_popped_log.dump \
    --cube-end build/core0.cubecore0.instr_log.dump \
    --vec-start build/core0.veccore0.instr_popped_log.dump \
    --vec-end build/core0.veccore0.instr_log.dump \
    --out-csv timeline.csv
```

### GM Buffer Extraction

Parse BIU write log to extract debug buffers written to GM:

```bash
# Extract data from specific address range
python3 scripts/extract_gm_buffer.py \
    --log build/core0.biu.bwif.wr_log.dump \
    --addrs build/device_addrs.toml \
    --output debug_data.bin
```

For a standalone methodology on reconstructing source-code-aligned pipeline intervals from logs, see [Pipeline Reconstruction](pipeline-reconstruction.md).

### Cross-Core Message Analysis

Compare SSBUF write and read logs to verify message passing:

```bash
# Verify Vec→Cube message sequence
diff <(grep "Address" build/core0.ssb.wr_log.dump | awk '{print $2}') \
     <(grep "Address" build/core0.ssb.rd_log.dump | awk '{print $2}')
```

## Performance Comparison Methodology

### Baseline vs Optimized

| Metric | Baseline | Optimized | Δ% |
|--------|----------|-----------|-----|
| `kernel_ticks` | X | Y | (Y-X)/X |
| Primary stall | A | B | (B-A)/A |
| Unit busy (SIMD) | C | D | (D-C)/C |

### Cost-Benefit Analysis

```
Benefit = Compute savings + Memory savings
Overhead = New sync cost + Control logic cost

Net = Benefit - Overhead
```

**Rule of thumb:** If `scalar_wait_sync_stall` increases significantly, verify that compute savings exceed sync overhead.

## Common Issues

| Issue | Symptoms | Diagnosis | Solution |
|-------|----------|-----------|----------|
| Host code hangs post-sim | `aclrtSynchronizeStream` never returns | Simulator quirk | Parse logs directly |
| Unexpected stall pattern | Different stalls dominate | Bottleneck shift | Re-profile after each change |
| Sync deadlock | Sim never completes | SSBUF message mismatch | Verify producer/consumer parity |
| Data corruption | GM output wrong | Buffer overwrite | Check address allocation |

## Detailed Log Patterns & Interpretation

> This section documents EVERY major pattern found in simulator logs, what they mean
> architecturally, and how to use them for bottleneck analysis and debugging.

### core0_summary_log Patterns

The summary log provides the top-level performance picture. Key patterns:

```
Pattern: "kernal total ticks : <N>"
Meaning: End-to-end kernel wall-clock cycles. THE primary metric.
Analysis: Compare across runs. Lower = better. This is your optimization target.

Pattern: "rvec_veccore0_simd_busy_cycle : <N>"
Meaning: Total cycles the EXU pipeline (ADD/MUL/LNEXP/SLIDE) was active.
         Includes icache prefetch cycles — use vf_real_execute_time for pure compute.
Analysis: If simd_busy ≈ kernel_ticks → compute-bound.
          If simd_busy << kernel_ticks → stall-bound (sync, memory, or scalar).

Pattern: "rvec_veccore0_sfu_busy_cycle : <N>"
Meaning: SFU (Special Function Unit) active cycles. Separate from EXU.
         Covers VBS32, VNCHWCONV, VMS4.
Analysis: Usually small. If large, check for SFU-heavy operations.

Pattern: "mte2_veccore0_su_busy_cycle : <N>"
Meaning: MTE2 (GM→UB DMA for AIV) busy cycles.
Analysis: If large relative to kernel_ticks → memory-bound on input.

Pattern: "mte3_veccore0_su_busy_cycle : <N>"
Meaning: MTE3 (UB→GM DMA for AIV) busy cycles.
Analysis: If large relative to kernel_ticks → memory-bound on output.

Pattern: "CCU.scalar_veccore0_su_busy_cycle : <N>"
Meaning: Scalar unit busy (address calc, loop control, parameter setup).
Analysis: Should be <10% of kernel_ticks. If high, reduce scalar ops (use POST_UPDATE).

Pattern: "fixp_cubecore0_busy_cycle : <N>"
Meaning: FIXP pipe (L0C→OUT/L1/UB conversion) busy on cube core.
Analysis: If fixp > cube_compute, FIXP is bottleneck (reduce type conversions).
```

### *_su_perf_summary_log Patterns

Scalar Unit Performance summary — critical for identifying stall sources:

```
Pattern: "scalar_wait_sync_stall : <N>"
Meaning: Cycles waiting on sync primitives (wait_flag, wait_intra_block).
         The scalar unit is idle, blocking all pipes.
Analysis: If this dominates → pipeline balance issue. Overlap compute with waits.
          Common when AIC and AIV are imbalanced.

Pattern: "bar_all_stall : <N>"
Meaning: Cycles waiting on pipeline barrier (cross-pipe synchronization).
         All pipes must reach the barrier before any proceeds.
Analysis: Indicates cross-pipe dependencies. Reduce barrier frequency or
          pipeline depth. Check if AIC finishes much faster/slower than AIV.

Pattern: "vec_payloadQ_stall : <N>"
Meaning: Vec payload queue backpressure — vec is producing faster than consumer.
Analysis: Usually means AIV is faster than AIC on the current iteration.
          Consider slowing AIV or increasing AIC pipeline depth.

Pattern: "cube_payloadQ_stall : <N>"
Meaning: Cube payload queue backpressure — cube producing faster than consumer.
Analysis: AIV needs to consume cube output faster.

Pattern: "icache_miss : <N>"
Meaning: Instruction cache miss count. A5 has 32KB icache.
Analysis: If >0, fused code is too large. Consider:
          - Reducing unroll factor
          - Splitting into smaller VFs
          - Using hardware loops (VLOOPv2) for compact encoding

Pattern: "MTE2 busy : <N>", "MTE3 busy : <N>"
Meaning: DMA engine busy cycles for GM↔UB transfers.
Analysis: If MTE busy >> SIMD busy → memory-bound kernel.
```

### perf_pmu.log Key Counters

200+ counters available. The most important for fusion analysis:

```
Pattern: "c_slot_idu_disp_rvecex : <N>"
Meaning: Total RVEC_EX (vector compute) instructions dispatched.
Analysis: Divide by kernel_ticks = actual IPC.
          Compare vs theoretical max IPC from roofline.

Pattern: "c_cycle_phy_vreg_stall : <N>"
Meaning: Cycles stalled because no physical VREG available for renaming.
Analysis: If >500 cycles → register pressure issue. Reduce live registers.
          Common in heavily fused loops with high unroll factor.

Pattern: "c_cycle_shq_ex_src_bound_by_ld : <N>"
Meaning: Cycles where store/execute waited for load data (RAW hazard on LD→EX).
Analysis: Long load latency is on critical path. Reorder instructions to
          hide load latency (put computes between load and first use).

Pattern: "c_cycle_rvec_add_busy : <N>"
Meaning: Cycles the ADD sub-unit was occupied.
Analysis: Part of FU utilization breakdown. Compare with MUL/LNEXP/SLIDE.

Pattern: "c_cycle_rvec_mul_busy : <N>"
Meaning: Cycles the MUL sub-unit was occupied.

Pattern: "c_cycle_rvec_lnexp_busy : <N>"
Meaning: Cycles the LNEXP sub-unit was occupied.
Analysis: If this dominates → LNEXP-bound. ALL LNEXP instructions (vexp, vexpdif,
          vdiv, etc.) have thpt=4 FP32, thpt=8 FP16. vexp and vexpdif have identical
          throughput — the only saving from vexpdif is fewer total instructions (saves 1
          vsub/row). Reducing LNEXP ops per iteration is the only mitigation.

Pattern: "c_cycle_rvec_slide_busy : <N>"
Meaning: Cycles the SLIDE sub-unit was occupied (EXQ0-only, no dual-issue).
Analysis: If this dominates → SLIDE-bound. Consider DN format (element-wise
          reduce) instead of ND format (cross-lane reduce).
```

### perf_pmu_per_vf.log Patterns

Same counters as perf_pmu.log, but broken down per VF block:

```
Pattern: "VF <id> : c_cycle_total : <N>"
Meaning: Total cycles for this VF (includes entry/exit overhead).
Analysis: Identify the hottest VF. Compare VF cycles to total kernel_ticks.
          If one VF >> others → focus optimization there.

Pattern: "VF <id> : c_slot_idu_disp_rvecex : <N>"
Meaning: Compute instructions in this specific VF.
Analysis: VF-level IPC = disp_rvecex / c_cycle_total for that VF.
```

### instr_log.dump VF Timing Patterns

```
Pattern: "[info] [<cycle>] ... PUSHQ ... vf_execute_time=<T1> vf_real_execute_time=<T2>"
Meaning: VF block completed at <cycle>.
         vf_execute_time = total cycles including icache prefetch
         vf_real_execute_time = pure compute cycles (excludes icache)
Analysis: Use vf_real_execute_time for accurate per-VF latency.
          If vf_execute_time >> vf_real_execute_time → icache miss overhead.

Pattern: "[info] [<cycle>] (PC: 0x<addr>) MTE2 : ... MOV_SRC_TO_DST_ALIGNv2"
Meaning: DMA operation issued at <cycle>. XM field encodes stride.
Analysis: Decode XM field for stride: bits[47:32] = dst_stride, bits[15:0] = repeat.
          Verify stride matches expected tile layout.

Pattern: "[info] [<cycle>] (PC: 0x<addr>) RVEC : ... RV_VLDS ... dist:DINTLV"
Meaning: Deinterleaved load — loads two registers from consecutive elements.
Meaning: Deinterleave load — loads two registers from consecutive elements.
Analysis: Verify dist mode matches intended access pattern.

Pattern: "[info] [<cycle>] (PC: 0x<addr>) RVEC..."   (every vector line is stamped at RETIRE)
Meaning: The stamps are a global simulation tick, not the vector core's clock. In the fast model the vector
         core's logs are empty for whole tick ranges (2026-11-26, streaming loop of pto-vmi
         `AntiMxQuantDintlvB8Vf` f16: the last 6 ticks of every 16 and the 102 ticks before each 0x100
         boundary; EXU ops that straddle them print latency 108 instead of 6). `vf_real_execute_time` and
         the `simd_busy` counters exclude those ranges.
Analysis: Never turn a tick span into cycles. For the SHARE of a stage inside one VF, count the ticks that
          carry a vector retirement; the VF's SIMD cycles run 5–18 % above that count (5 kernels).
```

### rvec.EXU.dump Patterns

Per-instruction execution timing on the vector compute units:

```
Pattern: "cycle=<C> EXQ0 START op=VADD dst=V<n> ..."
Meaning: ADD instruction started on EXQ0 at cycle C.
Analysis: Track consecutive START entries to detect pipeline bubbles.
          If gap between consecutive ops on same FU > throughput → stall.

Pattern: "cycle=<C> EXQ1 START op=VMULS dst=V<n> ..."
Meaning: MUL instruction on EXQ1 — dual-issuing with ADD on EXQ0.
Analysis: Verify dual-issue is happening. If all ops on same EXQ → scheduling issue.

Pattern: "cycle=<C> EXQ0 RETIRE op=VEXP dst=V<n> latency=<L>"
Meaning: LNEXP instruction retired after L cycles.
Analysis: Verify latency matches expected (vexp FP32: latency=13cyc, thpt=4;
          vexpdif FP32-in: latency=15cyc, thpt=4; vexpdif FP16-in: latency=16cyc,
          thpt=4; vdiv FP32: latency=16cyc, thpt=4; FP16 vexp/vdiv: thpt=8).
```

### rvec.simd.isu.STALL.dump Patterns

Per-cycle stall reasons — the most granular view of why the pipeline is stalled:

```
Pattern: "cycle=<C> STALL reason=SRC_NOT_READY reg=V<n>"
Meaning: RAW hazard — instruction cannot issue because source register V<n>
         is not yet written by a prior instruction.
Analysis: The producer of V<n> has high latency. Reorder to put independent
          instructions between producer and consumer.

Pattern: "cycle=<C> STALL reason=EXQ_LIMIT"
Meaning: Both EXQ0 and EXQ1 are busy — cannot issue.
Analysis: Compute-bound at this point. Need different FU or reduce ops/iter.

Pattern: "cycle=<C> STALL reason=PHY_VREG_EXHAUST"
Meaning: No physical vector registers available for renaming.
Analysis: Too many registers live simultaneously. Reduce register pressure
          by consuming results sooner or splitting the loop.

Pattern: "cycle=<C> STALL reason=LSU_BUSY"
Meaning: Load/store unit cannot accept more operations.
Analysis: Memory-bound at this cycle. Reduce loads/stores per iteration
          or use different access patterns.

Pattern: "cycle=<C> STALL reason=PREG_EXHAUST"  
Meaning: Predicate register file exhausted.
Analysis: Too many live predicates. Reuse predicates or restructure conditions.
```

### rvec.OOO.dump Patterns

Out-of-order rename stage — register pressure visibility:

```
Pattern: "cycle=<C> vreg_avail=<N> preg_avail=<M>"
Meaning: At cycle C, N physical vector registers and M predicate registers are free.
Analysis: If vreg_avail drops to 0 → phy_vreg_stall imminent.
          If preg_avail drops to 0 → preg exhaustion.
          Track minimum values to find pressure peaks.

Pattern: "cycle=<C> RENAME dst=V<logical> -> P<physical>"
Meaning: Logical register V<n> mapped to physical register P<m>.
Analysis: Track rename density — if renames stop, OOO window is full.
```

### rvec.LSU.dump Patterns

Load/store unit — UB access patterns:

```
Pattern: "cycle=<C> VLD addr=0x<UB_addr> size=<bytes> bank=<B>"
Meaning: Load from UB address, accessing bank B.
Analysis: Check for bank conflicts — two accesses to same bank in same cycle
          cause a 1-cycle stall. Look for repeated bank values.

Pattern: "cycle=<C> VST addr=0x<UB_addr> size=<bytes> bank=<B>"
Meaning: Store to UB address, bank B.
Analysis: Store port is typically 1/cycle. If store-bound, reduce stores.

Pattern: "cycle=<C> BANK_CONFLICT bank=<B> stall=1"
Meaning: Bank conflict detected — 1 cycle penalty.
Analysis: If frequent → adjust UB layout to avoid bank conflicts.
          UB has 32 banks with 32B interleaving.
```

### rvec.simd.depmgr.dump Patterns

Dependency tracking — RAW/WAW hazards:

```
Pattern: "cycle=<C> RAW V<n> producer=ID<P> consumer=ID<Q> latency_remaining=<L>"
Meaning: Instruction Q depends on instruction P via register V<n>,
         and must wait L more cycles.
Analysis: High latency_remaining values indicate producer was a slow instruction
          (e.g., VLD has ~7 cycle latency, VEXP has 9 cycles).

Pattern: "cycle=<C> WAW V<n> writer1=ID<P> writer2=ID<Q>"
Meaning: Two instructions writing to same logical register — ordering constraint.
Analysis: Usually benign (OOO handles it), but if frequent with same register,
          indicates register naming pressure.
```

### Cross-Core Logs (SSBUF, Event Flags)

```
Pattern in ssb.wr_log.dump: "[info] [<cycle>] Write: addr=0x<A> data=0x<D>"
Meaning: Vector core wrote control message to SSBUF at cycle.
Analysis: Should have matching read in ssb.rd_log.dump. If write exists but
          no corresponding read → deadlock or timing issue.

Pattern in ssb.rd_log.dump: "[info] [<cycle>] Read: addr=0x<A> data=0x<D>"
Meaning: Cube core read control message from SSBUF at cycle.
Analysis: Cycle difference between write and read = cross-core latency.
          Large gaps indicate pipeline imbalance.
```

### UB Access Logs (ub.rd_log.dump / ub.wr_log.dump)

```
Pattern: "[info] [<cycle>] RD addr=0x<A> len=<L> src=<UNIT>"
Meaning: UB read of L bytes from address A, requested by UNIT (VEC/MTE/CUBE).
Analysis: Track access patterns for bank conflicts and verify tile layouts.
          Consecutive reads to addresses with same (addr>>5)&31 = bank conflict.

Pattern: "[info] [<cycle>] WR addr=0x<A> len=<L> dst=<UNIT>"  
Meaning: UB write of L bytes to address A, written by UNIT.
Analysis: Verify write addresses match expected output layout.
          Check for UB overwrites (two writes to same region without intervening read).
```

### Holistic Bottleneck Analysis Methodology

> The key insight from deep analysis (see `flash_atten_mxfp8/fa-mxfp8-dn-softmax-fusion.md`
> §26): **SU PMU counters (scalar side) and RVEC PMU counters (vector side) measure
> DIFFERENT pipes.** Never combine them into a single narrative without acknowledging
> which pipe each counter belongs to.

**Analysis priority order:**

1. **Start with `core0_summary_log`** — identify the long-pole sub-core
2. **Read `*_su_perf_summary_log`** — identify dominant stall (sync? compute? memory?)
3. **If compute-bound**: Read `perf_pmu.log` for FU breakdown (`c_cycle_rvec_*_busy`)
4. **If stall-bound**: Read `rvec.simd.isu.STALL.dump` for specific stall reasons
5. **If memory-bound**: Read `rvec.LSU.dump` for bank conflicts, access patterns
6. **Zoom into hot VF**: Use `perf_pmu_per_vf.log` + `instr_log.dump` (vf_real_execute_time)
7. **Per-instruction**: `rvec.EXU.dump` for pipeline bubbles, `rvec.OOO.dump` for reg pressure
8. **Cross-core**: Only when system-level bottleneck is sync (bar_all or wait_sync)

**Concise analysis template:**

```
System bottleneck: [veccore0 | cubecore0 | balanced]
  Evidence: kernel_ticks = {vec0: X, cube: Y}
Pipe bottleneck: [compute | sync | memory | scalar]
  Evidence: {dominant stall counter} = Z cycles (Z/kernel_ticks = W%)
VF bottleneck: VF <id> = N cycles (N/kernel_ticks = P%)
Root cause: [specific architectural limitation]
  Evidence: {specific log pattern from Level 4 analysis}
Fix direction: [what to change and why]
```

---

## Cube Core Data Format Analysis

When debugging MXFP8 matmul correctness (e.g., PV matmul in FlashAttention), the cube core logs reveal the exact data format at each memory level.

### Key Cube Core Logs for Data Format Debugging

| Log | Content | Format Insight |
|-----|---------|----------------|
| `core0.cubecore0.l0amx.wr_log.dump` | Raw bytes written to L0A/L0B | Verifies scale (E8M0) and data (FP8) byte ordering in cube input |
| `core0.cubecore0.cube.dump` | MMAD/MMAD_MX operations with addresses | Shows L0A/L0B/L0C start addresses and operation parameters |
| `core0.cubecore0.mte.dump` | L1→L0A/L0B DMA (TEXTRACT result) | Shows `load_cbuf_to_ca`/`load_cbuf_to_cb` operations with addresses and strides |
| `core0.cubecore0.instr_log.dump` | Instruction-level cube timing | TLOAD/TEXTRACT/TMATMUL sequencing |

### L1 Data Layout (Mat Tiles)

Mat tiles in L1 use fractal (NZ-like) layout. The BLayout and SLayout determine the fractal organization:

- **BLayout::RowMajor + SLayout::ColMajor**: Data stored in 16×16 fractal blocks, columns are the "fast" inner dimension within blocks, blocks are arranged column-group-first.
- **BLayout::ColMajor + SLayout::RowMajor**: Columns first at the outer level, rows fast within fractal blocks.

The `TLOAD` instruction converts from GM format (ND/DN/NZ) to L1 fractal format. The exact conversion depends on the `Layout::` tag in the GlobalTensor.

### TEXTRACT Paths (L1 → L0A/L0B)

`TEXTRACT` moves data from L1 Mat tile to L0A (Left) or L0B (Right). The implementation dispatches based on source/destination SFractal match:

| Source (Mat) | Destination | SFractal Match | Path | Effect |
|---|---|---|---|---|
| RowMajor/ColMajor | Left (ColMajor/RowMajor) | No | `TExtractToATransCompact` | Transpose + repack |
| ColMajor/RowMajor | Left (ColMajor/RowMajor) | Yes | `TExtractToACompact` | Direct repack |
| RowMajor/RowMajor | ScaleLeft | Yes | `TExtractToAmx` | Scale-specific path |

For 1-byte types (FP8), `sizeof(DType)==1` forces `TExtractToATransCompact` regardless.

### Scale Data Format (MXFP8)

Scale tiles use ZZ (zig-zag) layout in L1. ZZ organizes `[M, N/32]` exponents into `[R_b, P, 16, 2]` blocks where:
- R_b = M/16 (16-row blocks)
- P = (N/32)/2 (column-group pairs)
- Inner `[16, 2]` = 32 bytes consumed contiguously by MMAD_MX

The `TMOV ND→ZZ` (3-arg TMOV with tmp buffer) converts ND-ordered `[row][col_grp]` scale data to ZZ format. Source MUST be in ND (row-major) order.

### Debugging MXFP8 Scale Format Mismatches

**Critical principle**: MX scale groups are determined by the **FP8 data layout**,
not the scale layout. Reformatting scales while keeping data in a different layout
creates a hardware-level mismatch even if software comparison passes.

When PV matmul fails but P tile passes (`p=OK, pv=FAIL`):

1. **The P check uses software index arithmetic** — it pairs data↔scale manually
   and does NOT validate hardware-level L0A/L0AMX pairing
2. **Check data↔scale consistency**: FP8 data layout and scale layout must use the
   same MX group alignment (both ND or both DN)
3. **Check TileMatPData BLayout**: Must match data layout (ColMajor for DN, RowMajor for ND)
4. **Check TMOV input**: `TMovNdTo2Zz` requires `[row][chunk]` (ND) order source
5. **Parse L0AMX log**: Compare scale bytes in `l0amx.wr_log.dump` against expected values

**DN vs ND MX groups**:
- ND data: 32 consecutive bytes = 32 columns → MX groups along K (reduction) ✓
- DN data: 32 consecutive bytes = 32 rows → MX groups along M (output dimension)
- DN data with ND scales → cube mismatch → pv=FAIL even with p=OK

See `flash_atten_mxfp8/DN_MXFP8_DATA_FLOW.md` for the complete data flow reference.

## Related

- → [Flash Attention Deep Analysis](case-studies/fa-pipeline-bottleneck.md) — full AIC/AIV pipeline analysis with 275 dump files
- → [Softmax Fusion Analysis](case-studies/fa-softmax-fusion.md) — fused vs unfused softmax comparison
- → [A5 Core Architecture](../architecture/a5-core.md) — AI Core (AIC+AIV), memory hierarchy, MTE bandwidths
- → [Vector Pipeline Model](../architecture/a5-vector-pipeline.md) — pipeline stages, instruction table
- → [Performance Prediction](prediction.md) — cycle estimation, bottleneck analysis
- → [VF Latency Extraction](vf-latency.md) — per-VF timing from pop/retired logs
- → [ISA Reference](../architecture/isa-reference.md) — instruction mnemonics from rvec_pv.dump
- → [NPU Simulator Testing](../pto-isa/testing/npu-sim.md)
- → [Testcase Debugger Workflow](../workflows/debugger.md)
- → [A5 Verification Plan](../pto-isa/verification/a5_verification_plan.md)
