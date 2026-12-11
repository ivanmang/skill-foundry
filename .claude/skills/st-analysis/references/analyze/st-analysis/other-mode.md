# SIMT and SIMD

Which of the two the study runs. A draft is shown before it is compiled. It is not run until the user accepts it.

## What was given

- **Both SIMT and SIMD.** Use those bodies as the baselines. Do not draft a third spelling unless the user asked for one.
- **Only SIMT, or only SIMD.** Ask whether to write the other as a baseline. Yes: write it, show it, and continue with both after the user accepts it. No: continue with the one they gave.
- **Neither** (pseudocode, or a description of the math). Write both a plain TileLang SIMT body and a plain TileLang SIMD body (`T.simd`, full vector length, no VMI). Show both. Continue only after the user accepts them.

## When a draft is possible

The draft keeps the user's math. It changes only who owns the work.

- **SIMT from a SIMD body.** The SIMD body reduces or maps along an axis. Give one warp 32 lanes on that axis. Lane `t` reads element `t`. A warp reduction finishes a group of 32. If the axis is longer than 32, the lane walks in steps of 32. The reference shape is `tilelang/formulas/dot-product/simt.md`.
- **SIMD from a SIMT body.** The SIMT body is one lane on one element. Pack 64 of those elements into one vector instruction. The reference shape is the SIMD subsection of an ST note: one instruction covers 64 values, then the same math the lane was doing.

Read a formula's `simt.md` only when the user's math matches that formula's signature. An unmatched program is drafted from the user's own loops. For the shape of the language, TileLang may open `tilelang/examples/` and CCE may open `cce/examples/`. An example is not a formula, and it is not used when its ownership does not fit.

## When a draft is not possible

Say so, and run the body they gave.

- The missing spelling would change the math. A per-column scale is not a draft of a tile-wide scale.
- The schedule in a formula file does not fit this program. Load-ahead applies only when the user reduces a group of 32 and then reuses the loaded value. Do not offer it for a different math.
- The body needs a hand-written instruction stream. That is a CCE body, `cce/formulas/dot-product/simt.md`, and only when the user asked for a hand-written body.

## After the user accepts

Run the accepted bodies on the same shapes. The SIMT baseline also sweeps threads. The comparison is the head-to-head in `spine.md`. A draft that fails the user's check is reported and not entered as a formula.

## One agent per mode

After both baselines are accepted in `Analysis.baseline.md`, the two modes may split onto two agents — one SIMT, one SIMD — and run side by side. The split works because the library keeps the shared state out of the modes:

| Shared (one owner, agreed before the split) | Per-mode (each agent owns its own) |
| --- | --- |
| `Analysis.baseline.md` — match line, both baselines, focus shape, best thread | the mode's climb tries and its kept body |
| `ANALYSIS.md` — written after the modes rejoin | the mode's `runs/` directories and `logs/` |
| `flow-note.md` — the shared step log; each agent appends its own blocks prefixed `SIMT:` / `SIMD:` | `runs/<kind>-<shape>-t<threads>/` — a `kind` that collides is suffixed `-simt` / `-simd` |
| the head-to-head, the instruction census, §7 | the mode's uarch study and its theoretical file |

**The modes do not write each other's files.** A SIMT agent never edits anything under `simd-uarch/`, and the reverse. The climb budget (ask-first item 10) is per mode; each agent reports its own check-ins.

**What the modes share on the cell:** the focus shape and the SIMT best thread are fixed by `Analysis.baseline.md` and never re-picked; the SIMD §5 figure runs the same input shape as the SIMT kept cell (`spine.md`), so the SIMD agent waits for the SIMT kept cell to be named before drawing that one figure — or leaves it to the rejoin.

### Rejoin

Both agents report back to one session. The rejoin, in order:

1. Read both `flow-note.md` mode streams; each mode's last block must be `ok` or a recorded stop.
2. Confirm both modes' kept cells use the same focus shape and, for the SIMT side, the baseline best thread.
3. Draw the shared §5 figures on the kept cells (the SIMD figure on the SIMT cell's input shape).
4. Write `ANALYSIS.md` — kept schedules from both modes, the head-to-head, the census — and run the done checklist.

### Folder independence

`simt-uarch/` and `simd-uarch/` are **self-sufficient**: each holds its own single-op study, its own theoretical file, and its own `plots/`, cites only the registry for its mode, and can be read without the other folder or without `ANALYSIS.md`. A mode that is not in the study has no folder. What the folders do **not** hold: the baselines (in `Analysis.baseline.md`), the head-to-head (§7 of `ANALYSIS.md`), and the kept-log runs (under `runs/`). An I-cache cut agreed with the user is shared knowledge — record it in `flow-note.md` so both modes cut the same way.
