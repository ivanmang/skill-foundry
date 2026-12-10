# TileLang examples

Reference bodies. They are not formulas and they are not measured rows. Open one only when a draft needs a shape the formula shelf does not already give.

## When to open

- The user's math matches a formula: use that formula's `simt.md`. Do not open an example instead.
- The user's math matches none, and you are drafting the missing SIMT or SIMD body: open the example whose shape fits the ownership, then adapt it to their math.
- You are writing a single-opcode launch: open `contiguous-load.md`.
- The study is choosing a schedule and `techniques/schedules/INDEX.md` named a row with a runnable body: open the listed `schedules/{id}.py` after that row's `{id}.md`.

## When not to open

- Do not treat an example as the schedule for a named formula.
- Do not copy an example whose ownership does not fit. A contiguous load is not a group-of-32 schedule.

## Files

| File | What it shows |
| --- | --- |
| `contiguous-load.md` | One warp, lane `t` on element `t`, and the stride that puts lanes far apart |
| `schedules/warp-reduce-max.py` | Body of `techniques/schedules/warp-reduce-max.md`: one warp owns a ≤32-wide group, the scale is the warp's own collective max, kept in registers |

For **stage schedules** (serial, strip pipeline, prefetch, multi-acc) — not address shape alone — use `techniques/schedules/INDEX.md` when the class has a row, otherwise `tilelang/techniques/schedule-patterns.md`. A new runnable schedule body is added at `tilelang/examples/schedules/{id}.py` by `techniques/schedules/ADDING.md`, and listed in the table below in that same edit.

Compile and launch with `tilelang/run/ascend.md`.
