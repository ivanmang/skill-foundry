# A6 AI Core Architecture

System-level architecture reference for the Ascend DavidV121 (A6) AI Core.
Covers the full AI Core (1 AIC + 1 AIV), the 3-EXU vector pipeline, memory hierarchy (384 KB UB),
data flow paths, and the intra-block synchronization model.

**Config reference:** `the A6 cloud config`
**CA model source:** `the CA model source (rvec unit)`
**ISA reference:** `ISA files/DaVinci AIC V310 ISA User Guide for Vector Thread SIMD Extension for DavidV121.pdf`
**VALU table:** `the A6 VALU spec` (sheet `310`, 206 instruction rows)

**Related documents:**
- [A6 Vector Pipeline Model](a6-vector-pipeline.md) — 3-EXU pipeline (EXU0/EXU1/EXU2=LNQ), instruction routing, scheduling
- [A5 vs A6 Comparison](a5-vs-a6.md) — Detailed diff of ISA, EXU allocation, and instruction-to-EXU mapping
- [A5 Core Architecture](a5-core.md) — The predecessor architecture (1 AIC + 2 AIV, 256 KB UB, 2 EXUs)
- [Performance Prediction](../performance/prediction.md) — Roofline model, cycle estimation, bottleneck analysis

---

## 0. System-Level Understanding: How the A6 AI Core Works

### 0.1 What Changed from A5?

The A6 (DavidV121) is a **redesigned** AI Core with three fundamental architectural changes from A5:

1. **1 AIV (Vector sub-core) instead of 2** — A5 had 2 independent AIV sub-cores per AI Core; A6 has only 1. The cross-core FFTS synchronization (A5's `VEC_CORE_ID_OFFSET=16`) is replaced by **intra-block synchronization** (`set_intra_block`/`wait_intra_block`).

2. **3 EXUs instead of 2** — A5 had EXU0 and EXU1; A6 adds **EXU2 = LNQ** (Lane/Network Queue), a dedicated execution unit for SLIDE and LNEXP instruction families. This is the most critical architectural fact.

3. **384 KB UB instead of 256 KB** — The Unified Buffer grew by 50%, with a wider subbank (`subbank_line_size=16` vs A5's 8).

### 0.2 AI Core Block Diagram

Each physical AI Core contains **1 AIC (Cube) sub-core** and **1 AIV (Vector) sub-core**, plus shared memory and transfer engines.

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                          A6 AI Core (DavidV121)                                  │
│                                                                                  │
│  ┌─── AIC (Cube Core) ───────────────────────────────────────────────────────┐  │
│  │  ┌────────┐  ┌────────┐  ┌────────────┐  ┌────────┐                      │  │
│  │  │  L0A   │  │  L0B   │  │   CUBE     │  │  L0C   │  (256 KB)           │  │
│  │  │ 64 KB  │→→│ 64 KB  │→→│  MX matmul │→→│ 32 banks│→→┌──────┐          │  │
│  │  │ (left) │  │(right) │  │  HiF4/MX   │  │(accum) │  │ FIXP │→→ OUT    │  │
│  │  └────────┘  └────────┘  └────────────┘  └────────┘  │(pipe)│→→ L1/UB  │  │
│  │       ↑            ↑          fractal=16×16           └──────┘           │  │
│  │  ┌────────────────────┐                                                   │  │
│  │  │   MTE1 (L1→L0A/B)  │  BW: 256 B/cyc (std), 64 B/cyc (MX)             │  │
│  │  └────────────────────┘                                                   │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
│                                                                                  │
│  ┌─── AIV (Vector Core 0) ────────────────────────────────────────────────────┐  │
│  │  ┌──────────────────────────────────────────────────┐  ┌────────────────┐ │  │
│  │  │         Vector Unit (rvec/SIMD) — 3 EXUs         │  │ Scalar (ASU)   │ │  │
│  │  │  ┌─────┐ ┌─────┐ ┌──────────┐                    │  │ SMOV,SADD...   │ │  │
│  │  │  │EXU0 │ │EXU1 │ │  EXU2    │  ← NEW in A6       │  └────────────────┘ │  │
│  │  │  │ADD  │ │ADD  │ │  = LNQ   │                    │                      │  │
│  │  │  │MUL  │ │MUL  │ │  SLIDE   │                    │  ┌────────────────┐ │  │
│  │  │  │MOV  │ │MOV  │ │  LNEXP   │                    │  │     SFU        │ │  │
│  │  │  │SFU  │ │     │ │          │                    │  │ (DHIST/CHIST)  │ │  │
│  │  │  └─────┘ └─────┘ └──────────┘                    │  └────────────────┘ │  │
│  │  │     ↑         ↑         ↑                        │                      │  │
│  │  │   EXQ0      EXQ1      LNQ/LNSHQ                  │                      │  │
│  │  │  (depth=16)(depth=16)(depth=13)                   │                      │  │
│  │  └──────────────────────────────────────────────────┘                      │  │
│  │  ┌─────┐ ┌─────┐                                       │                      │  │
│  │  │ LSU │ │ GSU │  (Load/Store, Gather/Scatter)        │                      │  │
│  │  └─────┘ └─────┘                                       │                      │  │
│  └────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                  │
│  ┌── Shared Memory & Transfer Engines ───────────────────────────────────────┐  │
│  │  ┌────────────────────┐  ┌──────────────────┐                             │  │
│  │  │   L1 Cache (512KB) │  │  UB (384 KB)     │  ← GREW from 256 KB        │  │
│  │  │  8 bank groups     │  │  ub_multi=1      │  subbank_line=16            │  │
│  │  │  2 banks each      │  │  instance=196KB  │  full range 0x0–0x60000     │  │
│  │  └────────────────────┘  └──────────────────┘                             │  │
│  │                                                                            │  │
│  │  ┌──────────────────────┐  ┌──────────────────────┐                       │  │
│  │  │  MTE2 (GM → L1/UB)  │  │  MTE3 (UB/L1 → GM)  │                       │  │
│  │  │  L1→UB: 128 B/cyc   │  │  UB→L1: 256 B/cyc   │                       │  │
│  │  └──────────────────────┘  └──────────────────────┘                       │  │
│  └────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                  │
│  ┌── Intra-Block Sync (NEW in A6) ───────────────────────────────────────────┐  │
│  │  ┌────────────────────┐                                                    │  │
│  │  │   SSBuf (2 KB)     │  set_intra_block_latency=2                        │  │
│  │  │   intra-block cnt  │  update_block_cnt_latency=9                        │  │
│  │  │   rs_latency=5     │  rs_size=1                                         │  │
│  │  └────────────────────┘                                                    │  │
│  │  Replaces A5's cross-core FFTS sync (VEC_CORE_ID_OFFSET=16)               │  │
│  └────────────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

### 0.3 Key Architectural Facts (from `the A6 cloud config`)

| Component | Size/Count | Notes |
|-----------|-----------|-------|
| AIC (Cube) per core | 1 | MX matmul engine (HiF4/MXFP4/MXFP8 support) |
| AIV (Vector) per core | **1** (A5 had 2) | `vec_core_num = 1` |
| sub_core list | `["cubecore0","veccore0"]` | A5 added `"veccore1"` |
| EXUs per AIV | **3** (EXU0, EXU1, EXU2=LNQ) | A5 had 2 (EXU0, EXU1) |
| L0A | 64 KB | `total_size = 65536` |
| L0B | 64 KB | `total_size = 65536` |
| L0C | 256 KB | `total_size = 262144`, `bank_count = 32` |
| L1 | 512 KB | `total_size = 524288`, 8 bank groups, 2 banks each |
| **UB** | **384 KB** | `total_size = 393216`, `ub_instance_size = 196608` |
| SMASK | 256 B | `total_size = 256` |
| Scalar_Buf | 16 KB | `total_size = 16384` |
| SSBuf | 2 KB | intra-block sync state |
| L0C vec read latency | 9 cycles | `l0c_vec_read_dat_latency = 9` (A5: 6) |
| `wait_intra_block_en` | **1** | A5: 0 (cross-core sync instead) |
| `tde_sreg_latency` | **10** cycles | A5: 11 |
| `valu_option` | **51270** | Dv121 Valu 0.8.6 ISA 11.9.6 (A5: 9) |
| ISA version | 11.9.8 | `DavidV121_tag_isa11.9.8_20260811` |

---

## 1. Memory Hierarchy

### 1.1 Memory Size Comparison (A5 vs A6)

| Buffer | A5 | A6 | Change | A6 Valid Range |
|--------|-----|-----|--------|----------------|
| L0A | 64 KB | 64 KB | — | — |
| L0B | 64 KB | 64 KB | — | — |
| L0C | 256 KB | 256 KB | — | — |
| L1 | 512 KB | 512 KB | — | 0x0–0x7FFFF |
| **UB** | **256 KB** | **384 KB** | **+50%** | 0x0–0x60000 (full range) |
| SMASK | 256 B | 256 B | — | — |
| Scalar_Buf | 16 KB | 16 KB | — | — |
| SSBuf | 3 KB | 2 KB | -1 KB | intra-block sync |
| DCACHE | 32 KB | 32 KB | — | — |

### 1.2 UB (Unified Buffer) — 384 KB

The UB is the primary workspace for the vector pipeline. In A6, it grew to **384 KB** (393,216 bytes).

**Structure:**
- `total_size = 393216` (384 KB, all ub_instance)
- `ub_multi_instance = 1` — multiple instances concatenated in continuous address space
- `ub_instance_size = 196608` (192 KB per instance)
- `buffer_line_size = 32` bytes
- `subbank_line_size = 16` (A5: 8 — wider subbanks for higher bandwidth)
- `wrap_en = 0` (no wrap-around)

**Address space**: 0x0 – 0x60000 (full range valid, unlike A5 which had restricted ranges)

**Access**: The UB is shared between AIC and AIV within the AI Core. VEC SU reads/writes go through the UB port structure.

### 1.3 L1 Cache — 512 KB

| Parameter | Value | Notes |
|-----------|-------|-------|
| `total_size` | 524288 (512 KB) | Same as A5 |
| `buffer_bg_offset` | 18 | bank bit position |
| `buffer_bg_num` | 2 | bank number |
| `buffer_bank_count` | 8 | bank groups |
| `buffer_bank_width` | 32 | — |
| `core_access_width` | 256 B | — |
| `dmac_access_width` | 256 B | — |
| `read_port_num` | 1 | — |
| `write_port_num` | 2 | — |

### 1.4 L0A / L0B / L0C (Cube Core)

| Buffer | Size | Notes |
|--------|------|-------|
| L0A | 64 KB | `total_size = 65536`, `layoutzN_en = 1` |
| L0B | 64 KB | `total_size = 65536` |
| L0C | 256 KB | `total_size = 262144`, `bank_count = 32` |
| L0C cube flag rd latency | 12 | `cube_unit_flag_rd_lat = 12` |
| **L0C vec read latency** | **9** | `l0c_vec_read_dat_latency = 9` (A5: 6 — slower in A6) |

### 1.5 Bandwidth Table (A6)

| Path | Bandwidth | Notes |
|------|-----------|-------|
| UB ↔ L1 interface | 256 B/cyc | `ub2l1_intf_bandwidth = 256` |
| L1 → UB | 128 B/cyc | `l1_to_ub_bandwidth = 128` |
| UB → L1 | 256 B/cyc | `ub_to_l1_bandwidth = 256` |
| L1 → L0A | 256 B/cyc | `l1_to_l0a_bandwidth = 256` |
| L1 → L0B | 256 B/cyc | `l1_to_l0b_bandwidth = 256` |
| L1 → L0A (MX) | 64 B/cyc | `l1_to_l0a_mx_bandwidth = 64` (MX matmul) |
| L1 → L0B (MX) | 64 B/cyc | `l1_to_l0b_mx_bandwidth = 64` |
| L1 → L0C | 64 B/cyc | `l1_to_l0c_bandwidth = 64` |
| L1 → SMASK | 32 B/cyc | `l1_to_smask_bandwidth = 32` |
| L1 → FB (post) | 128 B/cyc | `l1_to_fb_post_bandwidth = 128` |

**Note**: The MX (microscaling) matmul paths (L1→L0A/B at 64 B/cyc) are new for A6's HiF4/MXFP4/MXFP8 support.

### 1.6 Memory Allocation Bitmaps

| Buffer | bitmap_width | min_alloc_size |
|--------|-------------|----------------|
| UB | 48 | total_size / 48 |
| L1 | 64 | total_size / 64 |
| L0A | 16 | 4096 B |
| L0B | 16 | 4096 B |
| L0C | 16 | 16384 B |
| FB | 16 | — |
| BT | 16 | — |

---

## 2. Cube Core (AIC) — MX Matmul

### 2.1 Cube Core Overview

The A6 Cube Core supports **MX (microscaling) matmul** in addition to standard fp16/bf16/int8 matmul:

- **HiF4** (4-bit floating point) matmul: `TMATMUL_MX` with HiF4×HiF4 operands
- **MXFP4** (4-bit microscaling FP) matmul
- **MXFP8** (8-bit microscaling FP) matmul
- Standard fp16, bf16, int8 matmul (inherited from A5)

**New MX parameters** (from config):
```toml
peSlice_new_pv_en  = false
peSlice2_pv_en     = true
peSlice2_ca_en     = true
mxfp4_3way_plusC_en = false
Kswap_en           = false
```

#### Cube Low-Precision Throughput (vs A5) — ⚠️ IMPORTANT NUANCE

**Raw per-MAC speed is the SAME as A5**; the **support/breadth** is better on A6.

Cube matmul cycles = `m_frac × k_frac × n_frac × cycle_ratio_`, where `cycle_ratio_ = (CUBE_SIZE²)/cube_spec_npe = (16²)/256 = 1`. The K-tile size (denominator of `k_frac`) sets per-dtype throughput, and **this formula is identical on A5 and A6** (`the cube cycle-count function (get_mmad_iter)`):

| Dtype class | K-tile | Relative throughput | A5 | A6 |
|---|---|---|---|---|
| FP32 | 1 | 1× | ✓ | ✓ |
| FP16/BF16 (baseline) | 16 | 16× | ✓ | ✓ |
| INT8/FP8/HiF8 (8-bit) | 32 | 32× (2× FP16) | ✓ | ✓ |
| **4-bit** (S4, **MXFP4**, **HIF4HIF4**) | **64** | **64× (4× FP16)** | MXFP4 only | **MXFP4 + HiF4** |

**So MXFP4 raw speed is the same on A5 and A6** — both do 4-bit matmul at **4× FP16 throughput** (2× INT8). The cube PE array (256 PE, CUBE_SIZE=16, m/n_frac=16) is unchanged.

**What A6 improves** (capability, not raw speed):
1. **HiF4 NEW** — A5 has only MXFP4 (E2M1/E1M2); A6 adds HIF4HIF4 + mixed HiF4 (E4M3HIF4, E5M2HIF4, F16HIF4, BF16HIF4), all at the same 4× FP16 rate.
2. **peSlice2 (PeSlice 2.0) NEW** — `peSlice2_ca_en=true` (cube_peSlice2_stage_num=30, +4 cyc latency vs base 26). Enables **mixed-precision** matmul A5 lacks: 16-bit×4-bit (Fp16*MxFp4, Fp16*Hif4, Bf16*Hif4), 8-bit×4-bit (MxFp8*Hif4), Hif4e6m2 — keep one operand higher-precision (e.g. FP16 weights × MXFP4 activations).
3. **MXFP4 3-way + C accumulation** (`mxfp4_3way_plusC_en`, default off) — **numerical/rounding micro-arch mode, NOT a cycle saver**. The cycle counter (`get_mmad_iter`) and cube FSM never read this flag (K-tile = a_col/64 regardless); it only swaps `funCfg_peArch` (2-way vs 3-way) inside the PE-slice arithmetic, changing mantissa bit-widths/rounding. In this DV121 CA model the 3-way MXFP4 path is unimplemented (`VALU_ASSERT(false && "...a temp Ver in DV121.")`, `the PE-slice arithmetic (fp_peslice)`).
4. **S8S4 mixed-int matmul** (`s8s4_en=true`).

**Net**: A6's cube improvement is **dtype breadth** at the same fast 4-bit rate, plus a small +4-cyc pipeline latency for the peSlice2 path. The MXFP4 per-MAC throughput is unchanged.

### 2.2 Cube ↔ Vector Interaction (PI Throttling)

A6 introduces **PI (Pipe Interlock) throttling** between the cube and vector cores:

```toml
[RVEC.PI]
pi_vec_trt_throttle_option_1st = 4
pi_vec_trt_dyn_throttle_dly = ...
pi_vec_trt_dyn_newer_win_size = ...
pi_vec_trt_dyn_older_win_size = ...
```

This controls back-pressure when the cube core (matmul) and vector core (element-wise ops) compete for shared resources. The throttle is dynamic, based on a sliding window of pending operations.

---

## 3. Intra-Block Synchronization (NEW in A6)

### 3.1 The Problem with A5's Cross-Core Sync

A5 used **FFTS (Fast Fence To Sync)** with `VEC_CORE_ID_OFFSET=16` to synchronize between the 2 AIV sub-cores. Each vector sub-core could signal the other using flag IDs offset by 16.

A6 has only **1 AIV sub-core**, so cross-core sync is meaningless. Instead, A6 uses **intra-block synchronization** — a mechanism to synchronize operations *within* the single vector core.

### 3.2 Intra-Block Sync Mechanism

**SSBuf (Shared Sync Buffer)** — 2 KB:
```toml
[SSBuf]
base_address = 262144          # 0x40000
total_size = 2048              # 2 KB
ssb_bandwidth = 8             # B/cycle
ssb_instr_size = 4            # max instructions accessing SSBuf
ssb_mode = 1                  # 1 = mix mode, 0 = single mode
ssb_base_addr = 1024
set_intra_block_latency = 2
update_block_cnt_latency = 9
rs_latency = 5
rs_size = 1
```

**API** (from `include/pto/npu/a6/custom/TSync_A6.hpp`):
- `set_intra_block()` — set the intra-block counter
- `wait_intra_block()` — wait for the counter to reach zero

**Config**:
- `wait_intra_block_en = 1` — enables intra-block wait

### 3.3 Critical Migration Note

**A5's `TSync_Custom` (flag_id + 16 cross-core) DEADLOCKS on A6.** When porting kernels from A5 to A6, replace cross-core FFTS sync with intra-block sync:

```cpp
// A5 (DEADLOCKS on A6):
TSync_Custom::set_flag(flag_id + 16);  // signal other sub-core
TSync_Custom::wait_flag(flag_id + 16); // wait for other sub-core

// A6 (correct):
TSync_A6::set_intra_block();           // set intra-block counter
TSync_A6::wait_intra_block();          // wait for counter
```

---

## 4. Instruction Fetch & Decode

### 4.1 IFU (Instruction Fetch Unit)

| Parameter | A5 | A6 | Notes |
|-----------|-----|-----|-------|
| Instruction buffer size | 32 | 32 | `instr_buffer_size = 32` |
| Max instructions to IDU/cycle | 6 | 6 | `max_instr_to_idu = 6` |
| Max hardware loop layers | 4 | 4 | `max_loop_layer = 4` |
| ICache size (vec) | 16 KB | 8 KB | `vec_ic_size = 8192` (A6 reduced) |
| ICache line size | 128 B | 128 B | `vec_ic_line_size = 128` |
| ICache ways | 4 | 2 | `vec_ic_way_num = 2` (A6 reduced) |
| ICache outstanding | 16 | 16 | `vec_ic_otsd_num = 16` |
| **Scalar reg copy latency (TDE)** | **11** | **10** | `tde_sreg_latency = 10` (A6 faster) |
| VF queue depth | 32 | 32 | `vf_queue_depth = 32` |
| Peek queue depth | 10 | 10 | `peek_queue_depth = 10` |
| VF early fetch | true | true | `vf_early_fetch = true` |
| `max_issue_cnt` | — | 6 | `max_issue_cnt = 6` |

**VF startup cost**: With `num_sreg_to_copy = 32` and `para_write_size = 32`, copying parameters takes ~10 cycles (TDE latency, down from A5's 11). Combined with VF setup/teardown, expect **~25-45 cycle overhead per VF invocation**.

### 4.2 ICache Changes

A6 **reduces** the vector ICache from 16 KB / 4-way to **8 KB / 2-way**. This is a significant change:

| Parameter | A5 | A6 |
|-----------|-----|-----|
| `vec_ic_size` | 16384 (16 KB) | 8192 (8 KB) |
| `vec_ic_way_num` | 4 | 2 |
| `vec_ic_entry_num` | 32 | 32 |
| `vec_ic_line_num` | 64 | 64 |
| `vec_ic_biu_bw` | — | 128 B/cyc |

The smaller ICache means more ICache misses for large kernels, but the `vf_early_fetch = true` helps by prefetching VFs before they're needed.

---

## 5. Architecture Detection & Compiler Flags

### 5.1 Arch Macro Detection

From `pto-isa/include/pto/common/arch_macro.hpp`:

```cpp
#if __NPU_ARCH__ == 2201          // A2A3
#elif __NPU_ARCH__ == 3101        // A5 (also 3510 with URMA)
#elif __NPU_ARCH__ == 9201        // A6 (DavidV121)
#endif
```

**A6 = `__NPU_ARCH__ == 9201` → `PTO_NPU_ARCH_A6`**

The `PTO_NPU_ARCH_A6` macro is branched in: `buffer_limits.hpp`, `arch_capability.hpp`, `pto_instr.hpp`, `arch_cce_intrinsic.hpp`, `pto_tile.hpp`, `tcvt_common.hpp`, `constants.hpp`, `syncall_soft.hpp`, `pto_instr_impl.hpp`.

### 5.2 SoC Version & Simulator

| Aspect | A5 | A6 |
|--------|-----|-----|
| soc-version (sim) | `Ascend950PR_9599` / `Ascend910_9599` | `dav_9201` |
| Simulator | `runtime_camodel` | `runtime_camodel` (same mechanism) |
| Camodel path | `tools/simulator/Ascend950PR_9599/` | `tools/simulator/dav_9201/` |
| Config file | `the A5 cloud config` | `the A6 cloud config` |

### 5.3 Bisheng Compiler Flags

| Aspect | A5 | A6 |
|--------|-----|-----|
| `--cce-aicore-arch` | `dav-c310` (single) | `dav-920r1-vec` + `dav-920r1-cube` (split) |
| `.so` per kernel | 1 | 2 (vec + cube), or 3 (+fused `dav-920r1`) |
| `--cce-pto-enable` | used | **not used** |
| `--cce-auto-sync=off` | not set | **set** (in `cce/a6/` kernels) |
| Include order | SDK headers suffice | **repo `pto-isa/include` MUST be first** |
| Comm support | Full | `PTO_COMM_NOT_SUPPORTED` |

**Critical build difference**: A6 requires **split-arch compilation** — the vector and cube parts are compiled separately into different `.so` files. The optional fused `dav-920r1` arch defines both `__DAV_CUBE__` and `__DAV_VEC__` for intra-block sync.

**SDK header gap**: The CANN 9.1.0 SDK headers lack `PTO_NPU_ARCH_A6` branches. This means repo `pto-isa/include` MUST be placed first in the include path (via `$PTO_ISA_PATH` env var), otherwise ~20 compile errors occur (e.g., `PTO_SCALELEFT/SCALERIGHT_SIZE_BYTES`, `st_atomic` undeclared).

### 5.4 Intrinsic Header Structure

A6 has **~20 dedicated intrinsic headers** in `include/pto/npu/a6/` (csjlchen fork):

| Header | Purpose |
|--------|---------|
| `common.hpp` | Forwards to `a5/common.hpp` |
| `datatype.hpp` | A6 data types |
| `header.hpp` | Master include — reuses A5 for unported intrinsics |
| `TLoad.hpp` | A6-specific load (distribution modes differ) |
| `TExtract.hpp` | A6-specific extract |
| `TMatmul.hpp` | A6 matmul (MX/HiF4 support) |
| `TQuant.hpp` | 163 KB — HiF4/MXFP4/FP8 quantization |
| `TMov.hpp` | L0C→UB: `SingleModeVec0` (A5: `DualModeSplitM`) |
| `TReshape.hpp` | A6 reshape |
| `TSync.hpp` | A6 sync (intra-block) |
| `SyncAll.hpp` | A6 sync all |
| `TShiftOp.hpp` | Shift operation base |
| `TShl.hpp`, `TShlS.hpp` | Shift left (vector/scalar) |
| `TShr.hpp`, `TShrS.hpp` | Shift right (vector/scalar) |
| `utils.hpp` | Utilities |
| `custom/TSync_A6.hpp` | Intra-block sync API |

**`a6/header.hpp` reuse pattern**:
```cpp
#include "pto/npu/a6/datatype.hpp"
#include "pto/npu/a6/TSync.hpp"
// A6 uses dedicated TLoad/TExtract/TMatmul; some still reuse A5:
#include "pto/npu/a5/TAssign.hpp"
#include "pto/npu/a5/TAdd.hpp"
#include "pto/npu/a5/TStore.hpp"
#include "pto/npu/a6/SyncAll.hpp"
#include "pto/npu/a6/TLoad.hpp"
#include "pto/npu/a6/TExtract.hpp"
#include "pto/npu/a6/TMatmul.hpp"
#include "pto/npu/a6/TReshape.hpp"
#include "pto/npu/a6/TMov.hpp"
// ... etc
```

→ **A6 ports only the intrinsics that differ from A5**. Everything else (TAdd, TSub, TMul, TCvt, all TColExpand/TRowExpand/TPart*, TGather, TScatter, etc.) is **inherited from `a5/`**.

---

## 6. A6 Case Inventory

### 6.1 Existing A6 Kernels

| Category | Location | Count | Status |
|----------|----------|-------|--------|
| PTO-ISA manual | `csjlchen/pto-isa/kernels/manual/a6/fa4_hif4/` | 1 | ✅ Compile-green (HiF4 attention) |
| PTO-ISA manual | `csjlchen/pto-isa/kernels/manual/a6/flash_atten_a6/` | 1 | ❌ Empty/stale |
| PTO-ISA unit tests | `tests/npu/a6/src/st/testcase/` | 11 (main) / 9 (csjlchen) | ✅ tadd, tload_hif4, tmatmul, tmatmul_mx, tquant, etc. |
| PTO-VMI CCE | `pto-vmi/cce/a6/` | 3 | ✅ VcvtMergeMode, AbsReduceMax, QuantBf16toMXFp4Square |
| PTO-VMI CCE (scattered) | `cce/` top-level + `cce/a5/` | ~7 | ✅ A6-arch kernels (naming anomalies) |
| PTO-VMI DSL | `pto-vmi/dsl/` | 9 a6-aware files | ❌ Blocked (ptoas has no `--pto-arch=a6`) |

**A5 comparison**: 161 unit test dirs, 167 cce kernel dirs, 9 manual kernels, 260 dsl files.

### 6.2 A6 Unit Test Cases (tests/npu/a6/src/st/testcase/)

| Case | main pto-isa | csjlchen fork |
|------|:---:|:---:|
| `tadd` | ✅ | ✅ |
| `tload_hif4` | ✅ | ✅ |
| `tload_mx_hif4` | ✅ | ❌ |
| `tmatmul` | ✅ | ✅ |
| `tmatmul_mx` | ✅ | ✅ |
| `tplt_llm_bench` | ✅ | ❌ |
| `tplt_llm_bench_sweep` | ✅ | ❌ |
| `tquant` | ✅ | ✅ |
| `tquant_fused` | ✅ | ❌ |
| `tquant_mx_fused` | ✅ | ❌ |
| `vcvt_mode_exp` | ✅ | ❌ |
| `tshl` | ❌ | ✅ |
| `tshls` | ❌ | ✅ |
| `tshr` | ❌ | ✅ |
| `tshrs` | ❌ | ✅ |

### 6.3 Infrastructure Gaps

- ❌ No `automode/a6/` (only a2a3, a5)
- ❌ No `costmodel/a6/` (only a2a3, a5)
- ❌ No A6 comm tests (`PTO_COMM_NOT_SUPPORTED`)
- ❌ `flash_atten_a6` manual kernel is empty
- ❌ DSL A6 runtime blocked (ptoas has no `--pto-arch=a6`; MLIR python bindings absent)
- ❌ Only ~20 of ~130 A5 intrinsics have dedicated A6 impls
- ⚠️ `AGENTS.md` "Key Directories" omits a6
- ⚠️ main vs csjlchen fork divergence on A6

---

## 7. Configuration Parameter Reference

### 7.1 Key A6 Config Sections

The A6 config file `the A6 cloud config` has these critical sections that **do not exist** in A5's config:

```toml
[RVEC.EXQ]
exq_issue_option = 1
exq_fu_type_issue = [2, 2, 2, 2, 2, 0, 0]  # [ADD_CONV, MUL, MOV, LUT, LNEXP, SLIDE, SFU]
vrsqrt_enter_exq0 = true
reduce_v2_enter_exq0 = false
mul_addconv_fu_group = false
vcgxxv2_enter_exq0 = false
exq_fu_alloc_reset_per_vf = true

[RVEC.LNQ]
slide_enter_lnq = true
lnexp_enter_lnq = true

[RVEC.VALU]
valu_option = 51270  # Dv121 Valu 0.8.6 ISA 11.9.6
```

**A5's config** instead has:
```toml
[SIMT.ARCH]
valu_option = 9       # DavidV100
isa_version = 1176
total_reg_num = 131072
max_warp_num = 64
thread_num = 32
```

The absence of `[RVEC.EXQ]` and `[RVEC.LNQ]` in A5 confirms the queue reorganization: A5 did not have a separate LNQ, and its EXQ allocation was hardcoded rather than configurable.

### 7.2 Queue Depths and Issue Widths (A6)

| Parameter | Value | Notes |
|-----------|-------|-------|
| `exq_depth` | 16 | EXQ0 and EXQ1 depth |
| `lnq_depth` | 13 | LNQ (EXU2) depth |
| `exq_delay` | 1 | EXQ issue delay |
| `lnq_delay` | 1 | LNQ issue delay |
| `exq_iss_width` | [1, 1, 1] | [EXQ0, EXQ1, LNQ] issue width |
| `shq2exq_iss_width` | [1, 1, 1, 1] | [EXQ0, EXQ1, LNQ, LSQ] issue width |
| `I1_slot_num` | 2 | Dual issue slots |
| `ex_issue_option` | 0 | All ex instr → SHQ first |

### 7.3 EXU Pipeline Timing (A6)

| Parameter | Value | Notes |
|-----------|-------|-------|
| `exu_decode_pipe` | 2 | Decode pipeline stages |
| `exu_output_pipe` | 1 | Output pipeline stages |
| `exu_wb_latency` | 3 | Writeback latency |

**Retire latency** (approximate) = `decode_pipe(2) + valu_latency + output_pipe(1)`

---

## 8. Cross-References

- → [A6 Vector Pipeline](a6-vector-pipeline.md) for 3-EXU pipeline details, instruction routing, FU modeling
- → [A5 vs A6 Comparison](a5-vs-a6.md) for detailed diff of ISA, EXU allocation, instruction mapping
- → [A5 Core](a5-core.md) for the predecessor architecture
- → [ISA Reference](isa-reference.md) for instruction decode
- → [Performance Prediction](../performance/prediction.md) for cycle estimation
