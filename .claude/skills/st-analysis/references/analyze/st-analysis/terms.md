# Terms

What the four working words of an ST study mean. A note uses these words with these meanings and no others.

| Term | Meaning |
| --- | --- |
| **single-op** | The run of one instruction, alone, in a CCE body, driven to its best measured performance. Lives in `<mode>-uarch/<mode>-uarch.md`; its recorded lines are the registries (`op-bursts.md`, `simd-op-bursts.md`). |
| **theoretical sum** | The single-op lines applied to the kernel's own logic: each operator's unique work ÷ its line, added. The estimate the kernel is judged against (`stage-model.md` §2). Not a measured number. |
| **schedule** | A methodology for implementing a kernel — a stage order or a data layout. One kernel can run several schedules; the study keeps the one with the shortest full-case window. |
| **Performance Metrics** | B/cyc or el/cyc, read against what is actually happening: for one instruction, what that instruction moves or computes per active cycle; for a kernel, the actual input/output element count over the whole window (`visualization/tables.md`, "Fixed tables"). |

Related words already defined elsewhere: **instruction** (an opcode in the trace) vs **schedule** is `spine.md`; **Effective / Expected / Work / Busy** are the fixed-table columns of `visualization/tables.md`; **mode** is which of SIMT and SIMD is being written (`other-mode.md`).

## VF windows

One recorded launch bounds its VF body two ways. Only the first is ever a denominator for a number; the second is the drawing span the chart tools can shift to (`visualization/instr-ipc.md`, `--origin first`).

| Window | Definition | Read from |
| --- | --- | --- |
| **VF marker window** | `completion − start + 1` of the window opcode — `VF_SIMT` (SIMT) or `VF` (SIMD), both ticks. The default everywhere in this library. | The two dumps, paired (`tools/op-busy-cycles.py`, `tools/instr-ipc/trace.py`). |
| **Body window** | First kept `RVEC*` issue to the last kept `RVEC*` completion. The setup and drain outside the vector body are outside it. | `--origin first` on the chart tools; `vf_spans` fallback for a completion-only marker. |

The two differ by the front stall between the window opcode and the first body issue. On a PTO-backed SIMD launch it is large — the scalar prologue hands control to the vector body through `JUMP` → `WAIT_FLAG`, and the RVEC pipes sit silent for hundreds of ticks before the first issue; it is an instruction-fetch hand-off at the mode boundary, not a data wait, and it moves between runs of the same body. A SIMT launch shows the same effect at tens of ticks (`visualization/instr-ipc.md`, "Why the gap exists"). Conventions:

- **Every number — el/cyc, IPC, issue rates, busy unions, the ladder, the head-to-head table — is over the VF marker window.** One denominator, `completion − start + 1` of the window opcode, for every compared cell. There is no body-window table column.
- **`--origin first` is a chart-viewing choice, not a second window of numbers.** It shifts the x-axis to the first kept issue so a front stall does not swamp the drawn body. A rate read off that figure's marks is over the shifted span; the table's IPC stays the VF-window number, and a note that uses the shifted figure says so next to it. The stall itself is never quoted as body cost.
- Text dumps and `instr.bin` can disagree by a few ticks (different writers, different flush points). Within one table, read every VF the same way and name the source in the run column — a text-dump VF and a bin VF are not mixed in one bolded comparison without a note.
