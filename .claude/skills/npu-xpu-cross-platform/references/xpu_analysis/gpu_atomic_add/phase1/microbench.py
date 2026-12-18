"""Microbenchmarks for group_count coalescing / atomic sensitivity.

Patterns requested by lead:
  - all-same group/expert (warp atomic combining, ~128B / 32 threads per cycle?)
  - odd/even interleaved (partial coalescing vs full uncoalescing?)

Run:
  export TILEKERNELS_ROOT=~/TileKernels && source $TILEKERNELS_ROOT/.venv/bin/activate
  python xpu_analysis/gpu_atomic_add/phase1/microbench.py
  python xpu_analysis/gpu_atomic_add/phase1/microbench.py --ncu
"""

from __future__ import annotations

import argparse
import statistics
import subprocess
import sys
from dataclasses import dataclass

import torch
from torch.utils.cpp_extension import load_inline

from _tilekernels import ensure_tilekernels_on_path, phase1_dir

TILEKERNELS_ROOT = ensure_tilekernels_on_path()

from tile_kernels.config import get_num_sms
from tile_kernels.moe.group_count_kernel import get_group_count_kernel

# ---------------------------------------------------------------------------
# CUDA microkernels: isolate shared-memory atomics and global loads
# ---------------------------------------------------------------------------

CUDA_SRC = r"""
#include <cuda.h>
#include <cstdint>
#include <torch/extension.h>

// mode 0: all lanes -> same shared address
// mode 1: odd/even lanes -> 2 shared addresses (lane % 2)
// mode 2: each lane -> unique shared address (lane id)
__global__ void shared_atomic_microbench(int* __restrict__ out_global,
                                         int num_warps,
                                         int iters,
                                         int mode) {
  extern __shared__ int smem[];
  int lane = threadIdx.x & 31;
  int warp_id = (blockIdx.x * blockDim.x + threadIdx.x) >> 5;
  if (warp_id >= num_warps) return;

  int slots = (mode == 2 ? 32 : (mode == 1 ? 2 : 1));
  int* warp_smem = smem + warp_id * 32;

  int idx = 0;
  if (mode == 1) idx = lane & 1;
  else if (mode == 2) idx = lane;

  if (lane == 0) {
    for (int s = 0; s < slots; ++s) warp_smem[s] = 0;
  }
  __syncwarp();

  for (int k = 0; k < iters; ++k) {
    atomicAdd(&warp_smem[idx], 1);
  }
  __syncwarp();

  if (lane == 0) {
    for (int s = 0; s < slots; ++s) {
      out_global[warp_id * 33 + s] = warp_smem[s];
    }
  }
}

// mode 0: contiguous int64 (coalesced)
// mode 1: stride 8B between lanes (like topk=1 row layout)
// mode 2: stride 64B between lanes (like topk=8 row layout)
// mode 3: odd/even lanes use two 128B regions (byte offset 0 and 128)
__global__ void global_load_microbench(const int64_t* __restrict__ data,
                                       int64_t* __restrict__ out,
                                       int num_warps,
                                       int iters,
                                       int mode) {
  int lane = threadIdx.x & 31;
  int warp_id = (blockIdx.x * blockDim.x + threadIdx.x) >> 5;
  if (warp_id >= num_warps) return;

  constexpr int kRowsPerIter = 32;
  constexpr int kTopk8Pitch = kRowsPerIter * 8;  // int64 stride between k iterations (topk=8)
  int64_t acc = 0;
  const int64_t* base = data + (int64_t)warp_id * (int64_t)iters * kTopk8Pitch;
  for (int k = 0; k < iters; ++k) {
    int64_t v = 0;
    if (mode == 0) {
      v = base[k * kRowsPerIter + lane];
    } else if (mode == 1) {
      v = base[k * kRowsPerIter + lane];
    } else if (mode == 2) {
      v = base[k * kTopk8Pitch + lane * 8];
    } else {
      int pair = lane >> 1;
      int bank = lane & 1;
      v = base[k * kTopk8Pitch + pair * 8 + bank * 16];
    }
    acc += v;
  }
  out[warp_id] = acc;
}

void launch_shared_atomic(torch::Tensor out_global, int num_warps, int iters, int mode) {
  int threads = 32 * num_warps;
  int smem_bytes = num_warps * 32 * sizeof(int);
  shared_atomic_microbench<<<(threads + 255) / 256, 256, smem_bytes>>>(
      out_global.data_ptr<int>(), num_warps, iters, mode);
}

void launch_global_load(torch::Tensor data, torch::Tensor out, int num_warps, int iters, int mode) {
  int threads = 32 * num_warps;
  global_load_microbench<<<(threads + 255) / 256, 256>>>(
      data.data_ptr<int64_t>(), out.data_ptr<int64_t>(), num_warps, iters, mode);
}
"""

CUDA_CPP = r"""
void launch_shared_atomic(torch::Tensor out_global, int num_warps, int iters, int mode);
void launch_global_load(torch::Tensor data, torch::Tensor out, int num_warps, int iters, int mode);
"""

_cuda_mod = None


def cuda_mod():
    global _cuda_mod
    if _cuda_mod is None:
        _cuda_mod = load_inline(
            name='group_count_microbench_v4',
            cpp_sources=CUDA_CPP,
            cuda_sources=CUDA_SRC,
            functions=['launch_shared_atomic', 'launch_global_load'],
            extra_cuda_cflags=['-O3'],
            verbose=False,
        )
    return _cuda_mod


# ---------------------------------------------------------------------------
# group_count input generators
# ---------------------------------------------------------------------------

def make_group_idx(num_tokens: int, num_topk: int, num_experts: int, pattern: str) -> torch.Tensor:
    n, k, e = num_tokens, num_topk, num_experts
    if pattern == 'random':
        return torch.randint(0, e, (n, k), dtype=torch.int64, device='cuda')
    if pattern == 'all_same':
        return torch.full((n, k), 0, dtype=torch.int64, device='cuda')
    if pattern == 'odd_even_row':
        rows = torch.arange(n, device='cuda', dtype=torch.int64)
        experts = (rows & 1).unsqueeze(1).expand(n, k)
        return experts.contiguous()
    if pattern == 'warp_odd_even':
        rows = torch.arange(n, device='cuda', dtype=torch.int64)
        experts = ((rows // 32) & 1).unsqueeze(1).expand(n, k)
        return experts.contiguous()
    if pattern == 'unique_lane_like':
        rows = torch.arange(n, device='cuda', dtype=torch.int64)
        experts = (rows % e).unsqueeze(1).expand(n, k)
        return experts.contiguous()
    raise ValueError(pattern)


# ---------------------------------------------------------------------------
# timing helpers
# ---------------------------------------------------------------------------

@dataclass
class Result:
    name: str
    us: float
    us_std: float
    bytes_per_cycle: float | None = None
    sectors_per_request: str = ''


def time_cuda(fn, n_warm: int = 10, n_iter: int = 200) -> tuple[float, float]:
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


def bench_group_count(
    pattern: str,
    num_tokens: int,
    num_topk: int,
    num_experts: int,
    *,
    n_warm: int,
    n_iter: int,
) -> Result:
    kernel = get_group_count_kernel(num_topk, num_experts, get_num_sms())
    group_idx = make_group_idx(num_tokens, num_topk, num_experts, pattern)
    out = torch.zeros(num_experts, dtype=torch.int32, device='cuda')
    clock = torch.cuda.get_device_properties(0).clock_rate * 1e3
    ne = num_tokens * num_topk

    def run():
        out.zero_()
        kernel(group_idx, out)

    us, std = time_cuda(run, n_warm=n_warm, n_iter=n_iter)
    bpc = ne * 8 / (us * 1e-6 * clock)
    return Result(name=f'group_count/{pattern}', us=us, us_std=std, bytes_per_cycle=bpc)


def bench_shared_atomic(
    mode: int,
    *,
    iters: int,
    num_warps: int,
    n_warm: int,
    n_iter: int,
) -> Result:
    mod = cuda_mod()
    out = torch.zeros(num_warps * 33, dtype=torch.int32, device='cuda')
    clock = torch.cuda.get_device_properties(0).clock_rate * 1e3
    atomics = num_warps * 32 * iters

    def run():
        out.zero_()
        mod.launch_shared_atomic(out, num_warps, iters, mode)

    us, std = time_cuda(run, n_warm=n_warm, n_iter=n_iter)
    bytes_ideal = atomics * 4
    bpc = bytes_ideal / (us * 1e-6 * clock)
    names = {0: 'atomic/all_same_addr', 1: 'atomic/odd_even_2addr', 2: 'atomic/unique_lane_32addr'}
    return Result(name=names[mode], us=us, us_std=std, bytes_per_cycle=bpc)


def bench_global_load(
    mode: int,
    *,
    iters: int,
    num_warps: int,
    n_warm: int,
    n_iter: int,
) -> Result:
    mod = cuda_mod()
    rows_per_k = 32
    pitch = rows_per_k * 8
    buf_elems = num_warps * iters * pitch
    data = torch.randint(0, 100, (buf_elems,), dtype=torch.int64, device='cuda')
    out = torch.zeros(num_warps, dtype=torch.int64, device='cuda')
    clock = torch.cuda.get_device_properties(0).clock_rate * 1e3
    loads = num_warps * 32 * iters

    def run():
        mod.launch_global_load(data, out, num_warps, iters, mode)

    us, std = time_cuda(run, n_warm=n_warm, n_iter=n_iter)
    bpc = loads * 8 / (us * 1e-6 * clock)
    names = {
        0: 'load/contiguous',
        1: 'load/stride8B_lane',
        2: 'load/stride64B_lane',
        3: 'load/odd_even_128B_banks',
    }
    return Result(name=names[mode], us=us, us_std=std, bytes_per_cycle=bpc)


def run_ncu_load(mode: int, num_warps: int = 256, iters: int = 1000) -> str:
    pitch = 32 * 8
    buf_elems = num_warps * iters * pitch
    p1 = phase1_dir()
    cmd = [
        'ncu',
        '--target-processes',
        'all',
        '--kernel-name',
        'regex:global_load_microbench',
        '--launch-count',
        '1',
        '--metrics',
        'gpu__time_duration.sum,l1tex__t_requests_pipe_lsu_mem_global_op_ld.sum,'
        'l1tex__t_sectors_pipe_lsu_mem_global_op_ld.sum,'
        'l1tex__average_t_sectors_per_request_pipe_lsu_mem_global_op_ld',
        sys.executable,
        '-c',
        f"""
import sys
sys.path.insert(0, {str(p1)!r})
import torch
from microbench import cuda_mod
mod = cuda_mod()
data = torch.randint(0, 100, ({buf_elems},), dtype=torch.int64, device='cuda')
out = torch.zeros({num_warps}, dtype=torch.int64, device='cuda')
for _ in range(5):
    mod.launch_global_load(data, out, {num_warps}, {iters}, {mode})
torch.cuda.synchronize()
mod.launch_global_load(data, out, {num_warps}, {iters}, {mode})
torch.cuda.synchronize()
""",
    ]
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(TILEKERNELS_ROOT),
            timeout=180,
        )
        return p.stdout[-2000:] if p.stdout else p.stderr[-1200:]
    except Exception as e:
        return str(e)


def main():
    parser = argparse.ArgumentParser(description='group_count coalescing / atomic sensitivity microbench')
    parser.add_argument('--ncu', action='store_true', help='run ncu on global load modes 0/2/3')
    parser.add_argument('--warmup', type=int, default=10, help='warmup iterations per timing sample')
    parser.add_argument('--iters', type=int, default=200, help='timed iterations per timing sample')
    parser.add_argument('--micro-iters', type=int, default=1000, help='inner loop iters for A/B microkernels')
    parser.add_argument('--num-tokens', type=int, default=262144, help='num_tokens for section C')
    parser.add_argument('--num-experts', type=int, default=256, help='num_experts for section C')
    parser.add_argument('--num-warps', type=int, default=256, help='num warps for A/B microkernels')
    args = parser.parse_args()

    num_tokens, num_experts = args.num_tokens, args.num_experts
    clock_ghz = torch.cuda.get_device_properties(0).clock_rate / 1e6

    print(f'GPU: {torch.cuda.get_device_name()}  clock~{clock_ghz:.2f} GHz')
    print(f'Roofline reference: L2 global load coalescing up to ~128 B/cycle per warp;')
    print(f'  shared-memory warp-same-address atomic combining ~= 1 warp issue, not 32 serial ops.\n')

    bench_kw = dict(n_warm=args.warmup, n_iter=args.iters)
    micro_kw = dict(iters=args.micro_iters, num_warps=args.num_warps, **bench_kw)

    print('=== A) Isolated shared-memory atomic patterns ===')
    print(f"{'pattern':<32} {'us':>10} {'±std':>8} {'~B/cycle':>10} {'vs all_same':>12}")
    base_us = None
    for mode in (0, 1, 2):
        r = bench_shared_atomic(mode, **micro_kw)
        if base_us is None:
            base_us = r.us
        ratio = r.us / base_us
        print(f"{r.name:<32} {r.us:10.2f} {r.us_std:8.3f} {r.bytes_per_cycle:10.1f} {ratio:12.2f}x")

    print('\n=== B) Isolated global load patterns (coalescing) ===')
    print(f"{'pattern':<32} {'us':>10} {'±std':>8} {'~B/cycle':>10} {'vs contiguous':>14}")
    base_us = None
    for mode in (0, 1, 2, 3):
        r = bench_global_load(mode, **micro_kw)
        if base_us is None:
            base_us = r.us
        ratio = r.us / base_us
        print(f"{r.name:<32} {r.us:10.2f} {r.us_std:8.3f} {r.bytes_per_cycle:10.1f} {ratio:14.2f}x")

    if args.ncu:
        print('\n=== ncu sectors/request (global load microbench) ===')
        for mode, label in [(0, 'contiguous'), (2, 'stride64B'), (3, 'odd_even_banks')]:
            print(f'--- {label} (mode {mode}) ---')
            print(run_ncu_load(mode, num_warps=args.num_warps, iters=args.micro_iters))

    print('\n=== C) group_count end-to-end (same num_tokens, different expert index pattern) ===')
    print('Note: expert values do NOT change load addresses; only atomic target distribution changes.')
    print(f"{'pattern':<32} {'topk':>4} {'us':>10} {'elem/cyc':>10}")
    clock = torch.cuda.get_device_properties(0).clock_rate * 1e3
    base_us = None
    for pattern in ('random', 'all_same', 'odd_even_row', 'warp_odd_even', 'unique_lane_like'):
        for topk in (8, 1):
            r = bench_group_count(
                pattern,
                num_tokens,
                topk,
                num_experts,
                n_warm=args.warmup,
                n_iter=args.iters,
            )
            ne = num_tokens * topk
            epc = ne / (r.us * 1e-6 * clock)
            if pattern == 'random' and topk == 8:
                base_us = r.us
            rel = r.us / base_us if base_us else 1.0
            print(f"{r.name+'@topk'+str(topk):<32} {topk:4d} {r.us:10.2f} {epc:10.1f}  ({rel:.2f}x)")

    print('\n=== How to read for lead ===')
    print('1) all_same_addr atomics: if ~1x vs odd_even ~similar and unique much slower -> combining helps same addr only')
    print('2) load stride64B vs contiguous: ratio shows coalescing penalty; odd_even banks tests 2-window hypothesis')
    print('3) group_count patterns: if all_same ~ random -> expert distribution does not dominate (loads dominate)')


if __name__ == '__main__':
    main()
