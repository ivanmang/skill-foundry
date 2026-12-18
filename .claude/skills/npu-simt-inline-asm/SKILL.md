---
name: npu-simt-inline-asm
description: >
  SIMT inline-asm authoring for A5/A6 CCE kernels: the language and assembly contract for hand-written SIMT inline assembly. Use when a kernel needs inline asm and the exact spelling/constraints are needed. Not for the __simt_vf__ body reference or compile-launch loop (skill:cce-run).
relations:
  composes_with: [cce-run]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: b6399c06a0a815990c80572f8a5a3c9e1f83bbfcd208213458380034f3cc822d
---

# npu-simt-inline-asm

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

SIMT inline-asm authoring for A5/A6 CCE kernels: the language and assembly contract for hand-written SIMT inline assembly. Use when a kernel needs inline asm and the exact spelling/constraints are needed. Not for the __simt_vf__ body reference or compile-launch loop (skill:cce-run).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/simt/simt-inline-asm/SKILL.md` | Ascend SIMT inline asm (`__simt_vf__`) |

## Start here

Open `references/simt/simt-inline-asm/SKILL.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
