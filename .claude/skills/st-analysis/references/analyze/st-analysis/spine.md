# ST analysis spine

The section order of an ST note. It holds the order and what each section is for. It holds no case numbers.

A section that was not run is not invented. `procedure.md` says how to ask about a missing section.

The study gathers the measurements and draws the figures. It does not decide the result. The last numbered section is the head-to-head table and a short list of suggestions. The conclusion is the user's.

## Instruction vs schedule

An **instruction** (opcode) is a mnemonic that appears in the recorded `instr.bin` on veccore0 (`core == 0`, `sub == 1`), paired by PC and ID, **inside the VF window**. The start tick is the popped log and the completion tick is the instruction log. Both ticks count: the active length is `completion − start + 1`. Examples: `SIMT_LDS`, `SIMT_FMUL`, `RV_VMUL`. A SIMT or SIMD VF chart keeps the `RVEC*` modules only. Another module stays out of the rows and out of the IPC line. `--omit` hides a named opcode from the rows and the bars and still counts it in that module's IPC line (`visualization/instr-ipc.md`).

A **schedule** (technique / spelling) is how the program owns work and orders stages. Examples: load-ahead / load-4, dual-drain, keep, reload, paint, pack. Schedules are **not** instructions. Do not put a schedule name in a single-opcode / uarch section as if it were an opcode. Schedules live in §2 and in the schedule / thread tables of §4; opcodes live in the breakdown and the single-opcode study.

## Focus opcodes

Read the kernel flow of the baseline. Name each opcode that does the work, and what it does. That set is the focus. It is different for each case. Barriers, address adds, `END`, spills, and sync stay out of the uarch sections and out of the theoretical terms unless the kernel flow says that opcode is the work. `Analysis.baseline.md` lists the set for each of SIMT and SIMD that the study is running.

## The cells (do not confuse them)

| Name | What it is | Used for |
| --- | --- | --- |
| **Focus shape** | The shape named for the study | The baseline, the single-opcode studies, and the theoretical files |
| **Best thread** | The winner of the SIMT thread sweep in `Analysis.baseline.md` (128 / 256 / 512 / 1024 on the focus shape) | Every later SIMT chart, and `simt-uarch/<case-name>-theoretical-simt.md` |
| **Kept schedule** | The schedule the climb kept on that shape and thread | Operation breakdown, §5 IPC, roof, and `ANALYSIS.md` |

Single-opcode rate tables still sweep **128 / 256 / 512 / 1024**. Their figures use the baseline's best thread, one thread for every opcode. SIMD has no thread sweep. Outside an ST study, stock is usually **256**.

Do **not** pick the best thread from a later sweep. Do **not** pick a different chart thread per Schedule.

## Writing style (§2 and §4)

Sections **2** and **4** are written in **short bullets**, one fact per bullet. No long prose paragraphs. A table or figure carries the numbers; the bullets name what is in it. Same rule as `claims.md`.

## Working cell (progressive best)

The climb lives in the theoretical notes when those notes were asked for, and the kept result is what `ANALYSIS.md` publishes. On the focus shape, at the baseline's best thread:

1. Start from the baseline body.
2. A change that shortens the full-case window is kept, and the next try stays on that direction.
3. A change that does not shorten the window is discarded. The body returns to the previous best. The discarded try is written in the exploration section, with its diagram. Its source goes in the appendix. When there is no theoretical file, that section is `<note-dir>/exploration.md`.
4. **Operation breakdown** and **Running IPC (§5)** use the schedule that was kept. Name it in full next to those tables and figures.

`ANALYSIS.md` holds only the kept schedules. `Analysis.baseline.md` holds the first bodies and the SIMT thread sweep. A VMI surface, a PTO-DSL body, or a hand-written CCE body appears only when the user asked for it.

## Baseline

`Analysis.baseline.md` is the first file. It holds the formula match line (the name, or "no formula matched" plus the one-line math), the accepted SIMT body, the accepted SIMD body when SIMD is in the study, the focus opcodes taken from each kernel flow, and the SIMT thread sweep on the focus shape. Bold the best thread. Bullets. One short core per body.

## 1. Test-case design

The formula, in the symbols the rest of the note uses. Name each symbol. Define the rates here, before any table: what one element is, what VF is, and what el/cyc divides by VF. If the note also uses a second rate, such as products per cycle, define that here too.

State the case set, the **focus shape**, and the **best thread** from `Analysis.baseline.md`. One sweep holds one axis and varies the other. Thread counts are **powers of 2 only**. The focus shape is the shape the baseline, the uarch notes, and the theoretical notes use.

## 2. Layout and schedule

**Bullets only.** One subsection per spelling that was run. Each subsection:

- who owns the work
- a short sketch of the loop (fenced text is fine)
- what happens when the tile does not fit: slabs, a shorter walk, or idle lanes

One short bullet block per spelling that was run (SIMT schedules, SIMD paint / pack / …, or mode layouts).

## 3. SIMD performance

The SIMD grid for the sweeps named in section 1. A counter that is zero on every row is left out of the table. The caption names the sweep.

## 4. SIMT performance

**Bullets only** around every table. This section is the kept SIMT schedule, at the best thread from `Analysis.baseline.md`. The thread sweep is not repeated here.

1. **The kept schedule.** The spelling from section 2 that the climb kept, on the shapes from section 1. Bold the lower VF where two rows are compared.
2. **Operation breakdown.** On that schedule and the best thread. Whole-kernel rate, then each **focus opcode**: its issue count and its **active cycles** — issue tick from the popped log, completion tick from the instruction log, merged across warps so an overlap is counted once (the general rule, `tilelang/techniques/single-opcode-rate.md`). For each opcode the table shows the **actual** el/cycle or B/cycle that schedule moved or produced on that opcode — loads and stores in bytes, computes in elements; a schedule that moves the tile twice counts twice the tile bytes, not the theoretical payload. Column meanings: `visualization/tables.md` ("Fixed tables"). Not schedule names. The optional roof, when asked, is one table here: each opcode's case rate against its line at that thread count, and the slowest pipe against the measured VF (`tilelang/techniques/roof-model.md`).

   **Justify the breakdown, do not just report it.** Before the table stands, check it against what the focus shape and the kept schedule must issue, and write the check as one bullet under the table:
   - **Issue counts** — for each focus opcode, issues ≈ work ÷ (elements or bytes per issue at that lane width). A count far from that estimate is explained: spills, a rematerialized convert, guard/edge issues, or a schedule that loads the tile twice.
   - **Coverage** — the sum of per-opcode busy-union time covers the window: no focus opcode missing from the table, and any large unexplained idle stretch named (an I-cache piece is named with its cut, `tilelang/techniques/i-cache-stall.md`).
   - **Rates** — every case rate sits at or below its line (the roof table's Case rate vs Line; the same rule as stage-model's Effective ≤ Expected). One above is a work-count mistake or a stale line — fix or investigate before the note stands (`stage-model.md`, consistency rule).
   An opcode that cannot be justified is investigated, not published.

A tile that does not fit in one launch is split into slabs. VF is the sum of those launches. That sum is not an I-cache split.

§4 has two parts: the kept schedule, then the operation breakdown. There is no further part. The roof, when asked, is a table inside the breakdown.

Single-opcode studies and theoretical files are written only when the user asked for the theoretical model. `ANALYSIS.md` names each file that exists once (intro or appendix) and never pastes it in as a section.

| In the study | Single-opcode study | Theoretical model |
| --- | --- | --- |
| SIMT | `simt-uarch/simt-uarch.md` | `simt-uarch/<case-name>-theoretical-simt.md` |
| SIMD | `simd-uarch/simd-uarch.md` | `simd-uarch/<case-name>-theoretical-simd.md` |

A mode that is not in the study does not get a folder. Method and section order for both theoretical files: `tilelang/techniques/stage-model.md`.

A counter that is zero on every row is left out.

## 5. Running IPC

Two numbers, and they are not the same thing.

- **Issue rate** is the table number. Count every instruction issued inside the VF window and divide by VF. On SIMT that count is every warp. On SIMD it is every issue. A **pipe issue rate** is the same count restricted to one pipe: `RVECEX` is the execute-pipe rate, and `RVEC*`, `MTE2`, or `MTE*` is the same formula on that prefix. How long an instruction stays busy does not change either number.
- **The figure** is that same count drawn across the window. A bin of 20 holds the issues whose start tick falls in the bin, divided by 20. A bar still runs from the issue tick to the completion tick so the order is visible. The height of the line does not grow because the bar is long.

The note table carries the issue rate. The figure is the same count over time. Do not quote one as the other.

Figures for the **kept schedule** (and one subsection per mode that was drawn on that cell). The SIMD figure runs the **same input shape** as the SIMT cell, so the two lines compare like with like. Draw with `visualization/instr-ipc.md`: Instr IPC (warp 0) and Warp IPC (all warps) for a SIMT `RVEC*` body; Instr IPC only for SIMD (`--kind simd`) and for any other module. Warp IPC is refused outside SIMT `RVEC*`. A VF / SIMT / SIMD body chart uses `--pipes RVEC`. No opcode is omitted unless the user named it (`--omit`). An omitted opcode leaves the rows and stays in the module IPC line. Say the pipes and the omit list in the note. Bins of 20. Same opcode → same color. An I-cache split is several equal pieces: chart any one (`--vf N`, `tilelang/techniques/i-cache-stall.md`). A tile split into slabs still sums its launches (§4).

## 6. Hand-written

Offered in ask-first (`procedure.md`) with three answers: the user gives a hand-written CCE body, the agent drafts one (shown for accept/reject before it runs), or the user skips it. Present only the answer that was chosen. Prefer the **focus shape** and the **best thread from `Analysis.baseline.md`**. The table is VF, el/cyc, the second rate, and IPC. Bold the lower VF. Same-window figures for both traces.

## 7. Head-to-head

One row per shape from the case set. Bold the lower VF. Define the delta and the ratio in the bullet under the table.

Two optional pieces under the same table, both drawn only when both modes are in the study:

- **Instruction census.** One row per role (load, convert, compute, store), columns per mode: size, the opcode, and the issue count. Size is the unique volume; count is the dump issues (per warp on SIMT, all-vector on SIMD). It shows *why* one mode's VF is shorter: fewer issues, wider issues, or a different opcode mix.
- **Ratio figure.** One line per shape, the SIMT VF over the SIMD VF, from the table above. It shows whether the gap holds as the shape grows. Method and tool: `visualization/ratio-chart.md` (`tools/ratio-chart.py`, from the copied `tools/`).

Then a short list of suggestions. A suggestion is one line tied to a table or a figure. No "X wins" sentence. The conclusion is the user's.

## Uarch notes

One folder per mode that is in the study, and only when the theoretical model was asked for. The single-opcode file and that mode's theoretical file live in the same folder. Kernel IPC figures for §5 stay in `<note-dir>/plots/`.

### `simt-uarch/simt-uarch.md`

Single-opcode rates for the SIMT focus opcodes, run as CCE (`.asc`) bodies. Same dtype as the case. A wider spelling of that dtype is allowed. Rate tables sweep 128 / 256 / 512 / 1024. Figures use the best thread from `Analysis.baseline.md`. **Lines come from the SIMT registry** (`cce/techniques/op-bursts.md`): a matching row is cited, not re-run; only an opcode with no matching row is climbed here (`procedure.md`, "One source for a line").

1. Case config — opcode, dtype, bytes or elements per warp issue, active cycles. Name the shared chart thread once.
2. One section per opcode. Each Schedule that is reported has a text diagram of one warp issue, a rate table at **128 / 256 / 512 / 1024**, and Instr IPC plus Warp IPC at the shared chart thread. A cited row carries the registry's number and the body path; a climbed row carries its own.
3. Conclusion — the line each operator contributes to the SIMT theoretical note.

### `simd-uarch/simd-uarch.md`

Single-opcode rates for the SIMD focus opcodes, on one vector pipe, at the full vector length. No thread sweep. Instr IPC only. Warp IPC is refused. **Lines come from the SIMD registry** (`cce/techniques/simd-op-bursts.md`): a matching row — opcode, dtype, pop pattern, vector length — is cited, not re-run; only an opcode with no matching row is climbed here.

1. Case config — opcode, dtype, bytes or elements per issue, latency.
2. One section per opcode. How the opcode pops, its latency, and the cycle term `ceil(issues / popped per cycle) + latency − 1`. One Instr IPC figure. A cited row carries the registry's number and the body path; a climbed row carries its own.
3. Conclusion — the pop rate and latency each operator contributes to the SIMD theoretical note.

### Theoretical files

`<case-name>-theoretical-simt.md` and `<case-name>-theoretical-simd.md` use the heading order in `tilelang/techniques/stage-model.md`. The SIMT file sums work divided by the pure lines. The SIMD file uses the pop-and-latency terms: the longest term is the overlap bound, and the terms added are the serial bound. SIMD schedules are pure TileLang `T.simd`. Each SIMD schedule carries an illustration, a per-instruction table, and Instr IPC. It does not carry Warp IPC.

## Appendix

How to recreate every table and figure. The command, the case directory, and which run is which table. The toolchain answer: the TileLang checkout for SIMT, the checkout for SIMD, whether each was rebuilt, and whether PTOAS is used. Source for a schedule that was not kept is listed here and is not part of `ANALYSIS.md`.

### Folder layout

```text
<note-dir>/
  Analysis.baseline.md                     # match line, first bodies, focus opcodes, SIMT thread sweep
  ANALYSIS.md                              # kept schedules only
  flow-note.md                             # step log; a resumed session starts here
  exploration.md                           # discarded tries, only when there is no theoretical file
  simt-uarch/                              # only if the theoretical model was asked for
    simt-uarch.md
    <case-name>-theoretical-simt.md
    plots/
  simd-uarch/                              # only if SIMD is in the study and theory was asked for
    simd-uarch.md
    <case-name>-theoretical-simd.md
    plots/
  runs/
    <kind>-<shape>-t<threads>/
      kernel.so
      kernel.cpp
      npusim/                  # working area — the recorder's full output
      logs/                    # record — the kept veccore0 files (below)
  plots/                       # kernel IPC figures for ANALYSIS §5
```

`kind` is the **schedule** name; when the modes ran as two agents and a `kind` would collide across modes, the suffix `-simt` / `-simd` names the mode (`other-mode.md`). The thread count stays in the directory name. A table row points at one directory. A figure points at one file under `plots/`.

### Kept logs

The recorder writes dumps for every core and subcore; the study reads only **veccore0** (`core == 0`, `sub == 1`). After a run, keep three files into that run's `logs/`:

```text
runs/<kind>-<shape>-t<threads>/logs/
  core0.veccore0.instr_popped_log.dump   # start ticks
  core0.veccore0.instr_log.dump          # completion ticks
  instr.bin                              # both flags, read by the chart tool
```

The rest of `npusim/` is the working area. It is disposable once `logs/` holds the three files; deleting it is the user's call, never automatic. A multi-launch run (a slab split, I-cache pieces) keeps one `logs/` per launch: `logs-vf0/`, `logs-vf1/`, … and the note names which index each figure used. Kept logs are part of the record — they are saved, not ignored. Every table row or figure the note quotes points at its `logs/` directory, so any number can be re-checked without rerunning.
