# Performance Analysis & Modeling

Methodologies for predicting, measuring, and analyzing NPU kernel performance.
Covers msprof simulator profiling, cycle estimation, PMU log analysis, pipeline reconstruction, and real-world case studies.

**Architectures covered**: A5 (NPU_ARCH 3101) and **A6 (DavidV121, NPU_ARCH 9201)** — see
[A6 Analysis](a6-analysis.md) for the A6-specific roofline model and case inventory.

**Analysis Flow**: msprof Profiling → Log Analysis → Pipeline Reconstruction → Bottleneck Identification → Case Study Comparison

---

## Quick Start by Agent Type

### Performance Agent — "Why is my kernel slow?"
1. [msprof Profiling](msprof-simulator-profiling.md) — Profile a kernel with `msprof op simulator` (A3/A5, generates trace.json, _instr_exe.csv, summary_log)
2. [Log Analysis](log-analysis.md) — Identify bottleneck from PMU counters and dump files
3. [Prediction](prediction.md) — Estimate expected cycles, compare with actual
4. [Case Studies](case-studies/INDEX.md) — Compare with analyzed kernels (FA, TADD, softmax fusion)
5. **A6?** → [A6 Analysis](a6-analysis.md) — A6 3-EXU roofline model + case inventory
6. **Which lowering / unroll / layout to build?** → [lowering-search/SKILL.md](lowering-search/SKILL.md) — measured weights per arch × workload bin, the best few candidates within 33 %, measure-and-update

### Architecture Agent — "I need performance data for my model"
1. [Validated Results](validated-results.md) — 14+ kernel profiling results with 4.3% mean error
2. [Prediction](prediction.md) §8.3 — Bottleneck decision tree
3. **A6?** → [A6 Analysis](a6-analysis.md) §1-§2 — A6 roofline + latency/throughput changes
4. → [architecture/](../architecture/INDEX.md) for hardware specs (A5 + A6)

### Debug Agent — "I need to understand timing"
1. [VF Latency](vf-latency.md) — Per-VF compute latency (excluding icache overhead)
2. [Pipeline Reconstruction](pipeline-reconstruction.md) — Map logs to source-code stages
3. [Log Analysis](log-analysis.md) — Enable and interpret debug dumps

### Measurement Agent — "I need to collect data"
1. [msprof Profiling](msprof-simulator-profiling.md) — Run `msprof op simulator` to generate profiling data
2. → [measurement/](../measurement/INDEX.md) for throughput measurement workflows
3. [Log Analysis](log-analysis.md) — Enable dumps: `export CAMODEL_LOG_PATH=/output/dir`
4. [VF Latency](vf-latency.md) — Extract per-VF timing

---

## Files

### [A6 Analysis](a6-analysis.md) ⭐ NEW
**Purpose**: A6 (DavidV121) performance modeling — 3-EXU roofline model, case inventory, bottleneck decision tree

**Use when**:
- Predicting A6 kernel performance (3-EXU model: EXU0/EXU1 + EXU2/LNQ)
- Understanding how A5 reduce instructions lower to 2 A6 v2 instructions on different units (cross-unit pipelining)
- Looking up A6 latency/throughput changes vs A5
- Running A6 cases on the `dav_9201` camodel simulator
- Identifying A6-specific bottlenecks (MX matmul load BW, EXU2/LNQ saturation, ICache 8KB)

**Key content**:
- A6 roofline: `EXU_cyc_A6 = max(EXQ_group, EXU2_group)` — two parallel unit groups
- Compiler lowering: A5 reduce → group-reduce v2 (ADD_CONV/EXQ) + cascade/pack v2 (SLIDE/LNQ) — cross-unit
- A6 case inventory: fa4_hif4, 11 unit tests, 3 CCE kernels
- Bottleneck decision tree adapted for 3-EXU model

**Cross-references**:
- → [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) for A6 latency table
- → [a5-vs-a6.md](../architecture/a5-vs-a6.md) §5-§6 for latency/throughput diff + compiler lowering
- → [a6-case-writing-notes.md](../case-writing/a6-case-writing-notes.md) for A6 reduce patterns

---

### [Lowering Search](lowering-search/SKILL.md) ⭐ NEW
**Purpose**: candidate search for kernel lowering and register-layout decisions, driven by **measured** weights per architecture (A5 / A6) and per workload bin — the merge-mode exploration (4 convert+pack spellings × 5 workload densities × 4 unrolls, 80 A6 + 40 A5 cells) formalized into a repeatable process, plus group broadcast, reduce split, fp4/fp8 layout round trips and the MSD residual-layout routes (`npu_synth` DAG search)

**Use when**:
- A convert, pack, broadcast, reduce, layout or fusion step has several legal spellings and you need to know **which ones to implement**
- Choosing an unroll factor, a store dist mode, a scale-broadcast mechanism, or where a residual lives in registers
- You measured variants and want them scored against the prediction and kept in the weight table
- You need "which candidates should perform best for this architecture and this workload", per bin

**Key content**:
- The 8-step search: frame → DAG features (chain depth, instrs per queue, live ranges) → workload bin → estimate (measured / interp / DP-anchored) → **shortlist = every candidate within 33 % of the best, ≤ 4, ≥ 2** → implement as variants → verify (one toolchain, one box, golden first) → document + update weights
- `weights.csv` (266 measured cells, transcribed with stack + box labels) · per-bin picks and the fixed picks' expected regression (A6 ≈ +1 %; A5 = s2·U1 at every W)
- DP calibration: 4/5 top-1 on the A6 grid, but it ranks the W=4 optimum 13/16 — the grid picks, the DP only anchors
- Scripts: `lowering_rank.py`, `update_weights.py` (append / residuals / bins), `dag_features.py`, `measure_variants.py`; tests pin every measured shortlist
- Hazards where the sources disagree ("A5 always s2 at U=4" is wrong; no EXQ:LNQ ratio target; the cliff is arch-VREG live-range overlap)

**Cross-references**:
- → [lowering-search/search-method.md](lowering-search/search-method.md) for the process and worked examples
- → [lowering-search/candidates.md](lowering-search/candidates.md) for the shortlists
- → [convert-patterns.md](../case-writing/convert-patterns.md) Part II for the spellings; [prediction.md](prediction.md) for roofline bounds

---

### [Log Analysis](log-analysis.md)
**Purpose**: Analyze Ascend A5 simulator logs for performance debugging and functional verification

**Use when**:
- Investigating performance bottlenecks from `core0_summary_log`
- Pipeline stall analysis (RVEC, CUBE, MTE, FIXP)
- PMU counter interpretation (200+ counters per sub-core)
- Cross-core communication debugging via SSBUF logs
- GM buffer data extraction from BIU write log
- Enabling dump output: set `CAMODEL_LOG_PATH=/output/dir`

**Key content**:

#### Log File Reference
| File | Purpose |
|------|---------|
| `core0_summary_log` | Main summary with kernel_ticks |
| `core0.veccore{0,1}_su_perf_summary_log` | Vec PMU counters |
| `core0.cubecore0_su_perf_summary_log` | Cube PMU counters |
| `core0.ssb.{wr,rd}_log.dump` | SSBUF write/read logs |
| `core0.biu.bwif.wr_log.dump` | BIU bus write log |
| `core0.*.instr_log.dump` | Instruction completion |
| `core0.*.instr_popped_log.dump` | Instruction dispatch |

**Cross-references**:
- → [architecture/a5-core.md](../architecture/a5-core.md) for memory hierarchy context
- → [architecture/isa-reference.md](../architecture/isa-reference.md) for instruction mnemonics

---

### [UB Grant Analysis](ub-grant-analysis.md)
**Purpose**: Analyze UB utilization from `*.ub.dump` using `[UB_GRANT_STATS]` records

**Use when**:
- Verifying whether UB is a true bottleneck
- Splitting UB traffic by RD/WR and source (`VEC_LSU_*`, `MTE_*`)
- Estimating UB active-cycle ratio and per-cycle transfer intensity
- Correlating `req_id` with `rvec.LSU.dump` and `instr_popped_log.dump`

**Key content**:
- Field-level parsing rules for `[UB_GRANT_STATS]`
- Core metrics: span, active ratio, bytes by direction/source
- Interpretation heuristics: UB saturation vs sync/dependency bottleneck
- Reusable reporting template for performance review

---

### [EXU IPC Analysis](exu-ipc-analysis.md)
**Purpose**: Compute per-VF IPC from `rvec.EXU.dump` and `vf_real_execute_time`

**Use when**:
- Evaluating whether a VF is compute-dense or sync/control-heavy
- Ranking VF phases by IPC and EXU active ratio
- Checking EXU0/EXU1 usage balance and top EXU instruction mix
- Building a merged VF table with EXU + UB utilization

**Key content**:
- `EXU` PERF line parsing (`cycle`, `instr_name`, `exu_id`)
- VF window mapping from `PUSHQ VF` lines in `instr_log.dump`
- IPC formula: `EXU event count / vf_real_execute_time`
- Interpretation rules for high/low IPC and EXU-vs-UB behavior

---

### [VF to PTO-ISA Mapping with IPC and UB](vf-pto-isa-ipc-ub-mapping.md)
**Purpose**: Build a stage-level table linking VF signatures to PTO-ISA semantics with IPC and VF-local UB utilization

**Use when**:
- Explaining performance by VF stage rather than kernel-global counters
- Mapping `VF addr/instr_num` to source PTO-ISA stages (`TRELU`, `TCOLSUM`, TopK phases, etc.)
- Producing one table containing `VF ↔ PTO-ISA ↔ IPC ↔ UB`

**Key content**:
- VF window extraction from `PUSHQ VF` + EXU event assignment
- Stage mapping via **implementation-first** EXU->PTO-ISA correspondence (`include/pto/npu/a5`) plus `PC/vloop_pc` context
- IPC definition per VF: `EXU events / vf_real_execute_time`
- **Mandatory VF UB rule**: count only `VEC_*` UB grants inside VF windows (exclude `MTE_*`)

---

### [Performance Prediction](prediction.md)
**Purpose**: Predict latency and throughput of vector benchmarks before running them on the simulator

**Use when**:
- Estimating cycle counts for a vector kernel before simulation
- Understanding which pipeline stage is the bottleneck (EXU, LSU, MTE, UB bank conflicts)
- Analyzing dual-issue potential and sub-unit contention
- Predicting UB bank conflict rates from address patterns
- Understanding ECC read-modify-write penalties for unaligned stores

**Key content**:
- Roofline model with EXU/LSU/MTE/UB ceilings
- Per-iteration cycle formula: `max(exu, lsu, mte, ub_conflict) + loop_overhead`
- Bottleneck decision tree (§8.3)
- Common patterns with expected performance (§8.4)
- VF-level analysis methodology (§10)
- Quick reference card (§12)

**Companion tool**: [`predictor.py`](predictor.py)
```bash
python3 predictor.py --compare tadd tmul texp tdiv tgather
python3 predictor.py --diverse   # validate against 14 kernels
python3 predictor.py --instructions  # list all known instructions
```

**Cross-references**:
- → [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.3 for throughput/latency table
- → [Validated Results](validated-results.md) for ground-truth comparison

---

### [Validated Results](validated-results.md)
**Purpose**: Ground-truth profiling data for predictor validation

**Use when**:
- Comparing predicted vs actual cycle counts
- Setting up the A5 simulator environment
- Looking up config file or log file reference

**Key content**:
- 14+ kernel profiling results (April 2026)
- Predictor validation: 4.3% mean error
- Environment setup: `source cann/set_env.sh`
- Config file reference: `1982_cloud_config.toml`

---

### [VF Latency Extraction](vf-latency.md)
**Purpose**: Extract accurate per-VF-block cycle latency from instruction pop and retired logs

**Use when**:
- You need per-VF-block compute latency (not kernel-aggregate `simd_busy_cycle`)
- You want to exclude icache prefetch time from your latency measurement
- Comparing predicted vs actual VF cycle counts for a performance model
- A multi-VF kernel has different latencies per VF block (e.g. FlashAttention)

**Key insight**: `rvec_veccore0_simd_busy_cycle` from `core0_summary_log` includes icache prefetch overhead (~6% for FA). Use `vf_real_execute_time` from VF PUSHQ lines instead.

**Key fields**:
- `vf_execute_time`: total pop→retire latency (includes icache prefetch)
- `vf_real_execute_time`: actual rvec compute time (excludes icache prefetch)
- `icache_overhead = vf_execute_time - vf_real_execute_time`

---

### [VGATHER2 Latency Model](vgather2-latency-model.md) ⭐ NEW
**Purpose**: Predict VGATHER2 (gather-load) SIMD latency from an index pattern, with
explicit UB bank-conflict modeling for both A5 and A6.

**Use when**:
- A kernel uses `vgather2`/`vgather2_bc` and you need a latency estimate before simulating
- Porting an A5 gather kernel to A6 and checking whether the bank layout creates new conflicts
- Estimating gather throughput for random/strided index patterns

**Key insight**: A5 and A6 have the **same fixed pipeline** (front-end + UB read +
writeback sum to the same 16 cycles), so the entire A5-vs-A6 latency difference lives in
the **bank-conflict beat count** `B_total` — and A6's coarser 8-bank/16 B layout (vs A5's
16-bank/8 B) makes irregular gathers ~25% slower. Closed form: **`Latency ≈ B_total + 16`
cycles**, where `B_total = max bank's distinct-128 B-row count` (summed over uops).

**Key facts**:
- A6: 8 banks × 16 B; A5: 16 banks × 8 B (both 128 B rows) → conflict = same bank ∧ different row
- `.b16`/`.b8`: 2 uops of 64 addresses; `.b32`/`VGATHER2_BC`: 1 effective uop
- Same-bank-same-row **coalesces free**; only same-bank-different-row costs a beat

---

### [Pipeline Reconstruction](pipeline-reconstruction.md)
**Purpose**: Reconstruct source-code-aligned pipeline intervals from large simulator logs

**Use when**:
- Mapping raw instruction logs back to source code stages
- Deciding whether intervals should be compute-body or sync-bounded
- Separating real compute from sync overhead
- Assigning cross-core events to logical tiles
- Explaining overlaps or missing end markers

**Core principles**:

#### Body vs Envelope
- **Body** = dense arithmetic region (real compute work)
- **Envelope** = sync-bounded region (wait, handoff, publish)
- Use body for "how much compute?", envelope for "when was it active?"

#### Evidence Hierarchy
1. Real compute instructions on owning pipe (highest trust)
2. Semantic sync events
3. Structured fallback anchors
4. Last-resort inferred duration

#### Issue Time vs Completion Time
- `instr_popped_log.dump` = when instruction was dispatched
- `instr_log.dump` = when instruction completed (use for stage boundaries)

**PMU validation counters**:
- `kernel_ticks` — confirms end-to-end timeline
- `scalar_wait_sync_stall` — supports sync blocking claims
- `vec/cube_payloadQ_stall` — explains sparse instruction patterns

---

### [Case Studies](case-studies/INDEX.md)

| Study | Key Finding |
|-------|-------------|
| [FA Pipeline Bottleneck](case-studies/fa-pipeline-bottleneck.md) | AIC: MTE2 at 55.6%, AIV: SIMD at 75.5%, FIXP 4× BW asymmetry |
| [FA Softmax Fusion](case-studies/fa-softmax-fusion.md) | Fusion: SIMD -66%, UB traffic -70%, end-to-end -16% |
| [TADD Benchmark Sweep](case-studies/tadd-benchmark-sweep.md) | All MTE2-bound; flat layout: 2 cyc/iter vs nested: 6 |

---

## Problem → Log Mapping

Quick reference for which logs to check for specific issues:

| Problem | Primary Logs | Key Counters |
|---------|-------------|-------------|
| High kernel_ticks | `core0_summary_log`, `*_su_perf_summary_log` | `kernel_ticks`, `system total ticks` |
| Control overhead | `core0_summary_log` | `scalar_wait_sync_stall`, `CCU.scalar_cubecore0_su_busy_cycle` |
| Memory bottleneck | `*_su_perf_summary_log` | `mte2_*_su_busy_cycle`, `mte3_*_su_busy_cycle` |
| Compute bottleneck | `*_su_perf_summary_log` | `rvec_veccore0_simd_busy_cycle`, `fixp_cubecore0_busy_cycle` |
| Payload queue stall | `*_su_perf_summary_log` | `vec_payloadQ_stall`, `cube_payloadQ_stall` |
| Cross-core deadlock | `core0.ssb.{wr,rd}_log.dump` | `bar_all_stall` |
| GM output incorrect | `core0.biu.bwif.wr_log.dump` | N/A (trace addresses/data) |
| Icache overhead | VF PUSHQ in `instr_log.dump` | `vf_execute_time - vf_real_execute_time` |

## Log Extraction Commands

```bash
# PMU stall comparison
grep "scalar_wait_sync_stall" build/*_su_perf_summary_log

# SSBUF message sequence
grep "Address" build/core0.ssb.wr_log.dump | head -20

# Timeline extraction
python3 scripts/pipeline_log_analysis.py \
    --device-addrs build/device_addrs.toml \
    --cube-start build/core0.cubecore0.instr_popped_log.dump \
    --cube-end build/core0.cubecore0.instr_log.dump \
    --out-csv timeline.csv

# Per-VF latency extraction
grep "VF PUSHQ" build/core0.veccore0.instr_log.dump | \
    awk '{for(i=1;i<=NF;i++) if($i ~ /vf_real_execute_time/) print $(i+1)}'

# Enable full debug dumps (275+ file types)
export CAMODEL_LOG_PATH=/path/to/output/dir
```

## Workflow Integration

### Performance Debugging Flow
1. **Log Analysis** → Identify PMU bottleneck (`scalar_wait_sync_stall` high? `mte2_busy` dominant?)
2. **Pipeline Reconstruction** → Map to source stages, separate body from sync
3. **Performance Prediction** → Compare predicted vs actual, identify gap
4. **Case Studies** → Check if a similar pattern has been analyzed before

### Body vs Envelope Principles
- Body = dense arithmetic (real compute). Use for "how much compute?"
- Envelope = sync-bounded (wait, handoff, publish). Use for "when was it active?"
- Stage too long → Check if using sync envelope instead of compute body
- Stage missing → Check issue vs completion anchors
- Producer/consumer pairing wrong → Normalize sync IDs in SSBUF logs
- Skip control delayed → Distinguish signal arrival from scalar effect

### Evidence Hierarchy (for pipeline reconstruction)
1. Real compute instructions on owning pipe (highest trust)
2. Semantic sync events
3. Structured fallback anchors
4. Last-resort inferred duration

## Related Documentation

- [case-writing/](../case-writing/INDEX.md) — Writing kernels from scratch; instruction mix planning for performance prediction
- [architecture/](../architecture/INDEX.md) — Hardware specs (pipeline, throughput/latency, memory hierarchy)
- [debugging/](../debugging/INDEX.md) — Correctness debugging (UB overlap, predicates, cross-core)
- [measurement/](../measurement/INDEX.md) — Throughput measurement workflows
