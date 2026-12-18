---
name: npu-lowering-search
description: >
  Measured lowering/unroll/layout candidate search for A5/A6: per-arch weights, merge-mode cells, shortlists within 33%, arch-paths for the next arch, and the measure-and-update loop. Use when deciding which lowering, unroll width, or register layout to build before writing code. Not for the pattern spelling once the candidate is chosen (skill:npu-dist-modes, npu-vf-patterns).
relations:
  composes_with: [npu-vf-patterns, npu-epc-measurement]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 814abca1cc9702766a763c7666e3a545859d494cf5582ae57c9bcfde4b001bb0
---

# npu-lowering-search

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Measured lowering/unroll/layout candidate search for A5/A6: per-arch weights, merge-mode cells, shortlists within 33%, arch-paths for the next arch, and the measure-and-update loop. Use when deciding which lowering, unroll width, or register layout to build before writing code. Not for the pattern spelling once the candidate is chosen (skill:npu-dist-modes, npu-vf-patterns).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/performance/lowering-search/HOW_TO_RUN.md` | How to run |
| `references/performance/lowering-search/README.md` | Lowering search — measured weights, candidate shortlists, measure-and-update |
| `references/performance/lowering-search/SKILL.md` | Lowering search |
| `references/performance/lowering-search/arch-paths.md` | Per-architecture paths: the same working layouts, costed for A5, for A6, and for the next architecture |
| `references/performance/lowering-search/candidates.md` | Candidates — what to build, per family, per architecture, per workload bin |
| `references/performance/lowering-search/decisions_pto_vmi_quant.csv` | — |
| `references/performance/lowering-search/reports/README_A6_handoff.md` | A6 handoff — running the A6 shortlists where the `dav_9201` CA model exists |
| `references/performance/lowering-search/reports/convert_pack_merge_mode.md` | Convert+pack / merge mode — the measured grids, the shortlists, and what the decks got slightly wrong |
| `references/performance/lowering-search/reports/msd_p1e_pass2_a5.md` | MSD residual layout (`msd_p1e_pass2_vf`) — A5 measured, A6 predicted |
| `references/performance/lowering-search/reports/pto-vmi_quant_dequant.md` | pto-vmi Quant / DeQuant kernels (branch `a6`) — running the lowering search, 2026-11-24 |
| `references/performance/lowering-search/scripts/audit_output.py` | — |
| `references/performance/lowering-search/scripts/dag_features.py` | ----------------------------------------------------------------------------- op classes |
| `references/performance/lowering-search/scripts/kernel_decisions.py` | — |
| `references/performance/lowering-search/scripts/lowering_rank.py` | ----------------------------------------------------------------------------- workload bins |
| `references/performance/lowering-search/scripts/measure_variants.py` | A gtest filter that matches nothing prints "[  PASSED  ] 0 tests" and leaves the previous run's logs in |
| `references/performance/lowering-search/scripts/update_weights.py` | ----------------------------------------------------------------------------- append |
| `references/performance/lowering-search/search-method.md` | Lowering search — the formal process |
| `references/performance/lowering-search/tests/test_lowering_rank.py` | ------------------------------------------------------------------ the measured merge grid |
| `references/performance/lowering-search/weights.csv` | — |
| `references/performance/lowering-search/weights.md` | Weights — measured cells, architecture parameters, calibration |

## Start here

Open `references/performance/lowering-search/SKILL.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
