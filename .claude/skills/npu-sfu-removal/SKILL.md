---
name: npu-sfu-removal
description: >
  Design SIMT_VF alternatives to SFU vbitsort (TSort32): build the ST testcases, measure A5/A6 camodel rvec and kernel ticks, and write the performance-comparison report (report style bundled). Use when exploring DV300 VBS removal, TSort32_simtvf_rank vs TSort32.hpp, or regenerating the tsort32 perf tables. Not for general kernel patterns (skill:npu-vf-patterns) or the EXU issue model (skill:npu-a5-exu-model).
relations:
  composes_with: [npu-epc-measurement]
license: See references/LICENSE
category: npu-kernel
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: cd666f5efc116b6e7401df2f10bed48c09ebbb9954fb06e58e710f1e14a44c10
---

# npu-sfu-removal

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Design SIMT_VF alternatives to SFU vbitsort (TSort32): build the ST testcases, measure A5/A6 camodel rvec and kernel ticks, and write the performance-comparison report (report style bundled). Use when exploring DV300 VBS removal, TSort32_simtvf_rank vs TSort32.hpp, or regenerating the tsort32 perf tables. Not for general kernel patterns (skill:npu-vf-patterns) or the EXU issue model (skill:npu-a5-exu-model).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/exploration/sfu_removal_explore/SKILL.md` | SFU VBS removal — SIMT design, measure, report |
| `references/exploration/sfu_removal_explore/TSort32_simtvf_rank_mapping_en.md` | TSort32 SIMT Rank: How Threads Map to Data |
| `references/exploration/sfu_removal_explore/reference.md` | SFU VBS → SIMT_VF reference |
| `references/exploration/sfu_removal_explore/tsort32_perf_compare_a5_en.md` | TSORT32 Three-Way Performance Comparison Report (a5 simulator) |
| `references/exploration/sfu_removal_explore/tsort32_perf_compare_a6_en.md` | TSORT32 Three-Way Performance Comparison Report (a6 simulator) |
| `references/exploration/sfu_removal_explore/tsort32_simt_sol_en.md` | TSORT32 SIMT Solution Design (a5) |
| `references/exploration/ai_for_ai_hwsw_codesign.md` | AI for AI: HW/SW Codesign Knowledge Map & Meeting Plan |

## Start here

Open `references/exploration/sfu_removal_explore/SKILL.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
