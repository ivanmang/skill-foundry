---
name: dsl-lowering-cv
disable-model-invocation: true
description: Use when lowering CV (Cube+Vector) DSL to AscendC via 5 passes — compile each pass and auto-fix errors with built-in correction examples and Catlass references.
subagent:
  enabled: true
  agent_type: general
  mode: per-pass
  reason: "每个 pass 使用独立 agent 避免上下文膨胀，支持按复杂度分配模型。"
  pass_config:
    tiling_pass:        { model: sonnet, timeout: 300,  max_iterations: 8 }
    kernel_config_pass: { model: sonnet, timeout: 300,  max_iterations: 8 }
    cube_pass:          { model: opus,   timeout: 600,  max_iterations: 12 }
    vector_pass:        { model: opus,   timeout: 600,  max_iterations: 12 }
    entry_pass:         { model: sonnet, timeout: 180,  max_iterations: 5 }
category: ascendc-dev
relations:
  specializes: [dsl-lowering]
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
---


## What I do

Translate a CV (Cube+Vector) fused operator DSL into AscendC code through five passes: `tiling_pass`, `kernel_config_pass`, `cube_pass`, `vector_pass`, and `entry_pass`.
The input AscendC code may already include modifications from earlier passes. Apply **only** the transformation described in the current pass.

Read `output/{op_name}/env.json` before choosing Catlass SoC, L0/L1/UB budgets, and AIC/AIV dispatch assumptions; treat `null` fields as unknown.

## Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  Pass 1   tiling_pass                                               │
│           Host Tiling + Workspace + OpDef                           │
│           → compile → error? → error_correction / retry (≤3x)      │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 2   kernel_config_pass                                        │
│           Includes / Types / Constants / MmadDispatchPolicy         │
│           → compile → error? → error_correction / retry (≤3x)      │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 3   cube_pass  (KernelCube class — runs on AIC cores)         │
│           Init() + Process() with BlockMmad / Fixpipe               │
│           → compile → error? → error_correction / retry (≤3x)      │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 4   vector_pass  (KernelVector class — runs on AIV cores)     │
│           Init() + Process() with vector compute + CopyOut          │
│           → compile → error? → error_correction / retry (≤3x)      │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 5   entry_pass                                                │
│           Dispatch entry — ASCEND_IS_AIC ? KernelCube : KernelVector│
│           → compile → error? → error_correction / retry (≤3x)      │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Done     All 5 passes compiled; record patterns in run notes       │
└─────────────────────────────────────────────────────────────────────┘
```

## Per-pass procedure

1. **Pass 0 — data-flow analysis** (mandatory before lowering): sync API mapping, workspace allocation, UB buffer strategy, multi-cube strategy. Detail: `references/pass-details.md` §Pass 0.
2. **Pass 1 `tiling_pass`** — host tiling + workspace + OpDef (`tiling.h` + host .cpp). Detail: §Pass 1.
3. **Pass 2 `kernel_config_pass`** — includes / type aliases / constants / `MmadDispatchPolicy`. Detail: §Pass 2.
4. **Pass 3 `cube_pass`** — `KernelCube` class on AIC cores: BlockMmad / Fixpipe, Init() + Process(). Detail: §Pass 3 + CV-specific sections.
5. **Pass 4 `vector_pass`** — `KernelVector` class on AIV cores: vector compute + CopyOut + helper methods. Detail: §Pass 4.
6. **Pass 5 `entry_pass`** — dispatch entry: `ASCEND_IS_AIC ? KernelCube : KernelVector`, tiling load. Detail: §Pass 5.
7. After each pass: compile (`build.sh`) → on error, `references/error_correction/` + `references/common_pitfalls.md`, retry ≤ 3×.

CV-specific material (int8 quantized MatMul, Fixpipe cube-direct mode, Conv2d lowering) is in `references/pass-details.md` — load it when the DSL contains those patterns.

The per-pass sub-agent dispatch protocol (model allocation, scheduling, I/O contract) is at the top of `references/pass-details.md`; the frontmatter `pass_config` carries the machine-readable part.

## When NOT to use

- Not for non-CV operators (pure vector / pure cube) — use `skill:dsl-lowering` instead.
- Not for hand-tuning existing AscendC — this skill generates code from DSL, it does not optimize it.

Fallback: a pass that still fails after 3 retries escalates to the cake main agent (report pass, compile log, attempted fixes) — never silently continue to the next pass.

## Note

- Apply **only** the transformation described in each pass.
- Follow the logic strictly as defined in the AscendDSL code. Do **not** introduce extra logic.
- Maintain the original code formatting and structure.
- The AscendC code generated by each pass overwrites the existing files directly in the AscendC project.
- In case of compilation failure, attempt up to **three** rounds of automatic repair per pass.
- Refer to `references/error_correction/` and `references/common_pitfalls.md` for error recovery guidance.
- Provide clear status messages after each pass transformation and after each compilation attempt.
- **OPP 安装缓存注意**：修改 kernel 代码后必须重新安装 OPP 包（`bash install_opp.sh`）。若 OPP `.tar.gz` 包的文件名未变化，部分环境会跳过重装，导致 kernel 仍使用旧版本 `.o` 文件。验证方法：检查安装日志确认文件 hash 变化，或强制删除旧缓存后重安装。
