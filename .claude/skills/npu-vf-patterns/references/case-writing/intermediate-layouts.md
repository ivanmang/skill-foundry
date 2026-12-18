# Intermediate register layouts: search the working layouts *between* the inputs and the output

> **What this is:** a candidate family for the lowering search — not a pattern to apply. Each workload and
> each architecture picks its own winner by measurement (§5): on A5 the intermediate layout is the best found
> in 17 of 25 measured problems (it beats the best input-normalized spelling of the MSD residual+re-quant
> slice by 16 %, and the pushed fp8 / fp4 dequantize kernels by 10–20 %), and in 2 of the 6 problems where a
> one-end move leads no intermediate has been built yet.
> **Why it has to be written down:** the reflex is to normalize *one* side — bring every input to the reference
> layout, or convert the result at the end. The better spelling is often in between: move *every* stream a
> little (for free, on the LSU where possible) so that they meet in a layout that is nobody's native one, and
> let the final store perform the last step to the required output layout. Finding it means holding lane maps
> across three element widths at once; done by insight it is error-prone, so §4 turns it into a procedure.
> **Tooling:** `performance/lowering-search/scripts/lowering_rank.py --family layout_work` ranks the measured
> cells per problem; `--enumerate <archetype>` lists the working layouts to build for a new problem.
> **Scope:** A5 (`__NPU_ARCH__` 3101, `Ascend950PR_9599` model, CANN 9.1.0-beta.3) unless a cell is tagged
> `[A6-sim]`. Every lane map below says where it comes from: `[dump]` = read from a register dump on this box,
> `[golden]` = a kernel that depends on it passes its golden here, `[JY]` = JieonYoon's
> `msd_p1e_pass2_vf/LAYOUT_AND_MATH.md`, `[doc]` = a skill page, prose only.

---

## 1. The working-layout view

A stage has **streams** (the data, the other data operand, the per-group scales) that each arrive in some
register layout, and a **result** that must leave in the required output layout. The **working layout** `W`
is where the elements sit while the stage computes. Its cost is

```
cost(W) = Σ_streams  moves(stream → W)  +  moves(W → output layout)
```

counted per tile in SLIDE ops (`vintlv`, `vdintlv`, `vselr`), EXU ops (`vcvt`, `vor`, …) and stores, and
then weighed by the architecture (§6). There are three kinds of `W`, and the search must cost all three:

| kind | working layout | what moved | strategy prefix in `weights.csv` |
|---|---|---|---|
| input-side | the reference / output layout | only the inputs | `in_*` |
| output-side | an input's own layout | only the conversion at the end | `out_*` |
| **intermediate** | neither an input's nor the output's own layout | streams on **both** sides, part of the way | `mid_*` |

A search that only tries `in_*` (or only `out_*`) is incomplete:
`lowering_rank.py --family layout_work --context <problem>` prints `SEARCH INCOMPLETE` when that is all it finds.
`baseline_*` is the kernel as written; it is a reference row and never enters a shortlist.

Why "intermediate" is not a synonym of "better": it is a *different point* in the cost sum. It wins when the
streams' cheap moves happen to converge on a layout the store can finish, and it loses whenever that
convergence costs more than moving one side outright (§5 has both).

---

## 2. Layout algebra on A5

All the layouts below keep **adjacent element pairs in adjacent lanes** (even lane, odd lane); they differ only
in the order of the 64 pairs inside a register and in how many registers one chunk needs. Notation: `x_i` =
element *i* of the chunk; a 256-byte VL holds 128 bf16 lanes or 64 pairs.

| layout | registers | lane → element | produced for free by | source |
|---|---|---|---|---|
| **N** natural | 1 per 128 el. | lane *i* ↔ `x_i` | `NORM` load | [doc] |
| **EO** element even/odd | 2 per 256 el. | even VL lane *i* ↔ `x_{2i}`; odd VL lane *i* ↔ `x_{2i+1}` | `DINTLV_B16` | [doc] |
| **P** pair streams | 2 per 256 el. | VL0 pair *j* ↔ (`x_{4j}`, `x_{4j+1}`); VL1 pair *j* ↔ (`x_{4j+2}`, `x_{4j+3}`) | `DINTLV_B32` on the bf16 array seen as 32-bit words | [dump] + [JY] |
| **C** PART channels | 4 per 512 el. | channel *c*, pair *m* ↔ (`a_{8m+2c}`, `a_{8m+2c+1}`) | `vcvt PART_P0..P3` widening of a `NORM`-loaded packed 4-bit VL; `PART_Pc` reads packed byte `4m+c` of the source | [JY] + [dump] (P0, P1) + [golden] (P2, P3) |

For **32-bit data** `DINTLV_B32` gives the element even/odd streams — for a 1-lane-per-byte narrowing (f32 →
fp8, f32 → f16) *that* is the pair layout: pair *k* = (`x_{2k}`, `x_{2k+1}`). [golden]

The same even/odd f32 streams also come from **16-bit data loaded natural**: the `PART_EVEN` / `PART_ODD`
widening of a `NORM`-loaded bf16 register (bf16 → fp8 on A5 multiplies in bf16 and widens after). The lane →
group map of the *register the multiply reads* is what a broadcast has to match: 32 bf16 lanes per group
before the widening, 16 f32 lanes after. [golden]

**Packed 8/4-bit sources** (the dequantize direction):

| load | register content | widening result | source |
|---|---|---|---|
| `NORM` + `vcvt PART_P0..P3` | packed bytes in address order | **C** (4 channel registers) | [JY] + [golden] |
| `UNPK4_B8` + `vcvt PART_P0` | packed byte *j* in the low byte of 32-bit word *j* (inferred from golden; no register dump) | **N**, linear, 64 values per load | [golden]: 6 kernels on this box (`DequantMXFp4`, `AntiMxQuantDequant`, `AntiMxQuantDintlvB8Vf` ×3, `DequantMXFp8`) |
| `UNPK_B8` + `vcvt PART_P0` / `PART_P2` (fp8 → f32) | packed byte *j* in the low byte of 16-bit lane *j*: word *w* holds source bytes `2w`, `2w+1` in slots 0, 2 | **EO**: the even / odd element streams, 128 values per load | [golden], output bit-identical to a numpy reference: `AntiMxQuantDequant`, `DequantMXFp8` (f32); the vendor `AntiquantVFImplW8D64` reads the same load with `PART_EVEN` |
| `UNPK_B8` + `vcvt PART_P0` / `PART_P2` (fp4 → bf16) | same register | **P**: pair streams `A[w] = (x4w, x4w+1)`, `B[w] = (x4w+2, x4w+3)`, 256 values per load | [golden]: `DequantMXFp4` (bf16) |

`UNPK_B8` is the load-side half of an intermediate layout: it unpacks to 16-bit lanes instead of 32-bit words,
so one load carries 128 bytes instead of 64, and the two PART channels that read its byte slots 0 and 2 are
the even / odd (or pair) streams. In those streams an MX group occupies **16** lanes, so one x2-duplicated
scale register serves the two multiplies of a block (§3, §5).

> `load-dist-modes.md` describes `UNPK4_B8` as "64 bytes repeated 4 times". With that content
> `PART_P0` would deliver every fourth byte four times. The kernels above deliver the linear values and pass
> their golden, and in `AntiMxQuantDequant` the same load, read as 32-bit words and shifted by 23, builds
> the scales (so bytes 1–3 of each word are zero). Use `PART_P0` only: what `PART_P1..P3` return after this
> load is unverified.

**Scale runs.** A broadcast load must line up with the lanes a group occupies in `W`:

| `W` | lanes per MX-32 group in one VL | broadcast that lines up | extra op |
|---|---|---|---|
| N | 32 (4 groups / VL) | `E2B_B16` (×16) | self-`vintlv` in the loop (×32), **or** a table that stores each scale twice (one `INTLV` store when the table is built) |
| EO | 16 | `E2B_B16` (×16) | none |
| P | 16 | `E2B_B16` (×16) | none |
| C | 8 | `E2B_B16` (×16) | `vdintlv` in the loop (×8) |

Sources: [JY] for the N / C rows of the MSD kernel, [golden] for the P and EO rows and for the "store each
scale twice" table (`QuantBf16toMXFp8`, `QuantBf16toMXFp4`, …) and the ×2 / ×4 duplicated tables of the
dequant kernels (`E2B_B32` gives 8 lanes per source word).

> A ×2 table can also be written as **16-bit lanes** — `[w0 w0 w1 w1 …]`, one self-`INTLV_B16` store of the scale
> register — and read with `E2B_B16`: 8 halfwords = 4 scales × 32 lanes. No `US_B16` pass, no `E2B_B32`.
> [golden]: `DequantMXFp4` → f32, scale VF 114 → 79 cycles (2026-11-26).

**Pack leaves** (the "very end": the step to the required output layout).

| output is | from `W` | leaf | stores per output VL | source |
|---|---|---|---|---|
| packed 8-bit from f32 | P (even/odd f32) | `PART_P0` of the even stream, `PART_P1` of the odd, `vor` (byte predicate), `PK_B32` | 1 per 128 B | [golden] |
| packed 8-bit from f32 | EO + f32 widen | `PART_P0..P3` + 3 `vor`, `NORM_B8` | 1 per 256 B | [golden] |
| packed 8-bit from f32 | N | `PART_P0` + `PK4_B32` | 1 per 64 B — store-bound | [golden] |
| packed 4-bit from bf16 | P | `PART_P0` of VL0, `PART_P1` of VL1, `vor`, `PK_B32` | 1 per 128 B | [golden] + [JY] |
| packed 4-bit from bf16 | C | `PART_P0..P3` + 3 `vor`, `NORM_B8` (A6: `MODE_MERGING`, no `vor`) | 1 per 256 B | [golden] |
| packed 4-bit from bf16 | N | not packable directly: `vselr`/`vdintlv` first, or a UB round trip through `DINTLV_B32` | — | [JY] |
| 16-bit | EO (f32 even / odd streams) | `PART_EVEN(even stream)` fills the low halfwords, `PART_ODD(odd stream)` the high ones, `vor` → `NORM_B16` (A6: `MODE_MERGING`, no `vor`) | 1 per 128 values | [golden] |
| 32-bit | EO (f32 even / odd streams) | 2-source `INTLV_B32` store (A5: 308; the same layout with `vintlv` + 2 `NORM_B32`: 387) | 1 per 128 values | [golden] |
| 16-bit | N (linear f32) | `PART_EVEN` (b32 mask) + `PK_B32` per 64 values. Two *consecutive* linear registers **cannot** be merged: `PART_EVEN(f0) | PART_ODD(f1)` = `[x0 x64 x1 x65 …]` | 1 per 64 values | [golden]; the invalid merge is in pto-vmi `20ac732` |
| 16-bit (bf16) | P from `UNPK_B8` (fp4) | 2-source `INTLV_B32` store: word `2w` = `A[w]`, `2w+1` = `B[w]` | 1 per 256 values | [golden] |

> The combined leaf "P0 of one pair register | P1 of the other + `PK_B32` = natural packed order" is measured;
> which byte slot each PART channel writes *by itself* is not (two descriptions of the slots give the same
> leaf). Never build on a single-channel byte slot without a dump. For fp8 → f32 / fp4 → bf16 widening the
> `DequantMXFp4Kernel` header records `P1`/`P2` reading byte offsets 2 / 1 on an earlier toolchain, while
> the fp4 → bf16 dump of 2026-11-24 reads byte = part number. **`PART_P0` alone is always safe.** `PART_P2` of
> an `UNPK_B8`- or `US_B8`-loaded fp8 register is verified by golden on this toolchain for f8 → f32 (2026-11-25:
> the even / odd streams come out right and the output is bit-identical to the reference).

---

## 3. What each stream reaches for free, and what costs

Free means LSU: a load or store dist-mode, no EXU/SLIDE op.

| stream | free layouts | how |
|---|---|---|
| 16-bit data in UB | N, EO, P | `NORM`, `DINTLV_B16`, `DINTLV_B32` |
| 32-bit data in UB | N, P (= element even/odd) | `NORM`, `DINTLV_B32` |
| packed 8/4-bit in UB | packed-N; C; N; EO (fp8) / P (fp4), 128 B per load | `NORM`; `NORM` + `PART_P0..P3`; `UNPK4_B8` + `PART_P0`; `UNPK_B8` + `PART_P0` / `PART_P2` |
| per-group scales in UB | any run of 8 / 16 lanes; 32 with a doubled table | `E2B_B32`, `E2B_B16`; `INTLV` store on the table when it is built |
| result to UB | whatever the store's dist-mode takes | `NORM`, `PK_B32`, `PK4_B32`, 2-source `INTLV` |

Costly means SLIDE (A5: pinned to EXQ0; A6: LNQ): `vintlv`, `vdintlv`, `vselr`. The conversions between the
layouts that the table above does not give for free:

| from → to | op | source |
|---|---|---|
| P → C | 2 `vdintlv` | [JY] + [golden] |
| packed-N → P | 1 `vintlv` over **two** tiles, then `PART_P0..P3` | [dump] + [golden] |
| packed-N → N (as bf16 via PART) | 1 `vselr` with the byte transpose `P[j] = ror8(j, 2)` | [JY] |
| P → C (bf16) | 2 `vdintlv` | [JY] |
| N (bf16) → P | one `vdintlv` against a zero register per 128 elements [doc, the widening idiom — not measured
for this purpose]; or a UB round trip (`NORM` store, `DINTLV_B32` load) [golden] |

Other load dist-modes exist (`BLK`, `US_*`, `DS_*`, `BDINTLV`, `SPLT2CHN_*`, `SPLT4CHN_B8`, and the `MRG*CHN`
store duals — `load-dist-modes.md`, `store-dist-modes.md`); their lane maps are documented in prose only and
were not used in any measured cell here: **unverified**.

---

## 4. How to find the intermediate layouts

Do this at the framing step of the lowering search (`../performance/lowering-search/search-method.md` §1),
for every stage that has a layout decision. It is mechanical on purpose.

1. **List the streams** and, from §3, the layouts each one reaches **for free**.
2. **List the layouts the output can be produced from for free** (the pack leaves of §2).
3. **Enumerate the working layouts**, all three kinds:
   - input-side: the output's pack layout(s), everything brought there;
   - output-side: an input's layout, the conversion pushed into the last store or one op;
   - **intermediate**: every other layout that at least two streams reach cheaply — check whether a store
     dist-mode can finish there.
   `lowering_rank.py --family layout_work --arch <a> --enumerate <quant_narrow | dequant_widen | roundtrip_residual>`
   prints the list for the three archetypes met so far; add a candidate whenever a new one is found.
4. **Cost each** `W`: SLIDE ops per stream per tile, EXU ops, stores; then weigh (§6).
5. **Build at least one candidate that moves both ends**, measure everything within the 33 % band against the
   unmodified kernel, and file the rows under `family=layout_work` with the kind prefix.

Where intermediate layouts come from — the derivations that produced every measured one:

- **Stop halfway between the two normalized spellings.** Write the input-normalized spelling and the
  output-normalized one; cut the most expensive shuffle of each and look at what the halves share.
  MSD: the baseline moves `q` all the way (a `vselr` byte transpose); *opt* moves `x` and the scales all the
  way to C (two `vdintlv` on `x`, two on the scales). The intermediate stops `x` at P (drop *opt*'s second
  `vdintlv`) and brings `q` only to P (one `vintlv` over two tiles instead of the full `vselr`).
- **Intersect the free sets; if the intersection is empty, take the pack's layout and pay one SLIDE op on the
  coldest stream.** MSD walk-through (SLIDE ops per 512 elements, A5):

  | `W` | `x` | `q` | α / β scales | pack | total | measured Σ `vf_real` |
  |---|---|---|---|---|---|---|
  | N | free | 1 (`vselr`) | 2 (`E2B` + self-`vintlv`) | not from N: residual → UB → `DINTLV_B32` (split) or 2 `vdintlv` (fused) | 3 (+ UB round trip) | 3,450 split / 4,461 fused |
  | C | 2 | free | 2 | free (4 `PART` + 3 `vor` → `NORM`) | 4 | 3,772 |
  | **P** | free | **0.5** (`vintlv` per two tiles) | free (`E2B` ×16) | free (2-way `PK_B32`) | **0.5** | **3,184** |
  | half-`vselr` variant of P | free | 1 | free | 2 (`vdintlv` → C, 4-way `NORM`) | 3 | 3,975 |

  [JY] for the cells, `tests/npu/a5/src/st/testcase/msd_p1e_pass2_vf`, author's box.
- **Move the coldest stream, not the hottest.** Scales and indices are few elements built once; re-laying-out
  their table with LSU stores is cheaper than shuffling the data every tile. Quantize: store each scale twice
  (one 2-source `INTLV` store) and a plain `E2B_B16` covers the 128 elements of one data register (32 lanes
  per group where the multiply reads bf16; 16 f32 lanes after the widening).
  Dequantize: a ×2 / ×4 duplicated table so one `E2B_B32` covers a 32-lane group. [golden]
- **Shuffle across two tiles when one tile cannot reach the layout.** A self-`vintlv` only duplicates.
  `vintlv(qA, qB)` on 16-bit lanes gives `dst0 = [A0 B0 A1 B1 …]`, `dst1` = the second halves [dump]; the
  `PART` picks of those registers are the pair layout **across** the two tiles, so the loop runs two tiles
  per iteration. [golden]
- **Let the store finish.** The last step to the required output layout should be a store dist-mode
  (`PK_B32`, 2-source `INTLV`, `NORM`) or a single op: `VFComputeDataMXFP4Vf` moved its re-interleave into an
  `INTLV_B16` store (498 → 439); every pair leaf ends in `PK_B32`. [golden]
- **On A6, let the convert merge.** `MODE_MERGING` folds the 4-channel pack into the `vcvt`s (no `vor` tree),
  and SLIDE sits on the LNQ: the same candidates reorder (§6). Unverified on this box.

---

## 5. Measured: where intermediates win, and where they do not

SIMD cycles (`vf_real_execute_time`), A5 model on this box unless tagged; golden PASS on every applied row, and
for the rows of 2026-11-25 an output **bit-identical to an independent numpy reference** (the case goldens of
`AntiMxQuantDintlvB8Vf` were blind — §8 pitfall 11). All of it is in
`performance/lowering-search/weights.csv` under `family=layout_work`.

**Tally** (`lowering_rank.py --family layout_work --arch a5`; a problem counts when ≥ 2 working layouts were
measured): the intermediate is the best found in 17 of 25; an input-side move leads in 5, an output-side move
in 1, and 2 are ties. In 2 of the 6 problems where a one-end move leads **no intermediate has been built** —
the f16 re-interleave and the widen leaf. Those are open searches, not defeats (the ranker prints
`SEARCH INCOMPLETE` for each). The four intermediates that were built against a leading one-end move lost for
measured reasons (table below: store unit, or too few special-mode loads to pay for the INTLV store, or the
16-bit merge). The tables below keep the three groups apart.

**The intermediate working layout is the best found**

| problem | as written | best | kind | other candidates built |
|---|---|---|---|---|
| MSD residual + re-quant, 256×256, pass-2 slice [JY, author's box] | 3,450 (split) / 4,461 (fused) | **3,184** | `mid_pair_dintlv_half` | `in_fullPART` 3,772 · `mid_half_vselr` 3,975 · `mid_route2_hybrid` 3,982 |
| MSD whole panel (pass 1 untouched) | 7,514 | **7,176** | `mid_pair_dintlv_half` | `in_fullPART` 7,759 |
| bf16 → fp8, 128×128 | 859 | **809** | `mid_pair_dintlv_half` | the same unrolled ×2: 841 |
| bf16 → fp8, ceiling scale | 994 | **945** | `mid_pair_bf16mul` | `mid_pair` over an f32 multiply: 968 |
| bf16 → fp4, epilogue 2048 el. | 249 | **166** | `mid_pair_dintlv_half` | — |
| bf16 → fp4, 128×128 / 128×256 · bf16 → NVFP4 | 1,036 / 1,906 · 1,154 | **649 / 1,156 · 797** | `mid_pair_dintlv_half` | — |
| f32 → fp8, 128×128 (+ ceiling) | 1,453 / 1,493 | **1,154 / 1,226** | `mid_pair_dintlv_half` | — |
| f32 → fp8 with a running tile max, 2048 el. | 220 | **164** | `mid_pair_4acc` | `mid_pair_dintlv_half` alone: 177 |
| fp4 quant body, isolated [JY] | 2,793 | **1,653** | `mid_pair_dintlv_half` | — |
| fp8 → f32, 32×256 (x2 scale table) | 388 | **308** | `mid_unpk8_eo_intlv_store` | the same layout with a `vintlv` + `NORM_B32` leaf: 387 (`mid_unpk8_eo_vintlv_norm`) |
| fp8 → f32, 128×128 | 662 | **542** | `mid_unpk8_eo_intlv_store` | — |
| fp8 → bf16, 128×128 | 668 | **600** | `mid_unpk8_eo_merge` | — |
| fp4 → bf16, 128×128 | 410 | **328** | `mid_unpk8_pair_intlv_store` | — |

**A one-side move is the best found**

| problem | as written | best | kind | the intermediate built against it |
|---|---|---|---|---|
| fp8 → f32, 32 K elements, one f32 scale per 256 | 1,887 | **795** | `in_linear_unpk4_scale_relayout` (working layout = the output's; the data reaches it for free with `UNPK4_B8` + `PART_P0`) | `mid_unpk8_eo_intlv_store`: 916 (+15 %) — only 5 special loads per 256 values here, the INTLV stores cost more than they save |
| fp8 → bf16 / f16, 16 K elements | 985 / 995 | **510 / 510** | `in_linear_unpk4_pk_store` (`PART_EVEN` + `PK_B32` per 64 values) | `mid_unpk8_eo_merge`: 550 / 550 |
| fp4 → f32, 128×128 | golden FAIL | **573** | `in_linear_unpk4_scale_relayout` (linear bf16 → EO f32 → INTLV store; the x2 scale table written by the first pass and read with `E2B_B16`, 587 → 573) | needs a 4-way interleave: not reachable with one INTLV store |
| f16 scale multiply + re-interleave, 128×256 | 498 | **439** | `out_eo_intlv_store` | none built — open search |
| fp4 → bf16 → fp4 round trip, isolated [doc] | 895 | **595** | `in_fullPART` | `mid_custom_4xpk4`: 1,402 — four `PK4_B32` stores per tile saturate the store unit |
| fp4 → bf16 widen, isolated [doc] | 359 | **341** | `in_fullPART` | none built — open search |
| f32 → fp4, 128×128 | 1,531 | as written | `in_natural_halves_2xpk4` | `mid_pair_dintlv_half`: slower, the bf16 narrowing of even/odd f32 streams comes out **natural**, so the pair layout costs two extra `vdintlv` |
| f32 → fp8 isolated leaf [doc] | — | 697 ≈ 699 | `mid_pair_dintlv_half` 697 ≈ `in_eo_4part_vor` 699 | `in_natural_pk4`: 3,649 |
| bf16 → fp4 isolated, DMA-bound [doc] | 1,427 | 1,426 | tie | — |

**A6** — `[A6-sim]`, author's box, nothing verified here: DequantHiF4 763 → 501 (`mid_intlv_free`: LNQ issues
532 → 20, EXQ stream identical); stage-3 MXFP8 quant 1,037 (`in_intlv_demux_merge`) vs 870 (`mid_merge2pk`).

---

## 6. Architecture and workload: why there is no default

**Architecture**

| | A5 | A6 |
|---|---|---|
| where a shuffle runs | SLIDE on EXQ0 only, no dual-issue with arithmetic [doc] | SLIDE on the LNQ, its own unit next to two arithmetic queues [doc] |
| 4-channel pack from C | `PART_P0..P3` + 3 `vor` | `MODE_MERGING`: the `vcvt`s accumulate, no `vor` [doc] + compiles |
| what an intermediate layout buys | removes SLIDE ops from the queue that also issues half the arithmetic: large (MSD 3,772 → 3,184) | removes LNQ issues: large only when the LNQ is the bottleneck (DequantHiF4), small otherwise — the deciding quantity is *slide share*, not the count |
| A5 measured cells on A6 | **never transfer**: rebuild and measure on a box with the `dav_9201` model | |

The per-architecture paths — profiles, the issue-bound model checked on the A5 cells, the fused multiply-add
sign table, the A6 proposal and what to measure on an A6 box — are in
[../performance/lowering-search/arch-paths.md](../performance/lowering-search/arch-paths.md).

**Workload** (the same architecture, different kernels)

| property of the stage | effect on the choice | measured |
|---|---|---|
| element-width chain | a narrowing that passes through another width (f32 → bf16 → fp4) may hand out an *intermediate* result already in natural order; the pair layout then costs extra shuffles | f32 → fp4: pair slower; f32 → fp8: pair faster |
| store-bound | fewer, larger stores decide; a layout that needs more packed stores loses even with fewer SLIDE ops | G3 1,402 vs G1 595; `in_natural_pk4` 3,649 |
| special-mode load count | `UNPK*`, `E2B`, `BRC` issue on one port, one per cycle. The `UNPK_B8` layout halves them, and that is its *whole* gain: it pays only when they are the bound | 8 per 256 values: 388 → 308 and 662 → 542; 5 per 256 values: 795 → 916 |
| DMA-bound | nothing on the VF side matters | E1 = E2 (1,427 / 1,426) |
| share of the stage in the kernel | a shuffle removed from a 3 % slice is a 3 % win at best | DequantMXFp8 scale table +2.7 %; AntiMxQuantDequant −34 % with the same idea |
| loop-carried chain | the layout can leave a serial chain as the floor | QuantMax: pair leaf 177, + four accumulators 164 |
| which stream is cold | the coldest stream (scales, indices) is the one to re-lay-out | every quantize and dequantize row above |

---

## 7. Verifying a layout change

A layout change is numerics-neutral, so the golden is the whole correctness argument — but a wrong layout
still runs and still produces a clean cycle number. Two habits, both from this search:

1. **Run the unmodified path as a control** and diff the executed instruction mix before reading any cycle.
2. **When the golden fails, dump the registers.** A one-shot debug kernel that stores the intermediate
   registers to the output tile (`vsts((vector_u16 &)r, ptr, 0, NORM_B16, preg)`) and compares them against
   the expected element indices settles a lane-map question in one run. It found both errors of the first MSD
   port: the `offset` argument of a POST_UPDATE load/store is the *update step* (not an address offset), and
   the `vintlv` lane order.
3. **Audit the output against an independent reference, not only the case golden.** Recompute the expected
   output from the input files with numpy (`ml_dtypes`) and compare bit for bit. A wrong lane order shows up
   as an *exact permutation* of the reference (`[x0 x64 x1 x65 …]` was found this way on a kernel whose golden
   passed). A case golden can be blind in more ways than one — §8 pitfall 11.

---

## 8. Pitfalls

1. **The de-interleave granularity must equal the packing unit.** bf16 → fp4 packs two *adjacent bf16 lanes*
   into a byte: the source must be in pair layout (`DINTLV_B32`), not element even/odd (`DINTLV_B16`) —
   element streams pair non-adjacent elements. f32 → fp8 packs one lane per byte: there the f32 even/odd
   streams *are* the pair layout. [golden; the invalid form is commit `8f6d4ed` of pto-vmi]
2. **`vor` of PART channels needs a byte predicate** (`pset_b8`); with a 32-bit predicate `P1` lands in the
   wrong byte. [doc]
3. **A single-channel byte slot is not measured** (§2): use the combined leaf or dump first; `PART_P0` alone
   is safe. The `P1`/`P2` byte offsets of the fp8 / fp4 widening differ between toolchain notes.
4. **POST_UPDATE `offset` is the update step.** Converting to the non-post form: address = base (+ pointer
   arithmetic), offset argument 0. [dump]
5. **A self-`vintlv` only duplicates** (`[s0 s0 s1 s1 …]`); reaching a cross-tile layout needs two
   different tiles. [dump] + [JY]
6. **Predicated stores need a 32-byte-aligned base**; sub-granular results are gathered into one register
   (`vselr` with an index `j mod n`) and stored once. [golden]
7. **Isolated leaves are DMA-bound**: the standalone number of a leaf says nothing about the fused kernel.
8. **In a 2:1 narrowing, `PART_EVEN` / `PART_ODD` are OUTPUT positions.** Each source register's 64 values go
   to the low (resp. high) halfwords. They merge an even / odd *pair of streams* into natural order; applied
   to two consecutive linear registers they write `[x0 x64 x1 x65 …]`. From a linear layout the 16-bit leaf is
   `PART_EVEN` + `PK_B32` per register (510), from an even / odd layout it is the merge into one `NORM_B16`
   (DequantMXFp8 668 → 600) — which one wins depends on the load side, not on the leaf. [golden]
9. **The 2-source `INTLV` store is cheaper than a SLIDE op and dearer than `NORM` stores.** Same even / odd
   layout: `INTLV_B32` leaf 308, `vintlv` + `NORM_B32` leaf 387 (A5, the SLIDE op is on the arithmetic queue).
   But halving loads and stores with it does not pay when the linear form has few special-mode loads:
   795 → 916. Count the special loads of the as-written loop first (§6).
10. **`UNPK_B8` does not repeat.** It zero-extends 128 bytes to 16-bit lanes (byte *j* in lane *j*); the
    "repeat half" prose of `load-dist-modes.md` is wrong for this toolchain. `PART_P0` / `PART_P2` of the
    fp8 → f32 widening then are the even / odd streams. [golden]
11. **A case golden can be blind in more ways than one.** `AntiMxQuantDintlvB8Vf` bf16 / f16 passed for weeks
    with (a) an input that was never read — `gen_data.py` wrote 4× larger files than the test reads, the
    unchecked `ReadFile` refuses an oversized file — (b) a golden with ±inf in half of its entries (numpy
    `uint8` wrap-around in the decode) and (c) a compare that allows mismatches in 50 % of the elements
    (`ResultCmp(..., 0.5f)` is a mismatch *fraction*). Rules: → [../workflows/runner.md](../workflows/runner.md).

---

## 9. Checklist — at the framing step of any layout decision

- [ ] Streams listed, with the layouts each reaches **for free** (§3)?
- [ ] Output pack leaves listed (§2)?
- [ ] A candidate that moves **only the inputs**, one that moves **only the output**, and at least one
      **intermediate** that moves both (§4 step 3)? `--enumerate` for the archetype, or a new candidate added.
- [ ] Per candidate: SLIDE ops per stream per tile, EXU ops, stores — weighed for the target arch (§6)?
- [ ] The coldest stream (scales / indices) re-laid-out instead of the data, where that is cheaper?
- [ ] The last step to the output layout is a store dist-mode or one op?
- [ ] Control run + instruction-mix diff; golden PASS; rows filed as `layout_work` with the kind prefix;
      residual fed back.

---

## Related

→ [../performance/lowering-search/search-method.md](../performance/lowering-search/search-method.md) — the
search process this family belongs to (§1 step 2b, §9.5)
→ [intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) — `vintlv` / `vdintlv` lane semantics and costs
→ [load-dist-modes.md](load-dist-modes.md), [store-dist-modes.md](store-dist-modes.md) — the free moves
→ [convert-patterns.md](convert-patterns.md) — Part II: the convert spellings, the D-leaf matrix, round-trip G1–G3
→ [../architecture/a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) — the three-queue model
→ [a6-case-writing-notes.md](a6-case-writing-notes.md) — what changes on A6
