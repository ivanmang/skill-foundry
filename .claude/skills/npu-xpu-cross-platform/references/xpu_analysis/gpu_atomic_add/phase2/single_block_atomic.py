"""Single-block shared-memory atomic microbenchmark (Phase 2).

Launch: grid=1, block=128 — isolates shared atomic overhead without multi-block
scheduling or global loads. Matches group_count block size (128 threads).

Run (CUDA + torch only; no TileKernels required):
  python xpu_analysis/gpu_atomic_add/phase2/single_block_atomic.py
  python xpu_analysis/gpu_atomic_add/phase2/single_block_atomic.py --iters 5000000
"""

from __future__ import annotations

import argparse
import statistics

import torch
from torch.utils.cpp_extension import load_inline

# align(256, 128) = 256 slots, same as group_count_kernel shared buffer
SMEM_SLOTS = 256

CUDA_SRC = r"""
#include <cuda.h>
#include <cstdint>
#include <torch/extension.h>

// mode 0: all threads -> smem[0]
// mode 1: odd/even lane -> smem[lane & 1]
// mode 2: per-lane within warp -> smem[lane]  (4 warps share 32 slots)
__global__ void single_block_shared_atomic(int* __restrict__ out_global,
                                           int iters,
                                           int mode,
                                           int smem_slots) {
  extern __shared__ int smem[];
  int tid = threadIdx.x;
  int lane = tid & 31;

  if (tid == 0) {
    for (int i = 0; i < smem_slots; ++i) smem[i] = 0;
  }
  __syncthreads();

  int idx = 0;
  if (mode == 1) idx = lane & 1;
  else if (mode == 2) idx = lane;

  for (int k = 0; k < iters; ++k) {
    atomicAdd(&smem[idx], 1);
  }
  __syncthreads();

  if (tid < smem_slots) {
    out_global[tid] = smem[tid];
  }
}

void launch_single_block_atomic(torch::Tensor out_global, int iters, int mode, int smem_slots) {
  int smem_bytes = smem_slots * sizeof(int);
  single_block_shared_atomic<<<1, 128, smem_bytes>>>(
      out_global.data_ptr<int>(), iters, mode, smem_slots);
}
"""

CUDA_CPP = r"""
void launch_single_block_atomic(torch::Tensor out_global, int iters, int mode, int smem_slots);
"""

_mod = None


def cuda_mod():
    global _mod
    if _mod is None:
        _mod = load_inline(
            name='group_count_single_block_atomic_v1',
            cpp_sources=CUDA_CPP,
            cuda_sources=CUDA_SRC,
            functions=['launch_single_block_atomic'],
            extra_cuda_cflags=['-O3'],
            verbose=False,
        )
    return _mod


def time_cuda(fn, n_warm: int = 5, n_iter: int = 20) -> tuple[float, float]:
    for _ in range(n_warm):
        fn()
    torch.cuda.synchronize()
    samples = []
    for _ in range(5):
        start, end = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
        start.record()
        for _ in range(n_iter):
            fn()
        end.record()
        torch.cuda.synchronize()
        samples.append(start.elapsed_time(end) / n_iter * 1000)
    return statistics.mean(samples), statistics.stdev(samples)


def main() -> None:
    parser = argparse.ArgumentParser(description='Phase 2: 1x128 shared atomic microbench')
    parser.add_argument('--iters', type=int, default=5_000_000, help='inner loop atomics per thread')
    parser.add_argument('--warmup', type=int, default=5)
    parser.add_argument('--bench-iters', type=int, default=20, help='timed outer repetitions')
    args = parser.parse_args()

    mod = cuda_mod()
    out = torch.zeros(SMEM_SLOTS, dtype=torch.int32, device='cuda')
    clock_hz = torch.cuda.get_device_properties(0).clock_rate * 1e3
    clock_ghz = torch.cuda.get_device_properties(0).clock_rate / 1e6
    atomics_per_launch = 128 * args.iters

    print(f'GPU: {torch.cuda.get_device_properties(0).name}  clock~{clock_ghz:.2f} GHz')
    print(f'Launch: grid=1, block=128, smem_slots={SMEM_SLOTS}, inner_iters={args.iters}\n')

    names = {
        0: 'all_same/smem[0]',
        1: 'odd_even/smem[lane%2]',
        2: 'per_lane/smem[lane]',
    }

    print(f"{'pattern':<28} {'us':>12} {'±std':>8} {'atomics/cyc':>14} {'vs all_same':>12}")
    base_us = None
    for mode in (0, 1, 2):
        def run(m=mode):
            out.zero_()
            mod.launch_single_block_atomic(out, args.iters, m, SMEM_SLOTS)

        us, std = time_cuda(run, n_warm=args.warmup, n_iter=args.bench_iters)
        apc = atomics_per_launch / (us * 1e-6 * clock_hz)
        if base_us is None:
            base_us = us
        ratio = us / base_us
        print(f'{names[mode]:<28} {us:12.2f} {std:8.3f} {apc:14.1f} {ratio:12.2f}x')


if __name__ == '__main__':
    main()
