# PTO-ISA Knowledge Base

Portable Tile Operations Instruction Set Architecture — development knowledge and patterns for Ascend A2/A3/A5 hardware.

## Sections

| Section | Description |
|---------|-------------|
| [Instructions](instructions/INDEX.md) | 4 fully documented instructions (TLOAD/TASSIGN/TFILLPAD/TQUANT-MXFP8) with encoding details, operands, and sim behavior; 7 roadmap items |
| [Testing](testing/INDEX.md) | ST testcase patterns, CPU-sim thread isolation, NPU-sim SOC version requirements, naming conventions, checklist |
| [Architecture](architecture/INDEX.md) | Memory model (GM/UB/L1/L0), tile type system (Vec/Mat/Left/Right/Acc), A2A3 vs A5 comparison, predication/MDPT |
| [A5 Intrinsics](a5_intrinsic/INDEX.md) | VPTO intrinsic IR (a5_intrinsic_ir.md), instruction→intrinsic mapping tables, spec changelog, use-case drafts, test coverage |
| [VPTO IR](vpto/INDEX.md) | Vector PTO IR ops: pipeline sync (`set_flag`/`wait_flag`), DMA copy loop configuration, merged VPTO spec, A5 merge analysis |
| [torch_jit](torch_jit/INDEX.md) | Port PTO kernels to Python via JIT+ctypes; profiling with msprof and `jit_profile.py`; compile flags, FFI bridge, workspace management |
| [Debug Cases](debug/INDEX.md) | Tagged debug case library; covers INT4 multirow stride aliasing and the **board-only correctness playbook** (POST_UPDATE / NORM_B8 byte-0 drop / pset vs plt_b*) |
| [Journeys](journeys/INDEX.md) | Real-world development journeys: TFILLPAD custom PadValue (MR481), TASSIGN CPU-sim aliasing (MR403), TPUSH/TPOP ring buffer design |
| [Verification](verification/a5_verification_plan.md) | A5 intrinsic verification plan and test coverage tracking |

## Quick Reference

### Instruction Categories

| Category | Instructions |
|----------|--------------|
| Data Movement | TLOAD, TSTORE, TASSIGN, TMOV |
| Compute | TADD, TMUL, TMATMUL |
| Padding | TFILLPAD, TFILLPAD_INPLACE, TFILLPAD_EXPAND |
| Reduction | TROWREDUCE, TCOLREDUCE |

### Architecture Summary

| Arch | Chip | UB | L1 | L0C |
|------|------|-----|-----|-----|
| A2 | Ascend910B | 192KB | 512KB | 128KB |
| A3 | Ascend910C | 192KB | 512KB | 128KB |
| A5 | Ascend950 | 256KB | 512KB | 256KB |

→ See [Architecture](architecture/INDEX.md) for full details

### Key Concepts

- **Tile**: Fixed-size 2D data block with type, layout, and padding info
- **TileType**: Vec (UB), Mat (L1), Left (L0A), Right (L0B), Acc (L0C)
- **TASSIGN**: Maps tile to shared memory buffer (critical for aliasing)
- **PadValue**: Null, Zero, Max, Min, or Custom (uint64_t encoded)

→ See [Memory Model](architecture/memory-model.md) for details

## Recent Work

| Issue | Status | Link |
|-------|--------|------|
| TFILLPAD Custom PadValue | ✅ MR481 | [Journey](journeys/tfillpad-custom-padvalue.md) |
| CPU Sim TASSIGN Aliasing | ✅ MR403 | [Journey](journeys/cpusim-tassign-aliasing.md) |
| Thread-Local Fix | 🔄 Pending | [Journey](journeys/cpusim-tassign-aliasing.md#the-multi-core-bug) |
