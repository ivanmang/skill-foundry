---
name: npu-torch-jit
description: >
  Run PTO kernels from Python: port a kernel to a Python callable, the ctypes FFI bridge (call_kernel), bisheng JIT compilation, and profiling with msprof or torch_npu.profiler (jit_profile.py). Use when a testcase needs a Python harness or JIT-side profiling. Not for C++ ST runs (skill:run-testcase) or the ISA itself (npu-pto-isa-reference).
relations:
  composes_with: [npu-pto-isa-reference, run-testcase]
license: See references/LICENSE
category: npu-kernel
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 4b4965980e29d72e884a8dd06f94040073f284fb480165ba5d4c77beb57aa166
---

# npu-torch-jit

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Run PTO kernels from Python: port a kernel to a Python callable, the ctypes FFI bridge (call_kernel), bisheng JIT compilation, and profiling with msprof or torch_npu.profiler (jit_profile.py). Use when a testcase needs a Python harness or JIT-side profiling. Not for C++ ST runs (skill:run-testcase) or the ISA itself (npu-pto-isa-reference).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/pto-isa/torch_jit/INDEX.md` | Port a PTO Kernel to torch_jit and Profile with msprof |
| `references/pto-isa/torch_jit/scripts/jit_profile.py` | coding=utf-8 |

## Start here

Open `references/pto-isa/torch_jit/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
