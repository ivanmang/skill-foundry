# MSD residual layout (`msd_p1e_pass2_vf`) — A5 measured, A6 predicted

Source: `JieonYoon/pto-isa/tests/npu/a5/src/st/testcase/msd_p1e_pass2_vf/README.md`,
`LAYOUT_AND_MATH.md`, `vf_timing.md`; `kernels/manual/a5/msd_quant_panel_vec/vf_op_analysis.md`.
Stack `[A5-sim]` `Ascend950PR_9599` camodel, 256×256, author's box. Transcribed into
[`../weights.csv`](../weights.csv) (`family=layout_residual`). Nothing here was re-measured.

## The decision

`r = x − dequant(q1)·α`, then `q2 = RN_FP4(r·β_rcp)` with x bf16 in natural order and q1 packed FP4.
`vcvt` FP4→BF16 `PART_P0..P3` emits a *channelized* order (lane n reads mxfp4 slot
`8·⌊n/2⌋ + 2k + (n mod 2)`), so x and dequant(q) must be moved to a shared lane layout before the
subtract — and that choice fixes how the MX-32 scales must be broadcast and how q2 re-packs.

| candidate | residual layout | how x gets there | how q gets there | pack |
|---|---|---|---|---|
| `baseline` (reference, split) | natural | `vlds NORM` | `vselr` (ror8) before the widen | natural → store + reload |
| `opt` | full PART | `vlds DINTLV_B32` ×2 + `vdintlv` | `vlds NORM`, untouched | 4 × `vcvt` + 3 `vor` + NORM store |
| `intermediate` | DINTLV half, cross-tile | `vlds DINTLV_B32` only | two q tiles joined by `vintlv(u16)` | 2 × `vcvt` + `vor` + `PK_B32` |
| `intermediate_selr` | DINTLV half, in-tile | `vlds DINTLV_B32` only | half-interleave `vselr` on q | as intermediate |
| `route2` | hybrid (synthesizer find) | mix of half and full-PART residuals | — | NORM store |
| `baseline_fused` | natural, fused | — | — | — |

## Measured (Σ over VF windows)

| variant | vf_real | kernel ticks | num_inst | IPC | vector_util | VSELR / VINTLV / VDINTLV | in 33 % band |
|---|---:|---:|---:|---:|---:|---|---|
| **intermediate** | **3,184** | **12,384** | 4,501 | 1.41 | 75.0 % | 0 / 64 / 0 | yes |
| baseline (ref) | 3,450 | 17,019 | 4,827 | 1.40 | 74.0 % | 128 / 256 / 0 | reference |
| opt | 3,772 | 13,102 | 5,077 | 1.35 | 72.6 % | 0 / 0 / 512 | yes |
| intermediate_selr | 3,975 | 13,160 | 4,959 | 1.25 | 67.5 % | 128 / 0 / 256 | yes |
| route2 | 3,982 | 13,464 | 5,141 | 1.29 | 69.6 % | — | yes |
| baseline_fused | 4,461 | 13,786 | 5,083 | 1.14 | 60.1 % | 128 / 256 / 256 | no (+40 %) |

**Shortlist: intermediate, opt, intermediate_selr, route2.** The split baseline's wall time is
inflated by a residual GM dump used only for the golden compare.

Same order in the vec-only panel (`MsdQuantPanelVec256`): intermediate 7,155 < baseline 7,514 <
opt 7,759 `vf_real`. Isolated quant body (P1d/P2d): DINTLV_B32 + PART_P0/P1 + `vor` + `PK_B32`
1,653 vs DINTLV_B16 + `vintlv` + 2 × `PK4_B32` 2,793 (−40.8 %) at equal EXU count.

## Why intermediate wins on A5

+4.5 EXU instructions per iteration separate `opt` from `intermediate`: `opt`'s `vdintlv` on x
*and* on both the α/β broadcasts, plus one extra `vor`. On A5 SLIDE is pinned to EXQ0 at 1/cycle
and EXQ0 also carries half of the arithmetic, so one `vdintlv` costs the equivalent of two
arithmetic ops.

## The synthesiser, and what it missed

`npu_synth` (Dijkstra over register occupancies → `vcvt` width barrier → meet → pack) finds all
three routes under unit weights and ranks `opt` 17 < hybrid 19 < intermediate 20 per output VL —
**inverted against hardware**, because its `CostModel` is seven 1.0 placeholders and its DAG omits
the scale-broadcast subgraph and the arithmetic. With the companion work added
(`../scripts/dag_features.py --npu-synth-path … --companions`):

| route | plan covers | A5 issue lower bound | A6 issue lower bound | per 512 elements, A5 / A6 |
|---|---|---|---|---|
| full PART (`opt`) | 512 el, 4 residuals | 18 | 14 | 18 / 14 |
| DINTLV half (`intermediate`) | 256 el, 2 residuals | 8 | 7 | 16 / 14 |

On A5 the bound puts the half layout ~11 % under full PART — the measured gap is 16 %. On A6 the
two are equal: the `vdintlv` tax moves from EXQ0 to LNQ.

## A6 — predicted, unverified

No A6 cell exists for any MSD layout. Prediction (`predicted (cost model)`): the four fused
candidates land in one band, `opt` ≈ `intermediate`, because its 512 `vdintlv` leave the EXQ critical
path; `baseline_fused` stays behind on instruction count. Build the same four and measure on a box
with the `dav_9201` CA model before believing it → [README_A6_handoff.md](README_A6_handoff.md).
