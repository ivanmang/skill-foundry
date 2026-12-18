# Hexagon vs TPC VLIW Scheduling: Deep Architecture Analysis

Detailed comparison of Qualcomm Hexagon DSP and Habana TPC VLIW architectures, focusing on slot details, ISA, latency handling, forwarding, and synchronization.

---

## 1. Architecture Overview

### 1.1 Hexagon V60+ Architecture

```
┌───────────────────────────────────────────────────────────────────────────┐
│                         SCALAR SLOTS (4-wide)                             │
├─────────────┬─────────────┬─────────────┬─────────────┬───────────────────┤
│   SLOT0     │   SLOT1     │   SLOT2     │   SLOT3     │   SLOT_ENDLOOP    │
│ LD/ST/ALU32 │ LD/ST/ALU32 │ XTYPE/ALU32 │ XTYPE/ALU32 │   (2-bit encode)  │
│ MEMOP/NV    │             │ J/JR        │ J/CR        │                   │
│ SYSTEM      │             │             │             │                   │
├─────────────┴─────────────┴─────────────┴─────────────┴───────────────────┤
│                         HVX SLOTS (6 pipelines)                           │
├──────────┬──────────┬──────────┬──────────┬──────────┬────────────────────┤
│ CVI_LD   │ CVI_MPY0 │ CVI_MPY1 │CVI_SHIFT │CVI_XLANE │ CVI_ST             │
│ Vector   │ Vector   │ Vector   │ Vector   │ Vector   │ Vector             │
│ Load     │ Multiply │ Multiply │ Shift    │ CrossLane│ Store              │
│ (S0-1)   │ (S2-3)   │ (S2-3)   │ (S0-3)   │ (S0-3)   │ (S0)               │
└──────────┴──────────┴──────────┴──────────┴──────────┴────────────────────┘
```

### 1.2 TPC (Tensor Processing Core) Architecture

```
┌───────────────────────────────────────────────────────────────────────────┐
│                         TPC VLIW (4-wide)                                 │
├─────────────┬─────────────┬─────────────┬─────────────────────────────────┤
│    LOAD     │     SPU     │     VPU     │    STORE                        │
│  Tensor LD  │  Scalar     │  Vector     │  Tensor ST                      │
│  LD_TNSR    │  ADD/MUL    │  VADD/VMUL  │  ST_TNSR                        │
│  LD_G       │  CMP/MOV    │  MAC/FMA    │  ST_G                           │
│  LD_L       │  LOOP ctrl  │  LOOKUP     │  ST_L                           │
└─────────────┴─────────────┴─────────────┴─────────────────────────────────┘

Pipeline stages: D1 → D2 → E1 → E2 → E3 → E4 → E5 → E6
                 (Decode)    (Execute stages)
```

---

## 2. Slot Details & ISA

### 2.1 Hexagon Scalar Slots

| Slot | Instruction Classes | Key Instructions |
|------|---------------------|------------------|
| **SLOT0** | LD, ST, ALU32, MEMOP, NV, SYSTEM | `memw`, `memd`, `memop_*`, `dcfetch` |
| **SLOT1** | LD, ST, ALU32 | `memw`, `memd`, basic ALU |
| **SLOT2** | XTYPE, ALU32, J, JR | `mpy`, `mpyu`, `asl`, `asr`, `jump` |
| **SLOT3** | XTYPE, ALU32, J, CR | `mpy`, control regs, `loop0/1` |

**XTYPE** = Extended arithmetic (64-bit ops, multiply, shift)
**NV** = New-value (same-cycle forwarding)
**MEMOP** = Read-modify-write atomic ops

### 2.2 Hexagon HVX Slots

| Slot | Pipeline | Key Instructions |
|------|----------|------------------|
| **CVI_LD** | Vector Load | `vmem`, `vmemu`, `vmem:nt` |
| **CVI_MPY0/1** | Vector Multiply | `vmpy`, `vmpyi`, `vdmpy` |
| **CVI_SHIFT** | Vector Shift | `vasl`, `vasr`, `vlsr` |
| **CVI_XLANE** | Cross-Lane | `vdeal`, `vshuff`, `vror` |
| **CVI_ST** | Vector Store | `vmem`, `if (Qv) vmem` |

### 2.3 TPC ISA Categories

| Slot | Category | Key Instructions | Latency (Gaudi2) |
|------|----------|------------------|------------------|
| **LOAD** | Tensor load | `LD_TNSR`, `LD_G`, `LD_L` | 4-8 cycles |
| **SPU** | Scalar ops | `ADD`, `MUL`, `CMP`, `MOV`, `SET_INDX` | 1-5 cycles |
| **VPU** | Vector ops | `ADD`, `MUL`, `MAC`, `LOOKUP`, `CONVERT` | 3-5 cycles |
| **STORE** | Tensor store | `ST_TNSR`, `ST_G`, `ST_L` | 4-6 cycles |

---

## 3. Latency Model

### 3.1 Hexagon: Deterministic Base Latencies

```cpp
// From HexagonSchedule.td
def HexagonModelV60 : SchedMachineModel {
  let IssueWidth = 4;
  let LoadLatency = 1;  // Base load latency
  let CompleteModel = 0;
}
```

**Typical latencies:**
| Instruction Class | Latency | Notes |
|-------------------|---------|-------|
| ALU32 | 1 cycle | Can forward same cycle |
| XTYPE (multiply) | 3 cycles | 32×32→64 |
| Load (L1 hit) | 1-2 cycles | With .cur = 0 cycles |
| Load (L2) | ~10 cycles | Variable |
| HVX vector op | 1-2 cycles | Per-element |
| HVX load | 2-3 cycles | With .cur = 0 |

### 3.2 TPC: Pipeline Stage-Based Latencies

```cpp
// From latenciesGen4.cpp (Gaudi2)
sopDB[e_sop_load_a]          = e_stage_e3;   // 3 cycles
sopDB[e_sop_spu_a]           = e_stage_e3;   // 3 cycles  
sopDB[e_sop_spu_c]           = e_stage_e4;   // 4 cycles (MAC accumulate)
sopDB[e_sop_vpu_a]           = e_stage_e3;   // 3 cycles
sopDB[e_sop_vpu_c]           = e_stage_e4;   // 4 cycles
sopDB[e_sop_store_a]         = e_stage_e6;   // 6 cycles
```

**TPC Pipeline Stages:**
```
D1 → D2 → E1 → E2 → E3 → E4 → E5 → E6
│    │    │    │    │    │    │    │
│    │    │    │    │    │    │    └── Store complete
│    │    │    │    │    │    └────── DST write (long ops)
│    │    │    │    │    └────────── MAC accumulate ready
│    │    │    │    └──────────────── Basic ALU result
│    │    │    └───────────────────── Predicate ready
│    │    └─────────────────────────── Operand bypass (IRF)
│    └──────────────────────────────── Operand read (SRF)
└────────────────────────────────────── Instruction decode
```

---

## 4. Non-Deterministic Latencies & Hazards

### 4.1 Hexagon: Bank Conflicts (Runtime)

**Problem:** SRAM banking causes variable latency on concurrent loads.

```cpp
// From HexagonSubtarget.cpp - BankConflictMutation
void HexagonSubtarget::BankConflictMutation::apply(ScheduleDAGInstrs *DAG) {
  for (unsigned i = 0; i < DAG->SUnits.size(); ++i) {
    SUnit &S0 = DAG->SUnits[i];
    MachineInstr &L0 = *S0.getInstr();
    
    // Get base and offset
    MachineOperand *BaseOp0 = HII.getBaseAndOffset(L0, Offset0, Size0);
    
    for (unsigned j = i+1; j < min(i+32, e); ++j) {
      SUnit &S1 = DAG->SUnits[j];
      MachineOperand *BaseOp1 = HII.getBaseAndOffset(L1, Offset1, Size1);
      
      // Same base register?
      if (BaseOp0->getReg() != BaseOp1->getReg())
        continue;
        
      // CHECK BITS 3-4: Bank selection bits (8 banks × 8 bytes = 64B line)
      // If same → potential bank conflict!
      if (((Offset0 ^ Offset1) & 0x18) != 0)
        continue;  // Different banks, OK
        
      // CONFLICT: Add artificial edge with latency
      SDep A(&S0, SDep::Artificial);
      A.setLatency(1);  // Force 1 cycle separation
      S1.addPred(A, true);
    }
  }
}
```

**Example:**
```
Offset0 = 0x00  → bits 3-4 = 0b00 → Bank 0
Offset1 = 0x40  → bits 3-4 = 0b00 → Bank 0  ← CONFLICT!
Offset2 = 0x08  → bits 3-4 = 0b01 → Bank 1  ← OK (different bank)
```

### 4.2 TPC: Static Hazard Rules

TPC uses **compile-time rules** instead of runtime analysis:

```cpp
// From TPCLatencyResolver.cpp
int TPCLatencyResolver::getRequiredDistance(const MachineInstr& DefMI,
                                            const MachineInstr& UseMI, ...) {
  // RULE 1: LD_TNSR cannot be exactly 4 cycles after ST_TNSR
  if (useHasLdTnsr && defHasStTnsr && curDistance == 4)
    alatency = std::max(alatency, 5);  // Force 5-cycle gap
    
  // RULE 2: LOOKUP needs 2 NOP gap (pipeline bubble)
  if (isLookupC(UMI) && isStoreInst(DMI))
    hasGaudi2StlvLookupRestrict = true;
    
  // RULE 3: FP MAC/MUL WAW hazard
  if (isFpMacOrMul(DefMI) && isFpMacOrMul(UseMI))
    // Specific pipeline conflict handling
}
```

**Key TPC Hazards:**
| Hazard | Condition | Workaround |
|--------|-----------|------------|
| LD_TNSR after ST_TNSR | Exactly 4 cycles apart | Insert NOP or reschedule |
| LOOKUP after ST_L_V | 2-3 cycle gap required | Insert NOPs |
| FP MAC/MUL WAW | Back-to-back same dest | Interleave other ops |

---

## 5. Forwarding & Zero-Latency

### 5.1 Hexagon .new/.cur Forwarding

**Unique Hexagon feature:** Same-cycle result forwarding within a packet.

```asm
// .new store - load result used in same cycle
{ r0 = memw(r1)           // Load
  memw(r2) = r0.new }     // Store uses load result THIS CYCLE

// .cur load - HVX zero-latency use
{ v0 = vmem(r0)           // HVX load
  v1 = vadd(v0.cur, v2) } // Use load result THIS CYCLE
```

**Compiler must verify forwarding is legal:**
```cpp
// From HexagonVLIWPacketizer.cpp
if (DepType == SDep::Data) {
  if (canPromoteToDotNew(I, SUJ, DepReg, II, RC)) {
    if (promoteToDotNew(I, DepType, II, RC)) {
      PromotedToDotNew = true;
      continue;  // Dependency eliminated!
    }
  }
}

// Check for .cur promotion
if (canPromoteToDotCur(J, SUJ, DepReg, II, RC))
  if (promoteToDotCur(J, DepType, II, RC))
    continue;  // Zero-latency!
```

### 5.2 TPC: No Same-Cycle Forwarding

TPC has **no .new/.cur equivalent**. All results follow pipeline stages:

```cpp
// TPC operand read stages (Gaudi2)
SRC_A: stage D2 (cycle 2)
SRC_B: stage D2 (cycle 2)
SRC_C: stage E1 (cycle 3) - for accumulator
DST:   stage E3-E5 (cycles 5-7) depending on op

// No bypass for same-cycle use
// Must wait for result to reach destination stage
```

---

## 6. DAG Mutation Examples

### 6.1 Hexagon: HVXMemLatencyMutation

**Problem:** HVX Load→Load or Store→Store cannot be in same packet.

```cpp
// From HexagonSubtarget.cpp
void HexagonSubtarget::HVXMemLatencyMutation::apply(ScheduleDAGInstrs *DAG) {
  for (SUnit &SU : DAG->SUnits) {
    MachineInstr &MI1 = *SU.getInstr();
    
    // Only HVX memory ops
    if (!QII->isHVXVec(MI1) || !(MI1.mayStore() || MI1.mayLoad()))
      continue;
      
    for (SDep &SI : SU.Succs) {
      if (SI.getKind() != SDep::Order || SI.getLatency() != 0)
        continue;
        
      MachineInstr &MI2 = *SI.getSUnit()->getInstr();
      if (!QII->isHVXVec(MI2))
        continue;
        
      // Two HVX loads or two HVX stores → add latency
      if ((IsStoreMI1 && MI2.mayStore()) || (IsLoadMI1 && MI2.mayLoad())) {
        SI.setLatency(1);        // Force separation
        SU.setHeightDirty();
        
        // Update reverse edge too
        for (SDep &PI : SI.getSUnit()->Preds) {
          if (PI.getSUnit() != &SU)
            continue;
          PI.setLatency(1);
          SI.getSUnit()->setDepthDirty();
        }
      }
    }
  }
}
```

**Before mutation:**
```
vmem(r0) ─── Order(lat=0) ───► vmem(r1)
```

**After mutation:**
```
vmem(r0) ─── Order(lat=1) ───► vmem(r1)
         │                     │
         └── Cannot be same cycle
```

### 6.2 Runtime Offset Analysis Example

```cpp
// Hexagon BankConflictMutation - concrete example

// Input code:
//   r0 = memw(r10 + #0)    // offset 0x00
//   r1 = memw(r10 + #64)   // offset 0x40
//   r2 = memw(r10 + #8)    // offset 0x08

// Analysis:
Offset0 = 0x00 → (0x00 & 0x18) = 0x00 → bank bits = 0b00
Offset1 = 0x40 → (0x40 & 0x18) = 0x00 → bank bits = 0b00  // SAME!
Offset2 = 0x08 → (0x08 & 0x18) = 0x08 → bank bits = 0b01  // Different

// XOR check:
(Offset0 ^ Offset1) & 0x18 = (0x00 ^ 0x40) & 0x18 = 0x40 & 0x18 = 0x00
// Result is 0 → CONFLICT between load 0 and load 1!

(Offset0 ^ Offset2) & 0x18 = (0x00 ^ 0x08) & 0x18 = 0x08 & 0x18 = 0x08
// Result is non-zero → No conflict

// Mutation adds edge:
load0 ─── Artificial(lat=1) ───► load1
```

---

## 7. Synchronization Mechanisms

### 7.1 Hexagon Packet Barriers

```asm
// Packet boundary is implicit barrier
{ r0 = memw(r1)
  r2 = add(r3, r4) }    // All complete before next packet
barrier                   // Explicit memory barrier
{ r5 = memw(r6) }
```

**HW loop synchronization:**
```asm
loop0(#loop_start, #count)
loop_start:
  { ... }
  { ... }
  :endloop0                // Implicit sync at loop end
```

### 7.2 TPC Event-Based Sync

```cpp
// TPC-C pseudo-code
void kernel() {
    // LOAD slot issues tensor load
    LD_TNSR(dst_local, src_global);
    
    // Set event when load completes
    SET_EVENT(EVENT_0);
    
    // VPU waits for event
    WAIT_EVENT(EVENT_0);
    
    // Now safe to use data
    VADD(result, dst_local, operand);
    
    // Store waits for compute
    SET_EVENT(EVENT_1);
    WAIT_EVENT(EVENT_1);
    ST_TNSR(dst_global, result);
}
```

**TPC also uses LOOP with implicit barriers:**
```cpp
LOOP_START:
  LD_TNSR ...
  VADD ...
  ST_TNSR ...
LOOP_END     // Implicit barrier - all ops complete before next iteration
```

---

## 8. Interdependency Summary

### 8.1 Hexagon Dependencies

| Dependency Type | Example | Latency Change |
|-----------------|---------|----------------|
| **RAW (data)** | `r0 = load; r1 = add(r0, r2)` | Normal latency |
| **RAW with .new** | `r0 = load; mem = r0.new` | **0 cycles** |
| **RAW with .cur** | `v0 = vmem; v1 = vadd(v0.cur)` | **0 cycles** |
| **WAW** | `r0 = ...; r0 = ...` | Must serialize |
| **Bank conflict** | Same bank bits in offset | **+1 cycle** |
| **HVX mem-mem** | `vmem; vmem` | **+1 cycle** |

### 8.2 TPC Dependencies

| Dependency Type | Example | Latency |
|-----------------|---------|---------|
| **RAW (SRF)** | SPU dest → SPU src | Stage E3-E5 (3-5 cycles) |
| **RAW (VRF)** | VPU dest → VPU src | Stage E3-E5 (3-5 cycles) |
| **LD_TNSR→ST_TNSR** | Load then store to tensor | ≠4 cycles (hazard) |
| **ST_L_V→LOOKUP** | Store before lookup | +2 NOP |
| **FP MAC WAW** | Back-to-back MAC | Interleave required |

---

## 9. Comparison Table

| Aspect | Hexagon | TPC |
|--------|---------|-----|
| **VLIW Width** | 4 scalar + 6 HVX | 4 fixed slots |
| **Bank Conflict** | Runtime DAG mutation | Not handled |
| **Zero-Latency Forward** | .new/.cur | None |
| **Hazard Handling** | DAG mutation + packetizer | Static rules + NOPs |
| **Sync Primitive** | Packet barrier, memory fence | Events, LOOP barrier |
| **Loop Construct** | Hardware loops (ENDLOOP) | LOOP/LOOPEND |
| **Latency Model** | Itinerary classes (tc_*) | Pipeline stage DB |
| **Non-Determinism** | Bank conflict, cache miss | Fixed static latencies |

---

## 10. Key Files Reference

### Hexagon
```
llvm/lib/Target/Hexagon/
├── HexagonScheduleV60.td      — Slot definitions, itineraries
├── HexagonSubtarget.cpp       — DAG mutations (bank conflict, HVX)
├── HexagonVLIWPacketizer.cpp  — .new/.cur promotion
├── HexagonHazardRecognizer.cpp — Runtime hazard detection
└── HexagonDepIIC*.td          — Timing classes (tc_*)
```

### TPC
```
llvm/lib/Target/TPC/
├── latenciesGen*.cpp          — Per-generation latency tables
├── TPCLatencyResolver.cpp     — Static hazard rules
├── TPCMachineScheduler.cpp    — Scheduling cost function
└── TPCVLIWPacketizer.cpp      — Bundle formation
```
