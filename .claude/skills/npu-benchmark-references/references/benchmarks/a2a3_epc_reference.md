# A2A3 (Ascend910B1) Instruction EPC Reference

Collected April 2026 via simulator (sim mode, `-v a3`).
CANN: `9.0.0-alpha.1`. SOC: `Ascend910B1`.
Metric: **EPC = valid_rows × valid_cols / system_total_ticks**

CSV source: `$HOME/pto-isa/a2a3_benchmark.csv` (183 rows)

---

## Summary by Instruction (Average EPC across cases)

| Instruction | Cases | Avg EPC | Notes |
|---|---|---|---|
| `tquant` | 6 | **1.88** | High throughput — quantization hardware path |
| `tabs` | 4 | **1.81** | Simple unary, near-peak |
| `tsqrt` | 4 | **1.66** | |
| `trecip` | 2 | **1.66** | |
| `tlog` | 4 | **1.65** | |
| `texp` | 4 | **1.63** | |
| `tmov` | 11 | **1.45** | Type conversion + bias/scaling variety |
| `tsub` | 4 | **1.42** | |
| `trsqrt` | 4 | **1.38** | |
| `tadd` | 4 | **1.20** | |
| `tmax` | 8 | **1.28** | |
| `tmin` | 8 | **1.27** | |
| `trelu` | 3 | **1.26** | |
| `trowsum` | 20 | **1.00** | Row reduction — bandwidth bound |
| `tload` | 12 | **0.89** | Memory-bound; varies with padding |
| `tdiv` | 5 | **0.89** | |
| `tneg` | 4 | **0.89** | |
| `tmul` | 7 | **0.82** | Mixed tile sizes skew average |
| `tmatmul` | 8 | **0.62** | Compute bound; M×N output |
| `tfillpad` | 13 | **0.41** | Low elems/cycle when valid << tile |
| `tstore` | 13 | **0.22** | Memory-bound; 5D layouts |
| `tcvt` | 9 | **0.08** | 9 of 15 ran (saturation disabled) |

**Missing / not collected:**
- `tassign case1`: SIGSEGV (signal -11) on A2A3 hardware simulator
- `tcvt saturation_*` (6 cases): disabled at compile time — requires `-DENABLE_SATURATION_TESTS`
- `tcolsum`: in curated list but data covered under trowsum family

---

## Representative Case Data

### Element-wise Arithmetic (float, 64×64 tile)
| Instruction | Ticks | EPC |
|---|---|---|
| `tadd / float / 64×64` | ~3100 | ~1.32 |
| `tsub / float / 64×64` | ~2700 | ~1.52 |
| `tmul / float / 64×64` | ~2800 | ~1.46 |
| `tdiv / float / 64×64` | ~4600 | ~0.89 |
| `tabs / float / 64×64` | ~2300 | ~1.76 |

### Transcendental (float, 64×64)
| Instruction | Ticks | EPC |
|---|---|---|
| `texp / float / 64×64` | ~2500 | ~1.63 |
| `tlog / float / 64×64` | ~2500 | ~1.65 |
| `tsqrt / float / 64×64` | ~2500 | ~1.66 |
| `trsqrt / float / 64×64` | ~2600 | ~1.58 |

### Memory Ops
| Instruction | Config | Ticks | EPC |
|---|---|---|---|
| `tload / float / 128×128` | no pad | ~14500 | ~1.13 |
| `tload / float / 128×128` | PADMAX | ~16500 | ~0.99 |
| `tstore / float / 2×128` | ND layout | ~2200 | ~0.12 |

---

## TEST_F Case Naming Patterns (A2A3 main.cpp)

Use these patterns to parse tile/dtype info from gtest case names.

| Testcase group | Pattern | Example | Parser |
|---|---|---|---|
| `tadd`, `tmul`, `tabs`, etc. | `case_<dtype>_<tR>x<tC>[_<vR>x<vC>][_<suffix>...]` | `case_float_64x64_64x64` | Split on `_`, collect `NxN` tokens |
| `tcvt` | `<mode>_<src>_<dst>_<R>x<C>` | `nonsattorch_fp16_int8_1x32` | Regex `\w+?_(\w+)_(\w+)_(\d+)x(\d+)` |
| `tquant` | `case_<dst>_(sym\|asym)_<src>_<R>x<C>_<layout>` | `case_int8_sym_fp32_64x128_nd` | Match `_(sym\|asym)_` as split marker |
| `tload`, `tfillpad` | `case_<dtype>_GT_<d1>..<dN>_VT_<R>_<C>[_suffix]` | `case_float_GT_128_127_VT_128_128_BLK1` | `GT_(..._R_C)_VT_(R)_(C)` — last 2 GT vals = valid dims |
| `tstore` | `<layout>_<dtype>_<d1>_<d2>_<d3>_<d4>_<d5>_...` | `ND_float_1_1_1_2_128_1_1_1_2_128` | `test_tstore<mode, dtype, d1,d2,d3,d4,d5,...>()` body parse |
| `tmatmul` | `case1..caseN` | `case1` | Body: `TmatmulBiasTest<T,U,V,key>(M, K, N)` → dims are M×N |
| `trowsum`, `tcolsum` | `case1..caseN` | `case1` | Body: `TRowSumTestFramework<1, dtype, vR, vC, tR, tC>` |
| `tmov` | `case<N>_<desc>_<src>_<dst>_..._param` | `case1_bias_static_half_float_0_1_1_0_0_param` | Body: `test_tmov<D,S,..., tR, tC,...>()` — 7th/8th template args |

**Key rules:**
- For `tload`/`tfillpad` GT/VT names: `valid_elements = GTr × GTc` (not VT), `tile = VT`
- For `tmul` non-square: `case_half_61x61_64x64_61x61` → tile=(64,64), valid=(61,61) (last NxN pair)
- `case_*` names take priority over body-parse strategies

---

## Collection Script

`$HOME/pto-isa/collect_a2a3_benchmark.py` — production-ready bulk benchmark collector.

**Usage:**
```bash
source /home/ivanmang/Ascend/cann/bin/setenv.bash
python3 collect_a2a3_benchmark.py                          # all 24 curated testcases
python3 collect_a2a3_benchmark.py --testcases tadd tmul   # subset
python3 collect_a2a3_benchmark.py --no-run                 # re-parse existing logs
```

**Output:** `a2a3_benchmark.csv` with columns:
`testcase, gtest, soc, src_dtype, dst_dtype, tile_rows, tile_cols, valid_rows, valid_cols, system_ticks, total_elements, epc`

See [workflows/runner.md](../workflows/runner.md#bulk-benchmark-collection-a2a3--all-cases-across-multiple-testcases) for the underlying `-g -w` run pattern.
