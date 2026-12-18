# Hexagon V73 HVX Compilation: Pass-by-Pass IR Analysis

Complete analysis of LLVM passes for Hexagon V73 with HVX vectorization, showing scheduling, latency estimation, loop pipelining, and packetization.

---

## 1. Compilation Pipeline Overview

```
C Source
    ↓
Clang Frontend → LLVM IR
    ↓
┌─────────────────────────────────────────────────────────────────┐
│ LLVM LLC Pipeline (hexagonv73 + hvx)                            │
├─────────────────────────────────────────────────────────────────┤
│ 1. hexagon-isel         │ DAG→DAG Pattern Instruction Selection │
│ 2. hexagon-vextract     │ Optimize vextract operations          │
│ 3. hexagon-loop-resched │ Loop Rescheduling                     │
│ 4. hexagon-split-double │ Split 64-bit registers                │
│ 5. hexagon-bit-simplify │ Bit manipulation simplification       │
│ 6. hexagon-constp       │ Constant propagation                  │
│ 7. hwloops              │ Hardware Loop conversion              │
│ 8. pipeliner            │ Modulo Software Pipelining            │
│ 9. machine-scheduler    │ Machine Instruction Scheduling        │
│ 10. greedy              │ Register Allocation                   │
│ 11. post-RA-sched       │ Post-RA Scheduling                    │
│ 12. hexagon-packetizer  │ VLIW Packet Formation                 │
├─────────────────────────────────────────────────────────────────┤
│ Output: Assembly with VLIW bundles                              │
└─────────────────────────────────────────────────────────────────┘
```

---

## 2. Example: Element-wise Add (HVX Vectorized)

### 2.1 C Source → LLVM IR

```c
void eltwise_add(float* dst, const float* a, const float* b, int n) {
    for (int i = 0; i < n; i++) {
        dst[i] = a[i] + b[i];
    }
}
```

**LLVM IR (after vectorization):**
```llvm
; Vectorized to <32 x float> - 128 bytes = 1 HVX register
vector.body:
  %index = phi i64 [ 0, %entry ], [ %index.next, %vector.body ]
  %a.ptr = getelementptr float, ptr %a, i64 %index
  %vec.a = load <32 x float>, ptr %a.ptr, align 4    ; 128B load
  %b.ptr = getelementptr float, ptr %b, i64 %index
  %vec.b = load <32 x float>, ptr %b.ptr, align 4    ; 128B load
  %vec.sum = fadd <32 x float> %vec.a, %vec.b        ; 32-wide add
  %dst.ptr = getelementptr float, ptr %dst, i64 %index
  store <32 x float> %vec.sum, ptr %dst.ptr, align 4 ; 128B store
  %index.next = add i64 %index, 32
  br ...
```

---

### 2.2 Pass 1: Instruction Selection (hexagon-isel)

**Command:**
```bash
llc -mtriple=hexagon -mcpu=hexagonv73 -mattr=+hvxv73,+hvx-length128b \
    -print-after=hexagon-isel eltwise_v73.ll
```

**IR → Machine Instructions:**

| LLVM IR | Hexagon MachineInstr | Notes |
|---------|----------------------|-------|
| `load <32 x float>` | `V6_vL32Ub_ai %r, 0` | Unaligned 128B vector load |
| `fadd <32 x float>` | `V6_vadd_sf %v1, %v2` | Vector FP add (QF32 output) |
| `store <32 x float>` | `V6_vS32Ub_ai %r, 0, %v` | Unaligned 128B vector store |

**Machine IR after isel:**
```
bb.3 (vector loop):
  %69:hvxvr = V6_vL32Ub_ai %23:intregs, 0   ; v69 = load a[]
  %70:hvxvr = V6_vL32Ub_ai %24:intregs, 0   ; v70 = load b[]
  %74:hvxvr = V6_vadd_sf %69:hvxvr, %70:hvxvr  ; v74 = a + b (QF32)
  %75:hvxvr = V6_vconv_sf_qf32 %74:hvxvr    ; convert QF32 → float
  V6_vS32Ub_ai %22:intregs, 0, %75:hvxvr    ; store dst[]
```

**Key instruction mapping:**
- `V6_vL32Ub_ai` — Vector Load Unaligned Byte-aligned, Address Immediate
- `V6_vadd_sf` — Vector Add Single Float (outputs QF32 format)
- `V6_vconv_sf_qf32` — Convert QF32 to Single Float
- `V6_vS32Ub_ai` — Vector Store Unaligned

---

### 2.3 Pass 2: Hardware Loops (hwloops)

**Transforms counted loops into hardware loops:**

```
Before:
  %cmp = icmp slt i32 %i, %n
  br i1 %cmp, label %loop, label %exit

After:
  J2_loop0r %bb.loop, %count   ; Setup: LC0 = count, SA0 = loop addr
  ...
  ENDLOOP0 %bb.loop            ; Decrement LC0, branch if non-zero
```

**Machine IR:**
```
bb.4:
  J2_loop0r %bb.5, %115:intregs, implicit-def $lc0, implicit-def $sa0
  
bb.5 (vector loop body):
  ; ... loop body ...
  ENDLOOP0 %bb.5, implicit-def $pc, implicit-def $lc0, implicit $sa0, implicit $lc0
```

**Benefits:**
- Zero-overhead looping (no branch instruction overhead)
- Loop counter in dedicated hardware register (`LC0`)
- Start address in `SA0` — no branch target fetch

---

### 2.4 Pass 3: Modulo Software Pipelining (pipeliner)

**Purpose:** Overlap loop iterations by "skewing" operations.

**Before pipelining:**
```
Iteration 0: [load_a₀, load_b₀, add₀, conv₀, store₀]
Iteration 1: [load_a₁, load_b₁, add₁, conv₁, store₁]
Iteration 2: [load_a₂, load_b₂, add₂, conv₂, store₂]
```

**After pipelining (conceptual):**
```
Prologue:  [load_a₀, load_b₀]
           [load_a₁, load_b₁, add₀]
Kernel:    [load_a₂, load_b₂, add₁, conv₀, store₀]  ← Steady state
           [load_a₃, load_b₃, add₂, conv₁, store₁]
Epilogue:  [add₃, conv₂, store₂]
           [conv₃, store₃]
```

**Machine IR shows the pipelined kernel:**
```
bb.13 (pipelined kernel):
  %93:hvxvr = PHI %76:hvxvr, %bb.12, %85:hvxvr, %bb.13  ; load from prev iter
  %94:hvxvr = PHI %77:hvxvr, %bb.12, %87:hvxvr, %bb.13
  %95:hvxvr = PHI %75:hvxvr, %bb.12, %86:hvxvr, %bb.13  ; result from 2 iters ago
  
  %81:hvxvr = V6_vadd_sf %93:hvxvr, %94:hvxvr          ; compute this iter
  %85:hvxvr = V6_vL32Ub_ai %88:intregs, 0              ; load for next iter
  %86:hvxvr = V6_vconv_sf_qf32 %81:hvxvr               ; convert this iter
  %87:hvxvr = V6_vL32Ub_ai %89:intregs, 0              ; load for next iter
  V6_vS32Ub_ai %92:intregs, 0, %95:hvxvr               ; store from 2 iters ago
```

**PHI nodes show iteration skew:**
- `%93` = load from previous iteration
- `%95` = converted result from 2 iterations ago (being stored now)

---

### 2.5 Pass 4: Machine Instruction Scheduler (machine-scheduler)

**Purpose:** Reorder instructions to minimize latency stalls while respecting dependencies.

**Hexagon V73 Latencies:**

| Instruction | Latency | Resource |
|-------------|---------|----------|
| `V6_vL32Ub_ai` (vector load) | 3 cycles | CVI_LD |
| `V6_vadd_sf` (vector add) | 2 cycles | CVI_VA |
| `V6_vconv_sf_qf32` | 2 cycles | CVI_VS |
| `V6_vS32Ub_ai` (vector store) | 1 cycle | CVI_ST |
| `A2_addi` (int add) | 1 cycle | SLOT0-3 |
| `L2_loadri_pi` (scalar load+incr) | 2 cycles | SLOT0-1 |

**Scheduling decisions:**

```
Original order (as written):
  1. V6_vL32Ub_ai %a.ptr  ; load a[]     (3 cycle latency)
  2. V6_vL32Ub_ai %b.ptr  ; load b[]     (3 cycle latency)  
  3. V6_vadd_sf           ; add (needs 1,2 ready - must wait!)
  4. V6_vconv_sf_qf32     ; convert
  5. V6_vS32Ub_ai         ; store

Scheduled order (interleaved for latency hiding):
  1. V6_vL32Ub_ai %a.ptr  ; cycle 0: issue load a[]
  2. V6_vL32Ub_ai %b.ptr  ; cycle 0: issue load b[] (parallel)
  3. A2_addi ptr, 128     ; cycle 1: pointer math (fills latency)
  4. A2_addi ptr, 128     ; cycle 1: more pointer math
  5. A2_tfr               ; cycle 2: register move
  6. V6_vadd_sf           ; cycle 3: loads ready, can add
  7. V6_vL32Ub_ai (next)  ; cycle 3: start next iter loads
  8. V6_vconv_sf_qf32     ; cycle 4-5: convert
  9. V6_vS32Ub_ai         ; cycle 6: store
```

**Machine IR after scheduling:**
```
bb.5 (scheduled):
  renamable $v3 = V6_vadd_sf killed $v0, killed $v1       ; use prev loads
  V6_vS32Ub_ai killed $r9, 0, killed $v2                  ; store prev result
  $r9 = A2_tfr killed $r5                                  ; pointer update
  renamable $v0 = V6_vL32Ub_ai $r8, 0                     ; load next a[]
  $r5 = A2_tfr $r6                                         ; pointer update  
  renamable $r8 = A2_addi killed $r8, 128                 ; a_ptr += 128
  renamable $v1 = V6_vL32Ub_ai $r7, 0                     ; load next b[]
  renamable $r7 = A2_addi killed $r7, 128                 ; b_ptr += 128
  renamable $r6 = A2_addi killed $r6, 128                 ; dst_ptr += 128
  renamable $v2 = V6_vconv_sf_qf32 killed $v3             ; convert for next
  ENDLOOP0 %bb.5
```

---

### 2.6 Pass 5: Register Allocation (greedy)

**Assigns physical registers to virtual registers:**

| Virtual | Physical | Type |
|---------|----------|------|
| `%69:hvxvr` | `$v0` | HVX Vector (1024 bits) |
| `%70:hvxvr` | `$v1` | HVX Vector |
| `%74:hvxvr` | `$v2` | HVX Vector |
| `%22:intregs` | `$r0` | General Purpose (32 bits) |
| `%23:intregs` | `$r1` | General Purpose |

**Register pressure:** V73 has 32 HVX vector registers (`$v0-$v31`)

---

### 2.7 Pass 6: Post-RA Scheduling (post-RA-sched)

**Final scheduling after register allocation (may reorder slightly):**

```
bb.5 (post-RA):
  $v3 = V6_vadd_sf killed $v0, killed $v1
  V6_vS32Ub_ai killed $r9, 0, killed $v2
  $r9 = A2_tfr killed $r5
  $v0 = V6_vL32Ub_ai $r8, 0
  $r5 = A2_tfr $r6
  $r8 = A2_addi killed $r8, 128
  $v1 = V6_vL32Ub_ai $r7, 0
  $r7 = A2_addi killed $r7, 128
  $r6 = A2_addi killed $r6, 128
  $v2 = V6_vconv_sf_qf32 killed $v3
  ENDLOOP0 %bb.5
```

---

### 2.8 Pass 7: Packetizer (hexagon-packetizer)

**Groups instructions into VLIW packets (bundles).**

**Packet formation rules:**
1. Max 4 scalar slots (SLOT0-3)
2. HVX slots: CVI_LD, CVI_ST, CVI_VA/VS/VP, CVI_MPY
3. Resource conflicts prevent bundling
4. Data dependencies may force serialization

**Final bundles for vector loop:**

```
bb.5 (packetized):
  ; PACKET 1: Add + Store + Transfer
  BUNDLE {
    $v3 = V6_vadd_sf killed $v0, killed $v1    ; CVI_VA
    V6_vS32Ub_ai killed $r9, 0, killed $v2     ; CVI_ST  
    $r9 = A2_tfr killed $r5                    ; SLOT2
  }
  
  ; PACKET 2: Load + Transfer + Increment
  BUNDLE {
    $v0 = V6_vL32Ub_ai $r8, 0                  ; CVI_LD
    $r5 = A2_tfr $r6                           ; SLOT2
    $r8 = A2_addi $r8, 128                     ; SLOT3
  }
  
  ; PACKET 3: Load + Increment + Increment
  BUNDLE {
    $v1 = V6_vL32Ub_ai $r7, 0                  ; CVI_LD
    $r7 = A2_addi $r7, 128                     ; SLOT2
    $r6 = A2_addi $r6, 128                     ; SLOT3
  }
  
  ; PACKET 4: Convert + Loop control
  BUNDLE {
    $v2 = V6_vconv_sf_qf32 killed $v3          ; CVI_VS
    ENDLOOP0 %bb.5                             ; SLOT_ENDLOOP
  }
```

---

## 3. Slot Mapping Details

### 3.1 Scalar Slots (SLOT0-3)

| Slot | Instructions | Example |
|------|--------------|---------|
| SLOT0 | LD, ST, ALU32, MEMOP, NV | `L2_loadri_io`, `S2_storeri_io` |
| SLOT1 | LD, ST, ALU32 | `L2_loadri_io`, `A2_addi` |
| SLOT2 | XTYPE, ALU32, J, JR | `S2_lsr_i_r`, `A2_addi`, `J2_jump` |
| SLOT3 | XTYPE, ALU32, J, CR | `A2_addi`, `C2_cmpgti` |

### 3.2 HVX Slots

| Slot | Pipeline | Instructions |
|------|----------|--------------|
| CVI_LD | Vector Load | `V6_vL32b_ai`, `V6_vL32Ub_ai` |
| CVI_ST | Vector Store | `V6_vS32b_ai`, `V6_vS32Ub_ai` |
| CVI_VA | Vector ALU | `V6_vadd_sf`, `V6_vsub_sf`, `V6_vmax_sf` |
| CVI_VS | Vector Shift | `V6_vconv_sf_qf32`, `V6_vasl` |
| CVI_MPY0/1 | Vector Multiply | `V6_vmpy_sf_sf` |
| CVI_XLANE | Cross-Lane | `V6_vdeal`, `V6_vshuff` |

### 3.3 Packet Slot Usage Example

```
Packet 1:
┌────────────┬────────────┬────────────┬────────────┐
│   SLOT0    │   SLOT1    │   SLOT2    │   SLOT3    │
│     -      │     -      │  A2_tfr    │     -      │
└────────────┴────────────┴────────────┴────────────┘
┌────────────┬────────────┐
│  CVI_VA    │  CVI_ST    │
│ V6_vadd_sf │V6_vS32Ub_ai│
└────────────┴────────────┘
```

---

## 4. Latency-Driven Scheduling Example

### 4.1 Dependency DAG (Conceptual)

```
load_a ────────┐
               ├──► vadd ──► vconv ──► store
load_b ────────┘
  │
  └──────────────────────────────────► [3 cycle latency]
```

### 4.2 Schedule with Latency Hiding

```
Cycle 0: load_a, load_b        (issue both loads)
Cycle 1: addi, addi            (fill with ptr math)
Cycle 2: tfr                   (fill with reg move)
Cycle 3: vadd                  (loads ready at cycle 3)
Cycle 4: load_a', load_b'      (start next iteration)
Cycle 5: vconv                 (vadd result ready)
Cycle 6: store                 (vconv result ready)
```

**Throughput:** 32 floats / 4 packets = **8 floats/packet**

---

## 5. Loop Skewing in Detail

### 5.1 Unrolled Loop Without Skew

```
iter 0: L0, L0, A0, C0, S0
iter 1: L1, L1, A1, C1, S1
iter 2: L2, L2, A2, C2, S2
         └─ Wait for load latency each iteration
```

### 5.2 Skewed Loop (Software Pipelining)

```
Prologue:
  pkt0: L0, L0          ; Start loading iter 0
  pkt1: L1, L1, A0      ; Load iter 1, compute iter 0
  
Kernel (steady state):
  pkt2: L2, L2, A1, C0, S(-1)  ; Load 2, compute 1, convert 0, store -1
  pkt3: L3, L3, A2, C1, S0     ; Load 3, compute 2, convert 1, store 0
  
Epilogue:
  pktN: A(n), C(n-1), S(n-2)   ; Drain pipeline
  pktN+1: C(n), S(n-1)
  pktN+2: S(n)
```

**Result:** Latency hidden by overlapping iterations!

---

## 6. Files on pto-b10

```
~/hexagon_ir_analysis/
├── eltwise_v73.ll         # LLVM IR with <32 x float>
├── eltwise_v73.s          # Final HVX assembly
├── reduce_v73_fast.ll     # Vectorized reduction  
└── reduce_v73_fast.s      # With tree reduction
```

**Commands to dump each pass:**
```bash
# All passes
llc -mtriple=hexagon -mcpu=hexagonv73 -mattr=+hvxv73,+hvx-length128b \
    -print-after-all input.ll -o /dev/null 2>&1

# Specific pass
llc ... -print-after=hexagon-packetizer ...
llc ... -print-after=machine-scheduler ...
llc ... -print-after=pipeliner ...

# List all passes
llc ... -print-after-all ... 2>&1 | grep "^# \*\*\*"
```

---

## 7. Key Pass Summary

| Pass | Purpose | Key Transformation |
|------|---------|-------------------|
| `hexagon-isel` | Instruction selection | LLVM IR → MachineInstr |
| `hwloops` | Hardware loops | Branch → ENDLOOP0 |
| `pipeliner` | Software pipelining | Loop skewing for latency hiding |
| `machine-scheduler` | Pre-RA scheduling | Reorder for ILP, hide latency |
| `greedy` | Register allocation | Virtual → Physical regs |
| `post-RA-sched` | Post-RA scheduling | Final reordering |
| `hexagon-packetizer` | VLIW bundling | Group into packets |
