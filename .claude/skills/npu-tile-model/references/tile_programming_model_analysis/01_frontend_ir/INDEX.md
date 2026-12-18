# Tile Programming Model Analysis

Deep dive into tile-based programming models for AI accelerators — from frontend IR to hardware ISA.

---

## 📚 Topics Index

### 1. Frontend Representation & IR Design
**Path:** `01_frontend_ir/`

| Topic | Description | Status |
|-------|-------------|--------|
| `ssa_and_tile_types.md` | SSA form, tile types, shape inference | 🔲 TODO |
| `load_store_memref.md` | Memory references, address spaces, aliasing | 🔲 TODO |
| `memory_model.md` | Consistency models, fence semantics, tensor memory | 🔲 TODO |
| `scheduling_hints.md` | Pragmas, unroll hints, pipeline directives | 🔲 TODO |
| `per_element_control_flow.md` | Attention masks, sparsity patterns, predication | ✅ |
| `sparse_operations.md` | SpGEMM, sparse attention, COO/CSR/BSR formats | 🔲 TODO |
| `hash_table_ops.md` | Embedding lookups, collision handling, cuckoo hashing | 🔲 TODO |
| `dynamic_shapes_and_schedules.md` | Dynamic shapes, FA4-style runtime scheduling, MoE routing | ✅ |

---

### 2. Compiler Passes & Optimizations
**Path:** `02_compiler_passes/`

| Topic | Description | Status |
|-------|-------------|--------|
| `why_tiles_are_better.md` | Tiles vs scalars vs vectors — locality, reuse, scheduling | 🔲 TODO |
| `pipeline_scheduling.md` | Software pipelining, modulo scheduling, II calculation | 🔲 TODO |
| `warp_specialization.md` | Producer/consumer warps, async copy, TMA integration | 🔲 TODO |
| `memory_allocation.md` | Scratchpad allocation, register tiling, double buffering | 🔲 TODO |
| `dependency_analysis.md` | Data/control/memory deps, polyhedral analysis | 🔲 TODO |
| `memory_reuse.md` | Liveness analysis, buffer sharing, inplace updates | 🔲 TODO |
| `loop_transformations.md` | Tiling, fusion, fission, interchange, skewing | 🔲 TODO |
| `vectorization.md` | Auto-vectorization, SLP, superword-level parallelism | 🔲 TODO |

---

### 3. Lowering to Hardware Architectures
**Path:** `03_hardware_lowering/`

| Topic | Description | Status |
|-------|-------------|--------|
| `simd_ooo.md` | SIMD + OOO cores, register renaming, speculation | 🔲 TODO |
| `simt_model.md` | Warp execution, divergence, reconvergence, SASS | 🔲 TODO |
| `vliw_model.md` | Packet formation, resource constraints, NOP insertion | ✅ (see xpu_analysis/) |
| `dsa_units.md` | Cube units (MMA), TMA, transpose units, systolic arrays | 🔲 TODO |
| `push_pop_interfaces.md` | HW FIFO interfaces, decoupled access-execute | 🔲 TODO |
| `layout_transforms.md` | NHWC/NCHW, swizzling, interleaving, padding | 🔲 TODO |
| `bank_conflict.md` | SRAM banking, conflict-free access patterns | 🔲 TODO |
| `compile_time_assumptions.md` | Known shapes vs dynamic, specialization, guards | 🔲 TODO |
| `runtime_uncertainty.md` | Spill handling, cache misses, memory latency hiding | 🔲 TODO |

---

### 4. Key Algorithms & Complexity
**Path:** `04_algorithms/`

| Topic | Description | Status |
|-------|-------------|--------|
| `register_allocation.md` | Graph coloring, linear scan, live range splitting | 🔲 TODO |
| `instruction_scheduling.md` | List scheduling, trace scheduling, DAG-based | 🔲 TODO |
| `modulo_scheduling.md` | Iterative modulo scheduling, swing modulo, SMS | 🔲 TODO |
| `memory_reuse_algo.md` | Interval coloring, offset assignment, SPM allocation | 🔲 TODO |
| `dependency_graph.md` | Building DDG, critical path, slack calculation | 🔲 TODO |
| `multi_pipeline_analysis.md` | Resource tables, conflict detection, stall analysis | 🔲 TODO |
| `polyhedral_basics.md` | Integer sets, affine maps, dependence polyhedra | 🔲 TODO |
| `complexity_limits.md` | NP-hard problems, heuristics, approximation bounds | 🔲 TODO |

---

### 5. Real-World Case Studies
**Path:** `05_case_studies/`

| Topic | Description | Status |
|-------|-------------|--------|
| `nvidia_gpu.md` | PTX → SASS, warp scheduling, tensor cores | 🔲 TODO |
| `arm_cpu_sve.md` | SVE/SVE2, VLA vectors, predication, gather/scatter | 🔲 TODO |
| `google_tpu.md` | XLA HLO, MXU, bfloat16, systolic array scheduling | 🔲 TODO |
| `habana_tpc.md` | TPC-C, VLIW, LOOKUP tables, tensor addressing | ✅ (see xpu_analysis/) |
| `qualcomm_hexagon.md` | HVX, .new/.cur, packets, bank conflict handling | ✅ (see xpu_analysis/) |
| `tile_dsls.md` | Triton, Mojo, TVM TIR, Halide, MLIR Linalg | 🔲 TODO |
| `apple_ane.md` | Neural Engine tiles, convolution mapping | 🔲 TODO |
| `ascend_da_vinci.md` | Cube unit, vector unit, AI Core architecture | 🔲 TODO |

---

## 🔗 Related Resources

### In This Repo
- [`xpu_analysis/`](../../xpu_analysis/) — Deep dives into specific architectures
- [`pto-isa/`](../../pto-isa/) — PTO ISA instruction documentation

### External References
- [MLIR Linalg Dialect](https://mlir.llvm.org/docs/Dialects/Linalg/)
- [Triton Language](https://triton-lang.org/)
- [XLA Operation Semantics](https://www.tensorflow.org/xla/operation_semantics)
- [LLVM Machine Scheduling](https://llvm.org/docs/MIRLangRef.html#scheduling-info)

---

## 📝 Contributing

Each topic should include:
1. **Concept** — What is it? Why does it matter?
2. **Examples** — Code snippets, IR dumps, diagrams
3. **Trade-offs** — Complexity, limitations, when to use
4. **Implementation** — Links to real compiler code
5. **References** — Papers, docs, related topics

---

## 🗺️ Suggested Reading Order

**Beginner:**
1. `01_frontend_ir/ssa_and_tile_types.md`
2. `02_compiler_passes/why_tiles_are_better.md`
3. `05_case_studies/tile_dsls.md`

**Intermediate:**
1. `02_compiler_passes/pipeline_scheduling.md`
2. `03_hardware_lowering/simt_model.md`
3. `04_algorithms/instruction_scheduling.md`

**Advanced:**
1. `03_hardware_lowering/vliw_model.md` + `habana_tpc.md`
2. `04_algorithms/modulo_scheduling.md`
3. `01_frontend_ir/per_element_control_flow.md`
