# techniques

A technique is a way of measuring or reasoning that is not tied to one formula. It is applicable to many shapes and formulas. A technique file teaches the method; it does not hold one formula's numbers.

This is different from `cce/formulas/{f}/analyze.md`, which says how to run and read one specific formula. A technique is the general skill; an `analyze.md` may cite one.

## What belongs here

- Single-opcode microbenchmarks that drive one opcode to its best rate — packing, bursts, window purity, and what limits each.
- Counter-reading conventions that apply across formulas.

Shared stall diagnostics that also hit CCE bodies live under `tilelang/techniques/` (path = shared ST technique shelf, not “TileLang only”).

## Adding or updating a playbook row

The lookup is the first step of the study's single-opcode stage, before any `.asc` is written — **for both modes**: the SIMT table in `op-bursts.md` and the SIMD table in `simd-op-bursts.md`. At the end of the study, "Report back to the library" offers what was learned. The decision is made against the registry for the mode that was measured:

| This run vs the registry | Action |
| --- | --- |
| New opcode, or a variant (dtype, width) the table does not hold | **Add a row.** New folder `cce/examples/{op}/`, playbook section, registry row. |
| Same variant, a thread cell the row does not hold | **Extend the row.** Add the cell to that row's sweep. Not a second row. |
| Same cell, **faster**, and the consistency rule is clean | **Replace.** Update the row's line, body path, and environment. The old number is gone, not kept beside the new one. |
| Same cell, **slower**, same toolchain | **Stop. Do not add.** Investigate first — see below. |
| Same cell, same number within noise | **Cite.** Nothing is added. The row already holds it. |
| Different toolchain | **Not comparable.** Re-run the ladder on the new toolchain and update the rows it touches. Never put two toolchains' numbers in one table. |

### Same cell, slower — stop and investigate

A slower number on a config the registry already holds is a discrepancy, not a new fact. Do not write it. Do not silently keep the old row either. Work out which of these is true:

1. **The new run is impure.** Cross-op contamination in the window, spills, a store-all sink, warp stagger — check purity first (`single-opcode-burst.md`). Most slower numbers are this. Fix the harness, re-measure, and if it now matches the row, discard the attempt.
2. **The harness differs.** Different fixed-`N`, different work-per-thread, a different index shape. The registry cell names its harness. Match it or name the difference.
3. **The row is stale or polluted.** The recorded line was a lower bound, or the toolchain moved. Re-run the ladder properly. If the slower number survives a pure, matched re-run, **update the row** — the registry was wrong, and the correction is the valuable result. Say what changed.
4. **Neither reproduces.** The difference does not resolve. Record both numbers in the registry row, name the discrepancy and the two conditions, and ask the user. Do not pick one silently.

The row is only edited when the cause is known. An edit without a cause is how a registry stops being trusted.

### What an add must carry

Every add or update delivers all of these, or it is not done:

- the purity check and the burst ladder were climbed to a plateau (`single-opcode-burst.md`) — the number is a pushed line, not a first attempt
- the rate table: every thread cell that was measured, harness named (fixed-`N` or fixed work/thread)
- the winning **Schedule** spelling and the spelling to refuse, as short code
- the runnable body at `cce/examples/{op}/`, lengths and thread count as arguments
- the registry row: opcode, dtype, width, thread cell, line, toolchain (`op-bursts.md`, "Environment of a line")
- the **how to take advantage** note: when this variant wins, when the narrow or wide alternative wins, and the limit that ends the climb. A row without that note is a number, not a playbook.

### The post-add sweep (required)

An add or update is not finished when the row is written. Leftovers from the older version are how the next reader gets confused: a number that no row cites, a README that still advertises a line the registry dropped, a body the tables no longer name. After every add, replace, extend, or park, sweep the library:

1. **Contradictions** — search the library for the old number and the new one. Two live numbers for one cell means the decision table was skipped; resolve it (replace, merge, or park) before finishing.
2. **Dead values** — a number that appears only in prose, pointed at by no row and no body, is either promoted into a row or deleted. It does not linger.
3. **Loose links** — every path a file names exists (`cce/examples/{op}/…`, cross-file references). A row whose body is gone is removed or re-pointed, not left.
4. **Stale advertising** — folder READMEs, shelf READMEs, and the `Files` list here name the same rows the registry holds. Add a row → update them in the same edit. Remove a row → remove its advertisement. A README that sells a line the registry does not hold is a loose end.
5. **Unverified data** — a parked or disputed measurement stays only where it is marked unverified and not-in-registry, with the reason written next to it (see `cce/examples/lds/README.md`, WPT=96, for the shape).

The sweep is part of the edit, not a later cleanup. An add that fails it is not done.

## Adding a new opcode's playbook

The library does not hold every opcode, and a new case will meet opcodes with no playbook here. When one is climbed in a case, it is offered to the library at the end of the study (`analyze/st-analysis/procedure.md`, "Report back to the library"), and the add follows the decision table and the delivery list above. Two structural rules sit on top:

- **A dtype is a different row, not a footnote.** The methodology that wins for fp16 (pack two halves into one 32-bit lane) is not the methodology that wins for fp32 (scalar or size-scaled). Each dtype gets its own Schedule, its own line, and its own registry row. Width variants (scalar, packed, 64-bit lane) are also separate rows. The playbook says which row to pick: match the opcode, then the dtype, then the width.
- One folder per opcode under `cce/examples/{op}/`. One Schedule per body, named **Schedule 1, Schedule 2, …** (`single-opcode-burst.md` naming).

## Files

- `single-opcode-burst.md` — the CCE ladder: purity (target + forced helpers only), coalesced layout, fixed work/thread or fixed-`N`, burst isolation, packing, window purity; Schedule naming; note layout (diagram → rate sweep 128…1024 → one chart set @ shared chart thread → comparison); ST study chart thread = the best thread from `Analysis.baseline.md`; the limits (issue spacing, address adds, spills, warp stagger, I-stream holes).
- `op-bursts.md` — the SIMT registry: per operator (LDS, F2F, FFMA, STS, FMNMX, FDIV, FMUL), the Schedule that won, the refusal, the measured constants; points at runnable bodies under `cce/examples/{lds,f2f,ffma,sts,fmnmx,fdiv,fmul}/`.
- `simd-op-bursts.md` — the SIMD registry: per vector opcode (VLD, VSTI, VCVT, VADD, VMUL, VMULA), pop rate, latency, capacity line; points at `cce/examples/simd/pure-burst.asc`. A SIMT row and a SIMD row are different rows and are never compared.

## Also open for CCE bodies

- `tilelang/techniques/i-cache-stall.md` — long all-warp 0-IPC hole on a CCE or TileLang VF. The instruction stream does not fit; split the repeated body into equal pieces and measure any one piece. A post-`END` blank outside the opcode busy union stays on that single VF.
