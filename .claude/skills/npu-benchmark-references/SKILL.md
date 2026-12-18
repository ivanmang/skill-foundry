---
name: npu-benchmark-references
description: >
  Measured EPC reference data: the A2A3 183-case / 22-instruction table, the A5 EPC reference, long-context and ops-transformer benchmark catalogs, and the bulk collection scripts. Use when citing a measured reference instead of re-running it. Not for running pto-isa regressions (skill:run-testcase) or choosing benchmark cases (npu-ops-transformer-cases).
relations:
  composes_with: [npu-ops-transformer-cases]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: ab3af629d9137847bb38cc6a696caa2d21b7426a6644cbe27d4989685c3142c9
---

# npu-benchmark-references

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Measured EPC reference data: the A2A3 183-case / 22-instruction table, the A5 EPC reference, long-context and ops-transformer benchmark catalogs, and the bulk collection scripts. Use when citing a measured reference instead of re-running it. Not for running pto-isa regressions (skill:run-testcase) or choosing benchmark cases (npu-ops-transformer-cases).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/benchmarks/INDEX.md` | AI/NPU Benchmarks Reference |
| `references/benchmarks/a2a3_epc_reference.md` | A2A3 (Ascend910B1) Instruction EPC Reference |
| `references/benchmarks/a5_epc_reference.md` | A5 (Ascend910_9599) Instruction EPC Reference |
| `references/benchmarks/long_context_benchmarks.md` | Long Context Benchmarks Deep Dive |
| `references/benchmarks/ops-transformer-benchmark.md` | ops-transformer Benchmark: Attention & MoE Kernels |
| `references/benchmarks/ops-transformer-linear-recurrent.md` | ops-transformer: Linear / Recurrent / SSM Attention Variants |

## Start here

Open `references/benchmarks/a2a3_epc_reference.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
