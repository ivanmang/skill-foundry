# TSORT32 SIMT Solution Design (a5)

> Implementation: `include/pto/npu/a5/TSort32_simtvf_rank.hpp` (384 lines)
> Baseline: `include/pto/npu/a5/TSort32.hpp` (SIMD `vbitsort` version)
> Performance data: [tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md) (current version vs SIMD)

## 1. Overview

TSort32 sorts each row of the input matrix in independent **32-element blocks in descending order**, and emits (value, index) pairs (8 B each). The SIMD path relies on the hardware `vbitsort` instruction (on the sfu engine). This SIMT path **uses no SIMD/sort hardware instructions**; all rvec lands on the simt engine.

The current (second-generation) design replaces the previous u64-packed bitonic network with **rank sort (counting sort)**: each element’s output position (rank) is the count of strictly greater elements in the block; ties are fixed by original index; then one scatter writes to the final position. There is no compare–swap network and no 64-bit shuffle.

**Current performance (a5 simulator, rank sort)**:

| case | shape | rvec | kernel ticks |
|---|---|---|---|
| case1 | float 2×32 | 716 | 3,225 |
| case2 | half 4×64 | 1,397 | 4,058 |
| case3 | float 1×8192 | 15,198 | 21,919 |
| case4 | float 2×13 (tail) | 793 | 3,468 |
| case5 | float 1×4164 | 8,791 | 13,833 |
| case6 | float 2×2084 | 8,163 | 12,983 |
| case7 | float 2×100 (tail) | 967 | 3,548 |

- All 7 cases pass validation.
- Vs SIMD comparison: see [tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md).

### 1.1 Semantics (aligned with golden)

For each 32-element block of each row:

1. **Descending** sort; equal values keep **ascending original column index** (golden is `np.argsort(-x, kind="stable")`);
2. Emit (value, index) pairs: float `[value(4B), index(4B)]`, half `[value(2B), 0(2B), index(4B)]`;
3. **Tail blocks**: when the column count is not a multiple of 32, only the valid `n` (< 32) elements in the block are sorted and written; other positions are left untouched;
4. Supports arbitrary `validCol`, multiple rows (independent row strides), float/half; when the idx row stride is 0, multiple rows share one idx row.

### 1.2 Overall structure

```
TSORT32_IMPL (3-arg / 4-arg with tmp)              <- TSORT32() entry from pto-inst.hpp
  └─ TSort32Impl (full / tail / LargeTmpBufferImpl)   tmp tile unused
        └─ Sort32SimtLaunch                    <- unified launcher (scalar-side dispatch)
              ├─ totalBlocks <= 16 → simt_sort32_kernel    (1 warp / block, warps = totalBlocks)
              └─ totalBlocks >  16 → simt_sort32x2_kernel  (half-warp / block, warps = min(16, ceil(blocks/2)))
```

- Both kernels are `__simt_vf__ LAUNCH_BOUND(512)`, launched via `cce::async_invoke`; inside the kernel, blocks are walked with stride `blockDim.y`;
- The SIMD path needs `tmp` for whole-row copy and pad on tails; the SIMT path handles tails with lane predicates and does not use `tmp`.

## 2. Core algorithm: rank sort

### 2.1 Rank formula

Output position of element `i` (value `v_i`) in the block:

```
rank_i = #{ j : v_j > v_i }  +  #{ j < i : v_j == v_i }
```

The first term is the strict-greater count (main loop); the second is the stability tie fix (rare path). All ranks are distinct and cover `[0, n)`, so each element needs **one 8 B scatter** (two 4 B stores) to land in its final position — no swaps or multi-pass processing.

#### 2.1.1 Step-by-step in-block rank example

A real full block has `n = 32`; each lane compares against the other 31 elements with `>`. The same steps are shown below on a 4-element toy block (matches `simt_sort32_kernel`: lane `i` holds element `i`; `simt_sort32x2_kernel` runs the same math once for element `l` and once for `l+16`). Sort semantics: **descending** in-block; equal values by **ascending original index** (same as `np.argsort(-x, kind="stable")`).

Input values and original column indices:

| index i | 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- |
| value | 5 | 3 | 5 | 1 |
| idx | 0 | 1 | 2 | 3 |

Walk through **lane 2** (holds `v = 5`, `i = 2`) and show the whole-block result.

**Step 1 — Thread loads its own element**

Lane `i` reads `vi = srcBlk[i]`, `raw` (value bit pattern), and `id = idxBlk[i]` from the block start. On a tail, lanes with `lane >= n` are inactive: they broadcast `−inf` during compares and do not write. In this example all 4 lanes are live.

**Step 2 — Strict-greater count (main path)**

Each lane walks every element in the block and accumulates `#{j : value[j] > vi}`. Full blocks use broadcast UB loads (paired `Sort32Word` reads); tails use `__shfl` to fetch values. Hand count for this example:

| index i | v | strictly greater | preliminary rank |
| --- | --- | --- | --- |
| 0 | 5 | none | 0 |
| 1 | 3 | two 5s | 2 |
| 2 | 5 | none | 0 |
| 3 | 1 | 5, 3, 5 | 3 |

The rank vector is `[0, 2, 0, 3]`. The two elements with value 5 share the **same** preliminary rank 0 — the main loop only counts `>`, and does not distinguish equal-value order.

**Step 3 — Tie detection (sum check)**

With no ties, ranks are a permutation of `0..n-1` and sum to `n(n-1)/2`. Here:

```
sum(rank) = 0+2+0+3 = 5
n(n-1)/2  = 4×3/2   = 6
```

`sum != permSum` means there is a tie, so the fix path runs. The source reduces each lane’s rank with `__shfl_xor` and compares. Random float data almost never enters the fix; half-precision integer data (e.g. case2) often does.

**Step 4 — Tie fix (stable order)**

Same preliminary rank ⟺ same value. For each lane, intersect “lanes with my rank” with “lanes with a smaller index than mine”, then `rank += popc(...)` (source: `__ballot` on each of the five rank bits, intersect, then `__popc`). Semantically:

```
rank[i] += #{ j < i : rank[j] == rank[i] }
```

For this example:

- i=0, rank=0: no same-rank lane to the left → stays **0**
- i=2, rank=0: i=0 also 0 → add 1 → **1**
- i=1 / i=3: no equal-value peers → stay 2 / 3

After the fix, ranks = `[0, 2, 1, 3]`, all distinct and covering `[0, 4)`.

**Step 5 — One scatter by rank**

Each live lane writes `dst[2·rank] = raw` and `dst[2·rank+1] = id` (two 4 B stores; for half, the high 16 bits of `raw` are 0 as pad). Result:

| output rank | value | original idx |
| --- | --- | --- |
| 0 | 5 | 0 |
| 1 | 5 | 2 |
| 2 | 3 | 1 |
| 3 | 1 | 3 |

Value sequence: `[5, 5, 3, 1]`. Of the two equal 5s, the earlier one (index 0) stays in front.

**Source mapping**

| Step | Code |
| --- | --- |
| Self load | `simt_sort32_kernel` / `simt_sort32x2_kernel` read `vi`/`raw`/`id` |
| Strict greater | full: `srcWords[q].v[h] > vi`; tail: compare after `__shfl` |
| Sum check | `__shfl_xor` reduce vs `n(n-1)/2` |
| Tie fix | `__ballot` × 5 + `__popc(same & lower-lane mask)` |
| Scatter | `pd[0]=raw; pd[1]=id` at `colBase + rank` |

In the x2 kernel, lane `l` holds elements `l` and `l+16` and runs steps 2–5 for `r0`/`r1` separately; for the tie fix, element `l+16` also counts every same-rank index among the first 16, plus lower lanes in the back half.

### 2.2 Strict-greater count

- **Full block (`n == 32`)**: 32 compare values are read with **broadcast UB loads** (every lane in the warp reads the same address); each lane compares against its own value and accumulates. Loads use 8 B `Sort32Word<T>` units (2 floats / 4 halves); the fully unrolled inner loop accesses members `v[h]`, so the compiler emits paired loads — one load feeds 2 (float) or 4 (half) compares. The outer loop advances in steps with `#pragma unroll 1` to control code size (§4).
- **Tail (`n < 32`)**: values come from `__shfl` across lanes; out-of-range lanes provide −inf (never counted); no UB read past the block.
- Each compare compiles to `FSETP + SEL + IADD` (3 instructions) — the main instruction cost on large shapes.

### 2.3 Tie detection and fix

- **Detect**: with no ties, ranks are a permutation of `0..n-1` and sum to `n(n-1)/2`; with ties, equal values get the same (too-small) rank and the sum is strictly smaller. Reduce the rank sum with `__shfl_xor` and compare to `n(n-1)/2`; enter the fix only on mismatch (almost never for random float).
- **Fix**: same rank ⟺ same value. Ballot each of the five bits of rank, intersect bit-wise to get the “same-rank-as-me” lane set `same`, then `rank += popc(same & lower-lane mask)`. Five ballots, independent of `n`.
- case2 (half, integer data in −9..9) has many ties per block; the fix-path cost shows up in case2’s rvec.

### 2.4 Write-back

- `raw` (value bit pattern) is captured at load time: float reads a 32-bit word directly; half reads the containing 32-bit word and shifts out the half-word, so the high 16 bits are naturally 0 — matching the golden pad.
- Each live element writes `dst[2·rank] = raw` and `dst[2·rank+1] = idx` as two 4 B stores; inactive lanes do not write.

## 3. Two kernels (scalar-side dispatch by block count)

| kernel | mapping | work per iteration | when |
|---|---|---|---|
| `simt_sort32_kernel` | 32 lanes × 1 element; lane `i` holds element `i` | 1 block / warp | `totalBlocks ≤ 16`: each block owns a warp — max parallelism, lowest latency |
| `simt_sort32x2_kernel` | half-warp per block; lane `l` holds elements `l` and `l+16` | 2 blocks / warp | `totalBlocks > 16`: throughput-bound; amortize fixed cost over 2 blocks |

**x2 kernel details**:

- The warp’s `t`-th task handles block `2t` (low half-warp) and `2t+1` (high half-warp); if the block count is odd, the last task’s high half-warp runs empty with `n = 0`.
- The full-block path requires **both half-warps to be full blocks** (`__any(n != 32)` is false — warp-uniform); each broadcast value is compared against two local values (`r0`, `r1`), reading 4 `Sort32Word`s per step.
- Tail path: each step shuffles two values from this half-warp’s lane `16h + j` (elements `j` and `j+16`), 16 steps total.
- Tie detection reduces within the half-warp (xor offsets 8/4/2/1); the fix uses three lane masks: element `l` only needs lower lanes in slot 0 (`same00`); element `l+16` needs all lanes in slot 0 (`same10`) plus lower lanes in slot 1 (`same11`).

**Why two kernels instead of one**: with only the x2 kernel, case1’s 2 blocks serialize on 1 warp (instead of 2 warps in parallel), and rvec regresses from ~1,000 to 1,500–2,500; keeping both mappings in one kernel blows the 2 KB prefetch window (§4). Two `__simt_vf__` kernels each get their own prefetch window, so the small-shape kernel can stay within 2 KB.

## 4. Hard constraint: 2 KB icache prefetch window

- At VF launch, peek prefetch starts at the 128 B line that holds the kernel entry and takes only 16 lines = **2 KB**. Code outside the window (including a trailing `SIMT_END`) demand-misses on first execute — ~400–500 cycles per line.
- Small shapes only have a few hundred cycles of useful work, so one miss can double rvec: in experiments, merely placing `SIMT_END` at 0x858 moved case1 from ~700 to ~1,500.
- Therefore `simt_sort32_kernel` is kept to **0x7f0 bytes** (float) by:
  - using a shuffle loop on the tail path (4 elements/step) instead of unrolled UB loads;
  - advancing the full-block path in 2 steps (`#pragma unroll 1`);
  - doing integer division (row from block id) with a single FP multiply (§5).
- `simt_sort32x2_kernel` only serves large shapes; one miss is negligible vs 8K+ cycles, so it can unroll more (4 `Sort32Word`s/step, 0x8d0 bytes).
- Code size is reconstructed from camodel `instr_log.dump`: last PC − first PC executed by the same warp.

## 5. Implementation notes

1. **Integer division** `Sort32DivU32`: `q = (uint32_t)((float(e) + 0.5f) * invD)`, with `invD = 1/blocksPerRow` precomputed on the scalar side. `e + 0.5` is at least `0.5/d` away from multiples of `d`, larger than single-precision rounding error, and exact for `e < 2^21`; block ids are far below that under UB capacity. Saves ~10 instructions vs “FP estimate + ±1 correction”.
2. **Half stays off the stack**: `bit_cast` between half and u16, or reusing a 16-bit load as an integer, makes the compiler round-trip through STK/LDK (~1,000 cycles each). `raw` instead reads a 32-bit word and shifts (`Sort32LoadRaw`).
3. **No explicit u64 loads**: they emit 64-bit `SHFI` and wreck the schedule; paired loads only appear when struct members are fully unrolled.
4. **Full-block predicate must be warp-uniform**: the x2 kernel uses `__any` so the full-block loop has no divergence.
5. **Tie detection stays off the hot path**: the fix runs only when `__any(sum != n(n-1)/2)`; no ballot on the main path.

## 6. Performance analysis

### 6.1 Small shapes (case1/2/4/7): latency-bound

Each block owns a warp; warp count ≤ 8; ≤ 2 warps per scheduler — not enough to hide LDS (~28 cycles), SHFL (~22), or VOTE (~11). `#pragma unroll 1` also costs ~24 cycles per back-edge. rvec is about 700–1,400, including VF cold start and icache prefetch contention (~300 cycles, not controllable).

### 6.2 Large shapes (case3/5/6): throughput-bound

- Steady-state IPC per scheduler ~0.7–0.8; rvec ≈ total instructions / 4 schedulers / IPC.
- x2 kernel ≈ 313 instructions per task (2 blocks): full-block loop 4 passes × 60 (8 loads + 16×3 compares + 4 loop overhead) + ~73 fixed per task (division, addressing, self loads, tie check, 4 stores, loop control). That is **~157 instructions/block** (previous one-block mapping ~204/block).
- The compare core (3 instructions/element) is ~60% — the remaining main cost.

### 6.3 Optimization history and failed experiments

| # | Version / experiment | Result | Root cause |
|---|---|---|---|
| 1 | Previous: u64-packed bitonic, E=1/E=4 | Baseline (case6 13,266) | 15-stage compare–swap; shuffle/issue limited |
| 2 | E=8 bitonic mapping | Failed | case5/6 `SIMT_STK STACKOVERFLOW`; case2 30,677 |
| 3 | **Rank sort, paired loads, tail shuffle, sum check** (v7) | case1 1,001; case6 9,797 | One compare pass/element (3 instructions); no swap network |
| 4 | Shuffle broadcast on full blocks too | case1 2,002; reverted | SHFL latency worse than broadcast LDS |
| 5 | 4 accumulators | case6 10,649; reverted | More instructions; no gain when throughput-bound |
| 6 | 8 / 32 warps | 11,973 / 10,991; reverted | 16 warps best |
| 7 | Explicit u64 loads | case1 2,270; reverted | 64-bit SHFI wrecks schedule |
| 8 | FADD sign-bit counting | Reverted | Same instruction count; unsafe for inf/FTZ |
| 9 | **x2 mapping (half-warp per block)** | case6 8,778; but case1 2,557 | Large: instr/block 204→157; small: 1-warp serialize + code > 2 KB |
| 10 | Shrink x2 kernel (tail unroll 2, 3-mask fix, single permSum formula, FP div) | 0x9b8 → 0x7e8 bytes; case1 1,668 | Code fits 2 KB; small shapes still single-warp serial |
| 11 | Software pipeline (prefetch next-pass loads) | case1 2,127; reverted | Extra MOV/addressing; back-edge cost unchanged |
| 12 | **Dispatch two kernels by block count** | case1 716; case5 8,635; case6 8,762 | Small shapes back to 1 warp/block; each kernel has its own 2 KB window |
| 13 | **x2 full block: 4 Sort32Word/step (final)** | case6 8,163; case5 8,791 | Loop passes 8→4 |
| 14 | 8 Sort32Word/step | case6 8,618; reverted | Code size and register pressure rise |
| 15 | `if (x > v) ++r` spelling | No change | Same instructions as ternary |

**Lessons**:

1. For 32-element blocks, O(n²) rank counting (32 independent compares per element) fits SIMT better than an O(n log² n) bitonic network (15 serial swap stages): compares have no data dependence, and broadcast loads have no bank conflict.
2. Small shapes care first about icache and warp parallelism; large shapes care first about instructions/block. When those conflict, solve with scalar-side dispatch to independent kernels.
3. Handle stability with “sum check + rare-path fix”, not `>=` / index tests in the main loop.

## 7. Code map

`include/pto/npu/a5/TSort32_simtvf_rank.hpp`:

| Symbol | Role |
|---|---|
| `Sort32DivU32(e, invD)` | FP-reciprocal integer division (row from block id) |
| `Sort32Word<T>` | 8 B-aligned value group for paired broadcast loads |
| `Sort32LoadRaw<T>(blk, i)` | Read element bit pattern as u32 (half via 32-bit word shift; avoids stack trips) |
| `simt_sort32_kernel` | One warp / block: full-block 2-step broadcast-load count; tail shuffle count; 32-lane sum check and fix |
| `simt_sort32x2_kernel` | Half-warp / block: 2 elements/lane; full-block 4 steps × 4 Sort32Word; tail 16-step shuffle; half-warp sum check and 3-mask fix |
| `Sort32SimtLaunch` | Scalar dispatch: `totalBlocks ≤ 16` → single-block kernel, else x2 kernel |

## 8. How to reproduce

```bash
# Single case (correctness + perf; take rvec and kernel ticks from camodel_log/core0_summary_log)
# From the pto-isa repo root, after sourcing the CANN env:
python3 tests/script/run_st.py -r sim -v a5 -t tsort32 -g TSort32Test.case1
```

Common camodel logs (`tests/npu/a5/src/st/build/bin/camodel_log/`): `core0_summary_log` (rvec busy cycles, kernel ticks),
`core0.veccore0.instr_log.dump` (SIMT instructions, PC, schId/warpId, stallCyc — reconstruct static asm and code size),
`core0.veccore0.rvec.icache1.dump` (icache prefetch / MISS).
