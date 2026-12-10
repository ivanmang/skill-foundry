# Adding a skill

How to add a new entry to the library. This covers any new skill — a formula, a run recipe, a technique, a plot, or a note format. `CONTRIBUTING.md` has the per-file field rules; this file is the decision procedure.

## Step 1 — decide what kind of entry it is

| The new thing is… | It goes in… |
| --- | --- |
| a mathematical formula (a reduce, a scale, a map) and its schedules | `tilelang/formulas/{formula}/` |
| how to compile, launch, and read a TileLang kernel | `tilelang/run/` |
| a measuring or diagnostic method that applies across formulas (and usually both languages) | `tilelang/techniques/` |
| a stage order or a layout that applies to more than one formula | `techniques/schedules/` — follow `techniques/schedules/ADDING.md`. `tilelang/techniques/schedule-patterns.md` holds classes that do not yet have a row |
| a plot that reads a trace | `visualization/` |
| a section order for an ST note | `analyze/st-analysis/spine.md` |
| a CCE spelling of a formula that has been run and measured | `cce/formulas/{formula}/` |
| a measuring method for hand-written CCE bodies | `cce/techniques/` |
| a reference body, not a formula | `tilelang/examples/` or `cce/examples/` |
| a runnable single-op CCE Schedule for a known opcode | `cce/examples/{op}/` (and the playbook row in `cce/techniques/op-bursts.md`) |
| a different study, not an ST note | `analyze/{study}/` |
| a program that reads a recorded trace and prints numbers | `tools/` |

If it is none of these, it does not belong in the library. Say so instead of forcing a fit.

## Step 2 — check it does not already exist

A formula is added once per language shelf. Before creating `tilelang/formulas/{formula}/`, read the existing `formula.md` signatures. If the new thing matches an existing signature, it is a schedule or a measurement of that formula, not a new formula. Add it to that formula's `simt.md` or `measure.md`.

## Step 3 — name it plainly

Names are general and mathematical. Any agent, without context, should be able to tell what the entry is from its name.

- Name the math or the method, not the project, not the day, not the result.
- Do not use a codename, a catchy word, or a performance claim.
- Use the same words the math uses. If the formula is a max of absolute values, say that; do not call it a "winner" or a "hero".
- An id, once allocated, is not renamed and not reused.

Test the name: could two different agents, shown only the name, both point at the same entry? If not, rename it.

## Step 4 — write only what the file is for

Each file has one job. Put nothing else in it.

- `formula.md` — math, signature (match / reject), correctness check.
- `simt.md` — the spelling to write, the spelling to refuse, the check.
- `measure.md` — measured numbers, each row named with shape, threads, dtype, counter.
- `analyze.md` — how to run and read that formula.
- a `tilelang/run/` file — the mechanism of compile / launch / counters, no machine paths.
- a `tilelang/techniques/` file — the method, no formula's numbers.
- an `analyze/st-analysis/` file — the section order or the citation rule, no case numbers.
- a `visualization/` file — how to read a trace and draw one figure, no formula's numbers.

## Step 5 — show the code, both ways

A schedule is not complete without code. Every schedule in `simt.md` carries two short examples, as pseudocode or the language of the cell:

- **The spelling to refuse** — the worse code, shown so an agent recognizes it. Label why it loses: wrong result, wrong live set, wrong stride.
- **The spelling to write** — the optimized code, shown so an agent can produce it.

Keep both short. They are reference for the pattern, not a full program. Address math, the loop bounds, and the one operation that makes the schedule what it is — nothing more. If the difference between the two is not visible in a few lines, the schedule is not yet described tightly enough to add.

A `tilelang/techniques/` file does the same for its method: the naive reading and the method's reading, side by side.

## Step 6 — evidence is enough to implement, not a log dump

Back the entry with enough to reproduce it, and no more.

Include:

- the two code spellings, from Step 5
- the measured rows that justify the claim, named with shape, threads, dtype, and counter
- the in-library place to implement from (`simt.md`, or a body under `examples/`) and the shelf's `run/` recipe
- the pass check and the wrong-result signature

Do not include:

- raw `npusim` logs, decoded dumps, or instruction traces pasted into the file
- whole `kernel.cpp` or generated source
- a sweep of every shape and thread count ever run — only the rows that carry the claim
- pointers to experiment workspaces or study notes outside this library

The test: could an agent implement the schedule and check it from files inside this library alone, without opening a log or another repo? If yes, the evidence is sufficient. If the file needs a pasted log or an outside path to make the point, the entry is not yet distilled enough to add.

## Step 7 — no invented content

- No machine paths, home directories, or environment-specific locations.
- No paths outside this library (case folders, SV notes, experiment trees).
- No expected or estimated numbers written as measurements.
- No port to a language or mode the library does not hold.
- No stub that says "adapt another entry."

## Step 8 — register it

Update `README.md` and the read-first table in `AGENTS.md` if the entry adds a shelf or a study folder under `analyze/`. A new formula folder does not need a read-first change; its signature is found by matching.
