# PTO-AS (PTO Assembler/Backend) Index

Documentation for the PTO-AS backend that lowers PTO-IR to executable code.

## Available Documents

| Document | Topic | Description |
|----------|-------|-------------|
| [TPUSH/TPOP ISA Design](tpush_tpop_isa_design.md) | **Intra-cluster communication** | Enhanced ISA for Cube↔Vector ring buffer data flow; multi-slot FIFO; 1:1 and 1:2 AIV modes |
| [TPushPop ST Development Process](tpush_tpop_st.md) | **ST testcase development** | Practical A2/A3 + A5 TPUSH/TPOP dataflow, sync, APIs, and pitfalls |
| [Next-Gen BMU Design](tpush_tpop_next_gen_bmu.md) | **BMU architecture** | Next-generation Buffer Management Unit design for TPUSH/TPOP |
| [Cluster ID Mapping Appendix](appendix_cluster_id_mapping.md) | **Reference** | CVID↔SSBUF addressing, cluster ID encoding tables, multi-core SSBUF layout |
| [VMI Performance Analysis](vmi-performance-analysis/SKILL.md) | **DSL vs CCE performance** | Regression: 439 cases, 149 kernels, 61% memory-bound (2026-08-03); shape variation + bound classification + IPC/EPC. See [`regression-skill.md`](vmi-performance-analysis/regression-skill.md) for the 2-host workflow |
| [CA Instruction Breakdown](ca-instruction-breakdown/SKILL.md) | **CCE vs VMI instruction-level** | Full instruction list (EX/SU/predicate/LD/ST/MTE2) + EX subcategories (arith/cast/broadcast/interleave) + MTE2 wait + dual-issue + long-latency stalls + IPC/EX-IPC for matched kernel pairs. 113 CCE / 70 VMI cases, 90 matched pairs (2026-08-05). Complements VMI Performance Analysis (per-opcode counts vs cycle totals) |

## Key Concepts

### TPUSH/TPOP Ring Buffer Protocol

The TPUSH/TPOP ISA enables **intra-cluster function group communication** between Cube and Vector cores within the same cluster.

#### Core Architecture
```
┌─────────────────────── Cluster ───────────────────────┐
│  ┌──────────┐    flags (8 per dir)    ┌──────────┐   │
│  │  Vector 0 │◄══════════════════════►│          │   │
│  └──────────┘   SET/WAIT V→C, C→V    │   Cube   │   │
│  ┌──────────┐    flags (8 per dir)    │          │   │
│  │  Vector 1 │◄══════════════════════►│          │   │
│  └──────────┘   SET/WAIT V→C, C→V    └──────────┘   │
└───────────────────────────────────────────────────────┘
```

#### Communication Modes
| Mode | Description |
|------|-------------|
| 1:1 (`TILE_NO_SPLIT`) | Single AIV (AIV0 default) |
| 1:2 (`TILE_UP_DOWN`) | Split rows: AIV0=upper, AIV1=lower |
| 1:2 (`TILE_LEFT_RIGHT`) | Split cols: AIV0=left, AIV1=right |

#### Platform Differences
| Platform | Producer Staging | Consumer Slot Buffer | Data Path |
|----------|-----------------|---------------------|-----------|
| **A2A3** | Global Memory | Consumer's SRAM | Two-hop: Producer → GM → Consumer |
| **A5** | Consumer's SRAM | Same (zero-copy) | One-hop: Producer → Consumer directly |

#### Key Instructions
| Instruction | Core | Role | Direction |
|-------------|------|------|-----------|
| `tpush_to_aiv` | Cube | Producer | C2V |
| `tpush_to_aic` | Vector | Producer | V2C |
| `tpop_from_aic` | Vector | Consumer | C2V |
| `tpop_from_aiv` | Cube | Consumer | V2C |
| `tfree_from_aic` | Vector | Release | C2V |
| `tfree_from_aiv` | Cube | Release | V2C |

## Cross-References

- → [PTO-ISA Instructions](../pto-isa/instructions/INDEX.md)
- → [VPTO IR (pipeline sync, DMA ops)](../pto-isa/vpto/INDEX.md)
- → [PyPTO ExpandMixedKernel (decides 1:1 vs 1:2 split)](../pypto/expand_mixed_kernel_pass.md)
- → [TPUSH/TPOP Design Journey (origin story + decisions)](../pto-isa/journeys/tpush_tpop_design.md)
- → [SSBUF Debug Guide (cross-core communication issues)](../debugging/ssbuf-debug.md)
