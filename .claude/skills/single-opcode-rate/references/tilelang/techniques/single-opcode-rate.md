# Single-opcode rate

Measure one **instruction** (opcode) in isolation to learn its rate, then use that rate to reason about a whole kernel. The method is independent of the formula being studied.

## Instruction (not schedule)

An instruction is an opcode mnemonic in the recorded `instr.bin` on veccore0 (`core == 0`, `sub == 1`), paired by PC and ID, **inside the VF window**. Examples: `SIMT_LDS`, `SIMT_FDIV_I`, `SIMT_REDUX`, `RV_VMUL`.

A **schedule** (load-4, dual-drain, keep, paint, …) is not an instruction. Do not create a single-op / uarch section named after a schedule. Schedules belong in the case `ANALYSIS.md` layout and sweep tables (`analyze/st-analysis/spine.md`).

Inside an ST study the **chart thread count** for every Instr IPC / Warp IPC figure in `simt-uarch/simt-uarch.md` is the **best thread from `Analysis.baseline.md`** — one shared value for all opcodes and Schedules. Rate tables still sweep threads; charts do not. Outside an ST study, stock is usually 256 (`spine.md`).

## Idea

A whole kernel's window is the overlap of many opcodes. To attribute cost, first measure each opcode alone. Build a tiny launch that issues one opcode many times, and read the rate from the trace.

## Reading the trace (two dumps — the general rule)

The recorder writes two logs per core. The pairing and the arithmetic below are **the general rule for every calculation in this library** — busy cycles, active time, VF windows, IPC charts.

- **`*.instr_popped_log.dump`** holds the **start** of each instruction: the tick it is issued (`is_popped == 1`).
- **`*.instr_log.dump`** holds the **completion** of each instruction: the tick it finishes (`is_popped == 0`).

Pair one instruction by its PC and ID across the two dumps. One instruction runs from its start tick to its completion tick, **both ticks included**: active cycles are `end − start + 1`.

With several warps, the same opcode issues once per warp and the windows may overlap. The opcode's time is the **union** of the per-warp windows — an overlapped tick is counted once, never double-counted. An instruction that runs 45–60 in warp 0 and 56–74 in warp 1 is **not** `(60−45+1) + (74−56+1)`; it is `74−45+1`. Same instruction, different warps, different active times — take the union.

## Procedure

0. **Registry first (cite, do not re-run).** Before writing any `.asc`, look up the cell in `cce/techniques/op-bursts.md` (SIMT) or `cce/techniques/simd-op-bursts.md` (SIMD). Matching cell → cite the recorded line; do not re-run. Near-miss (same opcode, different variant) → use as climb guidance. Outside every row → climb. Decision table: `cce/techniques/README.md`.
1. Write a launch whose body is a single opcode repeated. Prefer **fixed work/thread** when comparing thread counts (for example 32 el/thread so `N = 32 × threads`). A fixed-`N` launch that shrinks work/thread as threads grow can make the rate fall for that reason alone — that fall is not the hardware limit. For pushing an opcode to its best line, use `cce/techniques/single-opcode-burst.md`.
2. Record it once. From veccore0, pair each instruction by PC and ID: start tick from the popped log, completion tick from the instruction log.
3. **Active cycles** for one instruction are `completion − issue + 1` (both ticks included).
4. **Issue span** is from the first issue of that opcode to its last completion, both ticks: `last − first + 1`.
5. The rate is the useful work divided by the **busy time**, the union of the per-warp `[issue, completion]` windows — overlapping warps are counted once. For a copy, useful work is the tile bytes moved. For arithmetic, it is the issue count. Keep the span as a secondary number only.

The pairing, the busy union, and the span are computed by `tools/op-busy-cycles.py`. It takes both logs and refuses one; do not compute active cycles from a single log.

**Refuse as the uarch study:** fused “piece” kernels that still run several opcodes (piece-load / piece-max / …). Those may appear as a short check next to the kernel breakdown; they do **not** replace per-opcode Schedules with diagrams and charts. **Inside an ST study the single-opcode bodies are CCE (`.asc`)** — SIMT under `cce/examples/{lds,f2f,ffma,sts,fmnmx,fdiv,fmul}/` or written per `cce/techniques/single-opcode-burst.md`; SIMD under `cce/examples/simd/` — not TileLang.

## Note layout and diagrams (required)

Everything below is defined in this library. Do not open an external case note for the layout.

### Where to write it (hard rule)

| Situation | Where |
| --- | --- |
| Inside an ST study, SIMT opcodes | **Required:** `<note-dir>/simt-uarch/simt-uarch.md` + plots under `simt-uarch/plots/`, cases run as **CCE (`.asc`) bodies**. `ANALYSIS.md` names the file once (intro or appendix) — do not paste the rate tables into ANALYSIS. |
| Inside an ST study, SIMD opcodes | **When SIMD is in the study and the theoretical model was asked for:** `<note-dir>/simd-uarch/simd-uarch.md`. Full vector length, no thread sweep, Instr IPC only. Section shape: `analyze/st-analysis/spine.md`. |
| Outside an ST study, one opcode only | The same skeleton may live in the measuring note itself. |

A note that only has rate tables and no IPC/warps figures is **incomplete**. Citing a registry row without the case note's diagrams and charts is incomplete — the cite skips the re-run, not the write-up.

### File skeleton (copy this shape)

```text
# uarch

- one-block target, busy = union of [issue, completion] windows (inclusive), purity rule
- chart thread = the best thread from `Analysis.baseline.md` (shared for all charts); index rule; VF window rule

## 1. Case config
- focus shape; **chart thread** (= the best thread from `Analysis.baseline.md`) named once
- table: Op | Dtype | B or els / warp-issue | Active cyc

## 2. <OPCODE>          # e.g. LDS — instruction name only
### 2.1 Schedule 1 — <label>
### 2.2 Schedule 2 — <label>   # only if climbed
### 2.3 Comparison

## 3. <next OPCODE>
…

## N. Conclusion
- winners per opcode at the chart thread count
- which lines feed the roof / theoretical model

## Appendix — provenance
- which .asc body, which run dirs, plot commands
```

### Per Schedule (required — every Schedule that is reported)

1. Short bullets: dtype, bytes or elements per warp issue, active latency, index rule, purity (target + forced helpers only).
2. A **text diagram** (never an image) of one warp issue. Template and more shapes: `cce/techniques/single-opcode-burst.md` (Text illustration). Say what **one thread owns** — the elements or bytes that thread touches, any cut (lane width, packed pair) — and mark anything that crosses threads.

```text
UB fp16:  [e0 e1 … e31][e32 …]
warp issue: lane0→e0 … lane31→e31     ← 32 × 2 B = 64 B
```

3. A **rate table** sweeping **128 / 256 / 512 / 1024** (powers of 2; fixed work/thread when comparing threads).
4. **Instr IPC and Warp IPC** at the note's **single chart thread** — inside an ST study that is the best thread from `Analysis.baseline.md`, the same for every Schedule and every opcode. Method: `visualization/instr-ipc.md` / `tools/instr-ipc-plot.py` (`--mode instr` and `--mode warp`). Same opcode colours. Embed both images next to that Schedule. Focus panels (`--focus`, one or more opcodes) are optional. Do **not** attach a chart set per thread cell — multi-thread evidence stays in the table.
5. A **Comparison** subsection when more than one Schedule was climbed for that opcode (compare at the chart thread).

Layout details: `analyze/st-analysis/claims.md`, `visualization/tables.md`. Burst ladder and Schedule naming: `cce/techniques/single-opcode-burst.md`. Registries: `cce/techniques/op-bursts.md` (SIMT), `cce/techniques/simd-op-bursts.md` (SIMD).

## Reading a load

One `LDS` issue is one warp of 32 lanes. The lane width sets the bytes in one issue: 32-bit is 128 bytes, 64-bit is 256, 128-bit is 512. A wider lane cuts the issue count, but the bytes per cycle rise only when the wider issue does not stall longer than the extra bytes are worth.

Two loads of two elements each are not a wider load: the lane width is set by the load's operand size, not by the per-thread count. The way to one wide issue per lane is packing — two fp16 bit-packed into one 32-bit word (`cce/techniques/single-opcode-burst.md`, step 4).

## Reading an arithmetic op

The rate is the issue count divided by the active cycles of that opcode. An `FFMA` result count is the element count of the multiply. The per-cycle result rate is the `FFMA` issue rate times the number of lanes.

## Sweep the thread count

For every opcode and every Schedule, run **128 / 256 / 512 / 1024** under fixed work/thread and put those cells in the rate table. Expectation: the rate should **raise or hold** as threads grow. If it drops, name the cause (warp stagger, window pollution, or a fixed-`N` harness mistake). Record each cell; do not extrapolate. Charts stay at the note's **one** chart thread (ST study: the best thread from `Analysis.baseline.md`) — do not redraw the figure per cell. Drive the sweep with a loop over the record script (one invocation per cell, each PASS-gated with its logs kept — `cce/run/ascend.md`, "Reference record loop"); a TileLang sweep loops the case harness the same way.

## Busy cycles, not span

When warps overlap, the span double counts. Report the union of the per-warp issue-to-completion windows, inclusive of both ticks. Keep the span as a secondary number.

## Match the dtype

The launch must issue the same dtype the studied body issues for that opcode. Read the opcode encoding in the trace when the source is not clear.

## Source

Busy-union pairing: `tools/op-busy-cycles.py`. Runnable SIMT Schedules: `cce/examples/{lds,f2f,ffma,sts,fmnmx,fdiv,fmul}/` + `cce/techniques/op-bursts.md`. Runnable SIMD bursts: `cce/examples/simd/` + `cce/techniques/simd-op-bursts.md`. Inside an ST study: SIMT → `<note-dir>/simt-uarch/simt-uarch.md`; SIMD → `<note-dir>/simd-uarch/simd-uarch.md` (`analyze/st-analysis/procedure.md`, `spine.md`).
