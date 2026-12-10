# Claim rules

What a sentence in an ST note must name.

A sentence that ranks two cells names both cells in full: formula, mode, language, target, shape, thread count, and the measure file. The two cells share the formula and the target. A sentence that ranks different formulas, or the same formula on different targets, names those differences and cites both measure files.

Bold marks the lower VF. The delta is defined in the sentence that introduces it. A counter that is zero on every row of a table is left out of that table.

A named table's columns are fixed (`visualization/tables.md`, "Fixed tables"). No extra column, no renamed header, no invented term such as "Term" or "Notes" without a defining bullet above the table. A derived number has its formula stated once, above the table.

## A clean note

- Prefer bullets over paragraphs. One fact per bullet. Keep prose short.
- **`ANALYSIS.md` sections 2 and 4 are bullets only** — concise and brief. No long prose blocks (`spine.md`).
- A table or a figure carries the result. The sentence or bullet next to it defines the terms and says what is in it. It does not argue.
- Every table is numbered with a caption outside the table: `**Table N. …**`.
- Every figure is numbered with a caption outside the image (`Figure N. …` in the note, image under that note's local `plots/`). Numbers live in the markdown caption, not inside the PNG title (PNG titles carry the clean name only).
- Layout, including a repeated label merged across its rows, is `visualization/tables.md`. A table or figure that is cited has a number and a caption. One that is not in the note is not cited.
- An **instruction** is an opcode in `instr.bin` inside the VF window. A **schedule** (load-4, dual-drain, …) is not an instruction (`spine.md`).
- The IPC number in a note is the issue rate: issues inside the VF window ÷ VF. A pipe issue rate restricts that count to one pipe. The figure uses the same count, one bin at a time (`visualization/instr-ipc.md`). How long an instruction stays busy is not part of either number.
- Instr IPC and Warp IPC follow `visualization/instr-ipc.md`: same opcode → same color; Instr IPC is one row per opcode (warp 0 on a SIMT `RVEC*` body); Warp IPC is one row per warp and is **SIMT `RVEC*` only**. SIMD and any other module use Instr IPC; Warp IPC is refused there. A VF body uses `--pipes RVEC` and leaves every other module out of the rows and out of the IPC line. `--omit` hides a named opcode from the rows and the bars and still counts it in that module's IPC line. Name the pipes and the omit list. Do not drop an opcode the user did not name. Do not omit the warp figure on a SIMT `RVEC*` body.
- Single-opcode Schedules are named **Schedule 1, Schedule 2, …** (`cce/techniques/single-opcode-burst.md`). Each SIMT Schedule that is reported gets a short text diagram of one warp issue, a rate table sweeping **128 / 256 / 512 / 1024**, and **one** chart set (Instr IPC + Warp IPC) at the note's **shared chart thread** (= the best thread from `Analysis.baseline.md` inside an ST study) — required. A SIMD burst gets Instr IPC only; Warp IPC is refused (`spine.md`). A matching registry row (`op-bursts.md` / `simd-op-bursts.md`) is cited, not re-run; the write-up still happens. Skeleton: `tilelang/techniques/single-opcode-rate.md`. Bodies are **CCE (`.asc`)** in an ST study, pure: target opcode + forced helpers only. Fused piece kernels are not the uarch study.
- The SIMT single-opcode study lives in **`<note-dir>/simt-uarch/simt-uarch.md`** (CCE cases only). The SIMD single-opcode study, when SIMD is in the study, lives in **`<note-dir>/simd-uarch/simd-uarch.md`** (full vector length, Instr IPC only). Both are written only when the theoretical model was asked for. `ANALYSIS.md` names each file that exists once — never as a section, never a paste of its tables. Rate tables without embedded charts = incomplete.
- The staged theoretical models are `simt-uarch/<case-name>-theoretical-simt.md` and, when SIMD is in the study, `simd-uarch/<case-name>-theoretical-simd.md`. Neither is a section inside `ANALYSIS.md`.

## Suggestions

The last numbered section may hold a short list of suggestions. A suggestion is one line tied to a table or a figure: which cells are shorter, where the IPC line falls, which counter is zero on every row. A suggestion does not crown a winner and does not tell the user what to conclude. There is no "X wins" sentence.

## Other rules

A sentence that says one spelling should be rewritten as another is a port. A port is a separate job, not a sentence in the note. This library does not hold port files yet; say the port is not held and stop.

A number the study measured is written in the note's own tables (`Analysis.baseline.md`, the uarch files, `ANALYSIS.md`) and points at its kept `logs/`. A number from a formula's cells is cited from that formula's `measure.md`, not restated. A number copied from another formula, or estimated without a run, is not written as if measured — an estimate is named as the model's number (`stage-model.md` §2), never as a result.

The note does not pick up a kernel body from a formula's `simt.md`. The note does not teach that formula's `analyze.md`. Both are cited by path, not reproduced.
