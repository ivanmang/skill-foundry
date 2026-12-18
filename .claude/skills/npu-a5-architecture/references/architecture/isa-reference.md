# Low-Level ISA Instruction Reference (from Simulator Logs)

> **Contributor**: Omar  
> **Source**: Patterns observed in `rvec_pv.dump`, `instr_log.dump`, `ub.wr_log.dump`, `cube_log.dump`, and `cubecore0.instr_log.dump` during real debugging sessions.

## Purpose

Quick reference for the low-level NPU instructions (both **Vector/AIV** and **Cube/AIC**) as they appear in simulator logs. This is NOT the full ISA specification — it captures the instructions commonly encountered when debugging PTO kernels, with emphasis on the fields that matter for root-cause analysis.

**Architecture context**: Each AI Core has 1 AIC (Cube) + 2 AIV (Vector) sub-cores. Vector instructions appear in `core0.veccore{0,1}.*` logs, Cube instructions appear in `core0.cubecore0.*` logs.

---

## rvec_pv.dump Entry Structure

Every instruction execution is logged with this pattern:

```
[info] [CYCLE] (PC: 0xADDR) UNIT : (Binary: 0xENCODING) (ID: SEQNUM) MNEMONIC  operands
```

| Field      | Meaning |
|------------|---------|
| CYCLE      | Simulator cycle number (for ordering) |
| PC         | Program counter (instruction address in code memory) |
| Binary     | Raw instruction encoding |
| ID         | Sequential instruction ID (unique per execution) |
| MNEMONIC   | Low-level instruction name (RV_VLD, RV_VST, RV_VADD, etc.) |
| operands   | Register names, scalar values, address modes |

After the instruction line, the log dumps the **register values** that were read or written:
```
[info] Rd Vn: V0:                    ← Read input register V0
[info] Address 00000000 = [3f800000] ← Lane 0 = 1.0f
       Address 00000004 = [40000000] ← Lane 1 = 2.0f
       ...
[info] Wr Vd: V2:                    ← Write output register V2
```

---

## Vector Load Instructions (RV_VLD)

### NORM (Normal Load)
```
RV_VLD  Vd[0], Sn[6]=0x0, Sn2[7]=0x0, Am[0]=0x0, dist:NORAML,
```
- Loads one VL of data (256 bytes) from UB.
- `Sn` = UB base address, `Am` = address register offset.
- For B32: reads 64 × 4-byte elements.

### DINTLV_B32 (De-interleave Load)
```
RV_VLD  Vd[0], Vd2[1], Sn[...], Am[0]=0x0, dist:DINTLV_B32,
```
- Reads 2 VLs (128 B32 elements) and splits into even/odd:
  - Vd[0] = elements at even indices [0, 2, 4, ...]
  - Vd2[1] = elements at odd indices [1, 3, 5, ...]
- Used in `CalcQuantizedFP8Values_Unroll2` to load source data for paired processing.

### E2B_B32 (Element-expand Load)
```
RV_VLD  Vd[0], Sn[36]=0x7FE0, Sn2[37]=0x0, Am[0]=0x0, dist:E2B_B32,
```
- Reads 64 **bytes** from UB and zero-extends each byte to a B32 element.
- Produces 64 × B32 values in the destination register.
- Used to load packed scaling factors that were stored as byte-level data.
- Address stride (from VLOOP) controls which 64-byte chunk is read per iteration.

### BRC_B32 (Broadcast Load)
```
RV_VLD  Vd[0], Sn[...], Am[0]=0x0, dist:BRC_B32,
```
- Reads a single B32 element and broadcasts to all 64 lanes.
- Used in non-unrolled quantization path for per-group scaling.

### DINTLV_B16 (De-interleave B16 Load)
```
RV_VLD  Vd[0], Vd2[1], Sn[...], Am[0]=0x0, dist:DINTLV_B16,
```
- Reads 256 bf16 elements (512 bytes) and de-interleaves into even/odd destination registers.
- **Vd[0]** gets elements at positions 0, 2, 4, … (up to 128 = VL_B16).
- **Vd2[1]** gets elements at positions 1, 3, 5, … (up to 128 = VL_B16).
- Used in BF16 AbsReduceMax and CalcQuantizedFP8Values paths.
- ⚠️ **Predicate trap**: For R < 256 remaining elements, even register gets ⌈R/2⌉ and odd gets ⌊R/2⌋. Do NOT use sequential `CreatePredicate` with a shared counter — compute even/odd counts explicitly. See [UB & Predicate Debugging §Part 4](ub-predicate-debugging.md#part-4-dintlv_b16-predicate-bug-pattern).

---

## Vector Store Instructions (RV_VST)

### NORM_B32 (Normal B32 Store)
```
RV_VST  Vd[0], Sn[34]=0x7FE0, Sn2[35]=0x0, Am[1]=0x0, Pg[2], dist:NORM_B32,
```
- Stores one VL of B32 data (64 × 4 = 256 bytes) to UB.
- **Predicate Pg controls which lanes are stored**; inactive lanes are NOT written.
- `Sn` = UB base, `Am` = address offset register.

### PK4_B32 (Pack-4 B32 Store)
```
RV_VST  Vd[5], Sn[34]=0x87E0, Sn2[35]=0x0, Am[3]=0xC0, Pg[2], dist:PK4_B32,
```
- Packs 4 B32 elements into 1 byte each → writes 64/4 = 16 bytes per VL.
- **Inactive lanes are zeroed** in the packed output (not skipped).
- Used for E8M0 exponent storage (4 groups → 1 byte each via their shared exponent).

### PK_B32 (Pack B32 Store)
```
RV_VST  Vd[...], Sn[...], Am[...], Pg[...], dist:PK_B32,
```
- Packs B32 elements into B16 (2:1 ratio) → writes 64 × 2 = 128 bytes per VL.
- Used in `CalcQuantizedFP8Values_Unroll2` for FP8 output storage.

### NORM_B8 (Normal B8 Store)
```
RV_VST  Vd[...], Sn[...], Am[...], Pg[...], dist:NORM_B8,
```
- Stores one VL of B8 data (256 × 1 = 256 bytes) to UB.
- Used in BF16 quantization path for FP8 output.

---

## Predicate Instructions

### PLT (Predicate Load from counter with Tail)
```
RV_PLT Dtype: B32  Pd[2], Sn[65]=0xF8,
```
- Creates predicate Pd with `min(Sn, VL)` active lanes.
- **POST_UPDATE**: Sn is decremented by VL (saturating to 0).
- `Sn[65]=0xF8` = 248 decimal → P2 gets 64 active lanes, Sn becomes 248-64 = 184.

Track counter progression across iterations:
```
PLT Sn[65]=0xF8 → 248 → 64 lanes active
PLT Sn[65]=0xB8 → 184 → 64 lanes active
PLT Sn[65]=0x78 → 120 → 64 lanes active
PLT Sn[65]=0x38 →  56 → 56 lanes active ← tail
```

### PSET (Predicate Set pattern)
```
RV_PSET Pd[0], PAT_ALL
RV_PSET Pd[0], PAT_VL32
```
- `PAT_ALL`: all lanes active (64 for B32).
- `PAT_VL32`: lower 32 lanes active, upper 32 inactive.
- Used for static predicates that don't change across iterations.

### PXOR (Predicate XOR)
```
pxor(preg_upper32, preg_ALL, preg_lower32, preg_ALL);
```
- XORs two predicates to produce a complement.
- Common pattern: `ALL XOR VL32` → upper 32 lanes only.

---

## Compute Instructions

### VAND / VOR / VSUB / VADD / VMUL
```
RV_VADD Dtype: F32  Vd[0], Vn[0], Vm[1], Pg[1],
RV_VMUL Dtype: F32  Vd[0], Vn[0], Vm[1], Pg[1], Mode: ZEROING,
```
- Standard vector ALU operations.
- `Pg` = predicate mask; `Mode: ZEROING` zeros inactive lanes.

### VSHRS / VSHLS (Shift Right/Left Scalar)
```
RV_VSHRS Dtype: S32  Vd[0], Vn[0], Imm=23, Pg[2], Mode: ZEROING,
```
- Shifts each lane by a scalar immediate.
- Used to extract IEEE 754 exponent field (shift right by 23).

### VCMPS_NE / VCMPS_GE (Compare Scalar)
```
RV_VCMPS_NE  Pd[3], Vn[0], Imm=0xFF, Pg[2],
```
- Compares each lane against an immediate value.
- Produces a predicate mask (Pd) for subsequent VSEL.

### VSEL (Vector Select)
```
RV_VSEL  Vd[0], Vn[0], Vm[1], Pg[3],
```
- Per-lane select: `Vd[i] = Pg[i] ? Vn[i] : Vm[i]`.
- Used for NaN/subnormal special-case handling in exponent computation.

### VCVT (Vector Convert)
```
RV_VCVT  Vd[0], Vn[0], Pg[1], ROUND_R, RS_ENABLE, PART_P0,
```
- Type conversion (e.g., F32 → FP8_E4M3).
- `PART_P0/P1/P2/P3`: places output bytes at different positions within each B32 slot.
- `ROUND_R`: round to nearest. `RS_ENABLE`: enable rounding stochastically.

### VINTLV (Vector Interleave)
```
vintlv(dst_even, dst_odd, src0, src1)
```
- Interleaves two source registers:
  - `dst_even[2k] = src0[k]`, `dst_even[2k+1] = src1[k]` for k in [0, 31]
  - `dst_odd[2k] = src0[32+k]`, `dst_odd[2k+1] = src1[32+k]` for k in [0, 31]
- When `src0 = src1 = scaling`: each scaling value is duplicated into adjacent positions. Groups 0-31 go to dst_even, groups 32-63 go to dst_odd.

### VCGMAX (Vector Column-Group Max)
```
RV_VCGMAX  Vd[0], Vn[0], Pg[1],
```
- Reduces groups of elements to their maximum.
- Used in AbsReduceMax for per-group max computation.

### VBR (Vector Broadcast Immediate)
```
vbr(vb32_exp_mask, 0x7F800000);
```
- Broadcasts a 32-bit immediate to all lanes.
- Used to create constant vectors (exponent mask, NaN sentinel, etc.).

---

## Loop Control (VLOOP)

```
RV_VLOOPv2  Sn[17]=0x3E, Sn2[18]=0x0, instr_num: 8, layer: 0001, last: 1,
```

- `Sn[17]=0x3E` = 62 → loop count (0-based, so 62 means 63 iterations? Check: this is the loop limit).
- `instr_num: 8` = number of instructions in the loop body.
- `last: 1` = this is the last (or only) loop layer.

After the VLOOP header, address register updates are logged:
```
LOOP iteration update A0: 0x0, Ireg[1]: 0, Sreg[2]: 0x20  |  
LOOP iteration update A1: 0x0, Ireg[1]: 0, Sreg[6]: 0x200  |
LOOP iteration update A2: 0x0, Ireg[1]: 0, Sreg[12]: 0x80  |
LOOP iteration update A3: 0x0, Ireg[1]: 0, Sreg[8]: 0x40  |
```

- `Am: 0x0` = current value of address register Am.
- `Sreg[N]: 0xVAL` = stride added to Am each iteration.
- Track Am values across iterations to verify addressing: Am_next = Am_current + Sreg.

---

## Memory Barrier

```
RV_SMEM_BAR  type: VST_VLD
```
- `mem_bar(VST_VLD)` ensures all preceding VST completes before the next VLD.
- Appears between ExtractB8ExponentAndScaling and CalcQuantizedFP8Values phases.

---

## Quick Decode Table: Hex to Float

Common hex values seen in rvec_pv.dump:

| Hex          | Float / Meaning |
|--------------|-----------------|
| `3f800000`   | 1.0             |
| `40000000`   | 2.0             |
| `41100000`   | 9.0             |
| `42800000`   | 64.0            |
| `7f800000`   | +Infinity (or subnorm clamp sentinel) |
| `ff800000`   | -Infinity       |
| `7fc00000`   | NaN             |
| `00000000`   | 0.0 (or zeroed lane) |
| `000000ff`   | 255 as uint32 (NaN exponent sentinel) |
| `000000fe`   | 254 as uint32 (exp_max for scaling) |
| `00000008`   | 8 as uint32 (e4m3 max exponent) |

---

## Distribution Mode Summary

| Mode        | Direction | Packing | Bytes per VL | Use Case |
|-------------|-----------|---------|-------------|----------|
| NORM / NORM_B32 | Store | None (B32→B32) | 256 | General float store |
| NORM_B8     | Store     | None (B8→B8) | 256 | Byte-level store |
| PK4_B32     | Store     | 4:1 (B32→B8) | 16 | E8M0 exponent pack |
| PK_B32      | Store     | 2:1 (B32→B16) | 128 | FP8 output pack |
| E2B_B32     | Load      | 1:4 (B8→B32) | 64 source bytes → 256 dest | Scaling expand |
| E2B_B16     | Load      | 1:2 (B8→B16) | 128 source bytes → 256 dest | BF16 scaling expand |
| BRC_B32     | Load      | 1:64 broadcast | 4 source bytes → 256 dest | Per-group broadcast |
| DINTLV_B32  | Load      | De-interleave | 512 → 2×256 | Even/odd split |
| DINTLV_B16  | Load      | De-interleave | 512 → 2×256 | BF16 even/odd split |

---

## Cube (AIC) Instructions

Cube instructions appear in `core0.cubecore0.instr_popped_log.dump` and `core0.cubecore0.instr_log.dump`. They operate on the L0A/L0B/L0C memory hierarchy.

### MMAD (Matrix Multiply-Add)
The core cube operation. Reads from L0A (left operand) and L0B (right operand), accumulates into L0C.
- Fractal size: 16×16 for fp16 (= 512 bytes per fractal)
- 26-stage pipeline (`cube_stage_num = 26`)
- 256 processing elements (`cube_spec_npe = 256`)

### MTE1 Instructions
MTE1 transfers data from L1 to L0A/L0B. Only available on AIC (`veccore_ue_mte1 = []`).
- L1→L0A bandwidth: 256 B/cyc
- L1→L0B bandwidth: 256 B/cyc
- L1→L0C bandwidth: 64 B/cyc (for bias terms)

### FIXP Instructions
FIXP reads from L0C and converts from NZ (fractal) to ND (row-major) format, writing to OUT, L1, or UB.
- Read bandwidth from L0C: 512 B/cyc
- Write bandwidth to L1/UB/OUT: 128 B/cyc each
- Head latency: 3 cycles
- UB write increment latency: 7 cycles
- OUT write increment latency: 4 cycles
- Instruction FIFO depth: 4

### CCU (Command/Control Unit)
Schedules instructions to the cube pipeline. Queue depths from config:
- AIC issue queue: 16 entries
- MTE1 issue queue: 32 entries
- FIXP issue queue: 32 entries
- AIC MTE2 issue queue: 16 entries
- AIC MTE3 issue queue: 32 entries

---

## EXU Sub-Unit Classification

LNEXP instructions (VEXP, VDIV, VLOG, VSQRT, VRECIP) are part of the **EXU**, NOT the SFU. They run on the LNEXP sub-unit inside EXU0 or EXU1 and are fully pipelined (throughput=1).

The **SFU** is a completely separate execution unit with its own cycle counter (`sfu_busy_cycle`). SFU handles: VBS32, VNCHWCONV, VMS4, UB-to-UB copy. SFU shares the dispatch path with EXU but does NOT affect EXU/LSU/GSU throughput or latency.
