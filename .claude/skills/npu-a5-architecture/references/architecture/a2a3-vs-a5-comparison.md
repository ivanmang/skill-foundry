# A2A3 vs A5 Architecture Comparison

This document clarifies the key architectural differences between A2A3 (220-series) and A5 (950-series) NPU platforms.

## Memory Hierarchy

| Component | A2A3 | A5 | Notes |
|-----------|------|-----|-------|
| Unified Buffer (UB) | 192KB | 256KB | A5 has 33% more UB |
| L1 Cache | 512KB | 512KB | Same |
| L0C (Accumulator) | 128KB | 256KB | A5 has 2x L0C |
| L0A/L0B | 64KB each | 64KB each | Same |

## Execution Model

| Aspect | A2A3 | A5 |
|--------|------|-----|
| Pipeline | Decoupled, scheduler-bound | Multi-issue, Out-of-Order (OOO) |
| Vector Unit | Register-based | Register-based with hardware renaming |
| Vector Length | 256 bytes | 256 bytes (8 DataBlocks × 32B) |
| Dual EXU | No | Yes (EXU0/EXU1) |

## Computation Power (A5)

| Data Type | Peak Throughput |
|-----------|-----------------|
| fp32 | 128 elements/cycle (dual EXU) |
| fp16 | 256 elements/cycle |
| int8 | 512 elements/cycle |

## Cross-Core Synchronization

> **Important Clarification**: A5 does NOT use the same cross-core sync APIs as A2A3, but it DOES support cross-core synchronization through a different mechanism (SSBUF-based intra-block signaling).

### A2A3 Cross-Core Sync (Legacy)
- **Signal**: `CrossCoreSetFlag` / `set_cross_core`
- **Wait**: `CrossCoreWaitFlag` / `wait_flag_dev` (SU-level blocking)
- **Data Path**: L0C → GM → UB/L1 (two-hop via Global Memory)
- **Behavior**: Cross-core flags with GM staging buffer (`GM_SLOT_BUFFER`)

### A5 Cross-Core Sync (New)
- **Signal**: `set_intra_block`
- **Wait**: `wait_intra_core` (per-pipeline stall, more granular)
- **Data Path**: Producer → Consumer SRAM directly (one-hop, zero-copy)
- **Buffer**: SSBUF (Shared Synchronization Buffer) with VEC_FIFO/MAT_FIFO

### Key Differences

| Feature | A2A3 | A5 |
|---------|------|-----|
| `CrossCoreSetFlag` | ✅ Supported | ❌ Not available |
| `CrossCoreWaitFlag` | ✅ Supported | ❌ Not available |
| `set_intra_block` | ❌ N/A | ✅ Supported |
| `wait_intra_core` | ❌ N/A | ✅ Supported |
| Data hops | 2 (via GM) | 1 (direct) |
| Auto TFREE | ✅ Yes | ❌ Manual required |

## Data Movement Instructions

### A5 Cube↔Vector Communication
- **C2V (Cube→Vector)**: `TMOV` moves data from Cube to Vector UB via VEC_FIFO
- **V2C (Vector→Cube)**: `TINSERT` moves data from Vector to Cube L1 via MAT_FIFO
- **Cleanup**: Manual `TFREE` required after consuming data (no auto-free)

### A2A3 Data Movement
- All cross-core data passes through Global Memory (GM)
- `GM_SLOT_BUFFER` serves as staging area
- Auto TFREE on consumption

## ISA Naming Conventions

| Operation | A2A3 | A5 |
|-----------|------|-----|
| Vector Add | `TADD`, `VADD` | `RV_VADD` |
| Vector Sub | `TSUB`, `VSUB` | `RV_VSUB` |
| Vector Mul | `TMUL`, `VMUL` | `RV_VMUL` |
| Convert | `VCONV` | `RV_VCVT` |

## Summary

A5 is the newer, higher-performance architecture with:
- **More memory**: Larger UB (256KB) and L0C (256KB)
- **Faster execution**: OOO, dual EXU, hardware register renaming
- **Simpler data paths**: One-hop zero-copy vs two-hop GM staging
- **Different sync model**: SSBUF-based `set_intra_block`/`wait_intra_core` replaces the older `CrossCoreSetFlag`/`CrossCoreWaitFlag`

The sync mechanism change is a design improvement, not a removal of capability. A5's intra-block signaling is more granular (per-pipeline vs SU-level) and avoids the GM round-trip overhead.
