# Reference — GPU atomic / group_count analysis

## Kernel excerpt (TileKernels, external)

Relevant shared-memory atomic (expert distribution affects **target address only**):

```python
# tile_kernels/moe/group_count_kernel.py (TileLang)
for i in T.serial(global_thread_idx, num_tokens, num_blocks * num_threads):
    for j in T.unroll(num_topk):
        expert_idx = T.int32(group_idx[i, j])
        if expert_idx >= 0:
            T.atomic_add(out_shared[expert_idx], 1)
```

Launch: `num_blocks = num_sms * 2`, `num_threads = 128` → GB10: **96×128**.

Global loads of `group_idx[i, j]` dominate at topk=8: adjacent warp lanes stride **64B** (topk×8B per int64 row step).

## Phase 1 script sections

| Section | Isolates | Patterns |
|---------|----------|----------|
| **A** | Shared-memory atomic only | all_same, odd_even_2addr, unique_lane_32addr |
| **B** | Global load coalescing only | contiguous, stride8B, stride64B, odd_even_128B |
| **C** | End-to-end `group_count_kernel` | random, all_same, odd_even_row, … × topk 8/1 |

Section A on GB10 is noisy in multi-block microbench; **prefer Section C + Phase 2** for atomic conclusions.

## Phase 2 rationale

Lead asked for **single grid dimension** isolation: `<<<1, 128>>>` removes multi-block scheduling and all global traffic. Inner loop 5M `atomicAdd` per thread measures shared atomic spread only.

## TILEKERNELS_ROOT resolution

1. Environment variable `TILEKERNELS_ROOT`
2. Default: `../TileKernels` sibling of `npu_skills` checkout
3. Raises with instructions if `tile_kernels/` not found

## Optional follow-ups (not in baseline)

- `num_tokens` sweep (262k / 380k / 1M) for elem/cycle cliff
- Re-run on non-GB10 NVIDIA GPUs for portability
