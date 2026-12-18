---
name: msprof-simulator-profiling
description: NPU kernels with `msprof op simulator`. Covers environment setup, SIM-mode build, output permission fixes, executable-based profiling, and interpretation of `trace.json`, `visualize_data.bin`, and simulator dump summaries. Includes architecture-specific guidance for A2/A3 (dav-c220) and A5 (dav-c310).
---

# NPU msprof Simulator Profiling

Use this skill when you need to profile an NPU kernel with `msprof op simulator`, especially when the kernel runs correctly by itself but profiling fails or produces incomplete output.

## When To Use

- Profiling a custom NPU kernel in simulator mode
- Generating instruction timeline data for MindStudio Insight or Chrome trace viewers
- Debugging `msprof op simulator` setup issues such as missing simulator libs, bad output permissions, or empty traces
- Interpreting simulator outputs like `trace.json`, `visualize_data.bin`, `core*_summary_log`, and instruction logs

## Core Rules

- Always source the CANN environment first.
- Build the kernel in `sim` mode before using `msprof op simulator`.
- Profile the final executable, not `bash run.sh`.
- Ensure the profiling output directory is private, typically mode `700`.
- If you need instruction-range timeline data, compile with `-DASCENDC_TRACE_ON` and use `TRACE_START`/`TRACE_STOP` in supported kernels.
- Assume the app must already run correctly before profiling.

## Official References

- `https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/900beta2/devaids/optool/atlasopdev_16_00851.html`
- `https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/900beta2/devaids/optool/atlasopdev_16_0083.html`
- Sample build reference: `https://gitee.com/ascend/samples/blob/master/operator/ascendc/0_introduction/3_add_kernellaunch/AddKernelInvocationNeo/CMakeLists.txt`

## Standard Workflow

1. Source CANN.
2. Build and verify the kernel in simulator mode.
3. Create a private profiling output directory.
4. Export simulator runtime libraries into `LD_LIBRARY_PATH` if needed.
5. Run `msprof op simulator` on the executable.
6. Inspect the generated `OPPROF_*` directory.
7. Read either `trace.json`/`visualize_data.bin` or the low-level simulator logs, depending on what was generated.

## Environment Setup

Use the local CANN installation first. Typical examples:

```bash
source /usr/local/Ascend/ascend-toolkit/set_env.sh
```

Confirm required tools exist:

```bash
command -v msprof
echo "$ASCEND_HOME_PATH"
ls "$ASCEND_HOME_PATH/tools/simulator"
```

## Build Requirements

For `msprof op simulator`, the executable should be built for simulator use.

- Use `RUN_MODE=sim` or the project-equivalent simulator build switch.
- Prefer binaries with debug info (`-g`). **Required** for `code_exe.csv` to contain source-line hotspots; without `-g`, `msprof` warns "Kernel missed debug_line information" and `code_exe.csv` will be empty (headers only).
- Do not strip symbols in profiling builds.
- Add `-DASCENDC_TRACE_ON` if you want instruction timeline information for traced regions.

If the project uses Ascend C CMake wrappers, add:

```cmake
ascendc_compile_definitions(<target> PRIVATE -DASCENDC_TRACE_ON)
```

## General Profiling Command Pattern

```bash
mkdir -p ./opprof_out
chmod 700 ./opprof_out

export LD_LIBRARY_PATH="$ASCEND_HOME_PATH/tools/simulator/<SOC_VERSION>/lib:$LD_LIBRARY_PATH"

msprof op simulator \
  --soc-version=<SOC_VERSION> \
  --output=./opprof_out \
  ./your_executable [app_args]
```

Notes:

- `--soc-version` should match the simulator target, such as `Ascend910B1` (A3) or `Ascend950PR_9599` (A5).
- Put the executable at the end, after all `msprof` options.
- Do not use a group-writable or other-writable output directory; `msprof` rejects it.
- **A5 simulators are significantly slower** than A3. Expect 10-20x longer wall-clock time for equivalent workloads. Plan timeouts accordingly (e.g., 10+ minutes vs under 1 minute for small kernels).

## FA Example End-To-End

This repo contains a working example under `kernels/manual/common/flash_atten`.

### 1. Source CANN

```bash
source /usr/local/Ascend/ascend-toolkit/set_env.sh
```

### 2. Build in SIM mode

```bash
cd /mnt/workspace/gitCode/cann/pto-isa/kernels/manual/common/flash_atten
bash run.sh -r sim -v Ascend910B1 -c "128,128,512,128,128"
```

This script:

- recreates `build/` (WARNING: this deletes all previous build artifacts, including any `OPPROF_*` profiling output — cache baseline data before rebuilding if you need comparisons)
- generates cases and input data
- configures CMake with `-DRUN_MODE=sim`
- builds `build/fa_performance`
- runs the simulator build once to verify functional correctness

### 3. Profile the executable

From the build directory:

```bash
cd /mnt/workspace/gitCode/cann/pto-isa/kernels/manual/common/flash_atten/build
mkdir -p ./opprof_out
chmod 700 ./opprof_out

export LD_LIBRARY_PATH="$ASCEND_HOME_PATH/tools/simulator/Ascend910B1/lib:$LD_LIBRARY_PATH"

msprof op simulator \
  --soc-version=Ascend910B1 \
  --output=./opprof_out \
  ./fa_performance --npu=0 --case="128,128,512,128,128"
```

### 4. Find the latest result directory

```bash
find ./opprof_out -maxdepth 1 -type d -name 'OPPROF_*' | sort | tail -1
```

## Output Layout

Typical `msprof op simulator` output for a single operator:

```text
OPPROF_<timestamp>_<id>/
├── dump/
│   ├── aicore_binary.o
│   ├── mcu_log.dump
│   ├── object_dump.txt
│   └── pc_start_addr.txt
└── simulator/
    ├── core0.veccore0/
    │   ├── core0.veccore0_code_exe.csv
    │   ├── core0.veccore0_instr_exe.csv
    │   └── trace.json
    ├── core0.veccore1/
    ├── core0.cubecore0/
    ├── visualize_data.bin
    └── trace.json
```

Some projects also produce raw simulator files directly in the build directory, such as:

- `core0_summary_log` (always present, but content varies by architecture — see below)
- `core0.cubecore0_su_perf_summary_log` (may or may not be generated depending on CANN version and architecture)
- `core0.veccore0_su_perf_summary_log`
- `core0.veccore1_su_perf_summary_log`
- `core0.*.instr_log.dump`
- `core0.*.instr_popped_log.dump`

### Important: Rebuild Wipes Previous Data

Most build scripts (including `run.sh` in this repo) delete and recreate `build/` on each invocation. This destroys all previous `OPPROF_*` profiling directories and `core*_summary_log` files. If you need to compare two configurations, **collect and cache the baseline numbers before triggering a rebuild**.

## Architecture-Specific Differences

The profiling output structure is the same across architectures, but the **content and detail level differ significantly**. Understanding these differences is critical for correct interpretation.

### Summary Log Detail Levels

#### A2/A3 (Ascend910B1/B4, dav-c220)

The `core*_summary_log` is **minimal** — it only contains kernel/system tick counts per subcore, with no busy-cycle breakdown:

```text
kernal total ticks : 19624
system total ticks : 19913
++++++++++++++++++++++core: 0, subcore: 0, start: 289, tick: 19914, ...done++++++++++++++++++++++.
```

To determine whether the kernel is compute-bound vs transfer-bound on A3, you must analyze `_instr_exe.csv` pipeline distributions and instruction-level data.

#### A5 (Ascend950PR_9599, dav-c310)

The `core*_summary_log` is **rich** — it includes per-subcore busy-cycle counters that directly answer compute-vs-transfer questions:

Cube subcore example:
```text
kernal total ticks : 28285
fixp_cubecore0_busy_cycle                   | 24034
mte2_cubecore0_su_busy_cycle                | 10783
mte1_cubecore0_su_busy_cycle                | 1233
cube.cube_cubecore0_busy_cycle              | 2148
cube.cube_cubecore0_mac_busy_cycle          | 2144
CCU.scalar_cubecore0_su_busy_cycle          | 3888
```

Vector subcore example:
```text
kernal total ticks : 34245
mte2_veccore0_su_busy_cycle                 | 13909
mte3_veccore0_su_busy_cycle                 | 4303
rvec_veccore0_busy_cycle                    | 6491
rvec_veccore0_simd_busy_cycle               | 6491
CCU.scalar_veccore0_su_busy_cycle           | 4509
```

On A5, the summary log alone can identify the long pole and whether it's compute-bound, transfer-bound, or data-movement-bound.

### Pipeline and Instruction Naming

Pipeline names and instruction mnemonics differ between architectures. An agent must not assume A3-specific names when analyzing A5 output.

#### A2/A3 (dav-c220) Pipelines

| Pipeline | Description | Key Instructions |
|----------|------------|------------------|
| `VECTOR` | Vector compute (both vec cores) | `BAR`, `VEXP`, `VMULS`, `VADD`, `VCONV` |
| `CUBE` | Matrix multiply | `MMAD` |
| `FIXP` | Fixpipe (L0C to GM) | `FIX_L0C_TO_DST` |
| `MTE1` | L1 to L0 transfer | `LOAD_2D`, `LOAD_L1_TO_DST_3DV2` |
| `MTE2` | GM to L1 transfer | `MOV_OUT_TO_L1_MULTI_ND2NZ` |
| `MTE3` | UB to GM store | `MOV_SRC_TO_DST_ALIGN` |
| `FLOWCTRL` | Flags and sync | `WAIT_FLAG_DEVI`, `WAIT_FLAG`, `SET_FLAG` |
| `SCALAR` | Scalar ALU | `LD_XD_XN_IMM`, `ST_XD_XN_IMM` |

#### A5 (dav-c310) Pipelines

| Pipeline | Description | Key Instructions |
|----------|------------|------------------|
| `RVECEX` | Vector SIMD execution | `RV_VMAX`, `RV_VADD`, `RV_VSUB`, etc. |
| `RVECLD` | Vector load | `RV_VLDI` |
| `RVECST` | Vector store | `RV_VSTI`, `RV_VST` |
| `RVECSU` | Vector scalar unit | `RV_PLT` |
| `RVECLP` | Vector loop (usually 0) | (rare) |
| `PUSHQ` | Queue operations | `PUSHQ` |
| `CUBE` | Matrix multiply | `MMAD` |
| `FIXP` | Fixpipe (L0C to GM) | `FIX_L0C_TO_DST` |
| `MTE2` | GM to L1 transfer | `MOV_OUT_TO_L1_MULTI_ND2NZ` |
| `MTE3` | UB to GM store | `MOV_SRC_TO_DST_ALIGNv2` |
| `FLOWCTRL` | Inter-core sync | `WAIT_FLAG`, `SET_FLAG`, `SET_INTRA_BLOCKI`, `WAIT_INTRA_BLOCKI` |
| `SCALAR` | Scalar ALU | `LD_XD_XN_IMM`, `ST_XD_XN_IMM`, `MOV_SPR_XN` |

Key differences:
- A5 has no `BAR` instruction or `VECTOR` pipeline — sync uses `SET_INTRA_BLOCKI`/`WAIT_INTRA_BLOCKI` instead.
- A5 vector compute is split across `RVECEX`, `RVECLD`, `RVECST`, `RVECSU`, `PUSHQ`.
- A3 vector compute is all under `VECTOR` with `BAR` for synchronization.

### Cross-Architecture Comparison Warning

**Do not compare raw tick counts or durations across architectures.** Different SoC versions have different clock rates, pipeline structures, and instruction sets. A kernel that takes 20k ticks on A3 and 35k ticks on A5 is not necessarily slower — the A5 may complete more work per tick or run at a higher clock frequency. Only compare percentage distributions (e.g., "cube MAC is 8% of total ticks") within the same architecture, or compare NPU wall-clock times measured on real hardware.

## What Each File Tells You

### `simulator/trace.json`

- Chrome trace format style timeline data
- Shows instruction pipeline execution and memory-path wave data
- Useful for viewing overlap between compute, MTE, and synchronization
- May exist as:
  - one combined `trace.json`
  - per-core `trace.json`

Use it to answer:

- Are cube and vector phases overlapping?
- Are there long idle gaps?
- Is the kernel dominated by transfers, barriers, or compute?

Open with Chrome trace viewer or MindStudio Insight.

### `simulator/visualize_data.bin`

- Main visualization payload for MindStudio Insight
- Can show instruction timeline, code hotspot view, and memory throughput waveforms
- Best choice when the GUI is available

Use it when you want:

- hot code lines
- per-core timeline views
- memory-path throughput plots

### `core*_code_exe.csv`

- Time aggregated by source-code line
- Best for identifying which code regions consume the most time
- **Will be empty (headers only) if the kernel was not compiled with `-g` debug info.** The `msprof` output will warn: "Kernel missed debug_line information."

Questions it helps answer:

- Which loop body is hottest?
- Is time concentrated in one pipeline stage?

### `core*_instr_exe.csv`

- Detailed instruction-level execution information
- Best for finding the expensive instructions and their PCs
- Pipeline names and instruction mnemonics are architecture-specific (see Architecture-Specific Differences above)

Questions it helps answer:

- Which instruction types dominate runtime?
- Are expensive instructions on vector, cube, or scalar side?

### `core*_summary_log`

- High-level per-subcore runtime summary
- Always generated in the build directory alongside the simulator run
- **Detail level varies by architecture** (see Summary Log Detail Levels above):
  - A2/A3: Only kernel/system tick counts
  - A5: Rich per-unit busy-cycle breakdown (FIXP, MTE2, CUBE MAC, rvec SIMD, etc.)

Questions it helps answer:

- Which subcore is the long pole?
- Is the kernel transfer-bound or compute-bound?
- (A5 only) Which specific unit (FIXP, MTE2, SIMD, etc.) is the bottleneck?

### `core*.*_su_perf_summary_log`

- Scalar PMU summary with top-down stall and issue counters
- **May not be generated** depending on CANN version, architecture, or profiling configuration — treat as optional/conditional output
- When available, useful for diagnosing barriers, payload queue stalls, icache misses, and hazard stalls

Questions it helps answer:

- Are we blocked on `mte2`/`mte3` payload queues?
- Are `bar_all_stall_cycle` values high?
- Is icache pressure significant?

### `core*.*.instr_log.dump` and `instr_popped_log.dump`

- Raw decoded instruction stream with PC, binary encoding, and instruction mnemonic
- Useful when CSV/trace data is incomplete but raw simulation logs exist

Questions it helps answer:

- Did the expected instruction stream really execute?
- Which PCs map to the hottest instruction sequence?

## How To Read the Results

Use this decision order:

1. Start with `core*_summary_log` to identify the long pole by subcore.
2. If A5: extract busy-cycle breakdowns directly from the summary log to classify the bottleneck.
3. If A3: proceed to `_instr_exe.csv` pipeline distribution analysis since summary log lacks detail.
4. Read `trace.json` or `visualize_data.bin` for overall timeline shape and overlap.
5. Read `core*_code_exe.csv` for source hotspots (requires `-g` debug build).
6. Read `core*_instr_exe.csv` or `instr_log.dump` for exact instructions.
7. If available, read `*_su_perf_summary_log` for stall/queue diagnostics.

Typical interpretations (architecture-aware):

- High `mte2_*_busy_cycle` or `mte3_*_busy_cycle`: transfer path is dominant.
- High `bar_all_stall_cycle` (A3) or high `FLOWCTRL` percentage (both): heavy synchronization or poor overlap.
- High `rvec_*_simd_busy_cycle` (A5) or high `VECTOR` percentage (A3) with low transfer stalls: likely vector-compute bound.
- High `cube.cube_*_mac_busy_cycle` (A5) or high `CUBE` pipeline percentage (A3): likely cube-compute bound.
- High `fixp_*_busy_cycle` (A5): L0C-to-GM data movement is the bottleneck — not compute.
- High icache miss cycles: instruction footprint or control flow may be hurting front-end efficiency.

## Benign Simulator Errors

### NaN/Inf Warnings in Vector Operations

When profiling kernels that use online/streaming softmax (e.g., FlashAttention) on A5, the simulator may flood the output with hundreds of `vec_err_idata_inf_nan_t0` errors on `RV_VMAX` instructions:

```text
[error] [core0.veccore0] [vec_err_idata_inf_nan_t0] (PC: 0x13ccc240) RVECEX : RV_VMAX Dtype: F32 ...
```

These are **benign and expected** — they occur because the softmax algorithm initializes running-max values to `-inf`, and the simulator detects these as NaN/Inf inputs. The kernel produces correct results despite these warnings. Do not treat them as failures.

## Common Failure Modes

### Empty or useless `trace.json`

Possible causes:

- built in `npu` mode instead of `sim` mode
- no `-DASCENDC_TRACE_ON` for trace-range collection
- profiling wrapper script instead of executable
- profiling failed before simulator data was parsed

Checks:

```bash
python3 -c "
import json
with open('trace.json') as f:
    data = json.load(f)
print(len(data.get('traceEvents', [])))
"
```

### Empty `code_exe.csv`

If `code_exe.csv` contains only the header row and no data:

- Rebuild the kernel with `-g` debug info
- Check `msprof` output for: `"Kernel missed debug_line information"`

### `msprof` rejects the output directory

Symptom:

- says the output path is writable by group or other users

Fix:

```bash
chmod 700 ./opprof_out
```

### Simulator library errors

Fix:

```bash
export LD_LIBRARY_PATH="$ASCEND_HOME_PATH/tools/simulator/<SOC_VERSION>/lib:$LD_LIBRARY_PATH"
```

### App runs normally but `msprof` fails

Check:

- app is built in `sim` mode
- executable is profiled directly
- simulator target matches `--soc-version`
- profiling build keeps debug info

### A5 simulator appears to hang or times out

A5 simulators are much slower than A3. For the same workload, expect:

- A3: 10-30 seconds
- A5: 5-15 minutes

Use longer timeouts and be patient. The simulator is not stuck.

## Minimal Repro Checklist

Before saying profiling is broken, verify all of these:

- CANN environment sourced
- `msprof` found in `PATH`
- simulator library path exported
- build done with simulator mode
- output directory exists and is `700`
- app works without `msprof`
- `msprof op simulator` runs on the executable directly
- (A5) apparent hangs are just slow simulation, not failures

## Recommended Agent Behavior

When helping a user profile a kernel:

1. Verify environment and simulator package path.
2. Verify the app runs first.
3. Rebuild in `sim` mode if the user built in `npu` mode.
4. Use a private output directory.
5. Run `msprof op simulator` on the executable directly.
6. Read `core*_summary_log` first — if A5, use the busy-cycle breakdown directly; if A3, proceed to `_instr_exe.csv`.
7. Use architecture-appropriate pipeline/instruction names when interpreting `_instr_exe.csv`.
8. If `trace.json` is empty, fall back to low-level logs like `core*_summary_log` and instruction dumps.
9. Ignore benign `vec_err_idata_inf_nan_t0` warnings from online softmax kernels.
10. Cache baseline data before rebuilding if comparisons are needed.
11. Summarize whether the kernel is compute-bound, transfer-bound, or synchronization-bound, and identify the specific bottleneck unit (FIXP, MTE2, SIMD, MAC, etc.).
