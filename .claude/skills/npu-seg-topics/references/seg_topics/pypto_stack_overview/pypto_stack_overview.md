# PyPTO Stack Overview
## From User Schedule to Hardware Execution

---

# Slide 1: Stack Overview

PyPTO is a multi-layer compilation stack that transforms user-defined tile schedules into hardware-executable PTO-ISA instructions.

![Stack Overview](diagrams/01_stack_overview.png)

**Three Main Layers:**
1. **PyPTO** — Python schedule API, pattern detection, tile IR generation
2. **PTO-AS** — Device mapping, scope splitting, micro API generation
3. **PTO-ISA** — Hardware instructions, memory hierarchy, execution

---

# Slide 2: PyPTO Schedule API

Users define workloads using `pl.xxx` APIs with explicit scheduling hints.

![Schedule API](diagrams/02_pypto_schedule_api.png)

**Key Concepts:**
- `pl.split(dim, factor)` — Divide dimension into tiles
- `pl.parallel(loop)` — Mark loop as parallelizable (no cross-tile dependencies)
- `pl.reorder(dims)` — Optimize loop order for data locality
- `pl.fuse(loops)` — Combine adjacent loops

**Output:** Hardware-independent Tile Schedule IR with dependency info

---

# Slide 3: Pattern Detection & Fusion

PyPTO recognizes common patterns and marks them for fusion.

![Pattern Detection](diagrams/03_pattern_detection.png)

**Detected Patterns:**
| Input Pattern | Fused Output |
|--------------|--------------|
| MatMul + BiasAdd | GEMM |
| Exp + Sum + Div | Softmax |
| Conv + BN + ReLU | Fused Conv |
| QK^T + Mask + Softmax×V | FlashAttention |

**Transformation adds:** Sync barriers, buffer hints, fusion boundaries, data flow annotations

---

# Slide 4: Tile Split & Assembly

Large tensors are split into tiles that fit in local buffers.

![Tile Split](diagrams/04_tile_split_assembly.png)

**Example: 4096×4096 MatMul**
- Split M: 4096 → 32 tiles of 128
- Split N: 4096 → 64 tiles of 64
- Split K: 4096 → 64 reduction steps

**Local Buffer Fit:**
- L1 = 512KB available
- Tile A (128×64) = 32KB
- Tile B (64×64) = 16KB
- Tile C (128×64) = 32KB
- ✅ Fits with room for double buffering

---

# Slide 5: InCore vs NonInCore Mapping

Hardware-independent IR is mapped to device execution units.

![InCore NonInCore](diagrams/05_incore_nonincore.png)

**Decision Criteria:**

| Criteria | InCore | NonInCore |
|----------|--------|-----------|
| Compute intensive | ✅ | |
| Small data movement | ✅ | |
| Local sync only | ✅ | |
| Large data transfer | | ✅ |
| Cross-core sync | | ✅ |
| Host communication | | ✅ |

---

# Slide 6: Cube vs Vector Scope Split

InCore operations are further split between Cube (matrix) and Vector (element-wise) units.

![Cube Vector](diagrams/06_cube_vector_split.png)

**Cube Scope (Matrix Unit):**
- MMAD operations
- L0A (left matrix), L0B (right matrix), L0C (accumulator)

**Vector Scope (Vector Unit):**
- VADD, VMUL, VEXP, reductions
- UB (Unified Buffer)

**Interface:** TPUSH/TPOP synchronizes data between Cube→Vector

---

# Slide 7: VF Fusion & Micro API

PTO-AS generates micro-level operations for vector fusion.

![VF Fusion](diagrams/07_vf_fusion_micro_api.png)

**Micro API Primitives:**
- `vcgadd` — Cross-lane reduction
- `vbr` — Broadcast scalar to vector
- `vlds/vsts` — Strided memory access
- `CreatePredicate` — Mask generation for MDPT

**Fusion Opportunities:**
- exp + mul → single fused instruction
- add + reduce → pipelined execution
- load + compute → DMA/compute overlap

---

# Slide 8: Compilation Pass Pipeline

The full compilation flow proceeds through 5 major passes.

![Pass Pipeline](diagrams/08_pass_pipeline.png)

| Pass | Input | Output | Key Actions |
|------|-------|--------|-------------|
| ParseSchedule | User code | Schedule Tree | Parse pl.xxx, extract hints |
| PatternMatch | Schedule | Fused IR | Detect patterns, add sync |
| TileAnalysis | Fused IR | Sized IR | Compute buffers, map memory |
| ScopeAssign | Sized IR | Scoped IR | InCore/Cube/Vector split |
| MicroAPIGen | Scoped IR | PTO-ISA | VF fusion, emit instructions |

---

# Slide 9: End-to-End Example

Complete flow for `C = MatMul(A, B) + D`:

![E2E Sequence](diagrams/09_e2e_sequence.png)

**Steps:**
1. User writes `C = pl.matmul(A, B) + D` with schedule
2. PyPTO splits into 128×64 tiles, detects MatMul+Add fusion
3. PTO-AS maps to InCore, splits Cube/Vector scope
4. For each tile:
   - TLOAD A_tile, B_tile from HBM to L0A, L0B
   - Cube: MMAD compute
   - TPUSH result to L0C
   - Vector: TPOP + Add D
   - TSTORE C_tile to HBM

---

# Slide 10: Information Flow Summary

**What each layer adds:**

| Layer | Information Added |
|-------|------------------|
| **User** | Workload definition, schedule hints, parallelism annotation |
| **PyPTO** | Tile boundaries, fusion patterns, dependency analysis, buffer requirements |
| **PTO-AS** | Device mapping (InCore/NonInCore), scope assignment (Cube/Vector), TPUSH/TPOP sync points |
| **PTO-ISA** | Memory hierarchy allocation, instruction selection, DMA scheduling |

---

# Slide 11: Key Design Principles

1. **Hardware Independence at Top**
   - User schedules don't specify Cube vs Vector
   - Tile sizes can be parameterized

2. **Progressive Refinement**
   - Each pass adds more hardware-specific info
   - Decisions are traceable through IR

3. **Explicit Synchronization**
   - TPUSH/TPOP make data movement visible
   - No hidden copies or implicit barriers

4. **Composable Patterns**
   - Pattern detection is modular
   - New fusion rules can be added

---

# Slide 12: References

**Internal Docs:**
- [PyPTO Pass Analysis](../../pypto/pa4_passes_analysis.md)
- [TPUSH/TPOP ISA Design](../../pto-as/tpush_tpop_isa_design.md)
- [Memory Model](../../pto-isa/architecture/memory-model.md)
- [VF Fusion Micro API](../../ascendc/micro_api/overview.md)

**External:**
- [Qwen3 32B Example](https://github.com/hw-native-sys/pypto-lib/blob/main/examples/models/qwen3/qwen3_32b_decode.py)

---

*Generated: 2026-03-30*
