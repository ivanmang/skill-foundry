# Habana TPC Scheduling Deep Dive

Advanced analysis of latency resolution, scheduling strategy, and loop pipelining algorithms in the TPC LLVM backend.

---

## 1. Non-Deterministic Latency Handling

### The Problem: Bank Conflicts & Variable Latency

Memory operations (LD/ST) can have **variable latency** due to:
- SRAM bank conflicts
- Cache misses
- Tensor address generation delays
- Cross-instruction dependencies

### TPC's Approach: Conservative Static Latency + Workarounds

TPC uses a **conservative static model** with architecture-specific workarounds:

```cpp
// TPCLatencyResolver.cpp - getRequiredDistance()
int TPCLatencyResolver::getRequiredDistance(const MachineInstr& DefMI,
                                            const MachineInstr& UseMI,
                                            int curDistance,
                                            bool instrFollowingJump) {
  int alatency = 0;
  
  // 1. Get base latency from itinerary tables
  int lat = TII->getOperandLatency(ItinData, *DMI, DefIdx, *UMI, UseIdx);
  alatency = std::max(alatency, lat);
  
  // 2. Apply architecture-specific restrictions (workarounds)
  // These are EXTRA cycles beyond the base latency
}
```

### Key Workarounds in TPCLatencyResolver

#### 1. **LD_TNSR / ST_TNSR Conflict** (LLVM-425)
```cpp
// ld_tnsr cannot be scheduled exactly 4 cycles after st_tnsr
static cl::opt<bool> EnableLdTnsrWorkaround("tpc-ld-tnsr-workaround",
              cl::init(true),
              cl::desc("Ensure ld_tnsr is not scheduled at 4 cycle after st_tnsr"));

if (needLdTnsrWorkaround) {
  if (useHasLdTnsr && defHasStTnsr && curDistance == 4) {
    alatency = std::max(alatency, 5);  // Force to 5 cycles
  }
}
```

#### 2. **LOOKUP Instruction Restrictions**
```cpp
// Register modified 3 cycles before LOOKUP = BAD
// Must have at least 4 instructions between producer and lookup-consumer
if (TPCII::isLookup(DMI->getDesc()) && Subtarget->hasGen3Plus() &&
    (alatency == 4 || curDistance == 4))
  alatency = 5;

// After LOOKUP_C0C2, LOOKUP_C1: LOAD slot must be NOP
if (TPCII::isLookupC(DMI->getDesc()) && TPCII::isLoadInst(UMI->getDesc()))
  alatency = std::max(alatency, 2);
```

#### 3. **Floating-Point WAW Hazard** (Gen2+)
```cpp
// After MAC/MUL BF16/FP32, can't write to same destination next cycle
// This is a HARDWARE HAZARD, not just latency
if ((opcDef == TPCII::vpuMAC || opcDef == TPCII::vpuMUL) && isFloatData(Type)) {
  // Check if "use" instruction writes to same destination as "def"
  if (UMO.getReg() == DMO.getReg()) {
    alatency = std::max(alatency, 2);  // Force 1 instruction gap
  }
}
```

#### 4. **ST_L_V / LOOKUP Conflict** (Gen4+)
```cpp
// ST_L_V cannot be 2 or 3 cycles before LOOKUP
// This is likely a SPILL RAM timing issue
if ((TPCII::isStoreInst(DMI->getDesc()) && opcDef == TPCII::ST_L_V) &&
    (TPCII::isLookupC(UMI->getDesc()))) {
  hasGaudi2StlvLookupRestrict = true;
}
```

### Cross-Block Latency Resolution

```cpp
bool TPCLatencyResolver::resolveCrossBlockLatency(MachineBasicBlock& MBB, ...) {
  // Recursively check predecessors
  for (MachineBasicBlock *PredMBB : MBB.predecessors()) {
    resolveCrossBlockLatency(MBB, PredMBB, topdown, deep, distance, check_only, ProcessedBB);
  }
}
```

This handles the case where a DEF in block A and USE in block B are too close when blocks are laid out sequentially.

---

## 2. TPCMachineScheduler Strategy

### Bidirectional List Scheduling

```cpp
SUnit *TPCSchedStrategy::pickNodeBidrectional(bool &IsTopNode) {
  // Pick from both Top (forward) and Bottom (backward) queues
  
  // 1. Try to pick from Top queue
  pickNodeFromQueue(Top.Available, TopRPTracker, TopCand);
  
  // 2. Try to pick from Bottom queue  
  pickNodeFromQueue(Bot.Available, BotRPTracker, BotCand);
  
  // 3. Choose the better candidate
  // Prefer the direction with better cost
}
```

### Cost Function: `SchedulingCost()`

```cpp
int TPCSchedStrategy::SchedulingCost(ReadyQueue &Q, SUnit *SU, 
                                      SchedCandidate &Candidate,
                                      RegPressureDelta &Delta, bool verbose) {
  int ResCount = 0;
  int Bonus = 0;
  int Penalty = 0;
  
  // 1. HIGH PRIORITY INSTRUCTIONS
  if (SU->isScheduleHigh)
    Bonus += 200;
  
  // 2. LATENCY HAZARD DETECTION
  int latencyHazard = Top.checkHazard(SU) ? 1 : 0;
  if (latencyHazard > 0)
    Penalty += latencyHazard * 1000;  // HEAVY penalty for hazards
  
  // 3. RESOURCE AVAILABILITY (DFA-based)
  if (Top.HazardRec->getHazardType(SU) == ScheduleHazardRecognizer::NoHazard)
    Bonus += 325;
  
  // 4. REGISTER PRESSURE IMPACT
  Penalty += Delta.Excess.getUnitInc() * 800;      // Spilling is expensive
  Penalty += Delta.CriticalMax.getUnitInc() * 200; // Approaching limit
  
  // 5. CRITICAL PATH BONUS
  if (isLatencyBound(SU))
    Bonus += SU->getHeight() * 10;
  
  // 6. CLUSTER BONUS (keep related instructions together)
  if (SU->isClusterMember())
    Bonus += 100;
  
  return ResCount + Bonus - Penalty;
}
```

### Iterative Rescheduling

```cpp
void TPCMachineScheduler::finalizeSchedule() {
  enum ScheduleStage { Collect = 0, InitialSchedule, Reschedule, LastStage };
  
  do {
    Stage++;
    for (auto Region : Regions) {
      // Skip if no rescheduling needed
      if (Stage == Reschedule && !RescheduleRegions[RegionIdx])
        continue;
        
      schedule();
      
      // Check register pressure after scheduling
      if (VectorPressure > VlmLimit + VlmSpills) {
        RescheduleRegions[RegionIdx] = true;
        ScheduleForMinRegs = true;  // SWITCH STRATEGY!
      }
    }
  } while (Stage != LastStage);
}
```

---

## 3. Loop Pipelining Algorithm

### NOT a Graph Walk — It's **Unroll + Shift + Align**

The TPCSoftwareLoopPipelining pass uses a **modulo scheduling-inspired** approach:

```
Original Loop:
  for (i = 0; i < N; i += 1):
    A[i]  ← iteration i
    B[i]  ← iteration i  
    C[i]  ← iteration i
    
Unrolled (UnrollCount = 3):
  for (i = 0; i < N; i += 3):
    A[i]   B[i]   C[i]     ← iteration i
    A[i+1] B[i+1] C[i+1]   ← iteration i+1
    A[i+2] B[i+2] C[i+2]   ← iteration i+2

Pipelined (with Shifts = [0, 1, 2]):
  PROLOG:
    A[0]                    ← shifted from iteration 0
    A[1] B[0]               ← shifted from iteration 1, 0
    
  LOOP:
    A[i+2] B[i+1] C[i]      ← steady state
    
  EPILOG:
    B[N-1] C[N-2]           ← remaining from last iterations
    C[N-1]
```

### The `align()` Function — The Core Algorithm

```cpp
bool TPCPipeliner::align(const std::vector<unsigned> &Shifts) {
  // Shifts specifies how many instructions to shift per execution thread
  // e.g., Shifts = {0, 1, 2} means:
  //   Thread 0: shift 0 instructions (stay in place)
  //   Thread 1: shift 1 instruction to prolog
  //   Thread 2: shift 2 instructions to prolog
  
  for (unsigned i = 0; i < Shifts.size(); ++i) {
    unsigned ShiftCount = Shifts[i];
    
    // SHIFT TO PROLOG
    for (unsigned j = 0; j < ShiftCount; ++j) {
      MachineInstr* PrologMI = ExecThreads[i].ThreadInstrs[j];
      
      // 1. Remove from loop body
      PrologMI->removeFromParent();
      
      // 2. Replace loop counter with prolog initial value
      replaceUses(*PrologMI, LoopCounter, InitialCounterReg);
      
      // 3. Clone for shifted iteration at end of loop
      MachineInstr* ShiftedMI = CloneMachineInstr(PrologMI);
      
      // 4. Shifted copy uses NEXT iteration's counter
      replaceUses(*ShiftedMI, InitialCounterReg, NextCounterReg);
      
      // 5. Handle PHI dependencies (complex SSA management)
      // ...
      
      // 6. Insert prolog instruction
      Prolog->insert(InsertPos, PrologMI);
      
      // 7. Insert shifted copy at end of loop
      Latch->insert(BeforeLoopEnd, ShiftedMI);
    }
    
    // CREATE EPILOG for remaining instructions
    for (unsigned j = ShiftCount; j < ExecThreads[i].ThreadInstrs.size(); ++j) {
      MachineInstr* EpilogMI = CloneMachineInstr(LeftMI);
      // ... insert into exit block
    }
  }
}
```

### Shift Calculation (Where's the Cost Model?)

**Key insight**: TPC doesn't use a complex graph-walk cost model. The shift count comes from **user pragmas**:

```cpp
// From pragma: #pragma tpc_printf unroll(4) pipelined
const unsigned UserUnrollCount = getUnrollCountFromMetadata(LoopMD);
bool Pipelined = getPipelineFromMetadata(LoopMD);

if (UserUnrollCount < 2)
  return false;  // No unrolling requested
```

The compiler **trusts the user** to specify unroll count. The pipelining shifts are then derived from the unroll count.

### Dependency Analysis

```cpp
// Before unrolling, check for loop-carried dependencies
const MLDAReport DepAnalysisReport = runMachineLoopDataDependencyAnalysis(
    *CurLoop, *MRI, Subtarget, *TII, MLLinearIVs,
    IgnoreCheckAgainstStoresToSameTensorId, UserUnrollCount);

if (DepAnalysisReport.HasLoopDependentMemStLd ||
    DepAnalysisReport.HasLoopIndependentMemStLd ||
    DepAnalysisReport.HasLoopDependentMemStSt) {
  // WARNING: Dependencies detected, unrolling may be incorrect!
  errs() << "warning: compiler has detected memory dependencies...";
}
```

---

## 4. Comparison: TPC vs Classical Modulo Scheduling

| Aspect | TPC Pipelining | Classical Modulo Scheduling |
|--------|----------------|----------------------------|
| **Schedule Discovery** | User-specified unroll count | Iterative cost minimization |
| **II Calculation** | Implicit from unroll count | Explicit Initiation Interval search |
| **Resource Constraints** | Post-unroll VLIW packing | Built into II calculation |
| **Dependency Handling** | Warning + trust user | Backtrack on conflict |
| **Complexity** | O(n × UnrollCount) | O(n² × II_range) |

### Why TPC Uses This Simplified Approach

1. **TPC-C Compiler Knows Best**: Frontend (TPC-C) can analyze tensor access patterns and suggest optimal unroll counts

2. **Deterministic Execution**: TPC has predictable latencies (no caches), so static scheduling is reliable

3. **Compiler Complexity**: Full modulo scheduling is complex; user hints simplify the problem

---

## 5. Inter-Slot Dependencies

### Latency Tables by Generation

```cpp
// latenciesGen4.cpp (Gaudi2) - example entries
static const std::map<SiInfo, int> LatenciesGen4_ldslot_to_ldslot = {
  {{LD_G,          LD_G},           1},
  {{LD_G,          LD_TNSR},        1},
  {{LD_TNSR,       LD_TNSR},        1},
  {{LOOKUP_C1C2,   LD_G},           2},  // Extra cycle for LOOKUP
  {{LOOKUP_1C,     LD_TNSR},        2},
  // ...
};

static const std::map<SiInfo, int> LatenciesGen4_ldslot_to_vpuslot = {
  {{LD_G,          vpuMAC},         3},  // 3 cycles from load to VPU
  {{LD_TNSR,       vpuMUL},         3},
  {{LOOKUP_C1C2,   vpuADD},         4},  // LOOKUP results need extra cycle
  // ...
};
```

### Cross-Slot Latency Resolution

```cpp
// In getRequiredDistance()
for (auto DMI : DefInstrs) {     // From bundle 1
  for (auto UMI : UseInstrs) {   // From bundle 2
    // Check EVERY pair of instructions across bundles
    unsigned opcDef = TPCII::getSlotOpCode(DMI->getDesc());
    unsigned opcUse = TPCII::getSlotOpCode(UMI->getDesc());
    
    // Apply slot-to-slot latency rules
    if (TPCII::isLoadInst(DMI) && TPCII::isVPUInst(UMI)) {
      // LD → VPU has specific latency
    }
    if (TPCII::isSPUInst(DMI) && TPCII::isStoreInst(UMI)) {
      // SPU → ST has specific latency
    }
    // ... etc
  }
}
```

---

## 6. Summary: TPC's Scheduling Philosophy

1. **Static + Conservative**: Assume worst-case latencies, add explicit NOPs

2. **Hardware Workarounds**: Many architecture-specific rules encoded as special cases

3. **User-Guided Pipelining**: Trust pragmas for unroll count, compiler handles SSA

4. **Post-Packetization Fixes**: TPCLatencyResolver runs AFTER VLIW bundling to add NOPs

5. **No Speculation**: No branch prediction or out-of-order execution — schedule must be correct

### Key Files for Reference

| File | Purpose |
|------|---------|
| `TPCLatencyResolver.cpp` | Post-bundle NOP insertion, workarounds |
| `TPCMachineScheduler.cpp` | Pre/Post-RA scheduling strategy |
| `TPCSoftwareLoopPipelining.cpp` | Loop unroll + pipeline |
| `latenciesGen*.cpp` | Per-generation latency tables |
| `TPCVLIWPacketizer.cpp` | VLIW bundle formation |
