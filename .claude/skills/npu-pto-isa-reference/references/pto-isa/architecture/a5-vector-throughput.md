# A5 Vector Throughput Summary

## Key Architecture Facts

- **Vector Datapath:** 256 bytes/cycle per EXU
- **Number of EXUs:** 2 (dual-issue capable)
- **VReg Size:** 256 bytes = 64 × fp32 elements

## VADD (fp32) Throughput

| Metric | Value |
|--------|-------|
| Elements per vreg | 64 |
| EXUs | 2 (dual-issue) |
| **Peak throughput** | **128 elements/cycle** |
| Issue-to-retire latency | 7 cycles |
| Throughput rate | 1 VADD/cycle/EXU |

## Verification Evidence

- **VLD dual-issue:** Confirmed 2×VLD per cycle in testing
- **Calculation:** 64 elements/EXU × 2 EXUs = 128 elements/cycle

## Throughput Formulas

1. **Peak Instruction Throughput:**
   - `tCols × sizeof(src) / 256` (per EXU)
   - Multiply by 2 for dual-issue peak

2. **Effective Compute Throughput:**
   - `total_elements / rvec_veccore0_simd_busy_cycle`

3. **Effective Kernel Throughput:**
   - `total_elements / kernel_total_ticks`

## Data Type Summary (per EXU)

| Type | Bytes | Elements/vreg | Peak (2 EXU) |
|------|-------|---------------|--------------|
| fp32 | 4 | 64 | 128/cycle |
| fp16 | 2 | 128 | 256/cycle |
| bf16 | 2 | 128 | 256/cycle |
| int8 | 1 | 256 | 512/cycle |

## Note on Cross-Core Sync

A5 (300 series) does **NOT** support CrossCoreSetFlag/CrossCoreWaitFlag.
This is a key difference from A2A3 (220 series) which does support cross-core sync.
