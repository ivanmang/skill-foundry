# Tables

How a table or figure in an ST note is written. The numbers stay in the measure files and in the note. This file is only the layout.

## Every table

- Numbered, with a caption **above** the table that names the study and the cell: `**Table 2. Schedule 1 rates (32 el/thread).**`
- **Only the columns the table's point needs.** The fixed tables below name those columns. No extra column "for completeness", no column the note never reads again — the user asks for more and it is added then, everywhere that table appears.
- Prefer bullets around the table over long paragraphs.
- A counter that is zero on every row is left out.
- The lower VF in a comparison is bold.
- The delta is defined in the sentence or bullet above the table, not in a second copy of the numbers.
- A single-opcode Schedule in an ST study has a thread-sensitivity table **128 / 256 / 512 / 1024**. Outside an ST study, a fixed-`N` playbook cell may show stock only. See `cce/techniques/single-opcode-burst.md` (note layout). Kernel breakdown / §5 IPC use the **kept schedule** on the focus shape at the best thread from `Analysis.baseline.md`; uarch charts use that same **best thread** as the shared chart thread (`analyze/st-analysis/spine.md`).
- Per-operator note shape: text diagram → rate table (full thread sweep) → **one** chart set at the shared chart thread → comparison across Schedules.

## Every figure

- Numbered, with the caption **outside** the image in markdown. Example: figure caption text `Figure 3. LDS Schedule 2, 256 threads` next to an image path under the note's local `plots/` folder (paths relative to that note, not to this library).
- Do not bake "Figure N" into the PNG title; the image title is the clean name only.
- Warp IPC uses the same numbering sequence as Instr IPC.
- For a single-op Schedule: **Instr IPC and Warp IPC** at the note's **shared chart thread** (ST study: the best thread from `Analysis.baseline.md`; outside ST: usually 256). Same opcode → same color. Focus panels (`--focus`, one or more opcodes) are optional. Do not attach a second chart pair for another thread count of the same Schedule; those cells stay in the sensitivity table.
- Charts follow `visualization/instr-ipc.md`. A VF body uses `--pipes RVEC`. `--omit` hides a named opcode from the rows and keeps it in the module IPC line. Row-gutter marks only with `--line`. The x-axis ends at the last included completion (`span = max(hi) + 1`). Warp IPC is SIMT `RVEC*` only; SIMD and any other module use Instr IPC.

## Fixed tables

`spine.md` and `stage-model.md` name certain tables and list their columns. Those columns are the table. The agent does not add, rename, or reorder them:

| Table | Columns, in order |
| --- | --- |
| Schedule subsection, effective rates (SIMT) | Op, Work, Busy, Effective, Expected, Case/Expected |
| Schedule subsection, per-instruction (SIMD) | Op, Issues, Busy, Effective, Expected, Model term |
| Conclusion, methods vs the bound | Mode (when both modes are in one table), Schedule, VF, el/cyc, vs bound |
| Conclusion, per-operator rate by method | Op, Expected, then one column per schedule |
| Operation breakdown (ANALYSIS §4) | Op, Issues, Busy, Work, Case rate |
| Roof | Op, Case rate, Line |
| Head-to-head | Shape, then one VF column per published mode, Delta, Ratio |
| Instruction census | Role, Size, then one opcode + count pair per mode |
| Single-op rate table | Threads, Busy, Rate (B/cyc or el/cyc), Run path |

Definitions ride above the table, not inside it. One bullet names each column's divisor:

- **Work** — the bytes or elements that schedule **actually moved or produced** on that opcode, counted from the issued instructions — not the algorithm's theoretical payload. A schedule that loads the tile twice counts 2 × the tile bytes.
- **Busy** — that opcode's active cycles in the accounting window, overlap counted once (busy union, `tilelang/techniques/single-opcode-rate.md`).
- **Effective** = Work ÷ Busy — the actual rate of that instruction under this schedule.
- **Expected** — the single-op line for that cell (registry first, `op-bursts.md` / `simd-op-bursts.md`), in the same unit as Effective (B/cyc or el/cyc — never mixed in one column).
- **Case/Expected** = Effective ÷ Expected. In the conclusion, **el/cyc is different**: the actual output element count over the whole window's ticks, not any opcode's Work ÷ Busy.

A column that is not in the list above and not forced by the user is refused. A bare word header ("Term", "Notes", "Extra") without that definition bullet is refused. If a number needs a new column to be readable, propose the column to the user first, then add it everywhere that table appears in the note.

The same rule for units: el/cyc and B/cyc are not mixed in one column. The column header or the defining bullet says which.

## Merge a repeated label

When the first column is the same value for several rows, that value is one cell that spans those rows. The reader sees the group once. The same rule applies to a mode column that covers several opcodes.

Write the table in HTML so the span is real. Every cell is centered.

```html
<table align="center">
<thead>
<tr>
<th align="center">E</th>
<th align="center">mode</th>
<th align="center">VF</th>
</tr>
</thead>
<tbody>
<tr>
<td align="center" rowspan="3">256</td>
<td align="center">keep</td>
<td align="center">2056</td>
</tr>
<tr>
<td align="center">remat</td>
<td align="center">1933</td>
</tr>
<tr>
<td align="center">hoist</td>
<td align="center"><b>1751</b></td>
</tr>
</tbody>
</table>
```

The same span for a mode:

```html
<tr>
<td align="center" rowspan="3">SIMT</td>
<td align="center">LDS</td>
</tr>
<tr><td align="center">FFMA</td></tr>
<tr><td align="center">STS</td></tr>
```

Do not merge a column whose value changes from row to row. Do not merge the VF column. A group of one row does not need a span.
