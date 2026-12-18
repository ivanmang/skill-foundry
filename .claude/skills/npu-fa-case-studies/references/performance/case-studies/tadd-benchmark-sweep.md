# TADD Benchmark Sweep: Size and Layout Effects on Performance

Systematic benchmark of element-wise addition (TADD, `dst = src0 + src1`) across 6 configurations
on A5 (Ascend910_9599), demonstrating how data layout and problem size affect IPC, EPC, and
bottleneck identification. All tests use fp32.

**Related documents:**
- [A5 Core Architecture](../../architecture/a5-core.md) — Memory hierarchy, MTE bandwidths
- [Vector Pipeline Model](../../architecture/a5-vector-pipeline.md) — Pipeline stages, throughput tables
- [Performance Prediction](../prediction.md) — Bottleneck analysis methodology
- [Validated Results](../validated-results.md) — All profiling results

---

## 11. TADD Benchmark Sweep: Size and Layout Effects on Performance

This section provides a systematic benchmark of TADD (element-wise addition, `dst = src0 + src1`)
across 6 configurations to demonstrate how **data layout** and **problem size** affect IPC, EPC,
and the overall bottleneck. All tests use fp32 data. This is a worked example that agents
should follow when analyzing any kernel's performance.

### 11.1 Test Configurations

All configurations process fp32 element-wise addition with 2 inputs + 1 output.
Each input is a tile of size `rows × cols` stored contiguously in UB.

| # | Config | Rows | Cols | Elements | Size/input | Test Case Name |
|---|--------|------|------|----------|-----------|----------------|
| 1 | 64×64 | 64 | 64 | 4,096 | 16 KB | `case_float_64x64_64x64_64x64_64x64` |
| 2 | 64×128 | 64 | 128 | 8,192 | 32 KB | `case_float_64x128_64x128_64x128_64x128` |
| 3 | 64×256 | 64 | 256 | 16,384 | 64 KB | `case_float_64x256_64x256_64x256_64x256` |
| 4 | 1×4096 | 1 | 4096 | 4,096 | 16 KB | `case_float_1x4096_1x4096_1x4096_1x4096` |
| 5 | 1×8192 | 1 | 8192 | 8,192 | 32 KB | `case_float_1x8192_1x8192_1x8192_1x8192` |
| 6 | 1×16384 | 1 | 16384 | 16,384 | 64 KB | `case_float_1x16384_1x16384_1x16384_1x16384` |

### 11.2 Raw Results

| Config | kernel ticks | VEC busy | MTE2 | MTE3 | Scalar busy | Bottleneck unit |
|--------|:-----------:|:--------:|:----:|:----:|:-----------:|:---------------:|
| 64×64 | 3696 | 435 | 1522 | 828 | 1143 | MTE2 |
| 64×128 | 5367 | 499 | 2591 | 1370 | 2100 | MTE2 |
| 64×256 | 8789 | 627 | 4790 | 2461 | 1171 | MTE2 |
| 1×4096 | 3428 | 172 | 1517 | 828 | 1083 | MTE2 |
| 1×8192 | 5175 | 306 | 2591 | 1370 | 2026 | MTE2 |
| 1×16384 | 8744 | 578 | 4786 | 2485 | 1095 | MTE2 |

**All 6 configurations are MTE2-bound.** The compute path (VEC) is never the bottleneck.

### 11.3 Derived Metrics: IPC and EPC

Definitions:
- **IPC (Instructions Per VEC Cycle)** = RVEC_EX instructions only / VEC busy cycles. **Only EXU compute instructions are counted** (e.g., VADD, VMUL, PLT, VEXP). Loads (VLD), stores (VST), and scalar unit (SU/ASU) instructions are **excluded**. Maximum theoretical IPC = 2 (dual-issue EXU0 + EXU1).
- **EPC_vec (Elements Per VEC Cycle)** = total elements / VEC busy cycles (VEC phase only)
- **EPC_kernel (Elements Per Kernel Cycle)** = total elements / kernel total ticks (end-to-end)

| Config | RVEC_EX instrs | Total dispatched | IPC (EX-only) | EPC_vec | EPC_kernel |
|--------|:--------------:|:----------------:|:-------------:|:-------:|:----------:|
| 64×64 | 128 | 453 | 0.29 | 9.4 | 1.11 |
| 64×128 | 256 | 773 | 0.51 | 16.4 | 1.53 |
| 64×256 | 512 | 1413 | 0.82 | 26.1 | 1.86 |
| 1×4096 | 128 | 327 | 0.74 | 23.8 | 1.19 |
| 1×8192 | 256 | 647 | 0.84 | 26.8 | 1.58 |
| 1×16384 | 512 | 1287 | 0.89 | 28.3 | 1.87 |

**Why IPC is low for TADD:** Each TADD iteration has only 2 EX instructions (PLT + VADD) out of 5 total instructions (2 VLD + PLT + VADD + VST). The remaining 3 are LD/ST operations handled by LSU, not counted in IPC. TADD is fundamentally memory-bound, not compute-bound, so low EX-only IPC is expected.

**Peak theoretical EPC_vec for fp32 VADD** = 64 elem/VREG × 2 (dual-issue) = 128 elem/cyc.
Best achieved: 28.3 elem/cyc (22% of theoretical peak) for 1×16384.

### 11.4 Loop Structure Analysis (from IFU Dumps)

The compiler generates fundamentally different loop structures for multi-row vs single-row tiles:

**64-row layouts (nested loops):**
```
RV_VLOOPv2 layer=0010 iterNum=64    ← outer loop over 64 rows
  RV_SMOV                           ← scalar address update per row (ASU)
  RV_SNOP                           ← alignment NOP (ASU)
  RV_VLOOPv2 layer=0001 iterNum=K   ← inner loop over K VREGs per row
    RV_VLD (src0)
    RV_VLD (src1)
    RV_PLT
    RV_VADD
    RV_VST

Where K = cols / 64:
  64×64:  K=1  (8 instrs/outer, 5 instrs/inner)
  64×128: K=2
  64×256: K=4
```

**1-row layouts (flat loop):**
```
RV_VLOOPv2 layer=0001 iterNum=N    ← single flat loop over N VREGs
  RV_VLD (src0)
  RV_VLD (src1)
  RV_PLT
  RV_VADD
  RV_VST

Where N = cols / 64:
  1×4096:  N=64  (5 instrs/iter, NO scalar overhead)
  1×8192:  N=128
  1×16384: N=256
```

**Key structural difference:** The 64-row layout adds 2 scalar instructions (SMOV + SNOP)
per outer iteration plus the outer VLOOPv2 header overhead. The 1-row layout eliminates
all per-iteration scalar overhead because the flat loop uses auto-incrementing addresses
without explicit scalar address updates.

### 11.5 Per-Iteration Cycle Analysis

| Config | Loop type | Inner iters | VF overhead (est) | Loop body cycles | Cycles/iter |
|--------|-----------|:-----------:|:-----------------:|:----------------:|:-----------:|
| 64×64 | nested 64×1 | 64 | ~51 | 384 | **6.0** |
| 64×128 | nested 64×2 | 128 | ~51 | 448 | **3.5** |
| 64×256 | nested 64×4 | 256 | ~51 | 576 | **2.25** |
| 1×4096 | flat 64 | 64 | ~40 | 132 | **2.06** |
| 1×8192 | flat 128 | 128 | ~40 | 266 | **2.08** |
| 1×16384 | flat 256 | 256 | ~40 | 538 | **2.10** |

**Why 64×64 is 3× slower per-iteration than 1×4096 (same data size):**

The 64×64 loop runs at 6 cycles/iter because the inner loop has only K=1 iteration,
so every outer iteration pays the SMOV + SNOP + VLOOPv2 overhead, AND the
VLD→VADD dependency chain (6-cycle critical path) cannot be hidden — the next
iteration's VLDs can't start until the address register is updated by SMOV.

The 1×4096 loop runs at ~2 cycles/iter because:
1. **No scalar overhead** — auto-incrementing addresses eliminate SMOV/SNOP
2. **Zero `c_cycle_shq_ex_src_bound_by_ld`** — deep pipelining hides the VLD→VADD
   dependency across iterations (iteration N's VADD uses VLD data from N-3,
   while N+1's VLDs are already in flight)
3. **Higher dual-issue rate** — 5 instructions per iteration dispatch in 2 cycles

**As inner K grows, the nested loop approaches flat performance:**
- K=2 (64×128): 3.5 cyc/iter — the inner loop amortizes the scalar overhead
- K=4 (64×256): 2.25 cyc/iter — nearly as good as flat 2.10

### 11.6 PMU Counter Comparison

| PMU Counter | 64×64 | 1×4096 | Interpretation |
|-------------|:-----:|:------:|----------------|
| `c_cycle_shq_ex_src_bound_by_ld` | **256** | **0** | 64-row: EX stalls 59% of VEC time waiting for LD data |
| `c_slot_idu_disp_rvecsu` | 130 | 5 | 64-row: 2 scalar instrs per iter × 64 + loop overhead |
| `c_exq0_empty` | 371 | 108 | 64-row: EXQ idle 85% of time; 1-row: 63% — better utilization |
| `c_ldq_ld_issue_eq2` | 64 | 60 | Both achieve ~60-64 dual-load cycles |
| `c_shq_st_issue_eq1` | 64 | 64 | Both issue exactly 64 stores (one per VREG) |
| `c_cycle_phy_vreg_stall` | 0 | 0 | No register pressure in either case |

### 11.7 MTE Bandwidth Scaling

Since all configs are MTE2-bound, the MTE2 cycles scale linearly with data size:

| Input size | MTE2 measured | MTE2 model (`381 + bytes/29.5`) | Error |
|-----------|:------------:|:-------------------------------:|:-----:|
| 16 KB (32 KB total for 2 inputs) | 1517-1522 | 381 + 32768/29.5 = 1492 | +1.7-2.0% |
| 32 KB (64 KB total) | 2591 | 381 + 65536/29.5 = 2602 | -0.4% |
| 64 KB (128 KB total) | 4786-4790 | 381 + 131072/29.5 = 4824 | -0.7% |

The MTE2 model `cycles = 381 + data_bytes / 29.5` matches within 2% for these sizes.
Note that 64-row and 1-row configs with the same data size produce essentially identical
MTE2 cycles — the GM→UB transfer is layout-agnostic (contiguous DMA).

### 11.8 Expected vs Actual Bottleneck

**Expected bottleneck (theoretical prediction):**

For TADD, the arithmetic intensity (AI) is extremely low:
```
AI = 1 FLOP / (2 × 4B reads + 1 × 4B write) = 1/12 = 0.083 FLOPs/byte
```
This is far below the roofline crossover for any reasonable compute throughput,
so the kernel is **expected to be memory-bound (MTE2-bound)** — confirmed by all 6 runs.

**Actual bottleneck breakdown (as % of kernel ticks):**

| Config | MTE2 % | VEC % | MTE3 % | Scalar % | Overhead % |
|--------|:------:|:-----:|:------:|:--------:|:----------:|
| 64×64 | 41% | 12% | 22% | 31% | ~6% |
| 64×128 | 48% | 9% | 26% | 39% | ~5% |
| 64×256 | 55% | 7% | 28% | 13% | ~3% |
| 1×4096 | 44% | 5% | 24% | 32% | ~5% |
| 1×8192 | 50% | 6% | 26% | 39% | ~4% |
| 1×16384 | 55% | 7% | 28% | 13% | ~3% |

Note: percentages sum > 100% because MTE2, VEC, and MTE3 are sequential in this
non-double-buffered kernel. The scalar unit runs in parallel with MTE2/MTE3.

### 11.9 Optimization Recommendations for TADD

**Optimization 1: Double-buffering (MTE2 ↔ VEC overlap) — HIGHEST IMPACT**

The biggest win is overlapping MTE2 data transfer with VEC compute. Currently the
kernel does: `TLOAD → set_flag/wait_flag → TADD → set_flag/wait_flag → TSTORE`,
which fully serializes MTE2, VEC, and MTE3.

With double-buffering:
```
Iteration 1: MTE2(tile_0)
Iteration 2: MTE2(tile_1) || VEC(tile_0)
Iteration 3: MTE2(tile_2) || VEC(tile_1) || MTE3(tile_0)
...
```
This would hide VEC latency entirely (since VEC << MTE2) and approach the
MTE2-limited throughput: ~29.5 B/cycle sustained.

Estimated speedup for 64KB: kernel_ticks ≈ MTE2 + MTE3 + overhead ≈ 4790 + 2461 + 200 ≈ 7451
vs current 8789 → **~15% improvement** (limited because MTE3 still serialized).

Full triple-buffering (MTE2 || VEC || MTE3) would yield: max(MTE2, MTE3, VEC) + startup
≈ 4790 + overhead ≈ 5000 → **~43% improvement.**

**Optimization 2: Prefer flat (1-row) tile layouts when possible — MEDIUM IMPACT**

For the VEC phase specifically, flat layouts are 2-3× faster than multi-row layouts
at the same data size. For 16KB: 172 vs 435 VEC cycles (2.5× better).

However, since TADD is MTE2-bound, this doesn't help end-to-end much
(3428 vs 3696 = only 7% for 16KB). But for compute-heavy kernels (TMUL chains,
TEXP, Newton-Raphson), the VEC efficiency of flat layouts would matter significantly.

**Optimization 3: Increase tile size to amortize fixed overhead — LOW IMPACT**

VF overhead is ~40-51 cycles regardless of problem size. For small tiles (16KB),
this is ~1.3% of kernel time. For large tiles (64KB), it's ~0.5%. Not significant.

**Optimization 4: For nested loops, maximize inner loop iteration count**

If you must use multi-row layouts, make the column dimension as wide as possible
to increase the inner loop K. At K=4 (64×256), the per-iteration cost drops to
2.25 cycles, approaching the flat loop's 2.10. At K=1 (64×64), the per-iteration
cost is 6.0 — almost 3× worse.

### 11.10 How to Reproduce This Analysis for Any Kernel

1. **Identify the configurations to test.** Vary one dimension at a time (size, layout, dtype).
   Keep all other factors constant.

2. **Run each configuration** and save logs:
   ```bash
   python3 run_st.py -r sim -v a5 -t <test> -g '<TestClass>.<case_name>'
   cp build/<TestClass>.<case_name>/core0_summary_log logs/<label>/
   cp build/<TestClass>.<case_name>/0.core0.veccore0.perf_pmu.log logs/<label>/
   ```

3. **Extract key metrics** from `core0_summary_log`:
   - `kernal total ticks` (end-to-end), `rvec_veccore0_simd_busy_cycle` (VEC),
     `mte2_veccore0_su_busy_cycle` (MTE2), `mte3_veccore0_su_busy_cycle` (MTE3)

4. **Compute IPC and EPC:**
   - Count dispatched instructions from `c_slot_idu_disp_total` in `perf_pmu.log`
   - `IPC = dispatched / VEC_busy`
   - `EPC_vec = total_elements / VEC_busy`
   - `EPC_kernel = total_elements / kernel_ticks`

5. **Identify the bottleneck:**
   - If MTE2 >> VEC: **memory-bound** → optimize data transfer (double-buffering)
   - If VEC >> MTE2: **compute-bound** → check which sub-unit/dependency is limiting
   - Check `c_cycle_shq_ex_src_bound_by_ld`: high = dependency-bound (VLD→VADD)
   - Check `c_cycle_phy_vreg_stall`: high = register-pressure-bound

6. **Propose optimizations** targeting the bottleneck:
   - Memory-bound: double-buffer, increase DMA burst size, overlap MTE2/VEC/MTE3
   - Dependency-bound: flatten loops, increase inner-K, add independent work
   - Register-bound: reduce live VREGs, split loop body

---

