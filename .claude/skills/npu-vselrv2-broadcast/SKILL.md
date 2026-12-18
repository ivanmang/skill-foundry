---
name: npu-vselrv2-broadcast
description: >
  Replace repeated UB broadcast loads with VSELRV2 register-table lookups in A6 (DAV_9201/9202) __cce_simd VF kernels: diagnosing E2B_B16 / c_cycle_ldq_stall / VST-VLD waits, VBR overhead, register pressure, and odd/even-lane errors, with a packed FP4-to-BF16 NZ grouped-dequant example (source doc in Chinese). Use when a small coefficient table is re-loaded and broadcast each iteration and the loads or barriers stall consumers, and the lookup LNQ (EXU2) has idle slots in the loop. Not for high-level AscendC broadcast-op selection or A5 kernels — VSELRV2 is A6-only.
relations:
  depends_on: [npu-a6-migration]
  similar_to: [npu-dist-modes]
license: See references/LICENSE
category: npu-kernel
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: db891bef114f9b6b1cb3da30c18dace359522e52285c0b5f1187e815017a0c4c
---

# npu-vselrv2-broadcast

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Replace repeated UB broadcast loads with VSELRV2 register-table lookups in A6 (DAV_9201/9202) __cce_simd VF kernels: diagnosing E2B_B16 / c_cycle_ldq_stall / VST-VLD waits, VBR overhead, register pressure, and odd/even-lane errors, with a packed FP4-to-BF16 NZ grouped-dequant example (source doc in Chinese). Use when a small coefficient table is re-loaded and broadcast each iteration and the loads or barriers stall consumers, and the lookup LNQ (EXU2) has idle slots in the loop. Not for high-level AscendC broadcast-op selection or A5 kernels — VSELRV2 is A6-only.

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/exploration/vselrv2-broadcast/SKILL.md` | 用 VSELRV2 替换 A6 VF 中的广播加载 |
| `references/exploration/vselrv2-broadcast/assets/fp4_dequant.h` | — |
| `references/exploration/vselrv2-broadcast/evals/evals.json` | — |
| `references/exploration/vselrv2-broadcast/references/fp4-dequant.md` | 打包 FP4 到 BF16 NZ 的分组反量化 VF |
| `references/exploration/vselrv2-broadcast/references/vf-log.md` | 从 VF 日志判断广播加载的代价 |
| `references/exploration/vselrv2-broadcast/scripts/check_layout.py` | ---------------------------------------------------------------------------------------------------------- |

## Start here

Open `references/exploration/vselrv2-broadcast/SKILL.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
