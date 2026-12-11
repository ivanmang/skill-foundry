# How to read this library

Read `AGENTS.md` first. This file is the working procedure for an agent. Stay inside this library — do not open experiment workspaces or case notes outside it.

## Step 0 — name the job

Before opening any content file, say which of these you are doing:

- **map** — the user asked what is in the repo. Show `README.md` and stop.
- **recognize** — the user gave code or pseudocode and you need to say what it computes
- **write** — you need to produce the SIMT body for a formula you already recognized
- **check** — you need to compare a spelling or a dump against measured numbers
- **analyze** — you have a TileLang program, matched or not. Follow `analyze/st-analysis/procedure.md`. A program that matches no formula is still analyzed.

Each job opens one file. The table in `AGENTS.md` says which. An ST case starts at `analyze/st-analysis/procedure.md`.

## Step 1 — recognize, if you have to

If the user gave code and no formula, read the `signature` of each `tilelang/formulas/*/formula.md`, in any order. Read only the signature section. The match is over the structure of the math:

- what is reduced (one value? per column? per group?)
- over what axis
- what is done with the result (divide every element? multiply? store the value itself?)

A reject pattern is as binding as a match pattern. If a formula's reject pattern fits, that formula is wrong even when its match pattern also fits. If two formulas still match, stop and ask the user. Do not pick one.

## Step 2 — open the one file for your job

| Job | File | Read |
| --- | --- | --- |
| analyze | `analyze/st-analysis/procedure.md` | the steps. A missing formula does not stop the study. Which of SIMT and SIMD runs is `analyze/st-analysis/other-mode.md`. |
| write | `tilelang/formulas/{f}/simt.md` | the spelling to write, the spelling to refuse, the check |
| check | `tilelang/formulas/{f}/measure.md` | the row that matches your shape and thread count |
| run | `tilelang/run/ascend.md`, then that formula's `analyze.md` | the recipe, then the counters and the pass check |
| pair a trace, one opcode's busy cycles | `tools/op-busy-cycles.py` | runs it; the reading rules are `tilelang/techniques/single-opcode-rate.md` |
| write a hand-written body | `cce/formulas/{f}/simt.md` | the `__simt_vf__` pattern and the spelling to refuse |
| run a hand-written body | `cce/run/ascend.md` | the CCE compile / launch / read recipe |
| reason about cost | `tilelang/techniques/{method}.md` | the method, not a formula's numbers |
| build the staged theoretical model | `tilelang/techniques/stage-model.md` | `simt-uarch/<case>-theoretical-simt.md` and, when SIMD ran, `simd-uarch/<case>-theoretical-simd.md` (not inside ANALYSIS); flow → theory → Base then climb → Conclusion → Limitations → Exploration (required when climb ran); stock = focus shape + best thread from `Analysis.baseline.md`; schedules from `techniques/schedules/INDEX.md` |
| measure / chart one SIMT opcode | `tilelang/techniques/single-opcode-rate.md` | first cite `cce/techniques/op-bursts.md` if the cell matches; else climb; diagram + rate sweep 128…1024 + IPC/warps at best thread from `Analysis.baseline.md`; write to `simt-uarch/simt-uarch.md` |
| measure / chart one SIMD opcode | `analyze/st-analysis/spine.md` | first cite `cce/techniques/simd-op-bursts.md` if the cell matches; else climb `cce/examples/simd/`; full vector length, no thread sweep, Instr IPC only; write to `simd-uarch/simd-uarch.md` |
| choose a schedule for this case | `techniques/schedules/INDEX.md` | "How a row is used": read Background, try one piece at a time, one direction at a time, keep a shorter window, discard the rest. No eligible row: `tilelang/techniques/schedule-patterns.md` for a class that file already names |
| add or update a reusable schedule or its body | `techniques/schedules/ADDING.md` | the index row, the file sections, and the TileLang / CCE body rules |
| long all-warp blank / 0-IPC hole (TileLang or CCE) | `tilelang/techniques/i-cache-stall.md` | shared technique; I-stream vs stagger; split the repeated body into equal pieces and measure any one piece |
| push a hand-written opcode to its best rate | `cce/techniques/single-opcode-burst.md` | the ladder: coalescing, sweep, burst, packing, purity; start from the mode's registry (`op-bursts.md` or `simd-op-bursts.md`) |
| run one SIMT opcode alone | `cce/techniques/op-bursts.md`, then `cce/examples/{op}/` | cite a matching registry row first; else climb; compile with `cce/run/ascend.md` |
| run one SIMD opcode alone | `cce/techniques/simd-op-bursts.md`, then `cce/examples/simd/` | cite a matching registry row first; else climb; compile with `cce/run/ascend.md` |
| build TileLang / install PTOAS | `tilelang/run/build.md` | library build and wheel install; no machine paths |
| draw | `visualization/instr-ipc.md` | the trace reading and the figure |

You do not need the other files for that job. Do not open them.

## Step 3 — stay inside the formula

Everything you open after the match belongs to the formula you matched, inside the language shelf that has it. A second language is a second shelf, opened only when the user asked for that language. A missing shelf is reported and skipped. It is not filled by translating the shelf that exists.

## What you will not find

- No case names in the user's input. The signature is the key.
- No formula-cell numbers outside that formula's `measure.md`. A technique may hold the constants that define its method (`CONTRIBUTING.md`).
- No kernel body in `analyze/st-analysis/`. The spine is the section order.
- No unmatched program named as a formula. A formula is matched or it is not. A piece of a matched formula may be offered only when the math is the same.

## When you are stuck

- The code matches no signature during an ST study: say so, describe the math you see, and continue with the program they gave. Do not stop.
- The code matches no signature and the job is only to name a formula: say so, describe the structure you see, and ask.
- The file for your job is missing: name the path and stop.
- Two signatures match: quote both and ask.
