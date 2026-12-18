---
name: npu-a5-architecture
description: >
  A5/A6 AI Core and vector/SIMT pipeline reference (incl. the ascend_docs arch notes): AIC/AIV structure, memory hierarchy, IFU-IDU-OOO-ISU-EXU pipeline, SIMT latency/scheduling/dcache model, ISA log mnemonics, A5-vs-A6 and A2A3-vs-A5 comparisons. Use when a kernel question is really a hardware question (issue model, bank behavior, cache, cross-arch deltas) and the answer must come from the architecture docs. Not for EXU scheduling rules (skill:npu-a5-exu-model) or kernel-writing patterns (npu-vf-patterns).
license: See references/LICENSE
category: npu-uarch
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: e4cd26ac0a846bca9b9dd57acbdc2d2f09cf840ccf884282034f0207216b4739
---

# npu-a5-architecture

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

A5/A6 AI Core and vector/SIMT pipeline reference (incl. the ascend_docs arch notes): AIC/AIV structure, memory hierarchy, IFU-IDU-OOO-ISU-EXU pipeline, SIMT latency/scheduling/dcache model, ISA log mnemonics, A5-vs-A6 and A2A3-vs-A5 comparisons. Use when a kernel question is really a hardware question (issue model, bank behavior, cache, cross-arch deltas) and the answer must come from the architecture docs. Not for EXU scheduling rules (skill:npu-a5-exu-model) or kernel-writing patterns (npu-vf-patterns).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/architecture/INDEX.md` | Hardware Architecture Reference (A5 + A6) |
| `references/architecture/a2a3-vs-a5-comparison.md` | A2A3 vs A5 Architecture Comparison |
| `references/architecture/a5-core.md` | A5 AI Core Architecture |
| `references/architecture/a5-vector-pipeline.md` | A5 Vector Unit Pipeline Model |
| `references/architecture/a5-vs-a6.md` | A5 vs A6 Architecture Comparison |
| `references/architecture/a6-core.md` | A6 AI Core Architecture |
| `references/architecture/a6-vector-pipeline.md` | A6 Vector Unit Pipeline Model |
| `references/architecture/isa-reference.md` | Low-Level ISA Instruction Reference (from Simulator Logs) |
| `references/architecture/simt-dcache.md` | The SIMT D-Cache (A5 + A6) |
| `references/architecture/simt-kernel-optimization.md` | SIMT Kernel Optimization Guide (A5 / A6) |
| `references/architecture/simt-latency-model.md` | SIMT Kernel Latency Model (A5 / A6) |
| `references/architecture/simt-model.md` | SIMT Execution Model (A5 + A6) — The Vector-Thread Engine |
| `references/architecture/simt-perf-cases.md` | SIMT Performance Casebook (A5 / A6) |
| `references/architecture/simt-scheduling-analysis.md` | Why SIMT Wins and Loses: The Scheduling Trace (A5) |
| `references/architecture/simt-vs-simd.md` | SIMT vs SIMD on the Vector Core — When Each Engine Wins, and Why |
| `references/ascend_docs/npu_arch_220_a2a3.md` | NPU架构版本220 (A2/A3) - 硬件架构规格 |
| `references/ascend_docs/npu_arch_300_a5.md` | NPU架构版本300 (A5) - 硬件架构规格 |

## Start here

Open `references/architecture/a5-core.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
