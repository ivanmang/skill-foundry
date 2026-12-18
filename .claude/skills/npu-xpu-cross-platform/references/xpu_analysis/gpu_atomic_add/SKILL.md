---
name: gpu-atomic-add-analysis
description: >-
  NVIDIA GPU sensitivity analysis for TileLang group_count_kernel: global load
  coalescing (B/cycle, NCU sectors/request) vs shared-memory atomic spread
  (Phase2 grid=1x128). GB10 baseline for MoE expert distribution, 128B
  coalescing windows, elem/cycle throughput, and ISA rewrite comparison.
  Use when asked about group_count, gpu atomic, coalescing, odd/even expert
  patterns, or NV baseline on GB10.
---

# GPU Atomic Add / group_count Analysis

NV baseline on **NVIDIA GB10** (CC 12.1, 48 SMs) for TileLang `group_count_kernel`.
Intended as baseline for Lead's ISA rewrite comparison.

Kernel under test (external): `tile_kernels/moe/group_count_kernel.py` in [deepseek-ai/TileKernels](https://github.com/deepseek-ai/TileKernels) — not PyTorch `scatter_add`.

## When to apply

Use this skill when:

- Comparing NV `group_count` throughput (`elem/cycle`) across ISAs or implementations
- Answering whether **expert index distribution** (all_same / odd_even / random) affects performance
- Quantifying **global load coalescing** (128B windows, stride layouts, NCU sectors/request)
- Isolating **shared-memory atomic** spread sensitivity (Phase 2, `grid=1×128`)
- Reproducing GB10 numbers or extending the microbenchmark methodology

## Prerequisites

| Requirement | Notes |
|-------------|-------|
| NVIDIA GPU + CUDA | GB10 numbers are reference; other GPUs need re-run |
| TileKernels clone | `export TILEKERNELS_ROOT=~/TileKernels` (or sibling `../TileKernels`) |
| Python venv | `source $TILEKERNELS_ROOT/.venv/bin/activate` |
| Phase 1 / NCU harness | `import tile_kernels` from TileKernels |
| Phase 2 only | CUDA + PyTorch; **no** TileKernels |

## Two mechanisms (do not conflate)

| Mechanism | Driven by | Measured with |
|-----------|-----------|---------------|
| **Global load coalescing** | `topk`, row layout (stride) | B/cycle; NCU sectors/request |
| **Shared atomic combining** | expert index distribution | end-to-end elem/cycle; Phase 2 atomics/cycle |

Changing expert **values** does not change **load addresses** — only atomic targets.

## GB10 baseline (primary shape)

| Parameter | Value |
|-----------|-------|
| GPU | NVIDIA GB10, CC 12.1, 48 SMs |
| Grid | **96 blocks × 128 threads** (2 blocks/SM) |
| Shape | `num_tokens=262144`, `num_topk=8`, `num_groups=256` |

### Phase 1 — end-to-end (elem/cycle, topk=8)

| Pattern | elem/cycle |
|---------|------------|
| all_same | 30.1 |
| odd/even (`row i → i%2`) | 30.2 |
| random | 30.1 |

### Phase 1 — isolated global load (B/cycle)

| Pattern | ~B/cycle | vs contiguous | NCU sectors/request |
|---------|----------|---------------|---------------------|
| contiguous | 92.1 | 1.00× | 8 |
| odd/even 2×128B | 20.8 | 4.4× | 18 |
| stride64B (topk=8) | 11.6 | 7.9× | 32 |

End-to-end NCU (random / all_same / odd_even): all **sectors/request = 32**, ~142 µs.

### Phase 2 — single block (`grid=1`, `block=128`, 5M inner atomics)

| Pattern | atomics/cycle |
|---------|---------------|
| all_same → smem[0] | 16.1 |
| odd/even → smem[lane%2] | 16.1 |
| per_lane → smem[lane] | 16.1 |

## Headline answers (H1 / H2)

- **H1 (all same / 128B):** End-to-end all_same ≡ random (~30 elem/cycle). Best isolated load ~92 B/cycle; topk=8 layout ~7.9× worse (NCU 32 sectors/request).
- **H2 (odd/even / 2× vs scatter):** Isolated odd/even load ~4.4× contiguous (NCU 18), not 2× or 32×. End-to-end and Phase 2 show **no** spread sensitivity.

## Reproduce

```bash
export TILEKERNELS_ROOT=~/TileKernels
source $TILEKERNELS_ROOT/.venv/bin/activate
cd ~/npu_skills
SKILL=xpu_analysis/gpu_atomic_add

# Phase 1 (needs tile_kernels)
python $SKILL/phase1/microbench.py
python $SKILL/phase1/microbench.py --ncu   # optional, needs ncu
env GROUP_COUNT_PATTERN=all_same python $SKILL/phase1/profile_patterns.py

# Phase 2 (CUDA + torch only)
python $SKILL/phase2/single_block_atomic.py
python $SKILL/phase2/single_block_atomic.py --iters 5000000
```

Run Phase 1 scripts with `phase1/` as cwd or ensure `phase1/` is on `PYTHONPATH` (scripts use sibling `_tilekernels.py`).

## Metric glossary

| Metric | Formula / meaning | Used in |
|--------|-------------------|---------|
| **elem/cycle** | `(num_tokens × num_topk) / (kernel_time × GPU_clock)` | Full kernel throughput |
| **B/cycle** | bytes moved / (time × clock) in isolated load microbench | Coalescing analysis |
| **sectors/request** | NCU L1TEX average sectors per global load | 8 / 18 / 32 = coalescing degree |
| **atomics/cycle** | inner atomics / (time × clock) | Phase 2 only; **not** comparable to elem/cycle |

See [reference.md](reference.md) for kernel excerpt and limitations.

## Bundled artifacts

| File | Content |
|------|---------|
| [phase1/results/gb10_microbench.txt](phase1/results/gb10_microbench.txt) | Full Phase 1 stdout |
| [phase1/results/ncu_pattern_comparison.txt](phase1/results/ncu_pattern_comparison.txt) | NCU end-to-end patterns |
| [phase1/results/launch_config.txt](phase1/results/launch_config.txt) | Grid / shape / clock |
| [phase2/results/gb10_single_block.txt](phase2/results/gb10_single_block.txt) | Phase 2 stdout |

## Limitations

- Numbers are **GB10-only**; other GPUs require re-run
- NCU shows ~0.17 waves/SM — kernel is latency-bound, not compute-saturated
- topk=8 end-to-end flat across patterns; does not imply all shapes/topk are insensitive
- This repo does **not** include TileKernels source — only scripts + captured results
