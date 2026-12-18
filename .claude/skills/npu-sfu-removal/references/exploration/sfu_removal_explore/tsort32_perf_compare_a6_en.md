# TSORT32 Three-Way Performance Comparison Report (a6 simulator)

## 1. PTO-ISA interface

Declared in `include/pto/common/pto_instr.hpp` (public header `<pto/pto-inst.hpp>`); see also `docs/isa/TSORT32_zh.md`.

```cpp
// 3-arg: src validCol must be 32-aligned (validCol % 32 == 0)
template <typename DstTileData, typename SrcTileData, typename IdxTileData>
PTO_INST RecordEvent TSort32(DstTileData &dst, SrcTileData &src, IdxTileData &idx);

// 4-arg: allows a non-32-aligned tail (validCol % 32 != 0); the tail block is padded to 32 via tmp
template <typename DstTileData, typename SrcTileData, typename IdxTileData, typename TmpTileData>
PTO_INST RecordEvent TSort32(DstTileData &dst, SrcTileData &src, IdxTileData &idx, TmpTileData &tmp);
```

For each row of `src`, independent 32-element blocks are sorted together with the matching indices from `idx`, and the sorted value–index pairs are written to `dst`. Order is **descending** by value; on a tie the smaller index wins. `dst`/`src` are `half` or `float` (they must match); `idx` is `uint32_t`. Every tile is `TileType::Vec` and `BLayout::RowMajor`.


| Arg | Meaning | Shape (src valid region $R \times C$) |
| --- | --- | --- |
| `src` | Values to sort | $R \times C$ |
| `idx` | Indices rearranged with the values (input, not an output); broadcast across rows when `validRow == 1` | $R \times C$, or $1 \times C$ |
| `dst` | Sorted value–index pairs, one 8 B tuple per input element | float: $R \times 2C$, layout `[value_f32, index_u32]`; half: $R \times 4C$, layout `[value_f16, 0x0000, index_u32]` |
| `tmp` | 4-arg only. Tail scratch: copy the whole row when it is small, otherwise only the tail; pad the shortfall to 32 with $-\infty$ | same dtype as `src`; $\mathrm{ceil}_{32}(C)$ when $C \cdot \mathrm{sizeof}(T) \le 8160$ bytes, otherwise 32 |

## 2. Instructions used by the three solutions

All three implementations reuse the a5 headers (algorithms unchanged). They are built via the a6 port (bisheng `--cce-aicore-arch=dav-920r1-vec`) and run on the a6 simulator:

| Solution | Core instructions | Other instructions / mechanisms | rvec engine |
| --- | --- | --- | --- |
| sfu (`TSort32.hpp`) | `vbitsort` (hardware in-block sort of 32 elements, descending + stable by original index; 32 elements per repeat; emits (value, index) pairs) | Nested row×repeat loops; unaligned-tail path: `pto_copy_ubuf_to_ubuf` (copy whole row into tmp) + `vlds`/`vdup`/`vsts` (pad tail with -NaN); segmented loop with `REPEAT_MAX=255` | sfu (`vbitsort`) + simd (pad path) |
| simtvf (`TSort32_simtvf_rank.hpp`) | No vector/sort hardware ops: **rank sort** — each element’s output position is the count of strictly greater elements in the block (full blocks use paired 8 B broadcast UB loads; tails use `__shfl`); ties use a sum check + five `__ballot` fixes; one scatter to the final position | `__simt_vf__` kernel + `cce::async_invoke`; `LAUNCH_BOUND` gated by dtype/tail (float aligned: 1024 threads / 32 warps; half and tails: 512 threads / 16 warps); scalar side dispatches two kernels by block count: ≤16 blocks → `simt_sort32_kernel` (one warp sorts one block), >16 blocks → `simt_sort32x2_kernel` (half-warp sorts one block, two elements per lane, ≤16 warps); tail handled with lane predicates; `tmp` unused | simt |
| simdvf (`TSort32_simdvf.hpp`) | No sort hardware ops: **in-register bitonic network** — 15 compare–swap stages; each stage `vselr` fetches the butterfly partner (element `i^j`) + composite `vcmp` (value descending, index ascending) + `vsel` swap; two independent 64-element chunks share a stage to overlap `vselr` latency | 15 direction-bit masks and `perm` tables precomputed into predicate/vector registers; 15 stages split at (16,8) into two ≤2 KB loop bodies, with **one spill of `src`/`idx` between phases** (work-store / work-load) so each pair’s phase-1 result is not overwritten; tail padded with -inf; half intermediate indices use lo/hi u16 layout | simd |

### 2.1 Test environment

- Repo: pto-isa master (a6 port: `tests/npu/a6/src/st/testcase/tsort32/`; implementation headers are reused as-is from `include/pto/npu/a5/TSort32*.hpp`)
- Toolchain: CANN 9.1.0 (bisheng 15.0.5), simulator `tools/simulator/dav_9201/camodel`, arch `dav-920r1-vec`
- How to run: `python3 tests/script/run_st.py -r sim -v a6 -t tsort32 -g TSort32Test.<case>` (each case run alone; take `core0_summary_log`)
- Data source: full remeasure of all three impls; `TSORT32_PERF_USE_SIMTVF` = 0 (vbs) / 1 (simtvf) / 2 (simdvf) simulated per case; counter names match a5 (`kernal total ticks`, `mte2/mte3_veccore0_su_busy_cycle`, `rvec_veccore0_{simd,simt,sfu}_busy_cycle`, `CCU.scalar_veccore0_su_busy_cycle`)
- Cases: case1–7 float, case8–14 half; shapes 16×128, 8×256, 4×512, 2×1024, 2×4096, 2×8192, 2×8190. The first six shapes are 32-aligned in columns; case7/case14 use 8190 columns as a tail (255×32+30)
- All 14 cases pass on all three versions (`ResultCmp` 0.01)
- Bold in tables = row minimum across versions (rvec and kernel ticks compared independently); **rvec(B/C)** = rows·cols·sizeof(T) / rvec (B/cycle; bold = row maximum)
- **Format difference vs the a5 report**: no theory column — the a5 theory model (§2.2 there) is calibrated to A5 pipeline parameters (SLIDE throughput/latency, SIMT issue floor). a6 (dav-9201) has no equivalent calibration, so those theory numbers are not comparable and are omitted

## 3. Performance comparison (column order: vbs | simdvf | simtvf)

### 3.1 float

| case_name | rvec (vbs \| sd \| st) | rvec(B/C) (vbs \| sd \| st) | mte2 (vbs \| sd \| st) | scalar (vbs \| sd \| st) | mte3 (vbs \| sd \| st) | kernel ticks (vbs \| sd \| st) |
|---|---|---|---|---|---|---|
| case1_float_16x128 | **1,569** \| 8,528 \| 3,845 | **5.22** \| 0.96 \| 2.13 | 715 \| 713 \| 743 | 5,712 \| 12,136 \| 7,982 | 472 \| 471 \| 483 | **8,399** \| 15,348 \| 10,668 |
| case2_float_8x256 | **1,297** \| 11,404 \| 3,861 | **6.32** \| 0.72 \| 2.12 | 725 \| 724 \| 752 | 5,442 \| 15,541 \| 8,003 | 465 \| 466 \| 472 | **8,237** \| 18,340 \| 10,802 |
| case3_float_4x512 | **1,161** \| 11,404 \| 3,820 | **7.06** \| 0.72 \| 2.14 | 721 \| 722 \| 749 | 5,302 \| 15,539 \| 7,957 | 469 \| 466 \| 468 | **8,201** \| 18,412 \| 10,856 |
| case4_float_2x1024 | **1,093** \| 11,404 \| 3,783 | **7.49** \| 0.72 \| 2.17 | 717 \| 721 \| 748 | 5,243 \| 15,566 \| 7,935 | 489 \| 490 \| 476 | **7,958** \| 18,430 \| 10,748 |
| case5_float_2x4096 | **4,165** \| 44,284 \| 13,637 | **7.87** \| 0.74 \| 2.40 | 1,034 \| 1,042 \| 1,095 | 8,878 \| 49,007 \| 18,388 | 726 \| 715 \| 735 | **11,712** \| 51,896 \| 21,310 |
| case6_float_2x8192 | **8,393** \| 88,124 \| 26,721 | **7.81** \| 0.74 \| 2.45 | 1,557 \| 1,557 \| 1,580 | 14,685 \| 93,859 \| 32,446 | 1,239 \| 1,232 \| 1,231 | **17,407** \| 96,577 \| 35,350 |
| case7_float_2x8190 | **8,526** \| 88,536 \| 28,602 | **7.68** \| 0.74 \| 2.29 | 2,675 \| 2,674 \| 2,919 | 15,623 \| 95,630 \| 35,943 | 1,475 \| 1,460 \| 1,499 | **18,367** \| 98,503 \| 38,860 |

- rvec engines: vbs lands on **sfu** (only case7/case14 tail pad adds **simd** 60); simdvf always on **simd**; simtvf always on **simt**
- simdvf vs vbs gap: rvec 5.4–10.6×; kernel ticks 1.8–5.5×
- simtvf vs vbs gap: rvec 2.5–3.5×; kernel ticks 1.3–2.1×
- Best ticks: vbs (sfu) on every shape

### 3.2 half

| case_name | rvec (vbs \| sd \| st) | rvec(B/C) (vbs \| sd \| st) | mte2 (vbs \| sd \| st) | scalar (vbs \| sd \| st) | mte3 (vbs \| sd \| st) | kernel ticks (vbs \| sd \| st) |
|---|---|---|---|---|---|---|
| case8_half_16x128 | **1,569** \| 5,699 \| 4,736 | **2.61** \| 0.72 \| 0.86 | 711 \| 700 \| 739 | 5,724 \| 9,288 \| 8,875 | 467 \| 470 \| 470 | **8,408** \| 12,684 \| 11,774 |
| case9_half_8x256 | **1,297** \| 5,267 \| 4,454 | **3.16** \| 0.78 \| 0.92 | 697 \| 693 \| 720 | 5,441 \| 9,391 \| 8,589 | 479 \| 471 \| 476 | **8,183** \| 12,270 \| 11,406 |
| case10_half_4x512 | **1,161** \| 7,246 \| 4,733 | **3.53** \| 0.57 \| 0.87 | 708 \| 696 \| 726 | 5,304 \| 11,370 \| 8,858 | 476 \| 469 \| 471 | **8,183** \| 14,286 \| 11,576 |
| case11_half_2x1024 | **1,093** \| 7,342 \| 4,648 | **3.75** \| 0.56 \| 0.88 | 694 \| 706 \| 733 | 5,215 \| 11,472 \| 8,774 | 472 \| 458 \| 468 | **8,048** \| 14,358 \| 11,648 |
| case12_half_2x4096 | **4,165** \| 27,574 \| 16,215 | **3.93** \| 0.59 \| 1.01 | 851 \| 862 \| 891 | 9,188 \| 32,123 \| 20,770 | 724 \| 725 \| 723 | **11,823** \| 34,864 \| 23,605 |
| case13_half_2x8192 | **8,393** \| 54,811 \| 31,091 | **3.90** \| 0.60 \| 1.05 | 1,277 \| 1,302 \| 1,349 | 13,881 \| 60,323 \| 36,616 | 1,234 \| 1,235 \| 1,235 | **16,648** \| 63,173 \| 39,418 |
| case14_half_2x8190 | **8,526** \| 54,817 \| 32,155 | **3.84** \| 0.60 \| 1.02 | 1,827 \| 1,765 \| 1,783 | 14,205 \| 59,879 \| 38,122 | 1,231 \| 1,235 \| 1,235 | **17,381** \| 63,646 \| 40,972 |

- rvec engines: vbs lands on **sfu** (only case7/case14 tail pad adds **simd** 60); simdvf always on **simd**; simtvf always on **simt**
- simdvf vs vbs gap: rvec 3.6–6.7×; kernel ticks 1.5–3.8×
- simtvf vs vbs gap: rvec 3.0–4.3×; kernel ticks 1.4–2.4×
- Best ticks: vbs (sfu) on every shape

## 4. Analysis

1. **The sort body (rvec) drives cross-version gaps**: mte2/mte3 match across the three versions (same TLOAD/TSTORE paths). vbs rvec is almost identical to a5 (case1 1,569 = a5 1,569; case6 8,393 vs a5 8,329, +0.8%) — the vbitsort hardware unit’s cycles/repeat hold from a5→a6. Large shapes still sit near 16 cycles/repeat (case6: 8,393 / 512 repeats = 16.4 vs peak 16; B/C 7.9–8.0 vs peak 8).
2. **a6 scalar counter semantics differ from a5**: on a5 all three versions report scalar ~1.0–1.1K (pure scalar code cycles, impl-independent); on a6 they are vbs 5.2–15.6K / simtvf 7.9–38.1K / simdvf 9.3–95.6K, roughly proportional to each impl’s vector instruction volume (simdvf has the most instructions/block and the highest scalar count). a6 `CCU.scalar_veccore0_su_busy_cycle` appears to include vector issue/dispatch overhead, not pure scalar code time. That lifts a6 kernel ticks above a5 overall (case1 vbs: 8,399 vs a5 4,898, of which ~4.7K is the scalar delta), and **scalar becomes one of the largest shares on small shapes** (case1 vbs: scalar 5,712 / ticks 8,399 ≈ 68%).
3. **a6 MTE2/MTE3 is clearly faster than a5**: case6 mte2 1,557 vs a5 4,818 (~3.1×), mte3 1,239 vs a5 4,653 (~3.8×); case1 mte2 715 vs 989. Move cycles shrink sharply on a6, which further raises the share of the sort body (rvec) and scalar in total ticks.
4. **Tails (case7/case14)**: vbs adds 60 simd pad cycles outside sfu (a5 was 102); mte2 rises because both rows cannot fit in 256KB UB at once with a 32-element tmp, so the kernel moves data in two row passes (case7 mte2 2,675 vs case6 1,557). simt does not use `tmp`; case7/case14 rvec stays within <10% of aligned case6/case13.
5. **simtvf / simdvf relative order matches a5**: rank compares are independent (simt); bitonic has a serial compare–swap chain per stage (simd). Float case6: simtvf 26,721 vs simdvf 88,124 (3.3×); half case13: 31,091 vs 54,811 (1.8×).
6. **Quantitative rvec vs a5**: simtvf case1 3,845 vs 3,691 (+4%), case6 26,721 vs 28,131 (−5%); simdvf case1 8,528 vs 8,980 (−5%), case6 88,124 vs 89,596 (−2%); half shapes also within ±10% — vector/SIMT throughput of both software paths is essentially unchanged a5→a6.

## 5. Summary

1. **vbs (vbitsort) remains best overall**: smallest ticks and rvec on all 14 cases (one dedicated SFU sort instruction finishes each 32-element block).
2. **simtvf is second; simdvf is slowest**, with the same ordering and similar multiples as a5 (simdvf/vbs rvec float 5.4–10.6×, half 3.6–6.7×; simtvf/vbs 2.5–4.3×).
3. **a5→a6 changes are mostly around the sort body, not inside it**: vbitsort and software rvec stay roughly flat; scalar counter semantics change (includes vector issue overhead, inflated ~5–8× and growing with the impl) and MTE move cycles shrink ~3–4×, so on a6 the sort body and scalar dominate while moves are no longer a visible cost.
4. Next directions match the a5 report: predicated IADD for simtvf (compiler support), hybrid vbs+simt for tails, and for simdvf hardware dual-issue / lower-latency VSELR.
