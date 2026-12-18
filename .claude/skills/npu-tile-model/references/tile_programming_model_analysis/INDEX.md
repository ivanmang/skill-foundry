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
| `why_tiles_are_better.md` | Tiles vs scalars vs vectors — locality, reuse, scheduling | ✅ |
| `tile_aware_compiler_stacks.md` | Halide, Triton, TVM, MLIR scheduling primitives for tile ops | ✅ |
| `pipeline_scheduling.md` | Software pipelining, modulo scheduling, II calculation | 🔲 TODO |
| `warp_specialization.md` | Producer/consumer warps, async copy, TMA integration | 🔲 TODO |
| `memory_allocation.md` | Scratchpad allocation, register tiling, double buffering | 🔲 TODO |

---

### 3. Lowering to Hardware Architectures
**Path:** `03_hardware_lowering/`

| Topic | Description | Status |
|-------|-------------|--------|
| `simd_simt_vliw_comparison.md` | SIMD+OOO, SIMT, VLIW comparison; register renaming; scheduling | ✅ |
| `sync_mechanisms.md` | NPU set/wait flags, GPU mbarrier, TMA, buffer IDs | ✅ |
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
| `key_algorithms.md` | Register allocation (graph coloring), instruction scheduling, modulo scheduling, polyhedral analysis, complexity bounds | ✅ |

---

### 5. Real-World Case Studies
**Path:** `05_case_studies/`

| Topic | Description | Status |
|-------|-------------|--------|
| `tile_dsls.md` | Triton, TVM TIR, Halide, MLIR Linalg — compilation strategies | ✅ |
| `habana_tpc.md` | TPC-C, VLIW, LOOKUP tables | → [xpu_analysis/habana/](../xpu_analysis/habana/) |
| `qualcomm_hexagon.md` | HVX, .new/.cur, packets, bank conflict | → [xpu_analysis/hexagon/](../xpu_analysis/hexagon/) |
| `nvidia_gpu.md` | PTX → SASS, warp scheduling, tensor cores | 🔲 TODO |
| `google_tpu.md` | XLA HLO, MXU, bfloat16, systolic array | 🔲 TODO |
| `ascend_da_vinci.md` | Cube unit, vector unit, AI Core architecture | 🔲 TODO |

---

## 🔗 Related Resources

### In This Repo
- [`xpu_analysis/`](../xpu_analysis/) — Deep dives into specific architectures
- [`pto-isa/`](../pto-isa/) — PTO ISA instruction documentation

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

**Start here (existing docs):**
1. `02_compiler_passes/why_tiles_are_better.md` — motivation and foundations
2. `05_case_studies/tile_dsls.md` — Triton, TVM, Halide comparisons
3. `01_frontend_ir/per_element_control_flow.md` — attention masks, sparsity, predication
4. `01_frontend_ir/dynamic_shapes_and_schedules.md` — FA4-style runtime scheduling
5. `03_hardware_lowering/simd_simt_vliw_comparison.md` — hardware execution models
6. `03_hardware_lowering/sync_mechanisms.md` — NPU set/wait, GPU mbarrier
7. `04_algorithms/key_algorithms.md` — register allocation, scheduling algorithms
8. `02_compiler_passes/tile_aware_compiler_stacks.md` — Halide/TVM scheduling primitives
