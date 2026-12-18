# GPU Atomic Add — group_count sensitivity (GB10)

Human-readable summary. Agent entry: [SKILL.md](SKILL.md). Deep reference: [reference.md](reference.md).

NV baseline on **NVIDIA GB10** (CC 12.1) for TileLang `group_count_kernel` in [deepseek-ai/TileKernels](https://github.com/deepseek-ai/TileKernels) (`tile_kernels/moe/group_count_kernel.py`). Not PyTorch `scatter_add`.

## Quick results

| Phase | Launch | Key finding |
|-------|--------|-------------|
| **1** | 96×128 full grid | End-to-end ~30 elem/cycle; no pattern sensitivity at topk=8 |
| **1 B** | isolated loads | topk=8 stride 7.9× worse than contiguous; odd/even 4.4× |
| **2** | grid=1×128 | Shared atomic spread not sensitive (16.1 atomics/cycle all patterns) |

**H1:** all_same ≡ random end-to-end; load layout is the bottleneck (NCU 32 sectors/request at topk=8).

**H2:** odd/even load penalty is 4.4×, not 2× or 32×; atomics show no spread sensitivity.

## Reproduce

```bash
export TILEKERNELS_ROOT=~/TileKernels
source $TILEKERNELS_ROOT/.venv/bin/activate
cd ~/npu_skills
SKILL=xpu_analysis/gpu_atomic_add

python $SKILL/phase1/microbench.py
python $SKILL/phase1/microbench.py --ncu
env GROUP_COUNT_PATTERN=all_same python $SKILL/phase1/profile_patterns.py
python $SKILL/phase2/single_block_atomic.py
```

Phase 1 requires TileKernels + `tile_kernels`. Phase 2 needs only CUDA and PyTorch.

## Directory layout

```
xpu_analysis/gpu_atomic_add/
├── SKILL.md
├── README.md
├── reference.md
├── phase1/
│   ├── _tilekernels.py
│   ├── microbench.py
│   ├── profile_patterns.py
│   └── results/
│       ├── gb10_microbench.txt
│       ├── ncu_pattern_comparison.txt
│       └── launch_config.txt
└── phase2/
    ├── single_block_atomic.py
    └── results/
        └── gb10_single_block.txt
```

Captured GB10 stdout is under `phase1/results/` and `phase2/results/`.

## Phase 1 detail

**Setup:** `num_tokens=262144`, `num_topk=8`, `num_groups=256`, 96 blocks × 128 threads.

| Pattern (topk=8) | elem/cycle |
|------------------|------------|
| all_same | 30.1 |
| odd/even | 30.2 |
| random | 30.1 |

| Load pattern | ~B/cycle | vs contiguous | sectors/request |
|--------------|----------|---------------|-----------------|
| contiguous | 92.1 | 1.00× | 8 |
| odd/even 2×128B | 20.8 | 4.4× | 18 |
| stride64B | 11.6 | 7.9× | 32 |

## Phase 2 detail

Single block `grid=1`, `block=128`, `smem_slots=256`, 5M inner atomics/thread. See [phase2/results/gb10_single_block.txt](phase2/results/gb10_single_block.txt).
