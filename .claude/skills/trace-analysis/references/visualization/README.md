# visualization

Plot methods. A method reads a trace and draws one figure. The trace format is the same for TileLang, CCE, and any later language: one instruction stream, each instruction paired by PC and ID.

The language shelf does not get its own copy of a plot. The analyzer calls a method here after a run. The only parameter that changes with the mode is which opcode bounds the window: `VF` on SIMD, `VF_SIMT` on SIMT. A figure file goes in the `plots/` folder that `analyze/st-analysis/spine.md` names, next to the note.

## Methods

- `instr-ipc.md` — Instr IPC, optional focus panels and pipe panels, and Warp IPC. Warp IPC is SIMT `RVEC*` only; SIMD and any other module use Instr IPC. A VF body uses `--pipes RVEC`. `--omit` hides a named opcode from the rows and keeps it in the dark line. `--origin first` re-zeros the x-axis to the first kept issue (drops a front stall). In-row line off unless `--line`. Drawn with `tools/instr-ipc-plot.py`.
- `ratio-chart.md` — the SIMT/SIMD head-to-head figure of `analyze/st-analysis/spine.md` §7: one line per shape, y = SIMT VF / SIMD VF, drawn with `tools/ratio-chart.py`.
- `tables.md` — how a table is written: captions, a dropped all-zero column, the lower VF in bold, and a repeated label merged into one cell.

VF numbers are always the VF marker window (`completion − start + 1` of the window opcode); `--origin first` only shifts the drawn picture (`analyze/st-analysis/terms.md`, "VF windows").
