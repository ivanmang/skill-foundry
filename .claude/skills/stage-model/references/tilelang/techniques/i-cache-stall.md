# I-cache / I-stream stall (0-IPC hole)

Diagnose a long empty strip in a SIMT VF window where **every warp issues nothing**. **Language-agnostic:** hits **hand-written CCE** and TileLang-generated bodies. Not warp stagger; not a per-warp data stall.

CCE agents: open this when a Schedule chart shows a long blank. Path under `tilelang/techniques/` = shared ST technique, not “TileLang only.”

## Symptom

```text
VF-rel time →
w0..w7  [… useful work …] ████████████ [tail ops … END]
                          ↑ long blank ↑
                          0 issues on EVERY warp
```

- The **0-issue** run is long. Every warp is silent together.
- It sits inside a repeated body: a loop (unrolled or branched) or a function called on that loop. A piece that is still too long shows it toward the end.
- Barriers do **not** fix it.

Warp **stagger** still shows some warps issuing. This stall is global silence.

## Cause

The VF's instruction stream does not fit in the I-cache. The repeated body is a long run of instructions, so the core stops and fills the cache. Every warp is silent for that fill. The gap is fetch, and the window no longer measures the program's capacity.

Evidence that fits:

- all warps stop together; resume continues nearby PCs
- a large instruction bin, or many distinct PCs from a fully unrolled loop
- the blank comes back near the end of a piece that is still too long

## Confirm

1. Pair the trace; find the longest 0-issue run; check every warp empty on the Warp IPC figure (`--mode warp`).
2. Name the opcodes at the hole edges.
3. If other ops keep issuing across the gap, it is stagger or pollution.
4. A blank after `END` that sits **outside** the target opcode's busy union does not change that opcode's rate. Leave that microbench as one VF.

## Fix — equal pieces, cut the way the user says

Split the repeated body into **equal** pieces, one VF each, until **every** piece has no all-warp gap.

**Ask before cutting.** Confirm the stall (all-warp 0-IPC hole), tell the user, and ask how to cut — with recommendations: the loop trip count in 2 / 3 / 4 equal pieces, one unroll group per VF, a function boundary. The user names the cut; which axis to split is a program-structure decision, never picked silently. Record the chosen cut in the note.

- 100 iterations that gap as one VF become two VFs of 50.
- 150 iterations that still gap as two VFs of 75 become three VFs of 50.
- The piece count is however many equal pieces remove the gap. Two is the first try, not the only one.
- The pieces are the same size. An unequal cut (30 / 50 / 20 / 50) makes each VF a different program. Refuse it.

The pieces do the same work, so **any one piece** is the measurement. Busy-union, rates, and the Instr IPC / Warp IPC figures come from that window (`--vf N`, any index). Name the piece count, the cut the user chose, and the index in the note.

The reported rate uses that piece's work over that piece's window. The pieces match, so the rate is the program's capacity. When a note needs the cycles for the whole repeated body, multiply that window by the piece count.

Refuse:

- summing the piece windows into the capacity number
- preferring `VF[1]`, the shorter window, or a cold-versus-warm pair of the same body
- publishing a piece that still contains the gap — add more equal pieces

A tile that does not fit (the launches are slabs of one tile; `analyze/st-analysis/spine.md` §4 sums them) is a different split. It is not this fix.

Draw with `tools/instr-ipc-plot.py … --vf N` (`visualization/instr-ipc.md`). One VF in the trace: omit `--vf`.

## Definition of done

- Every published piece has no all-warp gap.
- The pieces are equal, the cut is the user's recorded choice, and the note names the count, the cut, and the index it used.
- Rates and charts are that one piece. Whole-body cycles, when needed, are the piece count times that window.
- A microbench whose only blank is post-`END` and outside the busy union stays the single VF.

## Where this shows up

- **CCE:** fully unrolled Schedules (for example the FFMA Schedule 3 store tail — `cce/techniques/op-bursts.md`).
- **TileLang:** a long repeated VF body.

When climbing the burst ladder or writing a theoretical note, a long all-warp blank opens this file before the line is published.
