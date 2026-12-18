# A5 AI Core Architecture

System-level architecture reference for the Ascend 910 (codename 1982/David V100) A5.
Covers the full AI Core (1 AIC + 2 AIV), memory hierarchy, data flow paths, and MTE bandwidths.

**Config reference:** `cann/tools/simulator/Ascend910_9599/lib/1982_cloud_config.toml`

**Related documents:**
- [Vector Pipeline Model](a5-vector-pipeline.md) — Pipeline stages, EXU, LSU, GSU, UB, and separate SFU
- [Performance Prediction](../performance/prediction.md) — Roofline model, cycle estimation, bottleneck analysis
- [Validated Results](../performance/validated-results.md) — Profiling data across 14+ kernels

---

## 0. System-Level Understanding: How the Vector Unit Works

### 0.1 What is the Vector Unit?

Each physical AI Core contains **1 AIC (Cube) sub-core** and **2 AIV (Vector) sub-cores**, plus shared memory and transfer engines. The chip has 36 AI Cores total (72 AIV, 36 AIC).

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                            AI Core (1 of 36)                                    │
│                                                                                 │
│  ┌─── AIC (Cube Core) ───────────────────────────────────────────────────────┐  │
│  │  ┌────────┐  ┌────────┐  ┌────────────┐  ┌────────┐                      │  │
│  │  │  L0A   │  │  L0B   │  │   CUBE     │  │  L0C   │  (256 KB)           │  │
│  │  │ 64 KB  │→→│ 64 KB  │→→│ 16×16 MAC  │→→│ 32 banks│→→┌──────┐          │  │
│  │  │ (left) │  │(right) │  │ 26 stages  │  │(accum) │  │ FIXP │→→ OUT    │  │
│  │  └────────┘  └────────┘  └────────────┘  └────────┘  │(pipe)│→→ L1/UB  │  │
│  │       ↑            ↑          fractal=16×16 fp16      └──────┘           │  │
│  │  ┌────────────────────┐                                                   │  │
│  │  │   MTE1 (L1→L0A/B)  │  BW: 256 B/cyc per L0                           │  │
│  │  └────────────────────┘                                                   │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
│                                                                                 │
│  ┌─── AIV (Vector Core 0) ───────────────────────────────────────────────────┐  │
│  │  ┌──────────────────────────────────────────┐  ┌────────────────────────┐ │  │
│  │  │        Vector Unit (rvec/SIMD)           │  │ Scalar Unit (SU/ASU)  │ │  │
│  │  │  ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐       │  │ SMOV,SADD,SADDI...   │ │  │
│  │  │  │EXU0 │ │EXU1 │ │ LSU │ │ GSU │       │  └────────────────────────┘ │  │
│  │  │  │ADD  │ │ADD  │ │LD/ST│ │GA/SC│       │                              │  │
│  │  │  │MUL  │ │MUL  │ └─────┘ └─────┘       │                              │  │
│  │  │  │LNEXP│ │LNEXP│ ┌─────┐               │                              │  │
│  │  │  │SLIDE│ │     │ │ SFU │ (separate)     │                              │  │
│  │  │  └─────┘ └─────┘ └─────┘               │                              │  │
│  │  └──────────────────────────────────────────┘                              │  │
│  └────────────────────────────────────────────────────────────────────────────┘  │
│  ┌─── AIV (Vector Core 1) ─── (identical to AIV 0, runs independently) ──────┐  │
│  │  ...                                                                       │  │
│  └────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                 │
│  ┌── Shared Memory & Transfer Engines ───────────────────────────────────────┐  │
│  │  ┌────────────────────┐  ┌──────────────────┐                             │  │
│  │  │   L1 Cache (512KB) │  │  UB (256 KB)     │  16 banks, 8 bank groups   │  │
│  │  │  8 bank groups     │  │  VEC reads/writes │  32B line, ECC-protected   │  │
│  │  │  2 banks each      │  │  MTE reads/writes │                            │  │
│  │  └────────────────────┘  └──────────────────┘                             │  │
│  │                                                                            │  │
│  │  ┌──────────────────────┐  ┌──────────────────────┐                       │  │
│  │  │  MTE2 (GM → L1/UB)  │  │  MTE3 (UB/L1 → GM)  │                       │  │
│  │  │  AIC: GM→L1 (256B/c)│  │  AIC: L1→GM          │                       │  │
│  │  │  AIV: GM→UB (128B/c)│  │  AIV: UB→GM (128B/c) │                       │  │
│  │  └──────────────────────┘  └──────────────────────┘                       │  │
│  └────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                 │
│  ┌── External Memory Path ───────────────────────────────────────────────────┐  │
│  │  ┌─────────┐  ┌───────────┐  ┌──────────┐                                │  │
│  │  │  BIU    │→→│ L2 (64MB) │→→│ DDR (GM) │  330+ cyc read latency        │  │
│  │  │ 3 ports │  │ 216+ cyc  │  │ 30 B/cyc │  bandwidth limit              │  │
│  │  └─────────┘  └───────────┘  └──────────┘                                │  │
│  └────────────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

**Key architectural facts (from `1982_cloud_config.toml`):**

| Component | Size/Count | Notes |
|-----------|-----------|-------|
| AIC (Cube) per core | 1 | Matrix multiply engine |
| AIV (Vector) per core | 2 | Run independently, each with own RVEC/SU |
| L0A / L0B | 64 KB each | Cube input buffers (left/right operands) |
| L0C | 256 KB, 32 banks | Cube output accumulator |
| L1 | 512 KB, 8 bankgroups × 2 banks | Shared between AIC and AIV, MTE1 source |
| UB | 256 KB, 8 bankgroups × 2 banks | Vector scratchpad, 32B line, ECC |
| L2 | 64 MB (per model) | Shared L2 cache, 216+ cyc read latency |
| DDR (GM) | — | 330+ cyc read latency, 30 B/cyc BW limit |
| CUBE fractal | 16×16 (fp16) = 512 B | `m_frac_size=16, n_frac_size=16` |
| CUBE stages | 26 | `cube_stage_num = 26` |
| CUBE NPE | 256 | `cube_spec_npe = 256` (processing elements) |

**Data flow paths:**
- **MTE1**: L1 → L0A/L0B (cube inputs). Bandwidth: 256 B/cyc per L0. AIV has no MTE1 (`veccore_ue_mte1 = []`).
- **MTE2**: GM/DDR → L1 (for AIC) or GM → UB (for AIV). AIC bandwidth: 256 B/cyc. AIV bandwidth: 128 B/cyc.
- **MTE3**: L1/UB → GM. AIC uses L1OUT engine. AIV: UB → GM at 128 B/cyc.
- **FIXP pipe**: Reads L0C (512 B/cyc), writes to **OUT**, **L1**, or **UB** (128 B/cyc each). This is the cube output path — L0C → FIXP → {OUT, L1, UB}. FIXP does NZ-to-ND format conversion with a 3-cycle head latency and 4-entry instruction FIFO.
- **OUT**: An intermediate output buffer/path (not GM). Data from FIXP goes to OUT, then can be moved to L1 or UB via separate data-move instructions (`out2l1`, `out2ub`).

The vector unit operates on data stored in the **Unified Buffer (UB)**, a 256 KB on-chip SRAM. Data flows into UB from global memory (GM) via MTE2, gets processed by the vector unit, and flows back out via MTE3. The vector unit never touches GM directly — it only reads from and writes to UB.

### 0.2 Vector Functions (VFs) and VEC_SCOPE

All vector instructions execute within a **Vector Function (VF)**. A VF is the hardware's unit of work — analogous to a GPU kernel launch but at the instruction level. In the PTO-ISA C++ source, a VF is created by the `VEC_SCOPE` macro (or equivalently, the compiler-generated VF boundaries).

**VF lifecycle:**
1. **VF entry (parameter copy):** The scalar registers (SREGs) containing parameters (addresses, loop bounds, strides, etc.) are copied from the parameter buffer into the vector unit's working registers. This takes `tde_sreg_latency = 11` cycles for 32 registers.
2. **VF body:** Instructions execute through the pipeline (IFU → IDU → OOO → ISU → EXU/LSU/GSU, with SFU as a separate parallel unit).
3. **VF exit (teardown):** Pipeline drains, state is cleaned up.

**VF overhead is NOT constant.** It depends on:
1. **Number of parameters** passed into the VF (more params → longer parameter copy)
2. **Number of hardware loops** inside the VF (each loop has setup/teardown overhead)
3. **Number of scalar instructions** before/inside the loop (address calculations, loop control)
4. **Pipeline drain** at loop end — the last instruction's latency determines how long the pipeline takes to flush

**Validated VF overhead model:**
```
VF_overhead = VF_base_overhead + max_instruction_latency_in_loop
            ≈ 44 + max_instr_latency
```

| Kernel | Max instr latency | Predicted overhead | Measured overhead | Error |
|--------|:-----------------:|:------------------:|:-----------------:|:-----:|
| TADD   | 6 (VADD)          | 50                 | 51                | -1    |
| TMUL   | 7 (VMUL)          | 51                 | 52                | -1    |
| TEXP   | 13 (VEXP)         | 57                 | 59                | -2    |
| TDIV   | 16 (VDIV)         | 60                 | 61                | -1    |
| TRECIP | 16 (VDIV)         | 60                 | 60                | 0     |
| TLOG   | 17 (VLN)          | 61                 | 61                | 0     |

The base overhead (~44 cycles) includes VF init (parameter copy ~7 cycles), loop setup/decode, per-iteration scalar overhead (SMOV, SNOP, VLOOPv2), and VF cleanup (SEND). For multi-loop VFs or VFs with more parameters, this base can be higher.

**Why this matters for prediction:** Every time you see `VEC_SCOPE` or `set_flag`/`wait_flag` boundaries in kernel code, that's a VF boundary. Each one costs 44 + max_latency cycles. A kernel with 5 VF invocations using VADD pays ~250 cycles just in VF overhead.

### 0.3 How Instructions Flow Through the Pipeline

A vector instruction goes through these stages from fetch to completion:

```
                         ┌─────────────────────────────────────────────────────┐
   VF body               │                                                     │
   instructions          │   IFU ──→ IDU ──→ OOO ──→ ISU ──→ ┬── EXU0/EXU1  │
                         │   (fetch)  (dispatch) (rename) (issue)│              │
                         │                              │       ├── LSU (ld/st)│
                         │                              │       ├── GSU (ga/sc)│
                         │                              │       └── SFU       │
                         │                              │            (separate │
                         │                              │             unit)    │
                         └─────────────────────────────────────────────────────┘
```

Each stage operates concurrently on different instructions (pipelined). The ISU decides WHERE an instruction goes based on its type:
- **Compute instructions** (VADD, VMUL, VEXP, VCVT, ...) → **EXU0 or EXU1** (via EXQ0/EXQ1)
- **SLIDE instructions** (VCADD, VCMAX, VINTLV, VDINTLV, ...) → **EXU0 only** (via EXQ0)
- **Load instructions** (VLD) → **LSU** (via LDQ)
- **Store instructions** (VST) → **LSU** (via SHQ → STU)
- **Gather/Scatter** (VGATHER2, VSCATTER) → **GSU** (via SHQ → GSU)
- **SFU instructions** (VNCHWCONV, VBS32, VMS4) → **SFU** (a completely separate unit from EXU, with its own pipeline and cycle counter; shares dispatch path but does NOT affect EXU/LSU/GSU performance)

### 0.4 Cycle Counters in the Summary Log

The `core0_summary_log` breaks down where cycles are spent:

| Counter | What it measures |
|---------|-----------------|
| `kernal total ticks` | Wall-clock cycles from kernel start to end (all pipes) |
| `rvec_veccore0_simd_busy_cycle` | Cycles the **EXU** pipeline was active (ADD, MUL, LNEXP, SLIDE sub-units). **Includes icache prefetch overhead** — see note below |
| `rvec_veccore0_sfu_busy_cycle` | Cycles the **SFU** was active (VNCHWCONV, VBS32, VMS4) — **separate from EXU** |
| `scalar_busy` | Scalar unit active cycles |
| `scalar_wait_sync_stall` | Cycles scalar unit was blocked on sync |

**Key insight about SFU:** SFU is a **completely separate execution unit** from EXU. SFU instructions (VNCHWCONV, VBS32, VMS4) share the front-end dispatch pipeline (IFU→IDU→OOO→ISU) with EXU instructions but execute on their own hardware with their own cycle counter (`sfu_busy_cycle`, NOT counted in `simd_busy_cycle`). SFU execution does **not** affect the throughput or latency of any EXU/LSU/GSU instruction — only the dispatch slot is shared. When predicting kernel time with both EXU and SFU work: total vec time ≈ `max(simd_busy, sfu_busy) + overhead`.

**Key insight about icache prefetch:** `simd_busy_cycle` includes the time the rvec engine spends fetching VF instructions from icache before executing them. For accurate per-VF compute latency **excluding** icache prefetch, use `vf_real_execute_time` from VF PUSHQ lines in `core0.veccore0.instr_log.dump`. For multi-VF kernels (e.g. FlashAttention), icache overhead can be ~5–10% of total VF time. See [VF Latency Extraction](../performance/vf-latency.md).

### 0.5 How a Typical Kernel Executes

Consider a simple `TADD` kernel (dst = src0 + src1):

```
Phase 1: MTE2 loads src0 and src1 from GM → UB        (parallel with scalar setup)
Phase 2: VEC_SCOPE {
           VF entry overhead                            (~30-50 cycles)
           Hardware loop (64 iterations for 64 rows):
             RV_PLT      — set predicate mask
             RV_VLD      — load src0 row from UB into VREG
             RV_VLD      — load src1 row from UB into VREG
             RV_VADD     — add VREGs element-wise
             RV_VST      — store result VREG to UB
           VF exit                                      (~30-50 cycles)
         }
Phase 3: MTE3 stores result from UB → GM               (after VEC_SCOPE finishes)
```

Phases 1, 2, and 3 are separated by synchronization (`set_flag`/`wait_flag`). MTE2 and MTE3 are separate pipes — MTE2→VEC→MTE3 is the typical sequential pipeline.

**Double buffering (ping-pong):** For higher throughput, kernels divide data into 2 independent batches using separate UB regions. **Any unit can be hidden under any other** — MTE2 under VEC, MTE3 under CUBE, CUBE under VEC, MTE2 under MTE3, etc. While batch A is being computed by VEC, batch B's data is being loaded by MTE2, and batch A's previous result is being stored by MTE3 — all simultaneously. In steady state, each step takes only `max(MTE2, VEC, MTE3)` instead of their sum. See [performance/prediction.md](../performance/prediction.md) §8.2 for the cycle estimation model.

### 0.6 Hardware Loops and the IFU

The innermost loop in a VF is typically compiled into a **hardware loop** (`RV_VLOOPv2`). The IFU hard-unrolls the loop body: it replays the loop body instructions from an internal buffer without re-fetching from ICache. This is much more efficient than software loops — there is no branch prediction miss, no ICache thrashing.

The `RV_VLOOPv2` instruction encodes:
- `instr_num`: number of instructions in the loop body
- Iteration count (from a scalar register)
- `layer`: nesting depth (0001 = innermost)

**Loop fusion:** The compiler can fuse multiple loops or VFs together. Check fusion status in the `simd rvec ifu` log. Fusion eliminates VF entry/exit overhead between fused sections.

---

## 7. Memory Hierarchy Beyond UB

### 7.1 Cube Memory (L0A, L0B, L0C)

These are **AIC-only** memories — the vector cores (AIV) have no L0 access.

| Memory | Size | Purpose | Banks |
|--------|------|---------|-------|
| L0A | 64 KB | Cube left operand (e.g. Q tile) | — |
| L0B | 64 KB | Cube right operand (e.g. K/V tile) | — |
| L0C | 256 KB | Cube accumulator (matmul output) | 32 |
| L0AMX / L0BMX | 4 KB each | MX format input buffers | — |

**Key L0C parameters:**
- `cube_unit_flag_rd_lat = 12` — latency from CUBE write request to read unit flag
- `l0c_vec_read_dat_latency = 6` — arbitration to data return (for VEC reads of L0C)
- `cube_l0c_depend_depth = 10` — dependency check depth

### 7.2 L1 Buffer

| Parameter | Value |
|-----------|-------|
| Size | 512 KB |
| Bank groups | 2 (address bit 18) |
| Bank count | 8 per group |
| Bank width | 32 B |
| Read ports | 1 |
| Write ports | 2 |

### 7.3 MTE (Memory Transfer Engine) Bandwidths

Each AI Core has **MTE1** (AIC only), **MTE2**, and **MTE3** engines. AIC and AIV have different MTE2/MTE3 capabilities.

**MTE1 (L1 → Cube memory, AIC only):**

| Path | Bandwidth | Notes |
|------|-----------|-------|
| L1 → L0A | 256 B/cycle | Main cube input path |
| L1 → L0B | 256 B/cycle | Main cube input path |
| L1 → L0C | 64 B/cycle | For bias terms |
| L1 → SMASK | 32 B/cycle | Sparse mask |
| Set2D → L0A | 256 B/cycle | 2D tiling |
| Set2D → L0B | 256 B/cycle | 2D tiling |

MTE1 issue queue: 32 entries, 31 outstanding. AIV has **no** MTE1 (`veccore_ue_mte1 = []`).

**MTE2 (GM → L1/UB) — inbound DMA:**

| Path | Bandwidth | Sub-core |
|------|-----------|----------|
| BIU → L1 | 256 B/cycle | AIC (cube side) |
| BIU → L0A | 256 B/cycle | AIC (direct GM→L0A bypass) |
| BIU → L0B | 256 B/cycle | AIC (direct GM→L0B bypass) |
| BIU → UB | 128 B/cycle | AIV (vector side) |
| Set2D → L1 | 256 B/cycle | AIC |

AIC MTE2 issue queue: 16 entries. AIV MTE2 issue queue: 16 entries.

**MTE3 (UB/L1 → GM) — outbound DMA:**

| Path | Bandwidth | Sub-core |
|------|-----------|----------|
| L1 → BIU (via L1OUT) | 128 B/cycle | AIC |
| UB → BIU | 128 B/cycle | AIV |

AIC MTE3 issue queue: 32 entries. AIV MTE3 issue queue: 16 entries.

**FIXP pipe (L0C → OUT/L1/UB, AIC only):**

| Parameter | Value |
|-----------|-------|
| Read from L0C | 512 B/cycle |
| Write to L1 | 128 B/cycle |
| Write to UB | 128 B/cycle |
| Write to OUT | 128 B/cycle |
| Head latency | 3 cycles |
| UB increment latency | 7 cycles |
| OUT increment latency | 4 cycles |
| Instruction FIFO depth | 4 |
| Read column count | 16 (reads 16 fractals per column sweep) |

FIXP issue queue: 32 entries, 31 outstanding.

**Key insight from FA analysis:** FIXP reads L0C at 512 B/cyc but writes to UB at only 128 B/cyc — a **4× bandwidth asymmetry**. This creates backpressure on L0C, stalling CUBE from writing new MMAD results. This is a primary bottleneck for any kernel that chains CUBE → FIXP → UB.

**Cross-path bandwidths:**

| Path | Bandwidth |
|------|-----------|
| UB → L1 | 256 B/cycle (with merge) or 128 B/cycle |
| L1 → UB | 128 B/cycle |
| UB RIF path | 256 B/cycle |

**Effective MTE bandwidth depends on transfer size.** Larger continuous copies achieve higher effective bandwidth because the fixed DDR startup latency is amortized over more data. The DDR sustained bandwidth is ~30 B/cycle (`bandwidth_limit = 30`).

**Validated MTE2 (GM→UB) model:**
```
MTE2_cycles = 381 + data_bytes / 29.5
```

| Transfer size | Predicted | Measured | Effective BW | Error |
|:-------------:|:---------:|:--------:|:------------:|:-----:|
| 16 KB         | 936       | 916      | 17.9 B/cyc   | +2.2% |
| 32 KB         | 1492      | 1522     | 21.5 B/cyc   | -2.0% |
| 64 KB         | 2602      | 2591     | 25.3 B/cyc   | +0.4% |

**Validated MTE3 (UB→GM) model:**
```
MTE3_cycles = 284 + data_bytes / 30.2
```

| Transfer size | Predicted | Measured | Effective BW | Error |
|:-------------:|:---------:|:--------:|:------------:|:-----:|
| 16 KB         | 827       | 828      | 19.8 B/cyc   | -0.1% |
| 32 KB         | 1369      | 1370     | 23.9 B/cyc   | -0.1% |

**Key insight:** Never use a single "effective bandwidth" number for MTE predictions. The startup overhead (381 / 284 cycles) dominates for small transfers. A 4 KB copy has effective BW of only ~8 B/cyc, while a 128 KB copy approaches ~28 B/cyc.

**Address alignment also matters:** TMOV_ZZ shows MTE3 BW of 29.0 B/cyc for 16 KB (564 cycles), much faster than the typical 828 cycles. This suggests that output data pattern/alignment can significantly affect MTE3 performance.

### 7.3 External Memory (DDR/L2)

| Parameter | Value |
|-----------|-------|
| DDR min read latency | 330 cycles |
| DDR bandwidth limit | 30 B/cycle |
| DDR min write latency | 330 cycles |
| L2 size | 64 MB |
| L2 read bandwidth limit | 100 B/cycle |
| L2 write bandwidth limit | 100 B/cycle |
| L2 min read latency | 216 cycles |
| L2 min write latency | 238 cycles |
| L2 cache op | 0 (disabled in default config) |
| L2 random hit rate | 60% (when enabled) |

---
