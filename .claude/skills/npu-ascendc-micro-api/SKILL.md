---
name: npu-ascendc-micro-api
description: >
  AscendC micro_api intrinsics reference and overview. Use when a kernel is written at the AscendC micro_api layer and intrinsic semantics or usage is needed. Not for the PTO tile layer (npu-pto-isa-reference) or CCE authoring (skill:cce-run).
relations:
  composes_with: [npu-pto-isa-reference]
license: See references/LICENSE
category: npu-uarch
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: ce0445fcd67eaa9ce2371be8b5948c77aa48802d849d78e757b9d493508b3a19
---

# npu-ascendc-micro-api

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

AscendC micro_api intrinsics reference and overview. Use when a kernel is written at the AscendC micro_api layer and intrinsic semantics or usage is needed. Not for the PTO tile layer (npu-pto-isa-reference) or CCE authoring (skill:cce-run).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/ascendc/INDEX.md` | AscendC |
| `references/ascendc/micro_api/INDEX.md` | AscendC MicroAPI |
| `references/ascendc/micro_api/overview.md` | AscendC MicroAPI Analysis |

## Start here

Open `references/ascendc/micro_api/overview.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
