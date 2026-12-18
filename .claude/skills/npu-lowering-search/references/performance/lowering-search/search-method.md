# Lowering search — the formal process

> **Scope**: A5 (NPU_ARCH 3101, `Ascend950PR_9599`) and A6 (David V121, NPU_ARCH 9201, `dav_9201`) SIMD kernels.
> **Reference exploration**: the VCVT convert+pack merge-mode study (`csjlchen/pto-vmi/docs/merge_mode_4slide_marp.md`,
> `merge_mode_summary_marp.md`, `merge_mode_report_gen.txt`, `merge_mode_pareto.csv`, `A6_vector_changes_v2.md`).
> **Numbers** carry a stack label: `[A5-sim]`, `[A6-sim]`, `[chip]`; every estimate carries a provenance tag.

A **lowering decision** is a stage of a kernel that has two or more legal spellings computing the same
result — "the code is the decision". Examples, each already measured somewhere:

| family (`weights.csv`) | the decision | candidates |
|---|---|---|
| `convert_pack` | how a narrow convert re-packs into a register | s0 MERGING · s1 ZEROING · s2 ZEROING·PK2 · s3 MERGE·PK2, each × unroll U |
| `broadcast` | how a per-group scale reaches every lane | `vselr` · `vselrv2` · `vlds E2B` · `vlds BRC` |
| `reduce_split` | how a group reduce is spelled | monolithic `vcgmax` · `vcgmaxv2`+`vpackv2` · balanced tree · … |
| `layout_residual` | where elements sit in registers at the elementwise step | natural · PART-held · DINTLV-half · vselr-gathered |
| `layout_convert` | layout held through a widen/narrow round trip | PART-held · natural · custom-middle |
| `layout_work` | **which register layout the stage computes in** (the working layout): the output's, an input's, or an **intermediate** one that moves both ends | `in_*` · `out_*` · `mid_*`, per problem archetype |
| `fusion_scale_bcast` | split vs fused reduce+scale+broadcast | split · fused |

The method below turns any such decision into a ranked shortlist and a measurement, and folds the
measurement back into the weights. It does **not** pick a winner on paper: instruction counting
cannot rank these candidates (the divergence is synchronization — `merge_mode_summary_marp.md` slide 8).

→ See [weights.md](weights.md) for the tables, [candidates.md](candidates.md) for the shortlists,
[SKILL.md](SKILL.md) for the sub-skill entry.

---

## 1. Frame — one decision, all its legal spellings

1. Circle the stage: its input layout, its output layout, the consumer that waits on it.
2. Write every spelling as code (a few lines each). If the candidate set is large (layout routes),
   enumerate it mechanically: `scripts/dag_features.py --npu-synth-path …` runs JieonYoon's
   `npu_synth` (occupancy → Dijkstra over same-width permutations → `vcvt` width barrier → meet → pack)
   and turns each route into a candidate.
   **For a layout decision the candidate set is the set of working layouts, and it has three kinds** — cost
   all of them, never only the first:
   - *input-side*: the reference / output layout, every stream brought to it (`in_*`);
   - *output-side*: an input's own layout, the conversion pushed into the last store or one op (`out_*`);
   - *intermediate*: a layout that is neither an input's nor the output's own, reached by moving streams on
     **both** sides part of the way, the store finishing (`mid_*`).
   `lowering_rank.py --family layout_work --arch <a> --enumerate <quant_narrow | dequant_widen | roundtrip_residual>`
   lists them for the archetypes met so far; a search with no `mid_*` and no `out_*` candidate is incomplete and
   the ranker says so. → [../../case-writing/intermediate-layouts.md](../../case-writing/intermediate-layouts.md)
   for the lane algebra, the free moves per stream and the derivations that find intermediate layouts.
3. **Legality per architecture is a hard filter, read from the target arch's
   `__clang_cce_vector_intrinsics.h`** (definition *and* its `__NPU_ARCH__` guard) and the case-writing skills:
   - A5 has no `MODE_MERGING` → s0/s3 are unspellable (`merge_mode_summary_marp.md` slide 14).
   - `vselrv2` is A6-only, B8+B16 only; `E2B` has no B8 form; `E2B_B32` fills only 32/64 lanes
     (`vselr_broadcast_marp.md` slide 2).
   - **Legality is not cost.** When the target is not supposed to support an instruction or a mode, read what
     the header emits for it and count that: `MODE_MERGING` on anything but the 7-argument convert on A6 is
     the op + one select, on A5 and on A6 (scalar `vdup` on A5 is the exception) —
     [arch-paths.md](arch-paths.md) §5b.

## 2. Features — read the DAG of each candidate

For every candidate record the structural features; they drive both the estimate and the hazards.

| feature | meaning | why it matters |
|---|---|---|
| **D** — chain depth | serial RAW steps on a shared destination the consumer waits on | uncovered bubbles = stalls when nothing else is in flight |
| **n per queue** | EXU instrs per output register, split EXQ (ADD_CONV/MUL/MOV) vs LNQ (SLIDE/LNEXP) on A6; SLIDE is pinned to EXQ0 on A5 | the one cost no schedule recovers |
| **r, accumulates** | destination registers per window; whether they stay live across the chain | live-range overlap against the **32 architectural** VREGs |
| **stores, loads** | count per window and dist modes | LSU stores 1/cycle; `PK_B32`/`NORM_B8` are store dist modes (LSU), not EXU ops |
| **W** — workload density | independent EXU fill ops between the producer and the consumer, per window | the axis the optimum moves with — a property of the *kernel*, not of the convert |

## 3. Workload — bin the kernel, don't just name it

W is binned against 240 real convert+pack kernels (`merge_mode_4slide_marp.md` slide 2):

| bin | share | what lives there |
|---|---|---|
| W = 0 | 28 % | bare casts — load → convert → store |
| W = 1 | 3 % | affine casts — convert → mul/add → convert |
| W = 2–3 | 21 % | dequant + bf16-input quant |
| W = 4–5 | 19 % | fp32-input quant + sigmoid / silu |
| W = 6–12 | 30 % (mode) | FA softmax + fused activation casts (gelu / swiglu / rope) |

Also record the context that flips decisions inside a bin: the FU type of the fill (same-FU as the
convert contends for its ports), baseline register pressure P0 at the decision point, LSU pressure
(0 / 4 / 8 concurrent load-store pairs), group size, tile size.

## 4. Estimate — three levels, always tagged

`scripts/lowering_rank.py` resolves each candidate's expected cost in this order:

| tag | how | trust |
|---|---|---|
| `measured` | a cell exists for (arch, family, W, strategy, U) | the number |
| `interp` | linear in W between measured grid points (clamped outside the grid) | shape of the curve |
| `model` | measured cell × DP-cost ratio, for P0 > 0 or a latency-aware fill profile | ordering only |
| `-` | nothing to anchor on | unmeasured — say so |

**What the DP is for, and what it is not for.** The structural DP (transcribed in `lowering_rank.py`
from `merge_mode_report_gen.txt` Part 8c) reproduces 4 of 5 measured A6 joint optima — but that is
top-1 agreement. At its one miss (W=4) it ranks the true optimum **13th of 16**; it lands within 5
cycles only because its own pick happens to be a near-tie (898 vs 893). Across the 70 non-cliff A6
cells its cost correlates with measured cycles at r = 0.97, yet inside one W it misorders 1–18 of 66
pairs. So: **the measured grid picks; the DP only anchors cases off the grid**, and a DP-anchored
shortlist must be measured before it is believed.

## 5. Shortlist — the best few, not the best one

```
shortlist = every candidate with expected cost <= (1 + tol) * best      (tol = 0.33)
            best first, at most 4, at least 2 (the second is the control)
excluded   candidates behind a measured cliff (merge strategies at U=8)
reference  the baseline is always measured alongside and never shortlisted
```

Why a band and not a rank: the grid is synthetic and one family; on a real kernel the ordering inside
the band is unknown until measured, while candidates outside it lose by too much to be worth building.
On the measured merge grid the rule prunes exactly the costly corners (below).

## 6. Implement — variants of one kernel

Write every shortlisted candidate as a variant of the *same* kernel, selected by a path enum /
`if constexpr` / template parameter, against the same golden — the way `msd_p1e_pass2_vf` carries six
layout paths and `VcvtMergeModeKernel` carries the strategies. Same data, same toolchain, same box.

## 7. Verify — one toolchain, one box, golden first

- Run with the repo's runner (`python3 run_st.py` after sourcing the CANN env; A5 fast model = the
  simulator `lib` folder). **Fresh reruns matter**: A5 baselines differ by harness and zone (646 vs
  1025 cycles for the same BF16→MXFP4 kernel — `A6_ISA_EXU_presentation.md`), and numbers differ by
  simulator generation (1453 vs 1417 for f32→MXFP8 on 9.1 vs 9.2.2).
- Golden must PASS before any timing is read.
- Extract per stage: `vf_real_execute_time` of the stage's VF, EXU/LNQ issue counts, stall taxonomy
  (`SRC_NOT_READY`, `DST_PORT_LIMIT`, `VALU_THRPUT`, `SMEM_BAR`/VREG stall), architectural VREGs in
  use and spill code (`VLDS`+`VSTS`) — → See [../log-analysis.md](../log-analysis.md).
- One VF per stage where possible: a whole-kernel number mixes the stage under test with everything else.
- **The number must be explained by its instruction stream.** `vf_real_execute_time` is the wall-clock of
  the VF section: scalar prelude, data-cache misses, the wait for the input DMA and ≈ 30–50 cycles of VF
  entry and exit are all inside it. Per VF block, divide the reported cycles by the dynamic number of
  vector instructions (`core0.veccore0.instr_log.dump`; `measure_variants.py` fills `instrs` / `ipc`).
  More than ≈ 6 cycles per instruction without LNEXP-class work means the number is *not* vector work —
  a 256-element control reported 587 cycles for 49 instructions behind a cold data-cache miss and a
  `DCCI` (2026-11-25); a block under ≈ 130 cycles is at the entry / exit floor.
- **State the tile, and take shapes from `main.cpp` / the data files, never from a case name**
  (`case…_4` instantiated 8 blocks; `case0_…_8192` held 32,768 elements). Put rows × cols, elements
  and in / out bytes in the report header.
- **Cross-check against the repository's own performance table** before believing a gain: same kernel,
  same tile, same metric? (One report's A5 dequant rows count a single VF of a two-VF kernel; two of its
  quantize numbers were for kernels that were wrong in general.) A control far above the published
  number for the same code is a finding, not a baseline.

## 8. Document and update the weights

- Report from the template in [SKILL.md](SKILL.md); file it under `reports/`.
- Append the rows: `scripts/update_weights.py append --rows <csv> --write` (dry run by default; one row
  per candidate, `provenance=measured`, stack label + `measured_on` filled in).
- Score the model: `scripts/update_weights.py residuals --predictions <rank json> --measured <rows>
  --elements <N>` prints predicted vs measured per candidate, top-1 hit, shortlist hit, the regret of
  the predicted best, order inversions, and a verdict (`accurate within tol` / `MODEL MISS`).
- Recalibrate only on evidence: a measured winner outside the predicted band, or a systematic sign
  error in the deltas, is a model miss — write it down, adjust the DP coefficients or add the context
  axis that explains it, and re-run `tests/`.

---

## 9. Worked examples

### 9.1 Convert+pack (the template) — `family=convert_pack`

80 A6 cells + 40 A5 cells of `busy_cycles` for a 16,384-element slice (`merge_mode_pareto.csv`).

A6, U=8 excluded by the register-budget policy:

| W | best | shortlist within 33 % | pruned |
|---|---|---|---|
| 0 | s3u4 417 | s3u4, s2u2 418, s2u4 418, + a three-way tie at 420 (s2u1 / s1u2 / s1u4) | s0u2 590, s0u1 1062 |
| 1 | s3u4 500 | s3u4, s3u2 503, s0u4 517, s2u4 529 | s0u1 1071 |
| 2 | s0u4 628 | s0u4, s3u2 630, s3u4 652, s2u2 685 | s0u1 1144 |
| 4 | s3u1 893 | s3u1, s0u4 898, s0u2 902, s3u2 915 | s0u1 1193 |
| 8 | s0u4 1196 | s0u4, s3u2 1198, s3u1 1199, s0u2 1209 | none |

A5 (only s1/s2 encodable):

| W | shortlist within 33 % | pruned |
|---|---|---|
| 0 | s2u1 442, s2u2 442, s2u4 442, s1u1 444 | none |
| 1 | s2u1 456, s1u1 482, s2u4 555, s2u2 569 | none |
| 2 | s2u1 495, s1u1 517 | every U≥2 cell (720–753) |
| 4 | s2u1 567, s1u1 585 | every U≥2 cell (1003–1116) |
| 8 | s2u1 645, s1u1 678 | every U≥2 cell (1261–1389) |

Readings: on A6 the deep-chain spellings (s0) are only competitive once something is in flight and
unrolled. On A5 the answer is the s2 pair form at U=1 — the spelling `cce/a5/VcvtMergeModeKernel`
deploys — but the published table's size for the unroll penalty did not reproduce on another box
(§10.15), so treat "never unroll on A5" as unconfirmed.

**Real-kernel check (A5, CANN 9.1, one box):** `QuantBf16toMXFp8Kernel` stage 3 is exactly the s1
slice; switching it to s2 took the whole kernel 859 → 809 SIMD cycles (−5.8 %, golden PASS), and
the four variants landed within one cycle of the local synthetic slice
(→ [reports/pto-vmi_quant_dequant.md](reports/pto-vmi_quant_dequant.md)).

### 9.2 Group broadcast — `family=broadcast` (A6, 37 cases)

Legality first, pressure second, overlay last (`vselr_broadcast_marp.md` slides 9, 11; `vselrv2_vcgmaxv2_marp_v2.md` slide 4):

| scenario | shortlist (measured ticks) | pruned |
|---|---|---|
| B16 contiguous, LSU free | `e2b` 260, `vselrv2` 286 | `vselr` 643 |
| B16 contiguous + downstream `vmul` | `e2b` 183 | `vselrv2` 231 (310 in the first deck), `vselr` 568 |
| B16 non-contiguous / in-register, B8 | `vselrv2` | `vselr` (2.1–2.8× slower) |
| B32 per-tensor | `brc` 287 (128²) | `e2b` 335 (half-VL), `vselr` 1067 |
| B16 under LSU saturation (≥ 4 pairs) | all three converge within 1 % — nothing to choose | — |

### 9.3 Reduce split — `family=reduce_split`

| kernel | arch | shortlist | note |
|---|---|---|---|
| AbsReduceMax 128×256 | A5 | `monolithic` u1 462, u2 439 | |
| | A6 | `v2_split` u2 488, u1 553 | unroll is scheduling, not chain shortening: identical 642-issue stream |
| ReductionShape G=32 bf16 | A6 | `v2_split` u2 488, u1 553, `balanced` u1 555 | balance bought nothing (2.5:1, +40 % issues, dead even) |
| DequantHiF4 | A6 | `intlv_free` 501 | `demux_baseline` 763 — the whole 1.5× is removed LNQ work |
| stage-3 quantize→MXFP8 | A6 | `merge2pk` 870 | +512 LNQ issues cost +19.2 % (`intlv_demux_merge` 1037) |

"An idle LNQ is frequently optimal" — keeping three queues busy is not the objective.

### 9.4 Residual layout (MSD) — `family=layout_residual`

A5, 256×256, Σ `vf_real` over VF windows: best `intermediate` 3,184; band = 4,235 →
**intermediate, opt 3,772, intermediate_selr 3,975, route2 3,982** — a four-candidate shortlist
(`baseline_fused` 4,461 pruned; the split `baseline` 3,450 is the reference).
→ See [reports/msd_p1e_pass2_a5.md](reports/msd_p1e_pass2_a5.md).

### 9.5 Working layouts — `family=layout_work`

The same decision as §9.4, generalised to every stage with a layout choice: the working layout `W` where the
stage computes, costed as `Σ moves(stream → W) + moves(W → output)`. The strategy names carry the kind
(`baseline_*` as written · `in_*` only inputs moved · `out_*` only the output conversion moved · `mid_*`
intermediate: both ends moved). **Not a default**: of the 25 A5 problems with ≥ 2 measured layouts the intermediate is the best found in 17 of 25
(input-side 5, output-side 1, ties 2), and in 2 of the 6 problems where a one-end move leads no intermediate
has been built yet — open searches, which `--family layout_work` lists and `SEARCH INCOMPLETE` flags. The
tally is printed by the ranker from `weights.csv`; the docs quote it verbatim. The dequantize side shows both
outcomes with one layout (`UNPK_B8` + `PART_P0` / `PART_P2`): it halves the special-mode loads and the stores,
which pays where those are the bound (388 → 308, 662 → 542, 668 → 600, 410 → 328) and does not where the
as-written loop already has few of them (795 → 916) — count them at the framing step.
**The same layout is costed per architecture** ([arch-paths.md](arch-paths.md)): `ARCH_PROFILES` +
`LAYOUT_OPMIX` → `issue_bound(mix, arch)`; the A5 bound reproduces the ordering of all seven measured
dequantize comparisons (measured / bound 1.1–1.6), and for the one kernel where the intermediate lost on A5
(5 special loads per 256 values) the A6 bound proposes the opposite — a proposal to measure, not a weight. What decides is the architecture (A5: SLIDE on EXQ0; A6: LNQ,
`MODE_MERGING`) and the workload (element-width chain, store-bound, DMA-bound, share of the stage, the cold
stream). → [../../case-writing/intermediate-layouts.md](../../case-writing/intermediate-layouts.md) §5–6.

| problem (A5 unless noted) | as written | best found | kind |
|---|---|---|---|
| MSD pass-2 slice (author's box) | 3,450 | **3,184** | `mid_pair_dintlv_half` |
| MSD whole panel (this box) | 7,514 | **7,176** | `mid_pair_dintlv_half` |
| bf16 → fp8 / +Ceil, bf16 → fp4 (+epilogue, 128×256), bf16 → NVFP4, f32 → fp8 (+Ceil), f32 → fp8 tile max | 859 / 994 / 249 · 1,036 · 1,906 / 1,154 / 1,453 · 1,493 / 220 | 809 / 945 / 166 · 649 · 1,156 / 797 / 1,154 · 1,226 / 164 | `mid_*` |
| fp8 → f32 32×256 · fp8 → f32 / bf16 128×128 · fp4 → bf16 128×128 | 585 · 662 / 668 · 410 | **308 · 542 / 600 · 328** | `mid_unpk8_eo_intlv_store` · `mid_unpk8_eo_merge` · `mid_unpk8_pair_intlv_store` |
| f16 scale multiply + re-interleave | 498 | **439** | `out_eo_intlv_store` |
| fp8 → f32 32 K values · fp8 → bf16 / f16 16 K · fp4 → f32 128×128 | 1,887 / 985 / 995 · golden FAIL | **795 · 510 / 510 · 587** | `in_linear_unpk4_scale_relayout` · `in_linear_unpk4_pk_store` (the intermediates lost: 916; 550 / 550) |
| fp4 → bf16 → fp4 round trip, isolated · fp4 → bf16 widen, isolated | 895 · 359 | **595 · 341** | `in_fullPART` (the intermediates lost: 1,402) |
| f32 → fp4 · fp8 → f32 scale table only | 1,531 · 662 | as written | `in_*` (the intermediates lost) |

---

## 10. Hazards — where the sources disagree or the intuition fails

1. **"A5 always s2 at U=4" is wrong.** `merge_mode_timeline.md` Appendix D says it; the measured cells
   and the `cce/a5/VcvtMergeModeKernel` header both say U=1 at every W. Follow the cells.
2. **The deck's fixed-pick number is not reproducible from its own table.** Slide 2 of the 4-slide deck:
   s3·U2 = +0.7 % / +4 cycles. Recomputed from `merge_mode_pareto.csv` with the published bin shares:
   +1.07 % / +7.2 cycles — and s0·U4 (+1.01 % / +4.8) is statistically the same pick. The within-bin
   W distribution behind the deck's figure is not published.
3. **There is no EXQ:LNQ ratio target.** The ISA deck states a "2:1 law"; `A6_vector_changes_v2.md`
   retracts it: "balanced variants were not reliably faster — case1 was balanced and finished even;
   merge2pk is maximally unbalanced and wins". The deciding quantity is *slide share*.
4. **The DP's 4/5 is top-1 agreement, not ordering** (§4). Never let it choose candidates.
5. **Store dist modes are not EXU ops.** `PK_B32`/`NORM_B8` only rebuild the write mask
   (`pem_rvec_lsu.cc`); the EXU op is `VPACK` (SLIDE, lat 8). Treating them as an EXU cost was a
   category error in the first DP (`merge_mode_report_gen.txt` Appendix C).
6. **Three register levels — only one matters.** 32 architectural (the compiler's budget, the
   constraint) · 68 physical OOO (never exhausted: ≥ 1 free in every cell) · ~80 `phy_reg` inference
   (an overestimate). The cliff cases have *more* free physical registers: stalled, not starved.
7. **The cliff is live-range overlap, not register count.** s2 touches all 32 architectural VREGs at
   U=8 and spills zero (D=1, short live ranges); s0 with the same count overflows (D=4).
8. **The cliff's W-dependence is an inverted U** — worst at W=2, not W=8.
9. **A6 ISA deck vs A5 code on `PART_P0..P3`.** `A6_ISA_EXU_presentation.md` lists them as A6-only,
   but A5 kernels in this repo use `PART_P0..P3` f32→fp8 and run on the A5 simulator
   (`tconvert_bench` D1/D2/D6, `VcvtMergeModeKernel`). Verify each dtype pair in the header.
10. **`vselrv2` + `vmul` has two numbers** (310 vs 231 ticks) from two measurement rounds; unresolved.
11. **Synthetic ≠ real.** The grid uses uniform dummy fill; `VcvtMergeModeKernel` case1 (the real
    FaDnSoftmax tail, W≈6) is the only real-workload A5 cell. Treat every bin mean as a prior.
12. **Never average a strategy across scenarios** (the ranker refuses): B8 / B16 / B32 broadcasts
    have different candidate sets and different winners.
13. **Label the stack.** A6 cells here come from the `dav_9201` CA model on another box; a box
    without that model cannot verify them — say "unverified" rather than transferring A5 numbers.
14. **`predictor.py` is stale and A5-only** (no `PART` variants, no store-count correction, no A6
    symbols) — do not use it to rank these candidates.
15. **Numbers do not transfer between boxes.** The published A5 grid (author's box) says s2 ≈ s1
    and that unrolling costs 46–105 % once W ≥ 2; re-measured on another box with CANN 9.1 the same
    slice gives s2 9 % cheaper and unrolling +2–5 %. The ranker therefore prefers this box's own
    cells whenever it has them and never averages across boxes (`LS_BOX=published` forces the
    transcribed table). → [reports/pto-vmi_quant_dequant.md](reports/pto-vmi_quant_dequant.md) §3.
16. **Report SIMD cycles, never total ticks** — a kernel's wall time is DMA- and prologue-dominated.
17. **Harness trap — dead fill.** A synthetic fill op whose result is never observed is removed by
    the compiler together with its accumulator: every W cell comes out identical and looks
    perfectly plausible. Make the results observable (one store after the loop) and check the
    executed instruction count (`grep -c RV_VADD` in `core0.veccore0.instr_log.dump`).
18. **Variant trap — the wrong kernel still produces a number.** A patch anchored on a phrase that
    also occurs in a file's header comment can delete whole stages; the variant then runs, passes
    timing extraction and fails golden. Always run the unmodified path as a control and diff the
    executed instruction mix against the original before reading any cycle.
19. **One simulator run at a time** — and `pkill -f <pattern>` kills the shell whose own command
    times; use `[b]racketed` patterns or PIDs.
20. **A one-end search is not a search.** Bringing every input to the reference layout, or converting the
    output at the end, are two points of a larger space. Cost the intermediate working layouts too
    (§1 step 2b, §9.5); on A5 that is where 17 of the 25 measured layout problems have their best cell.
21. **Layout facts are per toolchain.** The byte slot a single PART channel writes is not measured (only
    combined leaves are); `P1`/`P2` byte offsets of the fp8/fp4 widening differ between toolchain notes;
    `load-dist-modes.md`'s "`UNPK4_B8` repeats 4×" contradicts six passing kernels on this box. Dump
    registers before building on a lane map. The `offset` argument of a POST_UPDATE load/store is the
    *update step*, not an address offset. "`UNPK_B8` repeats half" is wrong too: it zero-extends to 16-bit
    lanes, which is what makes the `PART_P0` / `PART_P2` even / odd streams of §9.5 work.
22. **A case golden is not a reference.** `AntiMxQuantDintlvB8Vf` bf16 / f16 passed a wrong lane order for
    weeks: the harness never read its input (`gen_data.py` wrote 4× larger files than the test reads; the
    unchecked `ReadFile` refuses an oversized file), the golden held ±inf in half of its entries, and
    `ResultCmp(..., 0.5f)` allows mismatches in 50 % of the elements. Before believing a PASS, audit
    `output_y.bin` against a numpy reference — a lane-order bug is an exact permutation of it.
    → [../../workflows/runner.md](../../workflows/runner.md).
23. **A filter that matches nothing is a PASS with someone else's number.** gtest prints
    `[  PASSED  ] 0 tests`, the exit code is 0, and the runner summarises the previous run's logs.
    `measure_variants.py` now refuses a run with zero tests; a plan written by hand needs the case names
    copied from `main.cpp`.
24. **Regenerating a variant folder deletes its build directory** — logs and `output_y.bin` included. Audit
    the outputs before re-running a generator, or keep the audit in the measurement plan.
25. **A cycle number can be mostly not vector work.** `vf_real_execute_time` is the wall-clock of the VF
    section. A scalar cold data-cache miss plus a `DCCI` that the compiler places *before* the first vector
    instruction turned a 49-instruction control into "587 cycles", and a first pass explained the
    resulting −83.5 % as register pressure — with the block counts also taken from the case names
    (swapped). Rules in §7: cycles per issued vector instruction, tile from `main.cpp`, cross-check
    against the published table.
26. **A refinement of a spelling is not a new working layout.** A schedule change, a table built in one
    pass instead of two, a store mode swapped for its 2-source dual: file it on the row of the layout it
    refines. A new `in_*` row for it turns a settled problem into a "compared" one and moves the tally
    (seen 2026-11-26: 17 of 25 became 17 of 28; the doc-consistency test caught it). Schedule variants
    that lose are not layouts at all — they go into the per-case report.
27. **"It compiles" is not "the hardware has it".** For an instruction or a mode the target is not supposed
    to support, open the compiler header and price what it emits (user's rule, 2026-11-26).
    `MODE_MERGING` on a non-convert op costs the op + one select on A5 and on A6; in the bf16 → fp4
    stage 3 that made the "NaN forcing is nearly free" assumption 3 of 11 instructions per 256 elements —
    work for a code the standard leaves undefined (the forcing was dropped the same day: 633 → 533).

→ See [../prediction.md](../prediction.md) for roofline bounds, [../../case-writing/convert-patterns.md](../../case-writing/convert-patterns.md)
Part II for the convert spellings, [../../architecture/a6-vector-pipeline.md](../../architecture/a6-vector-pipeline.md)
for the A6 latency table.
