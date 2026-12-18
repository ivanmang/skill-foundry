# VMI Performance Analysis (DSL vs CCE)

Systematic workflow for diagnosing performance gaps between CCE and DSL kernel
implementations on the Ascend A5 vector unit. Agent entry: [SKILL.md](SKILL.md).
Batch example: `pto-vmi/docs/performance_analysis_0727.md` (external — in the pto-vmi checkout).

## Folder structure

| Path | Purpose |
|------|---------|
| [SKILL.md](SKILL.md) | Skill definition: 6-step workflow (theory → CCE bench → DSL bench → gap debug → env debug → output), roofline model, extraction commands, gap thresholds. |

## What it does

Compares **CCE** (C++ intrinsics compiled by `bisheng`) against **DSL** (Python
VMI API compiled by `PTOAS`) using the A5 msprof simulator (`Ascend950PR_9599`).
The two key metrics extracted from `instr_log.dump`:

- **`vf_real_execute_time`** — end-to-end VF latency (includes MTE2 data-transfer wait).
- **VF compute time** — RVEC execution span only (excludes MTE2 wait).

When `vf_real` gap > 10%, the skill decomposes into MTE2 wait + VF compute to
determine whether the gap is from MTE2 instruction selection (CCE LOOP-based vs
PTOAS inline — common for small kernels, **not a compute bug**) or from vector
instruction selection / VPTO lowering (a real compute gap to investigate).

## Quick start

```bash
# 1. CCE benchmark (if CCE exists)
source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh
cd /path/to/pto-vmi/cce/<KernelName>
bash run.sh -r sim -v Ascend950PR_9599 -c <case_name>

# 2. DSL benchmark
source /path/to/pto-vmi/pto-vmi-config.sh
cd /path/to/pto-vmi/dsl
bash run_st2.sh -c <KernelName>.<case_name>

# 3. Extract metrics from both dumps
DUMP=<path>/core0.veccore0.instr_log.dump
grep "vf_real_execute_time" "$DUMP"          # end-to-end VF latency
# (see SKILL.md for full MTE2_wait / VF_compute extraction)

# 4. Theory estimation (roofline model)
cd /path/to/npu_skills/performance
python3 predictor.py --custom
```

Kernel sources and sim build artifacts live in the **external** `pto-vmi`
project (`/path/to/pto-vmi/dsl/` and `.../cce/`). Adjust
that root if your checkout is elsewhere.

## Key references (within npu_skills)

| Document | Purpose |
|------|---------|
| [../../performance/prediction.md](../../performance/prediction.md) | Roofline model, cycle estimation formulas |
| [../../performance/predictor.py](../../performance/predictor.py) | Automated cycle estimation tool |
| [../../architecture/a5-vector-pipeline.md](../../architecture/a5-vector-pipeline.md) | Pipeline stages, EXU throughput/latency tables |
| [../../performance/log-analysis.md](../../performance/log-analysis.md) | Simulator log analysis guide |
| [../../case-writing/instruction-families.md](../../case-writing/instruction-families.md) | Instruction throughput/latency reference |

## See also

- Worked single-kernel example: `/path/to/pto-vmi/dsl/Fa2VsstbNzStoreKernel/performance_analysis.md`
- Benchmark comparison table: `/path/to/pto-vmi/docs/vf_ticks_comparison_part2.md`
- PTO-AS index: [../INDEX.md](../INDEX.md)
