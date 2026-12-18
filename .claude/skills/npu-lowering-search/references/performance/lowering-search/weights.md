# Weights — measured cells, architecture parameters, calibration

All numbers live in [`weights.csv`](weights.csv) (one row per measured cell). This page explains the
schema, lists where the rows come from, and holds the parameter tables the ranker uses.

Labels follow the repo convention: **`validated (<bench>, <SoC>)`** = a measurement backs the number;
**`predicted (cost model)`** = derived, not yet measured; **`TODO: validate`** = no source yet
([`../case-writing/vloop-steady-state-patterns.md`](../../case-writing/vloop-steady-state-patterns.md)).
Stack labels: **[A5-sim]** `Ascend950PR_9599`, **[A6-sim]** `dav_9201` simulator, **[chip]** silicon.

---

## 1. Schema

```
arch        a5 | a6
stack       A5-sim | A6-sim | chip
family      convert_pack | broadcast | reduce_split | fusion_scale_bcast | layout_residual |
            layout_convert | quant_body_fp4 | kernel_baseline | layout_work | layout_model
kernel      kernel / harness the row was measured on
case_id     unique id of the cell  (append refuses a duplicate case_id+metric+strategy+U)
context     scenario: synthetic_uniform | a shape | a broadcast scenario | a tile …
W           workload density (independent EXU fill ops between producer and consumer per window)
workload_bin  0 | 1 | 2-3 | 4-5 | 6-12
strategy    s0 | s1 | s2 | s3  (convert_pack)  or the family's candidate name
U           unroll (1 when the family has no unroll axis)
metric      busy_cycles | simd_cycles | vf_real | kernel_ticks | ticks | simd | delta_pct
value       the number (lower is better except delta_pct, where negative is better)
instrs, ipc, stall_top   as published, when published
source      the document / table the row was transcribed from
measured_on simulator + box the number was produced on
date        measurement date
provenance  measured | seed | predicted
valid       True | False
note        anything that changes how the row should be read
```

Smallest honest row for a new measurement: `arch, stack, family, kernel, case_id, context, strategy,
U, metric, value, source, measured_on, date`.

## 2. What is in the table (nothing was re-measured to seed it)

| family | arch | rows | source |
|---|---|---|---|
| `convert_pack` synthetic grid | A6 / A5 | 80 / 40 | `csjlchen/pto-vmi/docs/merge_mode_pareto.csv` [A6-sim / A5-sim, author's box] |
| `convert_pack` real workload | A5 | 3 | `cce/a5/VcvtMergeModeKernel/compute_pattern.md` (case0 4020 vs s1 4079; case1 W≈6 7731) |
| `broadcast` | A6 | 28 | `docs/vselr_broadcast_marp.md`, `vselrv2_vcgmaxv2_marp_v2.md` (published subset of the 37 cases) |
| `reduce_split` | A6 / A5 | 10 / 2 | `docs/A6_vector_changes_v2.md`, `A6_ISA_EXU_presentation.md` |
| `fusion_scale_bcast` | A6 | 9 | `docs/vselrv2_vcgmaxv2_marp_v2.md` |
| `layout_residual` (MSD) | A5 | 18 | `JieonYoon/pto-isa` `tests/npu/a5/…/msd_p1e_pass2_vf/README.md` + panels |
| `quant_body_fp4` | A5 | 2 | `JieonYoon/pto-isa` `tquant_fp4_layout/README.md` |
| `layout_convert` (tconvert_bench) | A5 | 30 | `experiments/tconvert_bench_logs/MEASUREMENT_TABLE.md` + `convert-patterns.md` Part II (G2, G3) |
| `layout_model` (issue bound of every layout with an op mix) | A5 / A6 | 20 / 23 | `lowering_rank.py --dump-model-rows` from `LAYOUT_OPMIX` + `ARCH_PROFILES` (2026-11-25; + the four bf16 -> fp4 stage-3 spellings and the MODE_MERGING cost on 2026-11-26); **provenance=model**: a proposal per arch, not a measurement — the A6 weights proposal of [arch-paths.md](arch-paths.md). Metric `issue_bound` = issue slots per unit of work (256 values, 512 for the re-quantize stage) |
| `layout_work` (working layouts) | A5 / A6 | 72 / 4 | this box 2026-11-24…26 (three rows carry the 2026-11-26 refinement of their spelling), JieonYoon's `msd_p1e_pass2_vf`, `tconvert_bench`, A6 deck cells. Strategy = `kind_layout`: `baseline_*` as written · `in_*` only inputs moved · `out_*` only the output conversion moved · `mid_*` intermediate (both ends moved) |
| `kernel_baseline` | A5 / A6 | 32 / 12 | quant scorecard (study dumps), fresh reruns, this box CANN 9.1 runs of 2026-11-23 |

Added by the 2026-11-24 pass on the box this skill was written on (CANN 9.1):

| family | arch | rows | source |
|---|---|---|---|
| `convert_pack` local grid (`LsMergeSweepKernel`, s1/s2 × U 1/2/4 × W 0/1/2/4/8) | A5 | 30 | `measure_variants.py`, `measured_on` carries the box name |
| `convert_pack` real kernel (`LsVar_QuantBf16toMXFp8`: s1u1 / s2u1 / s1u2 / s2u2) | A5 | 4 | same |
| `convert_pack` / `kernel_baseline` from the DSL-side study (`VcvtMergeModeFp32`, square quant) | A5 | 6 | `msprof simd_busy.py`, 2026-09-24 |
| `convert_pack` real-kernel spellings (`QuantBf16toMXFp4Kernel`: four NaN handlings × the scale-table store; `QuantFP32toMXFp8CeilKernel`: the store) + their `kernel_final` rows | A5 | 13 + 3 | 2026-11-26, `measure_variants.py` / `measure_exu.py`; the applied spelling is `intlv16_table_no_nan` (533 / 936) and `intlv32_table` (1214) |

The ranker prefers rows from the box it runs on whenever a cell has them, and never averages across
boxes (`LS_BOX=published` forces the transcribed table).

Not in the table because it was never measured: the deferred-pack reduce variant, the A6 broadcast
numbers for B16 non-contiguous per tile, any A6 cell for the MSD layout routes, A5 broadcast numbers.

## 3. Architecture parameters

| property | A5 (DavidV100, 3101) | A6 (DavidV121, 9201) | source |
|---|---|---|---|
| vector EXUs | 2 (EXU0, EXU1) | 3 (EXU0, EXU1 + EXU2 = LNQ) | `A6_ISA_EXU_presentation.md` |
| queues | EXQ0 + EXQ1 (depth 13) | EXQ0 + EXQ1 (depth 16) + LNQ (depth 13) | same |
| dispatch | dual (`max_exq_disp_num=2`) | up to 3/cycle, OOO over 68 physical VREGs | same |
| SLIDE class (`vintlv/vdintlv/vselr/vpack/vcmax/vcadd/vcgmax`) | pinned to EXQ0, steals its slot | LNQ | same |
| LNEXP (`vexp/vexpdif/vdiv/vsqrt/vln`) | on both EXQs, thpt 4 | LNQ only, thpt 2 | same |
| `MODE_MERGING` | **no** → s0/s3 unspellable | yes (`depmgr` "cvt merge") | `merge_mode_summary_marp.md` |
| `vselrv2` | no | yes (B8+B16), 10 cy @ 1/cy | `vselrv2_vcgmaxv2_marp_v2.md` |
| architectural VREGs | 32 (the compiler's budget) | 32 | `merge_mode_report_gen.txt` Part 10 |
| physical VREG pool | 36–68 (varies with U) | 68, never exhausted | `merge_mode_summary_marp.md` slide 8–9 |
| UB | 256 KB / AIV | 384 KB continuous | `A6_ISA_EXU_presentation.md` |
| vector I-cache | 16 KB / 4-way | 8 KB / 2-way | same |

Latency / throughput (f32 unless noted) — `A6_vector_changes_v2.md` appendix:

| op | A5 lat/thpt @ FU | A6 lat/thpt @ FU |
|---|---|---|
| `vadd` / `vmax` | 4/1, 3/1 @ ADD | same @ ADD (EXQ pair) |
| `vmul` / `vmadd` | 5/1, 6/1 @ MUL | same @ MUL |
| `vfma` family | — | 6/1 @ MUL, 7 variants |
| `vabs_fp` | 2/1 @ LUT | 3/1 @ MOV |
| `vexp` | 13/4 @ LNEXP (EXQs) | 11/2 @ LNEXP (LNQ) |
| `vcgmax` (group stage) | 10/1 @ VEC | 5–6/1 @ ADD_CONV (EXQ) |
| `vcmax` (cascade) | 13–14/1 @ VEC | 10/1 @ SLIDE (LNQ) |
| `vpack` | 8/1 @ VEC | 8/1 @ SLIDE (LNQ) |
| `vintlv` / `vdintlv` | 8/1, 1 instr @ VEC | 8/1, **2 instrs** @ LNQ |
| `vselr` | 13 cy @ 1/4 cy, SLIDE | same |
| `vselrv2` | — | 10 cy @ 1/cy, SLIDE/LNQ |
| `vlds E2B` / `BRC` | ~9 cy, LSU, 1/cy | same |
| `vld` NORM / `vst` | 9–10 / 9, 1 per cycle | same |

(These CA-model figures differ from the instruction-level latencies validated on the A5 simulator
in [`../../architecture/a5-vector-pipeline.md`](../../architecture/a5-vector-pipeline.md) §2.3 —
different measurement definitions. Use each table only against numbers from its own source.)

## 4. Workload bins

Shares and population: [search-method.md](search-method.md) §3. The ranker maps a bin to the grid
W that represents it (`0→0, 1→1, 2-3→2, 4-5→4, 6-12→8`) and interpolates for W in between.

## 5. DP parameters and calibration

`vcvt_dp_selector.py` as embedded in `merge_mode_report_gen.txt` Parts 5–8c, with the Part-6 revision.

| parameter | value | grounded in |
|---|---|---|
| `P_PORTS` | 2 | ADD_CONV issue ports (EXU0+EXU1) |
| `SRC_LIVE` | 8 | source regs live at the narrow stage |
| `VREG_BUDGET` | 32 | architectural budget (`pem_rvec_reg.cc`) |
| `CONV_FU` / `FU_CONTENTION` | ADD_CONV / 0.40 | fill lost when the workload shares the convert's FU |
| `U_MERGE_CAP` / `OVERLAP_PEN` | 4 / 3.0 | overlapping MERGE chains (original model only) |
| `HIDDEN_RESID` / `EXPOSED_PEN` | 0.10 / 1.00 | residual friction / uncovered bubble |
| `WORK_COST` / `DISCOUNT_K` | 1.00 / 0.05 | marginal workload cost, depth discount |
| `INSTR_K` / `STORE_K` | 0.15 / 0.05 | per EXU instr / per store |
| `SLACK_REWARD` / `SPILL_PEN` | 0.02 / 1.5 | hiding headroom / per reg over budget |
| `SPILL_BAR_COST` | 2.0 | SMEM_BAR stalls per spill pair (measured 1.5–2.8) |

Calibration state, on the A6 grid with this transcription:

| check | result |
|---|---|
| DP argmin == measured joint optimum | **4 / 5** (W = 0, 1, 2, 8) |
| the miss (W = 4) | DP picks u4s0 = 898 vs measured u1s3 = 893; DP ranks the true optimum **13 / 16** |
| Pearson r (DP cost, busy cycles), 70 non-cliff cells | 0.97 |
| pairwise order inversions inside one W (12 candidates, 66 pairs) | W0 13 · W1 1 · W2 4 · W4 18 · W8 13 |
| never selects merge at U=8 (revised model) | yes (`arch_spill_penalty`) |

Honest limits carried over from the source: `SPILL_BASE = (U−4)·D·8`, the inverted-U `w_factor`
and `FU_CONTENTION = 0.40` are fits, not derivations; the model assumes an EXU-bound loop and says
nothing about an LSU-bound one.

## 6. Per-bin picks and the fixed picks' expected regression

Per-bin best (U ≤ 4), from `scripts/update_weights.py bins`:

| bin | W | share | A6 best | A5 best |
|---|---|---|---|---|
| 0 | 0 | 28 % | s3u4 417 | s2u1 442 |
| 1 | 1 | 3 % | s3u4 500 | s2u1 456 |
| 2-3 | 2 | 21 % | s0u4 628 | s2u1 495 |
| 4-5 | 4 | 19 % | s3u1 893 | s2u1 567 |
| 6-12 | 8 | 30 % | s0u4 1196 | s2u1 645 |

Expected regression of a *fixed* (strategy, U) against the per-cell optimum, under the bin shares:

| A6 pick | E[regression] | E[cycle gap] | | A5 pick | E[regression] | E[cycle gap] |
|---|---|---|---|---|---|---|
| s3u2 | **+1.07 %** | +7.2 | | s2u1 | **+0.00 %** | +0.0 |
| s0u4 | +1.01 % | +4.8 | | s2u4 | +53.46 % | +317.9 |
| s3u4 | +1.95 % | +16.5 | | s2u2 | +58.71 % | +349.0 |
| s2u4 | +5.21 % | +44.9 | | s1u4 | +58.61 % | +349.0 |
| s1u4 | +5.84 % | +46.9 | | s1u2 | +64.97 % | +386.3 |
| s2u2 | +7.84 % | +70.4 | | | | |

- A6: a single spelling for every kernel costs about +1 %; the deck's deployed pick (s3·U2) and
  s0·U4 are indistinguishable on these cells. The deck quotes +0.7 % / +4 cycles for s3·U2 — not
  reproducible from the published cells (→ [search-method.md](search-method.md) §10.2).
- A5 (transcribed table): one spelling is optimal in every bin — **s2 zeroing·PK2 at U=1**; any
  unrolled spelling costs 53–65 % on average there.
- A5 on the box this skill was written on: s2 ≈ 9 % cheaper than s1 at every density; unrolling
  costs 2–5 %, not 46–105 %. The ordering holds, the magnitudes do not transfer
  (→ [reports/pto-vmi_quant_dequant.md](reports/pto-vmi_quant_dequant.md) §3).
