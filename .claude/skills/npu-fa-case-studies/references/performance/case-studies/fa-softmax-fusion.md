# Flash Attention Softmax: Fused vs Unfused Performance Analysis

Cycle-accurate comparison of handwritten fused softmax vs PTO tile-macro softmax on A5 (Ascend910_9599), using the same repository (`csjlchen/pto-isa`, branch `fa_a5_opt`) and FIFO configuration (GM-path, default).

**Source**: `kernels/manual/a5/flash_atten/pto_macro_fa_softmax.hpp`
**Config**: H=128, S0=128, S1=1024 (4 S1 tiles of 256)

---

## 1. Results Summary

| Metric | Unfused | Fused | Delta | % Change |
|--------|---------|-------|-------|----------|
| **System total ticks** | **31,688** | **26,588** | **-5,100** | **-16.1%** |
| AIC kernel_ticks | 30,100 | 25,072 | -5,028 | -16.7% |
| AIV0 kernel_ticks | 31,472 | 26,371 | -5,101 | -16.2% |
| AIV1 kernel_ticks | 31,463 | 26,370 | -5,093 | -16.2% |
| TFLOPS | 0.113 | 0.137 | +0.024 | +20.7% |
| VF count (per AIV) | 43 | 27 | -16 | -37.2% |

**Bottleneck shift**: Before fusion AIV was critical path (31,472 > 30,100). After fusion AIC becomes bottleneck (25,072 < 26,371). The kernel is now compute-balanced.

---

## 2. AIV (Vector) Breakdown — Where Fusion Helps

| Metric (veccore0) | Unfused | Fused | Delta | % |
|--------------------|---------|-------|-------|---|
| **SIMD busy cycles** | **19,104** | **6,476** | **-12,628** | **-66.1%** |
| EXU instructions | 16,532 | 4,420 | -12,112 | -73.3% |
| LD instructions | 8,258 | 2,328 | -5,930 | -71.8% |
| ST instructions | 5,546 | 1,698 | -3,848 | -69.4% |
| SU (scalar) instructions | 4,730 | 568 | -4,162 | -88.0% |
| icache_miss cycles | 1,374 | 0 | -1,374 | -100% |
| UB read traffic (bytes) | 1,999,360 | 612,352 | -1,387,008 | -69.4% |
| UB write traffic (bytes) | 1,168,640 | 301,568 | -867,072 | -74.2% |
| vloop_stall cycles | 3,361 | 849 | -2,512 | -74.7% |
| phy_vreg_stall cycles | 287 | 1,676 | +1,389 | +484% |
| MTE3 busy | 5,464 | 4,372 | -1,092 | -20.0% |

### Why SIMD drops 66%

The unfused path generates 5 tile macros per softmax iteration, each expanding into its own VF with full-tile UB reads/writes:

```
TROWMAX(max, X, tmp)          →  VF: load all X, reduce rows → write max
TROWEXPANDSUB(tmp, X, max)    →  VF: load all X + max, sub → write tmp
TMULS(tmp, tmp, scale)        →  VF: load tmp, mul → write tmp
TEXP(P, tmp)                  →  VF: load tmp, exp → write P
TROWSUM(sum, P, tmp)          →  VF: load P, reduce rows → write sum
TCVT(x_exp, P)                →  VF: load P, cvt → write x_exp
```

Each pass reads/writes the full 128×128 fp32 tile (64 KB) from UB, requiring ~128 load + ~128 store instructions per pass.

The fused path replaces all of this with **2 register-resident loops** in a single `__VEC_SCOPE__`:

**Pass 1 — Row max** (loop over rows, 2 rows/iteration):
```cpp
vlds(even, odd, src, 128, DINTLV_B32, POST_UPDATE);  // load 2 rows
vmax(max, even, odd, pg);           // horizontal max pair
vcmax(row_max, max, pg);            // cross-lane reduce to scalar
vstus(ureg, 1, row_max, ptr, POST_UPDATE);  // store 1 scalar
```

**Pass 2 — Exp + sum + cvt + store** (loop over rows, 2 rows/iteration):
```cpp
vlds(max_0, ptr, 1, BRC_B32, POST_UPDATE);  // broadcast row max
vmuls(max_0, max_0, scale, pg);              // scale max
vlds(r0, r1, src, 128, DINTLV_B32, POST_UPDATE);  // load 2 half-rows
vmuls(r0, r0, scale, pg);           // scale data
vmuls(r1, r1, scale, pg);
vexpdif(r0, r0, max_0, pg, PART_EVEN);  // exp(x*scale - max*scale) in one op
vexpdif(r1, r1, max_0, pg, PART_EVEN);
vadd(add0, r0, r1, pg);             // pairwise sum for row total
vcadd(sum0, add0, pg);              // cross-lane reduce
vstus(ureg, 1, sum0, sum_ptr, POST_UPDATE);  // store sum scalar
vcvt(fp16_0, r0, pg, ROUND_R, RS_ENABLE, PART_EVEN);  // fp32→fp16 in-register
vcvt(fp16_1, r1, pg, ROUND_R, RS_ENABLE, PART_ODD);
vor(fp16_0, fp16_0, fp16_1, pg);    // merge even/odd lanes
vsts(fp16_0, dst, 128, NORM_B16, pg, POST_UPDATE);  // store fp16 result
```

Key fused-path advantages:
- **`vexpdif`**: computes `exp(a - b)` in one instruction (no separate SUB + EXP)
- **In-register accumulation**: row sums stay in vector registers, no UB round-trip
- **Streamed convert + store**: `vcvt` + `vor` + `vsts` in the same loop body — no separate TCVT VF
- **No full-tile temporaries**: eliminates the `tmp_float` and `p_tile_f32` UB allocations

### Why UB traffic drops 69-74%

Unfused requires **5 full-tile passes** through UB (each = 64 KB read + 64 KB write for 128×128 fp32):
- Total UB traffic ≈ 5 × 2 × 64 KB = 640 KB per softmax call

Fused requires **2 passes** (max pass reads tile once; exp pass reads tile once + stores fp16):
- Total UB traffic ≈ 2 × 64 KB read + 32 KB write (fp16) ≈ 160 KB per softmax call

Measured: 1,999 KB → 612 KB reads, 1,169 KB → 302 KB writes.

### Why icache misses disappear

43 VFs → 27 VFs means less instruction code. The tile macro expansions generate many small VFs with different instruction sequences. The fused `__VEC_SCOPE__` is a single, compact loop that fits entirely in icache.

---

## 3. AIC (Cube) Breakdown — Mostly Unchanged

| Metric (cubecore0) | Unfused | Fused | Delta | % |
|---------------------|---------|-------|-------|---|
| MTE2 busy | 20,200 | 19,147 | -1,053 | -5.2% |
| CUBE busy | 8,545 | 8,592 | +47 | +0.5% |
| MTE1 busy | 5,267 | 5,321 | +54 | +1.0% |
| FIXP busy | 4,606 | 3,876 | -730 | -15.9% |
| CCU scalar | 4,994 | 5,130 | +136 | +2.7% |

AIC does the QK matmul and PV matmul — these are identical in both versions. The 5% MTE2 reduction comes from less UB contention (AIV's reduced UB traffic frees shared bandwidth). FIXP drops 16% because it writes results to UB with less contention from AIV's stores.

---

## 4. VF Structure Comparison

### Unfused: 43 VFs (repeating 5-VF pattern per S1 tile)

```
VF 1:    441 ticks  (init softmax: TROWMAX, etc.)
VF 2:    426 ticks  (intermediate tile op)
VF 3:  1,064 ticks  ← main softmax expansion (TROWEXPANDSUB+TEXP+TROWSUM)
VF 4:    116 ticks  (TCVT cleanup)
VF 5:    109 ticks  (small)
  ... repeats 5 VFs per S1 tile × 8 iterations (init + 7 streaming)
VF 41:   515 ticks
VF 42:   495 ticks
VF 43:   634 ticks  (GU/store-back)
```

The 1,064-tick VFs are the bottleneck — each is a full tile expansion of softmax via TEXP.

### Fused: 27 VFs (repeating 3-VF pattern per S1 tile)

```
VF 1:  385 ticks  (init softmax, fused: max + exp + sum + cvt in one scope)
VF 2:  137 ticks
VF 3:  109 ticks
  ... repeats 3 VFs per S1 tile × 8 iterations
VF 25: 495 ticks
VF 26: 495 ticks
VF 27: 634 ticks  (GU/store-back, same as unfused)
```

The 1,064-tick VFs are eliminated entirely. The fused VFs are 385-482 ticks — **55-64% fewer cycles** than the unfused softmax VFs.

---

## 5. Per-VF PMU Deep Dive (VF 1: Init Softmax)

| PMU Counter | Unfused VF1 | Fused VF1 | Notes |
|-------------|-------------|-----------|-------|
| kernel_ticks | 441 | 385 | 12.7% faster |
| EXU dispatched | 418 | 386 | Fewer compute instructions |
| LD dispatched | 128 | 96 | Fewer loads (no full-tile reads) |
| ST dispatched | 32 | 98 | More stores (streamed output) |
| SU dispatched | 165 | 8 | **95% fewer** scalar instructions |
| fe_bound cycles | 452 | 183 | Less frontend stall |
| sreg_stall cycles | 191 | 50 | Less scalar dependency |
| idu_ports_stall.asu | 132 | 4 | Almost no ASU contention |
| vloop_stall | 111 | 24 | Tighter loops |
| phy_vreg_stall | 0 | 193 | Fused uses more simultaneous registers |
| lnexp instructions (exq0) | 0 | 32 | Fused uses vexpdif (LNEXP unit) |
| mul instructions (exq0) | 0 | 48 | Fused scales inline |
| slide instructions (exq0) | 128 | 64 | Fewer slide/reduce ops |

Key observations:
- **Scalar overhead eliminated**: 165 → 8 SU instructions. Tile macros generate many scalar address calculations; fused uses `POST_UPDATE` pointer increments.
- **LNEXP unit engaged**: Fused dispatches 32 LNEXP instructions (for `vexpdif`); unfused dispatches 0 in VF1 (EXP is in a separate later VF).
- **Register pressure trade-off**: Fused has 193 cycles of `phy_vreg_stall` (holding more live values in registers), while unfused has 0 (spills to UB instead). This is a classic fusion trade-off — register pressure vs memory traffic.

---

## 6. Implications for VF Fusion Debugging

This analysis establishes baseline expectations for what good fusion looks like in PMU counters:

### Indicators of successful fusion
1. **VF count drops significantly** (43 → 27 here, ~37%)
2. **SIMD busy drops disproportionately** (66% vs 16% end-to-end, because multiple passes merge)
3. **UB traffic drops** (read/write grant sizes, `ldu_busy`, `stu_busy`)
4. **icache_miss → 0** (fewer, more compact VFs)
5. **Scalar instructions drop 80%+** (tile macro overhead eliminated)
6. **Frontend stall (`fe_bound`) drops** (less code, tighter loops)

### Indicators of fusion overhead (acceptable trade-offs)
1. **`phy_vreg_stall` increases** (more simultaneous live values)
2. **`uop_split` stalls may appear** (complex fused instructions)
3. **`shq_stall` may increase** (more store-after-load dependencies in tight loop)

### When fusion doesn't help the end-to-end
- If AIC is already the bottleneck, AIV fusion only helps when the kernel is AIV-bound
- Here, the 16.1% end-to-end speedup is limited by AIC (25,072 ticks) catching up to AIV (26,371)
- For larger S1 (more tiles), the benefit compounds since each tile saves ~5,100 ticks

### Applying to compiler-generated fusion (TADD/TMUL/TSUB/TQUANT)
When the PTO compiler fuses multiple tile ops into a single VF:
- Check VF count in `perf_pmu_per_vf.log` — should decrease
- Check `c_stat_ub_ldu_grant_size` / `c_stat_ub_stu_grant_size` — should decrease proportionally to eliminated passes
- Check `c_instr_exq0_fu_lnexp` — if LNEXP-capable ops are fused, they should appear
- If `phy_vreg_stall` grows > 500 cycles per VF, register spilling may negate fusion benefit
- If `icache_miss` stays high after fusion, the fused VF code is too large

---

## 7. Reproducing This Analysis

```bash
cd /path/to/csjlchen/pto-isa/kernels/manual/a5/flash_atten

# Toggle fusion in pto_macro_fa_softmax.hpp:
#   #define USE_MANUAL 1  → fused
#   #define USE_MANUAL 0  → unfused (PTO tile macros)

# Set up environment
source /path/to/cann/set_env.sh
export CAMODEL_LOG_PATH="/path/to/output/logs"
mkdir -p "$CAMODEL_LOG_PATH"

# Run simulation
bash run.sh -r sim -v Ascend910_9599 -c case_float_H_128_S0_128_S1_1024

# Compare key metrics
head -60 "$CAMODEL_LOG_PATH/core0_summary_log"
grep "vf id:" "$CAMODEL_LOG_PATH/0.core0.veccore0.perf_pmu_per_vf.log"
```

**Log locations used for this analysis:**
- Fused: `pto-isa/verification/logs/fa_csjlchen_fused/`
- Unfused: `pto-isa/verification/logs/fa_csjlchen_unfused/`

---

## 8. Related Documents

- [Flash Attention Pipeline Bottleneck Analysis](fa-pipeline-bottleneck.md) — Full AIC/AIV debug dump analysis (275 files)
- [A5 Vector Pipeline Model](../../architecture/a5-vector-pipeline.md) — Pipeline stages, EXU sub-units, throughput tables
- [A5 Core Architecture](../../architecture/a5-core.md) — Memory hierarchy, data flow paths
- [VF Latency Extraction](../vf-latency.md) — Per-VF cycle measurement methodology
- [Log Analysis](../log-analysis.md) — PMU counter reference and dump enablement
