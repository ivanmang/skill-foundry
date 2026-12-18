---
name: fa4-theory-performance
description: >-
  Estimates theoretical Flash Attention (FA4) performance on Ascend A5 for
  configurable K/V layouts and
  related paths, including S0/S1 scaling, FIFO_MODE (0/1/2) UB vs GM data paths,
  mxfp8 vs fp16 (`--datatype`) byte and cube-throughput modeling, cross-mode
  comparison, and skip_rescale gain analysis. Use when the user asks
  for theory cycles, mode deltas, rescale impact, TFLOPS/roofline bounds, or
  fa_performance_dn_kernel path behavior on A5. Also give insight into hardware
  suggestion for efficient FA4 and bound type. Can be used to compare with
  different front-end performance like AscendC and Triton for PyPTO-oriented
  implementation hints (theory vs on-board performance).
---

# FA4 Theory Performance

## When to apply

Use this skill when estimating **upper bounds** or **scaled expectations** for FA-style attention on Ascend A5, especially:

- Varying **S0** (query-side rows; often partitioned across **cores** or **AIV halves**).
- Varying **S1** (KV sequence length; iterated as **multiple tiles** along sequence).
- **`FIFO_MODE`** in `fa_performance_dn_kernel.cpp` (which pipeline stages use **GM** vs **UB/L1** — different **theory cycle** / MTE pressure).
- Varying **`--datatype`** (`mxfp8` vs `fp16`): MTE byte volume, AIC cube-phase duration, and P-path quantized traffic in `theory_estimate.py` (see **Datatype** below).
- **Cube utilization** estimation for AIC compute, including QK and PV cube-phase load/compute overlap impact.

Do **not** treat outputs as cycle-accurate simulator predictions — combine with [prediction.md](../prediction.md) and [fa-pipeline-bottleneck.md](../case-studies/fa-pipeline-bottleneck.md) for realism.

- Smaller **Total Cycle** means better performance

## A5 hardware exclusivity (timeline / scheduling)

Each **AI Core** has **one AIC (Cube)** and **two AIV (vector) sub-cores**; see [A5 Core Architecture](../../architecture/a5-core.md) §0. The theory timeline model treats these as **single-resource stages** for the purposes of **compute-phase preemption**:

| Stage | Primary hardware resource | What it represents |
|--------|---------------------------|--------------------|
| **compute_qk** | **AIC** | Q/K cube-phase: AIC MTE2 load, MTE1 L1→L0 transfers, CUBE matmul, FIXP output path |
| **compute_pv** | **AIC** | V/O cube-phase: AIC MTE2 load, MTE1 L1→L0 transfers, CUBE matmul, FIXP output path |
| **compute_p** | **AIV** | Softmax/VF fusion on vector cores; in mode 1 it also includes UB→L1 VEC transfer for x_exp output |
| **compute_gu** | **AIV** | GU update on vector cores with AIV MTE2 input and AIV MTE3 output |

**Meaning for estimates:** MTE and other transfer engines may overlap across different hardware units, but the timeline model must not allow the same compute resource to be used by two stages at once. Therefore, this skill’s scheduler serializes the AIC “cube-phase” window for `compute_qk` vs `compute_pv`, and separately serializes the AIV vector window for `compute_p` vs `compute_gu`.

That means:

- `compute_qk` and `compute_pv` cannot overlap in the AIC cube-phase
- `compute_p` and `compute_gu` cannot overlap in the AIV vector VF/update window
- For `compute_p` mode 1, the UB→L1 transfer is still a VEC/AIV-side operation, so it is treated as part of the AIV path rather than an AIC-only transfer.

Additionally, for each stage, the execution order is load, compute, and store. The GU stage uses MTE3 for store operations, and since MTE3 is shared hardware, GU stores cannot overlap across tiles. The compute part (on CUBE) can proceed if there is no overlap in VEC resources.

## Definitions (this repo’s FA conventions)

| Symbol | Meaning |
|--------|--------|
| **S0** | Query rows in the block (O/Q rows). One AI Core uses **2 AIV** vector cores, typically **S0/2 rows each**. |
| **S1** | Full KV sequence length along the attention axis. |
| **CUBE_S1** | Cube tile depth along S1 (one “K/V tile” step). |
| **TILE_S1** | Optional finer softmax/vector tile (implementation-dependent). |
| **H** | Head dimension (hidden size per head). |
| **Multi-core (S0)** | Different **AI Cores** run independent blocks (batch/heads/S0 chunks). Ideal throughput scales with **parallel blocks × efficiency**, bounded by **DDR/L2** if K/V are not reused. |
| **Multi-tile (S1)** | Outer loop count **`n_s1 = ceil(S1 / CUBE_S1)`** (use the tile size the kernel actually uses). |

## Datatype: `mxfp8` vs `fp16` (`theory_estimate.py`)

The script accepts **`--datatype mxfp8`** (default) or **`--datatype fp16`** (case-insensitive). The value is threaded through `calculate_total_cycles`, **`--compare_modes`**, **`--compare_modes_utilization`**, and **`--compare_skip_rescale`**, so all printed cycle curves and timelines respect the chosen dtype.

### What changes between dtypes

| Aspect | `mxfp8` | `fp16` |
|--------|---------|--------|
| **Q / K / V / O element bytes** in MTE models | **1** (`numpy.int8` stand-in for element traffic) | **2** (`numpy.float16`) |
| **Block scale tensors** (QK/PV MTE2 + MTE1) | Same **1 or 2 bytes/elem** as the main tensor; scale **length** uses `k_scale = max(k/32, 32)` along K (and analogous `s1_scale` on the vector tile for P outputs). | Same layout rule, **double** bytes vs mxfp8. |
| **AIC cube matmul duration** (QK + PV) | `m*k*n / (16*32*16)` cycles | `m*k*n / (16*16*16)` cycles (lower denominator → **shorter** modeled cube phase at same tile shape). |
| **FIXP / L0C handoff** (modes 0–2) | Accumulator / TMOV traffic still uses **fp32 byte counts** where the script models FIXP→GM or FIXP→UB (`float32` `itemsize`). | Same as mxfp8. |
| **`compute_p` (softmax / P output)** | P value + P scale **UB↔GM or UB→L1** traffic scales with **`elem_bytes`** (1). | **`elem_bytes`** is 2 → **~2×** those transfer terms vs mxfp8 for the same `s0×s1` tile. |
| **`compute_gu` (GU update)** | **No dtype branch**: GM→UB and UB→GM use **fp32** (`s0*s1*4` bytes) plus fixed VF fusion cycle constants. | Identical to mxfp8 in the script. |

### What stays the same

- **Forward FLOPs** printed in `main()`: `4 * S0 * S1 * H` (same for both dtypes; main matmul work counted uniformly).
- **FIFO_MODE** behavior (which paths hit GM vs UB/L1) is unchanged; only **bytes** and **cube** terms move with dtype.

### Peak TFLOPS and `utilization(%)` (read before comparing dtypes)

In `main()` and `compare_modes_utilization()`, **peak TFLOPS is always** `cores * (16*32*16) * GHz` (the **mxfp8-style** `16×32×16` ops/cycle factor), even when `--datatype fp16`. **`utilization(%)`** uses that same denominator. So:

- **`total cycles`** and **`task_duration(ns)`** are the right primary comparison between `mxfp8` and `fp16`.
- For a **fair roofline-style utilization vs fp16 peak**, recompute manually using `cores * (16*16*16) * GHz` (the script defines `fp16_compute_power = 16*16*16` next to `mxfp8_compute_power` but does not apply it to the printed peak line today).

## FIFO_MODE (theory cycles differ by path)

`FIFO_MODE` selects **Cube→Vec→Cube** intermediate traffic. Same `S0`/`S1` **FLOPs**; **cycles** change when estimates are **MTE/GM-bound** or **sync-bound**.

| `FIFO_MODE` | Name | QK | P (softmax→cube) | PV |
|:---:|:---|:---|:---|:---|
| **0** | `ALL_GM_PATH` | L0C→**GM**→UB (TSTORE/TLOAD) | UB→**GM**→L1 (TSTORE/TLOAD) | L0C→**GM**→UB (TSTORE/TLOAD) |
| **1** | `ALL_UB_PATH` | L0C→UB (**TMOV**) | UB→L1 (**TMOV** ND2NZ + **TINSERT**) | L0C→UB (**TMOV**) |
| **2** | `QK_PV_UB_ONLY` (kernel default) | L0C→UB (**TMOV**) | UB→**GM**→L1 (TSTORE/TLOAD) | L0C→UB (**TMOV**) |

**Theory expectation:** Mode **0** adds **GM round-trips** on every handoff → usually **most MTE cycles** on those paths. Mode **1** avoids GM for those intermediates → usually **fewest** when UB/L1 schedules fit (see case study: UB path can remove large AIC MTE2 vs all-GM). Mode **2** is **mixed**: QK/PV avoid GM; **P still uses GM**, so cycles sit **between** 0 and 1 for typical FA layouts.

**Build constraint:** For modes **1** and **2**, `UF_ENABLE` must be **0** (see kernel `#if` guard).

## Workflow

1. **Record `FIFO_MODE` and `datatype`** (compare only configurations that use the same mode and `--datatype` when contrasting cycle counts).
2. **Collect shape parameters**: `H`, `S0`, `S1`, `CUBE_S1`, (optional `TILE_S1`), and **`--datatype mxfp8|fp16`** (script models K/V element bytes, block-scale traffic, cube throughput, and P quantized output bytes; GU path is fp32-only in the model).
3. **Compute forward FLOPs** (main matmuls): see [reference.md](reference.md) §1.
4. **Count S1 tiles**: `n_s1 = ceil(S1 / CUBE_S1)` (adjust if the implementation pads or uses a different tile).
5. **Choose analysis type**:
   - **Single-point estimate**: one `(S0, S1, mode)` configuration.
   - **Mode comparison**: evaluate `mode in {0,1,2}` over a fixed `S1` sweep.
   - **Skip-rescale gain**: compare `skip_rescale off vs on` for each mode.
6. **Choose bound interpretation**:
   - **Compute-centric**: time ∝ FLOPs / peak_FLOPS_effective.
   - **Memory-centric (AIC MTE2)**: time ∝ bytes_moved / sustained_BW — for FA, K/V traffic often dominates; **MXFP8 K/V typically ~2× fewer bytes than fp16** for the same shape (see reference §4). **`FIFO_MODE`** changes intermediate GM traffic (reference §2).
7. **Report** using the templates below.

## Output template

```markdown
## FA4 theory estimate

**Inputs**: H=__, S0=__, S1=__, CUBE_S1=__, FIFO_MODE=__, datatype=mxfp8|fp16, clock_GHz=__

| Quantity | Value |
|----------|-------|
| Forward FLOPs (main matmuls) | _ |
| S1 tiles `ceil(S1/CUBE_S1)` | _ |
| Cube utilization (AIC) | _ |
| Dominant bound | compute / MTE (memory) / mixed |

**Scaling notes**
- FIFO_MODE: _ (QK / P / PV path as in kernel)
- S0: _
- S1 (tiles): _
- Multi-core: _

**Caveats**: roofline upper bound; real kernel limited by pipeline, barriers, softmax PLT path, FIXP, FIFO depth (see FA case study).
```

```markdown
## A5 mode comparison (theory cycles)

**Sweep setup**: S0=__, H=__, CUBE_S1=__, datatype=mxfp8|fp16, preload=__, serialized=__
**S1 points**: [512, 1024, 2048, 4096, 8192, 16384, 32768, 65536]

| S1 | Mode0 cycles | Mode1 cycles | Mode2 cycles | Best mode | Mode1 vs Mode0 gain |
|----|--------------|--------------|--------------|-----------|---------------------|
| _ | _ | _ | _ | _ | _ |

**Interpretation**
- Mode0 (`ALL_GM_PATH`): highest GM traffic, often worst cycles.
- Mode1 (`ALL_UB_PATH`): least GM round-trip for intermediates, often best cycles.
- Mode2 (`QK_PV_UB_ONLY`): mixed path, usually between mode0 and mode1.
```

```markdown
## A5 skip_rescale gain analysis

**Method**: compare `skip_rescale off` vs `skip_rescale on` for each mode over S1 sweep.
**Note**: script uses random tile mask with fixed seed; first/last S1 tile are forced to `0` (not skipped).

| Mode | S1 | No-skip cycles | Skip cycles | Delta cycles | Gain % | Skip tiles / total tiles |
|------|----|----------------|-------------|--------------|--------|--------------------------|
| _ | _ | _ | _ | _ | _ | _ |
```

## A5 guidance

- For quick topology checks, run **mode comparison first**, then inspect skip-rescale gain in the best mode. When comparing **mxfp8 vs fp16**, rely on **total cycles** (or recompute utilization with the correct peak ops/cycle for each dtype; see **Peak TFLOPS and `utilization(%)`** above).
- Keep `serialized`, `preload`, and **`datatype`** consistent when comparing modes or rescale gain.
- Treat skip-rescale gain as **relative trend** unless your skip mask is fixed from runtime traces.

## Automation

Run the helper script:

```bash
python performance/fa4_theory_performance/scripts/theory_estimate.py --help
```

### Key runtime flags

- `--datatype {mxfp8,fp16}`: K/V (and scale) byte widths, AIC cube cycle denominators, and P-path `elem_bytes` (see **Datatype** above). Default **`mxfp8`**.
- `--skip_rescale`: Enable per-tile skip-rescale simulation in the P/GU path. The script builds a random binary mask (fixed seed) for S1 tiles, but always forces the first and last tile to `0` (not skipped) for correctness. Use this for **trend analysis** of potential rescale-saving, not as a cycle-accurate prediction unless you provide a runtime-derived mask.
- `--plot_timeline`: Save a scheduling timeline figure (`timeline.png`) for one run. The figure includes both full stage bars (`compute_qk`, `compute_p`, `compute_pv`, `compute_gu`) and resource rows (AIC cube-phase + AIV vec-phase) to visually verify that modeled compute-resource windows do not overlap.

### Single-point estimate

```bash
python performance/fa4_theory_performance/scripts/theory_estimate.py \
  --h 128 --s0 128 --s1 8192 --cube-s1 128 --mode 2 --preload 2 --arch a5
```

Same shape with **fp16** traffic/cube modeling:

```bash
python performance/fa4_theory_performance/scripts/theory_estimate.py \
  --h 128 --s0 128 --s1 8192 --cube-s1 128 --mode 2 --preload 2 --arch a5 \
  --datatype fp16
```

### Compare modes on A5

```bash
python performance/fa4_theory_performance/scripts/theory_estimate.py \
  --h 128 --s0 128 --cube-s1 128 --preload 2 --arch a5 --compare_modes
```

Append **`--datatype fp16`** to sweep the same S1 grid with fp16 byte/cube assumptions. Generates `mode_comparison.png` and prints per-mode total cycles on the built-in S1 sweep.

### Compare skip_rescale gain on A5

```bash
python performance/fa4_theory_performance/scripts/theory_estimate.py \
  --h 128 --s0 128 --cube-s1 128 --preload 2 --arch a5 --compare_skip_rescale
```

Generates `skip_rescale_comparison.png` and prints `No rescale`, `With rescale`, cycle `Diff`, and `%` gain per mode and S1.

### Optional timeline plot

```bash
python performance/fa4_theory_performance/scripts/theory_estimate.py \
  --h 128 --s0 128 --s1 512 --cube-s1 128 --mode 2 --plot_timeline
```

Generates `timeline.png`: full-stage bars for GU/PV/P/QK plus **AIC** (QK vs PV cube-phase) and **AIV** (P vec vs GU vec) rows so **compute-resource overlap** is visible—orange vs green on separate AIC rows must not coincide in time; red vs blue on AIV rows likewise (see **A5 hardware exclusivity** above).

## Further reading

- AIC/AIV layout and memory paths: [A5 Core Architecture](../../architecture/a5-core.md)
- Formulas, `FIFO_MODE` table, narrow K/V byte / roofline notes: [reference.md](reference.md)
- Kernel `FIFO_MODE` / `USE_L0C_TO_*` flags: [fa_performance_dn_kernel.cpp](../../jinlin/pto-isa/kernels/manual/a5/flash_atten4/fa_performance_dn_kernel.cpp)
- Measured FA bottleneck (example: `FIFO_MODE=1` run): [fa-pipeline-bottleneck.md](../case-studies/fa-pipeline-bottleneck.md)
