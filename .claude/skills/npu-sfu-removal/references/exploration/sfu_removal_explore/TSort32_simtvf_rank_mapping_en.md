# TSort32 SIMT Rank: How Threads Map to Data

Source: `include/pto/npu/a5/TSort32_simtvf_rank.hpp`.

The sort unit is 32 consecutive elements in one row, called a block. Each block is sorted on its own. A sort never crosses a row or a block boundary. In the output, each element occupies 8 bytes: the low 4 bytes are the original bits of the value, and the high 4 bytes are the corresponding `uint32` index.

## 1. How the input is split into blocks

`src` is stored in row-major order. Its element type is `float` (4 bytes) or `half` (2 bytes). `idx` is `uint32` and lines up with `src` one to one. When `idx` has only one row, `idxStride = 0`, and every row reuses that same row of indices.

```
totalBlocks = validRow * blocksPerRow
row         = blk / blocksPerRow
colBase     = (blk % blocksPerRow) * 32
n           = min(32, validCol - colBase)
```

The values of block `blk` start at `src[row * srcStride + colBase]`, and the indices start at `idx[row * idxStride + colBase]`. The `n` elements after that start take part in the sort, with indices `0 .. n-1`. When the column count is a multiple of 32, every block is a full 32 elements.

Take `16×128` as an example. Each row has 128/32 = 4 blocks, so there are 16×4 = 64 blocks in total. Block 0 is columns 0–31 of row 0, block 1 is columns 32–63 of row 0, and block 4 is the first block of row 1 (columns 0–31).

## 2. Plan

The resident-warp cap is `SORT32_MAX_WARPS = 16`. One warp is 32 threads, and `threadIdx.x` is the lane.

| Condition | Kernel | Grid |
| --- | --- | --- |
| `totalBlocks <= 16` | `simt_sort32_kernel` | `dim3{32, totalBlocks}` |
| `totalBlocks > 16` | `simt_sort32x2_kernel` | `dim3{32, min(16, ceil(totalBlocks/2))}` |

`threadIdx.y` is the warp id. When there are more blocks than resident warps, the same warp walks the remaining blocks in steps of `blockDim.y`, starting from `threadIdx.y`.

## 2.1 One warp handles one block

This path is used when `totalBlocks <= 16`. `blockDim.y = totalBlocks`, so each warp handles exactly one block: `blk = threadIdx.y`.

Lane `i` holds only element `i` of that block:

```
lane i  →  srcBlk[i], idxBlk[i]     (valid only when i < n)
```

On a full block, the 32 lanes cover the 32 elements exactly. On a tail block with `n < 32`, lanes with `lane >= n` do not write a result. During the compare, those lanes broadcast `-inf`, so they are not counted into anyone else's rank.

`4×128` is exactly 16 blocks, and each warp handles one block. Blue numbers are `threadIdx.x`. Orange numbers are data indices.

![4x128: one warp handles one block](TSort32_simtvf_rank_4x128.svg)

Rank is the number of elements strictly greater than this one. When there are no ties, the 32 ranks are a permutation of `0 .. n-1`. When there are ties, the lane also counts elements to its left that have the same rank, and adds that count to its own rank, so equal values keep their original order.

Store position:

```
dst row start + (colBase + rank) * (8 / sizeof(T))
```

The stride is counted in elements of `T`. One step is 2 floats, or 4 halves, and either way that is 8 bytes. Two `uint32` values are then written: `raw` and `id`. Each element is scattered to its own rank. The store is not in lane order.

## 2.2 A half-warp handles one block, two elements per thread

When `totalBlocks > 16`, the kernel is `simt_sort32x2_kernel`. One warp is split into two half-warps of 16 threads, and each half handles one block.

```
half = lane / 16          // 0: lanes 0–15; 1: lanes 16–31
l    = lane % 16          // position inside the half-warp, 0–15
blk  = task * 2 + half
```

`task` starts at `threadIdx.y` and steps by `blockDim.y`. Therefore:

- Lanes 0–15 handle the even block `task*2`.
- Lanes 16–31 handle the odd block `task*2+1`.
- When the block count is odd, only one half is live on the last pass. The other half has `n = 0` and writes nothing.

Each live thread holds two elements of its own block, 16 apart:

```
thread l in lanes 0–15   →  elements l and l+16
thread l in lanes 16–31  →  elements l and l+16 of the next block
```

The mapping for a full block:

| threadIdx.x | Block | Element indices held |
| --- | --- | --- |
| 0 | `task*2` | 0, 16 |
| 1 | `task*2` | 1, 17 |
| … | … | … |
| 15 | `task*2` | 15, 31 |
| 16 | `task*2+1` | 0, 16 |
| 17 | `task*2+1` | 1, 17 |
| … | … | … |
| 31 | `task*2+1` | 15, 31 |

`64×128` has 256 blocks and takes this path. Blue numbers are `threadIdx.x`. Orange numbers are indices inside the block. The whole figure is colored by warp.

![64x128: a half-warp handles one block](TSort32_simtvf_rank_64x128.svg)

When `n < 32`, the front half turns off threads with `l >= n`, and the back half turns off threads with `l+16 >= n`. For example, with `n = 20`, elements 0–15 and 16–19 are valid, and elements 20–31 do not take part.

The two ranks are computed separately: `r0` is for element `l`, and `r1` is for element `l+16`. The compare still counts how many elements are strictly greater. On a tie, element `l` is compared only with same-rank elements at smaller indices. Element `l+16` also adds every same-rank element among the first 16, plus the same-rank elements in the back half whose lane is lower.

At store time the base address is already at `colBase`, and the two `uint32` values sit next to each other:

```
dstBlk[2 * rank]     = raw
dstBlk[2 * rank + 1] = id
```

This is the same 8-byte layout as `(colBase + rank) * (8 / sizeof(T))` in Section 3.

## 3. The concrete assignment on 64×128

`64×128` has 4 blocks per row, so 64×4 = 256 blocks. That is more than 16, so the x2 kernel is used.

```
tasks = ceil(256 / 2) = 128
warps = min(16, 128)  = 16
```

The grid is `dim3{32, 16}`. Warp `y` starts `task` at `y` and steps by 16, for 8 passes: `task = y + 16k` (`k = 0 .. 7`). Each pass, the two half-warps each handle one block, so each warp handles 16 blocks, and 16×16 = 256.

| Pass k | threadIdx.x 0–15 | threadIdx.x 16–31 |
| --- | --- | --- |
| 0 .. 7 | block `2(y + 16k)` | block `2(y + 16k) + 1` |

Block `b` is on row `b / 4`, and its column start is `(b % 4) * 32`. An even warp `2m` therefore covers columns 0–63 of rows `m, m+8, …, m+56`. The odd warp `2m+1` covers columns 64–127 of those same rows.

The 8 passes of warp 0 are columns 0–63 of rows 0, 8, 16, 24, 32, 40, 48, and 56: `threadIdx.x` 0–15 sorts columns 0–31 of that row, and `threadIdx.x` 16–31 sorts columns 32–63. Warp 1 sorts columns 64–127 of those same 8 rows. Warps 2 and 3 use the same rule for rows 1, 9, 17, and so on through row 63.

## 4. Conclusion

`SORT32_MAX_WARPS = 16` pins the resident thread count at 512, with 64 registers per thread. On A5 the SIMT register file has a fixed total size. The three launch bounds are three ways of slicing that same file:

| `LAUNCH_BOUND` | Resident threads | Registers per thread | Resident warps |
| --- | --- | --- | --- |
| 2048 | 2048 | 16 | 64 |
| 1024 | 1024 | 32 | 32 |
| 512 | 512 | 64 | 16 |

Both kernels are launched with `LAUNCH_BOUND(SORT32_MAX_WARPS * 32)`, so 16 warps land in the third row. In `simt_sort32x2_kernel`, each thread keeps two live copies of value, raw, idx, and rank, and still needs room for shuffle, ballot, and addresses. 64 registers hold those values. At 32 or 16 registers per thread, the compiler spills live values to the stack. One stack trip for half costs about 1000 cycles, and a tighter bound trips `SIMT_STK STACKOVERFLOW`. 32 warps paired with 64 registers each would exceed the register file, and the simulator asserts immediately.

The warp count also has to feed 4 schedulers. 16 warps means 4 per scheduler, which is enough to hide the memory latency of large shapes. `LAUNCH_BOUND(1024)` runs with 32 warps, but it is slower than 16. With 8 warps, each scheduler has only 2, the latency cannot be hidden, and that is slower too. 16 is the point where "64 registers, no spill" meets "4 schedulers kept busy".

This constant is also the boundary between Section 3 and Section 4. When the block count does not exceed the resident warp count, each block owns one warp. Changing the constant changes both the register tier and that boundary.

## Appendix

`n` elements in one block (`n = 32` for a full block) are sorted in descending order, stably. Each lane is responsible for only its own element. `simt_sort32x2_kernel` runs the same calculation once for element `l` and once for element `l+16`.

```
function Sort32(value[0 .. n-1], idx[0 .. n-1]):
    // lane i holds value[i] and idx[i]
    parallel for lane i in 0 .. n-1:
        rank[i] = 0
        for j in 0 .. n-1:
            if value[j] > value[i]:
                rank[i] += 1

    // with no ties, rank is exactly a permutation of 0 .. n-1
    if sum(rank) != n * (n - 1) / 2:
        parallel for lane i in 0 .. n-1:
            for j in 0 .. i-1:
                if rank[j] == rank[i]:
                    rank[i] += 1

    parallel for lane i in 0 .. n-1:
        dst[rank[i]] = (value[i], idx[i])
```

Take `[5, 3, 5, 1]` as an example, with indices `0, 1, 2, 3`.

The first step counts only strictly greater values:

| Index | Value | Greater than it | rank |
| --- | --- | --- | --- |
| 0 | 5 | none | 0 |
| 1 | 3 | two 5s | 2 |
| 2 | 5 | none | 0 |
| 3 | 1 | 5, 3, 5 | 3 |

The ranks are `[0, 2, 0, 3]`. The sum is 5, not `4×3/2 = 6`, so there is a tie.

The second step fixes ties in index order. The two ranks of 0 belong to indices 0 and 2. Index 0 has no same-rank element to its left, so its rank stays 0. Index 2 has one to its left, so its rank becomes 1. The values 3 and 1 have no equals, so their ranks stay put. The result is `[0, 2, 1, 3]`.

The third step stores by rank:

| rank | Stored value | Original index |
| --- | --- | --- |
| 0 | 5 | 0 |
| 1 | 5 | 2 |
| 2 | 3 | 1 |
| 3 | 1 | 3 |

The result is `[5, 5, 3, 1]`. Of the two equal 5s, the one that was earlier stays in front. In the source, the first step is a compare-and-count, the tie fix is `__shfl_xor` and `__ballot`, and the final store writes `(value, index)` to `colBase + rank`.

## Suggestion

If a SIMT hardware instruction is added for rank sort, a warp-collective `WRANK.ST` is the right shape. It does not read memory, and it does not write the sorted result. Each of the 32 lanes hands over the key in its register and receives a stable rank:

```
rank_i = (how many lanes have a key strictly greater than key_i)
       + (how many smaller lane ids have a key equal to key_i)
```

A smaller rank comes first, so the order is descending, and equal keys keep their original lane order. For four lanes with keys `3, 9, 9, 1`:

| lane | key | Count of greater keys | Count of equal keys on the left | rank |
| --- | --- | --- | --- | --- |
| 0 | 3 | 2 | 0 | 2 |
| 1 | 9 | 0 | 0 | 0 |
| 2 | 9 | 0 | 1 | 1 |
| 3 | 1 | 3 | 0 | 3 |

When there are no ties, the 32 ranks are a permutation of `0 .. 31`. When there are ties, the equal keys on the left split the shared ranks apart, and the results are still all different.

The instruction needs the following:

- A warp-collective operation, in the same class as `__ballot` and `__shfl`. Lane `i` compares against each of the other 31 lanes and counts.
- Stable order defaults to the lane id. When the order is not the lane id, an optional register supplies it.
- When fewer than 32 elements are valid, inactive lanes do not take part in the count. The effect is the same as a key of `-inf`. Ranks of the valid lanes fall in `0 .. n-1`.
- At least `float` and `half` must be comparable. The ordering of NaN, `-inf`, and `+0/-0` must match the current software sort.

Scattering `(value, index)` to `dst[rank]` stays the existing store. `WRANK.ST` replaces only the counting.

It is equivalent to this stretch of the full-block path in `simt_sort32_kernel`. It does not include the broadcast `LDS`, and it does not include the final `STS`. In the current compiled code, each compare is `FSETP.GT + SEL + IADD`, which is 96 instructions for 32 keys. The tie fix is 5 `BALLOT`s that hand out, bit by bit, "lanes whose key equals mine", then one `POPC` that counts the equal keys on the left. The 5 `SHFL.XOR`s used for detection exist only so software can skip the fix path. They do not appear in the hardware instruction. Together:

```
32 × (FSETP.GT + SEL + IADD)
+  5 × BALLOT + POPC + IADD
```

A tail block today does a `__shfl` and then the compare. When the key is still in UB, the broadcast `LDS` stays in front of `WRANK.ST`. This instruction covers the path where one warp sorts one unordered block. Merging several already-sorted lists uses a binary count, and that is not part of this instruction.
