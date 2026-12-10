# Contributing

How to add or edit an entry. These rules keep the library readable by an agent that opens one file at a time.

## Naming — general and mathematical, never catchy

Names describe the math, the mode, and the measurement. They do not sell a result.

- A formula folder is named for the mathematical shape: `block-scale`, `column-scale`, `group-scale-broadcast`, `dot-product`. Not "SV2", not "the fast one", not "warp-max trick".
- A schedule inside `simt.md` is named for what it does: `load-ahead`, `dual-drain`, `keep`, `reload`, `warp-per-output`. Not a codename.
- A schedule name that is also a measurement (`load-4`, `load-2`) is allowed only when the number is part of the schedule's definition, and the file says so.
- Single-opcode spellings in a note are **Schedule 1, Schedule 2, …** (`cce/techniques/single-opcode-burst.md`). Do not use "Attempt A/B" or "v3/v4" as the public name; version tags may stay in file names only.
- An id, once allocated, is not renamed and not reused.

If a name could be mistaken for praise or for a performance claim, rename it.

## Adding a formula

Create `tilelang/formulas/{formula}/` with exactly these files:

1. `formula.md` — the math, the signature, the correctness check.
2. `simt.md` — the SIMT spelling(s) to write and the spelling(s) to refuse.
3. `measure.md` — the measured grid.
4. `analyze.md` — how to run and read the counters.

A formula with no measurement yet still gets all four files; `measure.md` then says which cells are unmeasured. Do not leave a file out because it is short.

## `formula.md` — the signature is required

The signature is the only way an agent recognizes the formula. It has two parts:

- **Match** — a pattern over the structure of the math: what is reduced, over what axis, and what is done with the result.
- **Reject** — the structures that look similar but are a different formula. Name the sibling formula each reject belongs to.

Write the signature against code structure, not against a name. "One value reduced over the whole input, then every element divided by it" is a signature. "SV2" is not.

The correctness check is the statement that proves the math, including the eps floor and the dtype. A spelling that fails it is wrong, not a variant.

## `simt.md` — write and refuse, with code both ways

For each schedule: the spelling to write, the spelling to refuse inside this formula, and the check that catches the refusal. A refuse is a body that computes the same formula incorrectly or a body that computes a different formula. State which.

Show both as short code. The worse spelling is shown so an agent recognizes it, labeled with why it loses (wrong result, wrong live set, wrong stride). The optimized spelling is shown so an agent can produce it. Keep each to the address math, the loop bounds, and the one operation that defines the schedule. These are reference patterns, not full programs.

A schedule that exists only in another language (CCE, PTO-DSL) or another mode (SIMD) is not written here. Note that the cell is not held, and stop.

## `measure.md` — numbers only here

Measured numbers live only in this file. Every row names the schedule, the shape, the thread count, the dtype, and the counter. A row that is estimated or expected is not written. If a cell is unmeasured, say it is unmeasured.

Do not paste these numbers into `simt.md`, the formula's `analyze.md`, or a note format. Those cite `measure.md`.

## `analyze.md` — run and read

How to run the body and how to read the dump: which counters, the pass check, and which counter pattern means the math is wrong. Do not teach a different formula's body here.

The spelling in `simt.md` (and any body under `examples/`) is what the agent implements. Compile and launch with this shelf's `run/` recipe. Do not cite experiment workspaces, case folders, or study notes outside this library. Do not paste raw logs, decoded dumps, instruction traces, or generated `kernel.cpp` into any file. A measurement is distilled into a `measure.md` row; the log stays out.

## Report files

`analyze/st-analysis/spine.md` is the section order of an ST note. It has no case numbers and no kernel bodies. Edit it only to change that order, not to record one result. A different study is a new folder under `analyze/`, not a new section of this spine.

## Tools

`tools/` holds programs that read a recorded trace and print numbers. One tool implements exactly one method file, named in its header; the method teaches, the tool computes. A tool file holds:

- the usage line and what each argument is
- the reading rules it implements, as comments that cite the method file
- output fields, one line each, so a caller can parse it

A tool holds no machine paths and no case shapes; every parameter is an argument. It refuses input it cannot pair, with a message naming the method file. Tool paths are library-relative and stable. Numbers a tool prints go in a `measure.md` or a note, never in the tool file.

## Technique constants

The "numbers only in `measure.md`" rule is about a formula's cells. A technique file may hold the small set of measured constants that define its method — an issue latency, a spacing ceiling, a bytes-per-issue width. Each such constant is named with the opcode, the dtype, and the counter it came from. Back it with an in-library pointer (`op-bursts.md`, an `examples/` body, or a `measure.md` row) — never with a path outside this library. A formula's numbers never appear in a technique file.

A recorded best line for an opcode (for example the per-operator playbooks in `cce/techniques/op-bursts.md`, with runnable bodies under `cce/examples/{lds,f2f,ffma,sts,fmnmx,fdiv,fmul}/`) may stand in for the study's own ladder run when the studied launch matches the recorded cell — operator, dtype, and thread count. The guard is the consistency rule in `tilelang/techniques/stage-model.md`: a studied kernel whose effective rate lands **above** the recorded line means the line is stale or polluted, and that operator's ladder must be re-run in the study. A launch outside the recorded cell (other thread count, other dtype) always runs its own ladder. An overlapped kernel finishing under the serial sum does not, by itself, mean the lines are stale.

## Adding a reusable schedule

A stage order or a layout that should be tried on a later case is `techniques/schedules/{id}.md` plus one row in `techniques/schedules/INDEX.md`. The field rules, the match test, the Background lines, and the TileLang and CCE body rules are `techniques/schedules/ADDING.md`. Follow that file. Do not add the schedule as a case kernel, a formula, or a second copy of a class `tilelang/techniques/schedule-patterns.md` already describes.

## What not to do

- Do not add a formula under a catchy or a project name.
- Do not put numbers outside `measure.md`.
- Do not write a port to a language or mode the library does not hold.
- Do not copy one formula's analyze text into another; link it.
- Do not create a stub that tells the reader to adapt another formula's file.
- Do not record an expected number as a measurement.
- Do not cite or send the agent to an experiment workspace, case folder, or study note outside this library.
