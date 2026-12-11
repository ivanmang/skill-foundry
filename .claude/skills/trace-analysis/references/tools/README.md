# tools

Programs that read a recorded trace and produce numbers. They are the library-owned implementations of the reading half of the measuring methods: a technique file teaches the method, a tool here computes it. `tilelang/run/ascend.md` holds the mechanism of a launch; this shelf holds the mechanism of the trace reading that comes after.

The trace format is the same for TileLang, CCE, and any later language, so one tool serves every shelf. A method that names a tool may be used without the tool; an agent may pair the logs by hand. The tool exists so the numbers do not depend on that care.

## The rule

Every tool here implements exactly one method file, named in its header. A tool is never cited instead of its method. To learn what busy cycles are and why the span double counts, read the method; to compute them, run the tool.

## Using a tool

- A tool takes the trace files as arguments. It holds no machine paths and no case shapes; every parameter that changes between launches is an argument.
- **Run a copy, never the shelf.** A study never executes and never edits a tool in place under this library. Copy the needed files (the tool, its `tools/instr-ipc/` tree when charts are drawn, and the method file it implements) into the case work directory and run them there. The library stays byte-identical during a study. Improvements found while working go back through `analyze/st-analysis/procedure.md`, "Report back to the library" — offered, accepted, then edited here.
- The recorder writes two dumps per core: **`*.instr_popped_log.dump`** holds each instruction's **start** (issue) tick, and **`*.instr_log.dump`** holds its **completion** tick. A tool that pairs start and completion (`op-busy-cycles.py`) takes both as arguments, in that order, even when the recorder wrote them into one file (pass that file twice), and refuses to run on one argument alone. The chart tool reads one `instr.bin` that already holds both flags.
- A tool prints what it assumed, so a wrong pairing is visible in the output, not buried in the code.

## Files

- `op-busy-cycles.py` — pairs the popped log (starts) and the instruction log (completions) by PC and ID, and reports span, busy union (inclusive windows, overlap counted once), and per-instruction active time for one opcode. Implements `tilelang/techniques/single-opcode-rate.md`.
- `op-act-by-pc.py` — the same pairing, split **per program counter**: one row per PC with its issue count, active-time percentiles, and the busy union of that PC's windows, so a spelling that issues the opcode through two code paths shows which path owns the time. The whole-opcode busy time is still `op-busy-cycles.py`'s answer; per-PC unions summed double count overlapping PCs. `--vf N` limits to one VF window. Breakdown reading rules: `analyze/st-analysis/spine.md` §4.
- `ratio-chart.py` — the §7 head-to-head figure: one line per shape, y = SIMT VF / SIMD VF over the sweep axis, winner regions above and below the 1.0 line. Reads the VF pairs from a small JSON written by the study. Implements `visualization/ratio-chart.md`. Needs `cairosvg` on the plotting python.
- `instr-ipc-plot.py` — Instr IPC, focus panels, or Warp IPC. Warp IPC is SIMT `--pipes RVEC` only; SIMD and any other module use Instr IPC. The warp count is `--warps`, or the most common issue count; a shorter opcode leaves the later warps empty and the tool says so. `--omit` hides named opcodes from the rows and the bars; those issues stay in the dark IPC line. `--origin first` re-zeros the drawn x-axis to the first kept issue (a viewing shift; the VF window itself is unchanged). The IPC line counts issues (the start tick only), not how long an instruction stays busy. Implements `visualization/instr-ipc.md`. Needs `node` and, once, `npm install` in `tools/instr-ipc/`.
