# Per-architecture paths: the same working layouts, costed for A5, for A6, and for the next architecture

**Status of this page (2026-11-25):** the A5 column is checked against measured cells (§4); **the A6 column
is a proposal** — no A6 model on the box that wrote it. Every A6 number here is an *issue bound* from an op
mix, or an `[A6-sim]` cell of the A6 decks. The A6 code named below compiles on the A6 toolchain; nothing
was run. **Tooling:** `lowering_rank.py --enumerate <archetype> --arch a6` (legal candidates, op mix, bound
per arch), `--family layout_model --arch a6 --context <archetype>_per_<unit>` (ranked proposal),
`--model-check` (bound vs the measured A5 cells), `--dump-model-rows` (rows for `weights.csv`).

---

## 1. Why the search runs per architecture

A working layout is a set of moves: which loads unpack, which stream is re-laid-out, where the last
interleave happens, whether a merge costs an op. Each architecture prices those moves differently — SLIDE
moved from the arithmetic queue to its own unit, a merging convert appeared, a `vintlv` became two
instructions, and fused multiply-add gained sign variants. The candidate *set* differs too (spellings that
do not exist on one arch). So the search keeps one thing per architecture and nothing shared:

| per arch | where it lives |
|---|---|
| what each move costs and which spellings are legal | `ARCH_PROFILES` in `scripts/lowering_rank.py`, the 4th element of a template candidate (archs it is legal on) |
| the op mix of every layout (architecture neutral) | `LAYOUT_OPMIX` |
| the bound it yields | `issue_bound(mix, arch)` → family `layout_model` of `weights.csv` (one row per layout and arch, `provenance=model`) |
| what was actually measured | family `layout_work` (`arch=a5` measured here, `arch=a6` only `[A6-sim]` deck cells) |

**Adding an architecture** = one `ARCH_PROFILES` entry (issue widths, where SLIDE runs, merging convert yes /
no, slide ops per `vintlv`, FMA sign variants yes / no, `vselrv2` yes / no, store slots of an INTLV store) + the arch-specific
candidates of the templates + measurement of the parameters of §3 on that arch.

---

## 2. The two profiles

| | A5 (`Ascend950PR_9599`, `__NPU_ARCH__` 3101 / 3510) | A6 (`dav_9201` / `9202`) |
|---|---|---|
| compute queues | EXQ0 / EXQ1: ADD_CONV, MUL, MOV alternate, one instruction per queue per cycle | same |
| SLIDE (`vintlv`, `vdintlv`, `vselr`) | on EXQ0; one slide op holds EXQ0 for ≈ 4 cycles while EXQ1 may still issue arithmetic [doc + fit] | LNQ / EXU2, its own queue, shared with LNEXP [doc] |
| `vintlv` | one instruction, both halves | two `VINTLVv2` (one output each) [doc] |
| merging convert | none: PART channels are merged with `vor` | `vcvt … MODE_MERGING` accumulates the channels, no `vor` [doc + compile] |
| block-local gather `vselrv2` | **not available — an A6-only instruction** | B16 and B8 element types, LNQ: latency 10, throughput 1 (`vselr` 13 / 4) [doc] — §5a |
| fused multiply-add | `vmula` (`dst = a·b + dst`), `vmadd` (`dst = a·dst + c`): positive forms only | both forms with all four sign combinations (§5), `f16` / `bf16` / `f32`, MUL unit, latency 6, throughput 1, predicated merge mode [header] |
| special-mode loads (`UNPK*`, `E2B`, `BRC`) | one port, one per cycle [doc] | assumed the same ("LSU unchanged") — **measure** |
| 2-source `INTLV` store | ≈ 3.2 store slots of a NORM store's cost (fit on five A5 cells, §4) | **assumed** 1.0 — the first thing to measure |
| LNQ slide cost | — | 1.2 issue cycles per slide op (fit on ONE `[A6-sim]` cell pair: stage-3 MXFP8 870 vs 1037) |
| simulator on this box | yes (fast model, `tools/simulator/Ascend950PR_9599/lib`) | **no** |

---

## 3. The bound

```
comp    = add + mul + vor + mov          (minus every folded mul + add pair, plus one op per pair;
                                         vor disappears with a merging convert)
A5:  compute = slide·4 + ceil(max(comp − slide·4, 0) / 2)
A6:  compute = max((slide·2 + vselrv2)·1.2 + lnexp, ceil(comp / 2))      (vselrv2 = block-local gathers, A6 only)
bound = max(special loads, other loads / 2, stores + intlv_st·slots, compute)      per unit of work
```

A roofline, not a cycle prediction: it says which resource a layout is bound by on an architecture, and
orders candidates of one archetype. On the measured A5 cells the measured / bound ratio is 1.1–1.6
(§4); a ratio far outside that band means the model is missing a resource for that kernel.

---

## 4. Checked against the measured A5 cells (`--model-check`)

Per 256 values unless noted; "measured" = whole-kernel SIMD cycles ÷ units.

| kernel | layout | bound A5 | measured | ratio | **bound A6 (proposal)** |
|---|---|---:|---:|---:|---:|
| `AntiMxQuantDequant` | linear (`UNPK4_B8` + `PART_P0`) | 8 | 12.1 | 1.52 | 8 |
| | intermediate, INTLV leaf | **6.4** | **9.6** | 1.50 | **4** |
| | intermediate, `vintlv` leaf | 8 | 12.1 | 1.51 | 4.8 |
| | as committed (`vintlv` tree) | 24 | 18.3 | 0.76 | 14.4 |
| `DequantMXFp8` → f32 | linear | 8 | 10.3 | 1.29 | 8 |
| | intermediate, INTLV leaf | **6.4** | **8.5** | 1.32 | **4** |
| `DequantMXFp8` → bf16 | linear, `PART_EVEN` + `PK` | 8 | 10.4 | 1.30 | 8 |
| | intermediate, merge leaf | **7** | **9.4** | 1.34 | **6** |
| `AntiMxQuantDintlvB8Vf` f32 (per 256 of 32 K) | linear (one `BRC_B32` scale) | **5** | **6.2** | 1.24 | 5 |
| | intermediate, INTLV leaf | 6.4 | 7.2 | 1.12 | **4** |
| `AntiMxQuantDintlvB8Vf` bf16 / f16 | linear, `PART_EVEN` + `PK` | **6** | **8.0** | 1.33 | 6 |
| | intermediate, merge leaf | 7 | 8.6 | 1.23 | 6 |
| `DequantMXFp4` → bf16 | linear | 4 | 6.4 | 1.60 | 4 |
| | pair streams, INTLV leaf | **3.2** | **5.1** | 1.60 | **2** |
| `QuantBf16toMXFp8` (whole kernel, 128 windows) | pair layout | 6 | 6.3 | 1.05 | 5 |
| MSD pass 2 (per 512 values) | pair layout | 18 | 23.8 | 1.32 | 14 |

* **Ordering:** every one of the seven measured A–B comparisons is reproduced, with one ratio per kernel
  (1.5 / 1.3 / 1.2–1.3 / 1.6): the intermediate layout wins exactly where the linear form has eight
  special loads per 256 values and loses where it has five. That is the content of the A5 weights.
* **One miss:** the `vintlv` tree of the committed kernel measures *below* its bound (0.76) — six slide
  ops in a row cost less than 4 cycles each there. The slide cost is a port limit, not a latency.
* **What the fit cannot see:** the 1.1–1.6 itself (dependency chains, entry / exit, barriers) — compare
  layouts of the *same* archetype with the same op mix style, not across archetypes.

---

## 5. Fused multiply-add on A6

From `__clang_cce_vector_intrinsics.h` (CANN 9.2.0-beta.2, block `#if __NPU_ARCH__ == 9201 || 9202`):
eight intrinsics × `{f16, bf16, f32}`, all `void op(vector_T &dst, vector_T src0, vector_T src1,
vector_bool mask, mode = MODE_UNKNOWN)` with `MODE_ZEROING`, `MODE_UNKNOWN`, `MODE_MERGING` (under a
predicate, lanes outside the mask keep `dst`). All on the MUL unit: latency 6, throughput 1. The float
`vmula` of that header *is* `vfma`. A5 (CANN 9.1 header) has only `vmula` (int and float) and `vmadd`
(f16, f32, bf16).

| form | mnemonic | dst = …, per the PTO-ISA header (`TMula.hpp` / `TMAdd.hpp`, a6-fma-sign) | dst = …, per `architecture/a6-vector-pipeline.md` §7.3 | agree? |
|---|---|---|---|---|
| accumulator (dst holds the addend) | `vfma` | +a·b + dst | +a·b + dst | yes |
| | `vfms` | −a·b + dst | +a·b − dst | **no** |
| | `vfnma` | −a·b − dst | −a·b + dst | **no** |
| | `vfnms` | +a·b − dst | −a·b − dst | **no** |
| swap (dst holds a multiplicand) | `vmadd` | +a·dst + b | +a·dst + b | yes |
| | `vmsub` | −a·dst + b | b − a·dst | yes |
| | `vnmadd` | −a·dst − b | −(a·dst + b) | yes |
| | `vnmsub` | +a·dst − b | −(a·dst − b) | **no** |

> **Unverified, and it matters:** the two documents disagree on four of the eight sign variants. Both agree
> that each form offers all four combinations of ±product ±addend; they disagree on which mnemonic is
> which (the pipeline page's set is incomplete: its `VFNMA` and `VFNMS` would both be −a·b − c). Neither
> has been run on an A6 model. **Probe:** `cce/a6/LsVar_FmaSignProbe` (local, never committed) runs the
> eight ops and a predicated merge on integer inputs for f32 and bf16 and prints, per op, which formula the
> hardware produced; it compiles on `dav_9201` (host + kernel, zero errors). Run it on a box with the A6
> model before using any negative variant. Until then: fold `c − a·b` only as "one of the accumulator
> forms", never by mnemonic.

**Where the family applies in the Quant / DeQuant set** (a fold needs one multiply and one add / subtract on
the same lanes, with the addend or one multiplicand already in the destination register — no extra move):

| kernel family | expression | A5 | A6 |
|---|---|---|---|
| MSD residual (pass 2) | `r = x − q·s` | 2 ops (`vmul`, `vsub`); or `vmula` with a negated scale (one extra op per scale register) | **1 op** (an accumulator sign variant). The stage is compute-bound (34 ops per 512 values): the fold and the merging convert take it to 28 (§6) |
| antiquantize with offset (`AntiQuantWeightNz`, `AntiquantVFImplW8D64`) | `x·s + o` | 1 op (`vmula`, dst = o) — PTO's A5 path uses `vmul` + `vadd` for `half` | 1 op (`vfma`), predicated merge for the D64 tail |
| per-tensor int8 quant (`StaticQuantBlock`, `quantKernel`) | `x·scale + offset`, then narrow | 1 op instead of 2 — those kernels are bound by the packed store / by scalar work, measured 0 | same |
| MX / NV quantize, dequantize without offset | `x·s` only | — | no fold |
| softmax-type rescale | `s·x − s·xmax` | `vmadd` (dst = x) | `vmadd` |

---

## 5a. `vselrv2` — the A6-only block-local gather

**`vselrv2` is an A6-only instruction.** `dst[b·E + i] = src[b·E + idx[b·E + i]]` for every 32-byte block
`b` (B16: 16 elements per block; B8: 32; no 32-bit element type — an `f32` register is driven through its
16-bit lanes). It runs on the **slide unit**, which on A6 is its own queue (LNQ / EXU2): **latency 10,
throughput 1**, where `vselr` is 13 / 4 — so it is the cheaper select-rearrange, and it no longer competes with
ADD / MUL for an issue slot. [doc: `architecture/a6-vector-pipeline.md` §6; **not measured here**]

What it adds to the search — three moves that were loads or SLIDE-heavy gathers on A5 become *one LNQ op on a
register that is already there*:

| move | A5 | A6 |
|---|---|---|
| transpose inside each 32-byte block (4×4 of halfwords; 4×8 ↔ 8×4 of bytes) | `vselr` over the whole VL (13 / 4 on EXQ0) or a UB round trip | `vselrv2`: 1 LNQ op, same index register for every block |
| repetition — one value per block to all its lanes | `E2B_B16` / `E2B_B32`: a special-mode load (one port, one per cycle) | `NORM` load (two per cycle) + 1 `vselrv2`: **8 different broadcasts per B16 register** in one op; an `f32` block broadcast through the 16-bit lanes (`idx = i mod 2`) |
| upsample in a register (×2, ×4) | `US_B16` / `US_B8`: a special-mode load | `vselrv2` with `idx = i / 2`, `i / 4` |

The second row is the one that changes a layout cost. The linear dequantize loops are bound by their
special-mode loads (8 per 256 values: 4 `UNPK4_B8` + 4 `E2B_B32`); with the scale registers taken from a
normal load of a 32-byte-stride table plus one `vselrv2`, only the four `UNPK4_B8` stay on that port:

| `dequant_widen`, f32, A6 bound per 256 values | special loads | other loads | LNQ ops | compute | bound |
|---|---:|---:|---:|---:|---:|
| linear today (`in_linear_unpk4_scale_relayout`) | 8 | 0 | 0 | 4 | **8** |
| linear + block-broadcast scales (`in_blockbcast_vselrv2`) | 4 | 4 → 2 | 4 → 4.8 | 4 | **4.8** |
| intermediate (`mid_unpk8_eo_intlv_store`) | 4 | 0 | 0 | 4 | **4** |

So on A6 `vselrv2` lifts the *linear* layout from 8 to 4.8; the intermediate layout stays at 4 (compute-bound:
its two `E2B_B32` were not the bound). For the kernels with one `BRC_B32` scale per 256 values nothing changes.
The scale table is 8× the compact size (one scale every 32 bytes), written once with LSU stores.

Not a cross-block gather: the widening idiom of `S8ToS32Vselr*` (`vselr` with index `j mod n`) cannot be
written with it; an index that depends on data is a `vgather`.

Use cases with compile-checked index construction (within-block transposes, block broadcast, `f32` block
broadcast, upsample, adjacent swap, block-local even / odd split, reverse; the integer ops take vector operands
— constants via `vbr`, the shift amount a vector of the same unsigned type): →
[../../case-writing/compare-select-patterns.md](../../case-writing/compare-select-patterns.md) §4A.
**Probe** (local, never committed): `cce/a6/LsVar_Vselrv2Probe` — modes 1–10 check each use case against a
scalar reference; 20–23 time `vselrv2` (B16 independent / dependent chain, B8) against `vselr`; 24–25 time
512 `E2B_B16` special loads against 512 normal loads + `vselrv2`. Compiled on `dav-920r1-vec`, zero errors;
never run.

---

## 5b. What `MODE_MERGING` costs — and the bf16 → fp4 NaN handling

**Rule (user, 2026-11-26):** when the compiler is not supposed to support an instruction or a mode on the
target, read the compiler header and price what it *actually emits*. A mode that compiles is not a mode the
hardware has.

**What the headers say** (`__clang_cce_vector_intrinsics.h`; CANN 9.1 for A5 and 9.2 for A6 have the same structure):

| op written with `MODE_MERGING` | A5 | A6 |
|---|---|---|
| the 7-argument convert `vcvt(dst, src, mask, round, sat, PART_*, mode)` | **not accepted** — "`MODE_ZEROING` or empty in most case … `MODE_MERGING` for DAV_920R1" | **native**: one instruction (`vcvtff_…_m`) |
| every arithmetic / logic op (`vadd`, `vmax`, `vmin`, `vsub`, `vmul`, `vand`, `vor`, `vxor`, `vabs`, `vadds`, `vmuls`, shifts …) | the op into a temporary + **one `VSEL`** (measured) | the op into a temporary + **one `vsel`** (written in the header) |
| `vdup` with a scalar source | **one `VDUPS`** instruction, `#pm=0` (measured) | handed to the backend — **assumed + 1, not run here** |
| the 5-argument `vfcvt(dst, src, round, PART_EVEN/ODD, mode)` | convert + mask + `VSEL` = 3 (measured) | convert + `vsel` |

The header does the expansion in C++: on a V920 target `dst = vsel(tmp, dst, mask)`; on the V300 family
without a V920 target (`isSoftwareMergeMode()`) a masked move, which the A5 log shows as `RV_VSEL`. `vadd` /
`vmax` / `vmin` are routed to a "merging" builtin on non-V920 targets and still arrive as op + `VSEL`.
In the estimator: `ARCH_PROFILES[arch]["merge_extra_ops"]` (1 on both), `vdup_merge_extra_ops` (0 on A5, 1 on A6),
op-mix keys `merge` and `vdup_merge`. `merge_convert` keeps its meaning: the *convert* merge, A6 only.
**A5 probe** (2026-11-26, one run, each op in its own register and store slot; local `cce/a5/LsVar_MergeLowerProbe`):
`vadd` 1 → 2, `vmax` 2, `vmin` 2, `vsub` 2, `vmul` 2, `vand` 2, `vor` 2, `vabs` 2, `vadds` 2, `vmuls` 2,
`vdup` 1, `vsel` 1, `vfcvt` EVEN with merge 3.

**Worked: stage 3 of `QuantBf16toMXFp4Kernel`** (bf16 → fp4; per 256 elements: 1 `DINTLV_B32`, 1 `E2B_B32`
scale load, 2 `vmul`, the NaN handling, 2 `vcvt`, 1 `vor`, 1 `PK_B32` store). A group whose maximum is NaN gets a
NaN scale (E8M0 = `0xFF`). The vendor reference encodes every element of such a group as `0x7`; the bf16 → fp4
convert gives NaN the code `0x0` (measured) — hence the forcing to +Inf before the convert.

| NaN spelling | A5 instr / 256 | A5 bound | A5 measured, 128×128 / 128×256 | A6 instr / 256 | A6 bound |
|---|---:|---:|---|---:|---:|
| compare on the scale + 2 `vdup(MODE_MERGING)` — the A5 kernel until 2026-11-26 | 11 | 3 | 649 / 1156 | 12 (if each vdups costs a select: assumed) | 4 |
| compare on the scale + 2 `vsel` | 11 | 4 | 649 / 1156 | **10** | 4 |
| test on the products: 2 `vand` + 2 `vcmps` + 2 `vsel` — the `cce/a6` twin today | 14 | 6 | not built | 13 | 5 |
| no forcing: a NaN-scale group keeps the convert's code — **the A5 kernel now** | 8 | 3 | **542 / 944**; with the `INTLV_B16` store **533 / 936** | 7 | **2** |

* **OCP MX v1.1.0:** "If X = NaN, then vi = NaN for 1 ≤ i ≤ k regardless of Pi … the element encodings are
  ignored" (5.1); the element encoding under a NaN scale is out of scope (3.1); "Conversion from NaNs is
  implementation-defined" (5.3.3). The standard needs the NaN scale byte, not the code `0x7` — that is the vendor
  reference's choice. Dropping the forcing is compliant and −16.5 % / −18.3 % on A5; it changes the element
  codes of NaN-scale groups against the vendor reference. **Applied on A5 (2026-11-26, the owner's call: stage 2
  is the NaN handler)**: 633 → **533**, 1137 → **936** with the store of the last bullet. The harness compares every
  scale byte and the codes of all other groups; the codes of NaN-scale groups are skipped and counted.
* On A6 the twin's per-lane test is three instructions dearer per 256 elements than the per-group compare with
  `vsel` (13 against 10; bound 5 against 4). Estimate from the headers, not measured. Whether a merged scalar
  `vdup` costs a select on A6 is an assumption until someone runs it there. With the forcing dropped on A5 the
  A5 kernel is ahead of the A6 twin (533 / 936 against 567 / 1044 on the A6 simulator, the pto-vmi README); the
  twin would drop from 13 to 7 instructions per 256 elements without its test (estimate, not ported).
* A scale table duplicated with `vintlv` + 2 `NORM` stores is the wrong spelling on A5: one 2-source `INTLV_B16`
  store (`vsts(v, v, …, INTLV_B16)`) saves the SLIDE op — 649 → **633**, 1156 → **1137** (applied; the same in
  `QuantFP32toMXFp8Ceil` with `INTLV_B32`: 1226 → **1214**). On A6 `vintlv` is two LNQ ops: the store spelling is
  at least as good there (estimate).

---

## 6. The A6 weights proposal

Per archetype: the A6 path the bound proposes, and what has to be measured to turn it into a weight.
Bounds are per unit of work (256 values, 512 for the re-quantize stage); `M` = must be measured on A6.

**`dequant_widen` — fp8 / fp4 in UB → f32 / bf16 out**

| candidate | A6 bound | why | status |
|---|---:|---|---|
| linear: `UNPK4_B8` + `PART_P0`, x4 scale table | 8 (f32) · 8 (bf16) | bound by its 8 special loads per 256 values | the A6 twins today |
| **intermediate: `UNPK_B8` + `PART_P0` / `PART_P2`, x2 scale table, 2-source `INTLV_B32` store** | **4** (f32) | loads and stores halve; LNQ idle | variants `cce/a6/LsVar_DequantMXFp8_eo` (and `DequantMXFp4`'s pair form is the same idea), compile-checked |
| linear + block-broadcast scales (`in_blockbcast_vselrv2`, §5a) | 4.8 | the 4 `E2B_B32` special loads become 4 `NORM` loads + 4 `vselrv2` on the idle LNQ; spelling compile-checked in the probe, not in a kernel |
| intermediate, `vintlv` + NORM leaf | 4.8 | the SLIDE ops are cheap on A6 (LNQ otherwise idle) | variant `LsVar_DequantMXFp8_eo_vintlv`, compile-checked — **M**: which leaf wins is decided by the INTLV store cost |
| **intermediate, merge leaf for bf16: `PART_EVEN(even stream)` + `PART_ODD(odd stream, MODE_MERGING)`, one `NORM_B16` store** | **6** (bf16) | no `vor`, half the loads and stores | in `LsVar_DequantMXFp8_eo`: replaces the pushed A6 bf16 branch (`DINTLV_B8` + 8 linearizing `vintlv` per 512 values) |
| one `BRC_B32` scale per 256 values (`AntiMxQuantDintlvB8Vf`-like) | linear 5 · intermediate 4 | the proposal **flips against A5** (there: 5 < 6.4, intermediate lost): on A5 the INTLV store pays for the halved loads, on A6 it would not if it costs one slot | no A6 twin of this kernel; **M** |

**`quant_narrow` — 16-bit in UB → packed 8 / 4-bit out**

| candidate | A6 bound | status |
|---|---:|---|
| pair layout, `PART_P0` ZEROING + `PART_P1` MERGING, `PK_B32` (`mid_merge2pk`) | 4 | `[A6-sim]` 870 at stage 3 MXFP8; **the A6 quantize kernels already use it** |
| pair layout, bf16 multiply (`mid_pair_bf16mul`) | 3 | when the scale is an exact power of two |
| `vdintlv` demux + 4 MERGING converts → `NORM_B8` (`in_intlv_demux_merge`) | 5 | `[A6-sim]` 1037: more LNQ issues; the one cell the A6 slide cost is fitted on |
| as committed: `vintlv` back to natural + 4-way pack | — | dominated on both arches |

**`roundtrip_residual` — MSD pass 2, the applied fused loop (per 512 values, op mix exact)**

34 compute ops: 4 widens + 4 narrows (`vcvt`), 8 `vmul` (alpha, beta), 4 `vsub` (the residual), 12 for
NaN → +Inf (4 × `vand`, `vcmps_gt`, `vsel`), 2 `vor`; 4 `E2B` scale loads, 3 other loads, 2 stores, 0.5 `vintlv`.

| candidate | A5 bound | A6 bound | note |
|---|---:|---:|---|
| `mid_pair_dintlv_half` (applied on A5) | **18** (compute; measured 23.8, ratio 1.32) | **14** (compute) | **A6: −22 % of the bound from the two A6-only features**: the residual `x − q·s` as one fused op (4 pairs) and `MODE_MERGING` instead of the 2 `vor`. The 0.5 `vintlv` per 512 values is nothing on the LNQ |
| next candidates (either arch) | — | — | the 12 NaN-handling ops per 512 values are the largest block after the converts: a cheaper exact form (one compare + one select on the packed result, or a saturated convert) is the thing to search — not built |

**To turn the proposal into weights (one A6 box):**

1. `M` INTLV store cost: `LsVar_DequantMXFp8_eo` against `…_eo_vintlv`, both cases.
2. `M` the merge leaf for bf16 (same run: case 1).
3. `M` slide cost on a slide-heavy stage (stage-3 demux vs merge2pk exists; add `DequantHiF4`, where the deck has 763 → 501).
4. `M` FMA signs with `LsVar_FmaSignProbe`; then fold the MSD residual on A6 (bound 18 → 14 per 512 values).
5. `M` a cheaper exact NaN → +Inf form for the MSD re-quantize (12 of its 28 ops per 512 values on A6).
6. `M` `vselrv2`: throughput of the block-local gather and the block-broadcast scale path
   (`LsVar_Vselrv2Probe` modes 20–25), then build `in_blockbcast_vselrv2` on `DequantMXFp8` f32.
7. Replace each `layout_model` row of `arch=a6` by a `layout_work` row as it is measured; keep the
   model rows for the cells still open.

---

## 7. A6 cells that are measured (`[A6-sim]`, author's box — nothing verified here)

| cell | numbers | meaning for the layout search |
|---|---|---|
| DequantHiF4, 128×128 | 763 → 501 (`mid_intlv_free`) | removing every `vintlv` from the LNQ stream is the whole win when the LNQ is the bottleneck; EXQ stream identical |
| stage-3 MXFP8 quant | 870 (`mid_merge2pk`) vs 1,037 (`in_intlv_demux_merge`) | +512 LNQ issues for the same result: *slide share* decides, not instruction count |
| convert + pack merge-mode grid (80 cells) | `weights.csv` family `convert_pack` | merge at U=8 is the spill cliff (1.6–11×); s3·U2 / s0·U4 per workload bin |

---

→ [../../case-writing/intermediate-layouts.md](../../case-writing/intermediate-layouts.md) — the layouts
themselves and their A5 measurements
→ [../../architecture/a6-vector-pipeline.md](../../architecture/a6-vector-pipeline.md) — the three-queue
model, FU tables, the FMA family as documented there
→ [../../case-writing/a6-case-writing-notes.md](../../case-writing/a6-case-writing-notes.md) — what changes
when writing a kernel for A6
