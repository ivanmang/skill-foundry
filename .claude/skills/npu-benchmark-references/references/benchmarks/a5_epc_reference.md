# A5 (Ascend910_9599) Instruction EPC Reference

Collected April 2026 via simulator (sim mode, `-v a5`).
CANN: `9.0.0-alpha.1`. SOC: `Ascend910_9599`.
Metric: **EPC = valid_rows × valid_cols / simd_cycles** (VEC) or **/ mac_cycles** (MTX=tmatmul)

CSV source: `/home/ivanmang/pto-isa/a5_benchmark.csv`
Collection script: `/home/ivanmang/pto-isa/collect_a5_benchmark.py`

> **Status**: Collection in progress (April 2026). Data below reflects partial run.
> Update this file when `collect_a5_benchmark.py` completes.
>
> **Theoretical predictions**: For pre-simulation estimates, use the
> [A5 Vector Pipeline Model](../architecture/a5-vector-pipeline.md) | [A5 Core Architecture](../architecture/a5-core.md) | [Performance Prediction](../performance/prediction.md)
> and the companion [`predictor.py`](../performance/predictor.py) tool.

---

## A5 vs A2A3 Metric Differences

| Field | A2A3 | A5 |
|---|---|---|
| Tick metric | `system total ticks` | `kernal total ticks` (kernel-only, no dispatch) |
| VEC perf | N/A | `rvec_veccore0_simd_busy_cycle` (quick aggregate, **includes icache prefetch**) |
| VEC perf (accurate) | N/A | `vf_real_execute_time` from `instr_log.dump` VF line (**excludes icache prefetch**) |
| MTX perf | N/A | `cube.cube_cubecore0_mac_busy_cycle` |
| EPC denominator | `system_ticks` | `simd_cycles` (VEC) or `mac_cycles` (MTX) |
| Sim time/case | ~5-10s | ~50s (32 AIC init overhead) |

---

## Partial EPC Data (tabs, from initial run)

| Instruction | dtype | tile | valid | kernal_ticks | simd_cycles | EPC (simd) |
|---|---|---|---|---|---|---|
| `tabs` | float | 64×64 | 64×64 (inPlace=True) | 3080 | 432 | **9.48** |
| `tabs` | float | 64×64 | 64×64 (inPlace=False) | 3160 | 432 | **9.48** |
| `tabs` | half | 64×64 | 64×64 (inPlace=True) | 2566 | 432 | **9.48** |
| `tabs` | half | 64×64 | 64×64 (inPlace=False) | 2581 | 432 | **9.48** |

> **A5 tabs EPC ≈ 9.5 elements/simd_cycle** (vs A2A3 system_ticks-based EPC ≈ 1.8)
> The difference reflects different denominators: A5 uses SIMD active cycles (not wall ticks).

---

## CSV Columns

```
testcase, gtest, soc,
src_dtype, dst_dtype,
tile_rows, tile_cols, valid_rows, valid_cols,
kernal_ticks, system_ticks, simd_cycles, mac_cycles,
total_elements, epc
```

- `epc = total_elements / simd_cycles` for VEC instructions
- `epc = total_elements / mac_cycles` for tmatmul (MTX)
- EPC is blank if neither simd_cycles nor mac_cycles found in log

---

## Parser Notes (A5 differences from A2A3)

| Testcase | A2A3 | A5 |
|---|---|---|
| `tadd` dims | 2 NxN pairs | **4 NxN pairs** (last = valid) |
| `tmatmul` fn | `TmatmulBiasTest<OUT,A>(M,K,N)` | `tmatmul_test<OUT,A,B,key>(M,K,N)` (lowercase) + `tmatmul_bias_test<>()` |
| `tcolsum` | `TCOLSUMTestFramework<caseId,T,srcRow,srcValidRow,dstRow,col,validCol>` | same (7 args, different from rowsum) |
| `tstore` names | `ND_float_...` | `case1, case2...` + `fp4case1...` |
| `tmov` body | `test_tmov<...,tR,tC>` | `constexpr uint32_t M = ...; N = ...;` |
| `tcvt` | `saturation_*` + `nonsattorch_*` | only `saturation_*` (6 cases) |

---

## Full Summary Table

> To be filled when `collect_a5_benchmark.py` run completes.

| Instruction | Cases | Avg EPC (simd/mac) | Notes |
|---|---|---|---|
| `tabs` | 4 | ~9.48 | (partial data) |
| `tadd` | 13 | TBD | |
| `tsub` | TBD | TBD | |
| `tmul` | TBD | TBD | |
| `tdiv` | TBD | TBD | |
| `tneg` | TBD | TBD | |
| `texp` | TBD | TBD | |
| `tlog` | TBD | TBD | |
| `trsqrt` | TBD | TBD | |
| `tsqrt` | TBD | TBD | |
| `trecip` | TBD | TBD | |
| `trelu` | TBD | TBD | |
| `tmax` | TBD | TBD | |
| `tmin` | TBD | TBD | |
| `tcvt` | 6 | TBD | `saturation_*` only |
| `tquant` | 6 | TBD | |
| `trowsum` | 20 | TBD | Row reduction |
| `tcolsum` | 16 | TBD | 7-param framework |
| `tmatmul` | 24 | TBD | EPC from mac_cycles |
| `tload` | 12 | TBD | |
| `tstore` | 15 | TBD | |
| `tassign` | 1 | — | May SIGSEGV (skip) |
| `tfillpad` | 13 | TBD | |
| `tmov` | 13 | TBD | |
