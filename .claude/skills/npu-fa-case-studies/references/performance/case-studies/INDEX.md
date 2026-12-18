# Case Studies

Performance analysis case studies on A5 (Ascend910_9599). Each case study is a self-contained
deep dive into a specific kernel or optimization pattern, with full PMU data and analysis.

## Studies

### [Flash Attention Pipeline Bottleneck](fa-pipeline-bottleneck.md)
**Kernel**: Flash Attention (H=128, S0=128, S1=1024)
**Focus**: Cross-core (AIC/AIV) pipeline bottleneck analysis from 275 debug dump files

Key findings:
- AIC bottleneck: MTE2 (GM→L1) at 55.6% — K/V tile loading from DDR
- AIV bottleneck: SIMD at 75.5% — softmax with 40.7% PLT instructions
- FIXP 4× BW asymmetry: reads L0C at 512 B/cyc, writes UB at 128 B/cyc

---

### [Flash Attention Softmax Fusion](fa-softmax-fusion.md)
**Kernel**: Flash Attention softmax (fused vs unfused, `USE_MANUAL` toggle)
**Focus**: Impact of handwritten loop fusion on vector pipeline performance

Key findings:
- SIMD busy cycles drop 66.1% (19,104 → 6,476) with fusion
- UB traffic drops 69-74% (no full-tile temporaries)
- VF count drops 37% (43 → 27), eliminating icache misses entirely
- End-to-end speedup 16.1% (limited by AIC becoming new bottleneck)

---

### [TADD Benchmark Sweep](tadd-benchmark-sweep.md)
**Kernel**: Element-wise TADD across 6 size/layout configurations
**Focus**: How data layout and problem size affect IPC, EPC, and bottleneck

Key findings:
- All 6 configs are MTE2-bound (compute never the bottleneck)
- Flat (1-row) layout achieves ~2 cyc/iter vs 6 cyc/iter for 64-row nested
- As inner iteration count grows, nested loops approach flat performance

---

### [Flash Attention MXFP8 DN Softmax Fusion](fa-mxfp8-dn-softmax-fusion.md)
**Kernel**: Flash Attention MXFP8 DN softmax (fused vs unfused, `--fused` toggle)
**Focus**: Column-reduce (DN) fusion analysis, instruction selection decisions (vexp vs vexpdif vs vmadd)

Key findings:
- Softmax-specific speedup 4.3x (5,122 → 1,187 ticks), end-to-end 11.7% (store-limited)
- DN reduce uses element-wise vmax/vadd (no SLIDE), gains come purely from UB traffic elimination
- `vexpdif` (thpt=4) is 2x slower than `vmuls+vsub+vexp` (thpt=1) — LNEXP bottleneck at 256 vs 128 cyc
- `vmadd` FMA precision diverges from separate vmuls+vsub, amplified by vexp → 3-30% output error
- TQUANT<MXFP8> dominates 74% of remaining AIV time — softmax is now only 4%

---

### [EXU Functional-Unit Interaction Benchmark](exu-fu-interaction-bench.md)
**Kernel**: Handwritten single-VF softmax (all EXU sub-units + SLIDE)
**Focus**: Intra-VF pipeline: EXQ round-robin validation, bottleneck transitions across tile sizes

Key findings:
- Per-FU round-robin confirmed: ADD/MUL/LNEXP split 50/50 across EXQ0/EXQ1; SLIDE 100% EXQ0
- Dominant bottleneck shifts: latency chains (small tiles) → register pressure (large tiles)
- `vreg_stall` accounts for 62% of VEC busy time at 64×128 (419 of 677 cycles)
- SLIDE unit alone = 28.5% of EXQ0 busy time; EXQ1 empty 2.2× more often than EXQ0
- LNEXP round-robin halves throughput conflicts vs a no-alternation scenario

---

## Adding New Case Studies

Each case study should include:
1. Kernel identification (name, tile sizes, dtype)
2. Measured PMU data (from `core0_summary_log` and `perf_pmu.log`)
3. Bottleneck analysis with the [methodology](../prediction.md)
4. Comparison or optimization insights
5. Log locations for reproducibility
