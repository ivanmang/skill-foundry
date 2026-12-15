---
name: stage-model
description: >
  Build the staged theoretical model (Base → Op-matched → Serial → optional stages) for a case, write the TileLang stage schedules, build a roof, and diagnose a long all-warp 0-IPC hole. Use when the study asks for the theoretical model or a next lever.
license: Apache-2.0
category: tilelang
relations:
  composes_with: [st-analysis]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: 9a73b41a7ef1b4fe1bd9195533ded8c2fdd95117ca79c582f494158426cadb8b
---

# Stage model (theoretical model)

Build the staged theoretical model (Base → Op-matched → Serial → optional stages) for a case, write the TileLang stage schedules, build a roof, and diagnose a long all-warp 0-IPC hole. Use when the study asks for the theoretical model or a next lever.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/tilelang/techniques/stage-model.md` | Stage model (theoretical model) |
| `references/tilelang/techniques/schedule-patterns.md` | Schedule patterns (TileLang SIMT) |
| `references/tilelang/techniques/roof-model.md` | Roof model |
| `references/tilelang/techniques/i-cache-stall.md` | I-cache / I-stream stall (0-IPC hole) |

## Start here

Open `references/tilelang/techniques/stage-model.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
