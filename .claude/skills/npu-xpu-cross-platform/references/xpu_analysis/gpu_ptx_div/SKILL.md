---
name: gpu-ptx-div-analysis
description: >
  NVIDIA CUDA FP32 division lowering analysis: how operator division, `__fdividef`
  (fast math), and `__fdiv_rn` (IEEE round-to-nearest) lower to PTX and SASS
  (MUFU.RCP+FMUL vs reciprocal-seed + FFMA/FMUL refinement). USE FOR: checking FP32
  division precision (ulp class), expected SASS instruction patterns, and comparing
  fast-math vs IEEE division on a target GPU arch (`--arch sm_90`).
applyTo:
  - "**/gpu_ptx_div/**"
---

# GPU PTX Division Skill

Use this project when checking how CUDA FP32 division lowers to PTX and NVIDIA SASS.

## Main commands

```bash
cd ~/npu_skills
python xpu_analysis/gpu_ptx_div/inspect_div.py --arch sm_90
python xpu_analysis/gpu_ptx_div/inspect_div.py --arch sm_90 --run-ulp
```

Change `--arch` to the target GPU architecture.

## What to look for

- Fast math or `__fdividef`: `MUFU.RCP` plus `FMUL` in SASS.
- IEEE mode or `__fdiv_rn`: `div.rn.f32` in PTX and a longer SASS sequence with reciprocal seed, `FFMA`/`FMUL` refinement, and possible fixups.
- Approximate reciprocal-multiply is usually in the 2-4 ulp class for ordinary normalized FP32 division.
- IEEE round-to-nearest division targets the correctly rounded FP32 result, within 0.5 ulp of the exact quotient.

## Files

- `README.md`: precision explanation and expected SASS patterns.
- `div_modes.cu`: kernels for operator division, `__fdividef`, `__fdiv_rn`, explicit approximate reciprocal, and a software refinement sketch.
- `inspect_div.py`: compiles PTX/cubin, disassembles SASS, summarizes instruction patterns, and optionally runs ULP checks.