---
name: npu-epc-measurement
description: >
  Elements-per-cycle measurement on the A5/A2A3 simulators: per-instruction throughput, tile-shape sweeps to CSV, camodel ISA verification, and the validated-results table (VLD=9, VADD=7, VGATHER2=28 cycles). Use when a rate or latency number is needed for a roofline or stage model. Not for dav-3510 per-opcode busy-cycle measurement (skill:single-opcode-rate).
relations:
  composes_with: [npu-benchmark-references]
  similar_to: [single-opcode-rate]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: ac1d7f9a9a0955685b2da3460c570305cbe98d55eee3efa1bce0355f8a2ec184
---

# npu-epc-measurement

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Elements-per-cycle measurement on the A5/A2A3 simulators: per-instruction throughput, tile-shape sweeps to CSV, camodel ISA verification, and the validated-results table (VLD=9, VADD=7, VGATHER2=28 cycles). Use when a rate or latency number is needed for a roofline or stage model. Not for dav-3510 per-opcode busy-cycle measurement (skill:single-opcode-rate).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/measurement/INDEX.md` | Throughput Measurement & Verification |
| `references/measurement/a2a3-throughput.md` | A2A3 Instruction-Level Throughput Analysis |
| `references/measurement/a5-throughput.md` | A5 Instruction-Level Throughput Analysis |
| `references/measurement/camodel-verification.md` | CA Model ISA Verification Skill |
| `references/measurement/throughput-sweep.md` | Instruction Throughput Sweep (A5) |
| `references/performance/validated-results.md` | A5 Validated Profiling Results and Reference |

## Start here

Open `references/measurement/a5-throughput.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
