---
name: run-on-ascend
description: >
  Run a body (CCE or TileLang) on Ascend: compile a loadable object, launch it
  under the npusim recorder, keep the three veccore0 dumps, and read the
  counters — the shared run loop both backends use. Use when asked to "run this
  on Ascend" and the backend is not yet chosen. Not for writing or spelling the
  body (use skill:cce-run / skill:tilelang-run) nor for the analysis itself
  (use skill:trace-analysis / skill:st-analysis).
category: tilelang
origin: native
owner: skill-foundry
maturity: ready
source: distilled from cce-run and tilelang-run references/run/ascend.md (SKILLPYRAMID_PHASE2.md pilot)
relations:
  composes_with: [skills-library-router, cce-run, tilelang-run]
license: CANN Open Software License Agreement Version 2.0
---

# Run a body on Ascend

Abstract parent for the two run backends. CCE and TileLang share one run loop;
only the compile step and the VF opcode naming differ. Read this first when
asked to "run this on Ascend" before the backend is chosen, then open the
specialization for the backend-specific compile.

## Procedure

1. Compile a loadable object (backend-specific — see Backends).
2. Launch under the recorder (shared), one launch at a time:

   ```bash
   npusim record -s <soc> -g -n 0 "<launch command>"
   ```

   A non-zero teardown status after the `PASS` line is not a failure.
3. Keep the three veccore0 dumps into `logs/` (shared):
   `core0.veccore0.instr_popped_log.dump` (start ticks),
   `core0.veccore0.instr_log.dump` (completion ticks), `instr.bin`.
4. Read the counters (shared): read only veccore0 (`core == 0`, `sub == 1`),
   pair each instruction across the two dumps (`is_popped == 1` = start),
   VF = `completion − start + 1` (both ticks), el/cyc = `N / VF`.
5. Hand off to analysis — `skill:trace-analysis` (CCE) or `skill:st-analysis` (TileLang).

## Backends

| Backend | Compile | VF opcode / issue ops | Specialization |
|---|---|---|---|
| hand-written CCE (`.asc`) | `bisheng … --npu-arch=dav-3510` | `VF_SIMT`; `SIMT_LDS`, `REDUX`, `BAR`, `LDK`, `STK` | `skill:cce-run` |
| TileLang | `tilelang.compile(target="ascend", execution_backend="cython")` | `VF`; `RV_*` | `skill:tilelang-run` |

## Shared environment

Source the CANN env, point `TL_CAMODEL_LIB` at the simulator library, and
preload `libruntime_camodel.so` before `libascendcl.so`. The launcher is the
same ctypes ACL surface for both backends (aclInit → SetDevice → Malloc → copy
in → run → copy out → `PASS maxabs=…`). Full run-loop detail, env, and the log
sweep: `references/run-loop.md`.

## When NOT to use

- Do not use this to write or spell a body — open `skill:cce-run` or
  `skill:tilelang-run` and their reference files.
- Do not use this for the analysis itself — use `skill:trace-analysis` (CCE) or
  `skill:st-analysis` (TileLang).