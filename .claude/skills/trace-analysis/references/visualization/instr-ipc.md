# Instr IPC and Warp IPC

Three figures for one recorded SIMT launch. The drawing does not depend on which compiler emitted the kernel. SIMD uses the Instr IPC layout over the whole window (no warp id).

Drawn with `tools/instr-ipc-plot.py`. The PNG is an SVG rasterized by `node` (`tools/instr-ipc/render.js`). Copy `tools/` into the case work directory first — never run or edit it under the library (`tools/README.md`, "Run a copy, never the shelf"). Once, from the copied `tools/instr-ipc/`: `npm install` (needs `sharp`). The CANN decoder is found from `CANN_PYTHON`, `ASCEND_TOOLKIT_HOME`, or `ASCEND_HOME` — no machine path is written here.

Figure numbers stay in the markdown caption. The PNG title is the clean name only (`--title`).

## The three figures (SIMT)

| Figure | Rows | Who is counted | In-row line |
| --- | --- | --- | --- |
| **Instr IPC** | one opcode per row | **warp 0**, plus a once-per-VF instruction kept on that line | off, unless `--line` |
| **Instr IPC, focus** | the same, plus **one panel per named opcode**, in the order given | warp 0 only | off, unless `--line` |
| **Warp IPC** | one warp per row, **w(N−1) at the top** down to w0 | **all warps** | off, unless `--line` |

Same opcode keeps the same color on Instr IPC and on Warp IPC.

## Where Warp IPC applies

Warp IPC is a **SIMT** figure, and only for the `RVEC*` modules (`--pipes RVEC`). A warp is 32 threads, and a SIMT body issues the same `RVEC*` instruction once per warp.

- **SIMD** has no warps. `--mode warp` is refused. Instr IPC covers the whole window (`--kind simd`).
- **Any other module** (`SCALAR`, `MTE3`, `PUSHQ`, …) is not issued once per warp, so Warp IPC is refused there too. Instr IPC still draws that module: every issue in the window, with no warp split.

An ST study's VF body uses both figures, both with `--pipes RVEC`.

## Modules, then opcodes

The log names a module on each instruction: `RVECEX`, `RVECLD`, `RVECST`, `RVECSU`, `SCALAR`, `MTE3`, `PUSHQ`, and the others. The chart and every IPC number use only the modules this run kept.

- **SIMT or SIMD VF** (an ST study's body charts): pass `--pipes RVEC`. That keeps every `RVEC*` module and leaves the rest out of the rows and out of the IPC line. Do not ask.
- **Any other goal:** ask which modules. They may name one (`SCALAR`, `MTE3`, …), several, or all of them. Pass those prefixes, or pass no `--pipes` when they asked for every module. Say which ones you kept.

`--omit` is a viewing cut inside that module, and only when they ask for one case. A loud opcode can leave the rows, the bars, the legend, and the colored stack. It stays in the dark IPC line, and in a warp row's line, because that line is the whole module. Say the omit list. An empty list means every opcode on the chosen modules is drawn.

```text
python3 tools/instr-ipc-plot.py instr.bin plots/instr-ipc.png --mode instr --pipes RVEC --title "Instr IPC"
python3 tools/instr-ipc-plot.py instr.bin plots/instr-ipc.png --mode instr --pipes RVEC --omit IADD_I,LEA --title "Instr IPC"
python3 tools/instr-ipc-plot.py instr.bin plots/warp-ipc.png --mode warp --pipes RVEC --title "Warp IPC"
python3 tools/instr-ipc-plot.py instr.bin plots/instr-ipc.png --mode instr --pipes RVEC --vf N --title "Instr IPC"
python3 tools/instr-ipc-plot.py instr.bin plots/instr-ipc.png --mode instr --kind simd --pipes RVEC --pipe-panel RVECEX --origin first --title "Instr IPC"
```

The last line is an I-cache split: `--vf N` is any one equal piece (`tilelang/techniques/i-cache-stall.md`). One VF in the trace: omit `--vf`.

`--line` draws a rate line inside each bar (darker shade of that bar on an opcode row, black on a warp row) and makes the bars taller. The ST default is **without** `--line`. `--focus` is Instr only. Repeat it, or pass a comma or space list (`LDS,FFMA` or `LDS FFMA`). One panel per name, in the order given. Short names: `LDS`, `F2F`, `FFMA`, `FFMA_I`, `FADD`, `STS`, and any other body opcode in the window.`--pipe-panel` is also Instr only. Repeat it. Each value is a module prefix (`RVECEX`, `RVEC*`, `MTE2`, `MTE*`), and the panel is the IPC of every issue on that prefix inside the VF. The opcode rows stay. `--pipes` still decides which modules are rows. A panel is not a row filter: `--pipes RVEC --pipe-panel MTE2` keeps the vector rows and adds an MTE panel. An empty prefix draws nothing. A panel is not an opcode: it gets no Gantt row, no legend chip, and no Stack slot.

`--origin` chooses where the x-axis zero sits, and it applies to every figure of that run.

- `--origin vf` (default) — tick 0 is the start of the VF window.
- `--origin first` — the drawn span is re-zeroed to the first kept issue. A front stall that sits between the `VF` marker and the first `RVEC*` issue leaves the picture: the chart starts at the body. Use it with `--pipes RVEC` when the body, not the setup, is the subject. It is a viewing choice, not a second window of numbers — every IPC number in the note stays over the VF window (the rule is `analyze/st-analysis/terms.md`, "VF windows"), and a note that uses the shifted figure says so next to it.

Why the gap exists. On a PTO-backed SIMD launch the window opcode pops, then the scalar prologue hands over to the vector body through control flow (`JUMP` → `WAIT_FLAG`) before the first `RVEC*` issue — the recorder can hold several hundred ticks there with zero issues on the RVEC pipes. It is an instruction-fetch hand-off at the mode boundary, not a data wait inside the body, and it sits before the first body issue, so it is not part of the body's work. Re-run, it moves (a case measured ~485 ticks once and ~606 in another window of the same study), so quoting it as a body cost is wrong twice over. Chart the body with `--origin first` when the stall would swamp the picture; account the whole VF in the tables. A SIMT launch shows the same effect at a much smaller scale (tens of ticks).

SIMD (no warps):

```text
python3 tools/instr-ipc-plot.py instr.bin plots/instr-ipc.png --mode instr --kind simd --title "Instr IPC"
```

`--mode warp` is refused for SIMD and for any module other than `RVEC*`.

## Trace

Use veccore0 (`core == 0`, `sub == 1`). Pair each instruction by PC and ID. The start tick is `is_popped == 1` in `*.instr_popped_log.dump`. The completion tick is `is_popped == 0` in `*.instr_log.dump`. Both ticks count: one instruction is active for `completion − start + 1` cycles. The window is one `VF_SIMT` (SIMT) or `VF` (SIMD) launch, the same inclusive length.

Some PTO-backed traces emit the `VF` marker as a completion-only instruction (a `PUSHQ`-pipe instruction named `VF` that never appears in the popped log). When no paired `VF` exists, the window falls back to the body that marker bounds: the first issue in the popped log through the last `RVEC*` completion at or before the marker's tick. One marker is one window. The tool does this on its own; a note that needs a different window says so and defines it.

One trace can hold two windows for the same run: the **VF marker window** (the default, setup included) and the shifted **viewing span** (`--origin first`, setup dropped from the picture). Numbers come only from the VF marker window; the shifted span is for drawing the body when the front stall would swamp it (`analyze/st-analysis/terms.md`, "VF windows").

A bar runs from the issue tick through the completion tick, so the row shows when the instruction was issued and when it finished. The IPC number does not use that length. A bin counts an instruction once, in the bin that contains its issue tick. The value is `issues in the bin / ticks in the bin`. An instruction issued at 35 and finished at 65 adds `1/20` to the bin at 21–40 and adds nothing to the bins it stays busy through. Two issues in the same bin both count. An Instr-row line uses only that opcode. A warp-row line uses every instruction on that warp inside the chosen modules.

## Which VF

If the trace holds one VF, `--vf` may be omitted. If it holds several equal pieces cut so each piece fits the I-cache, pass `--vf N` (0-based) for **any one** piece and name that index (`tilelang/techniques/i-cache-stall.md`). A tile split into slabs sums its launches instead (`analyze/st-analysis/spine.md` §4).

## Warp id

`instr.bin` has no warp id. For each program counter, sort the issues by time. The warp of the k-th issue is `k % n_warps`.

`n_warps` is `--warps` when the launch size is known. Otherwise it is the count most instructions fire — not a gcd with a shorter instruction. An instruction that fires 6 times while the rest fire 8 is drawn on warps 0–5. Warps 6 and 7 stay empty for it. The tool prints that assumption. Pass `--warps N` when the guess is wrong.

A counter that fires **once** for the whole VF (setup or teardown) has no warp of its own. Keep it on the **warp-0 Instr IPC** line, and in that figure's stack and dark line, so it stays visible. Do not paint it on a warp row.

## Drawn span

The x-axis ends at the last included completion in the **whole module window** (`span = max(hi) + 1`). With `--origin first` the same span is drawn from the first kept issue, so the front stall leaves the picture. Instr IPC draws warp 0, so a later warp can finish past the last bar on that figure and leave empty space on the right. Check the warp figure before calling that tail a stall. The same span is used on every panel. An opcode hidden with `--omit` still extends this span, and it still counts in the dark line.

### X-axis ticks

The tick step is chosen from the span, not fixed. The renderer aims for about **six labels** across the plot and rounds the step up to a nice value (1/2/5 × 10ⁿ), never below 100. A 600-tick window draws 100-tick marks; a 12 000-tick window draws 2 000-tick marks. Long cases never overlap their tick labels and short cases are not flooded. The last tick is the span end. There is no fixed-step option; if a figure still reads crowded, widen `--bin` in the note — do not edit ticks.

## How an IPC number is made

Ticks are grouped in bins of **20** (`--bin` only when a note says a different width). The value in a bin is the number of issues whose start tick falls in the bin, divided by the ticks in the bin. How long an instruction stays busy does not change the number.

- **Instr IPC** keeps warp 0, plus any once-only PC, on that same warp-0 line so setup and teardown stay visible. The in-row line is that opcode only.
- **Warp IPC** keeps every warp, so the same bin counts every warp's issues. Warp-0 peak × `n_warps` is not the all-warp peak, because the warps do not issue on the same tick. A warp row's line counts every opcode of the chosen modules on that warp, including one hidden by `--omit`.
- **The dark line** on either figure is that issue rate for the chosen modules in that figure's scope. `--omit` does not remove an instruction from it. The colored stack is only the opcodes still drawn, so with an omit list the dark line sits above the stack.

Three marks, same rule on every line:

| Mark | Meaning |
| --- | --- |
| **pk** | highest bin |
| **lo** | lowest bin that still had an issue. One issue in a 20-tick bin is 0.05 |
| **avg** | mean of every bin in the span, **including the empty ones** |

`pk` and `lo` on a row use the bins that overlap that row's bars. `avg` uses every bin in the span. Row-gutter marks appear **only when that row drew its in-row line** (`--line`; on Instr rows, only rows with enough issues). The focus panels and the stack always show their marks.

## What sits where

Top to bottom:

1. Title, then a subtitle: `Warp 0`, `All N warps`, or `SIMD`.
2. Legend chips. Colour is the opcode. Count is that scope's issue count.
3. Bars. One row per opcode that was kept. Warp rows are w(N−1)…w0; the colour on a warp row is the opcode.
4. The in-row line is off by default, and the bars are 20% shorter. With `--line`, each row that drew a line also gets **pk**, **avg**, and **lo** in the right gutter, and the top of that row's scale is its **pk**. Without `--line` the bar rows carry no numbers.
5. Optional focus panels and pipe panels, Instr only, between the bars and the stack. One panel per name or prefix, in the order given. Columns are the bins, the line joins them, and **pk** / **avg** / **lo** sit on the guides. Each axis fits that opcode or pipe. It is not forced up to 1.
6. Stack. Every kept opcode, busiest on the baseline, in the same order as the rows. The top of the colour is their sum. The dark line is the overall IPC for the same scope. The y-axis is titled **IPC** and starts at 0. Its top is chosen from that panel's peak, so a peak of 0.6 is not drawn against a top of 4: the stack top is the next 0.5 step at or above the peak, and at least 1. A focus panel fits its own peak more tightly.

## What the figure is not

The figure is issue order and overlap. el/cyc from the VF window stays in the note or in `measure.md`. Do not bake `Figure N` into the PNG title.
