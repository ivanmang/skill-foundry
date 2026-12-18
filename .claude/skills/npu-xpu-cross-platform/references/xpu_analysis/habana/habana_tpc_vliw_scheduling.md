# Habana TPC LLVM VLIW Scheduling Analysis

A deep dive into the open-source TPC compiler's VLIW scheduling passes, comparing with Google TPU's closed-source LLO scheduling.

## Source Repository
- **URL**: https://github.com/HabanaAI/tpc_llvm
- **Target**: Habana Gaudi/Goya AI accelerators
- **Architecture**: 4-wide VLIW (LOAD, SPU, VPU, STORE slots)

---

## TPC Pass Pipeline (Scheduling-Related)

```
┌─────────────────────────────────────────────────────────────────┐
│                    Pre-RA Scheduling                             │
├─────────────────────────────────────────────────────────────────┤
│  1. TPCMachineScheduler (createTPCMachineScheduler)             │
│     - Custom MachineSchedStrategy with register pressure aware  │
│     - Iterative scheduling with rescheduling on pressure exceed │
│                                                                  │
│  2. TPCHardwareLoops (createTPCHardwareLoops)                   │
│     - Convert loops to hardware loop instructions               │
│                                                                  │
│  3. TPCSoftwareLoopPipelining (createTPCPipeliner)              │
│     - Software pipelining for innermost loops                   │
├─────────────────────────────────────────────────────────────────┤
│                    Register Allocation                           │
├─────────────────────────────────────────────────────────────────┤
│  4. RegAlloc (createRegAllocPass)                               │
│     - Standard LLVM register allocation                         │
├─────────────────────────────────────────────────────────────────┤
│                    Post-RA Scheduling                            │
├─────────────────────────────────────────────────────────────────┤
│  5. TPCPostMachineScheduler (createTPCPostMachineScheduler)     │
│     - Post-RA scheduling with hazard recognition                │
│                                                                  │
│  6. TPCPacketizer (createTPCPacketizer)                         │
│     - **KEY VLIW PASS**: Bundle instructions into VLIW packets  │
│     - Uses DFA-based resource tracking                          │
│                                                                  │
│  7. TPCLatencyResolver (createTPCLatencyResolver)               │
│     - Insert NOPs to resolve latency hazards                    │
│                                                                  │
│  8. TPCPipelineRegs (createTPCPipelineRegs)                     │
│     - Pipeline register allocation                              │
│                                                                  │
│  9. TPCInstrCompress (createTPCInstrCompress)                   │
│     - Instruction compression/encoding                          │
└─────────────────────────────────────────────────────────────────┘
```

---

## Key VLIW Scheduling Files

| File | Location | Purpose |
|------|----------|---------|
| **TPCVLIWPacketizer.cpp** | `llvm/lib/Target/TPC/` | **Main VLIW bundler** — packs instructions into 4-wide packets |
| **TPCMachineScheduler.cpp** | `llvm/lib/Target/TPC/` | Custom scheduler with register pressure tracking |
| **TPCHazardRecognizer.cpp** | `llvm/lib/Target/TPC/` | Detects scheduling hazards (resource conflicts, dependencies) |
| **TPCLatencyResolver.cpp** | `llvm/lib/Target/TPC/` | Post-packetization NOP insertion for latency |
| **TPCSoftwareLoopPipelining.cpp** | `llvm/lib/Target/TPC/` | Software pipelining for innermost loops |
| **latencies*.cpp** | `llvm/lib/Target/TPC/` | Per-generation latency tables (Gen1/2/3/4, Doron1) |

---

## TPCVLIWPacketizer — Deep Dive

### Architecture: 4-Wide VLIW

```
┌──────────┬──────────┬──────────┬──────────┐
│   LOAD   │   SPU    │   VPU    │  STORE   │
│  Slot    │  Slot    │  Slot    │  Slot    │
└──────────┴──────────┴──────────┴──────────┘
```

Each VLIW instruction can contain up to 4 operations:
- **LOAD**: Memory loads, MOV to vector regs
- **SPU**: Scalar Processing Unit operations
- **VPU**: Vector Processing Unit operations  
- **STORE**: Memory stores, index operations

### Key Functions

#### 1. `isLegalToPacketizeTogether(SUnit *SUI, SUnit *SUJ)`
Determines if two instructions can share a VLIW packet:

```cpp
bool TPCPacketizerList::isLegalToPacketizeTogether(SUnit *SUI, SUnit *SUJ) {
  // Check dead register dependencies
  if (hasDeadDependence(I, J) || hasControlDependence(I, J))
    return false;
  
  // Check TPC-specific restrictions
  if (hasTPCSpecificDependence(I, J))
    return false;
  
  // Check data/anti/output dependencies via SDep graph
  if (SUJ->isSucc(SUI)) {
    for (const SDep &Dep : SUJ->Succs) {
      if (Dep.getKind() == SDep::Data)
        return false;  // True data dependency
      if (Dep.getKind() == SDep::Output && Dep.getLatency() != 0)
        return false;  // Output dependency (WAW)
      // Anti-dependencies (WAR) often allowed...
    }
  }
  return true;
}
```

#### 2. `hasTPCSpecificDependence()` — Hardware Constraints
Encodes Habana-specific VLIW restrictions:

```cpp
bool TPCPacketizerList::hasTPCSpecificDependence(const MachineInstr &I,
                                                 const MachineInstr &J) {
  // 1. IMMEDIATE SHARING: Only one immediate per VLIW
  if (hasImmI && hasImmJ && !hasImmField) {
    if (immI != immJ) return true;  // Can't have two different immediates
  }
  
  // 2. LD/ST PREDICATE SHARING: Must use same predicate
  if (ldstI && ldstJ && (pI != pJ || ppI != ppJ))
    return true;
  
  // 3. THREAD_SYNC: Must be alone in bundle
  if (I.getOpcode() == TPC::THREAD_SYNC || J.getOpcode() == TPC::THREAD_SYNC)
    return true;
  
  // 4. LD_G + ST_G: Cannot coexist in same VLIW
  if (isLoadInst(I) && getSlotOpCode(I) == LD_G &&
      isStoreInst(J) && getSlotOpCode(J) == ST_G)
    return true;
  
  // 5. SPILL RAM conflicts: LD_L* and ST_L* share same SRAM
  if (isLookupOrLdL(I) && isStL(J))
    return true;
  
  // ... many more generation-specific restrictions ...
}
```

#### 3. `addNops()` — Fill Empty Slots
Inserts NOPs into empty VLIW slots:

```cpp
void TPCPacketizerList::addNops(MachineBasicBlock *MBB, ...) {
  bool LD_Slot = false, SPU_Slot = false, VPU_Slot = false, ST_Slot = false;
  
  for (auto I : CurrentPacketMIs) {
    if (TPCII::isLoadInst(MCI))  LD_Slot = true;
    if (TPCII::isSPUInst(MCI))   SPU_Slot = true;
    if (TPCII::isVPUInst(MCI))   VPU_Slot = true;
    if (TPCII::isStoreInst(MCI)) ST_Slot = true;
  }
  
  // Fill empty slots with NOPs
  if (!LD_Slot)  addToPacket(NOPld);
  if (!SPU_Slot) addToPacket(NOPs);
  if (!VPU_Slot) addToPacket(NOPv);
  if (!ST_Slot)  addToPacket(NOPst);
}
```

---

## TPCMachineScheduler — Scheduling Strategy

### Key Design: Iterative Rescheduling

```cpp
void TPCMachineScheduler::finalizeSchedule() {
  // Stage 1: Collect regions
  // Stage 2: Initial scheduling
  // Stage 3: Reschedule if register pressure exceeds limits
  
  do {
    Stage++;
    for (auto Region : Regions) {
      if (Stage == Reschedule && !RescheduleRegions[RegionIdx])
        continue;  // Skip regions that don't need rescheduling
      
      schedule();  // Run actual scheduling
      
      // Check register pressure
      if (VectorPressure > VlmLimit + VlmSpills) {
        RescheduleRegions[RegionIdx] = true;  // Mark for rescheduling
        ScheduleForMinRegs = true;            // Change strategy
      }
    }
  } while (Stage != LastStage);
}
```

### Scheduling Cost Function

```cpp
int TPCSchedStrategy::SchedulingCost(ReadyQueue &Q, SUnit *SU, ...) {
  int Bonus = 0, Penalty = 0;
  
  // High priority instructions
  if (SU->isScheduleHigh) Bonus += 200;
  
  // Latency hazards (not ready yet)
  if (latencyHazard > 0) Penalty += latencyHazard * 1000;
  
  // Resource availability
  if (HazardRec->getHazardType(SU) == NoHazard) Bonus += 325;
  
  // Register pressure impact
  Penalty += Delta.Excess.getUnitInc() * 800;
  Penalty += Delta.CriticalMax.getUnitInc() * 200;
  
  // Height/depth for critical path
  if (isLatencyBound(SU)) Bonus += SU->getHeight() * 10;
  
  return ResCount + Bonus - Penalty;
}
```

---

## TPCHazardRecognizer — DFA-Based Resource Tracking

Uses LLVM's DFAPacketizer for resource tracking:

```cpp
bool TPCHazardRecognizer::canReserveResources(SUnit *SU) {
  MachineInstr *MI = SU->getInstr();
  
  // Check DFA state machine
  if (!Resources->canReserveResources(*MI))
    return false;
  
  // Check against all instructions already in packet
  for (auto SUJ : CurrentPacket) {
    if (!isLegalToPacketizeTogether(SU, SUJ))
      return false;
  }
  return true;
}
```

---

## Comparison: TPC vs TPU LLO Scheduling

| Aspect | Habana TPC (Open Source) | Google TPU LLO (Closed) |
|--------|--------------------------|-------------------------|
| **VLIW Width** | 4 slots (LD/SPU/VPU/ST) | 5+ slots (MXU/VPU/XLU/DMA/etc) |
| **Scheduling Algorithm** | List scheduling + DFA | Unknown (likely ILP/cost-based) |
| **Pass Location** | `TPCVLIWPacketizer.cpp` | LLO passes 22-79 |
| **Hazard Tracking** | DFAPacketizer | Unknown |
| **Loop Pipelining** | `TPCSoftwareLoopPipelining.cpp` | Built into LLO |
| **Latency DB** | `latencies*.cpp` (per-gen tables) | Embedded in LLO |
| **NOP Insertion** | `TPCLatencyResolver.cpp` | LLO post-scheduling |
| **Bundle Format** | 4 instructions + padding | 5+ slots, cycle-annotated |

### Key Differences

1. **Visibility**:
   - TPC: Full source code available
   - TPU: Only IR dumps, no pass source

2. **Complexity**:
   - TPC: Relatively straightforward list scheduling
   - TPU: More complex multi-stage pipeline with cost model

3. **MXU Handling**:
   - TPC: VPU slot handles all vector ops
   - TPU: Dedicated MXU instructions (`vmatpush`, `vmatmul`) with special scheduling

4. **Transpose Integration**:
   - TPC: Explicit transpose instructions
   - TPU: `.xpose` flag fused into MXU push operations

---

## Key Takeaways for NPU ISA Design

1. **VLIW Slot Constraints**: Each slot has specific instruction types; cross-slot dependencies need explicit handling

2. **Immediate Sharing**: Only one immediate value per VLIW packet — common hardware limitation

3. **Predicate Sharing**: Load/Store often share predicate fields in VLIW encoding

4. **DFA for Resources**: LLVM's DFAPacketizer is effective for resource tracking

5. **Iterative Scheduling**: Re-running scheduler with different heuristics when register pressure exceeds limits

6. **Latency Tables**: Per-generation latency databases are essential for accurate scheduling

---

## File Locations Summary

```
llvm/lib/Target/TPC/
├── TPCVLIWPacketizer.cpp       # VLIW bundling (main scheduling pass)
├── TPCMachineScheduler.cpp     # Pre/Post-RA scheduling strategy
├── TPCHazardRecognizer.cpp     # Resource conflict detection
├── TPCLatencyResolver.cpp      # Post-bundle NOP insertion
├── TPCSoftwareLoopPipelining.cpp # Loop pipelining
├── TPCTargetMachine.cpp        # Pass pipeline registration
├── latencies.cpp               # Base latency infrastructure
├── latenciesGen1.cpp           # Goya latencies
├── latenciesGen2.cpp           # Gaudi latencies
├── latenciesGen3.cpp           # Gaudi2 latencies
├── latenciesGen4.cpp           # Gaudi3 latencies
└── latenciesDoron1.cpp         # Doron1 latencies
```
