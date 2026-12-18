# A6 (DavidV121) Performance Analysis

Performance modeling and case analysis for the **A6 (DavidV121, NPU_ARCH 9201)** architecture.
Adapts the A5 roofline/cycle-estimation methodology to A6's **3-EXU** model, larger UB, and
changed latencies/throughputs, and catalogs the A6 cases available for benchmarking.

> **Status**: A6 cases are mostly **compile-green** (no cycle-accurate sim runs captured in this
> analysis yet). This document provides the **prediction framework** for A6 and the **case
> inventory** to run against. Once sim runs are collected, fill in the "Measured" columns.
>
> **Primary A6 architecture refs:**
> - [A6 Vector Pipeline](../architecture/a6-vector-pipeline.md) — 3-EXU model, latency table (482 entries)
> - [A6 Core](../architecture/a6-core.md) — memory hierarchy (384 KB UB), bandwidths, config
> - [A5 vs A6](../architecture/a5-vs-a6.md) — latency/throughput diff tables (§6)

**Related A5 docs:**
- [Prediction](prediction.md) — A5 roofline model (the basis adapted here)
- [Validated Results](validated-results.md) — 14+ A5 kernel profiling results
- [VF Latency](vf-latency.md) — A5 per-VF compute latency

---

## 1. A6 Roofline Model (3-EXU Adaptation)

### 1.1 The A5 Model (recap)

A5's per-iteration cost (steady state, double-buffered):

```
per_iter = max(EXU_cyc, LSU_load_cyc, LSU_store_cyc, MTE2_cyc, MTE3_cyc)
EXU_cyc  = ceil(SLIDE_count) + ceil((ADD_count + MUL_count) / 2)     [2 EXUs, dual-issue]
```

SLIDE serializes on EXQ0 (1/cyc, no dual-issue); ADD/MUL dual-issue across EXQ0/EXQ1 (2/cyc).

### 1.2 The A6 Model (3 EXUs)

A6 has **two independent execution groups** running in parallel:
- **EXU0/EXU1 (EXQ)**: ADD_CONV + MUL + MOV, round-robin alternating, ~1 instr/cyc each
  (effective ~2/cyc for the pair when independent).
- **EXU2 (LNQ)**: SLIDE + LNEXP, 1 instr/cyc, shared between the two families.

So the A6 EXU cost is the **max** of the two groups, not their sum:

```
EXU_cyc_A6 = max(
    ceil((ADD_CONV_count + MUL_count + MOV_count) / 2),   # EXU0/EXU1 group (dual-issue)
    ceil(SLIDE_count + LNEXP_count)                         # EXU2/LNQ group (serialized within)
)
per_iter_A6 = max(EXU_cyc_A6, LSU_load_cyc, LSU_store_cyc, MTE2_cyc, MTE3_cyc)
```

**⚠️ Cross-unit split for reduces (compiler lowering)**: When you call an A5-named reduce on A6, the compiler emits **2 instructions on different units** — a group-reduce v2 on ADD_CONV (EXQ) + a cascade/pack v2 on SLIDE (LNQ). Count them on their respective units:
- `vcadd()` → +1 to ADD_CONV_count (VCGADDv2) AND +1 to SLIDE_count (VCADDv2)
- `vcgmax()` → +1 to ADD_CONV_count (VCGMAXv2) AND +1 to SLIDE_count (VPACKv2)
- `vcpadd()` → +1 to ADD_CONV_count (VCPADDv2) AND +1 to SLIDE_count (VPACK)
- `vintlv(d0,d1,...)` → +2 to SLIDE_count (2× VINTLVv2) — A5 was 1 instruction

So an A5 reduce call adds to **both** groups, but the ADD_CONV stage is fast (lat 4-6) and the SLIDE stage is the bottleneck candidate. The two stages overlap on different units → better pipelining when neither is saturated. See [a5-vs-a6.md](../architecture/a5-vs-a6.md) §5 "Semantic Differences & Compiler Lowering".

**Key differences from A5:**
1. SLIDE no longer adds to the EXQ0 bottleneck — it has its own unit (EXU2). A kernel that was
   "SLIDE-bound on EXQ0" on A5 may now be limited by EXU2 throughput (SLIDE+LNEXP combined).
2. LNEXP moved to EXU2, so LNEXP and SLIDE **contend with each other** (they didn't on A5, where
   LNEXP was on EXQ0/EXQ1 and SLIDE on EXQ0). A kernel heavy in both vdiv/vexp AND vintlv/vcadd
   will be EXU2-bound on A6 even if it was balanced on A5.
3. **Reduce v2 group-reduce stage (VCPADDv2/VCGADDv2/VCGMAXv2/VCGMINv2) counts toward ADD_CONV**
   (EXU0/EXU1 group), NOT SLIDE. This is a big win: the group-reduce is fast (lat 4-6) and
   dual-issuable. Only the cascade/pack stage (VCADDv2/VCMAXv2/VPACKv2) counts toward SLIDE/LNQ.
4. **Deferred-pack pattern**: call v2 directly — `vcgmaxv2` (ADD_CONV) inside loop, ONE `vpackv2`
   (SLIDE) outside. Reduces the SLIDE/LNQ load by hoisting the pack out of the loop.

### 1.3 Store Backpressure (R9 correction — carries over to A6)

The A5 finding that ≥2 stores/iter saturates the STU queue (depth 6, ~9-cyc latency) and stalls
the EXU applies to A6 as well (LSU is largely unchanged):

```
per_iter_A6 ≈ max(EXU_cyc_A6, ST_count × 5.5)   when ST_count > 2
```

The `vor`-merge-before-store rule (merge PART channels in registers, emit 1 store) still holds.

---

## 2. A6-Specific Performance Parameters

### 2.1 Memory Bandwidths (from `davidV121_cloud_config.toml`)

| Path | A6 BW | A5 BW | Notes |
|------|-------|-------|-------|
| L1 → UB | 128 B/cyc | 128 B/cyc | Same |
| UB → L1 | 256 B/cyc | 256 B/cyc | Same |
| UB ↔ L1 interface | 256 B/cyc | — | A6 explicit |
| L1 → L0A/B (std) | 256 B/cyc | 256 B/cyc | Same |
| L1 → L0A/B (MX) | **64 B/cyc** | — | A6 new (MX matmul, 4× slower) |
| L1 → L0C | 64 B/cyc | — | A6 explicit |
| L1 → SMASK | 32 B/cyc | — | A6 explicit |

**Note**: MX matmul paths (HiF4/MXFP4/MXFP8) load L0A/B at 64 B/cyc — 4× slower than standard
256 B/cyc. MX-bound matmul kernels will be load-bandwidth-limited; account for this in the roofline.

### 2.2 Critical Latency/Throughput Changes (A5 → A6)

| Instruction | A5 Lat/Thpt | A6 Lat/Thpt | Performance impact |
|-------------|-------------|-------------|--------------------|
| VADD/VSUB (int) | 4 / 2 | 3 / 1 | ↓1 latency, **lost dual-issue** (thpt 2→1) |
| VADD/VSUB (fp) | 4 / 1 | 4 / 1 | Same |
| VMUL (fp) | 5 / 1 | 5 / 1 | Same |
| **VFMA** (new) | — | 6 / 1 | New fused-multiply-add (use for GEMM-like) |
| VDIV (f16) | 19 / 8 | **15 / 4** | ↓4 latency, **↓2× throughput** |
| VEXP (f16) | 18 / 8 | **12 / 2** | ↓6 latency, **↓4× throughput** |
| VCPADDv2 | 9 / 1 (SLIDE) | **4 / 1 (ADD_CONV)** | **↓5 latency + moved to fast pipeline** |
| VCADDv2 (f16) | 21 / 1 (VEC) | **13 / 1 (LNQ)** | ↓8 latency |
| VCMAXv2 | 13-14 / 1 (VEC) | **10 / 1 (LNQ)** | ↓3-4 latency |
| VABS_FP/VNEG_FP | 2 / 1 (LUT) | 3 / 1 (MOV) | ↑1 latency (LUT eliminated) |
| VSHL/VSHR | 3 / 1 (MUL) | 3 / 1 (MOV) | Same latency, different FU |

### 2.3 Structural Parameters

| Parameter | A5 | A6 | Impact |
|-----------|-----|-----|--------|
| UB | 256 KB | **384 KB** | +50% workspace → ~1.5× rows/core double-buffered |
| Vec subcores/core | 2 | **1** | Half the per-AI-core vector parallelism |
| `tde_sreg_latency` | 11 | 10 | 1-cyc faster VF startup (~25-45 cyc overhead vs A5 ~30-50) |
| `l0c_vec_read_dat_latency` | 6 | **9** | L0C→VEC 3 cyc slower (cube-output-feeding-vector) |
| ICache (vec) | 16 KB/4-way | **8 KB/2-way** | Smaller — large VFs may ICache-miss |
| EXQ depth | (A5) | 16 | — |
| LNQ depth | — | **13** | New (EXU2 queue) |

---

## 3. A6 Case Inventory for Benchmarking

These are the available A6 cases to run through the A6 simulator (`dav_9201` camodel) and
collect cycle-accurate data to validate the §1 model.

### 3.1 PTO-ISA Manual Kernel

| Case | Path | What it tests | Expected bottleneck |
|------|------|---------------|---------------------|
| `fa4_hif4` | `kernels/manual/a6/fa4_hif4/` | HiF4 flash-attention (compile-green) | MX matmul (L1→L0A/B 64 B/cyc) + VCVT (ADD_CONV) |

### 3.2 PTO-ISA Unit Tests (`tests/npu/a6/src/st/testcase/`)

| Case | Tests | A6-specific aspect to measure |
|------|-------|-------------------------------|
| `tadd` | TADD element-wise | ADD_CONV latency (int 3/1 vs A5 4/2); EXQ0⇄EXQ1 round-robin |
| `tload_hif4` | TLoad HiF4 distribution | A6 TLoad dist-modes; UB 384 KB tiling |
| `tload_mx_hif4` | TLoad MX HiF4 | MX load bandwidth (64 B/cyc L1→L0A/B) |
| `tmatmul` | Standard matmul | Cube core; L0C→VEC read latency (9 vs A5 6) |
| `tmatmul_mx` | MX matmul (HiF4/MXFP4/MXFP8) | **MX load bandwidth bottleneck** (64 B/cyc) |
| `tquant` | Quantization | VCVT family; A6 HiF4 quant intrinsics |
| `tquant_fused` | Fused quant | Fused-kernel EXU/LSU density (R9 store backpressure) |
| `tquant_mx_fused` | Fused MX quant | MX + fusion combined |
| `vcvt_mode_exp` | VCVT mode exploration | MODE_MERGING A6 advantage (saves 3 ADD + 3 VREG) |
| `tplt_llm_bench` | LLM benchmark template | End-to-end A6 throughput |
| `tplt_llm_bench_sweep` | LLM sweep | Parameter sweep on A6 |
| `tshl/tshls/tshr/tshrs` (csjlchen) | Shift ops | **VSHL/VSHR moved MUL→MOV** — measure MOV FU latency |

### 3.3 PTO-VMI CCE Kernels (`pto-vmi/cce/a6/`)

| Case | What it tests | A6 aspect |
|------|---------------|-----------|
| `VcvtMergeMode` | VCVT merge-mode | A6 MODE_MERGING (saves 3 ADD + 3 VREG vs A5 PART) |
| `AbsReduceMax` | Abs + reduce-max | Reduce v2 (VCGMAXv2 → ADD_CONV, fast) + VABS_FP (MOV) |
| `QuantBf16toMXFp4Square` | bf16→MXFP4 quant | HiF4/MXFP4 quant intrinsics + VMUL |

### 3.4 Measurement Procedure (A6)

```bash
# 1. Set up A6 build env
source /home/z84371014/PTO_bluezone/models/CANN_dv121_20260723/cann-9.1.0/set_env.sh

# 2. Build the A6 kernel (split vec + cube arches)
#    --cce-aicore-arch=dav-920r1-vec  (and -cube)
#    repo pto-isa/include MUST be first in include path

# 3. Run on A6 camodel simulator (soc-version dav_9201)
msprof op simulator --soc-version=dav_9201 --output=./a6_out ./kernel.so
#   (set CAMODEL_LOG_PATH for dumps)

# 4. Collect PMU counters
#    A6 EXU counters: exu_dpm_mul_iss, exu_dpm_add_conv_iss, exu_dpm_lnexp_iss, exu_dpm_slide_iss
#    A6 ISU counters: isu_exq0_in_use, isu_exq1_in_use, isu_exq2_in_use (EXU2/LNQ utilization)
```

---

## 4. A6 Bottleneck Decision Tree

Adapted from [prediction.md](prediction.md) §8.3 for the 3-EXU model:

```
1. Is the kernel MX-matmul-heavy (TMATMUL_MX)?
   YES → check L1→L0A/B MX bandwidth (64 B/cyc) — likely load-bound.
         (4× slower than std matmul load BW)
   NO  → continue

2. Compute EXU_cyc_A6 = max(EXQ_group, EXU2_group):
   EXQ_group  = ceil((ADD_CONV + MUL + MOV) / 2)
   EXU2_group = ceil(SLIDE + LNEXP)
   Which is larger?
   - EXQ_group > EXU2  → ADD/MUL-bound (same levers as A5: unroll, reduce SLIDE-via-LSU)
   - EXU2 > EXQ_group  → LNQ-bound (NEW A6 bottleneck): SLIDE+LNEXP contend.
                         Lever: move rearrange to LSU dist-modes (frees EXU2);
                         replace non-v2 with v2 (faster); use FMA to fold MUL+ADD.

3. Is ST_count > 2/iter? → store-backpressure (R9): per_iter ≈ max(EXU, ST×5.5).
   Lever: vor-merge PART channels, emit 1 store (NORM_B8 / PK_B32).

4. Is V (reduction length) large (≥48 VLs)? → likely LSU-load-bound regardless of EXU recipe.
   Lever: double-buffer to hide loads.

5. Is icache_miss > 0? → A6 ICache is only 8 KB/2-way. Lever: split large VFs, reduce unroll.

6. Cross-core sync (A5 FFTS) present? → DEADLOCK on A6. Must use intra-block sync.
```

---

## 5. A6 vs A5 Expected Performance Shifts

Based on the architectural differences (prediction, pending sim validation):

| Kernel type | A5 behavior | A6 expected shift | Why |
|-------------|-------------|-------------------|-----|
| Pure ADD/MUL (element-wise) | EXQ-bound, 2/cyc dual-issue | ~same or slightly faster (int add ↓1 lat) | EXQ routing unchanged; int add faster but lost dual-issue |
| Reduce-heavy (vcmax/vcgmax) | SLIDE-bound on EXQ0, 15-cyc | **Faster** (VCGMAXv2 → ADD_CONV, 5-6 cyc) | Reduce v2 moved to fast pipeline |
| LNEXP-heavy (vdiv/vexp) | EXQ-bound, thpt 8 (f16) | **Slower throughput** (thpt 4 f16), faster latency | LNEXP throughput halved on A6 |
| SLIDE + LNEXP mixed | balanced (different units on A5) | **EXU2-bound** (both on LNQ now) | Both diverted to EXU2, contend |
| Interleave (vintlv) | SLIDE EXQ0, 8-cyc | ~same latency, own unit (EXU2) | No longer blocks EXQ0/EXQ1 |
| Fused softmax+quant | EXU(ADD)-bound | **Faster** (MODE_MERGING saves 3 ADD+3 VREG) | A6 merge-mode advantage |
| MX matmul (HiF4) | N/A (A5 has no MX) | **Load-bound** (64 B/cyc MX BW) | New A6 feature, 4× slower load BW |
| Large-tile (UB-bound) | 256 KB limit | **More rows/core** (384 KB, +50%) | Larger UB |
| Cross-core sync kernels | FFTS across 2 AIV | **Must rewrite** (intra-block) | 1 AIV on A6 |

---

## 6. Open Items (to fill after A6 sim runs)

- [ ] Run `fa4_hif4` on `dav_9201` camodel, collect `core0_summary_log` + `rvec.EXU.dump`
- [ ] Measure EXU2/LNQ utilization (`isu_exq2_in_use`) on a SLIDE+LNEXP-heavy kernel
- [ ] Validate the A6 `EXU_cyc = max(EXQ_group, EXU2_group)` formula against `tadd`/`tquant`
- [ ] Measure MX matmul load bandwidth bottleneck on `tmatmul_mx`
- [ ] Compare VCPADDv2 latency (predicted 4) vs A5 VCPADD (9) on a reduce benchmark
- [ ] Check `icache_miss` on large A6 VFs (8 KB ICache) — find the ICache-miss threshold
- [ ] Fill "Measured" columns in §3 tables with actual cycle counts

---

## Related Documents

→ [prediction.md](prediction.md) — A5 roofline model (basis for the A6 adaptation here)
→ [validated-results.md](validated-results.md) — A5 validated kernel results (template for A6)
→ [vf-latency.md](vf-latency.md) — A5 per-VF latency
→ [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) — A6 latency table (482 entries)
→ [a6-core.md](../architecture/a6-core.md) — A6 memory hierarchy + bandwidths
→ [a5-vs-a6.md](../architecture/a5-vs-a6.md) — full A5↔A6 latency/throughput diff (§6)
→ [a6-case-writing-notes.md](../case-writing/a6-case-writing-notes.md) — A6 case-writing corrections
