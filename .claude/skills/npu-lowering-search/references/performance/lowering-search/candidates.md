# Candidates — what to build, per family, per architecture, per workload bin

Every line is a **shortlist**: the candidates expected within 33 % of the best, best first, at most
four, at least two. Read the confidence column before building anything.

Confidence labels: **measured** = every candidate has a cell on that arch; **transferred** = cells
exist on the other arch only; **unmeasured** = no cell on either arch — the candidate set itself is
the deliverable. Recompute any table with `python3 scripts/lowering_rank.py …`.

→ How the shortlist rule works: [search-method.md](search-method.md) §5. Numbers: [weights.md](weights.md).

---

## 1. Convert+pack (`--family convert_pack`)

### A6 — measured `[A6-sim]`, 80 cells

| W bin | build these | expected busy cycles | what flips the pick |
|---|---|---|---|
| 0 (28 %) | **s3u4**, s2u2, s2u4 (+ s2u1 / s1u2 / s1u4 tie at 420) | 417 · 418 · 418 · 420 | nothing inside 1 %; the choice is free — take the lowest register risk (s2) |
| 1 (3 %) | **s3u4**, s3u2, s0u4, s2u4 | 500 · 503 · 517 · 529 | fill FU type: VMUL fill hides s0's chain, VADD (same FU) does not |
| 2–3 (21 %) | **s0u4**, s3u2, s3u4, s2u2 | 628 · 630 · 652 · 685 | baseline pressure P0 ≥ ~20 drops s0 for the shallower chains |
| 4–5 (19 %) | **s3u1**, s0u4, s0u2, s3u2 | 893 · 898 · 902 · 915 | the DP misses this bin (ranks s3u1 13/16) — measure, do not model |
| 6–12 (30 %) | **s0u4**, s3u2, s3u1, s0u2 | 1196 · 1198 · 1199 · 1209 | nothing flips it inside the band |

Never build on A6: merge strategies at U=8 (arch-VREG spill cliff, 1.6–11×); s0 at U=1 for W ≤ 4
(+34 % to +155 %); s0 at U=2 when W=0 (+41 %). Every other cell at U ≤ 4 sits inside its bin's band —
which is exactly why the band is capped at four. `s3u1` at W=0 lies on the band edge (+32.9 %).

### A5 — measured `[A5-sim]`, 40 cells

| W bin | build these | expected busy cycles | what flips the pick |
|---|---|---|---|
| 0 (28 %) | **s2u1**, s2u2, s2u4, s1u1 | 442 · 442 · 442 · 444 | nothing — all equal |
| 1 (3 %) | **s2u1**, s1u1, s2u4, s2u2 | 456 · 482 · 555 · 569 | — |
| 2–3 (21 %) | **s2u1**, s1u1 | 495 · 517 | — |
| 4–5 (19 %) | **s2u1**, s1u1 | 567 · 585 | — |
| 6–12 (30 %) | **s2u1**, s1u1 | 645 · 678 | — |

Never build on A5: s0/s3 do not exist (no `MODE_MERGING`). The transcribed table also says any
U ≥ 2 loses 45–115 % once W ≥ 2 — **not reproduced on another box** (there U=2 costs +2–5 %), so
that rule is unconfirmed.
Real-workload check `[A5-sim]`: `VcvtMergeModeKernel` s2 4020 vs s1 4079 ticks at W=0 (1.5 %, as the
grid predicts); W≈6 with the real FA-softmax tail: 7731.

**On this box (CANN 9.1, re-measured 2026-11-24):** s2 is ~9 % cheaper than s1 at every density
(505 vs 554 at W=0 … 767 vs 816 at W=8); U=2 is free for s1 and +4 % for s2. Real kernel
`QuantBf16toMXFp8Kernel`: s1u1 859 → **s2u1 809** (−5.8 %, PASS), s1u2 859, s2u2 841 — the local
synthetic slice predicted each delta within one cycle. → [reports/pto-vmi_quant_dequant.md](reports/pto-vmi_quant_dequant.md)

---

## 2. Group broadcast (`--family broadcast`) — A6 measured `[A6-sim]`, A5 unmeasured

| scenario | build these (ticks) | pruned | rule (legality → pressure → overlay) |
|---|---|---|---|
| B16 contiguous, LSU free | **e2b** 260, vselrv2 286 | vselr 643 | contiguous + B16/B32 → `vlds E2B` |
| B16 contiguous + downstream `vmul` | **e2b** 183 | vselrv2 231, vselr 568 | E2B (LSU) overlaps ALU; vselrv2 contends in dispatch |
| B16 real workload 256×256 | **e2b** 655, vselrv2 774 | vselr 2104 | gap grows with tile (2.63× → 3.21× from 64² to 256²) |
| B16 non-contiguous / in-register | **vselrv2** | vselr | `vselrv2`: B8+B16 only |
| B8 | **vselrv2** 106 | vselr 296 | no `DIST_E2B_B8` |
| B16 under LSU saturation (≥ 4 pairs) | e2b 1052, vselrv2 1059, vselr 1062 — nothing to choose | — | LSU util ≥ ~0.7: choice stops mattering; prefer vselrv2 (adds no LSU load) |
| B32 per-tensor | **brc** 287 (128²) | e2b 335, vselr 1067 | one value → `vlds BRC_B32`, zero stalls |
| B32 per-group | **no efficient option** | — | `E2B_B32` is half-VL; `vselr_b32` is the only full-VL spelling |

A5: only `vselr`, `E2B_B16/B32`, `BRC` exist (no `vselrv2`) and none was measured — **transferred**,
legality-level only: contiguous → E2B, per-tensor → BRC, otherwise `vselr`.

---

## 3. Reduce split (`--family reduce_split`)

| kernel | arch | build these | confidence |
|---|---|---|---|
| AbsReduceMax 128×256 | A5 | `monolithic` u1 462, u2 439 | measured |
| | A6 | `v2_split` u2 488, u1 553 | measured — unroll first, it is scheduling not chain shortening |
| ReductionShape G=32 bf16 | A6 | `v2_split` u2 488, u1 553, `balanced` 555 | measured — balance is not a lever |
| DequantHiF4 | A6 | `intlv_free` 501 (+ `demux_baseline` 763 as the reference) | measured |
| stage-3 quantize→MXFP8 | A6 | `merge2pk` 870 | measured — +512 LNQ issues cost +19.2 % |

Open (never measured): deferred pack (`vcgmaxv2` in-loop, one `vpackv2` after) — expected to divide
pack issues by the window count; bank 2R+1W; FMA family.

---

## 4. Residual layout, MSD (`--family layout_residual`) — A5 measured `[A5-sim]`

256×256, Σ `vf_real`: best `intermediate` 3,184; band 4,235.

| rank | candidate | vf_real | SLIDE ops per run | in shortlist |
|---|---|---|---|---|
| 1 | `intermediate` (DINTLV half, cross-tile, `PK_B32`) | **3,184** | 64 VINTLV | yes |
| 2 | `opt` (full PART, 4-way `vor`, NORM store) | 3,772 | 512 VDINTLV | yes |
| 3 | `intermediate_selr` (half-interleave `vselr` on q) | 3,975 | 128 VSELR + 256 VDINTLV | yes |
| 4 | `route2` (synth hybrid) | 3,982 | — | yes |
| — | `baseline_fused` | 4,461 | 256 VDINTLV + 256 VINTLV | no (+40 %) |
| ref | `baseline` (split, residual via UB) | 3,450 | 128 VSELR + 256 VINTLV | reference |

Same ordering in the vec-only panel (`intermediate` 7,155 < baseline 7,514 < opt 7,759).
A6: **unmeasured**. Build the same four: on A6 the 512 `vdintlv` of `opt` leave the EXQ critical
path (LNQ), so the A5 gap between `opt` and `intermediate` should shrink — a prediction, not a result.

## 5. Isolated fp4 quant body (`--family quant_body_fp4`) — A5 measured

`dintlv32_p0p1_vor_pk32` 1,653 vs `dintlv16_vintlv_2xpk4` 2,793 (−40.8 %, same EXU count, LSU
stores 3,072 → 1,536). Build the first; keep the second only as the reference.

## 6. Convert layouts, tconvert_bench (`--family layout_convert`) — A5 measured `[A5-sim]`

Standalone every case is DMA-bound (wall ≈ MTE2+MTE3); only the `simd` column separates recipes, and
it matters **inside a fused kernel**.

| archetype | build these (`simd` cycles) | pruned | rule |
|---|---|---|---|
| 4:1 f32→fp8, store strategy | **D1** vor+NORM_B8 699, **D2** P0P1+vor+PK_B32 697 | D6 P0+PK4_B32 3649 | never ≥ 2 `PK4_B32` stores per loop (R9); D-leaf byte orders differ (DWORD- vs PAIR-interleaved) — the consumer must know |
| 4:1 bf16→fp4, load layout | **E2** DINTLV_B32 1426, E1 DINTLV_B16+`vintlv` 1427 | — | tie standalone; E2 frees 128 EXQ0 slots when fused |
| 1:4 fp4→bf16 widen | **F2** PART-held 341, F1 `vselr`→natural 359 | — | hold PART order iff the intermediate stays in-register and dies before a second convert |
| fp4→bf16→fp4 round trip | **G1** PART-held 595 (+ G2 natural 895 as control) | G3 custom-middle 1402 | hold PART order end to end; G2 pays a UB round trip (192 LD + 384 ST) |

## 7. Fusion: reduce + scale + broadcast (`--family fusion_scale_bcast`) — A6 measured

Fuse only when **all six** hold: ① group = 16 = `vselrv2` block · ② BF16→BF16 (no FP32→FP8 chain) ·
③ baseline per-group, frontend- or barrier-bound · ④ scale compute light (≤ 5–6 ALU ops, no
`vexp`/`vrsqrt`) · ⑤ apply has 3+ ALU ops to fill the broadcast bubble · ⑥ tile ≤ 4096 elements.

| context | split | fused | verdict |
|---|---|---|---|
| DynamicPerGroupScale, group 16 | 1232 | **300** (4.1×) | fuse |
| TQUANT 16×64 / 64×64 | — | −3.2 % / −4.3 % | marginal |
| MXFP8 128×128 / 128×256 | — | +3.5 % / +6.0 % | do not fuse (VREG stall 744 / 1559) |
| MXFP8 32768 elem | — | +49.6 % | do not fuse |
| HiF4 (group 4 ≠ block 16) | — | +10.9 … +61.5 % | do not fuse |

"The dominant failure mode is VREG spills, never FU throughput." Benchmark at ≥ 128×128: small tiles
overstate fusion.

---

## 7b. pto-vmi Quant / DeQuant kernels (branch `a6`) — the search run over the set

Decisions: [`decisions_pto_vmi_quant.csv`](decisions_pto_vmi_quant.csv) (16 core kernels × arch, stage-3
convert+pack). Ranked by `scripts/kernel_decisions.py`; full write-up in
[reports/pto-vmi_quant_dequant.md](reports/pto-vmi_quant_dequant.md).

| kernel | arch | today | build these (expected stage cycles) | confidence |
|---|---|---|---|---|
| QuantFP32→MXFP8, +Ceil | A6 | s3u1 567 | **s3u4 500**, s3u2 503, s0u4 517, s2u4 529 | unverified (no A6 model on the box that ran the search); unroll ×2/×4 variant built, compile-checked |
| QuantBf16→MXFp4, →NVFp4 | A6 | s3u2 915 | s3u1 893, s0u4 898, s0u2 902 | unverified — within 2.4 % of the best |
| QuantBf16→MXFP8, +Ceil | A6 | s1u1 422 | s3u4 417, s2u2 418, s2u4 418 | unverified — within 1.2 % |
| QuantBf16→MXFP8 | A5 | s1u1 | **s2u1: measured 859 → 809 (−5.8 %)** | measured on this box |
| QuantBf16→MXFP8Ceil | A5 | s1u1 (f32 scale bridge) | s2u1 — variant not built | predicted |
| QuantFP32→MXFP8, +Ceil | A5 | s2u1 | already the pick | measured grid |
| QuantBf16→MXFp4, →NVFp4 | A5 | s2u1 (pair orientation) | already the pick | measured grid |
| QuantFP32→MXFp4, →NVFp4 | both | `PK4_B32` bridge | not a grid spelling; the `PK_B32` pair form needs 2 `vdintlv` and measured slower | unmeasured |

## 8. Kernel baselines (`--family kernel_baseline`)

State-of-the-art per kernel, for expected-gain arithmetic — not candidates. `[A5-sim]` / `[A6-sim]`,
128×128 unless noted, `simd_cycles` (study dumps) or `vf_real` (this box, CANN 9.1):

| kernel | A5 | A6 | source |
|---|---|---|---|
| QuantFP32→MXFP8 | 1442 (this box 1154 after the `vstus` revert) | 982 → 1012 (fresh) | scorecard; this box |
| QuantFP32→MXFP8Ceil | 1482 (1226) | 1021 | same |
| QuantFP32→MXFp4 | 1431 (1531) | 1180 | same |
| QuantFP32→NVFp4 | 1509 (1582) | 1236 | same |
| QuantBf16→MXFP8 | 848 (859) | 819 | same |
| QuantBf16→MXFP8Ceil | 983 (994) | 963 | same |
| QuantBf16→MXFp4 | 1025 → **649** with the P0/P1 pair pack (other zone 646) | 567 | scorecard; this box |
| QuantBf16→MXFp4 128×256 | 1550 → **1156** | 1044 | same |
| QuantBf16→NVFp4 | 1143 → **797** | 699 | same |
| QuantBf16→MXFp4Square 128×256 | 841 | 931 | scorecard |
| AbsReduceMax 128×256 | 462 | 553 | scorecard |
| DequantMXFp4 → bf16 / → f32 (this box) | 410 / 587 | — | this box |

A6 against A5 on these: "Average Δ across the 11 kernels: −17.2 %" — and the sign is decided by *slide share*:
demux/interleave/pack-heavy kernels win on A6, narrow-output arithmetic ties, reduce-only bodies lose.

## 9. Working layouts (`--family layout_work`) — the intermediate layouts are candidates too

For any stage with a layout decision the candidates are the **working layouts** (where the elements sit while
the stage computes), in three kinds: `in_*` (only the inputs moved, to the output's layout), `out_*` (only the
output conversion moved), `mid_*` (**intermediate**: both ends moved part of the way, the store finishing).
Nothing is a default: the cells below are per problem and per architecture.

```
python3 scripts/lowering_rank.py --family layout_work --arch a5                      # the measured problems
python3 scripts/lowering_rank.py --family layout_work --arch a5 --context msd_pass2_residual_requant_256x256
python3 scripts/lowering_rank.py --family layout_work --arch a6 --enumerate roundtrip_residual   # what to build
```

| archetype | build at least | intermediates in the archetype | measured best (A5) |
|---|---|---|---|
| `quant_narrow` (16-bit → packed 8/4-bit) | one `in_*`, one `mid_*` | `mid_pair_dintlv_half` · `mid_pair_bf16mul` · `mid_merge2pk` (A6) · `mid_pair_4acc` | `mid_*` in 9 problems; as written for f32 → fp4 / NVFP4 |
| `dequant_widen` (packed → wider) | one `in_*`, one `mid_*` or `out_*` | `mid_unpk8_eo_intlv_store` · `mid_unpk8_eo_merge` · `mid_unpk8_pair_intlv_store` · `mid_intlv_free` (A6-sim) | 8 special loads per 256 values in the as-written loop: `mid_unpk8_*` (fp8 → f32 388 → 308 and 662 → 542, fp8 → bf16 668 → 600, fp4 → bf16 410 → 328); 5: `in_linear_unpk4_*` (795 vs 916, 510 vs 550); `out_eo_intlv_store` for the 16-bit scale-multiply kernel |
| `roundtrip_residual` (packed → elementwise → packed) | one `in_*`, one `mid_*` | `mid_pair_dintlv_half` · `mid_half_vselr` · `mid_route2_hybrid` · `mid_custom_4xpk4` | MSD: `mid_pair_dintlv_half`; isolated round trip: `in_fullPART` |

Measured tally (A5; the ranker prints it from `weights.csv`): the intermediate is the best found in 17 of 25
problems with ≥ 2 measured layouts; a one-end move leads in 6, and in 2 of the 6 **no intermediate has been
built** (the f16 re-interleave and the widen leaf: `SEARCH INCOMPLETE`). The dequantize rows were searched on
2026-11-25 — four cells moved to the intermediate layout, three stayed with the linear form for a measured
reason (special-mode load count, 16-bit merge): every applied row is bit-identical to a numpy reference.
The 16-bit rows of `fp8_to_bf16_16384` / `fp8_to_f16_16384` with value 563 are **invalid** (wrong lane order,
measured on an input the harness never read); the valid linear form is `in_linear_unpk4_pk_store` (510).

A6: only the two deck cells (`DequantHiF4` 763 → 501, stage-3 MXFP8 1,037 vs 870) are measured. The A6
paths for every archetype — issue bounds from the op mixes, the compile-checked variants, the list of what
to measure — are the proposal of [arch-paths.md](arch-paths.md) (`--family layout_model --arch a6`).
→ [../../case-writing/intermediate-layouts.md](../../case-writing/intermediate-layouts.md).
