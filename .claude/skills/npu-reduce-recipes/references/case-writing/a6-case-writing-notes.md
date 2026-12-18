# A6 (DavidV121) Case-Writing Notes

A6-specific guidance that **updates** the A5-based case-writing skill files for the DavidV121
architecture (NPU_ARCH 9201). The other case-writing docs were validated on A5; this file gives
the A6 corrections per topic so you can write/optimize A6 kernels correctly.

> **Why this file exists**: A6 reorganizes the EXU model (3 EXUs, not 2), changes FU assignments,
> adds/drops instructions, and alters latencies/throughputs. Rather than duplicating every A5 doc,
> this file states the A6 delta for each topic and links to the canonical A6 architecture refs.
>
> **Primary A6 references:**
> - [A6 Vector Pipeline](../architecture/a6-vector-pipeline.md) — 3-EXU model, routing, latency table
> - [A5 vs A6 Comparison](../architecture/a5-vs-a6.md) — full diff + migration guide (§11)
> - [A6 Core](../architecture/a6-core.md) — memory hierarchy (384 KB UB), intra-block sync, build

---

## 0. The One Fact That Changes Everything

**A6 has 3 EXUs, not 2.** A5 had EXU0 + EXU1 (everything went through EXQ0/EXQ1). A6 adds
**EXU2 = LNQ**, a dedicated unit for SLIDE and LNEXP instructions.

| Instruction class | A5 routing | **A6 routing** |
|-------------------|------------|----------------|
| ADD_CONV (vadd/vsub/vmax/vmin/vcvt/vcmp...) | EXQ0 ⇄ EXQ1 | EXQ0 ⇄ EXQ1 (same) |
| MUL (vmul/vmadd/vfma...) | EXQ0 ⇄ EXQ1 | EXQ0 ⇄ EXQ1 (same) |

> **Fused multiply-add on A6 (2026-11-25).** Both forms exist for f16 / bf16 / f32 with all four sign
> combinations: accumulator `dst = ±a·b ± dst` (`vfma`, `vfms`, `vfnma`, `vfnms`) and swap
> `dst = ±a·dst ± c` (`vmadd`, `vmsub`, `vnmadd`, `vnmsub`), MUL unit, latency 6, throughput 1, predicated
> `MODE_MERGING`. A5 has only the positive `vmula` / `vmadd`. **Which mnemonic is which sign is not settled**:
> the PTO-ISA header comments and the A6 pipeline page disagree on four of the eight; see the table and the
> probe in [../performance/lowering-search/arch-paths.md](../performance/lowering-search/arch-paths.md) §5.
> For register layouts: a fold removes one EXU op per register pair — it changes which layout wins only
> where compute is the bound (it is not, in the MSD re-quantize stage: 16 scale loads per 512 values).
| MOV (vand/vor/vmov/vshl/vsel...) | EXQ0 ⇄ EXQ1 | EXQ0 ⇄ EXQ1 (same) |
| **LNEXP** (vdiv/vsqrt/vln/vexp) | EXQ0 ⇄ EXQ1 | **LNQ / EXU2** (separate unit) |
| **SLIDE** (vintlv/vdintlv/vcadd/vcmax/vselr/vpack...) | EXQ0 only | **LNQ / EXU2** (separate unit) |
| **Reduce v2** (vcpaddv2/vcgaddv2/vcgmaxv2/vcgminv2) | SLIDE/VEC (EXQ0) | **ADD_CONV / EXQ0⇄EXQ1** (moved!) |
| SFU (dhistv2/chistv2) | separate | separate (light) |

**Consequence**: Many A5 rules that say "SLIDE serializes on EXQ0" are partly obsolete on A6 —
SLIDE now has its own unit (EXU2/LNQ). But SLIDE and LNEXP **share EXU2**, so they contend with
each other (not with ADD/MUL). And reduce v2 ops are now FAST (ADD_CONV) instead of slow (SLIDE).

---

## 1. Updates to kernel-writing-rules.md

### R2 (Minimize SLIDE; push reduction to ADD) — A6 update
- **A5**: SLIDE → EXQ0-only, 1/cyc, no dual-issue, 15-cyc latency — the compute bottleneck.
- **A6**: SLIDE → **LNQ/EXU2** (separate unit, depth 13). SLIDE no longer steals EXQ0 slots from
  ADD/MUL. **But** SLIDE + LNEXP share EXU2 (both diverted to LNQ), so a kernel heavy in BOTH
  vdiv/vexp AND vintlv/vcadd will contend on EXU2.
- **A6 win**: Reduce v2 ops (VCPADDv2, VCGADDv2, VCGMAXv2, VCGMINv2) **moved to ADD_CONV**
  (EXQ0⇄EXQ1), latency ~4-6 (A5 was ~9-15 in SLIDE/VEC). So cross-lane reduces are now FAST and
  dual-issuable with ADD. The A5 advice "use vmax-trees (ADD) instead of vcmax (SLIDE)" is less
  critical on A6 because vcmaxv2/vcgmaxv2 themselves are faster — but vmax-trees still win for
  very large reductions.
- **Still true**: offload data rearrangement to LSU dist-modes (R3) — LSU path is free of EXU
  cost on both A5 and A6.

### R5 (Choose ISA that maximizes parallel issue) — A6 update
- A5 question: *"can this run on EXQ1 in parallel with its neighbor, or force EXQ0?"*
- **A6 question**: *"which unit does this go to — EXU0/EXU1 (EXQ, dual-issue) or EXU2 (LNQ)?*
  *Does it contend with other SLIDE/LNEXP on EXU2?"* Mix SLIDE/LNEXP work with ADD/MUL work to
  keep all 3 EXUs busy. On A6, a pure-SLIDE kernel (e.g. heavy vintlv) saturates only EXU2 while
  EXU0/EXU1 sit idle — interleave ADD/MUL compute to use them.

### R6 (Roofline / bottleneck) — A6 update
- LNEXP **throughput roughly halved** on A6 (thpt 8→4 for f16, 4→2 for f32) but **latency
  lowered** (↓2-6 cyc). So LNEXP-bound kernels behave differently: each instruction finishes
  faster, but fewer can issue per cycle. Re-derive `EXU_cyc` for LNEXP on A6.
- L0C→VEC read latency rose 6→9 cyc — cube-output-feeding-vector paths are 3 cyc slower.
- UB 384 KB (R8) → ~1.5× more rows/core under double-buffering.

### R8 (Tile by UB and core count) — A6 update
- A6 UB = **384 KB** (A5: 256 KB) → `rows ≈ (UB/2)/(N·sizeof)` gives ~1.5× more rows/core.
- A6 has **1 vec subcore** per AI core (A5: 2). So total vec cores ≈ 36 (A5: 72). Per-AI-core
  vector throughput is halved, but each subcore has 3 EXUs (more parallel issue width per op mix).

### R11 (Unroll; 2× saturates EXU) — A6 update
- A6 ICache is **8 KB / 2-way** (A5: 16 KB / 4-way). Large unrolled bodies may ICache-miss on A6
  where they fit on A5. Watch `icache_miss` and split large VFs if it's nonzero.

### R12/R13 (Scalar/predicate) — A6 update
- ASU behavior is essentially unchanged (own IDU slot, 1/cyc). `tde_sreg_latency` 11→10 (1 cyc
  faster scalar-reg copy). The PLT/POST_UPDATE rules (R13) carry over unchanged.

---

## 2. Updates to vloop-steady-state-patterns.md

- The §1 resource budget table (EXQ0/EXQ1, LSU, ASU) is A5. On A6 read it as:
  EXU0/EXU1 (EXQ, ADD_CONV+MUL+MOV alternate, 1/cyc each) + **EXU2 (LNQ, SLIDE+LNEXP, 1/cyc)**
  + LSU + ASU. Queue depths: EXQ0/EXQ1 = 16, **LNQ = 13**.
- The `EXU_cyc = ceil(SLIDE_count) + ceil((ADD+MUL)/2)` A5 formula becomes on A6:
  `EXU_cyc = max( ceil(SLIDE+LNEXP count on EXU2), ceil((ADD_CONV+MUL+MOV)/2 on EXU0/EXU1) )`
  — i.e. the two unit groups run in parallel; the bottleneck is whichever group is busier.
- Dual-issue ratio metric (`c_exq{0,1}_empty`) generalizes to also check EXU2/LNQ utilization.

---

## 3. Updates to reduce-patterns.md

This is the **most affected** topic, because reduce ops moved pipelines AND changed semantics on A6.

### 3.1 The Semantic Change (A5 monolithic → A6 two-stage)

**A5 reduce instructions are monolithic**: one instruction does the full lane-reduce + pack-down. E.g. `vcadd` adds ALL elements → 1 result; `vcgmax` finds per-block max → packed to LSBs.

**A6 v2 reduce instructions are two-stage**: the compiler splits each A5 reduce into a **group-reduce** (per-32B-block, result kept IN-PLACE, wider) + a **cascade/pack** step. The two stages are on **DIFFERENT units**:

| Stage | Instructions | Unit | Latency |
|-------|-------------|------|---------|
| **Stage 1 — group reduce** | VCGADDv2, VCGMAXv2, VCGMINv2, VCPADDv2 | **ADD_CONV → EXQ0/EXQ1** (fast!) | 4-6 (int), 8-10 (fp) |
| **Stage 2a — cascade** (→ 1 global result + index) | VCADDv2, VCMAXv2, VCMINv2 | SLIDE → LNQ/EXU2 | 10-13 |
| **Stage 2b — pack** (→ LSBs) | VPACKv2 | SLIDE → LNQ/EXU2 | 8 |

### 3.2 Compiler Lowering (calling A5 names on A6)

When you call an A5-named intrinsic on A6 (`__NPU_ARCH__==9201`), the compiler automatically emits both stages:

| A5 call | A6 emits | Stage 1 (EXQ) | Stage 2 (LNQ) |
|---|---|---|---|
| `vcadd(dst,src,pg)` | vcgaddv2 + vcaddv2 | VCGADDv2 (ADD_CONV, lat 5-10) | VCADDv2 (SLIDE, lat 10-13) |
| `vcgadd(dst,src,mask)` | vcgaddv2 + vpackv2 | VCGADDv2 (ADD_CONV, lat 5-10) | VPACKv2 (SLIDE, lat 8) |
| `vcmax(dst,src,mask)` | vcgmaxv2 + vcmaxv2 | VCGMAXv2 (ADD_CONV, lat 5-6) | VCMAXv2 (SLIDE, lat 10) |
| `vcmin(dst,src,mask)` | vcgminv2 + vcminv2 | VCGMINv2 (ADD_CONV, lat 5-6) | VCMINv2 (SLIDE, lat 10) |
| `vcgmax(dst,src,mask)` | vcgmaxv2 + vpackv2 | VCGMAXv2 (ADD_CONV, lat 5-6) | VPACKv2 (SLIDE, lat 8) |
| `vcgmin(dst,src,mask)` | vcgminv2 + vpackv2 | VCGMINv2 (ADD_CONV, lat 5-6) | VPACKv2 (SLIDE, lat 8) |
| `vcpadd(dst,src,pg)` | vcpaddv2 + vpack_u642u32 | VCPADDv2 (ADD_CONV, lat 4) | VPACK (SLIDE, lat 8) |

**Source**: `__clang_cce_vector_intrinsics.h` v920 macros (lines 10521-10674), guard `#if (__NPU_ARCH__ == 9201) || (__NPU_ARCH__ == 9202)`.

### 3.3 The Scheduling Advantage (why A6 pipelining gets better)

Because the two stages are on **different units** (Stage 1 on EXQ, Stage 2 on LNQ), they can **overlap** in the OOO engine. The group-reduce doesn't block the LNQ; the cascade/pack doesn't block the EXQ. When neither unit is bottlenecked, the pipelining just gets better than A5's monolithic single-unit single-instruction approach.

### 3.4 New Reduction Patterns (call v2 directly)

A6 adds **flexibility** — you don't have to let the compiler do the default 2-instruction lowering. You can call the v2 instructions **directly**:

**Pattern A — Deferred pack (hoist pack out of loop)**:
```cpp
// Instead of calling vcgmax() (which does vcgmaxv2 + vpackv2 each iter),
// call vcgmaxv2 INSIDE the loop (group max, ADD_CONV/EXQ, keeps wider result),
// then ONE vpackv2 OUTSIDE the loop (SLIDE/LNQ).
vector_T acc = zero;
for (int i = 0; i < N; ++i) {
    vcgmaxv2(acc, data[i], mask);   // group max per block, feed back (ADD_CONV/EXQ)
    // ... can do other ADD/MUL work here — EXU0/EXU1 and LNQ are free for it
}
vpackv2(result, acc);  // ONE pack at the very end (SLIDE/LNQ)
```
If you still need element-wise `vmax` inside the loop on the packed result, do that too — A6 lets you choose **when** to pack.

**Pattern B — Use vcgmaxv2 inside loop, vmax tree alongside**:
```cpp
// vcgmaxv2 (group max, ADD_CONV/EXQ) inside loop + vmax (ADD, EXQ) for element-wise
// both on EXQ — they alternate. The vpackv2 (LNQ) only at the end.
```

**Pattern C — Cross-unit overlap**:
Because Stage 1 (VCPADDv2/VCGADDv2) is on EXQ and Stage 2 (VPACK/VCADDv2) is on LNQ, interleave them with other ADD/MUL (EXQ) and other SLIDE/LNEXP (LNQ) work to keep both units busy.

### 3.5 Reduce Latency/Throughput (A5 → A6)

| Reduce op | A5 (SLIDE/VEC, EXQ0) | **A6** (split across EXQ + LNQ) |
|-----------|----------------------|--------|
| VCPADD | SLIDE, lat 9, thpt 1 | **VCPADDv2 → ADD_CONV/EXQ, lat 4** + VPACK → SLIDE/LNQ, lat 8 |
| VCGADD | SLIDE, lat 10-15 | **VCGADDv2 → ADD_CONV/EXQ, lat 5-10** + VPACKv2 → SLIDE/LNQ, lat 8 |
| VCGMAX | VEC, lat 10 | **VCGMAXv2 → ADD_CONV/EXQ, lat 5-6** + VPACKv2 → SLIDE/LNQ, lat 8 |
| VCGMIN | VEC, lat 10 | **VCGMINv2 → ADD_CONV/EXQ, lat 5-6** + VPACKv2 → SLIDE/LNQ, lat 8 |
| VCADD | VEC, lat 13-21 | VCGADDv2 → ADD_CONV/EXQ, lat 5-10 + **VCADDv2 → SLIDE/LNQ, lat 10-13** |
| VCMAX | VEC, lat 13-14 | VCGMAXv2 → ADD_CONV/EXQ, lat 5-6 + **VCMAXv2 → SLIDE/LNQ, lat 10** |
| VCMIN | VEC, lat 13-14 | VCGMINv2 → ADD_CONV/EXQ, lat 5-6 + **VCMINv2 → SLIDE/LNQ, lat 10** |

**Implications:**
- The A5 anti-pattern "vcmax serializes on EXQ0, 15-cyc latency" is **largely gone** on A6: the group-reduce (VCGMAXv2) is on the fast ADD_CONV pipeline (5-6 cyc), and the cascade (VCMAXv2) is on its own LNQ unit (10 cyc). They don't block EXQ0/EXQ1.
- The "use vmax-trees (ADD) + 1 vcmax at the end" A5 recipe still works on A6 but the payoff is smaller because vcmaxv2's group stage is already fast. For moderate V, a direct vcgmaxv2-inside-loop + vpackv2-at-end pattern may now be competitive.
- **DINTLV/PK LSU dist-modes are unchanged** (R3 still applies) — still free of EXU cost.
- A6 tiling: UB 384 KB → ~1.5× rows/core; but 1 vec subcore/core (36 total) vs A5 72. Net per-chip parallelism ≈ halved.

**vcpmaxv2 is excluded from analysis** per exploration scope (not covered).

---

## 4. Updates to intlv-dintlv-patterns.md

- A5 instructions VINTLV/VDINTLV/PINTLV/PDINTLV → **A6 v2 variants**: VINTLVv2, VDINTLVv2,
  PINTLVv2, PDINTLVv2. Latency 8 (same as A5), throughput 1.
- A6 routing: SLIDE → **LNQ/EXU2** (not "EXQ0-only" as the A5 doc states). They no longer
  contend with ADD/MUL on EXQ0/EXQ1; they contend with other SLIDE/LNEXP on EXU2.
- The "EXQ allocation = EXQ0 only (alloc option = 0)" A5 note is **wrong for A6**: on A6 these go
  to LNQ. `exq_fu_type_issue[SLIDE]=0` in the config refers to EXQ allocation, but
  `slide_enter_lnq=true` diverts them to LNQ before EXQ routing applies.
- LSU dist-modes (DINTLV_B32/B16, INTLV/PK stores) are unchanged — still the preferred way to
  rearrange data (free of EXU cost on both A5 and A6).
- **Dropped on A6**: VSLIDE, PSLIDE (no replacement — use LSU dist-modes or v2 interleave).

---

## 5. Updates to compare-select-patterns.md / broadcast-duplicate-patterns.md

- VSEL (MOV, EXQ0⇄EXQ1) — unchanged on A6.
- **VSELRv2 is an A6-only instruction** (SLIDE/LNQ, lat 10, thpt 1). A5 has only VSELR (VEC, lat 13, thpt 4).
  On A6 use VSELRv2 for select-rearrange; it's on EXU2 (own unit) so it won't block ADD/MUL.
  It is a *block-local* gather (indices 0..15 per 32-byte block for B16, 0..31 for B8), not a cross-block
  one. Use cases — within-block transposes, per-block broadcast, in-register upsample, and the layout one:
  **a per-group scale register from a normal load + one VSELRv2 instead of an `E2B` special-mode load** —
  with compile-checked snippets: [compare-select-patterns.md](compare-select-patterns.md) §4A;
  priced for the layout search: [../performance/lowering-search/arch-paths.md](../performance/lowering-search/arch-paths.md) §5a.
- VDUP/VDUPM/VDUPS/VBR (MOV, broadcast) — unchanged routing on A6 (MOV still EXQ0⇄EXQ1). The A5
  note "MOV round-robins EXQ0/EXQ1, broadcasts dual-issue with ADD" still holds on A6.

---

## 6. Updates to convert-patterns.md

- VCVT family (ADD_CONV) — routing unchanged on A6. Most latencies same; integer cvt variants
  slightly faster.
- **A6 new cvt types**: VCVTFF2 extended with e8m0, e6m2, rcpe6m2 (for HiF4/MXFP4 support).
- The "merge-mode gap" A6 advantage noted in convert-patterns.md (MODE_MERGING saves 3 ADD instrs
  + 3 VREGs vs A5 PART-channel approach) is correct and a real A6 win for every fused
  softmax+quant kernel.
- **HiF4 upcast/downcast ladder** (A6 `TQuant.hpp` `CalcFp4Values_Cont`) is A6-only; use the A6
  TQuant intrinsics for f4e1m2 quantization.
- VOR (MOV) used to merge PART channels — unchanged routing on A6 (MOV EXQ0⇄EXQ1).

---

## 7. Updates to load-dist-modes.md / store-dist-modes.md

- LSU dist-modes (NORM, DINTLV_B32/B16, E2B, BRC, PK4, PK, INTLV) execute on the **LSU**, not
  the EXU, on both A5 and A6. They are free of EXU cost. This is unchanged on A6.
- **A6 TMOV (L0C→UB)** uses `SingleModeVec0` (A5 used `DualModeSplitM`). When porting cube→vector
  data movement, update the TMOV mode.
- A6 UB is 384 KB (full range 0x0–0x60000 valid) — larger buffers fit; A5's restricted UB ranges
  no longer apply.
- A6 has **no separate ref_LSU / ref_SFU sheets** in the VALU workbook (A5 had them) — the LSU
  dist-mode semantics are inherited; refer to A5 docs for dist-mode details, they carry over.

---

## 8. Updates to squeeze-patterns.md

- VSQZ/VUSQZ (SLIDE) → **LNQ/EXU2** on A6 (A5 doc says "EXQ0 only" — that's A5). Latency 15/12
  (VSQZ 15, VUSQZ 12), throughput 4 (A5 VSQZ thpt was 5; A6 is 4). Routing change means VSQZ no
  longer blocks ADD/MUL on EXQ0/EXQ1 — it contends with other SLIDE/LNEXP on EXU2.
- The "VSQZ is SLIDE EXQ0-only, no dual-issue with other SLIDE" note generalizes on A6 to
  "VSQZ is on EXU2/LNQ, no dual-issue with other SLIDE/LNEXP on EXU2" — but it CAN run in
  parallel with ADD/MUL on EXU0/EXU1.
- The STORE_REG hint + vstus/vstur chain deadlock rule carries over unchanged (LSU behavior same).

---

## 9. Updates to sort-patterns.md / SFU

- A6 SFU is **light**: only DHISTv2, CHISTv2 (lat 12, thpt 4). A5 SFU also handled VBS32, VNCHWCONV,
  VMS4 — check whether those are still available on A6 before using (the A6 VALU table only lists
  the two histogram instructions; VBS32/VNCHWCONV status should be verified against the A6 ISA doc).
- SFU still runs **in parallel** with EXU/LSU on A6 (separate unit). The "do other vector work
  while SFU runs" advice still holds.

---

## 10. A6 Build & Sync Notes (for case-writing)

- **Split-arch compile**: A6 needs `--cce-aicore-arch=dav-920r1-vec` AND `dav-920r1-cube`
  (2 .so per kernel, or 3 with fused `dav-920r1`). A5 used single `dav-c310`.
- **Include path**: repo `pto-isa/include` MUST be first (SDK 9.1.0 headers lack
  `PTO_NPU_ARCH_A6` branches → ~20 compile errors otherwise).
- **Compiler flags**: add `--cce-auto-sync=off`; remove `--cce-pto-enable`.
- **Sync**: replace A5 `TSync_Custom` (flag_id + 16 cross-core) with `TSync_A6::set_intra_block()`
  / `wait_intra_block()`. **A5 cross-core sync DEADLOCKS on A6.**
- **TMOV L0C→UB**: `SingleModeVec0` (A5: `DualModeSplitM`).
- **Comm**: A6 has `PTO_COMM_NOT_SUPPORTED` — no collective-comm test cases.
- **ICache**: 8 KB / 2-way (A5: 16 KB / 4-way) — keep VFs compact; verify `icache_miss == 0`.

---

## 11. A6 Case Inventory (for reference when writing new cases)

| Category | A6 location | Count | Status |
|----------|-------------|-------|--------|
| PTO-ISA manual kernel | `kernels/manual/a6/fa4_hif4/` | 1 | ✅ compile-green (HiF4 attention) |
| PTO-ISA unit tests | `tests/npu/a6/src/st/testcase/` | 11 (main) / 9 (csjlchen) | ✅ tadd, tload_hif4, tmatmul(_mx), tquant(_fused/_mx), vcvt_mode_exp, tplt_llm_bench(_sweep), tshl/tshls/tshr/tshrs (csjlchen) |
| PTO-VMI CCE | `pto-vmi/cce/a6/` | 3 | ✅ VcvtMergeMode, AbsReduceMax, QuantBf16toMXFp4Square |
| DSL | `pto-vmi/dsl/` | 9 a6-aware | ❌ blocked (ptoas has no `--pto-arch=a6`) |
| automode | — | 0 | ❌ no a6 (only a2a3, a5) |
| costmodel | — | 0 | ❌ no a6 |
| comm | — | 0 | ❌ `PTO_COMM_NOT_SUPPORTED` |

---

## Related Documents

→ [kernel-writing-rules.md](kernel-writing-rules.md) — the A5 rules this file updates
→ [instruction-families.md](instruction-families.md) — A5 instruction table (with A6 note header)
→ [reduce-patterns.md](reduce-patterns.md) — A5 reduce recipes (most affected by A6)
→ [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) — A6 3-EXU model + latency table
→ [a5-vs-a6.md](../architecture/a5-vs-a6.md) — full A5↔A6 diff + migration guide
→ [a6-core.md](../architecture/a6-core.md) — A6 memory hierarchy, sync, build
