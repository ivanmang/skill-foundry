# Architecture Index

Ascend NPU architecture reference for PTO-ISA development.

## Architectures

| Code | Chip | Doc |
|------|------|-----|
| A2 | Ascend910B | [a2a3.md](a2a3.md) |
| A3 | Ascend910C | [a2a3.md](a2a3.md) |
| A5 | Ascend950 | [a5.md](a5.md) |

## Advanced Topics

| Topic | Description |
|-------|-------------|
| [Memory Model](memory-model.md) | Full buffer sizes, TileType→buffer mapping, address space |
| [MDPT Predication](mdpt-predication.md) | Multi-dimensional predication tensors for ND→2D mapping, dynamic control flow |
| [PTO-IR MDPT Lowering](pto-ir-mdpt-lowering.md) | Compiler IR lowering strategy for MDPT instructions |
| [VST Out-of-Order Behavior](vst-out-of-order-behavior.md) | Hardware VST ordering hazard with overlapping store destinations |
| [A5 VLD Latency Report](a5_vld_latency_report.md) | Measured latency values: VLD=9cy, VADD=7cy, VGATHER2=28cy |
| [NZ Format in L1 + Tile Slicing](nz-format-and-tile-slicing.md) | NZ Mat tile declaration, `TEXTRACT` K-panel walk, `TASSIGN` sub-tile views, UB→L1 ND2NZ via `TMOV`+`TINSERT`, `CompactMode::RowPlusOne` for bank-conflict avoidance |

## Memory Hierarchy

All architectures have:

| Region | Purpose | Tile Type |
|--------|---------|-----------|
| UB | Unified Buffer | Vec |
| L1 | Level 1 Cache | Mat |
| L0A | Left operand buffer | Left |
| L0B | Right operand buffer | Right |
| L0C | Accumulator buffer | Acc |

→ See [Memory Model](memory-model.md) for details

## Quick Comparison

| Feature | A2A3 (910B/C) | A5 (950) |
|---------|---------------|----------|
| UB Size | 192KB | 256KB |
| L1 Size | 512KB | 512KB |
| L0C Size | 128KB | 256KB |
| L0A/B Size | 64KB each | 64KB each |

## Cross-References

- → [Testing](../testing/INDEX.md)
- → [Instructions](../instructions/INDEX.md)
