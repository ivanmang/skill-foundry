---
name: npu-testcase-debugging
description: >
  Debug wrong kernel output and simulation failures: the testcase-debugger flow, UB overlap and predicate bugs, SSBUF cross-core hangs, A2A3 mask-controlled op overlap, cube bufid mismatch, FA4 conditional-rescaling mismatch, board-only failures, plus the real pto-isa debug journeys and lessons. Use when a gold mismatch, sim failure, or hang needs triage. Not for performance diagnosis (npu-sim-log-analysis).
relations:
  composes_with: [pto-isa, npu-pto-isa-reference, npu-sim-log-analysis]
license: See references/LICENSE
category: npu-kernel
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 650bab2009b449edc8b7e26365f7b29f7c683a4e5341ad738848e8007c5aca15
---

# npu-testcase-debugging

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Debug wrong kernel output and simulation failures: the testcase-debugger flow, UB overlap and predicate bugs, SSBUF cross-core hangs, A2A3 mask-controlled op overlap, cube bufid mismatch, FA4 conditional-rescaling mismatch, board-only failures, plus the real pto-isa debug journeys and lessons. Use when a gold mismatch, sim failure, or hang needs triage. Not for performance diagnosis (npu-sim-log-analysis).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/debugging/INDEX.md` | Correctness Debugging Guides |
| `references/debugging/a2a3-inplace-tcvt-aliasing.md` | A3 In-Place TCvt Aliasing Corruption |
| `references/debugging/a2a3-mask-controlled-ops.md` | A2/A3 Mask-Controlled Operations: Overlap Bug Pattern |
| `references/debugging/a2a3-mask-log-analysis.md` | A3 Vector Mask Behavior (from Simulator Logs) |
| `references/debugging/cube-bufid-mismatch.md` | Debugging: Cube Buffer-ID Sync Failures |
| `references/debugging/fa4/INDEX.md` | Ascend C Conditional Rescaling Debugging Skill |
| `references/debugging/fa4/conditional-rescaling-debug.md` | Skill: pto-fa4-conditional-rescaling |
| `references/debugging/fa4/conditional-rescaling-quick-ref.md` | FlashAttention Conditional Rescaling - Quick Reference |
| `references/debugging/fa4/session-log-2026-04-02.md` | Session Log: FlashAttention Conditional Rescaling Debug |
| `references/debugging/fa4/simulation-skip-rescale-debug.md` | FA4 correctness: interleaved skip-rescale / rescale (ssbuf first, then CA, then Tile shape) |
| `references/debugging/ssbuf-debug.md` | SSBUF Control Path Debug Case Study |
| `references/debugging/testcase-debugger.md` | Testcase Debugger (Skill) |
| `references/debugging/ub-predicate-debugging.md` | UB Layout & Predicate Debugging |
| `references/pto-isa/debug/INDEX.md` | PTO-ISA Debug Cases |
| `references/pto-isa/debug/board_only/board_only_correctness_playbook.md` | Board-Only Correctness Playbook (sim passes, board fails) |
| `references/pto-isa/debug/intra-block-sync-balance/SKILL.md` | Intra-block Sync Balance (A5) |
| `references/pto-isa/debug/intra-block-sync-balance/reference.md` | Intra-block Sync Balance — Reference |
| `references/pto-isa/debug/intra-block-sync-balance/scripts/check_balance.py` | -*- coding: utf-8 -*- |
| `references/pto-isa/debug/isa_mapping/debug_precision.py` | Auto-detect op from dump logs |
| `references/pto-isa/debug/isa_mapping/debug_precision.sh` | — |
| `references/pto-isa/debug/isa_mapping/debug_precision_guide.md` | debug_precision.py — PTO Precision Debugging Tool |
| `references/pto-isa/debug/isa_mapping/debug_precision_skill.md` | 1. A3 calog |
| `references/pto-isa/debug/isa_mapping/extract_pto_mapping.py` | — |
| `references/pto-isa/debug/isa_mapping/pto_isa_a3_mapping.md` | A3 PTO-ISA → A3 ISA Instruction → A3 CCE Instruction Mapping |
| `references/pto-isa/debug/isa_mapping/pto_isa_a5_mapping.md` | A5 PTO-ISA → A5 ISA Instruction → A5 CCE Instruction Mapping |
| `references/pto-isa/debug/isa_mapping/pto_isa_mapping.csv` | — |
| `references/pto-isa/debug/isa_mapping/pto_isa_mapping_guide.md` | How to Parse the PTO-ISA → ISA → CCE Instruction Mapping |
| `references/pto-isa/debug/isa_mapping/pto_isa_sync.md` | 1. A5 Hardware pipelines |
| `references/pto-isa/debug/layout_stride/int4b_t_multirow_stride_issue.md` | Int4b_t Multi-Row Test Failure: Row Stride Mismatch |
| `references/pto-isa/debug/memory_overwrite/check_memory_overwrite.py` | Instruction IDs involved in overwrites |
| `references/pto-isa/debug/memory_overwrite/compare_bin.py` | — |
| `references/pto-isa/debug/memory_overwrite/extract_mov_ub_to_l1.py` | — |
| `references/pto-isa/debug/memory_overwrite/skill_memory_overwrite_debug.md` | Debug Memory Overwrite Issues in NPU Simulator Dump Files |
| `references/pto-isa/debug/nz_stride/nz_plus_one_layout_reference.md` | NZ and NZ+1 Data Layout Reference |
| `references/pto-isa/debug/nz_stride/nz_plus_one_stride_issue.md` | NZ+1 Stride Mismatch in `copy_ubuf_to_gm_align_v2` for 2VSSTB Softmax |
| `references/pto-isa/debug/nz_stride/vsstb_ub_layout_and_tinsert_split2.md` | VSSTB UB Layout and TINSERT SPLIT2 Row-Split Issue |
| `references/pto-isa/journeys/INDEX.md` | Development Journeys Index |
| `references/pto-isa/journeys/cpusim-tassign-aliasing.md` | CPU Sim TASSIGN Aliasing: A Development Journey |
| `references/pto-isa/journeys/tfillpad-custom-padvalue.md` | TFILLPAD Custom PadValue: A Prompt Engineering Case Study |
| `references/pto-isa/journeys/tpush_tpop_design.md` | TPUSH/TPOP Design Journey: Cross-Core Communication in PyPTO 3.0 |

## Start here

Open `references/debugging/testcase-debugger.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
