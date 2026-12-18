---
name: npu-fa-case-studies
description: >
  FlashAttention and TADD measured case studies on A5: FA pipeline bottleneck, softmax fusion gains, mxfp8/DN layout migration, EXU/FU interaction bench, and the FA4 theory-performance model with its reference doc and scripts. Use when optimizing an FA/softmax-style kernel and prior measured results should anchor the plan. Not for general roofline method (skill:npu-perf-method).
relations:
  similar_to: [npu-seg-topics]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: e0bbc615c0c0a3edefe2be465a33d5e76b81eaf6aed1974f83ad985d537a6a04
---

# npu-fa-case-studies

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

FlashAttention and TADD measured case studies on A5: FA pipeline bottleneck, softmax fusion gains, mxfp8/DN layout migration, EXU/FU interaction bench, and the FA4 theory-performance model with its reference doc and scripts. Use when optimizing an FA/softmax-style kernel and prior measured results should anchor the plan. Not for general roofline method (skill:npu-perf-method).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/performance/case-studies/INDEX.md` | Case Studies |
| `references/performance/case-studies/exu-fu-interaction-bench.md` | EXU Functional-Unit Interaction Benchmark |
| `references/performance/case-studies/fa-mxfp8-dn-layout-migration.md` | FA MXFP8 DN-Native TQuant: Tile Layout Migration |
| `references/performance/case-studies/fa-mxfp8-dn-softmax-fusion.md` | Flash Attention MXFP8 DN Softmax: Fused vs Unfused Performance Analysis |
| `references/performance/case-studies/fa-pipeline-bottleneck.md` | Flash Attention Pipeline Bottleneck Analysis |
| `references/performance/case-studies/fa-softmax-fusion.md` | Flash Attention Softmax: Fused vs Unfused Performance Analysis |
| `references/performance/case-studies/fa4-fp16-dn-softmax-opus-fusion.md` | Case Study: FA4 FP16 DN Softmax — Opus Fused VF (Hand-Fused TMOV ND→NZ+1) |
| `references/performance/case-studies/tadd-benchmark-sweep.md` | TADD Benchmark Sweep: Size and Layout Effects on Performance |
| `references/performance/fa4_theory_performance/README.md` | FA4 theory performance |
| `references/performance/fa4_theory_performance/SKILL.md` | FA4 Theory Performance |
| `references/performance/fa4_theory_performance/doc/mode_comparison.png` | — |
| `references/performance/fa4_theory_performance/doc/skip_rescale_comparison.png` | — |
| `references/performance/fa4_theory_performance/doc/timeline_mode0.png` | — |
| `references/performance/fa4_theory_performance/doc/timeline_mode1.png` | — |
| `references/performance/fa4_theory_performance/doc/utilization_comparison.png` | — |
| `references/performance/fa4_theory_performance/reference.md` | FA4 MXFP8 Theory Performance — Reference |
| `references/performance/fa4_theory_performance/scripts/theory_estimate.py` | estimation cycles from CA model |

## Start here

Open `references/performance/case-studies/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
