# TSORT32 Three-Way Performance Comparison Report (a5 simulator)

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
| `dst` | Sorted value–index pairs, one 8 B tuple per input element | float: $R \times 2C$, layout `[value_f32, index_u32]`; half: $R \times 4C`, layout `[value_f16, 0x0000, index_u32]` |
| `tmp` | 4-arg only. Tail scratch: copy the whole row when it is small, otherwise only the tail; pad the shortfall to 32 with $-\infty$ | same dtype as `src`; on A5, $\mathrm{ceil}_{32}(C)$ when $C \cdot \mathrm{sizeof}(T) \le 8160$ bytes, otherwise 32 |


## 2. Instructions used by the three solutions


| Solution | Core instructions | Other instructions / mechanisms | rvec engine |
| --- | --- | --- | --- |
| sfu (`TSort32.hpp`) | `vbitsort` (hardware in-block sort of 32 elements, descending + stable by original index; 32 elements per repeat; emits (value, index) pairs) | Nested row×repeat loops; unaligned-tail path: `pto_copy_ubuf_to_ubuf` (copy whole row into tmp) + `vlds`/`vdup`/`vsts` (pad tail with -NaN); segmented loop with `REPEAT_MAX=255` | sfu (`vbitsort`) + simd (pad path) |
| simtvf (`TSort32_simtvf_rank.hpp`) | No vector/sort hardware ops: **rank sort** — each element’s output position is the count of strictly greater elements in the block (full blocks use paired 8 B broadcast UB loads; tails use `__shfl`); ties use a sum check + five `__ballot` fixes; one scatter to the final position | `__simt_vf__` kernel + `cce::async_invoke`; `LAUNCH_BOUND` gated by dtype/tail (float aligned: 1024 threads / 32 warps; half and tails: 512 threads / 16 warps); scalar side dispatches two kernels by block count: ≤16 blocks → `simt_sort32_kernel` (one warp sorts one block), >16 blocks → `simt_sort32x2_kernel` (half-warp sorts one block, two elements per lane, ≤16 warps); tail handled with lane predicates; `tmp` unused | simt |
| simdvf (`TSort32_simdvf.hpp`) | No sort hardware ops: **in-register bitonic network** — 15 compare–swap stages; each stage `vselr` fetches the butterfly partner (element `i^j`) + composite `vcmp` (value descending, index ascending) + `vsel` swap; two independent 64-element chunks share a stage to overlap `vselr` latency | 15 direction-bit masks and `perm` tables precomputed into predicate/vector registers; 15 stages split at (16,8) into two ≤2 KB loop bodies, with **one spill of `src`/`idx` between phases** (work-store / work-load) so each pair’s phase-1 result is not overwritten; tail padded with -inf; half intermediate indices use lo/hi u16 layout | simd |


### 2.1 simtvf highlights (see `tsort32_simt_sol.md`)

1. **Rank sort replaces the bitonic network**: the previous version was a u64-packed 15-stage bitonic network (shuffle / issue limited). The current version does 32 mutually independent compares per element (`FSETP + SEL + IADD`); compare values come from same-address broadcast UB loads — no bank conflicts and no compare–swap dependency chain. Output position = strict-greater count + same-value lower-index count.
2. **Stability**: with no ties, the rank sum is $n(n-1)/2$, checked via an `__shfl_xor` reduction; only on a tie does the fix path run (ballot on the five bits of rank to form the same-rank set, then `popc` against the lower-lane mask).
3. **Two kernels dispatched by block count**: small shapes give each block its own warp (lowest latency); large shapes use a half-warp per block with two elements per lane, so each broadcast value feeds two compares and fixed overhead (division, addressing, tie check, stores) is amortized over two blocks (~204 → ~157 instructions/block). Splitting into two `__simt_vf__` kernels gives each its own 2 KB icache prefetch window.
4. **2 KB icache prefetch window**: at VF launch only the first 2 KB of the kernel is prefetched; code outside the window demand-misses on first execute (~400–500 cycles). The small-shape kernel is kept to 0x7f0 bytes (tail shuffle loop, full-block 2-step loop, single FP multiply for row index: `q = (float(e) + 0.5f) * (1/d)`, exact for $e < 2^{21}$).
5. **Avoid compiler slow paths**: half values take their bit pattern via a 32-bit word shift (avoid half↔u16 `bit_cast` stack round-trips ~1,000 cycles); do not use explicit u64 loads (64-bit `SHFI` wrecks the schedule).

### 2.2 Theory estimates

**sfu (vbitsort)** — hardware throughput is 32 cycles for 2 repeats; each repeat is 256 B (one 32-element block of 8 B value–index pairs: $32 \times 8 = 256$). Hence 16 cycles/repeat and a peak of 16 B/cycle. Tails are padded to 32 before `vbitsort` and counted by the padded block count:

$$
C_{\mathrm{sd}} = \frac{32}{2} \cdot N_{\mathrm{repeat}} = 16 \cdot R \cdot \left\lceil C / 32 \right\rceil
$$

Float and half repeats are both 256 B, so the formula is dtype-independent. Table **rvec(B/C)** counts only `src` value bytes; the corresponding peaks are 8 B/cycle for float (128 B of float per repeat) and 4 B/cycle for half (64 B of half). Per-row loops and tail pad are not in this lower bound.

**simtvf** — launch + ideal UB bandwidth lower bound (reads+writes combined, 128 B/cycle; same simt convention as the ttrans report):

$$
C_{\mathrm{st}} = \underbrace{22 + 12 \cdot N_{\mathrm{warp}}}_{C_{\mathrm{vthread}}} + \left\lceil N_{\mathrm{elem}} \cdot (\mathrm{sizeof}(T) + 4 + 8) / 128 \right\rceil
$$

(per element: read value `sizeof(T)` B + read index 4 B + write (value, index) pair 8 B). All 14 cases in this round have ≥ 64 blocks and take `simt_sort32x2_kernel`, $N_{\mathrm{warp}} = 16$, $C_{\mathrm{vthread}} = 214$. Measured rvec is far above this bound — **instruction-throughput limited** (~157 instructions/block, ~0.7 IPC per scheduler).

**simdvf** — A5 `__VEC_SCOPE__` interval $[C_{\mathrm{sd}}^{\mathrm{lo}}, C_{\mathrm{sd}}^{\mathrm{hi}}]$. The lower bound counts issue throughput only; the upper bound is the critical path of the 15-stage bitonic on one pair of chunks (RAW + EXQ occupancy), without subtracting bypass. Structure is two pair loops (phase1 / phase2) with a spill of `src`/`idx` between them so the 15 stages are not forced into one loop body that misses the 2 KB fetch window.

A5 parameters (SLIDE pinned to EXQ0; throughput is that subunit’s issue gap):

| Instruction | Subunit | latency | throughput | Source |
| --- | --- | ---: | ---: | --- |
| `vselr` | SLIDE | 13 | 4 | A5 vector ALU, VEC (`a5-vs-a6.md` §6.5 A5 column) |
| `vintlv` / `vdintlv` | SLIDE | 8 | 1 | same |
| `vcmp`, `vsel` | ADD | 5 | 1 | `a5-vector-pipeline.md` RV_VCMP / RV_VSEL; dual-issue capable |
| `pand`, `pxor` | ADD | 5 | 1 | same class as RV_VAND |
| `por` | ADD | 6 | 1 | same table RV_POR |
| `vlds` NORM | LSU | 10 | 2/cyc | same table load |
| `vsts` NORM | LSU | 9 | 1/cyc | same table store |

No `vgather` / `vscatter`; GSU = 0. A float b32 vector holds two 32-element blocks (64 elements); a half b16 vector holds four blocks (128 elements). The hot path pairs two vectors (NLive=2): each stage issues all `vselr` first, then compare–swap. The 15 stages split at (16,8) into two loops, each with one loop-overhead add (5 cycles).

$$
V=\begin{cases}64 & \text{float}\\ 128 & \text{half}\end{cases},\quad
N_{\mathrm{chunk}}=R\left\lceil C/V\right\rceil,\quad
N_{\mathrm{pair}}=\left\lfloor N_{\mathrm{chunk}}/2\right\rfloor
$$

For all 14 shapes in this report $N_{\mathrm{chunk}}$ is even, so the NLive=1 tail loop does not run. Outside the loops, `perm` and the 15 direction masks are 92 non-SLIDE instructions; dual-issue $\lceil 92/2\rceil=46$ cycles, written $C_{\mathrm{tab}}=46$. VF launch overhead is 44.

Issue counts per pair (aligned rows; includes inter-phase work spill):

| | float per pair | half per pair |
| --- | ---: | ---: |
| `vlds` NORM | 8 (initial 4 + work 4) | 12 (initial 6 + work 6) |
| `vsts` | 8 (work 4 + final 4) | 14 (work 6 + final 8) |
| `vselr` | 4 × 15 = 60 | 6 × 15 = 90 |
| Other SLIDE | 2 `vintlv` | 2 `vdintlv` + 8 `vintlv` |
| Non-SLIDE | select chain, etc. | select chain, etc. |

Lower bound splits the two loops. SLIDE occupancy = `#vselr` × 4 + other SLIDE × 1; non-SLIDE dual-issue $\lceil n/2\rceil$; then take max with load/store; +5 per loop.

Float: phase 1 (7 stages + initial load + work store) SLIDE $7\times 16=112$, $+5=117$; phase 2 (8 stages + work load + final store) SLIDE $8\times 16+2=130$, $+5=135$. Half: phase 1 $\approx 7\times 24=168$ $+5\approx 175$; phase 2 $\approx 205$. In both cases the max lands on `vselr` — a **SLIDE throughput bound**.

$$
C_{\mathrm{sd}}^{\mathrm{lo}}=44+46+N_{\mathrm{pair}}\times\begin{cases}252 & \text{float}\\ 380 & \text{half}\end{cases}
$$

The upper bound is one pair’s timing with 15 RAW-serial stages. For float, four `vselr` per stage issue at cycles 0/4/8/12 and retire 13 cycles later. Chunk0’s select chain starts when the index `vselr` retires (cycle 17): `vcmp_lt`(5) → `pand`(5) → `por`(6) → `pxor`(5) → `vsel`(5); `vsel` issues at cycle 38. Chunk1’s isomorphic chain follows; the last `vsel` holds EXQ0, so the next stage’s first `vselr` cannot issue until cycle 62. Half has six `vselr` per stage and two extra `por` after `phi` in the select chain; steady-state gap 89.

Float one-stage critical path (beats relative to this stage’s first `vselr`):

| Instruction | Issue | Result ready |
| --- | ---: | ---: |
| `vselr` v0 / i0 / v1 / i1 | 0 / 4 / 8 / 12 | 13 / 17 / 21 / 25 |
| `vcmp_lt` → `pand` → `por` → `pxor` → `vsel` (chunk0) | 17 / 22 / 27 / 33 / 38 | 22 / 27 / 33 / 38 / 43 |
| `vsel` (chunk1, after chunk0’s EXQ) | 61 | 66 |
| Next stage `vselr` v0 | 62 | 75 |

From the first `vlds` to the last `vsts`, one pair is float $t_0+14\times 62+t_{\mathrm{drain}}=22+868+84=974$, half $31+14\times 89+129=1406$ ($t_0$ is the first `vselr` issue beat; $t_{\mathrm{drain}}$ includes the final select chain, `vintlv`, and `vsts`). Each loop adds 5 more; inter-phase work-spill LSU is not in this handbook upper bound (it is already in the measured numbers).

$$
C_{\mathrm{sd}}^{\mathrm{hi}}=44+46+N_{\mathrm{pair}}\times\begin{cases}974+10 & \text{float}\\ 1406+10 & \text{half}\end{cases}
$$

Stage gaps 62 / 89 exceed the per-stage `vselr` issue slots (float $4\times 4=16$, half $6\times 4=24$), so the upper bound is a **SLIDE latency bound** and the lower bound is the same SLIDE’s throughput floor. Handbook latency is summed in full without subtracting bypass (`a5-vector-pipeline.md` §2.2: dependency wait = latency − bypass). If bypass hides `pand`/`por`/`pxor` inside later `vselr` in-flight windows, only the final `vsel`’s 5 cycles remain exposed and the stage gap shrinks to $(n_{\mathrm{vselr}}-1)\times 4+13+5$: float $(4-1)\times 4+13+5=30$, half $(6-1)\times 4+13+5=38$.

Check (rvec = measured simd busy on **correct** results): float case6, $N_{\mathrm{pair}}=128$, interval $[32346,\,126042]$, rvec **89,596** (~**46.7** cycles/stage). Half case13, $N_{\mathrm{pair}}=64$, interval $[24410,\,90714]$, rvec **56,309** (~**58.7** cycles/stage). Excess over the bypass-aware 30 / 38 floors comes mainly from inter-phase UB spill, dual-loop fixed overhead, and the in-order VF’s inability to overlap the next pair’s `vselr` into this pair’s select bubbles. Packing all 15 stages into one pair loop without a mid spill costs ~112K on case6 (fetch-window miss); the dual-loop with one spill is the faster correct structure.

> **Correctness fix**: an earlier version split phase1 / phase2 into two pair loops but **did not reload** in phase2, so only the last pair finished phase2 and that result was written to every pair’s `dst`. On `case1` that build had max diff ≈ 7.9 (FAILED). Older table numbers with simdvf ≈ 57K / 36K were measured on wrong results; this table fully remeasures the correct implementation.

### 2.3 Test environment

- Repo: fix_ttrans
- How to run: `python3 tests/script/run_st.py -r sim -v a5 -t tsort32 -g TSort32Test.<case>` (each case run alone; take `core0_summary_log`)
- Data source: simdvf column is a full remeasure of the correct build this round (`tests/npu/a5/src/st/build/bin/camodel_log/core0_summary_log`); vbs / simtvf columns reuse the prior `TSORT32_PERF_USE_SIMTVF` = 0/1 regression (implementations unchanged)
- Compared TSort32 impls: simd (`TSort32.hpp`, vbitsort) / simtvf (`TSort32_simtvf_rank.hpp`, SIMT rank sort) / simdvf (`TSort32_simdvf.hpp`, SIMD_VF in-register bitonic)
- Cases: case1–7 float, case8–14 half; shapes 16×128, 8×256, 4×512, 2×1024, 2×4096, 2×8192, 2×8190. The first six shapes are 32-aligned in columns; case7/case14 use 8190 columns as a tail (255×32+30)
- All 14 cases pass on all three versions (simdvf max diff is 0 this round)
- Bold in tables = row minimum across versions (rvec and kernel ticks compared independently); **theory** is the rvec model `(vbs: 32 cycles / 2 repeats, 256 B/repeat | sd: [lo, hi] | st lower bound)`; **rvec(B/C)** = rows·cols·sizeof(T) / rvec (B/cycle; bold = row maximum)

## 3. Performance comparison (column order: vbs | simdvf | simtvf)

### 3.1 float

| case_name | theory (vbs \| sd \| st) | rvec (vbs \| sd \| st) | rvec(B/C) (vbs \| sd \| st) | mte2 (vbs \| sd \| st) | scalar (vbs \| sd \| st) | mte3 (vbs \| sd \| st) | kernel ticks (vbs \| sd \| st) |
|---|---|---|---|---|---|---|---|
| case1_float_16x128 | 1,024 \| [4,122, 15,834] \| 662 | **1,569** \| 8,980 \| 3,691 | 5.2 \| 0.91 \| 2.22 | 989 \| 982 \| 1,024 | 1,039 \| 1,056 \| 1,036 | 834 \| 813 \| 827 | **4,898** \| 12,353 \| 7,118 |
| case2_float_8x256 | 1,024 \| [4,122, 15,834] \| 662 | **1,297** \| 12,148 \| 3,673 | 6.3 \| 0.67 \| 2.23 | 989 \| 981 \| 1,032 | 1,023 \| 1,041 \| 1,060 | 834 \| 816 \| 830 | **4,593** \| 15,433 \| 7,172 |
| case3_float_4x512 | 1,024 \| [4,122, 15,834] \| 662 | **1,161** \| 12,148 \| 3,866 | 7.1 \| 0.67 \| 2.12 | 979 \| 979 \| 1,025 | 1,031 \| 1,053 \| 1,093 | 819 \| 850 \| 834 | **4,543** \| 15,528 \| 7,276 |
| case4_float_2x1024 | 1,024 \| [4,122, 15,834] \| 662 | **1,093** \| 12,148 \| 3,811 | 7.5 \| 0.67 \| 2.15 | 979 \| 959 \| 1,025 | 1,065 \| 1,057 \| 1,094 | 822 \| 837 \| 825 | **4,539** \| 15,508 \| 7,213 |
| case5_float_2x4096 | 4,096 \| [16,218, 63,066] \| 1,430 | **4,165** \| 45,340 \| 14,167 | 7.9 \| 0.72 \| 2.31 | 2,591 \| 2,676 \| 2,674 | 1,085 \| 1,122 \| 1,028 | 2,468 \| 2,471 \| 2,483 | **10,777** \| 52,120 \| 20,792 |
| case6_float_2x8192 | 8,192 \| [32,346, 126,042] \| 2,454 | **8,329** \| 89,596 \| 28,131 | 7.9 \| 0.73 \| 2.33 | 4,818 \| 4,844 \| 4,863 | 1,032 \| 1,062 \| 1,039 | 4,653 \| 4,645 \| 4,673 | **19,356** \| 100,566 \| 39,220 |
| case7_float_2x8190 | 8,192 \| [32,346, 126,042] \| 2,262 | **8,500** \| 90,999 \| 29,688 | 7.7 \| 0.72 \| 2.21 | 5,302 \| 5,344 \| 5,343 | 1,104 \| 1,126 \| 1,732 | 4,927 \| 4,950 \| 4,931 | **20,217** \| 103,207 \| 41,548 |


- rvec engines: simd (vbs) lands on **sfu** (only case7 tail pad adds **simd** 102); simdvf always on **simd**; simtvf always on **simt**
- simdvf vs simd gap: rvec 5.7–11.1×; kernel ticks 2.5–5.2×
- simdvf / simtvf rvec: about 2.4–3.3× (case1 2.4×, case2 3.3×); simtvf column remeasured this round after warp tiering (see §4.9); vbs/simdvf columns reuse the prior round
- Best ticks: simd on every shape

### 3.2 half

| case_name | theory (vbs \| sd \| st) | rvec (vbs \| sd \| st) | rvec(B/C) (vbs \| sd \| st) | mte2 (vbs \| sd \| st) | scalar (vbs \| sd \| st) | mte3 (vbs \| sd \| st) | kernel ticks (vbs \| sd \| st) |
|---|---|---|---|---|---|---|---|
| case8_half_16x128 | 1,024 \| [3,130, 11,418] \| 438 | **1,569** \| 6,226 \| 4,449 | 2.6 \| 0.66 \| 0.92 | 846 \| 846 \| 855 | 1,094 \| 1,062 \| 1,039 | 845 \| 831 \| 820 | **4,918** \| 9,393 \| 7,676 |
| case9_half_8x256 | 1,024 \| [3,130, 11,418] \| 438 | **1,297** \| 6,089 \| 4,580 | 3.2 \| 0.67 \| 0.89 | 846 \| 815 \| 893 | 1,040 \| 1,116 \| 1,019 | 839 \| 813 \| 828 | **4,542** \| 9,263 \| 7,764 |
| case10_half_4x512 | 1,024 \| [3,130, 11,418] \| 438 | **1,161** \| 8,009 \| 4,718 | 3.5 \| 0.51 \| 0.87 | 846 \| 846 \| 893 | 1,033 \| 1,052 \| 1,020 | 839 \| 841 \| 828 | **4,427** \| 11,271 \| 7,927 |
| case11_half_2x1024 | 1,024 \| [3,130, 11,418] \| 438 | **1,093** \| 8,045 \| 4,904 | 3.7 \| 0.51 \| 0.84 | 815 \| 846 \| 908 | 1,019 \| 1,048 \| 1,035 | 828 \| 832 \| 842 | **4,235** \| 11,217 \| 8,230 |
| case12_half_2x4096 | 4,096 \| [12,250, 45,402] \| 1,110 | **4,165** \| 28,709 \| 15,981 | 3.9 \| 0.57 \| 1.03 | 2,052 \| 2,058 \| 2,125 | 1,049 \| 1,050 \| 1,029 | 2,463 \| 2,451 \| 2,459 | **10,312** \| 34,687 \| 22,062 |
| case13_half_2x8192 | 8,192 \| [24,410, 90,714] \| 2,006 | **8,329** \| 56,309 \| 31,018 | 3.9 \| 0.58 \| 1.06 | 3,689 \| 3,788 \| 3,778 | 1,085 \| 1,122 \| 1,061 | 4,645 \| 4,659 \| 4,641 | **18,210** \| 66,390 \| 40,993 |
| case14_half_2x8190 | 8,192 \| [24,410, 90,714] \| 2,006 | **8,499** \| 56,309 \| 31,743 | 3.9 \| 0.58 \| 1.0 | 3,675 \| 3,821 \| 3,782 | 1,107 \| 1,073 \| 1,049 | 4,639 \| 4,635 \| 4,653 | **18,374** \| 66,314 \| 41,724 |


- rvec engines: simd (vbs) lands on **sfu** (only case14 tail pad adds **simd** 102); simdvf always on **simd**; simtvf always on **simt**
- simdvf vs simd gap: rvec 4.0–7.4×; kernel ticks 1.9–3.6×
- simdvf vs simtvf: simtvf wins every shape (rvec case8/9 ~2.0–2.1×, case13 ~1.8×). After the correct build, the old table’s half-small-shape simdvf “win” disappears; simtvf column remeasured this round (half on the 16-warp tier, see §4.9)
- Aligned same-shape simd rvec matches float (counted in repeats, dtype-independent); half B/C is about half of float because each element is 2 bytes
- Best ticks: simd on every shape
- **simdvf (in-register bitonic)**: `vselr` for partner + precomputed direction masks + two ≤2 KB loops (inter-phase `src`/`idx` spill). Large-shape effective stage cost ~47 / 59 cycles (float / half), above the bypass-aware 30 / 38 floors because of spill and dual-loop overhead; still well below the full handbook critical path 62 / 89

## 4. Analysis

1. **Kernel-tick gaps come from the sort body (rvec)**: mte2/mte3/scalar are essentially the same across the three versions (same TLOAD/TSTORE paths; scalar steady ~1.0–1.1K). Float case6: simdvf vs vbs rvec delta 81.3K, ticks delta 81.2K — one-to-one.
2. **All cases this round take the x2 kernel**: block counts 64 / 64 / 64 / 64 / 256 / 512 / 512, all > 16; 16 warps fill 4 schedulers — instruction-throughput limited. Float case6 estimate 512 blocks × 157 / 4 schedulers / IPC 0.7 ≈ 28.7K vs measured 29.6K; 64-block case1 estimate 3.6K vs measured 4.1K.
3. **Large-shape simd sits near 16 cycles/repeat**: 2×4096 / 2×8192 sfu is 16.3 cyc/repeat, ~1.7% above 32 cycles / 2 repeats (256 B/repeat → 15.7 B/cycle vs peak 16). In src value bytes that is the table’s 7.9 / 3.9 B/cycle (peaks 8 / 4). At a fixed 2048 elements, more rows move farther from theory: 2×1024 is 1,093 (17.1 cyc/repeat), 16×128 is 1,569 (24.5). Half sfu counts match same-shape float item-by-item.
4. **Half simt is slightly above same-shape float**: same compare count (32 elements/block), but half values go through a 32-bit word shift; case13 rvec 31,089 is ~5% above float case6’s 29,579.
5. **Tails**: case7/case14 simd adds 102 cycles of pad outside sfu (`vlds`/`vdup`/`vsts`); simt does not use `tmp`, and rvec is within <2% of aligned case6/case13. Float case7 mte2 (5,302) is above case6 (4,818) because 8190 columns need a 32-element tmp and both rows cannot fit in 256KB UB at once, so the kernel moves data in two row passes.
6. **Bank conflict is not the bottleneck**: compare values use broadcast loads (whole warp, same address); self values and indices are contiguous; scatter addresses are determined by rank (contiguous 256 B interval inside the block).
7. **simdvf “stages outer, pairs inner” did not help**: A5 VF is in-order; after `vselr`, `vcmp` stalls issue inside a pair so the next pair cannot fill SLIDE bubbles; depth-2 software pipelining exceeds the 6 KB VF stack; per-stage UB round-trips are eaten by LSU. Keeping pairs outer with one phase spill is the practical optimum under correctness and fetch-window constraints.
8. **simtvf x2 case1 bottleneck localization and fixes (rvec 4,051 → 3,742; added after this round’s camodel instruction-level trace)**: the §2 gap (“case1 estimate 3.6K, measured 4.1K”) has two located bottlenecks:
   - **Kernel past the 2 KB icache prefetch window (~430 cycles)**: the x2 body contained two cold paths never taken on case1 (tail shuffle compare loop ~0x168B + tie fix ~0x178B); whole function 0x8C8 = 2,248 B, beyond the 16×128 B = 2 KB window from the starting 128 B line; `SIMT_END` (pc 0x10d0f2c0) sat outside the window; 16 warps demand-missed serially at the end (request cycle 5610, linefill done 6044). **Fix**: `Sort32SimtLaunch` dispatches a `kTail` template on `validCol % 32`; no-tail shapes (case1–6/8–13) instantiate a kernel without the shuffle compare path (1,808 B / 0x710, back inside the window, demand miss cleared); tail shapes (case7/14) keep the original structure; semantics unchanged.
   - **Instruction-throughput floor (single-issue × 4 schedulers)**: whole VF ~10,112 instructions (316/task from private per-scheduler issue logs; FSETP 2,048 / SEL 2,240 / IADD 2,400 / LDS 1,152 / STS 128 / SHFL 128 match tasks×per-task use exactly); measured IPC ~0.68 per scheduler; rvec ≈ N/4/0.68 ≈ 3,742 matches measurement. The compare core FSETP+SEL+IADD ×64 = 192 instr/task (~61%) is algorithmically irreducible: ccec lowers both `if` and ternary to the same 3-instruction sequence (predicates are not IADD operands; SEL materializes 0/1); converting float keys to integers for `ISETP` adds ~2 transforms per value and raises instruction count. Broadcast LDS 32/task (once per compare value) is also irreducible; 8 B merged loads hit the bad path below. Remaining ~500 cycles are in-phase LSU queuing of 16 warps (~1.3 loads/cycle shared; 16-load burst ~100 cycles) and a 4-stage SHFL reduce chain (~4×22 cycles) — no cheap fix.
   - **Failed experiments (case1 rvec; all reverted)**: warp-entry SHFL dependency desync 4,588 (identity shfl adds no real stall, only instructions); single 8 B `Sort32Word` load to cut LDS failed validation (§2.1 64-bit load bad path); software-pipelined next-task setup during reduce 4,294 (shadow regs + duplicated setup pushed code back to 2,120 B and out of window; gain < cost); 8-word stepping (only for ≤2 tasks/warp shapes) 3,902 (doubled in-flight loads, higher register pressure); `--cce-aicore-if-predicate` left rvec at 3,742 (IfElseElimination only for v210 aivloop; instruction stream unchanged). Also: the shared `build/bin/camodel_log` can be overwritten by parallel windows — instruction counts and conclusions here use a private build + private `CAMODEL_LOG_PATH`.
   - **Kept optimizations**: besides `kTail` dispatch, each compare batch issues all FSETP first, then SEL+IADD accumulate (removes inter-compare wait; measured ~−80); hoist `dstPairBase`/`permSum` and place `below` early to fill reduce bubbles; kernel ticks 7,541 → 7,169. Batch compares are schedule-equivalent; `kTail` dispatch passed full 14-case regression.
9. **x2 kernel thread-count sweep and adoption of the 1024-thread tier (case1 rvec 3,822 → 3,691)**: RegFile is fixed at 128 KB; doubling threads halves regs/thread (512/1024/2048 threads → 64/32/16 regs). More warps buy more in-flight streams but raise register pressure — must measure. Private-build sweep on case1 (32 tasks, all PASSED):

   | warps | threads | regs/thread | rvec | ticks | STK/LDK |
   |---:|---:|---:|---:|---:|---:|
   | 8 | 256 | 128 | 4,517 | 7,944 | 0 |
   | 16 (old default) | 512 | 64 | 3,822 | 7,249 | 0 |
   | 24 | 768 | ~42 | 3,993 | 7,420 | 0 |
   | **32 (new default)** | **1024** | **32** | **3,691** | **7,118** | **0** |
   | 48 | 1536 | ~21 | 6,603 | 9,949 | 3,072 |
   | 64 | 2048 | 16 | 6,603 | 9,949 | 3,072 |

   - **32 warps best (rvec −3.4%)**: 32 tasks → exactly one task/warp and eight in-flight streams/scheduler; IPC 0.66 → 0.72 (instruction count +544 from per-warp prelude S2R/MOVI doubling with warp count — covered by latency-hiding gains);
   - **1,536+ threads is a register cliff**: 21/16 regs trigger 3,072 STK/LDK spills, rvec +73%; with only 32 tasks, 48/64 warps still launch as 32 warps (launch bound lands on the 2048 tier) — pure loss;
   - **24 warps worse than 16**: 32 tasks uneven across 24 warps (8×2 tasks + 16×1), tail load cancels parallel gains; 8 warps leave only 2 streams/scheduler and expose latency.
   - **Adoption (dtype/tail gating)**: float aligned → 32 warps (1024-thread tier, 32 regs/thread, no measured spill); tails and half → keep 16 warps (512-thread tier, 64 regs/thread) — half bit-extract/convert and tail shuffle need more regs; 32-reg tier spilled in measurement (case7 STK 1,920, case8 rvec +18%), so gate back. x2 kernel takes `kMaxWarps` as a template for the launch bound.
   - **14-case paired regression (same source this round, W=16 vs W=32/gated; all PASSED)**:

     | case | shape | tier | W=16 | new dispatch | Δ |
     |---|---|---|---:|---:|---:|
     | case1 | float 16×128 | 32 warp | 3,822 | 3,691 | -3.4% |
     | case2 | float 8×256 | 32 warp | 4,288 | 3,673 | -14.3% |
     | case3 | float 4×512 | 32 warp | 4,023 | 3,866 | -3.9% |
     | case4 | float 2×1024 | 32 warp | 3,907 | 3,811 | -2.5% |
     | case5 | float 2×4096 | 32 warp | 14,899 | 14,167 | -4.9% |
     | case6 | float 2×8192 | 32 warp | 29,160 | 28,131 | -3.5% |
     | case7 | float 2×8190 (tail) | 16 warp | 29,688 | 29,688 | 0 |
     | case8–13 | half shapes | 16 warp | same | same | 0 |
     | case14 | half 2×8190 (tail) | 16 warp | 31,743 | 31,743 | 0 |

     All float-aligned cases improve (−2.5% to −14.3%; case2 largest — 64-block shape goes from 2 tasks/warp to 1); half and tail cases stay on the designed baseline with no regressions. Note: case2–6/8–13 rvec can differ slightly from older §3 numbers after source commits (kTail / batch compares / single-loop merge); within-table comparisons are same-round paired measurements.

## 5. Summary

1. **simd (vbitsort) remains best overall**: smallest ticks and rvec on all 14 cases. Tick gaps ~2.5–5.2× (float) and ~1.9–3.6× (half).
2. **SIMT cost is mainly the compares themselves**: these shapes all take the x2 kernel; the compare core is still 3 instructions/element; half adds ~5% from bit extracts.
3. **Correct simdvf is clearly slower than the old (wrong-result) table**: after inter-phase `src`/`idx` spill + dual loops to keep the 2 KB window, case6 rvec is **89.6K** (old wrong build ~57K) and case13 **56.3K** (old ~36K). Versus simtvf: float ~2.2–3.0×, half ~1.3–1.8×. Bitonic has a serial compare–swap chain per stage; simtvf rank compares are independent and fully parallel.
4. **Next directions**: (a) simtvf’s compare core is already 3 instructions/element — further cuts need a cheaper counting path (e.g. hardware predicated accumulate); (b) hybrid: SIMD vbitsort for full blocks + SIMT only for tails; (c) simdvf needs hardware progress: VSELR dual-issue on EXQ0/EXQ1 or lower thpt/lat, larger VF regs/stack for cross-pair software pipelining, or 64-bit lane compare pairs.
   - **(a) Predicated-IADD benefit estimate (case1, using §4.8 floor formula)**: today’s count sequence is FSETP+SEL+IADD = 3 instructions/compare. If ccec could emit `@p IADD r, r, 1` for dav-c310 SIMT (accumulate only when the predicate is true; SASS `@P IADD` semantics), the compare core drops to 2 instructions/compare, saving 64 SEL per task and whole-VF N 10,112 → ~8,064 (316 → 252 instr/task). Floor estimate: ideal rvec = N/4 ≈ **2,016**; with measured IPC 0.68 (LDS queuing, SHFL chain, launch bubbles unchanged by this change) ≈ 8,064/4/0.68 ≈ **2,950–3,100**, about **~17%–21%** vs today’s 3,742 (theoretical upper bound if bubbles shrink in proportion ~46%; cumulative vs 4,051 ~23%–27%). Pipe check: FSETP-pipe load falls from FSETP+SEL ~4.3K to 2,048; even if predicated IADD shares that pipe it is no longer binding — bottleneck stays single-issue ALU per scheduler. **Hardware can do it; the compiler does not**: camodel `CheckBitMask` shows predicate control in the encoding (compare SEL itself is predicated; LDS/MOV/IMUL/IADD also appear in masked variants), but ccec always materializes SEL from `if`/ternary — experiment #15’s `if (x>v) ++r` matches the ternary product; measured `--cce-aicore-if-predicate` (IfElseElimination, v210 aivloop only) does nothing on this SIMT kernel (SEL still 2,240; rvec stays 3,742). Landing this needs SIMT backend pattern matching or a builtin (e.g. `__builtin_cce_iadd_p`). `VOTE_BALLOT+POPC` is worse for rank: ballot is a horizontal collect (bit ℓ = lane ℓ’s predicate), while rank needs a vertical count of 32 compare values on the same lane — a 32-mask transpose-and-sum (~150 instructions) is more expensive.
5. **scalar/mte2/mte3 are flat across versions** (scalar ~1.0–1.1K; mte scales with bytes from ~0.8K to ~5.3K) — not an optimization target.

---

## Appendix A. Bitonic SIMT measured results (`TSort32_simtvf_bitonic.hpp`)

This section lists full metrics for the **bitonic-network** SIMT solution. Implementation: `include/pto/npu/a5/TSort32_simtvf_bitonic.hpp` (TopK packed-SIMT / `__shfl_xor` 32-lane bitonic; same order as `TSort32_simdvf.hpp`: value descending, equal values by ascending index). Data: a5 simulator, `TSORT32_PERF_USE_SIMTVF=3`, `tests/npu/a5/src/st/testcase/tsort32/run_perf.py --impl simtvf_bitonic`, JSON `perf_simtvf_bitonic.json`; **14/14 passed**. All rvec on **simt** (`rvec_simd=0`, `rvec_sfu=0`).

### A.1 float

| case_name | shape | mte2 | rvec | rvec_simt | scalar | mte3 | kernel ticks |
|---|---|---|---|---|---|---|---|
| case1 | 16×128 | 1,029 | 7,452 | 7,452 | 1,036 | 819 | 10,876 |
| case2 | 8×256 | 997 | 7,388 | 7,388 | 1,054 | 830 | 10,769 |
| case3 | 4×512 | 1,020 | 7,467 | 7,467 | 1,099 | 829 | 10,950 |
| case4 | 2×1024 | 1,033 | 7,345 | 7,345 | 1,099 | 829 | 10,841 |
| case5 | 2×4096 | 2,676 | 27,506 | 27,506 | 1,024 | 2,466 | 34,112 |
| case6 | 2×8192 | 4,867 | 54,197 | 54,197 | 1,035 | 4,662 | 65,277 |
| case7 | 2×8190 | 5,359 | 55,008 | 55,008 | 1,051 | 4,934 | 66,888 |

### A.2 half

| case_name | shape | mte2 | rvec | rvec_simt | scalar | mte3 | kernel ticks |
|---|---|---|---|---|---|---|---|
| case8 | 16×128 | 893 | 7,476 | 7,476 | 1,023 | 815 | 10,651 |
| case9 | 8×256 | 908 | 7,745 | 7,745 | 1,019 | 831 | 10,971 |
| case10 | 4×512 | 908 | 7,572 | 7,572 | 1,023 | 837 | 10,808 |
| case11 | 2×1024 | 908 | 7,600 | 7,600 | 1,036 | 816 | 10,901 |
| case12 | 2×4096 | 2,125 | 27,898 | 27,898 | 1,070 | 2,465 | 34,131 |
| case13 | 2×8192 | 3,775 | 54,269 | 54,269 | 1,046 | 4,651 | 64,238 |
| case14 | 2×8190 | 3,754 | 54,387 | 54,387 | 1,093 | 4,652 | 64,342 |

### A.3 Takeaways

- **Algorithm**: one warp sorts one block (lane `i` holds element `i`); 15-stage bitonic; partner via `__shfl_xor(..., j, 32)`; tail pad `-inf`; write back only the first `n` sorted results.
- **Vs main-text §3 rank-sort SIMT (`TSort32_simtvf_rank.hpp`)**: slower on same shapes (e.g. float case6 rvec **54.2K** vs rank **29.6K**, ~1.8×) because of the 15-stage serial compare–swap chain vs rank’s 32 independent compares.
- **Vs simdvf (SIMD_VF register bitonic)**: faster on same shapes (e.g. float case6 rvec **54.2K** vs simdvf **89.6K**, ~0.6×).
- **Vs vbitsort**: still clearly slower (case6 ticks **65.3K** vs vbs **19.4K**).

---

## Appendix B. Key-based SIMD_VF measured results (`TSort32_simdvf_v1.hpp`)

This section lists full metrics for the **monotonic integer-key bitonic** SIMD_VF solution. Implementation: `include/pto/npu/a5/TSort32_simdvf_v1.hpp` (follows top_k_v2 small bitonic `ops-math/.../top_k_small_bitonic_common.h` `BitonicSmallRegBuildKey32` semantics: value bit pattern → monotonic unsigned key — float ±0 normalize, negatives `~raw`, positives `^sign`, NaN→0 sentinel; half same rule at 16 bits — each stage compare collapses to one unsigned compare; network carries value+key+idx; 15 stages fused in one body, no phase spill; same order as v0: value descending, equal indices ascending). Data: a5 simulator, `TSORT32_PERF_USE_SIMTVF=5`, `run_perf.py --impl simdvf_v1`, JSON `simdvf_v1.json`; **14/14 passed**. All rvec on **simd** (`rvec_simt=0`, `rvec_sfu=0`); column labeled `rvec_simdvf` to distinguish from main-text vbs/simtvf.

### B.1 float

| case_name | shape | mte2 | rvec_simdvf | rvec_simd | scalar | mte3 | kernel ticks |
|---|---|---|---|---|---|---|---|
| case1 | 16×128 | 989 | 20,569 | 20,569 | 1,055 | 824 | 23,958 |
| case2 | 8×256 | 989 | 20,671 | 20,671 | 1,049 | 836 | 23,986 |
| case3 | 4×512 | 939 | 20,570 | 20,570 | 1,060 | 844 | 23,904 |
| case4 | 2×1024 | 925 | 20,575 | 20,575 | 1,126 | 814 | 23,946 |
| case5 | 2×4096 | 2,659 | 78,220 | 78,220 | 1,078 | 2,454 | 84,886 |
| case6 | 2×8192 | 4,874 | 155,085 | 155,085 | 1,058 | 4,640 | 166,174 |
| case7 | 2×8190 | 5,268 | 156,712 | 156,712 | 1,052 | 4,958 | 168,549 |

### B.2 half

| case_name | shape | mte2 | rvec_simdvf | rvec_simd | scalar | mte3 | kernel ticks |
|---|---|---|---|---|---|---|---|
| case8 | 16×128 | 815 | 12,697 | 12,697 | 1,135 | 830 | 15,975 |
| case9 | 8×256 | 846 | 12,870 | 12,870 | 1,051 | 827 | 16,033 |
| case10 | 4×512 | 843 | 12,694 | 12,694 | 1,051 | 819 | 15,822 |
| case11 | 2×1024 | 815 | 12,694 | 12,694 | 1,112 | 835 | 15,888 |
| case12 | 2×4096 | 2,125 | 46,702 | 46,702 | 1,093 | 2,466 | 53,353 |
| case13 | 2×8192 | 3,779 | 92,049 | 92,049 | 1,053 | 4,633 | 101,927 |
| case14 | 2×8190 | 3,750 | 92,049 | 92,049 | 1,131 | 4,651 | 102,083 |

### B.3 Takeaways

- **Algorithm**: same 15-stage (k, j) bitonic and direction masks as v0, but compares use a monotonic integer key instead of the float value (one `vand`+`vcmp`-class key build per element; per stage the network carries value+key+idx: 3×`vselr` + 3×`vsel` vs v0’s 2+2); 15 stages fused in one body with no phase spill.
- **Vs simdvf (v0, float compares)**: slower on same shapes — rvec case1 **20.6K** vs 8.98K (~2.3×), case6 **155.1K** vs 89.6K (~1.7×), case13 **92.0K** vs 56.3K (~1.6×); ticks 1.5–1.9×. Cost is the extra `vselr`/`vsel` set per stage (key travels along) plus key build; benefit is dtype-agnostic monotonic compares (bf16/int without FP compare semantics) and precise NaN/±0 handling.
- **Half beats float (same shape)**: half uses 128-lane b16 vectors (4 blocks/vector) + 16-bit keys; case13 rvec **92.0K** vs case6 **155.1K** (~0.6×) — 4 blocks/vector amortize per-stage fixed cost.
- **Vs simtvf_rank (main §3)**: rvec ~3.0–5.2× slower (case6 **155.1K** vs 29.6K); same reason as Appendix A — serial compare–swap vs independent rank compares.
- **Vs vbitsort**: rvec ~11–19×, ticks ~4.9–8.6× slower (case6 ticks **166.2K** vs vbs **19.4K**).

---

## Appendix C. LSD radix SIMD_VF measured results (`TSort32_radix.hpp`)

This section lists full metrics for the **radix-sort** SIMD_VF solution. Implementation: `include/pto/npu/a5/TSort32_radix.hpp` (LSD radix, `dhistv2`/`chistv2` register histograms; float/half first folded to descending unsigned keys; 8 bits/pass; float 4 passes, half 2; rank = exclusive[digit] + stable in-bucket offset; pad `-inf`). Data: a5 simulator (`cann-9.1.0-beta.1`), `TSORT32_PERF_USE_SIMTVF=4`, `tests/npu/a5/src/st/testcase/tsort32/run_perf.py --impl radix`, JSON `tests/npu/a5/src/st/testcase/tsort32/perf_radix.json`. All rvec on **simd** (`rvec_simt=0`, `rvec_sfu=0`).

**12/14 passed**. `case13` (half 2×8192) and `case14` (half 2×8190) hit simulator `ub_addr_overflow` (`RV_VST` past UB end `0x40000`, tail `0x47fff`) with non-zero exit. The table still shows the `core0_summary_log` counters from those runs — those two rows are **not** performance on correct results.

### C.1 float

| case_name | shape | mte2 | rvec | rvec_simd | scalar | mte3 | kernel ticks |
|---|---|---|---|---|---|---|---|
| case1 | 16×128 | 993 | 49,963 | 49,963 | 1,026 | 835 | 53,282 |
| case2 | 8×256 | 989 | 49,967 | 49,967 | 1,056 | 844 | 53,352 |
| case3 | 4×512 | 989 | 49,978 | 49,978 | 1,045 | 844 | 53,353 |
| case4 | 2×1024 | 1,005 | 49,981 | 49,981 | 1,098 | 843 | 53,382 |
| case5 | 2×4096 | 2,627 | 199,667 | 199,667 | 1,109 | 2,455 | 206,381 |
| case6 | 2×8192 | 5,280 | 398,954 | 398,954 | 1,085 | 4,935 | 410,729 |
| case7 | 2×8190 | 5,296 | 399,116 | 399,116 | 1,091 | 4,934 | 410,912 |

### C.2 half

| case_name | shape | mte2 | rvec | rvec_simd | scalar | mte3 | kernel ticks |
|---|---|---|---|---|---|---|---|
| case8 | 16×128 | 837 | 31,884 | 31,884 | 1,101 | 832 | 35,107 |
| case9 | 8×256 | 837 | 31,884 | 31,884 | 1,101 | 832 | 35,107 |
| case10 | 4×512 | 837 | 31,884 | 31,884 | 1,101 | 832 | 35,107 |
| case11 | 2×1024 | 843 | 31,884 | 31,884 | 1,038 | 829 | 35,040 |
| case12 | 2×4096 | 2,043 | 127,116 | 127,116 | 1,036 | 2,471 | 133,100 |
| case13 | 2×8192 | 3,698 | 254,731 | 254,731 | 1,041 | 4,631 | 264,531 |
| case14 | 2×8190 | 3,705 | 254,731 | 254,731 | 1,050 | 4,658 | 264,647 |

case13 / case14: FAILED, UB overflow.

### C.3 Takeaways

- **Algorithm**: LSD per 32-element block. Float 4 passes, half 2, so at equal block counts half rvec is ~0.64× float (case8 **31.9K** vs case1 **50.0K**). rvec scales linearly with block count: 64-block case1–4 all ~50.0K; case5 256 blocks **199.7K** (4×); case6/7 512 blocks **399K** (8×). Half case8–11 (64 blocks) all **31.9K**; case12 (256 blocks) **127.1K** (4×).
- **mte2 / mte3 / scalar** match the main three versions’ magnitude (scalar ~1.0–1.1K; mte ~0.8K–5.3K with bytes) — not the gap source.
- **Vs vbitsort (main §3)**: slower on every passing case. case1 rvec **50.0K** vs 1.57K (~32×), ticks **53.3K** vs 4.90K (~11×); case6 rvec **399K** vs 8.33K (~48×), ticks **411K** vs 19.4K (~21×).
- **Vs simdvf**: case1 rvec ~5.6× (50.0K vs 8.98K), case6 ~4.5× (399K vs 89.6K); ticks ~4.1–4.3×.
- **Vs simtvf rank**: case1 rvec ~12× (50.0K vs 4.05K), case6 ~13.5× (399K vs 29.6K); ticks ~7.2× / 10×.
- **case13 / case14**: histogram or writeback `RV_VST` past 256KB UB — do not compare against other impls’ large half shapes.

---

## Appendix D. SIMT assembly of the rank compare core (`rank += (x > v) ? 1u : 0u`)

Compare core in `TSort32_simtvf_rank.hpp` (float path, x2 kernel main loop, source lines 225–226):

```cpp
r0 += (xs[k] > v0) ? 1u : 0u;   // 3 SIMT instructions per compare
r1 += (xs[k] > v1) ? 1u : 0u;
```

Disassembly environment: cann-9.3.0-1014 toolchain `llvm-objdump` (9.1 objdump cannot decode hiipu ELF);
object = case1 build `tsort32_kernel.cpp.o` embedded `.aicore_binary` (elf64-hiipu)
`_ZN3pto20simt_sort32x2_kernelIfLj256ELj128ELb0ELj32EEE...` (float 16×128 aligned 32-warp instance, from 0x1988 for 0x798 B).

### D.1 Three instructions per compare

Source `r0 += (xs[k] > v0) ? 1u : 0u` compiles to (R19 = broadcast compare value xs[k] from LDS.b32,
R3 = this lane’s slot-0 value v0, R21 = constant 1, RZ = zero register):

```asm
FSETP.GT.fp32.AND  P2, PT, R19, R3, PT   // P2 = (xs[k] > v0); FP compare writes predicate
SEL                R27, R21, RZ, P2      // R27 = P2 ? 1 : 0; materialize predicate (R21=1, RZ=0)
IADD               R15, R15, R27         // r0 += R27; rank accumulate
```

- `FSETP.GT.fp32.AND`: floating compare, GT, result AND’d into predicate P2 (8 B encoding, e.g. `74260610e18a08dc`);
- `SEL`: ternary select materializes the predicate as a 0/1 integer (8 B encoding, e.g. `362afe80019e005c`) — predicates are not IADD operands; this is the step §5(a) says predicated IADD could remove;
- `IADD`: rank accumulate (8 B encoding).

3 instructions / 24 B per compare. The compiler issues FSETP for a batch of 8 broadcast values first, then consumes with a lagged SEL/IADD chain (§4.8 batch-compare schedule); register allocation reuses the same physical register for the SEL temp and the accumulator (temp’s last use is the accumulate).

### D.2 Disassembly excerpt (inside the k loop; 4 consecutive broadcast values × 2 targets, interleaved)

```asm
LDS.b32            R26, [R26]                                  // load next broadcast value
FSETP.GT.fp32.AND  P2, PT, R19, R3, PT    // xs[0] > v0
SEL                R27, R21, RZ, P2
FSETP.GT.fp32.AND  P2, PT, R19, R0, PT    // xs[0] > v1
FSETP.GT.fp32.AND  P3, PT, R24, R3, PT    // xs[1] > v0
IADD               R27, R18, R27          // r1 += (xs[0] > v0)   <- IADD lags SEL
SEL                R18, R21, RZ, P2
FSETP.GT.fp32.AND  P2, PT, R24, R0, PT    // xs[1] > v1
SEL                R24, R21, RZ, P3
FSETP.GT.fp32.AND  P3, PT, R25, R3, PT    // xs[2] > v0
IADD               R15, R15, R18          // r0 += (xs[0] > v1)
...
```

### D.3 Counts and cost (case1)

| Instruction | Whole-kernel count | Per task | Per compare | Notes |
|---|---:|---:|---:|---|
| FSETP.GT.fp32 | 2,048 | 64 | 1 | 32 broadcast values × 2 targets (v0/v1) |
| SEL | ~2,240 | ~70 | 1 | 64 compares + ~6 act/address selects |
| IADD | ~2,400 | ~75 | 1 | 64 compare accumulates + ~11 address/loop |

- The three together ~6,100 instructions = **~61%** of whole-kernel N (~10,112) — the bulk of the §4.8 instruction-throughput floor;
- 3 instructions × 8 B = 24 B encoding per compare; broadcast LDS is another 32/block (once per compare value);
- Why SEL cannot be dropped (ISA gap): IADD has no predicate input field, FSETP does not set carry, and there is no u16→u32 width widen — see §5(a) predicated-IADD estimate. The x1 kernel (source line 98) and tail shuffle path (lines 242–243) generate the same three-instruction sequence for the same compare shape.
