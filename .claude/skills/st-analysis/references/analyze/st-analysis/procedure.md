# ST analysis

The steps for one ST note. The section order is `spine.md`. This file holds no schedule and no numbers.

The user may give TileLang, CCE, PTO-DSL, or pseudocode. A missing formula is not a stop. Which of SIMT and SIMD runs is `other-mode.md`.

The study gathers the measurements and draws the figures. It ends at the head-to-head table and a short list of suggestions. The conclusion is the user's.

Read `spine.md` before writing. It defines **instruction vs schedule**, **§2/§4 bullet style**, the **focus shape / best thread / kept schedule**, and where theory and uarch notes live.

## Ask first

Ask every question in this list before any compile or launch, except **pieces** (item 5). One message for the rest. Shapes and the focus shape (item 4) are asked with that first message — the baseline needs them. Pieces are asked after `Analysis.baseline.md` once the focus opcodes are known. Two more later questions are allowed: a draft check, and an I-cache cut question — only when a schedule window shows the all-warp hole and item 11 was not pre-answered. Do not start a run and then ask anything else.

Read the program before the questions. Note whether it is `T.SimtVF`, `T.SimdVF`, or both. Read the signatures in `tilelang/formulas/*/formula.md`.

- One signature matches: that formula's shelf is a **candidate**, not a requirement. Use its spellings or its sweep pattern only where they are profitable for this case; use nothing when they are not. The note does not announce the formula — a used spelling and a better window are the whole point.
- None match: say so in one line, name the math you see, and continue with their program. Do not stop. Do not invent a formula name.
- Two match: that is the one question that stops the list. Ask which formula, then ask the rest.

**The match is recorded either way.** `Analysis.baseline.md` carries one line: the formula matched (name), or "no formula matched" plus the one-line math. The match line is written *before* the baselines are built — that is what makes the shelf visible to the next reader, and what makes a missed match findable later. A baseline written without that line is incomplete (`spine.md`).

Then ask, together:

1. **Toolchains.** Ask before any compile.
   - **Backend.** Ascend or PTO, once for SIMT and once for SIMD. The same for both, or different. Their choice.
   - **Already built.** TileLang: is `build/lib/libtilelang.so` already in the checkout they named? PTOAS: is `ptoas` already on `PATH`? A study that never launches PTO-DSL does not need PTOAS.
   - **Not built.** Follow `tilelang/run/build.md`. Do not rebuild a library they already have unless they ask. Two checkouts are not mixed in one launch.
   - Write the answer in the note appendix: the backend and checkout for SIMT, the backend and checkout for SIMD, whether each library was already built or built for this study, and whether PTOAS is used.
2. **SIMT and SIMD.** Follow `other-mode.md`. Both given: use them. One given: ask whether to write the other baseline. Neither given: write both, show them, and wait for acceptance.
3. **Hand-written.** Three answers: they already have a hand-written CCE body; the agent drafts one; or they skip it. A draft is shown for accept/reject before it runs. That is section 6 of the note. If the math is a dot product, the spelling is `cce/formulas/dot-product/simt.md`. Otherwise the language shape is `cce/examples/simt-vf.md`, and the draft is their math written into that shape. The compile is `cce/run/ascend.md`.
4. **Shapes.** Propose a shape set from the code. The user accepts it or names their own, and names the **focus shape**. SIMT threads are the powers of 2 **128 / 256 / 512 / 1024**. A short back-and-forth is allowed. Asked with the first message — before the baseline. The best SIMT thread is the winner of the baseline sweep on the focus shape, recorded in `Analysis.baseline.md`. Later single-opcode charts and the SIMT theoretical file use that thread.
5. **Pieces that might apply.** **Deferred** — asked after the baseline, once the focus opcodes are known. Name at most the pieces that fit, one line each and why, and ask which to run.
   - Their math matches a formula: the spellings in that formula's `simt.md` are candidates. Offer only the ones that compute the same math.
   - A value is loaded and then used again: keeping it in a register for the second pass is a candidate. Load-ahead is a candidate only when a group of 32 is reduced and the loaded value is reused.
   - Nothing fits: say that, and do not propose a schedule from an unmatched formula.
   - A reusable stage order or layout: read `techniques/schedules/INDEX.md` and follow "How a row is used". Offer a row only when its SIMT or SIMD mark matches the body being written, its match fits the focus opcodes, its reject does not, and its Background names a gain for this kernel. Try one piece at a time. Try one direction at a time. Keep a change only when the full-case window gets shorter, and discard it when it does not. A class with no row yet is offered from `tilelang/techniques/schedule-patterns.md` only when that file already names it.
6. **Kept logs.** One question for the whole study: after each run, keep only the three veccore0 files into that run's `logs/` (default), or keep everything `npusim/` writes. The default covers the ST study; name the exception now if any run needs more. (`spine.md` appendix.)
7. **Theoretical model.** Yes or no. Yes: run the single-opcode studies, then write `simt-uarch/<case-name>-theoretical-simt.md` and, when SIMD is in the study, `simd-uarch/<case-name>-theoretical-simd.md`. The SIMT file uses the best thread from `Analysis.baseline.md` and the single-opcode lines. No: skip the single-opcode studies and both theoretical files. Method and section order: `tilelang/techniques/stage-model.md`. I-cache gap: `tilelang/techniques/i-cache-stall.md`.
8. **Roof.** Whether to add the simple roof on the kept schedule (focus shape, baseline best thread): each opcode's case rate against its line, slowest pipe vs measured VF. Method: `tilelang/techniques/roof-model.md`. If declined, skip the roof.
9. **Anything else.** Shape to leave out, a number they trust, a bug, naming, or a time limit. A VMI surface or a PTO-DSL body is added only when named here. The default study does not draft VMI.
10. **Climb budget.** How much the schedule climb may run. Ask for one of:
    - **Check-ins** — after every schedule the agent reports the finding and the next direction, and the user says continue or stop (the default).
    - **A time limit** — keep trying until it runs out; on the clock, stop, report the findings, and only then move on.
    - **A try limit** — at most N schedule tries.
    The budget is written at the top of the climb log. When the limit is hit, stop there and report — never carry the climb past the budget silently.
11. **I-cache cuts.** Default: when a schedule's window shows the all-warp 0-IPC hole, the agent reports it and asks how to cut the repeated body into equal pieces, with recommendations (`tilelang/techniques/i-cache-stall.md`). The user may pre-answer here ("always halve the loop trip count" / "always ask me"), and that answer stands for the whole study.

## The plan, as a flow

When the answers are in, show a text flow of this study before the first launch. Drop every branch they declined. Mark where we are. The flow below is **run order**. `Analysis.baseline.md` is written first and holds the first bodies plus the SIMT thread sweep. `ANALYSIS.md` is written last and holds only the schedules that were kept. Single-opcode studies and theoretical files are written only when they asked for the theoretical model (`spine.md`).

```text
what they gave
    |
    +-- SIMT, SIMD, or both                 (other-mode.md; show a draft and wait)
    |
    +-- focus shape
    |
    +-- flow-note.md opens here             (ask-first answers; then one block per step)
    |
    +-- Analysis.baseline.md
    |       first bodies, focus opcodes from the kernel flow,
    |       SIMT thread sweep 128/256/512/1024, best thread named
    |
    +-- single-opcode rates
    |       registry first (cite; do not re-run a match):
    |         op-bursts.md / simd-op-bursts.md
    |       else climb CCE bodies; SIMT sweep 128/256/512/1024
    |       figures at the baseline's best thread
    |       simt-uarch/simt-uarch.md
    |       simd-uarch/simd-uarch.md          (only if SIMD is in the study)
    |                                            (only if they asked for theory)
    |
    +-- theoretical files, using that best thread and those rates
    |       simt-uarch/<case>-theoretical-simt.md
    |       simd-uarch/<case>-theoretical-simd.md
    |                                            (only if they asked for theory)
    |
    +-- climb (one piece at a time, one direction at a time;
    |       keep a shorter window, discard the rest into the exploration notes;
    |       check in on the climb budget from ask-first item 10)
    |
    +-- operation breakdown + IPC on the schedule that was kept
    |       +-- roof                   (only if you asked)
    |       +-- CCE / PTO-DSL / VMI    (only if you asked)
    |
    +-- ANALYSIS.md: the kept schedules only
```

After each stage finishes, show the flow again before starting the next one. A finished stage is `ok`. The next stage is `next`. The rest stay unmarked.

Note the clock when the study starts, and again when each stage finishes. Under the picture, give the time spent on the stage that just finished and the time since the start. Round to the minute once a stage has run past one minute. One more line names what just finished and what starts now. When the baseline names the best thread, say that thread in that line.

The draft check is the question allowed after this picture: a SIMT or SIMD body the agent wrote is shown and waits for acceptance. The other later question is the I-cache cut (ask-first item 11), only when a schedule window shows the all-warp hole and the user did not pre-answer it there. Do not ask about sweeps or extra studies again.

## When something fails

Stop that line. Show the flow with the failed step marked, and a short box under it. Do not paste the log.

```text
    +-- xx  baseline, the SIMT thread sweep
            |
            |  what failed:  compile of the SIMT body
            |  where:        runs/simt-<shape>-t<threads>/
            |  left:         breakdown, IPC, note
            |
            |  1 retry this step
            |  2 skip it and continue
            |  3 stop the study
```

Ask which of the three. Then update the flow. A skipped step stays on the picture as `skip`, so the note can say it was omitted.

## Run

Run the accepted programs with `tilelang/run/ascend.md`. One launch at a time. A CCE body uses `cce/run/ascend.md`. Store each run in the folder the spine's appendix names, next to the note.

**Copy, never run in place.** Anything a job executes — single-op bodies under `cce/examples/`, tools under `tools/`, any script a chart needs — is copied into the case work directory and run there. This library is never executed and never edited during a study (`tools/README.md`, "Run a copy, never the shelf"); improvements found while working are offered back through "Report back to the library".

The best SIMT thread is the winner of the baseline sweep. Breakdown, IPC, the roof, and the SIMT theoretical file use that thread.

Run the single-opcode launches only when they asked for the theoretical model. The opcodes are the ones the baseline's kernel flow names as the work, not every opcode in the dump, and not schedule names. **Inside an ST study the single-opcode cases are CCE (`.asc`) bodies, not TileLang.** **Registry first:** before writing any `.asc`, look up `cce/techniques/op-bursts.md` (SIMT) and `cce/techniques/simd-op-bursts.md` (SIMD). Matching cell → cite; do not re-run. Only an unmatched cell is climbed (`cce/techniques/README.md`). Method and mandatory skeleton: `tilelang/techniques/single-opcode-rate.md` (ladder: `cce/techniques/single-opcode-burst.md`; SIMT bodies: `cce/examples/{op}/`; SIMD bodies: `cce/examples/simd/`). An opcode with no playbook or body is climbed for this case with the same ladder; its schedules, rates, and bodies are kept in the case and offered to the library at the end (see "Report back to the library"). Every SIMT Schedule needs a text diagram, a rate table sweeping **128 / 256 / 512 / 1024**, and **Instr IPC + Warp IPC** at the **baseline's best thread**. Same thread for every opcode. A pipe panel (`--pipe-panel`, any prefix such as `RVECEX` or `MTE*`) is drawn when the note wants one pipe's IPC on top of the opcode rows (`visualization/instr-ipc.md`). Draw them with `visualization/instr-ipc.md`. Write the SIMT study to `<note-dir>/simt-uarch/simt-uarch.md`. When SIMD is in the study, write `<note-dir>/simd-uarch/simd-uarch.md`: full vector length, no thread sweep, Instr IPC only, Warp IPC refused (`spine.md`). `ANALYSIS.md` names each uarch file once (intro or appendix), never as a subsection.

## The climb

**Reading the weak spot.** The theoretical model gives each focus opcode a pure line. The base body gives each the same opcode a case rate. Divide one by the other. An opcode running at a small fraction of its line is the weak spot: the schedule, not the instruction, is what is losing the window. The single-op rate of every instruction is how the weak spot is located; the theoretical sum is the target; the climb is the attempt to reach it.

**Diagnosing why a schedule misses its line** — on the current best body, work down the list and report which cause fired:

1. **Bad spelling.** The instruction's implementation is far from the single-op winner (no packing, narrow lane, wrong stride). Fix: write the winning spelling into the kernel — that is exactly the Op-matched try.
2. **Wrong stage order.** The instructions are fine but the interleaving hides the bands. Fix: re-order stages (Serial shows what the order alone reaches) or modify the scheduling parts (strip, prefetch depth, `techniques/schedules/INDEX.md`).
3. **Unwanted instructions.** The window holds instructions the kernel flow does not name as the work — rematerialized converts, guard issues, repeated address adds. Fix: remove them or hoist them out of the band.
4. **Load–store–reload round trips.** A value goes to memory and comes back inside the window. Fix: finish all operations on the value in registers before storing (fuse the consumers), or keep it in persistent storage across uses instead of reloading.
5. **None of these.** The schedule is already clean and the gap is a hardware limit. That is a **Limitation**: tell the user why none of the fixes apply, with the trace fact that closes each door. A limitation is a fact, not a conjecture.

The climb runs **per mode**. SIMT and SIMD each get their own pass over this loop, aimed at that mode's own bound (the SIMT serial sum, the SIMD overlap and serial bounds). A schedule piece carries its SIMT or SIMD mark; only rows marked for the mode being written are eligible. The modes may run on two agents side by side after the baselines are accepted — ownership, rejoin, and what stays shared are `other-mode.md`, "One agent per mode".

**The loop.** One try at a time, on top of the current best body:

1. Pick the weakest focus opcode, or the schedule piece that would change it.
2. Try one piece (`techniques/schedules/INDEX.md` "How a row is used"), or one direction (Serial, Op-matched, then the index).
3. Measure the full-case window. **I-cache check on every schedule:** read the window's chart before ranking the try. A long all-warp 0-IPC hole (`tilelang/techniques/i-cache-stall.md`) is reported to the user, and the user is asked how to cut — with recommendations (equal loop pieces, one unroll group, a function boundary). The measured number is then one equal piece (`--vf N`), and the note names the cut and the index. A schedule is never ranked or published while a hole is still in its window.
4. Shorter: keep it, update the working body, and write the **complete schedule subsection** in the theoretical file — illustration (SIMT: what one thread owns; SIMD: how VL behaves), the effective-rates table (Work / Busy / Effective / Expected), its charts — plus its Conclusion rows, before the next try.
5. Not shorter: discard the change, restore the previous body, and write the **same complete subsection** marked not kept, with the try in Exploration. A discarded try is never a bare number.
6. Honor the climb budget from ask-first item 10. On a check-in, report the finding and the next direction, and wait. On a limit, stop and report before moving on.

**Update the theoretical file before the check-in, not after.** The reader decides whether to continue by looking at the file. Before each check-in: the new schedule subsection is written whether the try was kept or discarded, and the Conclusion tables include it. The subsection is the four pieces of `tilelang/techniques/stage-model.md` §3 — text illustration, effective-rates table, Instr IPC, Warp IPC (SIMT) — never a number without its illustration or a chart without its table row. A discarded try carries the same four pieces, marked as not kept, and its number stays in Exploration. A check-in that points at chat text instead of the file is not a check-in. On the SIMD side the schedule subsection is an illustration, a per-instruction table, and Instr IPC; Warp IPC is not drawn.

Serial and Op-matched are the first two directions, and they are not special:
- **Serial** answers: is the base spelling itself the problem? One band per stage, back to back. If a weak opcode fattens into a dense band, the base's interleaving was the cost.
- **Op-matched** answers: can the DSL emit the winning single-op spelling? The packed load that reaches 80 B/cyc alone, written into the kernel. Record what was emitted, not what was asked.
Either one is a try like any other. It is kept when the window gets shorter, and written to the exploration notes when it does not.

**flow-note.md** opens when the ask-first answers are in — before the first run — and stays current for the whole study. The interruption can come from the harness, the machine, or the user, and the next session must land on its feet. The first block holds the ask-first answers (backends, checkouts, rebuild, PTOAS, the modes in the study, the climb budget, and every decline: no theory, no roof, no hand-written). Each following block is one step, appended as the step finishes, never rewritten from memory later:

```text
## <step>
status: ok | fail | skip | next
clock: <time on this step>, <time since study start>
cell: <schedule / shape / thread, when the step changes it>
run: runs/<name>/logs/
finding: <one line — what the trace showed>
next: <the one following step>
```

A resumed session reads `flow-note.md` first: the ask-first answers, then the first step that is not `ok`. The note does not restate tables; the numbers stay in the case files and `logs/`. When the modes run as two agents (`other-mode.md`, "One agent per mode"), each agent prefixes its block headings with `SIMT:` / `SIMD:`; the fields stay the same.

## The model and the roof, when they asked

The roof is optional. The theoretical model is optional, and it is the only reason to run the single-opcode studies. Build the model after those lines exist so they feed the text.

- **Roof** — in `ANALYSIS.md` on the kept schedule (`tilelang/techniques/roof-model.md`).
- **Theoretical model** — **`simt-uarch/<case-name>-theoretical-simt.md`** and, when SIMD is in the study, **`simd-uarch/<case-name>-theoretical-simd.md`** (`tilelang/techniques/stage-model.md`). The SIMT file uses the baseline's best thread. Do not embed either as a subsection of `ANALYSIS.md`. A schedule that was tried and not kept goes in that file's exploration section, with its diagram. Its source goes in the appendix.

**One source for a line.** The registry lookup is the first step of this stage, **for both modes**: `cce/techniques/op-bursts.md` (SIMT) and `cce/techniques/simd-op-bursts.md` (SIMD). Before writing any `.asc`, check the registry for the mode being measured — the opcode, then the dtype and width (SIMT: and the thread cell; SIMD: and the pop pattern and vector length). When the recorded cell matches — cite the recorded line; do not re-run it. A near-miss row (same opcode, different variant) is still guidance: it names the direction that won last time. Re-run only when the studied launch sits outside every recorded row, or when the consistency rule fires (a kernel's effective rate lands **above** the line). When a re-run does fire, follow the decision table in `cce/techniques/README.md` ("Adding or updating a playbook row"): replace on faster, **stop and investigate on slower**, extend the row on a new cell. The registry is updated, not left with two constants for one cell.

Consistency: an operator whose effective rate lands **above** its pure line means that line is stale — re-run that operator's burst ladder (`tilelang/techniques/stage-model.md`). An overlapped schedule may finish in fewer cycles than the serial sum; that does not by itself make the lines stale. Rank by full-case VF, not by one opcode's B/cyc.

## Draw and break down

Operation breakdown on the **kept schedule** (focus shape, baseline best thread). Whole-kernel rate, then each **instruction** by its active cycles: issue tick from the popped log, completion tick from the instruction log, merged across warps so an overlap is counted once (`tilelang/techniques/single-opcode-rate.md`).

The figures use `visualization/instr-ipc.md`. The VF opcode is `VF` on SIMD and `VF_SIMT` on SIMT. The SIMD figure of §5 runs the same input shape as the SIMT kept schedule.

## Write

Write `ANALYSIS.md` in the order of `spine.md`. It holds the schedules that were kept. Sections **2** and **4** are short bullets. The head-to-head is SIMT and SIMD when both are in the study, plus a hand-written body when they asked for it. Suggestions are one line each, tied to a table or a figure. There is no "X wins" sentence. Sentences that rank two cells follow `claims.md`. Two languages on one formula also follow `comparison.md`.

If the theoretical model was requested, write `<case-name>-theoretical-simt.md` and, when SIMD is in the study, `<case-name>-theoretical-simd.md` inside their uarch folders. Point to each from `ANALYSIS.md` in one line — do not paste either model into `ANALYSIS.md`. If it was not requested, do not write those files, and put discarded schedules in `<note-dir>/exploration.md`.

When the note is written, mark the last line `ok` and show the flow once more, with the elapsed time — **only after** the done checklist below passes.

## Report back to the library

At the end of the study, offer one summary message to the user. Do not edit the library on your own.

- **Opcode results** — every single-opcode run of this study is offered against the registry for its mode (`cce/techniques/README.md`, "Adding or updating a playbook row"): new row, extended row, replace on faster, stop-and-investigate on slower, or nothing to add. SIMT results go to `op-bursts.md`, SIMD results to `simd-op-bursts.md`. Name the opcode, the variant, the cell, and the outcome for each. Per-dtype methodology counts separately: fp16 packed and fp32 scalar are two rows for one opcode. Every accepted add finishes with the post-add sweep (`cce/techniques/README.md`, "The post-add sweep").
- **New schedules mastered** (a stage order or layout that generalizes): offer them to `techniques/schedules/` via `techniques/schedules/ADDING.md`.
- **A formula that matched and paid off**, or a spelling that did not: offer the row to that formula's `measure.md`.

The user accepts or declines each item. A decline ends it; nothing is added.

## Done checklist (before `ok`)

Do not mark the study finished until each applicable box is true:

1. `ANALYSIS.md` follows `spine.md` section order; §2 and §4 are short bullets; §4 ends at the operation breakdown. The first bodies and the SIMT thread sweep are in `Analysis.baseline.md`, not in `ANALYSIS.md`.
2. `Analysis.baseline.md` carries the formula match line (name, or "no formula matched" plus the one-line math), the focus opcodes from the kernel flow, the SIMT thread sweep, and the best thread.
3. If they asked for the theoretical model: `simt-uarch/simt-uarch.md` (CCE bodies) has each focus opcode with a text diagram, a rate table (**128 / 256 / 512 / 1024**), and IPC plus warps figures at the **baseline's best thread** (`single-opcode-rate.md`). Opcodes the kernel flow does not name as the work are not sections. Registry rows that matched the cell (`cce/techniques/op-bursts.md`) are cited, not re-run.
4. If they asked for the theoretical model and SIMD is in the study: `simd-uarch/simd-uarch.md` has one section per focus opcode, full vector length, no thread sweep, and Instr IPC only. Registry rows that matched (`cce/techniques/simd-op-bursts.md`) are cited, not re-run.
5. `ANALYSIS.md` names each uarch file once (intro or appendix) — never as a section, never a paste of its tables. It does not name a file that was not written.
6. If they asked for the theoretical model: `simt-uarch/<case-name>-theoretical-simt.md` exists, and `simd-uarch/<case-name>-theoretical-simd.md` exists when SIMD is in the study. Neither is a subsection of ANALYSIS. Every climb try — kept **or** discarded, Serial and Op-matched included — is in the exploration section with its diagram, or in `exploration.md` when there is no theoretical file. "Not measured" is written only next to the user's recorded skip decision.
7. If they asked for the roof: the roof sits on the kept schedule in the operation breakdown.
8. `flow-note.md` exists beside `ANALYSIS.md`, opens with the ask-first answers, every step is `ok`/`skip`/`fail`, and its `finding` line names the last completed step. A study interrupted anywhere — not only mid-climb — resumes from it.
9. The climb budget from ask-first item 10 is honored: no try ran past a check-in, a time limit, or a try limit.
10. Folder layout matches the spine appendix, and every quoted table row or figure points at a kept `logs/` holding the three veccore0 files.
11. Every schedule window was checked for the all-warp 0-IPC hole; any hole found was reported, cut as the user chose, and republished from one equal piece (`tilelang/techniques/i-cache-stall.md`).
12. Every schedule subsection — kept **or** discarded — in each theoretical file carries all four pieces of `stage-model.md` §3: the text illustration (SIMT: what one thread owns; SIMD: how VL behaves), the effective-rates table, and its charts, with the Conclusion rows updated. A schedule that is only a number is an incomplete write.

A missing box means the study is not done. Fix it or ask the user (skip / later / show how) before `ok`.

## The finish-up pass (a second agent)

A study may stop with the schedule work done and the report unfinished. The user can then start a fresh agent and ask it to go through this library and the ST analysis and finish the report. That is supported: the pass verifies from the files, never from the transcript. It does not re-run the study, and it does not trust earlier claims.

Open `flow-note.md` first, then `Analysis.baseline.md`, then the note files. Work down this list:

1. **Runs and logs.** Every quoted table row or figure points at a kept `logs/` holding the three veccore0 files. A pointer to a missing directory stops the pass — ask (re-run that run / drop the row / the user supplies the files).
2. **Numbers.** Recompute at least one busy-union and one IPC figure from the kept logs, with the tools run from a copy in the case directory (`tools/README.md`), and compare against the tables. A mismatch stops the pass and is reported.
3. **Registry cites.** Every cited single-op line matches its row in `cce/techniques/op-bursts.md` or `cce/techniques/simd-op-bursts.md` — same opcode, cell, and unit. A climbed line that was never offered to the registry goes to "Report back to the library". An Effective above its Expected is investigated as a work-count mistake or a stale line (`tilelang/techniques/stage-model.md`, consistency rule), never published as a good schedule.
4. **Structure.** `spine.md` order; the fixed tables (`visualization/tables.md`, "Fixed tables"); each schedule subsection has the illustration (what a thread owns on SIMT, how VL behaves on SIMD), the effective-rates table, and its charts (`tilelang/techniques/stage-model.md` §3).
5. **Breakdown sanity.** The §4 operation breakdown carries its justification bullet: per-opcode issue counts match work ÷ per-issue size at the named lane width, busy unions cover the window, and no Effective sits above its Expected (`spine.md` §4, "Justify the breakdown"). An unexplained opcode stops the pass.
6. Sections the run does not have follow "A section the spine lists and the run does not have". When the list is clean, run the done checklist above, mark the last line `ok`, and show the flow with the elapsed time.

A finish-up agent fixes contradictions in the note files, never in the library — writes to the library go through the report-back procedures and the user's acceptance.

## A section the spine lists and the run does not have

Ask the user. Offer three choices.

1. **Skip.** Omit the section and say in the note that it was omitted.
2. **Leave for later.** Mark the section as not yet measured.
3. **Show how.** The user supplies the missing data or the way to obtain it.

Record which choice was made. An absent section is a decision.
