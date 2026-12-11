# Stage model (theoretical model)

Build a staged bound for a kernel and compare the schedules a body can actually run against that budget. Counterpart of `tilelang/techniques/roof-model.md`: the roof takes the slowest overlapped pipe; this model sums stages back-to-back at their best pure lines.

## Where the note lives

Write one file for SIMT, and one for SIMD when SIMD is in the study, inside that mode's uarch folder. Name `<case-name>` from the case folder the user named for the note. These files are written only when the user asked for the theoretical model. The SIMT file uses the best thread from `Analysis.baseline.md`.

```text
<note-dir>/simt-uarch/<case-name>-theoretical-simt.md
<note-dir>/simd-uarch/<case-name>-theoretical-simd.md
```

The SIMD file is written when SIMD is in the study. Do **not** embed either model as a subsection of `ANALYSIS.md` (`analyze/st-analysis/spine.md`). Point to each file from `ANALYSIS.md` in one line when it exists. Do not open a note outside this library for the shape — this file is the shape.

The heading order below is the SIMT note. The SIMD note keeps the same headings. Its estimate is the pop-and-latency term from `simd-uarch/simd-uarch.md`: `ceil(issues / popped per cycle) + latency − 1`. The overlap bound is the longest term. The serial bound is the terms added. Schedules are pure TileLang `T.simd`, at the full vector length, on the focus shape, with no thread sweep. Base is the baseline SIMD body until the climb keeps a shorter one.

The SIMT stock cell is the focus shape and the **best thread from `Analysis.baseline.md`**. The SIMD note uses that same shape and does not sweep threads. Inside an ST study the uarch chart thread is that same best thread, so the microbench figures line up with the kernel. Rate tables still sweep 128–1024 (`spine.md`).

**Note shape** (keep this heading order):

1. Kernel flow  
2. Theoretical estimation (from single-op lines)  
3. Case implementation — Base first, then the climb (Serial and Op-matched are the first two tries); **Conclusion metrics last**  
4. Limitations  
5. Exploration Notes — **required when the climb ran**: every try, kept or discarded, so a later study never repeats one  

Lines from the mode's registry first — cite, do not re-run a matching cell: `cce/techniques/op-bursts.md` + `cce/examples/{op}/` (SIMT); `cce/techniques/simd-op-bursts.md` + `cce/examples/simd/` (SIMD). How to write the TileLang schedules: `tilelang/techniques/schedule-patterns.md`. Charts: `visualization/instr-ipc.md`. I-cache gap: `tilelang/techniques/i-cache-stall.md`.

## Accounting — which window

- **One VF** (a microbench, or a Base whose tile fits in one launch): rates from that window. A post-`END` blank outside the target-op busy union does not change the opcode rate.
- **I-cache gap.** The repeated body does not fit in the I-cache. Split it into equal pieces until the gap is gone. Rates and charts use any one piece. Whole-body cycles, when the note needs them, are that window times the piece count (`i-cache-stall.md`).
- **Split tile.** The tile does not fit, so the launches are parts of one tile. Those launches sum (`analyze/st-analysis/spine.md` §4). That sum is not the I-cache rule.

## 1. Kernel flow

Data path (GM → UB → VF ops → UB → GM) and a table of each operator’s dtype and bytes/elements per warp issue. Name the focus shape and the best thread from `Analysis.baseline.md`. The lines used in the sum are the single-op lines at that thread count (convert-heavy kernels: usually **256t** — F2F’s microbench ceiling is 256t-only; see `cce/techniques/op-bursts.md`).

## 2. Theoretical estimation (from single-op)

For that stock thread count:

1. **Work counts** — unique algorithm traffic per operator.
2. **Lines** — best **pure** line per operator at that thread count (`cce/techniques/single-opcode-burst.md`). Wrong thread / impure microbench is not a line. Cite a recorded line when the cell matches instead of re-running it: SIMT from `cce/techniques/op-bursts.md` (operator, dtype, width, threads); SIMD from `cce/techniques/simd-op-bursts.md` (opcode, dtype, pop pattern, vector length).
3. **Terms** — `work / line`; **sum** = serial model cycles. The model sum stays on **unique algorithm work ÷ line** — that is the target the kernel is judged against, and it does not move with a schedule's double loads. Only the per-schedule **Effective** column in §3 counts actual moved work (`visualization/tables.md`). A schedule whose Effective lands above its Expected on an opcode is a work-count mistake or a stale line (consistency rule below), not a triumph.

Present:

- theoretical rates vs **Base** effective rates (case / theory)
- serial-model cycles per operator + **sum**, set against measured Base VF

The **case / theory ratio per opcode is the weak-spot map.** An opcode at a small fraction of its line marks where the schedule — not the instruction — loses the window. The climb starts at the weakest one.

## 3. Case implementation

Same shape and thread count for every schedule. Each opcode's table: **Work** = the bytes or elements that schedule actually moved or produced (a double load counts twice — never the theoretical payload); **Busy** = the opcode's busy-union cycles on the accounting VF; **Effective** = Work ÷ Busy; **Expected** = the single-op line for that cell (registry first). Column definitions: `visualization/tables.md` ("Fixed tables"). Each schedule subsection: short bullets, **one** IPC + **one** warps figure (SIMT; SIMD: Instr IPC only), the effective-rates table vs Expected. Optional: a small "VF against the model" table (measured / model sum, measured / Base).

### The climb

**Base** is measured first. Then the climb runs one try at a time, weakest opcode first, under the climb budget from ask-first (`analyze/st-analysis/procedure.md`). Every try, kept or discarded, is written in §5 Exploration Notes as it finishes.

The first two directions — in this order, and skipped only when the user's recorded decision says so:

| Direction | Question it answers |
| --- | --- |
| **Serial** | Is the base spelling itself the problem? One band per stage, back to back. If a weak opcode fattens into a dense band, the base's interleaving was the cost. |
| **Op-matched** | Can the DSL emit the winning single-op spelling? The packed load that reaches its line alone, written into the kernel. Record what was **emitted**, not what was asked. |

Neither is a required deliverable and neither is a gate — each is one try that is kept when the full-case window gets shorter and recorded in §5 when it does not. An opcode that stayed weak after both is the opening fact for the optional directions.

Write/refuse for these (and for optional classes): `schedule-patterns.md` for a class that has no row yet, and `techniques/schedules/INDEX.md` for every class that has a row. Open a schedule file only when its row matches. If serial spills at the stock shape, shrink to the largest spill-free tile and name that ceiling in Limitations.

### Optional directions

Follow `techniques/schedules/INDEX.md` ("How a row is used") and the weakest-opcode map. The user may ask for a technique, or accept one the agent proposes, at any check-in. It runs as a new subsection with the same structure. Keep it only when the **VF sum is shorter** than the current best, and the next try stays on that direction. A change that does not shorten the window is discarded, the body returns to the previous best, and the next try is a different direction. A higher load band, or a lower per-opcode rate from overlap, is not that test. Discarded tries stay in §5 Exploration Notes. If run, use the same subsection shape and fold into Conclusion. Write/refuse spellings: `schedule-patterns.md`.

| Class | Idea (examples) |
| --- | --- |
| **Warp-pipeline** | Same stages as serial, per strip of threads — shorten whole-slab drains. |
| **Double-buffer** | Prefetch strip `t+1` while multiplying strip `t`. |
| **Quad-buffer / deeper prefetch** | More strips in flight so loads issue as one band (hides return holes; may hit a bank-replay floor). |
| **ILP / multi-acc** | Split independent accumulate chains; straighten control flow (a shorter instruction stream stays one resident VF — `i-cache-stall.md`). |
| **Pair-cast** | fp16 pairs in a 32-bit word, 4 B between lanes, unpacked by a vectorized cast (`__half22float2`), one accumulator per half. Not an address pun. Spelling: `schedule-patterns.md` §9. Layout line: `cce/techniques/op-bursts.md`. |

Other case-tuned schedules are allowed the same way. Leave room for the user to add more later.

### Same structure for every schedule (required)

Every schedule subsection of §3 — kept or discarded — carries these pieces, in this order:

1. **Illustration (text, not an image).** A short text sketch of the layout and stage order — who owns what, band order. What it must say, so the programming model is readable:
   - **SIMT:** what **one thread owns** — its rows or elements, any cut of the tile (slabs, strips), and what crosses threads (a reduction, a shared accumulate, a barrier).
   - **SIMD:** how **VL behaves** — full length every issue, or masked/short tail — and any op that crosses lanes or VL (a cross-lane reduce, a broadcast, a pack that spans two issues).
2. **Performance for the various instructions** — the effective-rate table: each opcode's actual moved work (Work), busy-union cycles (Busy), its Effective, and the single-op line as Expected (`visualization/tables.md`, "Fixed tables").
3. **Instr IPC chart** — opcode rows on the accounting VF (`visualization/instr-ipc.md`, `--mode instr`).
4. **Warp IPC chart (SIMT only)** — one row per warp, all warps (`--mode warp`). Do not omit it on a SIMT `RVEC*` body. **SIMD schedules skip this piece** — Instr IPC only (`spine.md`).

The **Conclusion table** for the various schedules closes §3 (next heading).

### Conclusion — performance metrics (required, end of §3)

The section readers use. Two tables, with the exact columns in `visualization/tables.md` ("Fixed tables"). No extra column, no renamed header, no invented term:

1. **Methods vs theoretical serial sum** — one row per schedule run (theory sum, Base, Serial, Op-matched, plus optionals). Columns: Schedule, VF (full-case estimate), el/cyc (`N / VF`), vs bound (measured VF / model sum). No “X wins” sentence (`claims.md`).
2. **Per-operator effective rate by method** — rows = operators; columns = Expected + each schedule.

A derived number ("vs bound", "Case/Expected") has its formula in the bullet above the table, once. It is not renamed per row.

Short bullets: closest schedule to the model, which pipe is still far from its line, what remains open. No crown sentence.

Rank by full-case VF and el/cyc (`N / VF`). Do not rank by one opcode's B/cyc. A short dense load band followed by a long unpack or compute tail can beat a lower band on B/cyc and lose on the kernel.

## 4. Limitations

Every line a schedule does not reach gets one entry, classed as:

- **Register ceiling** — live set spills; name largest spill-free shape.
- **No packed ISA** — packing did not drop issue count.
- **DSL cannot express** — a technique CCE/`.asc` can spell but TileLang cannot emit (missing barrier / access shape / layout inference); the CCE line stands, the DSL body cannot reach it.
- **Window pollution** — microbench line is a lower bound, or fused consumer sits in the band.
- **I-cache / I-stream** — an all-warp gap inside the VF: the instruction stream did not fit. The published window is one equal piece (`i-cache-stall.md`).
- **Practical fused rate ≠ dedicated microbench** — e.g. F2F Schedule 4 @256 does not transfer into a fused kernel (~47 el/cyc practical).
- **In-kernel bandwidth floor** — 16 B between lanes replays the banks (about 29 B/cyc at 256t). A packed fp16 pair at 4 B is the layout that lifts it (loads-only **79.92 B/cyc** at 256t, `cce/techniques/op-bursts.md`). If the trace shows `STK`/`LDK` once per extracted half, the band is the unpack pun, not this floor (`schedule-patterns.md` §9).
- **Theory reached only by case structure** — the CCE body hits its line because of the microbench's shape, small tile, or overlap freedom; a different case does not inherit that line.

A limitation is a fact from a trace or generated source. Not a conjecture.

## 5. Exploration Notes

**Required when the climb ran.** The journal lives after Limitations — never mixed into §3. Its purpose is to prevent repeating the same attempts: a future reader (or agent, or a resumed session) can quickly look up what was already tried and what its impact was — positive, negative, or something else entirely. `flow-note.md` is the running log during the study; this section is the distilled path at the end.

Keep it method-shaped:

- one subsection per step (goal → what ran → what the trace showed → next lever)
- a small table of dead-end variants (idea / result / verdict) when useful
- a text flow of the ladder (base → … → best kept → open wall)

Do **not** put exploration numbers into Conclusion unless that schedule was kept in §3. Kept schedules stay in §3; §5 is the path, including the dead ends. Only a technique whose full-case VF is shorter than the current best is added under §3 — the rest live here.

## Consistency rule

The serial sum is stages placed back to back. Read it that way.

- A schedule that does **not** overlap stages sits at or above that sum.
- An overlapped schedule (prefetch, multi-acc, pair-cast) may finish in **fewer** cycles than the sum. That does not make the lines stale.
- Each operator's effective rate sits at or **below** its pure line. **Above the line means the line is stale** — re-run that operator's burst ladder, then restate the model.
- A higher LDS B/cyc is not a faster kernel. Compare full-case VF.
