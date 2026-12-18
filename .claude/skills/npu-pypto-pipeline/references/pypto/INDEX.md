# PyPTO 3.0 Analysis Index

Documentation and analysis of PyPTO 3.0 compiler internals for Ascend NPU.

## Available Documents

| Document | Topic | Description |
|----------|-------|-------------|
| [PTOAS E2E Pipeline](ptoas_e2e_pipeline.md) | **Start here** | PyPTO → PTOAS full compilation pipeline (Tensor→Tile→Block→PTO→PTOAS→Binary); authoritative E2E flow |
| [ExpandMixedKernel Pass](expand_mixed_kernel_pass.md) | Kernel splitting | How mixed Cube/Vector kernels are expanded; IR coloring algorithm; AIV0/AIV1 split; TPUSH/TPOP insertion |
| [PA4 Passes Analysis](pa4_passes_analysis.md) | Real-world passes | Detailed pass-by-pass analysis using PA4 (paged-attention) as a concrete example |
| [Pass Dump Examples](pass_dump_examples.md) | IR evolution | Examples showing how IR transforms at each pass stage |
| [TPU LLO vs PyPTO CV Pipeline](tpu_llo_vs_pypto_cv_pipeline.md) | Cross-platform | TPU MXU/VPU push-pop vs Ascend AIC/AIV TPUSH/TPOP scheduling comparison |
| [Memory Model Comparison](memory_model_comparison.md) | Cross-framework | PyPTO vs Triton (Gluon API) vs CuTeDSL memory and tile model; note: Gluon is experimental |

## Key Concepts

### TPU vs Ascend Cube-Vector Scheduling

| Aspect | TPU LLO | PyPTO/Ascend |
|--------|---------|--------------|
| Core model | Single core, MXU+VPU units | Separate AIC (Cube) + AIV (Vector) cores |
| Push/pop | `vmatpush` / `vpop.mrf` | `tpush_to_aic/aiv` / `tpop_from_aic/aiv` |
| Sync | Implicit (FIFO blocking) | Explicit (`tfree` signal) |
| Tile split | Not needed | 1:2 split to AIV0/AIV1 |

Both use **in-order FIFO push/pop** semantics for producer-consumer scheduling.

### Compilation Flow
```
PyPTO DSL → Tensor Ops → Tile Ops → Block Ops → PTOAS → Binary
              ↓           ↓          ↓
          Frontend    OutlineIncore  ExpandMixedKernel
                                        ↓
                                    AIC + AIV kernels
                                    with TPUSH/TPOP
```

## Cross-References

- → [PTO-ISA Instructions](../pto-isa/instructions/INDEX.md)
- → [PTO-AS TPUSH/TPOP ISA Design](../pto-as/tpush_tpop_isa_design.md) — ISA spec that ExpandMixedKernel targets
- → [TPUSH/TPOP Design Journey](../pto-isa/journeys/tpush_tpop_design.md) — origin story and design decisions
- → [XPU cross-platform analysis](../xpu_analysis/INDEX.md) — TileLang, TPU, XLA GPU comparisons
