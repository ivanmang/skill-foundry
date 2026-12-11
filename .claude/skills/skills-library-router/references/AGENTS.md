# skills-library — read this first

This file is the contract. Every agent reads it before opening anything else in this repository. It holds rules only. It holds no formulas, no code, and no measurements.

## The pyramid

The library prunes one axis per level, so an agent opens only what its job needs.

```text
AGENTS.md                  this file — the contract
HOW-TO-READ.md             the agent procedure for navigating the library
CONTRIBUTING.md            the per-file field rules for an entry
ADDING-A-SKILL.md          the decision procedure for adding a new entry
feedback/                  a recorded row that did not reproduce
tools/                     programs that read a recorded trace (busy cycles, IPC and warp figures)
cce/                       the CCE shelf: hand-written __simt_vf__ / __vector__ bodies
  formulas/{formula}/      formula.md, simt.md, measure.md, analyze.md
  examples/                reference bodies + single-op Schedules (SIMT ops + simd/)
  run/                     compile, launch, and read a CCE body
  techniques/              measuring methods + registries (op-bursts, simd-op-bursts)
techniques/schedules/     reusable stage-order and layout schedules (index, then one file)
visualization/             plot methods, shared by every language
analyze/
  st-analysis/             the ST study: procedure, spine, claims, comparison, other-mode, terms
tilelang/                  one language shelf
  formulas/{formula}/      formula.md, simt.md, measure.md, analyze.md
  run/                     compile, launch, and read the counters
  examples/                reference bodies, not formulas
  techniques/              measuring methods that apply across formulas of this language
```

A second language is a sibling of `tilelang/`, with the same shelves, added when that language has a body. Do not translate one shelf into the other.

## Job, then one open

Decide the job first. Then open the one file that job names. Do not read a file to figure out which file to open.

| Job | Open |
| --- | --- |
| what is in this repo | `README.md`, then stop |
| analyze a case | `analyze/st-analysis/procedure.md` |
| recognize what a piece of code computes | the `formula.md` signatures under the language shelf, one at a time, until one matches |
| write the SIMT body for a matched formula | `tilelang/formulas/{formula}/simt.md` |
| check a spelling against measured numbers | that formula's `measure.md` |
| run a TileLang body and read its dump | `tilelang/run/ascend.md`, then that formula's `analyze.md` |
| pair a trace and get one opcode's busy cycles | `tools/op-busy-cycles.py`, after `tilelang/techniques/single-opcode-rate.md` |
| write or run a hand-written CCE body | `cce/formulas/{formula}/simt.md`, then `cce/run/ascend.md` |
| reason about cost across TileLang formulas | a file under `tilelang/techniques/` |
| build the staged theoretical model for a case | `tilelang/techniques/stage-model.md` → `simt-uarch/<case-name>-theoretical-simt.md` and, when SIMD ran, `simd-uarch/<case-name>-theoretical-simd.md` (not inside ANALYSIS); flow → theory → Base then climb (Serial / Op-matched first) → Conclusion → Limitations → Exploration (required when the climb ran); stock cell = focus shape + best thread from `Analysis.baseline.md`; schedules: `techniques/schedules/INDEX.md`, then `schedule-patterns.md` for a class with no row |
| choose a schedule for a case | `techniques/schedules/INDEX.md` — "How a row is used": read Background, try one piece at a time, one direction at a time, keep a shorter window, discard the rest. No eligible row: `tilelang/techniques/schedule-patterns.md` for a class that file already names |
| add or update a reusable schedule, or its TileLang / CCE body | `techniques/schedules/ADDING.md` |
| SIMT single-opcode / uarch charts | `tilelang/techniques/single-opcode-rate.md` — first look up `cce/techniques/op-bursts.md` (cite a matching row; do not re-run); else climb with `cce/techniques/single-opcode-burst.md` + `cce/examples/{op}/`; study is `simt-uarch/simt-uarch.md`; chart thread = best thread from `Analysis.baseline.md` |
| SIMD single-opcode / uarch charts | `analyze/st-analysis/spine.md` + first look up `cce/techniques/simd-op-bursts.md` (cite a matching row; do not re-run); else climb with `cce/examples/simd/`; study is `simd-uarch/simd-uarch.md`; full vector length, no thread sweep, Instr IPC only |
| diagnose a long all-warp 0-IPC hole (TileLang or CCE VF) | `tilelang/techniques/i-cache-stall.md` (shared; not TileLang-only) — equal pieces, measure any one |
| drive a hand-written opcode to its best rate | `cce/techniques/single-opcode-burst.md`; SIMT: start from `cce/techniques/op-bursts.md` and `cce/examples/{op}/`; SIMD: start from `cce/techniques/simd-op-bursts.md` and `cce/examples/simd/` |
| build TileLang / install PTOAS | `tilelang/run/build.md` |
| draw a trace | a file under `visualization/` |

A file that is not produced by this table stays closed. A pointer inside a file is a label for another job, not permission to open it now.

Writing the note is the last step of `analyze/st-analysis/procedure.md`. The section order is `analyze/st-analysis/spine.md`. The study ends at the head-to-head table and the suggestions. The conclusion is the user's.

## Match by signature, never by name

The user gives code or pseudocode, never a case name. Identify a formula by matching the `signature` in each `formula.md`. A signature is a match pattern and a reject pattern over the structure of the math: what is reduced, over what axis, and what is done with the result. Two agents reading the same code must reach the same formula because they matched the same rule, not because they guessed the same name. If two signatures match, stop and ask the user. If none match and the job is an ST study, continue with the program they gave. `analyze/st-analysis/procedure.md` is that path. A missing formula stops only the job that was trying to name one.

## The math does not change

A spelling that computes a different result is a different formula, however fast it is. Each `formula.md` carries the correctness check. A spelling that fails it is wrong, and it is never recorded as a variant of the formula.

## One source for numbers

Measured numbers live only in `measure.md`. A note cites them. It never restates them. `analyze/st-analysis/procedure.md` is the job. A formula's `analyze.md` is how to read that formula's counters.

## Self-contained

Everything an agent needs lives in this tree. Open only library-relative paths. Do not follow experiment workspaces, case folders, or study notes outside this library — those are where measurements were taken; the distilled spelling, method, and numbers are here (`simt.md`, techniques, `measure.md`, `cce/examples/`). A sentence that sends the reader outside this library is a bug.

**The library is read-only during a study.** Never execute or edit a file in place here — not the tools under `tools/`, not a body under `cce/examples/`, not a method file. Copy what the job needs into the case work directory and run it there (`tools/README.md`, "Run a copy, never the shelf"). The only writes to this tree are accepted additions through the report-back procedures.

## What this library is not

It is not a gate, a suite, or a checkpoint index. It does not decide when a study is done. It answers: what does this code compute, how is it written on SIMT, what did the measurement show, and how is the note written. It does not write the note's conclusion.
