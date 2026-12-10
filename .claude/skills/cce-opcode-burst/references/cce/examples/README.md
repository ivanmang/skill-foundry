# CCE examples

Reference bodies. They are not formulas and they are not measured rows. Open one only when a hand-written draft needs the shape of a `__simt_vf__` body, or when a single-op Schedule needs a runnable CCE skeleton.

## When to open

- The formula is a dot product and `cce/formulas/dot-product/simt.md` already has the spelling: use that file.
- The user asked for a CCE version of a different program: open `simt-vf.md` for the language shape, then write their math into it. Show the draft before compiling.
- A case needs a known SIMT opcode's best Schedule: open `cce/examples/{lds,f2f,ffma,sts,fmnmx,fdiv,fmul}/` and compile with the params in that folder's README. Playbook: `cce/techniques/op-bursts.md`.
- A case needs a known SIMD opcode's line: open `cce/examples/simd/` and the registry `cce/techniques/simd-op-bursts.md`. A SIMT row and a SIMD row are different rows.
- A case needs a reusable schedule body (stage order or layout, not one opcode): open `techniques/schedules/INDEX.md`, then the matching `{id}.md`. A runnable CCE body for that id lives at `cce/examples/schedules/{id}.asc` and is added only by `techniques/schedules/ADDING.md`.

## When not to open

- Do not use this folder for a TileLang `T.SimtVF` body.
- Do not treat a full-kernel example (`simt-vf.md`) as a measured Schedule for a formula it does not compute.
- Do not treat a single-op Schedule as a fused-kernel rate; re-read the playbook's Limit line.

## Files

| Path | What it shows |
| --- | --- |
| `simt-vf.md` | Lane `t` on element `t`, a warp reduction, lane 0 stores |
| `lds/` | LDS pack Schedules 1–4 (**81.11** @256) + size-scaled fp32 peak (**97.72** @1024); pure checksum sink |
| `f2f/` | F2F Schedules 1–4 (write = Schedule 4, **107.79 @256t only**; barriers measured load-bearing) |
| `ffma/` | FFMA Schedules 1–3 (write = Schedule 3; microbench lower bound) |
| `sts/` | STS Schedule 1 (write; ~92–100 B/cyc with mild warp scaling) |
| `fmnmx/` | FMNMX Schedules 1–2 (write = Schedule 2 drained preload, **19.07 @512**) |
| `fdiv/` | FDIV Schedules 1–2 (write = Schedule 2 drained preload, **27.63 @512**) |
| `fmul/` | FMUL Schedules 1–2 (write = Schedule 2 drained preload, **41.37 @512**; `v*v` is FFMA, not FMUL) |
| `simd/` | SIMD pure bursts, one opcode per build (`pure-burst.asc`, `-DOP/-DDTYPE/-DNVEC`); registry `cce/techniques/simd-op-bursts.md`; a TileLang-body pure-op loop reference lives in that folder's README |

How to compile any of these is `cce/run/ascend.md`. A full-kernel language shape (not a single-op Schedule) is `simt-vf.md`.
