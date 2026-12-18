---
name: dsl-lowering
disable-model-invocation: true
description: Use when translating operator DSL into AscendC code through multiple passes, or diagnosing DSL compilation errors.
subagent:
  enabled: true
  agent_type: general
  reason: "Multi-pass transformation with compilation requires autonomous error recovery; subagent keeps orchestrator context clean."
category: ascendc-dev
relations:
  depends_on: [dsl-baseline-generation-easyasc, easyasc-codegen, dsl-baseline-generation]
  composes_with: [dsl-lowering-cv]
entry: true
stages: dsl-baseline-generation-easyasc, dsl-lowering-cv, easyasc-codegen
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
---


## What I do

Translate the operator DSL into AscendC code through up to five passes: `tiling_pass`, `init_pass`, `process_pass`, `process_nonaligned_pass`, and (when multi-dtype support is required) `multi_dtype_pass`.
The input AscendC code may already include modifications from earlier passes. Apply **only** the transformation described in the task.


## Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│  Pass 1   tiling_pass                                               │
│           Host Tiling + Workspace + OpDef                           │
│           → compile → error? → error_correction                     │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 2   kernel_config_pass                                        │
│           Includes / Types / Constants                              │
│           → compile → error? → error_correction                     │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 3   kernel_pass (KernelOp class)                              │
│           Init() + Process() + member variables                     │
│           → compile → error? → error_correction                     │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 4   entry_pass (kernel_name function)                         │
│           Dispatch entry + SetBlockDim                              │
│           → compile → error? → error_correction                     │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Pass 5   multi_dtype_pass  (optional — when multi-dtype required)  │
│           DTYPE_X1 macro + if constexpr + Cast mode fixes           │
│           → compile → error? → error_correction                     │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────────────┐
│  Done     All passes compiled successfully                          │
└─────────────────────────────────────────────────────────────────────┘
```

Sub-Agent Strategy

This skill must use a subagent to handle the complex multi-pass transformation:
- The subagent autonomously executes all 4/5 passes sequentially
- Handles compilation errors with automatic retry (up to 3 attempts)
- Manages intermediate file state and error recovery
- Reports progress after each pass

1. Read the operator DSL file `output/{op_name}/{op_name}_dsl.py` and the directory created by the previous AscendC project generation step

2. Based on the operator DSL file, sequentially execute four transformation passes. After each pass generates AscendC code, invoke the `build.sh` script in the AscendC project to perform compilation. If a compilation error occurs:
   - Refer to repair examples in `references/error_correction/` for guidance

   Specifically, the four transformation passes are as follows:

**⚠️ CRITICAL: Always use `source build.sh`, NEVER `bash build.sh`.**
In docker+tmux environments, running `bash build.sh` creates a new process group that receives SIGTTIN/SIGTTOU signals, causing cmake/make to stop silently (Tl state) with no output. Using `source build.sh` executes in the current shell and avoids this issue.

```bash
# Correct:
source output/{op_name}/{op_name}Custom/build.sh
# Wrong (will silently fail in docker+tmux):
# bash output/{op_name}/{op_name}Custom/build.sh
```


## Per-pass detail (load on demand)

1. **Pass 1 `tiling_pass`** — host tiling + workspace + OpDef; tiling struct, parameters, attributes, workspace sizes: §Tiling Instruction.
2. **Pass 2 `kernel_config_pass`** — includes / types / constants: §DSL to AscendC Kernel Key Principles (3.x).
3. **Pass 3 `kernel_pass`** — `KernelOp` class: Init() + Process() + members. **Process-pass requirements and its verification checklist are mandatory** (§⚠️ CRITICAL + §Verification Checklist for Process()); common patterns (softmax / layernorm / etc.): §Special Guidance.
4. **Pass 4 `entry_pass`** — kernel entry + `SetBlockDim`: §Key Principles (4.x: code structure, data/buffer management).
5. **Pass 5 `multi_dtype_pass`** (optional) — `DTYPE_X1` macro + `if constexpr` + Cast fixes: §Transformation checklist.

All sections live in `references/pass-details.md`. Error recovery: `references/error_correction/` (retry ≤ 3 per pass).

## When NOT to use

- Not for CV (Cube+Vector fused) operators — use `skill:dsl-lowering-cv` (5-pass, per-pass sub-agents).
- Not when the input is easyasc DSL — that flow uses its own codegen (`skill:dsl-baseline-generation-easyasc`), not this lowering.

Fallback: a pass that still fails after 3 retries escalates to the orchestrator with the pass name, compile log, and attempted fixes — never silently continue.

## Note

- Apply **only** the transformation described in the task.  
- Follow the logic strictly as defined in the AscendDSL code.  Do **not** introduce extra logic (e.g., conditional checks).  
- Maintain the original code formatting and structure.
- The AscendC code generated by each pass overwrites the existing files directly in the AscendC project.
- In case of compilation failure, attempt up to **three** rounds of automatic repair.
- Provide clear status messages after each pass transformation and after each compilation attempt.