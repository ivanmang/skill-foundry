# PTO Hardware Design Summary

> Discussion agenda for PTO development overview with hardware design perspective.

---

## 1. Stack Overview

### 1.1 PyPTO
- Python-level tile programming interface
- High-level operator definitions
- Schedule primitives (split, reorder, fuse)

**References:**
- [PyPTO Pass Analysis](../pypto/pa4_passes_analysis.md)
- [PyPTO E2E Pipeline](../pypto/ptoas_e2e_pipeline.md)
- [Expand Mixed Kernel Pass](../pypto/expand_mixed_kernel_pass.md)
- [Qwen3 32B Decode Example (GitHub)](https://github.com/hw-native-sys/pypto-lib/blob/main/examples/models/qwen3/qwen3_32b_decode.py)

### 1.2 PTO-AS (Assembly)
- Assembly-level tile operations
- Micro API layer for VF (Vector Fusion)
- Bridge between compiler IR and hardware ISA

**References:**
- [PTO-AS Index](../pto-as/INDEX.md)
- [AscendC Micro API Overview](../ascendc/micro_api/overview.md)

### 1.3 PTO-ISA
- Hardware instruction set
- Core ops: TLOAD, TSTORE, TADD, TMUL, TREDUCE, etc.
- Memory model: HBM → L1 → L0A/L0B/L0C → Acc

**References:**
- [PTO-ISA Index](../pto-isa/INDEX.md)
- [TLOAD Instruction](../pto-isa/instructions/tload.md)
- [TASSIGN Instruction](../pto-isa/instructions/tassign.md)
- [TFILLPAD Instruction](../pto-isa/instructions/tfillpad.md)
- [Memory Model](../pto-isa/architecture/memory-model.md)

---

## 2. Task Partitioning Challenges

### 2.1 Top-Level Split: InCore vs NonInCore

**Problem:** Deciding which operations execute on-core vs offload to other units.

| InCore | NonInCore |
|--------|-----------|
| Compute-intensive | Data movement heavy |
| Tile-friendly shapes | Irregular access patterns |
| Predictable latency | System-level coordination |

**Key tradeoff:** Data movement cost vs compute locality.

### 2.2 Core-Level Split: Cube vs Vector

**Interface:** TPUSH / TPOP

```
Cube Unit (Matmul)          Vector Unit (Element-wise)
     |                              |
     +------ TPUSH ----> L0C <---- TPOP ------+
```

**Challenges:**
- Buffer synchronization between units
- Pipeline bubble avoidance
- Optimal handoff granularity

**References:**
- [TPUSH/TPOP ISA Design](../pto-as/tpush_tpop_isa_design.md)
- [TPUSH/TPOP Next-Gen BMU](../pto-as/tpush_tpop_next_gen_bmu.md)
- [TPUSH/TPOP Design Journey](../pto-isa/journeys/tpush_tpop_design.md)
- [Cluster ID Mapping Appendix](../pto-as/appendix_cluster_id_mapping.md)

---

## 3. Tiling & Scheduling

### 3.1 Tile Split Schedule

**Memory Hierarchy Mapping:**
```
HBM (off-chip)
  +-> L1 (512KB on A2A3)
       +-> L0A/L0B (64KB each) -> Cube
       +-> UB (192KB) -> Vector
            +-> L0C/Acc (128KB)
```

**Tile Size Selection Constraints:**
- Hardware buffer sizes
- Alignment requirements (32B for VLD/VST)
- Bank conflict avoidance

**References:**
- [A2A3 Architecture](../pto-isa/architecture/a2a3.md)
- [A5 Architecture](../pto-isa/architecture/a5.md)
- [Memory Model](../pto-isa/architecture/memory-model.md)
- [PyPTO Memory Model Comparison](../pypto/memory_model_comparison.md)

### 3.2 Compute-Assemble Loop Separation

**Pattern:** Split outer loop (tiling) from inner loop (compute)

```
# Outer loop: tile iteration
for tile_idx in num_tiles:
    TLOAD(tile)           # DMA: HBM -> L1
    
    # Inner loop: compute within tile
    for subtile in tile:
        TASSIGN(subtile)  # L1 -> UB
        TADD(subtile)     # compute
        TSTORE(subtile)   # UB -> L1
    
    TSTORE(tile)          # DMA: L1 -> HBM
```

**Double Buffering:** Overlap DMA with compute using ping-pong buffers.

**References:**
- [TADD Tutorial](../pto-isa/testing/tadd-tutorial.md)
- [CPU SIM Guide](../pto-isa/testing/cpu-sim.md)
- [NPU SIM Guide](../pto-isa/testing/npu-sim.md)
- [Why Tiles Are Better](../tile_programming_model_analysis/02_compiler_passes/why_tiles_are_better.md)
- [TPU vs PyPTO CV Pipeline Comparison](../pypto/tpu_llo_vs_pypto_cv_pipeline.md)

---

## 4. VF Fusion & Micro API

### 4.1 Micro API Design
- Fine-grained control for vector fusion opportunities
- Expose hardware primitives (vcgadd, vbr, etc.)
- Enable compiler to generate fused kernels

**References:**
- [AscendC Micro API Overview](../ascendc/micro_api/overview.md)
- [VPTO Intrinsic Mapping](../pto-isa/a5_intrinsic/vpto_intrinsic_mapping.md)
- [A5 Intrinsic IR](../pto-isa/a5_intrinsic/a5_intrinsic_ir.md)
- [VPTO Use Cases](../pto-isa/a5_intrinsic/vpto-use-cases.md)

### 4.2 MDPT Predication
- Masked Dynamic Partial Tile
- Handle irregular tile shapes at boundaries
- PadValue semantics (Min, Max, Zero, Null, Custom)

**References:**
- [MDPT Predication](../pto-isa/architecture/mdpt-predication.md)
- [PTO-IR MDPT Lowering](../pto-isa/architecture/pto-ir-mdpt-lowering.md)
- [TFILLPAD Custom PadValue Journey](../pto-isa/journeys/tfillpad-custom-padvalue.md)
- [TFILLPAD Instruction](../pto-isa/instructions/tfillpad.md)
- [Per-Element Control Flow](../tile_programming_model_analysis/01_frontend_ir/per_element_control_flow.md)

### 4.3 A5 ISA Verification Status
- VLD latency: 9 cycles (NORM)
- VADD latency: 7 cycles (F32)
- Dual-issue confirmed for VLD
- MERGING_SRC0 preferred over SW-emulated MERGING

**References:**
- [A5 Verification Plan](../pto-isa/verification/a5_verification_plan.md)
- [A5 VLD Latency Report](../pto-isa/architecture/a5_vld_latency_report.md)
- [Load/Store Verification Report](../pto-isa/verification/reports/load_store_verification_report.md)
- [A5 Full Test Results](../pto-isa/verification/reports/a5_full_test_results.md)
- [A5 Test Coverage](../pto-isa/a5_intrinsic/a5_test_coverage.md)

---

## 5. Non-Tile-Friendly Patterns

### 5.1 Transform Operations

| Operation | Challenge |
|-----------|-----------|
| **Transpose** | Non-contiguous memory access, bank conflicts |
| **Concat** | Variable input sizes, alignment issues |
| **Sort** | Data-dependent control flow |
| **Histogram** | Atomic updates, random scatter |

**References:**
- [Dynamic Shapes and Schedules](../tile_programming_model_analysis/01_frontend_ir/dynamic_shapes_and_schedules.md)
- [Key Algorithms](../tile_programming_model_analysis/04_algorithms/key_algorithms.md)

### 5.2 Dynamic Control Flow

**FlashAttention Example:**
- Variable sequence lengths per batch
- Causal masking with dynamic bounds
- KV cache with variable history

**Current approach:** Predication + careful tile boundary handling

**References:**
- [Long Context Benchmarks](../benchmarks/long_context_benchmarks.md)
- [VPTO Pipeline Sync](../pto-isa/vpto/01-pipeline-sync.md)
- [VPTO DMA Copy](../pto-isa/vpto/02-dma-copy.md)

### 5.3 Embedding & Hash Collision

**Problem:** Embedding lookups with hash-based indices
- Collision handling requires dynamic fallback
- Irregular gather patterns
- Cache efficiency degradation

---

## 6. Lessons Learned

### 6.1 Memory Model
- Tile allocation must respect TileType -> memory mapping
- Thread-local state required for multi-core simulation
- Custom PadValue encoding: floatBits shifted left 32 bits OR with 0x00000001

**References:**
- [Memory Model](../pto-isa/architecture/memory-model.md)
- [CPU SIM TASSIGN Aliasing Journey](../pto-isa/journeys/cpusim-tassign-aliasing.md)

### 6.2 Instruction Quirks
- vcvtff: 4B<->4B per lane (NOT element-wise)
- VGATHER2 latency: 28 cycles (vs 9 for VLD)
- areg isolation groups must be respected

**References:**
- [VPTO ISA Verification Report](../pto-isa/verification/reports/vpto_isa_verification_report.md)
- [A5 ISA Verification Progress](../pto-isa/verification/reports/a5_isa_verification_progress.md)

### 6.3 Testing
- CPU SIM vs NPU SIM behavioral differences
- PadValue::Null vs PadValue::Min affects TFILLPAD_INPLACE behavior

**References:**
- [CPU SIM Guide](../pto-isa/testing/cpu-sim.md)
- [NPU SIM Guide](../pto-isa/testing/npu-sim.md)
- [PTO-ISA Testing Skill](../pto-isa/testing/skill.md)

---

## 7. Open Questions for Hardware Design

1. **Better TPUSH/TPOP granularity?** Current interface may cause pipeline bubbles.
2. **Native transpose support?** Reduce software emulation overhead.
3. **Dynamic tile size hardware?** Reduce predication overhead for variable shapes.
4. **Histogram acceleration?** Current scatter pattern is inefficient.

**See also:**
- [AI for AI HW/SW Co-Design](../exploration/ai_for_ai_hwsw_codesign.md)
- [Sync Mechanisms](../tile_programming_model_analysis/03_hardware_lowering/sync_mechanisms.md)
- [SIMD/SIMT/VLIW Comparison](../tile_programming_model_analysis/03_hardware_lowering/simd_simt_vliw_comparison.md)

---

## 8. External References

### XPU Analysis (Comparative Studies)
- [TPU LLO Push/Pop Analysis](../xpu_analysis/tpu/tpu_llo_push_pop_analysis.md)
- [TPU Large Tensor Tiling](../xpu_analysis/tpu/tpu_large_tensor_tiling_analysis.md)
- [XLA Softmax Fusion Analysis](../xpu_analysis/tpu/xla_softmax_fusion_analysis.md)
- [Fusion Scheduling Comparison](../xpu_analysis/xla_gpu/fusion_scheduling_comparison.md)
- [NPU Compiler Fusion Summary](../xpu_analysis/xla_gpu/npu_compiler_fusion_summary.md)
- [TileLang Compiler Analysis](../xpu_analysis/tilelang/tilelang_compiler_analysis.md)
- [TileLang Register Fusion](../xpu_analysis/tilelang/register_fusion_analysis.md)
- [Hexagon VLIW Scheduling](../xpu_analysis/hexagon/hexagon_vs_tpc_vliw_scheduling.md)
- [Habana TPC Deep Dive](../xpu_analysis/habana/habana_tpc_scheduling_deep_dive.md)

### External GitHub References
- [pypto-lib: Qwen3 32B Decode](https://github.com/hw-native-sys/pypto-lib/blob/main/examples/models/qwen3/qwen3_32b_decode.py)
- [pypto-lib: Model Examples](https://github.com/hw-native-sys/pypto-lib/tree/main/examples/models)

