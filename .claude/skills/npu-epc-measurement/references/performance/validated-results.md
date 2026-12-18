# A5 Validated Profiling Results and Reference

Validated profiling results from April 2026, covering 14+ diverse kernels on A5 (Ascend910_9599).
Includes config file reference, log file reference, and ST execution instructions.

**Related documents:**
- [A5 Core Architecture](../architecture/a5-core.md) — Full AI Core architecture
- [Vector Pipeline Model](../architecture/a5-vector-pipeline.md) — Pipeline stages, throughput/latency tables
- [Performance Prediction](prediction.md) — Prediction methodology and bottleneck analysis
- [Case Studies](case-studies/INDEX.md) — TADD sweep, FA analysis, softmax fusion

---

## 15. Validated Profiling Results (April 2026)

All tests run with clean environment (no conda venv contamination) from `npu_skills/pto-isa-worktree`.

| Test Case | VEC busy | SFU busy | MTE2 | MTE3 | kernel ticks | Per-iter cycles |
|-----------|:--------:|:--------:|:----:|:----:|:------------:|:---------------:|
| TADD 64x64 fp32 | 435 | 0 | 1522 | 828 | 3696 | 6 |
| TADD 64x128 fp32 | 499 | 0 | 2591 | 1370 | 5367 | 3.5 (IFU unrolls 2 inner) |
| TADD 64x256 fp32 | 627 | 0 | 4790 | 2461 | 8789 | 2.25 (IFU unrolls 4 inner) |
| TADD 1x4096 fp32 | 172 | 0 | 1517 | 828 | 3428 | 2.06 (flat loop) |
| TADD 1x8192 fp32 | 306 | 0 | 2591 | 1370 | 5175 | 2.08 (flat loop) |
| TADD 1x16384 fp32 | 578 | 0 | 4786 | 2485 | 8744 | 2.10 (flat loop) |
| TSUB 64x64 fp32 | 435 | 0 | 1513 | 832 | 3793 | 6 |
| TMUL 64x64 fp32 | 436 | 0 | 1513 | 832 | 3794 | 6 |
| TEXP case1 fp32 | 443 | 0 | 916 | 821 | 3091 | 6 |
| TDIV 64x64 fp32 | 445 | 0 | 1522 | 828 | 3706 | 6 |
| TRECIP 64x64 fp32 | 508 | 0 | 934 | 827 | 3236 | 7 (VDUPS+VDIV) |
| TLOG 64x64 fp32 | 445 | 0 | 934 | 827 | 3173 | 6 |
| TSQRT case1 fp32 | 1412 | 0 | 973 | 832 | 4228 | ~22 (Newton-Raphson) |
| TABS 64x64 fp32 | 432 | 0 | 934 | 827 | 3160 | 6 |
| TGATHER case1 | 282 | 0 | 4927 | 585 | 6705 | GSU-bound |
| TMOV_ZZ 64x64 fp32 | 630 | 0 | 940 | 564 | 3015 | complex (multi-VF) |
| TMUL int32 64x64 | 436 | 0 | 1494 | 815 | 3758 | 6 |
| TMUL half 16x256 | 164 | 0 | 960 | 579 | 2671 | 3.5 |
| TQUANT mxfp8 64x128 | 607 | 0 | 1511 | 593 | 3592 | ~19 (SLIDE+deps) |

**Key insights from profiling:**
1. LNEXP ops (VEXP, VDIV, VLN) have **identical loop throughput to simple ops** (6 cyc/iter). The LNEXP sub-unit is fully pipelined. LNEXP is part of the EXU (not SFU).
2. TRECIP is 1 cycle/iter slower (7 vs 6) because it adds a VDUPS(1.0) instruction to each iteration.
3. TSQRT's high VEC (1412) is from the kernel using ~25 EX instructions per iteration (Newton-Raphson with edge-case handling), not from VSQRT being slow.
4. All MTE2-bound kernels show MTE2 >> VEC. The compute path is never the bottleneck for simple unary/binary ops.
5. SFU is never used by any of these PTO-ISA test kernels (sfu_busy=0 for all). SFU handles VBS32, VNCHWCONV, VMS4, UB-to-UB copy — not LNEXP instructions.
6. **Flat (1-row) tile layouts achieve ~2 cyc/iter** vs 6 cyc/iter for 64-row with K=1. The flat loop eliminates per-row scalar overhead and enables deep pipelining (zero LD→EX dependency stalls). See Section 11 for full analysis.
7. **As inner iteration count K grows, nested loops approach flat performance**: K=4 (64×256) achieves 2.25 cyc/iter, nearly matching the flat loop's 2.10 cyc/iter.
8. **Integer dtypes (int32, int16) show identical VEC cycles** to fp32 for the same operations (TMUL int32: 436 cyc vs TMUL fp32: 436 cyc), confirming throughput=1 and same latency for integer types.
9. **Scalar overhead is NOT constant** — it ranges from 881-1013 cycles across kernels. It depends on the number of MTE commands, sync barriers, and address setup complexity. The architectural model components (block_dispatch + addr_setup + MTE_cmds + sync + DDR_first_access + teardown) predict ~881, with the gap explained by scalar pipeline bubbles.

### 15.3 Diverse Kernel Validation (14 kernels, April 2026)

Predictor vs measured results across 14 totally different kernels (run with debug logging):

| Kernel | Pred total | Meas total | Error% | Pred VEC | Meas VEC | VEC Err% | IPC (EX-only) | Bottleneck |
|--------|:---------:|:----------:|:------:|:--------:|:--------:|:--------:|:-------------:|:-----------|
| TADD fp32 64×64 | 3636 | 3696 | -1.6% | 434 | 435 | -0.2% | 0.29 | MTE2-bound |
| TMUL fp32 64×64 | 3637 | 3794 | -4.1% | 435 | 436 | -0.2% | 0.29 | MTE2-bound |
| TSUB fp32 64×64 | 3636 | 3793 | -4.1% | 434 | 435 | -0.2% | 0.29 | MTE2-bound |
| TEXP fp32 64×64 | 3087 | 3091 | -0.1% | 443 | 443 | +0.0% | 0.29 | MTE2-bound |
| TDIV fp32 64×64 | 3646 | 3706 | -1.6% | 444 | 445 | -0.2% | 0.29 | MTE2-bound |
| TLOG fp32 64×64 | 3089 | 3173 | -2.7% | 445 | 445 | +0.0% | 0.29 | MTE2-bound |
| TSQRT-HP fp32 64×64 | 3824 | 4228 | -9.6% | 1180 | 1412 | -16.4% | 1.13 | EXU compute |
| TRECIP fp32 64×64 | 3120 | 3236 | -3.6% | 476 | 508 | -6.3% | 0.38 | MTE2-bound |
| TABS fp32 64×64 | 3077 | 3160 | -2.6% | 433 | 432 | +0.2% | 0.30 | MTE2-bound |
| TGATHER fp32 32×1024 | 6825 | 6705 | +1.8% | — | 282 | — | 0.06 | GSU bank conflicts |
| TMUL int32 64×64 | 3637 | 3758 | -3.2% | 435 | 436 | -0.2% | 0.29 | MTE2-bound |
| TMUL half 16×256 | 2537 | 2671 | -5.0% | 163 | 164 | -0.6% | 0.39 | MTE2-bound |
| TQUANT mxfp8 64×128 | 3045 | 3592 | -15.2% | 116 | 607 | -80.9% | 1.32 | Complex (SLIDE+deps) |

**Mean |error| on total cycles: 4.3%** across 13 diverse kernels. Max error: 15.2% (TQUANT).

**Observations:**
- **Simple kernels (TADD/TMUL/TSUB/TABS/TDIV/TEXP/TLOG):** All within 5% error. These have simple loop bodies (2-3 EX instructions) where the MTE2 transfer dominates.
- **TSQRT-HP:** 9.6% error due to complex 27-instruction loop body with deep dependency chains and register pressure (not fully modeled).
- **TQUANT:** 15.2% error — the kernel has 71 VF instructions with nested loops, VDINTLV (SLIDE), and extensive predicate management. The VEC prediction is poor because the simple per-iteration model does not capture the interaction between SLIDE serialization and register pressure.
- **TGATHER:** Total prediction excellent (+1.8%) but VEC component is off because GSU and EXU contributions are conflated in the current model.

### 15.1 Debug-Level Profiling Results

With `file_print_level = 1` (debug) and `perf_event_log = true`, the following additional logs were captured and saved:

| Test Case | ASU instrs | Key PMU findings |
|-----------|-----------|------------------|
| TADD 64×64 fp32 | 64× SMOV, 64× SNOP, 1× SEND | 256 cyc shq_ex_src_bound_by_ld, 0 VREG stall, 0 queue stall → **pure dependency-bound** |
| TMOV_ZZ 64×64 fp32 | 7× SMOV, 4× SADDI, 3× SADD, 3× SEND, 1× SMOVK | 105 cyc VREG stall, 33 cyc SHQ stall, 138 cyc vec_stall → **multi-constraint** |

Logs saved at:
- `pto-isa/verification/logs/tadd_float_64x64_debug/`
- `pto-isa/verification/logs/tmov_zz_fp32_64x64_debug/`

### 15.2 Benchmark Sweep: TADD Size/Layout Profiling Results

All 6 configs run with debug logging. Logs saved at `pto-isa/verification/logs/bench_tadd_*/`.

| Config | kernel ticks | VEC busy | MTE2 | IPC | EPC_vec | EPC_kernel | LD→EX dep stall |
|--------|:-----------:|:--------:|:----:|:---:|:-------:|:----------:|:---------------:|
| 64×64 (16KB, nested) | 3696 | 435 | 1522 | 1.04 | 9.4 | 1.11 | 256 cyc |
| 64×128 (32KB, nested) | 5367 | 499 | 2591 | 1.55 | 16.4 | 1.53 | 320 cyc |
| 64×256 (64KB, nested) | 8789 | 627 | 4790 | 2.25 | 26.1 | 1.86 | 192 cyc |
| 1×4096 (16KB, flat) | 3428 | 172 | 1517 | 1.90 | 23.8 | 1.19 | **0 cyc** |
| 1×8192 (32KB, flat) | 5175 | 306 | 2591 | 2.11 | 26.8 | 1.58 | **0 cyc** |
| 1×16384 (64KB, flat) | 8744 | 578 | 4786 | 2.23 | 28.3 | 1.87 | **3 cyc** |

See Section 11 for the full analysis of these results including loop structure comparison,
per-iteration cycle breakdown, and optimization recommendations.

### 15.4 Simulator Environment Setup

**CRITICAL: The simulator binary must be built with a CLEAN environment.** The conda `venv` environment injects `x86_64-conda-linux-gnu-c++` as the C++ compiler and pollutes CMake flags, producing binaries that hang on Model Init. Always unset ALL conda toolchain variables before building:

```bash
unset CXX CC CPP LD AR AS NM RANLIB STRIP OBJCOPY OBJDUMP READELF ELFEDIT DWP GPROF STRINGS
unset CXXFLAGS CFLAGS CPPFLAGS LDFLAGS FFLAGS DEBUG_CXXFLAGS DEBUG_CFLAGS
unset CMAKE_ARGS CXX_FOR_BUILD CC_FOR_BUILD CPP_FOR_BUILD
unset CONDA_TOOLCHAIN_BUILD CONDA_TOOLCHAIN_HOST build_alias host_alias
unset CONDA_PREFIX CONDA_PROMPT_MODIFIER VIRTUAL_ENV
export PATH="/home/omar/miniconda3/bin:$(echo "$PATH" | tr ':' '\n' | grep -v '.venv' | grep -v 'miniconda3/envs' | grep -v 'mount_Cursor' | tr '\n' ':')"
source /home/omar/work/huawei/cann_1225/cann-9.0.0-alpha.1/set_env.sh
rm -rf tests/npu/a5/src/st/build  # nuke contaminated CMakeCache
```

---

## Appendix A: Config File Key Sections

The authoritative source for all parameters is:
```
/home/omar/work/huawei/cann_1225/cann/tools/simulator/Ascend910_9599/lib/1982_cloud_config.toml
```

Key sections: `[RVEC]`, `[IFU]`, `[IDU]`, `[ISU]`, `[OOO]`, `[REG]`, `[UB]`, `[LSU]`, `[GSU]`, `[SFU]`, `[TSU]`, `[SIMD.IFU]`, `[VEC]`, `[MTE]`, `[L1]`, `[DDR]`, `[L2]`.

## Appendix B: Log File Reference

### Always available (info level, `file_print_level = 2`)

| Log File | Content | When to Use |
|----------|---------|-------------|
| `core0.veccore0.instr_log.dump` | Instruction **retirement** log — timestamp is the cycle when the instruction finishes execution and retires (e.g. VLD data available, VADD result written back) | End-to-end latency analysis, VF execute time |
| `core0.veccore0.instr_popped_log.dump` | Instruction **issue/pop** log — timestamp is the cycle when the instruction enters the front-end (IFU pop into the pipeline). Delta between popped_log and instr_log timestamps for the same instruction ID = pipeline latency for that instruction (e.g. VADD: ~7 cycles, VLD: ~9 cycles) | Issue rate analysis, per-iteration cycle counting, dispatch group identification |
| `core0.veccore0.rvec.EXU.dump` | EXU dispatch/retire per instruction | EXU utilization, dual-issue verification |
| `core0.veccore0.rvec.ISU.dump` | ISU dispatch to EXU0/EXU1 | Queue depth, issue patterns |
| `core0.veccore0.rvec.simd.ifu.dump` | IFU instruction fetch, hardware loop decoding, buffer mode transitions | Loop structure, VF startup, icache misses |
| `core0.veccore0.ub.rd_log.dump` | UB read addresses per VLD/VGATHER | Bank conflict analysis |
| `core0.veccore0.ub.wr_log.dump` | UB write addresses per VST | Write pattern analysis |
| `core0_summary_log` | Kernel ticks, SIMD busy, SFU busy, PMU | High-level throughput metrics |

### Debug level required (`file_print_level = 1`)

| Log File | Content | When to Use |
|----------|---------|-------------|
| `core0.veccore0.rvec.ASU.dump` | ASU instruction execution: recv→retire timing, register commit tracking, `[PERF]` lines with instr_name/id/PC/recv_cycle | ASU bottleneck analysis, scalar instruction overhead |
| `core0.veccore0.rvec.IDU.dump` | IDU dispatch decisions, buffer fullness, instruction block reasons (e.g. "VAG instr exclusive issue", "queue stall"), `[PERF]` lines | Dispatch bottleneck identification |
| `core0.veccore0.rvec.OOO.dump` | Register renaming details, VREG/PREG freelist sizes, allocation/deallocation tracking | Register pressure analysis |
| `core0.veccore0.rvec.simd.isu.STALL.dump` | **Per-cycle ISU stall reasons** with exact producer instruction IDs (e.g. `RV_VADD id=109 r=SRC_NOT_READY_VREG [v_idx=0,p_idx=0(RV_VLD 106)]`) | **Critical for dependency analysis** |
| `core0.veccore0.rvec.simd.isu.PERF.dump` | ISU stall reason index map + per-cycle performance stats | Stall classification |
| `core0.veccore0.rvec.simd.depmgr.dump` | Dependency manager: instruction record/retire order, scalar register scoreboard (SCB) with valid times | Instruction ordering, SREG dependency tracking |
| `core0.veccore0.rvec.simd.idu.TRACE.dump` | IDU instruction trace with cycle-by-cycle dispatch slot contents | Dispatch rate analysis |

### Perf event log required (`perf_event_log = true`)

| Log File | Content | When to Use |
|----------|---------|-------------|
| `0.core0.veccore0.perf_pmu.log` | **200+ hardware PMU counters**: UB busy, IDU stalls, ISU queue usage, EXQ/LDQ/SHQ busy/used, per-FU instruction counts, dependency-bound cycles | **Top-down performance analysis** |
| `0.core0.veccore0.perf_pmu_per_vf.log` | Same PMU counters broken down **per VF** — identical format, one section per VF ID | Multi-VF kernel analysis |
| `core0.veccore0_su_perf_summary_log` | Main scalar unit PMU: icache miss cycles, LD/ST hazard cycles, branch stalls, ALU hazards, payloadQ stalls | Scalar bottleneck analysis |
| `profile_aiv_log0.toml` | AIV (vector) task profiling in TOML format | Task-level profiling |
| `profile_stream_log0.toml` | Stream execution profiling | Stream-level analysis |

## Appendix C: Running ST for Measurement

```bash
# Environment setup
source /home/omar/work/huawei/cann_1225/cann-9.0.0-alpha.1/set_env.sh

# Run a single test case
cd /home/omar/work/huawei/Omar_PTO/pto-isa
python3 ./tests/script/run_st.py -r sim -v a5 -t <testcase> -g '<Suite.CaseName>'

# Logs land at: tests/npu/a5/src/st/build/<Suite.CaseName>/
# Key files: core0_summary_log, core0.veccore0.rvec.EXU.dump, etc.

# IMPORTANT: Cannot run cases in parallel — logs get deleted when a new case starts.
# Run one case at a time, or save logs elsewhere between runs.
```
