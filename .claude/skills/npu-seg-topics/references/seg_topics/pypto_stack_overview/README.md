# PyPTO Stack Overview

Presentation slides and diagrams explaining the PyPTO compilation stack.

## Files

- `pypto_stack_overview_v17.pptx` - Latest presentation (16 slides)
- `*.mmd` - Mermaid diagram source files
- `*.png` - Rendered diagram images

## Slide Structure

### Section A: PyPTO Frontend
- A1: PyPTO Primitives & Composed Kernels (pl.xxx API)
- A2: PyPTO Frontend Passes (#1-#15)

### Section B: PTO IR & Codegen
- B1: PyPTO Codegen → PTO IR → ptoas

### Section C: PTO-AS
- C1: PTO-AS Pass Pipeline
- C2: PTO-AS Compilation Levels (L1/L2/L3)
- C3: PTO-AS Context → PTO-ISA Call

### Section D: Hardware Mapping
- D1: AICore Cluster Architecture (1 Cube : 2 Vector)
- D2: Tile Split & Local Buffer Fit
- D3: Cube/Vector Split & TPUSH/TPOP

### Section E: Summary
- E1: Key Design Principles
- E2: References

## Key Diagrams

| File | Description |
|------|-------------|
| `00_top_level.png` | Top-level stack overview |
| `02_pypto_frontend.png` | Frontend pass flow |
| `03_ptoas_passes.png` | PTO-AS pass pipeline |
| `05_b1_flow.png` | PyPTO → .pto → ptoas flow |
| `06_levels.png` | L1/L2/L3 compilation levels |
| `07_cluster.png` | AICore cluster architecture (L1 inside Cube Core) |
| `06_cube_vector_split.png` | Cube/Vector split with TPUSH/TPOP |

## References

- PyPTO: https://github.com/hw-native-sys/pypto
- PTO-AS: https://github.com/zhangstevenunity/PTOAS
- Language Guide: docs/en/user/01-language_guide.md
