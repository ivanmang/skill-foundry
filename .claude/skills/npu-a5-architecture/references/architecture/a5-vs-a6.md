# A5 vs A6 Architecture Comparison

Super-detailed side-by-side comparison of the A5 (Ascend910/DavidV100) and A6 (DavidV121) architectures.
Covers ISA differences, EXU allocation changes, instruction-to-EXU mapping differences, and migration guidance.

**Sources:**
- A5 config: the A5 cloud config (1,234 lines)
- A6 config: the A6 cloud config (1,598 lines)
- A5 VALU table: the A5 VALU spec (242 instruction rows)
- A6 VALU table: the A6 VALU spec (206 instruction rows)
- A6 CA model: the CA model source (rvec unit)

**Related:**
- [A6 Core](a6-core.md) | [A6 Vector Pipeline](a6-vector-pipeline.md) | [A5 Core](a5-core.md) | [A5 Vector Pipeline](a5-vector-pipeline.md)

---

## 1. Identity & Detection

| Property | A5 (DavidV100) | A6 (DavidV121) |
|----------|----------------|-----------------|
| Codename | 1982 / David V100 | DavidV121 |
| `__NPU_ARCH__` | 3101 (also 3510 w/ URMA) | **9201** |
| Arch macro | `PTO_NPU_ARCH_A5` | `PTO_NPU_ARCH_A6` |
| SoC string | `Ascend950PR_9599` / `Ascend910_9599` | `dav_9201` |
| Simulator | `runtime_camodel` | `runtime_camodel` (same) |
| Config file | the A5 cloud config | the A6 cloud config |
| Bisheng arch | `dav-c310` (single .so) | `dav-920r1-vec` + `dav-920r1-cube` (2 .so) |
| ISA version | 11.9.6 (`isa_version=1176`) | 11.9.8 (`DavidV121_tag_isa11.9.8_20260811`) |
| VALU chip_id | `valu_option=9` | `valu_option=51270` |
| Comm support | Full | `PTO_COMM_NOT_SUPPORTED` |

---

## 2. Core & Subcore Structure

| Property | A5 | A6 | Impact |
|----------|-----|-----|--------|
| Cube cores | 1 | 1 | Same |
| Vec subcores | **2** (veccore0, veccore1) | **1** (veccore0) | **Halved** — A6 has half the vector throughput per AI Core |
| sub_core list | `[cubecore0,veccore0,veccore1]` | `[cubecore0,veccore0]` | — |
| Cross-core sync | FFTS (`VEC_CORE_ID_OFFSET=16`) | **Intra-block** (`set_intra_block`/`wait_intra_block`) | **Fundamental change** |
| `wait_intra_block_en` | 0 | **1** | — |
| `vec_core_num` | 2 | 1 | — |

**Migration impact**: A5 kernels using `TSync_Custom` with `flag_id + 16` (cross-core sync) will **DEADLOCK on A6**. Must replace with `TSync_A6::set_intra_block()` / `wait_intra_block()`.

---

## 3. EXU Architecture — THE Critical Difference

### 3.1 EXU Count

| | A5 | A6 |
|---|---|---|
| EXU count | **2** (EXU0, EXU1) | **3** (EXU0, EXU1, **EXU2=LNQ**) |
| EXU2 | Does not exist | **LNQ** — dedicated for SLIDE + LNEXP |
| Queue types | EXQ0, EXQ1 (+ VEC for slide/reduce) | EXQ0, EXQ1, **LNQ** (EXQ2) |

### 3.2 Queue Reorganization

| A5 Queue | A6 Queue | Instructions Affected |
|----------|----------|----------------------|
| VALU (EXQ0/EXQ1) | EXQ (EXQ0/EXQ1) | Most arithmetic — same routing |
| VEC (slide/reduce/interleave) | **LNQ** (EXU2) | Slide, reduce, interleave, pack — **new dedicated queue** |
| VEC (SFU/MOVP) | VEC | SFU histogram, MOVP — unchanged |

**Key insight**: A5's "VEC" label was a catch-all for instructions that didn't go through the main EXQs. A6 splits this into "LNQ" (slide/reduce/interleave → EXU2) and "VEC" (SFU/MOVP → separate unit).

### 3.3 EXU Allocation Configuration

**A5**: No `[RVEC.EXQ]` or `[RVEC.LNQ]` config sections — allocation is hardcoded.

**A6**: Configurable via `[RVEC.EXQ]` and `[RVEC.LNQ]`:
```toml
# A6 only — does NOT exist in A5 config
[RVEC.EXQ]
exq_fu_type_issue = [2, 2, 2, 2, 2, 0, 0]  # [ADD_CONV, MUL, MOV, LUT, LNEXP, SLIDE, SFU]

[RVEC.LNQ]
slide_enter_lnq = true
lnexp_enter_lnq = true
```

### 3.4 EXU Pipeline Timing

| Parameter | A5 | A6 |
|-----------|-----|-----|
| `exu_decode_pipe` | (not in config) | 2 |
| `exu_output_pipe` | (not in config) | 1 |
| `exu_wb_latency` | (not in config) | 3 |
| `exq_depth` | (not in config) | 16 |
| `lnq_depth` | (does not exist) | 13 |
| `exq_iss_width` | (not in config) | [1, 1, 1] |
| `I1_slot_num` | (not in config) | 2 (dual issue) |

---

## 4. Memory Hierarchy

| Buffer | A5 | A6 | Change |
|--------|-----|-----|--------|
| L0A | 64 KB | 64 KB | — |
| L0B | 64 KB | 64 KB | — |
| L0C | 256 KB | 256 KB | — |
| L1 | 512 KB | 512 KB | — |
| **UB** | **256 KB** | **384 KB** | **+50%** |
| SMASK | 256 B | 256 B | — |
| Scalar_Buf | 16 KB | 16 KB | — |
| SSBuf | 3 KB | 2 KB | -1 KB |
| DCACHE | 32 KB | 32 KB | — |

### 4.1 UB Differences

| Parameter | A5 | A6 |
|-----------|-----|-----|
| `total_size` | 262144 (256 KB) | **393216 (384 KB)** |
| `ub_multi_instance` | (not set) | **1** |
| `ub_instance_size` | (not set) | 196608 (192 KB) |
| `subbank_line_size` | 8 | **16** (wider) |
| `buffer_line_size` | 32 | 32 |
| `buffer_bank_count` | 16 | (not in A6 config) |
| `bank_id_offset` | 8 | (not in A6 config) |
| Valid range | restricted | **full 0x0–0x60000** |

### 4.2 L0C Vec Read Latency

| Parameter | A5 | A6 | Impact |
|-----------|-----|-----|--------|
| `l0c_vec_read_dat_latency` | 6 | **9** | A6 is **3 cycles slower** for L0C→VEC reads |

### 4.3 Bandwidth

| Path | A5 | A6 | Notes |
|------|-----|-----|-------|
| L1 → L0A | 256 B/cyc | 256 B/cyc | Same |
| L1 → L0B | 256 B/cyc | 256 B/cyc | Same |
| L1 → L0A (MX) | — | **64 B/cyc** | A6 new (MX matmul) |
| L1 → L0B (MX) | — | **64 B/cyc** | A6 new (MX matmul) |
| L1 → L0C | — | 64 B/cyc | A6 new explicit |
| L1 → SMASK | — | 32 B/cyc | A6 new explicit |

### 4.4 Cube / Matmul Low-Precision Throughput — ⚠️ IMPORTANT NUANCE

**Is HiF4/MXFP4 matmul throughput better on A6, or the same?** — The raw per-MAC speed is the **same**; the **support/breadth** is better on A6.

Cube matmul cycles = `m_frac × k_frac × n_frac × cycle_ratio_`, where `cycle_ratio_ = (CUBE_SIZE²)/cube_spec_npe = (16²)/256 = 1`. The K-tile size (denominator of `k_frac`) sets per-dtype throughput — and **this formula is identical on A5 and A6**:

| Dtype class | K-tile | Relative throughput | A5? | A6? |
|---|---|---|---|---|
| FP32 | CUBE_SIZE/16 = 1 | 1× | ✓ | ✓ |
| FP16/BF16 (baseline) | CUBE_SIZE = 16 | 16× | ✓ | ✓ |
| INT8/FP8/HiF8 (8-bit) | 2×CUBE_SIZE = 32 | 32× (2× FP16) | ✓ | ✓ |
| **4-bit** (S4, **MXFP4** E2M1/E1M2, **HIF4HIF4**) | **4×CUBE_SIZE = 64** | **64× (4× FP16)** | MXFP4 only | **MXFP4 + HiF4** |

Base cube params are identical: `cube_spec_npe=256`, `CUBE_SIZE=16`, `FP32_FP16_mac_ratio=16`, `m/n_frac_size=16`, `cube_stage_num=26`.

**What A6 improves on the cube side (capability, not raw speed):**
1. **HiF4 is NEW** — A5 has ONLY MXFP4. A6 adds **HIF4HIF4** + mixed HiF4 (E4M3HIF4, E5M2HIF4, F16HIF4, BF16HIF4), all at the same 4× FP16 rate.
2. **peSlice2 (PeSlice 2.0) is NEW** — A6 enables `peSlice2_ca_en=true` (cube_peSlice2_stage_num=30, +4 cyc latency). Enables **mixed-precision** matmul combos A5 lacks: 16-bit×4-bit (Fp16*MxFp4, Fp16*Hif4, Bf16*Hif4), 8-bit×4-bit (MxFp8*Hif4), Hif4e6m2 — keep one operand higher-precision (e.g. FP16 weights × MXFP4 activations).
3. **MXFP4 3-way + C accumulation** (`mxfp4_3way_plusC_en`, default off) — **numerical/rounding micro-arch mode, NOT a cycle saver**. The cycle counter (`get_mmad_iter`) and cube FSM never read this flag (K-tile = a_col/64 regardless); it only swaps `funCfg_peArch` (2-way vs 3-way) inside the PE-slice arithmetic, changing mantissa bit-widths/rounding. In this DV121 CA model the 3-way MXFP4 path is unimplemented (`VALU_ASSERT(false && "...a temp Ver in DV121.")`, the PE-slice arithmetic (fp_peslice)).
4. **S8S4 mixed-int matmul** (`s8s4_en=true` on A6, `false` on A5).

**Net**: MXFP4 raw speed is the same (4× FP16 on both). A6's cube improvement is **dtype breadth** (HiF4 added, peSlice2 mixed-precision, S8S4) at the same fast 4-bit rate, plus a small +4-cyc pipeline latency for the peSlice2 path. (`mxfp4_3way_plusC_en` is a numerical mode, not a perf feature — see above.)

**Source**: the cube cycle-count function (get_mmad_iter) (k_frac formula), the cube PV decode (dtype enum), the PE-slice header (fp_peslice) (peSlice 1.0/2.0), `[CUBE]` config sections.

---

## 5. ISA Differences

### 5.1 New Instructions in A6

#### v2 Family (LNQ/EXU2 — SLIDE FU)

| Instruction | A5 Equivalent | A6 Lat/Thpt | A5 Lat/Thpt | Notes |
|-------------|---------------|-------------|-------------|-------|
| VINTLVv2 | VINTLV (dropped) | 8/1 | 8/1 | Same latency, renamed |
| VDINTLVv2 | VDINTLV (dropped) | 8/1 | 8/1 | Same latency, renamed |
| PINTLVv2 | PINTLV (dropped) | 8/1 | 8/1 | Same latency, renamed |
| PDINTLVv2 | PDINTLV (dropped) | 8/1 | 8/1 | Same latency, renamed |
| VCADDv2 | VCADD (dropped) | 10-13/1 | 13-21/1 | **Faster** |
| VCMAXv2 | VCMAX (dropped) | 10/1 | 13-14/1 | **Faster** |
| VCMINv2 | VCMIN (dropped) | 10/1 | 13-14/1 | **Faster** |
| VSELRv2 | (new) | 10/1 | — | New variant |
| VPACKv2 | VPACK (variant) | 8/1 | 8/1 | New variant |

#### v2 Reduce Family (EXQ — ADD_CONV FU) — MAJOR CHANGE

| Instruction | A5 Equivalent | A6 FU | A6 Lat/Thpt | A5 Lat/Thpt | Change |
|-------------|---------------|-------|-------------|-------------|--------|
| VCPADDv2 | VCPADD | **ADD_CONV** | 4/1 | 9/1 (SLIDE/VEC) | **↓5 latency, FU changed** |
| VCGADDv2 | VCGADD | **ADD_CONV** | 5-10/1 | 10-15/1 (SLIDE/VEC) | **↓5 latency, FU changed** |
| VCGMAXv2 | VCGMAX | **ADD_CONV** | 5-6/1 | 10/1 (VEC) | **↓4-5 latency, FU changed** |
| VCGMINv2 | VCGMIN | **ADD_CONV** | 5-6/1 | 10/1 (VEC) | **↓4-5 latency, FU changed** |

**This is the most significant ISA change for performance**: Reduce operations moved from the slow VEC/SLIDE pipeline (A5) to the fast ADD_CONV/EXQ pipeline (A6), with latency reductions of 4-8 cycles.

#### ⚠️ Semantic Differences & Compiler Lowering (A5→A6) — CRITICAL

The v2 instructions are NOT just renamed A5 instructions — they have **different semantics**, and the compiler **lowers A5 intrinsics to combinations of A6 v2 instructions**. This is the key to understanding A6's scheduling advantage.

**A5 instructions are monolithic** (one instruction = full reduce + pack).
**A6 v2 instructions are two-stage** (group-reduce produces a wider intermediate; a separate cascade/pack step finishes it).

**Two-stage reduction model (A6):**
- **Stage 1 — group reduce** (per-32B-block, result kept IN-PLACE, wider): VCGADDv2/VCGMAXv2/VCGMINv2/VCPADDv2 → **ADD_CONV/EXQ** (fast pipeline, lat 4-6)
- **Stage 2a — cascade** (block results → single global result + index): VCADDv2/VCMAXv2/VCMINv2 → **SLIDE/LNQ** (lat 10-13)
- **Stage 2b — pack** (block results → packed to LSBs): VPACKv2 → **SLIDE/LNQ** (lat 8)

**Compiler lowering** (calling an A5-named intrinsic on A6, `__NPU_ARCH__==9201`):

| A5 intrinsic | A6 lowers to | Stage 1 unit | Stage 2 unit | Cross-unit? |
|---|---|---|---|---|
| `vcadd()` | `vcgaddv2` + `vcaddv2` | ADD_CONV/EXQ | SLIDE/LNQ | **YES** |
| `vcgadd()` | `vcgaddv2` + `vpackv2` | ADD_CONV/EXQ | SLIDE/LNQ | **YES** |
| `vcmax()` | `vcgmaxv2` + `vcmaxv2` | ADD_CONV/EXQ | SLIDE/LNQ | **YES** |
| `vcmin()` | `vcgminv2` + `vcminv2` | ADD_CONV/EXQ | SLIDE/LNQ | **YES** |
| `vcgmax()` | `vcgmaxv2` + `vpackv2` | ADD_CONV/EXQ | SLIDE/LNQ | **YES** |
| `vcgmin()` | `vcgminv2` + `vpackv2` | ADD_CONV/EXQ | SLIDE/LNQ | **YES** |
| `vcpadd()` | `vcpaddv2` + `vpack_u642u32` | ADD_CONV/EXQ | SLIDE/LNQ | **YES** |
| `vintlv(d0,d1,...)` | 2× `vintlvv2` | SLIDE/LNQ | SLIDE/LNQ | No |
| `vdintlv(d0,d1,...)` | 2× `vdintlvv2` | SLIDE/LNQ | SLIDE/LNQ | No |

**Source**: `__clang_cce_vector_intrinsics.h` v920 macros (lines 718-753, 10521-10674). Guard `#if (__NPU_ARCH__ == 9201) || (__NPU_ARCH__ == 9202)`.

**The scheduling advantage** (why A6 pipelining gets better):
1. **Cross-unit overlap**: every A5 reduce lowers to a Stage-1 op on ADD_CONV (EXQ0/EXQ1) + a Stage-2 op on SLIDE (LNQ/EXU2). The two stages run on **different units** and can overlap in the OOO engine — the group-reduce doesn't block the LNQ, and the cascade/pack doesn't block the EXQ.
2. **Deferred pack pattern**: call the v2 instructions directly instead of the A5 name. Use `vcgmaxv2` (group max, ADD_CONV) **inside the loop** — keep the wider per-block result, feed it back across iterations. Do ONE `vpackv2` (SLIDE/LNQ) **outside the loop** at the end. If you still need element-wise `vmax` inside the loop on the packed result, do that too. **A6 adds flexibility**: choose WHEN to pack.
3. **Fast group-reduce**: the group-reduce stage (VCGADDv2/VCGMAXv2) is on ADD_CONV (lat 5-6) — much faster than A5's monolithic SLIDE/VEC (lat 9-15). Only the cascade/pack step pays the SLIDE/LNQ latency.

**Caveat**: the advantage holds when neither EXQ nor LNQ is already saturated. If EXU2/LNQ is bottlenecked (heavy SLIDE+LNEXP), adding more v2 cascade/pack there won't help.

**Instruction count implication**: calling an A5-named reduce on A6 emits **2 instructions** instead of 1. For cycle estimation, count the v2 instructions on their respective units:
- `vcadd()` → 1 VCGADDv2 (**EXQ/ADD_CONV**) + 1 VCADDv2 (**LNQ/SLIDE**)
- `vcgmax()` → 1 VCGMAXv2 (**EXQ/ADD_CONV**) + 1 VPACKv2 (**LNQ/SLIDE**)
- `vintlv(d0,d1,...)` → 2 VINTLVv2 (**LNQ/SLIDE**) — A5 was 1 instruction

#### FMA Family (EXQ — MUL FU) — NEW

| Instruction | A6 Lat/Thpt | Operation |
|-------------|-------------|-----------|
| VFMA | 6/1 | d = a*b + c |
| VFMS | 6/1 | d = a*b - c |
| VFNMA | 6/1 | d = -(a*b) + c |
| VFNMS | 6/1 | d = -(a*b) - c |
| VMSUB | 6/1 | d = c - a*b |
| VNMADD | 6/1 | d = -(a*b + c) |
| VNMSUB | 6/1 | d = -(a*b - c) |

All have latency 6, throughput 1 — same as VMULA/VMADD. These provide fused multiply-add variants that A5 did not have (A5 only had VMULA/VMADD/VAXPY).

#### Other New Instructions

| Instruction | FU | Notes |
|-------------|-----|-------|
| VRSQRT | (forced EXQ0) | Reciprocal sqrt, NOT in VALU table |
| VSTUR/VSTAR | LSU | Store unaligned/aligned register |
| VGATHERB | GSU | Gather with byte index |
| VAG | ASU | Vector address generate |
| VCVTFF2 extended | ADD_CONV | e8m0, e6m2, rcpe6m2 types |
| VEXP (f16) | LNEXP→LNQ | New HP path (`LNEXP_VEXP_F16_X4_HP`) |

### 5.2 Dropped A5 Instructions

#### W* (Wide-48) Instructions — Dropped (were Support=NO in A5 too)

ALL W* instructions are Support=NO in both A5 and A6:
- WADD, WADDA, WSUB, WSUBA, WADDSUB, WCVT48
- WPACKT, WPACKT_RS, WPACK, WPACK_RS, WPACKA, WPACKA_RS
- WPACKST, WPACKST_RS, WPACKS, WPACKS_RS, WPACKSA, WPACKSA_RS
- WPACKIT, WPACKIT_RS, WPACKI, WPACKI_RS, WPACKIA, WPACKIA_RS
- WMOVT, WMOV, WDUPS
- WMUL, WMULA, WMULS, WMULAS

#### Non-v2 Interleave/Slide/Reduce — Dropped (Replaced by v2)

| Dropped A5 | A6 Replacement | Notes |
|------------|----------------|-------|
| VINTLV | VINTLVv2 | Old interleave → v2 variant |
| VDINTLV | VDINTLVv2 | Old deinterleave → v2 variant |
| PINTLV | PINTLVv2 | Old predicate interleave → v2 |
| PDINTLV | PDINTLVv2 | Old predicate deinterleave → v2 |
| VSLIDE | (none) | Slide not available in A6 |
| PSLIDE | (none) | Predicate slide not available |
| VCADD | VCADDv2 | Cascade add → v2 |
| VCPADD | VCPADDv2 | Partial add reduce → v2 |
| VCGADD | VCGADDv2 | Cascade group add → v2 |
| VCGMAX | VCGMAXv2 | Cascade group max → v2 |
| VCGMIN | VCGMINv2 | Cascade group min → v2 |
| VCMAX | VCMAXv2 | Cascade max → v2 |
| VCMIN | VCMINv2 | Cascade min → v2 |

#### Other Dropped

| Dropped A5 | Notes |
|------------|-------|
| VCBMAX, VCBMIN | Bounded cascade max/min (Support=NO in A5) |
| VADIF, VADD3, VSAD | (Support=NO in A5) |
| VSADD, VSSUB, VSADDS | (Support=NO in A5) |
| VRND, VRNDS, VRNDI | Rounding (Support=NO in both) |
| VEXP2 | (Support=NO in A5, remapped in A6) |
| VCLS | Count leading sign (Support=NO in A6) |
| VBCNT | Bit count (Support=NO in A6) |

### 5.3 FU Assignment Changes

| Instruction Family | A5 FU | A6 FU | Impact |
|--------------------|-------|-------|--------|
| VSHL/VSHR/VSHLS/VSHRS/VSHLI/VSHRI | **MUL** | **MOV** | Moved from MUL to MOV FU |
| VABS_FP/VNEG_FP | **LUT** | **MOV** | LUT eliminated |
| VRELU | **LUT** | **MOV** | LUT eliminated |
| VBCNT/VCLS | **LUT** | **MOV** (but Support=NO) | LUT eliminated |
| VCPADDv2/VCGADDv2/VCGMAXv2/VCGMINv2 | **SLIDE** (VEC) | **ADD_CONV** (EXQ) | **Major: moved to fast pipeline** |
| VCADDv2/VCMAXv2/VCMINv2 | **SLIDE** (VEC) | **SLIDE** (LNQ) | Stay in SLIDE, now EXU2 |
| VINTLVv2/VDINTLVv2/PINTLVv2/PDINTLVv2 | **SLIDE** (VEC) | **SLIDE** (LNQ) | Stay in SLIDE, now EXU2 |
| VSELR/VDUP/VDUPM/VSQZ/VUSQZ | **SLIDE** (VEC) | **SLIDE** (LNQ) | Stay in SLIDE, now EXU2 |
| VPACK/VZUNPACK/VSUNPACK/PPACK/PUNPACK | **SLIDE** (VEC) | **SLIDE** (LNQ) | Stay in SLIDE, now EXU2 |
| MOVVP | **SLIDE** (VEC) | **SLIDE** (LNQ) | Stay in SLIDE, now EXU2 |
| VDIV/VSQRT/VLN/VEXP/VEXPDIF | **LNEXP** (VALU) | **LNEXP** (LNQ) | Now goes to EXU2 |

---

## 6. Latency/Throughput Comparison (Key Instructions)

### 6.1 ADD_CONV FU

| Instruction | A5 Lat/Thpt | A6 Lat/Thpt | Change |
|-------------|-------------|-------------|--------|
| VADD/VSUB (int) | 4 / 2 | 3 / 1 | ↓1 latency, ↓ throughput (no dual-issue) |
| VADD/VSUB (fp) | 4 / 1 | 4 / 1 | Same |
| VMAX/VMIN | 3 / 1 | 3 / 1 | Same |
| VADDS/VMINS (int) | 4 / 2 | 3 / 1 | ↓1 latency, ↓ throughput |
| VADDC/VSUBC | 4 / 2 | 3 / 1 | ↓1 latency, ↓ throughput |
| VABS_INT/VNEG_INT | 4 / 2 | 3 / 1 | ↓1 latency, ↓ throughput |
| VCI (int) | 4 / 2 | 3 / 1 | ↓1 latency, ↓ throughput |
| VCVT_F2I | 5 / 2 | 5 / 2 | Same |
| VCVT_F2F | 4 / 1 | 4 / 1 | Same |

**Trend**: Integer ADD-class instructions are 1 cycle faster in A6 but lose dual-issue (throughput drops from 2 to 1). FP operations are unchanged.

### 6.2 MUL FU

| Instruction | A5 Lat/Thpt | A6 Lat/Thpt | Change |
|-------------|-------------|-------------|--------|
| VMUL (int) | 5 / 2 | 5 / 2 | Same |
| VMUL (fp) | 5 / 1 | 5 / 1 | Same |
| VMULA (int) | 6 / 2 | 6 / 2 | Same |
| VMULA (fp) | 6 / 1 | 6 / 1 | Same |
| VMADD (fp) | 6 / 1 | 6 / 1 | Same |
| VFMA (fp) | — | 6 / 1 | **NEW** |
| VAXPY (fp) | 6 / 1 | 6 / 1 | Same |
| VLRELU/VPRELU | 5 / 1 | 5 / 1 | Same |

**Trend**: MUL FU latencies are unchanged. A6 adds the FMA family (7 new instructions, all 6/1).

### 6.3 MOV FU

| Instruction | A5 Lat/Thpt | A6 Lat/Thpt | Change |
|-------------|-------------|-------------|--------|
| VAND/VOR/VXOR/VNOT | 3 / 1 | 3 / 1 | Same |
| VMOV/VSEL | 3 / 1 | 3 / 1 | Same |
| VABS_FP/VNEG_FP | **2 / 1** (LUT) | **3 / 1** (MOV) | **↑1 latency** (LUT→MOV) |
| VRELU | **2 / 1** (LUT) | **3 / 1** (MOV) | **↑1 latency** (LUT→MOV) |
| VSHL/VSHR | 3 / 1 (MUL) | 3 / 1 (MOV) | Same latency, different FU |
| VSHLS/VSHRS | 3 / 1 (MUL) | 3 / 1 (MOV) | Same latency, different FU |
| VSHLI/VSHRI | 3 / 1 (MUL) | 3 / 1 (MOV) | Same latency, different FU |

**Trend**: MOV FU latencies mostly unchanged. LUT instructions (VABS_FP, VNEG_FP, VRELU) are 1 cycle slower due to LUT elimination. Shift ops moved from MUL to MOV (same latency).

### 6.4 LNEXP FU (→ LNQ/EXU2 in A6)

| Instruction | A5 Lat/Thpt | A6 Lat/Thpt | Change |
|-------------|-------------|-------------|--------|
| VDIV (f16) | 19 / 8 | **15 / 4** | ↓4 latency, ↓2× throughput |
| VDIV (f32) | 14 / 4 | **12 / 2** | ↓2 latency, ↓2× throughput |
| VSQRT (f16) | 19 / 8 | **15 / 4** | ↓4 latency, ↓2× throughput |
| VSQRT (f32) | 14 / 4 | **12 / 2** | ↓2 latency, ↓2× throughput |
| VLN (f16) | 20 / 8 | **16 / 4** | ↓4 latency, ↓2× throughput |
| VLN (f32) | 15 / 4 | **13 / 2** | ↓2 latency, ↓2× throughput |
| VEXP (f16) | 18 / 8 | **12 / 2** | ↓6 latency, ↓4× throughput |
| VEXP (f32) | 13 / 4 | **11 / 2** | ↓2 latency, ↓2× throughput |
| VEXPDIF (f16) | 16 / 4 | **14 / 2** | ↓2 latency, ↓2× throughput |
| VEXPDIF (f32) | 15 / 4 | **13 / 2** | ↓2 latency, ↓2× throughput |

**Trend**: LNEXP instructions are **consistently faster** (lower latency) in A6 but have **consistently lower throughput** (fewer instructions per cycle). This suggests A6 traded throughput for latency — each instruction completes faster, but you can't issue as many per cycle.

### 6.5 SLIDE FU (→ LNQ/EXU2 in A6)

| Instruction | A5 Lat/Thpt | A6 Lat/Thpt | Change |
|-------------|-------------|-------------|--------|
| VINTLV/VDINTLV/PINTLV/PDINTLV | 8 / 1 (VEC) | 8 / 1 (LNQ, v2) | Same |
| VSELR | 13 / 4 (VEC) | 13 / 4 (LNQ) | Same |
| VDUP/VDUPM | 8 / 1 (VEC) | 8 / 1 (LNQ) | Same |
| VSQZ | 15 / 5 (VEC) | 15 / 4 (LNQ) | Thpt ↓1 |
| VUSQZ | 12 / 4 (VEC) | 12 / 4 (LNQ) | Same |
| MOVVP | 13 / 4 (VEC) | 13 / 4 (LNQ) | Same |
| VPACK | 8 / 1 (VEC) | 8 / 1 (LNQ) | Same |
| VCADD (int1632) | 13 / 1 (VEC) | 10 / 1 (LNQ, v2) | ↓3 latency |
| VCADD (f16) | 21 / 1 (VEC) | 13 / 1 (LNQ, v2) | ↓8 latency |
| VCADD (f32) | 19 / 1 (VEC) | 13 / 1 (LNQ, v2) | ↓6 latency |
| VCMAX/VCMIN (b16) | 14 / 1 (VEC) | 10 / 1 (LNQ, v2) | ↓4 latency |
| VCMAX/VCMIN (b32) | 13 / 1 (VEC) | 10 / 1 (LNQ, v2) | ↓3 latency |

**Trend**: Most SLIDE instructions have the same latency/throughput (just renamed from VEC to LNQ). The cascade operations (VCADD, VCMAX, VCMIN) are significantly faster in A6 (↓3-8 cycles).

### 6.6 SFU FU

| Instruction | A5 Lat/Thpt | A6 Lat/Thpt | Change |
|-------------|-------------|-------------|--------|
| DHISTv2 | 12 / 4 (VEC) | 12 / 4 (VEC) | Same |
| CHISTv2 | 12 / 4 (VEC) | 12 / 4 (VEC) | Same |

---

## 7. Config Parameter Comparison

### 7.1 Sections Present in A6 but Absent in A5

| Section | Purpose |
|---------|---------|
| `[RVEC.EXQ]` | EXQ allocation configuration |
| `[RVEC.LNQ]` | LNQ diversion configuration |
| `[RVEC.VALU]` | VALU table selection |
| `[RVEC.PI]` | Pipe Interlock throttling |

### 7.2 Sections Present in A5 but Absent in A6

| Section | Purpose |
|---------|---------|
| `[SIMT.ARCH]` | SIMT architecture params (`valu_option=9`, `isa_version=1176`, `total_reg_num=131072`, `max_warp_num=64`, `thread_num=32`) |

### 7.3 Key Parameter Differences

| Parameter | A5 | A6 | Section |
|-----------|-----|-----|---------|
| `vec_core_num` | 2 | 1 | [ARCH] |
| `wait_intra_block_en` | 0 | 1 | [ARCH] |
| `tde_sreg_latency` | 11 | 10 | [SIMD.IFU] |
| `valu_option` | 9 | 51270 | [SIMT.ARCH] / [RVEC.VALU] |
| `vec_ic_size` | 16384 | 8192 | [IFU] |
| `vec_ic_way_num` | 4 | 2 | [IFU] |
| `l0c_vec_read_dat_latency` | 6 | 9 | [L0C] |
| `ub_total_size` | 262144 | 393216 | [UB] |
| `ub_subbank_line_size` | 8 | 16 | [UB] |

---

## 8. Build System Comparison

| Aspect | A5 | A6 |
|--------|-----|-----|
| bisheng `--cce-aicore-arch` | `dav-c310` | `dav-920r1-vec` + `dav-920r1-cube` |
| `.so` per kernel | 1 | 2 (vec + cube) or 3 (+fused) |
| `--cce-pto-enable` | used | not used |
| `--cce-auto-sync=off` | not set | set |
| Include order | SDK headers suffice | repo `pto-isa/include` MUST be first |
| TMOV L0C→UB | `DualModeSplitM` | `SingleModeVec0` |
| UB size | 256 KB | 384 KB |
| Vec subcores | 2 | 1 |
| Sync model | Cross-core FFTS | Intra-block |

---

## 9. Intrinsic Header Comparison

### 9.1 A6 Dedicated Intrinsics (~20 headers)

`common.hpp`, `datatype.hpp`, `header.hpp`, `utils.hpp`, `TLoad.hpp`, `TExtract.hpp`, `TMatmul.hpp`, `TQuant.hpp` (163 KB), `TMov.hpp`, `TReshape.hpp`, `TSync.hpp`, `SyncAll.hpp`, `TShiftOp.hpp`, `TShl.hpp`, `TShlS.hpp`, `TShr.hpp`, `TShrS.hpp`, `custom/TSync_A6.hpp`

### 9.2 A6 Reuses A5 For (~110 intrinsics)

`TAdd.hpp`, `TSub.hpp`, `TMul.hpp`, `TCvt.hpp`, `TAssign.hpp`, `TStore.hpp`, all `TColExpand*`, all `TRowExpand*`, all `TPart*`, `TGather*`, `TScatter*`, `TAnd*`, `TOr*`, `TXor*`, `TMax*`, `TMin*`, etc.

### 9.3 Key Intrinsic Differences

| Intrinsic | A5 | A6 |
|-----------|-----|-----|
| TMOV (L0C→UB) | `DualModeSplitM` | `SingleModeVec0` |
| TSync | `TSync_Custom` (cross-core) | `TSync_A6` (intra-block) |
| TLoad | A5 distribution modes | A6 distribution modes (may differ) |
| TMatmul | Standard fp16/bf16/int8 | + MX/HiF4/MXFP4/MXFP8 |
| TQuant | Standard quant | + HiF4/MXFP4/FP8 (163 KB header) |
| Shift family (TShl/TShr) | In A5 headers | Dedicated A6 headers |

---

## 10. Case Inventory Comparison

| Category | A5 | A6 |
|----------|-----|-----|
| PTO-ISA manual kernels | 9 dirs | 1 (fa4_hif4) + 1 empty (flash_atten_a6) |
| PTO-ISA unit tests | 161 dirs | 11 (main) / 9 (csjlchen) |
| PTO-VMI CCE kernels | 167 dirs | 3 (cce/a6/) + ~7 scattered |
| PTO-VMI DSL files | 260 (all default a5) | 9 a6-aware (but DSL blocked) |
| automode | a2a3, a5 | **no a6** |
| costmodel | a2a3, a5 | **no a6** |
| Comm tests | yes | **no** (`PTO_COMM_NOT_SUPPORTED`) |

---

## 11. Migration Guide: A5 → A6

### 11.1 Must-Fix Items

1. **Sync**: Replace `TSync_Custom` (flag_id + 16) with `TSync_A6::set_intra_block()` / `wait_intra_block()`
2. **TMOV**: Change `DualModeSplitM` to `SingleModeVec0`
3. **Build**: Split into vec + cube `.so`s, set `--cce-aicore-arch=dav-920r1-vec` / `dav-920r1-cube`
4. **Include path**: Place repo `pto-isa/include` FIRST (before SDK headers)
5. **Compiler flags**: Add `--cce-auto-sync=off`, remove `--cce-pto-enable`
6. **UB size**: Can use up to 384 KB (0x60000) — update buffer allocation
7. **ICache**: Smaller (8 KB / 2-way vs 16 KB / 4-way) — may need to split large VFs

### 11.2 Should-Optimize Items

1. **Use v2 instructions**: Replace VINTLV→VINTLVv2, VCADD→VCADDv2, VCPADD→VCPADDv2, etc.
2. **Use FMA family**: VFMA/VFMS/VFNMA/VFNMS for fused multiply-add (new in A6)
3. **Reduce operations**: VCPADDv2/VCGADDv2 are now in ADD_CONV (EXQ) — much faster than A5's VEC/SLIDE
4. **MX matmul**: Use TMATMUL_MX for HiF4/MXFP4/MXFP8 if applicable
5. **LNQ awareness**: SLIDE/LNEXP instructions go to EXU2 (LNQ) — plan instruction mixing to keep all 3 EXUs busy

### 11.3 Watch Out For

1. **Throughput changes**: Integer ADD lost dual-issue (thpt 2→1). LNEXP throughput halved.
2. **L0C vec read**: 3 cycles slower (6→9) — L0C→VEC data path is slower
3. **LUT instructions**: VABS_FP/VNEG_FP/VRELU are 1 cycle slower (2→3)
4. **DSL blocked**: pto-vmi DSL cannot target A6 (ptoas has no `--pto-arch=a6`) — only CCE works
5. **No comm**: A6 has no collective communication support

---

## 12. Summary: What Changed and Why

| Change | A5 → A6 | Rationale |
|--------|---------|-----------|
| 2→1 vec subcores | Halved | Consolidation — single more powerful vec core |
| 2→3 EXUs | +1 (LNQ) | Dedicated unit for slide/lnexp → better pipeline utilization |
| 256→384 KB UB | +50% | More workspace for larger tiles |
| Cross-core→intra-block sync | Changed | Single vec core doesn't need cross-core sync |
| LUT eliminated | Removed | LUT instructions merged into MOV |
| v2 instructions | Added | Renamed/optimized slide/reduce/interleave variants |
| FMA family | Added | 7 new fused multiply-add variants |
| Reduce v2 → ADD_CONV | Moved | Reduce ops now use fast EXQ pipeline (↓5-8 latency) |
| MX matmul | Added | HiF4/MXFP4/MXFP8 support for low-precision AI |
| ICache 16→8 KB | Reduced | Area tradeoff, compensated by vf_early_fetch |
| TDE 11→10 | Faster | 1 cycle faster scalar reg copy |
