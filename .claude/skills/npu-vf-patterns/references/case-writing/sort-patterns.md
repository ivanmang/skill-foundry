# Sort Patterns on A5 — VBS32 and VMS4 (SFU)

Bitonic sort (`vbitsort` / VBS32) and 4-way merge sort (`vmrgsort4` / VMS4) execute on
the **SFU** (Special Function Unit), a dedicated pipeline separate from the EXU.

> **Compiler intrinsic names**: `vbitsort`, `vmrgsort4`, `get_vms4_sr`
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)

---

## SFU Overview

The SFU is a separate pipeline from EXU/LSU/GSU. It handles three instruction families:

| Instruction | CCE Name | Throughput | Latency | Description |
|-------------|----------|:----------:|:-------:|-------------|
| VBS32 | `vbitsort` | 16 cycles | 18 cycles | Bitonic sort of 32-element groups |
| VMS4 | `vmrgsort4` | ~8 cycles | ~10 cycles | 4-way merge of pre-sorted lists |
| VNCHWCONV | `vnchwconv` | ~16 cycles | ~21 cycles | Channel conversion (NCHW format) |

SFU dispatches through the same frontend as EXU but executes independently. Total kernel
time is `max(simd_busy, sfu_busy) + overhead`. Monitor with PMU counter `sfu_busy_cycle`.

---

## 1. VBS32 — Bitonic Sort (vbitsort)

Sorts elements within groups of 32 in ascending order. Each group is independently sorted.

### Signature

```cpp
void vbitsort(__ubuf__ T *dst, __ubuf__ T *src, __ubuf__ uint32_t *idx, uint32_t repeatCount);
```

- `dst`: output buffer (sorted values). Stride is `BLOCK_SIZE * typeCoef` between groups, where `typeCoef` is 2 for float, 4 for half (dst is wider than src because it stores both values + indices interleaved)
- `src`: input buffer (unsorted values). Stride is `BLOCK_SIZE` (32 bytes) between groups
- `idx`: index buffer (produces the original positions of sorted elements). Type is always `uint32_t`
- `repeatCount`: number of 32-element groups to sort (max `REPEAT_MAX = 255`)

Supported value types: `float`, `half`.

### How It Works

Each 32-element group is sorted independently via a bitonic sort network in hardware.
The output interleaves values and indices: for each group of 32 elements, the destination
contains both the sorted values and their original indices (8 bytes per structure).

### Tail Handling (columns not a multiple of 32)

When the input width is not a multiple of 32, the last group must be padded. The PTO
implementation (`TSort32.hpp`) handles this by:

1. Copying the tail to a temporary buffer
2. Padding with NaN (`-(0.0/0.0)`) using `vdup` with `MODE_MERGING` (NaN sorts to the end)
3. Running `vbitsort` on the padded temp buffer

```cpp
// Pad last block with NaN so vbitsort pushes them to end
T minVal = -(0.0 / 0.0);
vlds(vreg_padded, tmpPtr_lastRepeat, 0, NORM);
vdup(vreg_padded, minVal, preg_tail, MODE_MERGING);  // fill tail with NaN
vsts((vector_f16 &)vreg_padded, (__ubuf__ half *&)tmpDstPtr, 0, NORM_B16, st_preg);
vbitsort(dstPtr, tmpPtr, idxPtr, 1);
```

### Large Data Handling

When `repeatCount > REPEAT_MAX` (255), the implementation chunks the work:

```cpp
uint32_t loopNum = PTO_DIV_ROUNDUP(repeatNumPerRow, REPEAT_MAX);
for (uint32_t j = 0; j < loopNum; j++) {
    uint32_t repeatNum = (j == loopNum - 1) ? tailRepeatNum : REPEAT_MAX;
    vbitsort(dstPtr + j * REPEAT_MAX * BLOCK_SIZE * typeCoef,
             srcPtr + j * REPEAT_MAX * BLOCK_SIZE,
             idxPtr + j * REPEAT_MAX * BLOCK_SIZE, repeatNum);
}
```

→ Real usage: `TSort32.hpp` — `TSORT32_IMPL` wrapping `vbitsort` with row-wise iteration
  and tail padding.

---

## 2. VMS4 — 4-Way Merge Sort (vmrgsort4)

Merges up to 4 pre-sorted lists into a single sorted output. Lists must be pre-sorted
(typically by `vbitsort`). Operates on 8-byte structures (value + index pair).

### Signature

```cpp
void vmrgsort4(__ubuf__ T *dst, __ubuf__ T *srcArray[], uint64_t count, uint64_t config);
```

- `dst`: output buffer for merged result
- `srcArray`: array of 2–4 source buffer pointers (pre-sorted lists)
- `count`: packed 64-bit field encoding per-list element counts:
  - `count[15:0]`: list 0 element count
  - `count[31:16]`: list 1 element count
  - `count[47:32]`: list 2 element count
  - `count[63:48]`: list 3 element count
- `config`: packed 64-bit config:
  - `config[7:0]`: repeat count
  - `config[11:8]`: 4-bit mask (which lists are active: `0b0011` for 2-list, `0b0111` for 3, `0b1111` for 4)
  - `config[12]`: enable exhausted-list suspension (1 = stop when any list is exhausted)

### Exhausted-List Status (get_vms4_sr)

After `vmrgsort4` with exhausted suspension enabled, read the VMS4 status register:

```cpp
PtoSetWaitFlag<PIPE_V, PIPE_S>();  // sync V→S pipeline
int64_t result = get_vms4_sr();
uint16_t list0_done = (uint64_t)result & 0xFFFF;
uint16_t list1_done = ((uint64_t)result >> 16) & 0xFFFF;
uint16_t list2_done = ((uint64_t)result >> 32) & 0xFFFF;
uint16_t list3_done = ((uint64_t)result >> 48) & 0xFFFF;
```

### Usage Patterns

**Two-list merge** (e.g., merge two sorted halves):
```cpp
__ubuf__ T *addrArray[2] = {src0Ptr, src1Ptr};
uint64_t count = (uint64_t)src0Col | ((uint64_t)src1Col << 16);
uint64_t config = 1 | (0b0011ULL << 8);  // repeat=1, lists 0+1 active
vmrgsort4(tmpPtr, addrArray, count, config);
```

**Four-block merge** (contiguous blocks from one source):
```cpp
uint64_t count = (uint64_t)numStructures |
                 ((uint64_t)numStructures << 16) |
                 ((uint64_t)numStructures << 32) |
                 ((uint64_t)numStructures << 48);
uint64_t config = (uint64_t)repeatTimes | (0b1111ULL << 8);
vmrgsort4(dstPtr, addrArray, count, config);
```

→ Real usage: `TMrgSort.hpp` — `TMRGSORT_IMPL` with 2/3/4-list overloads, exhausted-list
  suspension mode, and UB→UB copy of merged results.

---

## 3. Sort Pipeline: vbitsort → vmrgsort4

The two instructions are designed to work together:

```
Step 1: vbitsort — sort each 32-element group independently
  Input:  [unsorted groups of 32]
  Output: [sorted groups of 32 + indices]

Step 2: vmrgsort4 — merge 4 sorted groups into one longer sorted sequence
  Input:  4 sorted lists (each pre-sorted by vbitsort)
  Output: 1 merged sorted list

Step 3: Repeat vmrgsort4 on progressively larger sorted runs
  until the entire array is sorted
```

### Data Format

Both instructions operate on 8-byte structures (`STRUCT_SIZE = 8`):
- For `float`: 4 bytes value + 4 bytes index → 8 bytes per element
- For `half`: 2 bytes value + 2 bytes padding + 4 bytes index → 8 bytes per element

This is why `vbitsort` dst stride has `typeCoef` (2 for float, 4 for half) — the output
is wider than the input because it includes indices alongside values.

---

## 4. Performance Characteristics

| Instruction | Throughput | Latency | Unit | Parallel with EXU? |
|-------------|:----------:|:-------:|:----:|:-------------------:|
| `vbitsort` | 16 cyc/repeat | 18 cyc | SFU | Yes |
| `vmrgsort4` | ~8 cyc | ~10 cyc | SFU | Yes |

SFU runs **in parallel** with EXU/LSU/GSU. If your kernel has other vector work to do
while sorting, interleave it:

```
Timeline:
  SFU: |--vbitsort-------|--vmrgsort4--|
  EXU: |--vadd--vmul--vcvt--|         |  ← free cycles while SFU works
  LSU: |--vlds---vsts-------|         |
```

Total time = `max(sfu_busy, simd_busy)`. The SFU is only a bottleneck when sort
dominates the workload.

---

## Related Documents

→ [instruction-families.md](instruction-families.md) — SFU section (§13) with throughput/latency
→ [../architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — SFU pipeline config
→ [../architecture/a5-core.md](../architecture/a5-core.md) — SFU in the AI Core block diagram
