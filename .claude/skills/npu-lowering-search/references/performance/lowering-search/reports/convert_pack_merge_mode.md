# Convert+pack / merge mode — the measured grids, the shortlists, and what the decks got slightly wrong

Source: `csjlchen/pto-vmi/docs/merge_mode_pareto.csv` (120 valid cells), `merge_mode_report_gen.txt`
(Tables 3a–3i, DP Parts 5–8), `merge_mode_4slide_marp.md`, `merge_mode_summary_marp.md`,
`A6_vector_changes_v2.md`. Transcribed into [`../weights.csv`](../weights.csv)
(`family=convert_pack`, `kernel=vcvt_mode_workload`). Nothing here was re-measured.

**Cells**: SIMD `busy_cycles` of a bf16→MXFP8 stage-3 slice, 16,384 elements = 64 windows of 256.
**Stacks**: A6 = `[A6-sim]` `dav_9201` CA model; A5 = `[A5-sim]` `Ascend950PR_9599` — both on the
author's box, not the box this skill was written on.

## The four spellings

| S | label | D | n (EXU) | dests | accumulates | stores | A5 |
|---|---|---|---|---|---|---|---|
| s0 | MERGING | 4 | 4 | 1 | yes | 1 × NORM_B8 | — |
| s3 | MERGE·PK2 | 2 | 4 | 2 | yes | 2 × PK_B32 | — |
| s2 | ZEROING·PK2 | 1 | 6 | 2 | no | 2 × PK_B32 | yes |
| s1 | ZEROING | 1 | 7 | 1 | no | 1 × NORM_B8 | yes |

`PK_B32` / `NORM_B8` are store dist modes (LSU path, no EXU cost, no latency difference) — only the
store *count* differs.

## A6 — busy cycles (rows = strategy, cols = U)

| W | s0 u1 / u2 / u4 / u8 | s3 u1 / u2 / u4 / u8 | s2 u1 / u2 / u4 / u8 | s1 u1 / u2 / u4 / u8 |
|---|---|---|---|---|
| 0 | 1062 · 590 · 429 · 482 | 554 · 424 · **417** · **4612** | 420 · 418 · 418 · 423 | 422 · 420 · 420 · 431 |
| 1 | 1071 · 646 · 517 · **3005** | 567 · 503 · **500** · **5269** | 535 · 533 · 529 · 536 | 579 · 565 · 563 · 574 |
| 2 | 1144 · 727 · **628** · **4337** | 711 · 630 · 652 · **6032** | 698 · 685 · 697 · 697 | 723 · 714 · 706 · 731 |
| 4 | 1193 · 902 · 898 · **1589** | **893** · 915 · 928 · **3571** | 963 · 1058 · 932 · 952 | 1043 · 1015 · 954 · 1028 |
| 8 | 1405 · 1209 · **1196** · **1869** | 1199 · 1198 · 1212 · **3778** | 1296 · 1282 · 1269 · 1281 | 1325 · 1288 · 1250 · 1353 |

Bold = best in its row (U ≤ 4) or a cliff cell. The cliff: `SMEM_BAR` stall > 0 ⟺ merge strategy ∧ U=8 —
a perfect classifier over all 80 cells. Root cause: 32 *architectural* VREGs overflow (s0 32, s3 32,
s1 30) → compiler spill (`VLDS`+`VSTS` 64–288) → `SMEM_BAR` barrier → 80–90 % of the time stalled.
The 68-register physical pool always has ≥ 1 free: stalled, not starved.

## A5 — busy cycles (s1 / s2 only; s0/s3 are not encodable)

| W | s1 u1 / u2 / u4 / u8 | s2 u1 / u2 / u4 / u8 |
|---|---|---|
| 0 | 444 · 444 · 444 · 488 | **442** · 442 · 442 · 447 |
| 1 | 482 · 592 · 591 · 625 | **456** · 569 · 555 · 568 |
| 2 | 517 · 753 · 735 · 777 | **495** · 726 · 720 · 724 |
| 4 | 585 · 1116 · 1020 · 1088 | **567** · 1084 · 1003 · 1014 |
| 8 | 678 · 1389 · 1338 · 1434 | **645** · 1308 · 1261 · 1355 |

No cliff on A5 (no merge strategies), but unrolling past U=1 loses as soon as work is in flight.

## Shortlists (within 33 % of the best, U=8 excluded)

| W | A6 | A5 |
|---|---|---|
| 0 | s3u4 417, s2u2 418, s2u4 418, (s2u1 / s1u2 / s1u4 at 420) | s2u1 442, s2u2 442, s2u4 442, s1u1 444 |
| 1 | s3u4 500, s3u2 503, s0u4 517, s2u4 529 | s2u1 456, s1u1 482, s2u4 555, s2u2 569 |
| 2 | s0u4 628, s3u2 630, s3u4 652, s2u2 685 | s2u1 495, s1u1 517 |
| 4 | s3u1 893, s0u4 898, s0u2 902, s3u2 915 | s2u1 567, s1u1 585 |
| 8 | s0u4 1196, s3u2 1198, s3u1 1199, s0u2 1209 | s2u1 645, s1u1 678 |

## Fixed picks — expected regression vs the per-cell optimum

Recomputed here with the published bin shares (0: 28 %, 1: 3 %, 2–3: 21 %, 4–5: 19 %, 6–12: 30 %)
and each bin represented by its grid W:

| arch | pick | E[regression] | E[cycle gap] | deck says |
|---|---|---|---|---|
| A6 | s3u2 (deployed) | +1.07 % | +7.2 | +0.7 % / +4 |
| A6 | s3u4 | +1.95 % | +16.5 | +1.8 % / +15 |
| A6 | s2u2 | +7.84 % | +70.4 | +7.3 % / +67 |
| A6 | s0u4 | +1.01 % | +4.8 | (not listed) |
| A5 | s2u1 | +0.00 % | +0.0 | — |
| A5 | s2u4 | +53.46 % | +317.9 | "always s2 at U=4" |

## DP model — what the 4/5 really means

`vcvt_dp_selector.py` (Part 8c), transcribed in `../scripts/lowering_rank.py`:

| W | DP argmin | measured best | rank of the measured best in DP order |
|---|---|---|---|
| 0 | u4s3 | u4s3 = 417 | 1 / 16 |
| 1 | u4s3 | u4s3 = 500 | 1 / 16 |
| 2 | u4s0 | u4s0 = 628 | 1 / 16 |
| 4 | u4s0 | u1s3 = 893 | **13 / 16** |
| 8 | u4s0 | u4s0 = 1196 | 1 / 16 |

Top-1 agreement 4/5; the miss is "within 5 cycles" only because the DP's own pick is a near-tie.
Pearson r (DP cost, cycles) = 0.97 over 70 non-cliff cells; pairwise inversions inside a W: 13, 1,
4, 18, 13 of 66. Use it to anchor off-grid cases, never to choose.

## Discrepancies recorded

1. `merge_mode_timeline.md` Appendix D: "A5 result: always s2 PK2 at U=4". The cells and the
   `cce/a5/VcvtMergeModeKernel` header say U=1 at every W (U=4 costs +53 % on average).
2. `merge_mode_report_gen_marp.md` says 145 measured cells (A6 100 · A5 45); the CSV has 120 valid
   (A6 80, A5 40) — the other 25 are duplicates / non-encodable A5 merge rows.
3. The deployed pick's +0.7 % / +4 cycles is not reproducible from the published cells (+1.07 % /
   +7.2), and s0u4 is statistically the same pick. The within-bin W distribution is unpublished.
4. The A5 `ipc` column of the CSV reads 2.3 on U=1 cells of a 2-EXU machine; the column's
   definition is not published — quote cycles, not that IPC.

## Real-workload anchor (A5)

`cce/a5/VcvtMergeModeKernel`, `Ascend950PR` sim, 2026-09-11 (`compute_pattern.md`): case0 (W=0)
s2 **4020** ticks vs the s1 vor-tree baseline 4079 (1.5 %, as the grid predicts); case1 (the real
FaDnSoftmaxNotInit tail, W≈6) 7731. This is the only non-synthetic A5 cell in the table.
