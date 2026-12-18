# A6 Vector Unit Pipeline Model

Detailed micro-architecture model for the A6 (DavidV121) vector pipeline.
Covers the **3-EXU architecture** (EXU0, EXU1, EXU2=LNQ), instruction routing, FU modeling,
scheduling logic, and instruction throughput/latency.

**CA model source:** `dvc_model_dv121_exploration/davinci_model/src/pem/unit/rvec/`
**VALU table (authoritative):** `generated/pem_rvec_valu_tb_v310_simd_david121_release.cc` (482 entries)
**ISA Excel:** `valu_info_simd_david121_release.xlsx` sheet `310` (206 instruction rows)

**Related documents:**
- [A6 Core Architecture](a6-core.md) — Full AI Core (1 AIC + 1 AIV), memory hierarchy, intra-block sync
- [A5 vs A6 Comparison](a5-vs-a6.md) — Detailed diff of ISA, EXU allocation, instruction mapping
- [A5 Vector Pipeline](a5-vector-pipeline.md) — The predecessor 2-EXU pipeline
- [Performance Prediction](../performance/prediction.md) — Cycle estimation methodology

---

## 1. The 3-EXU Architecture (Critical)

### 1.1 Overview

**A6 has 3 Execution Units (EXUs):**

| EXU | Fed by | Contains | Instructions |
|-----|--------|----------|-------------|
| **EXU0** | EXQ0 | ADD_CONV, MUL, MOV, SFU | Arithmetic, multiply, logical, histogram |
| **EXU1** | EXQ1 | ADD_CONV, MUL, MOV | Arithmetic, multiply, logical |
| **EXU2** | LNQ (LNSHQ) | SLIDE, LNEXP | Slide, reduce, interleave, pack, div/sqrt/ln/exp |

**This is the single most important architectural change from A5** (which had only 2 EXUs).

### 1.2 Source Code Evidence

From `pem_rvec_exu.h` (class `PemRvecExu`):
```cpp
// 3 pipeline objects (A5 had only 2)
p_exu_pipeline_t p_pipe_line_0_;  // EXU0
p_exu_pipeline_t p_pipe_line_1_;  // EXU1
p_exu_pipeline_t p_pipe_line_2_;  // EXU2 = LNQ

// 3 ISU interfaces
p_isu_intf_t isu_exq_inf0_;  // EXQ0 → EXU0
p_isu_intf_t isu_exq_inf1_;  // EXQ1 → EXU1
p_isu_intf_t isu_exq_inf2_;  // LNQ → EXU2

inline auto& get_pipeline_0() { return *p_pipe_line_0_; }  // EXU0
inline auto& get_pipeline_1() { return *p_pipe_line_1_; }  // EXU1
inline auto& get_pipeline_2() { return *p_pipe_line_2_; }  // EXU2 = LNQ
```

From `pem_rvec_define.h`:
```cpp
enum class IsuQueue {
    LDQ = 0, SHQ, SHQ0, SHQ1, LSFIFO, LNSHQ, LSQ, ASU, STQ, GAQ,
    EXQ0,     // → EXU0
    EXQ1,     // → EXU1
    EXQ2,     // → EXU2
    LNQ,      // = EXQ2 (alias)
    UNDEF
};
```

### 1.3 Queue Structure Diagram

```
                         ┌──────────────────┐
                         │      IDU         │
                         │ (dispatch by     │
                         │  pipe type)      │
                         └────────┬─────────┘
                                  │
                    ┌─────────────┼─────────────┐
                    │             │             │
                    ▼             ▼             ▼
              ┌──────────┐ ┌──────────┐ ┌──────────┐
              │   SHQ    │ │  LNSHQ   │ │  LDQ/STQ │
              │(ex instr)│ │(slide/   │ │(load/store│
              │          │ │ lnexp)   │ │  instr)   │
              └────┬─────┘ └────┬─────┘ └──────────┘
                   │            │
          ┌────────┼────────┐   │
          │        │        │   │
          ▼        ▼        ▼   ▼
       ┌──────┐ ┌──────┐ ┌──────────┐
       │ EXQ0 │ │ EXQ1 │ │   LNQ    │
       │depth │ │depth │ │  depth   │
       │ =16  │ │ =16  │ │  =13     │
       └──┬───┘ └──┬───┘ └────┬─────┘
          │        │          │
          ▼        ▼          ▼
       ┌──────┐ ┌──────┐ ┌──────────┐
       │EXU0  │ │EXU1  │ │  EXU2    │
       │ADD   │ │ADD   │ │  =LNQ    │
       │MUL   │ │MUL   │ │  SLIDE   │
       │MOV   │ │MOV   │ │  LNEXP   │
       │SFU   │ │      │ │          │
       └──────┘ └──────┘ └──────────┘
```

**Queue depths**: `exq_depth=16`, `lnq_depth=13`
**Issue widths**: `exq_iss_width=[1,1,1]` (one instruction per cycle per queue)
**SHQ→EXQ issue**: `shq2exq_iss_width=[1,1,1,1]` (one per cycle to each of EXQ0, EXQ1, LNQ, LSQ)

---

## 2. Functional Unit (FU) Types

### 2.1 FU Enumerations

A6 uses **two** FU-related enumerations:

**`func_unit_type_t`** (used for EXQ allocation routing — 7 types):
```cpp
enum class FunctionUnitType {
    ADD_CONV,   // [0] — add/sub/max/min/cmp/cvt/reduce_v2
    MUL,        // [1] — mul/fma/madd/axpy/prelu
    MOV,        // [2] — logical/move/shift/select/dup
    LUT,        // [3] — lookup table (UNUSED in A6 — LUT eliminated)
    LNEXP,      // [4] — div/sqrt/ln/exp/expdif
    SLIDE,      // [5] — slide/interleave/pack/unpack/squeeze/reduce
    SFU,        // [6] — special function (histogram)
    UNDEF
};
```

**`active_md_type_t`** (used in VALU table for instruction→FU mapping — 11 types):
```cpp
enum class ActiveModuleType {
    ADD_CONV,   // Arithmetic + conversion + reduce_v2
    ADD_DUAL,   // (unused in A6)
    INT_DIV,    // (unused in A6 — integer div has Support=NO)
    LNEXP,      // Div/sqrt/ln/exp
    SLIDE,      // Slide/interleave/pack/reduce
    MOV,        // Logical/move/shift
    SFU,        // Histogram
    LUT,        // (unused in A6 — LUT FU eliminated)
    CVT,        // (unused in A6 — conversions use ADD_CONV)
    UNDEF
};
```

**Key**: A6 **eliminates the LUT FU** that existed in A5. Instructions previously in LUT (VABS_FP, VNEG_FP, VRELU, VBCNT, VCLS) are moved to MOV FU in A6.

### 2.2 FU to Instruction Mapping (Authoritative, from CA model)

| FU (active_md) | # entries | Latencies | Throughputs | Key Instructions |
|----------------|-----------|-----------|-------------|------------------|
| **ADD_CONV** | 276 | 3,4,5,6,7,8,10 | 1,2 | VADD, VSUB, VMAX, VMIN, VABSDIF, VCMP, VADDS, VADDC, VADDCS, VSUBC, VSUBCS, VMAXS, VMINS, VCMPS, VABS_INT, VNEG_INT, VCVT_F2I, VCVT_F2F, VCVT_F2F2, VCVT_I2F, VCVT_I2I, VTRC, VCI, **VCPADDv2**, **VCGADDv2**, **VCGMAXv2**, **VCGMINv2** |
| **MUL** | 50 | 5,6 | 1,2 | VMUL, VMULL, VMULA, VMULS, VMULSCVT, **VFMA**, **VFMS**, **VFNMA**, **VFNMS**, VMADD, **VMSUB**, **VNMADD**, **VNMSUB**, **VAXPY**, VLRELU, VPRELU |
| **MOV** | 83 | 3,4 | 1,2 | VABS_FP, VNEG_FP, VRELU, VAND, VOR, VXOR, VNOT, VMOV, VSEL, VDUPI, VDUPS, VBR, PAND, POR, PXOR, PNOT, PSEL, PSET, PLT, PLTM, MOVP, **VSHL**, **VSHR**, **VSHLS**, **VSHRS**, **VSHLI**, **VSHRI** |
| **LNEXP** | 11 | 11,12,13,14,15,16 | 2,4 | VDIV, VSQRT, VLN, VEXP, VEXPDIF |
| **SLIDE** | 60 | 8,10,12,13,15 | 1,4 | **VCADDv2**, **VCMAXv2**, **VCMINv2**, **VINTLVv2**, **VDINTLVv2**, **PINTLVv2**, **PDINTLVv2**, VSELR, **VSELRv2**, VDUP, VDUPM, VSQZ, VUSQZ, MOVVP, VPACK, **VPACKv2**, VZUNPACK, VSUNPACK, PPACK, PUNPACK |
| **SFU** | 2 | 12 | 4 | DHISTv2, CHISTv2 |

**Bold** = new in A6 or moved from a different FU in A5.

---

## 3. Instruction Routing: How Instructions Reach the Right EXU

### 3.1 The Three-Stage Routing Process

Instruction routing in A6 follows three stages:

```
Stage 1: IDU (set_idu_disp_tgt) — route by pipe type
    RVECEX → SHQ or LNSHQ (based on ex_issue_option)
    RVECLD → LDQ/LSFIFO/GAQ (based on ga_issue_option)
    RVECST → SHQ/LSFIFO/STQ (based on st_sc_issue_option)

Stage 2: IDU (enter_lnfifo) — check if instruction should go to LNQ
    if slide_enter_lnq and active_md == SLIDE → LNSHQ (→ LNQ → EXU2)
    if lnexp_enter_lnq and active_md == LNEXP → LNSHQ (→ LNQ → EXU2)

Stage 3: OOO (enter_exq0) — for instructions in SHQ, decide EXQ0 vs EXQ1
    if is_ex0_instr (SEND/FORK/Wreg) → EXQ0 forced
    else: lookup exq_fu_type_issue[fu_type]:
        0 → EXQ0 only
        1 → EXQ1 only
        2 → alternate EXQ0 ⇄ EXQ1 (per-FU round-robin)
```

### 3.2 Stage 1: IDU Dispatch (`set_idu_disp_tgt`)

From `pem_rvec_idu.cc` line 1116-1134:
```cpp
if (instr->pipe() == isa_pipe_t::RVECEX) {
    if (ex_issue_option == 0) {
        p_uop->idu_disp_tgt = isu_queue_t::SHQ;      // All go to SHQ
    } else if (ex_issue_option == 1) {
        if (enter_lnfifo(p_uop)) {
            p_uop->idu_disp_tgt = isu_queue_t::LNSHQ; // Slide/LNEXP → LNSHQ
        } else {
            p_uop->idu_disp_tgt = isu_queue_t::SHQ;   // Others → SHQ
        }
    }
}
```

**A6 config**: `ex_issue_option = 0` — all EX instructions go to SHQ first, then SHQ→LNQ diversion happens later.

### 3.3 Stage 2: LNQ Diversion (`enter_lnfifo`)

From `pem_rvec_idu.cc` line 1137-1157:
```cpp
bool PemRVecIDU::enter_lnfifo(p_rvec_uop_t p_uop) {
    if (slide_enter_lnq) {   // A6: true
        for (auto& active_md : p_uop->p_rvalu_info_->active_md_) {
            if (active_md == active_md_type_t::SLIDE) {
                p_uop->single_exq_issue = true;
                return true;  // → LNSHQ → LNQ → EXU2
            }
        }
    }
    if (lnexp_enter_lnq) {   // A6: true
        for (auto& active_md : p_uop->p_rvalu_info_->active_md_) {
            if (active_md == active_md_type_t::LNEXP) {
                p_uop->single_exq_issue = true;
                return true;  // → LNSHQ → LNQ → EXU2
            }
        }
    }
    return false;  // → SHQ → EXQ0/EXQ1
}
```

**A6 config**: `slide_enter_lnq = true`, `lnexp_enter_lnq = true`

**Effect**: Any instruction whose `active_md` includes SLIDE or LNEXP is diverted to LNQ (EXU2), bypassing EXQ0/EXQ1 entirely.

### 3.4 Stage 3: EXQ0 vs EXQ1 Allocation (`enter_exq0`)

From `pem_rvec_ooo.cc` line 507-557:
```cpp
bool PemRVecOOO::enter_exq0(const p_rvec_uop_t& p_uop) {
    // Step 1: Forced EXQ0 instructions
    if (IsuUtil::is_ex0_instr(p_uop)) {
        p_uop->single_exq_issue = true;
        return true;  // SEND, FORK, Wreg instructions → EXQ0
    }

    // Step 2: Lookup FU type
    func_unit_type_t instr_fu_type;
    IsuUtil::get_instr_fu_type(p_uop, instr_fu_type);
    if (instr_fu_type == func_unit_type_t::UNDEF) return true;

    // Step 3: Check exq_fu_type_issue allocation
    auto alloc_option = exq_fu_type_issue[static_cast<uint32_t>(instr_fu_type)];
    if (alloc_option == 0) {
        p_uop->single_exq_issue = true;
        return true;   // → EXQ0 only
    }
    if (alloc_option == 1) {
        p_uop->single_exq_issue = true;
        return false;  // → EXQ1 only
    }

    // Step 4: alloc_option == 2 → alternate (round-robin per FU type)
    // Special: mul_addconv_fu_group (A6: false — MUL and ADD_CONV separate)
    // Special: vcgxxv2_enter_exq0 (A6: false — VCGADD/MAX/MINv2 use normal routing)

    // Round-robin toggle per FU type
    bool ret = fu_sel_bit.at(static_cast<uint32_t>(instr_fu_type));
    fu_sel_bit.at(static_cast<uint32_t>(instr_fu_type)) =
        !fu_sel_bit.at(static_cast<uint32_t>(instr_fu_type));
    return ret;  // Alternates between EXQ0 and EXQ1 for this FU type
}
```

### 3.5 The `exq_fu_type_issue` Configuration

**A6 config** `[RVEC.EXQ]`:
```toml
exq_fu_type_issue = [2, 2, 2, 2, 2, 0, 0]
# Index:             0  1  2  3  4  5  6
# FU type:        ADD  M  M  L  L  S  S
#                 CONV UL OV UT NEX ID FU
#                 V              P   E
#                 V              L
#                 _              I
#                 C              D
#                 O              E
#                 N              _
#                 V              L
#                 _              N
#                 _              E
#                 _              X
#                 _              P
#
# 0: go into EXQ0 only (single issue)
# 1: go into EXQ1 only (single issue)
# 2: go into EXQ0 OR EXQ1 (alternating/round-robin per FU type)
```

### 3.6 Final Instruction→EXU Routing Summary

| FU Type | exq_fu_type_issue | enter_lnq? | Final EXU |
|---------|-------------------|------------|-----------|
| ADD_CONV | 2 (alternate) | No | EXU0 or EXU1 (round-robin) |
| MUL | 2 (alternate) | No | EXU0 or EXU1 (round-robin) |
| MOV | 2 (alternate) | No | EXU0 or EXU1 (round-robin) |
| LUT | 2 (alternate) | No | EXU0 or EXU1 (but LUT unused in A6) |
| LNEXP | 2 (alternate) | **Yes** (`lnexp_enter_lnq=true`) | **EXU2 (LNQ)** |
| SLIDE | 0 (EXQ0 only) | **Yes** (`slide_enter_lnq=true`) | **EXU2 (LNQ)** |
| SFU | 0 (EXQ0 only) | No | EXU0 |

**Net result**:
- **EXU0**: ADD_CONV, MUL, MOV (alternating), SFU (forced here)
- **EXU1**: ADD_CONV, MUL, MOV (alternating)
- **EXU2 (LNQ)**: SLIDE, LNEXP (all slide/reduce/interleave/pack + all div/sqrt/ln/exp)

### 3.7 Special Override Flags

| Flag | A6 Value | Effect |
|------|----------|--------|
| `vrsqrt_enter_exq0` | true | VRSQRT forced to EXQ0 (not in VALU table, exec via simd_pv) |
| `reduce_v2_enter_exq0` | false | VCPADDv2/VCGADDv2/VCGMAXv2/VCGMINv2 use normal ADD_CONV routing |
| `vcgxxv2_enter_exq0` | false | VCGADDv2/VCGMAXv2/VCGMINv2 use normal routing (no EXQ0 forcing) |
| `mul_addconv_fu_group` | false | MUL and ADD_CONV are separate FU groups (not merged for allocation) |
| `exq_fu_alloc_reset_per_vf` | true | Reset fu_alloc_flag after each RV send (per-VF allocation reset) |

**Important**: The v2 reduce instructions (VCPADDv2, VCGADDv2, VCGMAXv2, VCGMINv2) are classified as **ADD_CONV FU** (not SLIDE), so they go to EXQ0/EXQ1 (EXU0/EXU1), NOT to LNQ. This is a key difference from A5 where the non-v2 variants (VCPADD, VCGADD) were in the SLIDE/VEC pipeline.

---

## 4. Pipeline Stages

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                        VECTOR FUNCTION (VF)                                         │
│  VF entry overhead: ~25-45 cycles (parameter buffer copy + VF start)                │
│  VF exit overhead:  ~25-45 cycles                                                   │
├──────────┬───────────┬──────────┬────────────┬──────────────────────────────────────┤
│   IFU    │    IDU    │   OOO   │    ISU     │  EXU0 / EXU1 / EXU2 / LSU / GSU     │
│ Fetch &  │ Dispatch  │ Register│  Issue to  │  Execute & Writeback                  │
│ Decode   │ to queues │ Rename  │  units     │  + SFU (separate, light in A6)       │
└──────────┴───────────┴──────────┴────────────┴──────────────────────────────────────┘
```

### 4.1 IFU (Instruction Fetch Unit)

| Parameter | A5 | A6 | Notes |
|-----------|-----|-----|-------|
| `instr_buffer_size` | 32 | 32 | Same |
| `max_instr_to_idu` | 6 | 6 | Same |
| `max_loop_layer` | 4 | 4 | Same |
| `vec_ic_size` | 16 KB | **8 KB** | **Reduced** (fewer ways) |
| `vec_ic_way_num` | 4 | **2** | **Reduced** |
| `tde_sreg_latency` | 11 | **10** | **1 cycle faster** |
| `vf_queue_depth` | 32 | 32 | Same |
| `vf_early_fetch` | true | true | Same |
| `max_issue_cnt` | — | 6 | New explicit param |

### 4.2 IDU (Instruction Dispatch Unit)

The IDU routes instructions to queues based on their pipe type:

| Pipe Type | Default Queue | Notes |
|-----------|--------------|-------|
| `RVECEX` | SHQ (or LNSHQ for slide/lnexp) | EX instructions |
| `RVECLD` | LDQ/LSFIFO/GAQ | Load instructions (ga_issue_option controls) |
| `RVECST` | SHQ/LSFIFO/STQ | Store instructions (st_sc_issue_option controls) |
| `RVECSU` | ASU | Scalar unit instructions |
| `RVECLP` | — | Loop control (handled by IFU) |

**A6 config**:
- `ex_issue_option = 0` → all EX instructions go to SHQ first
- `ga_issue_option = 2` → gather address → GAQ
- `st_sc_issue_option = 4` → store/scatter → SHQ + LSQ

### 4.3 OOO (Out-of-Order Engine)

The OOO engine performs register renaming and EXQ routing:

**Responsibilities**:
- Register renaming (RAT — Register Alias Table)
- Physical register allocation (`check_phyreg_avail`)
- EXQ routing (`enter_exq0` — see §3.4)
- `fu_sel_bit` per-FU round-robin toggle for EXQ0/EXQ1 allocation

**Key**: The OOO uses `exq_fu_type_issue` config array to determine which EXQ each instruction enters. The round-robin is **per-FU-type**, meaning ADD_CONV instructions alternate independently from MUL instructions.

### 4.4 ISU (Issue Unit)

The ISU manages the queues and scoreboards:

| Queue | Depth | Feeds | Notes |
|-------|-------|-------|-------|
| SHQ | — | EXQ0/EXQ1 (via OOO routing) | Shared hold queue for EX instructions |
| SHQ0 | — | EXQ0 | SHQ split 0 (for ex_issue_option=2) |
| SHQ1 | — | EXQ1 | SHQ split 1 (for ex_issue_option=2) |
| LNSHQ | — | LNQ | LNQ hold queue for slide/lnexp |
| EXQ0 | 16 | EXU0 | EXU0 issue queue |
| EXQ1 | 16 | EXU1 | EXU1 issue queue |
| LNQ | 13 | EXU2 | EXU2 (=LNQ) issue queue |
| LDQ | — | LSU (LDU) | Load queue |
| STQ | — | LSU (STU) | Store queue |
| GAQ | — | GSU (GA) | Gather address queue |
| LSFIFO | — | LSU | Load-store FIFO |
| ASU | 1 | Scalar unit | `idu_to_asu_ostd = 1` |

**Scoreboards**: Physical register (preg) and vector register (vreg) scoreboards track dependencies. The ISU checks `has_conflict_thrput` and `has_conflict_resc` before issuing.

### 4.5 EXU (Execution Units) — 3 Pipelines

Each EXU pipeline is modeled by `PemRvecExuElements`:

**Conflict detection** (`pem_rvec_exu_elements.cc`):
- `has_throughput_conflict()`: same FU type, issue gap < throughput → conflict
- `has_valu_conflict()`: uses per-instruction conflict table (`cflt_tb_`), checks issue gap against latency difference
- `has_dual_conflict()`: ADD_CONV active_md conflict — **returns false in A6** (disabled)
- `has_conflict()`: combines all three checks

**Config flags**:
- `isu_valu_cflt_throughput_chk` — enable throughput conflict check
- `isu_valu_cflt_resource_chk` — enable resource conflict check
- `valu_cflt_chk_with_wb_stg` — check conflict with writeback stage

**Retire**: `retire()` decrements `n_onflight_instrs`, updates scoreboards, checks exceptions.

### 4.6 SFU (Special Function Unit)

The SFU in A6 is a **separate, light implementation**:
- From `pem_rvec_sfu.h`: `idle()` returns true (placeholder/light)
- Handles: DHISTv2, CHISTv2 (histogram instructions)
- Latency = 12, throughput = 4 (1 instruction every 4 cycles)
- Does NOT compete with EXU0/EXU1/EXU2 for issue bandwidth

### 4.7 LSU (Load/Store Unit) and GSU (Gather/Scatter Unit)

- **LSU**: LDU (Load Unit) + STU (Store Unit) — handles VLD/VST/VLDA/VSTA etc.
- **GSU**: GSU_GA (Gather Address) + GSU_SC (Scatter) — handles VGATHER/VSCATTER
- Both are separate from the 3 EXUs

---

## 5. Instruction Latency & Throughput (Authoritative)

### 5.1 Data Source

The authoritative latency/throughput data comes from the **CA model generated VALU table**:
- File: `generated/pem_rvec_valu_tb_v310_simd_david121_release.cc`
- 482 instruction entries (covering all dtype variants)
- Record format: `{active_md, optional_active_md, latency, throughput, cflt_tb, dual_cflt_tb}`

### 5.2 ADD_CONV FU — Latency/Throughput

| Instruction | dtypes | Lat | Thpt | Notes |
|-------------|--------|-----|------|-------|
| VADD/VSUB | int (u8-s32) | 3 | 1 | A5: 4/2 (faster latency, but no dual-issue) |
| VADD/VSUB | fp16/f32/bf16 | 4 | 1 | Same as A5 |
| VMAX/VMIN | all | 3 | 1 | Same as A5 |
| VABSDIF | f16/f32 | 4 | 1 | Same as A5 |
| VCMP/VCMPS | all | 3 | 1 | Same as A5 |
| VADDS/VMINS | int | 3 | 1 | A5: 4/2 |
| VADDS/VMINS | fp | 4 | 1 | Same as A5 |
| VADDC/VSUBC/VADDCS/VSUBCS | — | 3 | 1 | A5: 4/2 |
| VABS_INT/VNEG_INT | s8/s16/s32 | 3 | 1 | A5: 4/2 |
| VCVT_F2I | various | 5 | 2 | Same as A5 |
| VCVT_F2F | f32→f16/bf16 | 4 | 1 | Same as A5 |
| VCVT_F2F | hif8/e4m3/e5m2 | 5 | 2 | Same as A5 |
| VCVT_F2F2 | e1m2/e2m1 | 5 | 2 | Extended in A6 (e8m0/e6m2) |
| VCVT_I2F | various | 5 | 2 | Same as A5 |
| VCVT_I2I | various | 4 | 2 | Same as A5 |
| VTRC | f16/f32/bf16 | 5 | 2 | Same as A5 |
| VCI | int | 3 | 1 | A5: 4/2 |
| VCI | fp | 4 | 1 | Same as A5 |
| **VCPADDv2** | f16/f32 | **4** | **1** | **NEW** (A5 VCPADD: 9/1 in VEC/SLIDE) |
| **VCGADDv2** | int | **5** | **1** | **NEW** (A5 VCGADD: 10/1 in VEC/SLIDE) |
| **VCGADDv2** | f16 | **10** | **1** | **NEW** (A5 VCGADD f16: 15/1) |
| **VCGADDv2** | f32 | **8** | **1** | **NEW** (A5 VCGADD f32: 13/1) |
| **VCGMAXv2** | int | **5-6** | **1** | **NEW** (A5 VCGMAX: 10/1 in VEC) |
| **VCGMINv2** | int | **5-6** | **1** | **NEW** (A5 VCGMIN: 10/1 in VEC) |

### 5.3 MUL FU — Latency/Throughput

| Instruction | dtypes | Lat | Thpt | Notes |
|-------------|--------|-----|------|-------|
| VMUL | int | 5 | 2 | Same as A5 |
| VMUL | fp16/f32/bf16 | 5 | 1 | Same as A5 |
| VMULL | u32/s32 | 5 | 2 | Same as A5 |
| VMULA | int | 6 | 2 | Same as A5 |
| VMULA | fp | 6 | 1 | Same as A5 |
| **VFMA** | f16/f32/bf16 | **6** | **1** | **NEW in A6** |
| **VFMS** | f16/f32/bf16 | **6** | **1** | **NEW in A6** |
| **VFNMA** | f16/f32/bf16 | **6** | **1** | **NEW in A6** |
| **VFNMS** | f16/f32/bf16 | **6** | **1** | **NEW in A6** |
| VMADD | fp | 6 | 1 | Same as A5 |
| **VMSUB** | fp | **6** | **1** | **NEW in A6** |
| **VNMADD** | fp | **6** | **1** | **NEW in A6** |
| **VNMSUB** | fp | **6** | **1** | **NEW in A6** |
| **VAXPY** | f16/f32 | **6** | **1** | Confirmed (A5 had it too) |
| VLRELU | f16/f32 | 5 | 1 | Same as A5 |
| VPRELU | f16/f32 | 5 | 1 | Same as A5 |
| VMULS | int | 5 | 2 | Same as A5 |
| VMULS | fp | 5 | 1 | Same as A5 |
| VMULSCVT | f32→f16 | 5 | 1 | Same as A5 |

### 5.4 MOV FU — Latency/Throughput

| Instruction | dtypes | Lat | Thpt | Notes |
|-------------|--------|-----|------|-------|
| VAND/VOR/VXOR/VNOT | b8/b16/b32 | 3 | 1 | Same as A5 |
| PAND/POR/PXOR | b8 | 4 | 2 | Same as A5 |
| PNOT | b8 | 3 | 1 | Same as A5 |
| VMOV | b8 | 3 | 1 | Same as A5 |
| VSEL | b8/b16/b32 | 3 | 1 | Same as A5 |
| VDUPI/VDUPS | b8/b16/b32 | 3 | 1 | Same as A5 |
| VBR | b8/b16/b32 | 3 | 1 | Same as A5 |
| PSEL | b8 | 4 | 2 | Same as A5 |
| PSET/PLT/PLTM | b8/b16/b32 | 3 | 1 | Same as A5 |
| MOVP | b16/b32 | 3 | 1 | VEC label (same in both) |
| VABS_FP/VNEG_FP | f16/f32 | **3** | **1** | **A5: 2/1 in LUT FU → A6: 3/1 in MOV FU** |
| VRELU | s32/f16/f32 | **3** | **1** | **A5: 2/1 in LUT FU → A6: 3/1 in MOV FU** |
| **VSHL/VSHR** | int | **3** | **1** | **A5: 3/1 in MUL FU → A6: 3/1 in MOV FU** |
| **VSHLS/VSHRS** | int | **3** | **1** | **A5: 3/1 in MUL FU → A6: 3/1 in MOV FU** |
| **VSHLI/VSHRI** | int | **3** | **1** | **A5: 3/1 in MUL FU → A6: 3/1 in MOV FU** |

### 5.5 LNEXP FU — Latency/Throughput (→ LNQ/EXU2)

| Instruction | dtype | Lat | Thpt | A5 Lat/Thpt | Change |
|-------------|-------|-----|------|-------------|--------|
| VDIV | f16 | **15** | **4** | 19/8 | ↓4 latency, ↓ throughput |
| VDIV | f32 | **12** | **2** | 14/4 | ↓2 latency, ↓ throughput |
| VSQRT | f16 | **15** | **4** | 19/8 | ↓4 latency, ↓ throughput |
| VSQRT | f32 | **12** | **2** | 14/4 | ↓2 latency, ↓ throughput |
| VLN | f16 | **16** | **4** | 20/8 | ↓4 latency, ↓ throughput |
| VLN | f32 | **13** | **2** | 15/4 | ↓2 latency, ↓ throughput |
| VEXP | f16 | **12** | **2** | 18/8 | ↓6 latency, ↓ throughput |
| VEXP | f32 | **11** | **2** | 13/4 | ↓2 latency, ↓ throughput |
| VEXPDIF | f16 (FMIX) | **14** | **2** | 16/4 | ↓2 latency, ↓ throughput |
| VEXPDIF | f32 | **13** | **2** | 15/4 | ↓2 latency, ↓ throughput |

**Note**: A6 LNEXP instructions are generally **faster** (lower latency) but have **lower throughput** (fewer instructions per cycle) compared to A5.

### 5.6 SLIDE FU — Latency/Throughput (→ LNQ/EXU2)

| Instruction | dtypes | Lat | Thpt | A5 equivalent | Notes |
|-------------|--------|-----|------|---------------|-------|
| **VCADDv2** | u32/s32 | **10** | **1** | VCADD: 13/1 (VEC) | ↓3 latency |
| **VCADDv2** | f16 | **13** | **1** | VCADD: 21/1 (VEC) | ↓8 latency |
| **VCADDv2** | f32 | **13** | **1** | VCADD: 19/1 (VEC) | ↓6 latency |
| **VCMAXv2** | u16/s16/f16 | **10** | **1** | VCMAX: 14/1 (VEC) | ↓4 latency |
| **VCMAXv2** | u32/s32/f32 | **10** | **1** | VCMAX: 13/1 (VEC) | ↓3 latency |
| **VCMINv2** | u16/s16/f16 | **10** | **1** | VCMIN: 14/1 (VEC) | ↓4 latency |
| **VCMINv2** | u32/s32/f32 | **10** | **1** | VCMIN: 13/1 (VEC) | ↓3 latency |
| **VINTLVv2** | b8/b16/b32 | **8** | **1** | VINTLV: 8/1 (VEC) | Same latency |
| **VDINTLVv2** | b8/b16/b32 | **8** | **1** | VDINTLV: 8/1 (VEC) | Same latency |
| **PINTLVv2** | b8/b16/b32 | **8** | **1** | PINTLV: 8/1 (VEC) | Same latency |
| **PDINTLVv2** | b8/b16/b32 | **8** | **1** | PDINTLV: 8/1 (VEC) | Same latency |
| VSELR | b8/b16/b32 | 13 | 4 | 13/4 (VEC) | Same, queue renamed VEC→LNQ |
| **VSELRv2** | b8/b16 | **10** | **1** | NEW | New v2 variant |
| VDUP/VDUPM | b8/b16/b32 | 8 | 1 | 8/1 (VEC) | Same, queue renamed |
| VSQZ | b8/b16/b32 | 15 | 4 | 15/5 (VEC) | Same latency, thpt 4 (A5: 5) |
| VUSQZ | b8/b16/b32 | 12 | 4 | 12/4 (VEC) | Same |
| MOVVP | b16/b32 | 13 | 4 | 13/4 (VEC) | Same, queue renamed |
| VPACK | b16/b32/b64 | 8 | 1 | 8/1 (VEC) | Same, queue renamed |
| **VPACKv2** | b16/b32/b64 | **8** | **1** | NEW | New v2 variant |
| VZUNPACK | b8/b16 | 8 | 1 | 8/1 (VEC) | Same |
| VSUNPACK | s8/s16 | 8 | 1 | 8/1 (VEC) | Same |
| PPACK/PUNPACK | b8 | 8 | 1 | 8/1 (VEC) | Same |

### 5.7 SFU FU — Latency/Throughput

| Instruction | Lat | Thpt | Notes |
|-------------|-----|------|-------|
| DHISTv2 | 12 | 4 | Same as A5 (VEC label in both) |
| CHISTv2 | 12 | 4 | Same as A5 (VEC label in both) |

---

## 6. EXU Pipeline Resource Paths

From the `ref_pipe_82_fpga` sheet, each Resource Type maps to a sequence of Resource Units (pipeline stages):

### 6.1 ADD_CONV Pipelines

| Resource Type | Pipeline Path |
|---------------|--------------|
| `ADD_CONV_INT_0_FULL` | ADD_CONV_RD → ADD_CONV_GRP_IMUX(BPS) → ADD_CONV_OUT → ADD_CONV_WB |
| `ADD_CONV_VADD_FP` | ADD_CONV_RD → ADD_CONV_GRP_IMUX → ADD_CONV_VADD_FP1 → ADD_CONV_OUT → ADD_CONV_WB |
| `ADD_CONV_VADD_FP_HALF` | ADD_CONV_RD → ADD_CONV_GRP_IMUX → ADD_CONV_VADD_FP_HALF1 → ADD_CONV_OUT → ADD_CONV_WB |
| `ADD_CONV_VCPADD` | ADD_CONV_RD → ADD_CONV_GRP_IMUX → ADD_CONV_VCPADD_1 → ADD_CONV_OUT → ADD_CONV_WB |
| `ADD_CONV_VCGADD_F16` | ADD_CONV_RD → ADD_CONV_GRP_IMUX → ADD_CONV_VCGADD_F16_1 → ADD_CONV_OUT → ADD_CONV_WB |
| `ADD_CONV_VCGCMP_F16` | ADD_CONV_RD → ADD_CONV_GRP_IMUX → ADD_CONV_VCGCMP_F16 → ADD_CONV_OUT → ADD_CONV_WB |

### 6.2 MUL Pipelines

| Resource Type | Pipeline Path |
|---------------|--------------|
| `MUL_MUL_INT` | MUL_RD → MUL_GRP_IMUX → MUL_OUT → MUL_WB |
| `MUL_MUL_FP` | MUL_RD → MUL_GRP_IMUX → MUL_OUT → MUL_WB |
| `MUL_MULA_INT` | MUL_RD → MUL_GRP_IMUX → MUL_MULA_INT → MUL_OUT → MUL_WB |
| `MUL_MULA_FP` | MUL_RD → MUL_GRP_IMUX → MUL_MULA_FP → MUL_OUT → MUL_WB |

### 6.3 LNEXP Pipelines (→ LNQ/EXU2)

| Resource Type | Pipeline Path |
|---------------|--------------|
| `LNEXP_VDIV_F16_new` | LNEXP_RD → IDIV → LNEXP_GRP_OMUX → LNEXP_WB |
| `LNEXP_VDIV_F32_new` | LNEXP_RD → IDIV → LNEXP_GRP_OMUX → LNEXP_WB |
| `LNEXP_VLN_F16_new` | LNEXP_RD → ILN → LNEXP_GRP_OMUX → LNEXP_WB |
| `LNEXP_VEXP_F16_X4_HP` | LNEXP_RD → LNEXP_HP_MUL0/1/2_PRE0/1 → LNEXP_HP_POST → LNEXP_WB |
| `LNEXP_VEXP_F32_new` | LNEXP_RD → IEXP → LNEXP_GRP_OMUX → LNEXP_WB |

**A6 new resource units**: `LNEXP_HP_MUL0/1/2_PRE0/1`, `LNEXP_HP_POST`, `LNEXP_F16_SUB` — these support the new high-precision (HP) exp/sqrt paths.

### 6.4 SLIDE Pipelines (→ LNQ/EXU2)

| Resource Type | Pipeline Path |
|---------------|--------------|
| `SLIDE_COMMON` | SLIDE_RD → SLIDE_GRP_IMUX → SLIDE_IMUX → SLIDE_OMUX → SLIDE_WB |
| `SLIDE_VSELR` | SLIDE_RD → SLIDE_GRP_IMUX → SLIDE_SFU_IMUX → SLIDE_IMUX → SLIDE_XBAR_MAIN → SLIDE_SQZ_XBAR_OUT×4 → SLIDE_OMUX → SLIDE_SFU_OUT → SLIDE_WB |
| `SLIDE_VSELRv2` | (similar to VSELR but with v2 path) |
| `SLIDE_REDUX_INT1632` | SLIDE_RD → SLIDE_GRP_IMUX → SLIDE_REDUX → SLIDE_OMUX → SLIDE_WB |
| `SLIDE_REDUX_F16` | SLIDE_RD → SLIDE_GRP_IMUX → SLIDE_REDUX_F16 → SLIDE_OMUX → SLIDE_WB |
| `SLIDE_VSQZ` | SLIDE_RD → SLIDE_GRP_IMUX → SLIDE_SQZ → SLIDE_OMUX → SLIDE_WB |

**A6 new resource units**: `SLIDE_A_BUF`, `SLIDE_IMUX_GRP1` — additional buffering for the redesigned SLIDE pipeline.

### 6.5 SFU Pipeline

| Resource Type | Pipeline Path |
|---------------|--------------|
| `SFU_HIST` | SFU_RD → SFU_HIST → SFU_WB |

---

## 7. New A6 Instructions (vs A5)

### 7.1 v2 Family (Routed Through LNQ/EXU2)

These replace the non-v2 A5 variants (which are dropped in A6):

| Instruction | A5 Equivalent | A6 FU | A6 Lat/Thpt | A5 Lat/Thpt |
|-------------|---------------|-------|-------------|-------------|
| VINTLVv2 | VINTLV (dropped) | SLIDE→LNQ | 8/1 | 8/1 |
| VDINTLVv2 | VDINTLV (dropped) | SLIDE→LNQ | 8/1 | 8/1 |
| PINTLVv2 | PINTLV (dropped) | SLIDE→LNQ | 8/1 | 8/1 |
| PDINTLVv2 | PDINTLV (dropped) | SLIDE→LNQ | 8/1 | 8/1 |
| VCADDv2 | VCADD (dropped) | SLIDE→LNQ | 10-13/1 | 13-21/1 |
| VCMAXv2 | VCMAX (dropped) | SLIDE→LNQ | 10/1 | 13-14/1 |
| VCMINv2 | VCMIN (dropped) | SLIDE→LNQ | 10/1 | 13-14/1 |
| VSELRv2 | (new) | SLIDE→LNQ | 10/1 | — |
| VPACKv2 | (variant of VPACK) | SLIDE→LNQ | 8/1 | 8/1 |

### 7.2 v2 Reduce Family (Routed Through EXQ — ADD_CONV FU)

These moved from SLIDE/VEC in A5 to ADD_CONV/EXQ in A6:

| Instruction | A5 Equivalent | A6 FU | A6 Lat/Thpt | A5 Lat/Thpt |
|-------------|---------------|-------|-------------|-------------|
| VCPADDv2 | VCPADD (dropped) | ADD_CONV→EXQ | 4/1 | 9/1 (VEC) |
| VCGADDv2 | VCGADD (dropped) | ADD_CONV→EXQ | 5-10/1 | 10-15/1 (VEC) |
| VCGMAXv2 | VCGMAX (dropped) | ADD_CONV→EXQ | 5-6/1 | 10/1 (VEC) |
| VCGMINv2 | VCGMIN (dropped) | ADD_CONV→EXQ | 5-6/1 | 10/1 (VEC) |

**This is a major architectural change**: Reduce operations moved from the slow VEC/SLIDE pipeline (A5) to the faster ADD_CONV/EXQ pipeline (A6), with significantly reduced latencies.

### 7.3 Semantic Differences & Compiler Lowering (A5→A6) — CRITICAL

The v2 instructions in §7.1 and §7.2 are NOT independent replacements — they are **two stages of the same operation**, and the compiler **lowers A5 monolithic instructions to combinations of them**. Understanding this is key to A6 performance.

**A5 = monolithic** (one instruction does full reduce + pack). **A6 = two-stage**:
- **Stage 1 — group reduce** (per-32B-block, result kept IN-PLACE, wider): VCGADDv2/VCGMAXv2/VCGMINv2/VCPADDv2 → **ADD_CONV/EXQ** (§7.2, fast pipeline)
- **Stage 2 — cascade or pack**: VCADDv2/VCMAXv2/VCMINv2 (cascade → 1 result) or VPACKv2 (pack → LSBs) → **SLIDE/LNQ** (§7.1)

When you call an A5-named intrinsic on A6 (`__NPU_ARCH__==9201`), the compiler automatically emits both stages:

| A5 intrinsic | A6 lowering | Stage 1 (EXQ) | Stage 2 (LNQ) |
|---|---|---|---|
| `vcadd(dst,src,pg)` | vcgaddv2 + vcaddv2 | VCGADDv2 (ADD_CONV, lat 5-10) | VCADDv2 (SLIDE, lat 10-13) |
| `vcgadd(dst,src,mask)` | vcgaddv2 + vpackv2 | VCGADDv2 (ADD_CONV, lat 5-10) | VPACKv2 (SLIDE, lat 8) |
| `vcmax(dst,src,mask)` | vcgmaxv2 + vcmaxv2 | VCGMAXv2 (ADD_CONV, lat 5-6) | VCMAXv2 (SLIDE, lat 10) |
| `vcmin(dst,src,mask)` | vcgminv2 + vcminv2 | VCGMINv2 (ADD_CONV, lat 5-6) | VCMINv2 (SLIDE, lat 10) |
| `vcgmax(dst,src,mask)` | vcgmaxv2 + vpackv2 | VCGMAXv2 (ADD_CONV, lat 5-6) | VPACKv2 (SLIDE, lat 8) |
| `vcgmin(dst,src,mask)` | vcgminv2 + vpackv2 | VCGMINv2 (ADD_CONV, lat 5-6) | VPACKv2 (SLIDE, lat 8) |
| `vcpadd(dst,src,pg)` | vcpaddv2 + vpack_u642u32 | VCPADDv2 (ADD_CONV, lat 4) | VPACK (SLIDE, lat 8) |
| `vintlv(d0,d1,s0,s1)` | 2× vintlvv2 | — (both SLIDE/LNQ) | 2× VINTLVv2 (SLIDE, lat 8) |
| `vdintlv(d0,d1,s0,s1)` | 2× vdintlvv2 | — (both SLIDE/LNQ) | 2× VDINTLVv2 (SLIDE, lat 8) |

**Source**: `__clang_cce_vector_intrinsics.h` v920 macros (lines 718-753, 10521-10674). Guard `#if (__NPU_ARCH__ == 9201) || (__NPU_ARCH__ == 9202)`.

**Why pipelining gets better on A6**:
1. **Cross-unit overlap**: Stage 1 (group reduce) runs on ADD_CONV/EXQ0/EXQ1; Stage 2 (cascade/pack) runs on SLIDE/LNQ/EXU2. They are on **different units** and can overlap in the OOO engine. The group-reduce doesn't block LNQ; the cascade/pack doesn't block EXQ.
2. **Deferred pack pattern**: call v2 instructions directly. Use `vcgmaxv2` (ADD_CONV) **inside the loop** — keep the wider per-block result, feed it back across iterations. Do ONE `vpackv2` (SLIDE/LNQ) **outside the loop** at the end. If element-wise `vmax` is needed inside the loop on the packed result, do that too. A6 gives you the flexibility to choose **when** to pack.
3. **Fast group-reduce**: the group-reduce stage (VCGADDv2/VCGMAXv2) is on ADD_CONV (lat 5-6) — much faster than A5's monolithic SLIDE/VEC (lat 9-15). Only the cascade/pack step pays the SLIDE/LNQ latency.

**Caveat**: the advantage holds when neither EXQ nor LNQ is already saturated. If EXU2/LNQ is bottlenecked (heavy SLIDE+LNEXP), adding more v2 cascade/pack there won't help.

**Instruction count for cycle estimation**: calling an A5-named reduce on A6 emits **2 instructions** on **different units**:
- `vcadd()` → 1 VCGADDv2 (EXQ/ADD_CONV) + 1 VCADDv2 (LNQ/SLIDE)
- `vcgmax()` → 1 VCGMAXv2 (EXQ/ADD_CONV) + 1 VPACKv2 (LNQ/SLIDE)
- `vintlv(d0,d1,...)` → 2 VINTLVv2 (LNQ/SLIDE) — A5 was 1 instruction

### 7.4 v2 Instruction Semantics (from A6 ISA PDF)

| Instruction | A6 semantic | Key difference from A5 |
|---|---|---|
| **VCGADDv2** | Add active elements of EACH 32B block; result to lowest element of EACH block (IN-PLACE, wider u16→u32). | A5 VCGADD packed to LSBs; A6 keeps in-place per block. |
| **VCGMAXv2** | Max in EACH block; max + LOCAL index to lowest 2 elements of EACH block (IN-PLACE). Sets isNAN flag. | A5 VCGMAX packed to LSBs; A6 keeps in-place + isNAN. |
| **VCADDv2** | Add LOWEST elements of ALL 32B blocks → 1 result at Vd[0]. CASCADE step. | A5 VCADD did full-lane add in 1 step. |
| **VCMAXv2** | Max of LOWEST elements of ALL blocks + GLOBAL index. CASCADE step. | A5 VCMAX did full-lane max+index in 1 step. |
| **VCPADDv2** | Add every 2 adjacent elements → result to EVEN 32-bit positions (wider, not lower-half). | A5 VCPADD packed to lower half. |
| **VPACKv2** | Pack lowest element of EVERY 32B block to LSBs of Vd. | Packs v2 group-reduce results down. |
| **VINTLVv2** | Interleave 2 sources, place LOWER or UPPER half into Vd (#part). SINGLE output. | A5 VINTLV produced 2 outputs (Vd, Vd+1). |
| **VDINTLVv2** | De-interleave, LOWER or UPPER half into Vd. SINGLE output. | A5 VDINTLV produced 2 outputs. |
| **VFMA** | `Vd = Vn * Vm + Vd` fused multiply-add, f16/f32/bf16, with #pmode. NEW. | Did not exist in A5. |

### 7.3 FMA Family (NEW — EXQ/MUL FU)

| Instruction | Lat/Thpt | Notes |
|-------------|----------|-------|
| VFMA | 6/1 | Fused Multiply-Add: d = a*b + c |
| VFMS | 6/1 | Fused Multiply-Sub: d = a*b - c |
| VFNMA | 6/1 | Fused Negative Multiply-Add: d = -(a*b) + c |
| VFNMS | 6/1 | Fused Negative Multiply-Sub: d = -(a*b) - c |
| VMSUB | 6/1 | Multiply-Sub: d = c - a*b |
| VNMADD | 6/1 | Negative Multiply-Add: d = -(a*b + c) |
| VNMSUB | 6/1 | Negative Multiply-Sub: d = -(a*b - c) |

All go to MUL FU → EXQ0/EXQ1 (alternating). Latency 6, throughput 1 (same as VMULA/VMADD).

### 7.4 Other New Instructions

| Instruction | FU | Notes |
|-------------|-----|-------|
| VAXPY | MUL | A*X+Y (confirmed in A6, was in A5 too) |
| VRSQRT | (forced EXQ0) | Reciprocal sqrt — NOT in VALU table, exec via simd_pv |
| VSTUR/VSTAR | LSU | Store unaligned/aligned register |
| VGATHERB | GSU | Gather with byte index |
| VAG | ASU | Vector address generate |
| VXOR3 | MOV | 3-input XOR (A6 new, Support=NO — not available) |
| VCVTFF2 extended | ADD_CONV | e8m0, e6m2, rcpe6m2 types added |

---

## 8. Dropped A5 Instructions (NOT_SUPPORT_INSTR_TAB)

### 8.1 W* (Wide-48) Instructions — ALL Dropped

All W* instructions have Support=NO in BOTH A5 and A6 (never available):

WADD, WADDA, WSUB, WSUBA, WADDSUB, WCVT48, WPACKT, WPACKT_RS, WPACK, WPACK_RS, WPACKA, WPACKA_RS, WPACKST, WPACKST_RS, WPACKS, WPACKS_RS, WPACKSA, WPACKSA_RS, WPACKIT, WPACKIT_RS, WPACKI, WPACKI_RS, WPACKIA, WPACKIA_RS, WMOVT, WMOV, WDUPS, WMUL, WMULA, WMULS, WMULAS

### 8.2 Non-v2 Interleave/Slide — Dropped (Replaced by v2)

| Dropped A5 Instruction | A6 Replacement |
|------------------------|----------------|
| VINTLV | VINTLVv2 |
| VDINTLV | VDINTLVv2 |
| PINTLV | PINTLVv2 |
| PDINTLV | PDINTLVv2 |
| VSLIDE | (no replacement — not available) |
| PSLIDE | (no replacement — not available) |
| VCADD (non-v2) | VCADDv2 |
| VCPADD (non-v2) | VCPADDv2 |
| VCGADD/VCGMAX/VCGMIN (non-v2) | VCGADDv2/VCGMAXv2/VCGMINv2 |
| VCMAX/VCMIN (non-v2) | VCMAXv2/VCMINv2 |

### 8.3 NOT_SUPPORT_INSTR_TAB Note

The `NOT_SUPPORT_INSTR_TAB` in `pem_rvec_exu.h` lists instructions not supported in the EXU0/EXU1 pipelines. However, some of these (VSELR, VDUPM, VSUNPACK) ARE available in LNQ (EXU2) — they appear as `LNQ` in the VALU table. The NOT_SUPPORT_INSTR_TAB applies only to EXQ0/EXQ1, not to LNQ.

---

## 9. ISA Differences Summary

### 9.1 Support Label Reorganization

| A5 Label | A6 Label | Meaning |
|----------|----------|---------|
| VALU | EXQ | Goes through EXQ0/EXQ1 (EXU0/EXU1) |
| VEC (slide/reduce/interleave) | **LNQ** | Goes through LNQ (EXU2) — **NEW QUEUE** |
| VEC (SFU/MOVP) | VEC | Special unit (SFU) / predicate move |
| NO | NO | Not available |

**Key insight**: A5's "VEC" label for slide/reduce/interleave instructions became A6's "LNQ" label. This IS the queue reorganization that created EXU2.

### 9.2 FU Assignment Changes

| Instruction Family | A5 FU | A6 FU | Impact |
|--------------------|-------|-------|--------|
| VSHL/VSHR/VSHLS/VSHRS/VSHLI/VSHRI | MUL | **MOV** | Moved from MUL to MOV FU |
| VABS_FP/VNEG_FP/VRELU/VBCNT/VCLS | LUT | **MOV** | LUT eliminated, moved to MOV |
| VCPADDv2/VCGADDv2/VCGMAXv2/VCGMINv2 | SLIDE (VEC) | **ADD_CONV** | Moved from slow VEC to fast EXQ |
| VCADDv2/VCMAXv2/VCMINv2 | SLIDE (VEC) | SLIDE (LNQ) | Stay in SLIDE, but now EXU2 |
| VINTLVv2/VDINTLVv2/PINTLVv2/PDINTLVv2 | SLIDE (VEC) | SLIDE (LNQ) | Stay in SLIDE, but now EXU2 |

### 9.3 Latency/Throughput Trends

1. **Integer ADD/SUB**: A5 4/2 (dual-issue) → A6 3/1 (faster latency, no dual-issue)
2. **LNEXP (div/sqrt/ln/exp)**: Generally **faster** in A6 (↓2-6 cycles latency) but **lower throughput** (↓2-4×)
3. **Reduce v2 (VCPADDv2/VCGADDv2)**: **Much faster** in A6 (↓5-8 cycles) due to moving from VEC/SLIDE to ADD_CONV
4. **LUT instructions** (VABS_FP/VNEG_FP/VRELU): **Slower** in A6 (2→3 cycles) due to moving from LUT to MOV
5. **FMA family**: New in A6, same latency as VMULA (6 cycles)

---

## 10. PMU Counters

From `pem_rvec_exu.h`, the A6 EXU has these PMU counters:

| Counter | Description |
|---------|-------------|
| `exu_dpm_mul_iss` | MUL FU issue count |
| `exu_dpm_add_conv_iss` | ADD_CONV FU issue count |
| `exu_dpm_lnexp_iss` | LNEXP FU issue count |
| `exu_dpm_slide_iss` | SLIDE FU issue count |

From `pem_rvec_isu.cc`:
| Counter | Description |
|---------|-------------|
| `isu_exq0_instr_vld` | EXQ0 instruction valid |
| `isu_exq1_instr_vld` | EXQ1 instruction valid |
| `isu_exq0_instr_pc` | EXQ0 instruction PC |
| `isu_exq1_instr_pc` | EXQ1 instruction PC |
| `isu_exq0_in_use` | EXQ0 in use |
| `isu_exq1_in_use` | EXQ1 in use |
| `isu_exq2_in_use` | EXQ2 (=LNQ) in use |

---

## 11. Cross-References

- → [A6 Core Architecture](a6-core.md) for AI Core structure, memory hierarchy, intra-block sync
- → [A5 vs A6 Comparison](a5-vs-a6.md) for the full side-by-side diff
- → [A5 Vector Pipeline](a5-vector-pipeline.md) for the predecessor 2-EXU model
- → [ISA Reference](isa-reference.md) for instruction decode
- → [Performance Prediction](../performance/prediction.md) for cycle estimation
