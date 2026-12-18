---
name: npu-vf-patterns
description: >
  Vector-kernel pattern recipes for A5/A6: sort, index-generation, compare-select, strided/unaligned access, intlv/dintlv, broadcast/duplicate, convert, ND-to-NZ, squeeze/TopK, intermediate working-layout search, and the vf-kernel + vf-fusion authoring guides (PTO tile level to handwritten VF). Use when writing or reviewing a CCE kernel and the question is which instruction pattern spells a rearrangement or computation. Not for distribution modes (skill:npu-dist-modes), loop structure (skill:npu-loop-patterns), or reductions (skill:npu-reduce-recipes).
relations:
  composes_with: [npu-a5-exu-model, npu-dist-modes, npu-loop-patterns, npu-reduce-recipes]
license: See references/LICENSE
category: npu-kernel
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 722508ab9c2907a71b7fc925d7c6f85be925bd96d21b608dab5b51dee65e5d6a
---

# npu-vf-patterns

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Vector-kernel pattern recipes for A5/A6: sort, index-generation, compare-select, strided/unaligned access, intlv/dintlv, broadcast/duplicate, convert, ND-to-NZ, squeeze/TopK, intermediate working-layout search, and the vf-kernel + vf-fusion authoring guides (PTO tile level to handwritten VF). Use when writing or reviewing a CCE kernel and the question is which instruction pattern spells a rearrangement or computation. Not for distribution modes (skill:npu-dist-modes), loop structure (skill:npu-loop-patterns), or reductions (skill:npu-reduce-recipes).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/case-writing/INDEX.md` | Case Writing Agent |
| `references/case-writing/broadcast-duplicate-patterns.md` | Broadcasting and Duplication Patterns on A5 |
| `references/case-writing/compare-select-patterns.md` | Compare, Select, and Rearrange Patterns on A5 — and `vselrv2` on A6 |
| `references/case-writing/convert-patterns.md` | Type Conversion Patterns on A5 — VCVT |
| `references/case-writing/index-generation-patterns.md` | Index Generation Patterns on A5 |
| `references/case-writing/intermediate-layouts.md` | Intermediate register layouts: search the working layouts *between* the inputs and the output |
| `references/case-writing/intlv-dintlv-patterns.md` | Interleave and Deinterleave Patterns on A5 |
| `references/case-writing/nd-to-nz-patterns.md` | ND → NZ Format Conversion Patterns (VSSTB / NZ+1) |
| `references/case-writing/sort-patterns.md` | Sort Patterns on A5 — VBS32 and VMS4 (SFU) |
| `references/case-writing/squeeze-patterns.md` | Squeeze / Expand Patterns (VSQZ / VUSQZ) |
| `references/case-writing/squeeze-scatter-topk-pattern.md` | Squeeze-Scatter TopK Pattern (VSQZ NO_STORED + VSCATTER) |
| `references/case-writing/strided-unaligned-access.md` | Strided and Unaligned Load/Store Patterns on A5 |
| `references/case-writing/vf-fusion-guide.md` | VF Fusion Guide — Writing Optimal Fused Kernels |
| `references/case-writing/vf-kernel-guide.md` | Writing Handwritten VF Kernels |

## Start here

Open `references/case-writing/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
