# skills-library

This is the page to show when someone asks what this repo is. The rules for how to use it are in `AGENTS.md`. The library is self-contained: an agent opens only paths inside this tree.

This library is a set of abilities for Ascend kernel work. You give a TileLang program, a formula, or a hand-written CCE body, and an agent can:

- **Analyze a program that is not in the library.** A new kernel still gets an ST study. Matching a known formula is optional. Both SIMT and SIMD, only one of them, or neither: `analyze/st-analysis/other-mode.md`. A draft is shown and run only after you accept it.
- **Run an ST study.** It asks the choices first, then shows a text flow and updates it after each stage, with the time so far. `Analysis.baseline.md` holds the first bodies and the SIMT thread sweep, and names the best thread. `ANALYSIS.md` holds only the schedules that were kept. Single-opcode rates and the theoretical files are written when you ask for the theoretical model. The note stops at the head-to-head table and a short list of suggestions. You write the conclusion.
- **Write a schedule it already knows.** One scale for a whole tile, one scale per column, one scale per group, or a dot product. Each spelling includes the version to refuse and the version to write.
- **Write the same program in CCE,** when you ask for that at the start, and set it beside the TileLang body. The measured CCE spelling on the shelf is the dot product. Another formula is drafted from `cce/examples/` and shown before it is compiled.
- **Measure one opcode, or a roof.** The single-opcode table is part of every ST study. The roof is there when you ask where the time goes.
- **Say when a recorded result did not reproduce,** and correct the entry instead of ignoring the mismatch.

It asks before it sweeps, and before it applies a schedule from another formula to your program.

## What is here

```text
skills-library/
  README.md                 this page
  AGENTS.md                 the contract, read before any other file
  HOW-TO-READ.md            the steps an agent follows
  CONTRIBUTING.md           the field rules for an entry
  ADDING-A-SKILL.md         where a new entry goes

  analyze/st-analysis/      the ST study
  visualization/            instruction and IPC plots, every language
  feedback/                 a recorded row that did not reproduce

  tilelang/                 generated TileLang bodies
  cce/                      hand-written CCE bodies
```

## Formulas held today

A formula is the math. Each language shelf has its own spelling of that math.

| Formula | Math | TileLang | CCE |
| --- | --- | --- | --- |
| `block-scale` | one scale for the whole input, then divide | yes | — |
| `column-scale` | one scale per column, then multiply by the inverse | yes | — |
| `group-scale-broadcast` | one scale per group, then multiply | yes | — |
| `dot-product` | one sum per output row | yes | yes |

A dash means that language does not have a measured spelling yet.

## Where to go

| You want to… | Open |
| --- | --- |
| run an ST study on a TileLang program, even one that matches no formula | `analyze/st-analysis/procedure.md` |
| see the note's section order | `analyze/st-analysis/spine.md` |
| write a TileLang SIMT body | `tilelang/formulas/<formula>/simt.md` |
| write or run a hand-written CCE body | `cce/formulas/<formula>/simt.md`, then `cce/run/ascend.md` |
| compile and launch TileLang | `tilelang/run/ascend.md` |
| build the TileLang library, or install PTOAS | `tilelang/run/build.md` |
| pair a trace and get one opcode's busy cycles | `tools/op-busy-cycles.py` |
| measure one opcode, or build a roof | `tilelang/techniques/` |
| build the staged theoretical model → `simt-uarch/<case>-theoretical-simt.md` and `simd-uarch/<case>-theoretical-simd.md` | `tilelang/techniques/stage-model.md` |
| SIMT single-opcode rates + IPC/warps diagrams (`simt-uarch/simt-uarch.md`; cite `cce/techniques/op-bursts.md` first; chart thread = baseline best thread) | `tilelang/techniques/single-opcode-rate.md` |
| SIMD single-opcode rates + Instr IPC (`simd-uarch/simd-uarch.md`; cite `cce/techniques/simd-op-bursts.md` first; full vector length, no thread sweep) | `analyze/st-analysis/spine.md` |
| choose a schedule that applies to this case | `techniques/schedules/INDEX.md` |
| add a reusable schedule, or its TileLang / CCE body | `techniques/schedules/ADDING.md` |
| write a SIMT stage class that has no index row yet | `tilelang/techniques/schedule-patterns.md` |
| diagnose a long all-warp 0-IPC hole (TileLang or CCE) | `tilelang/techniques/i-cache-stall.md` |
| push a hand-written CCE opcode to its best line | `cce/techniques/single-opcode-burst.md`; SIMT: `op-bursts.md` + `cce/examples/{op}/`; SIMD: `simd-op-bursts.md` + `cce/examples/simd/` |
| draw an instruction, IPC, or warp figure | `visualization/instr-ipc.md` |
| see how a table is laid out | `visualization/tables.md` |
| see a short reference body | `tilelang/examples/` or `cce/examples/` |
| add an entry | `ADDING-A-SKILL.md` |
| report a result that did not match a recorded row | `feedback/` |

The study asks before it sweeps, and it stops at the head-to-head table. The conclusion is the user's.
