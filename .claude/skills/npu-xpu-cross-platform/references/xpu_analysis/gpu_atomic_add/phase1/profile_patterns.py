"""NCU profiling harness: group_count with different expert-index patterns.

Run:
  export TILEKERNELS_ROOT=~/TileKernels && source $TILEKERNELS_ROOT/.venv/bin/activate
  env GROUP_COUNT_PATTERN=random python xpu_analysis/gpu_atomic_add/phase1/profile_patterns.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import torch

os.environ.setdefault('TILELANG_PRINT_ON_COMPILATION', '0')

_PHASE1 = Path(__file__).resolve().parent
if str(_PHASE1) not in sys.path:
    sys.path.insert(0, str(_PHASE1))

from _tilekernels import ensure_tilekernels_on_path

ensure_tilekernels_on_path()

from microbench import make_group_idx
from tile_kernels.moe.group_count_kernel import group_count

NUM_TOKENS = int(os.environ.get('GROUP_COUNT_NUM_TOKENS', 262144))
NUM_TOPK = int(os.environ.get('GROUP_COUNT_TOPK', 8))
NUM_EXPERTS = int(os.environ.get('GROUP_COUNT_NUM_EXPERTS', 256))
PATTERN = os.environ.get('GROUP_COUNT_PATTERN', 'random')


def main() -> None:
    if PATTERN not in ('random', 'all_same', 'odd_even_row'):
        raise ValueError(f'unsupported pattern: {PATTERN!r}')

    group_idx = make_group_idx(NUM_TOKENS, NUM_TOPK, NUM_EXPERTS, PATTERN)

    print(
        'group_count pattern NCU harness:',
        f'pattern={PATTERN}',
        f'num_tokens={NUM_TOKENS}',
        f'num_topk={NUM_TOPK}',
        f'num_experts={NUM_EXPERTS}',
        flush=True,
    )

    out = group_count(group_idx, NUM_EXPERTS)
    torch.cuda.synchronize()
    print(f'warmup sum={out.sum().item()}', flush=True)

    for _ in range(3):
        out.zero_()
        group_count(group_idx, NUM_EXPERTS)
    torch.cuda.synchronize()
    print(f'done sum={out.sum().item()}', flush=True)


if __name__ == '__main__':
    main()
