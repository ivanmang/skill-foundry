# CCE single-opcode burst

Push one CCE opcode to its maximum rate. This is the CCE counterpart of `tilelang/techniques/single-opcode-rate.md`: that file measures an opcode as it naturally falls; this one drives a single opcode to its best measured rate, so a roof or stage model built from these numbers is a real upper line for hand-written bodies.

The method applies to any opcode. The worked example is LDS on fp16 data; the same ladder applies to STS, F2F, FFMA. **Registry first:** look up `op-bursts.md` (SIMT) or `simd-op-bursts.md` (SIMD) before writing a body — cite a matching cell; climb only when none matches (`README.md` in this folder).

## Naming

- Each spelling of one opcode is a **Schedule** numbered from 1: Schedule 1, Schedule 2, …
- Do not use "Attempt A/B" or "v3/v4" as the public name. Version tags may remain in file names (`f2f_packed_v4.asc`); the note and the tables say Schedule N.
- A short label after the number names what changed: "Schedule 2 — packed, register sink".

## Purity (required)

A single-op case measures **one** target opcode. The body may use only:

- the target opcode in the measured band
- forced helpers that the band cannot avoid (`IADD_I` / `LEA` for addresses; `LDS` preload before an F2F/FFMA band; a checksum or store sink **after** the band)

Refuse anything else in that case:

- no cross-op contamination (example: do **not** put `F2F` / `__cvt_float` in an LDS sink — use a checksum word)
- no spills (`STK`) introduced to "help" the band
- no store-all of the tile when a 1-word/thread checksum proves the loads happened

Busy-union is always of the **target** opcode only. Preload helpers for F2F/FFMA are allowed outside that union; they must not sit inside the convert/multiply busy window when a barrier can keep them out.

## The ladder, in order

Each step is a separate launch and a separate Schedule when the spelling changes. Measure, then move to the next only if the step moved the rate.

1. **Coalesced layout.** Element index is `tid + i * threads`: a warp touches 32 consecutive elements per iteration. Index `tid * kPerThread + i` puts one thread's elements consecutively and scatters the warp's lanes; refuse it.
2. **Fixed work/thread, then thread sweep.** Hold elements (or products) per thread fixed when the thread count changes — for example 32 el/thread so `N = 32 × threads`. Then sweep 128, 256, 512, 1024. A fixed-`N` sweep shrinks work/thread as threads grow and can make the rate fall for that reason alone; that fall is not a hardware fact. Record every cell of every Schedule when the sweep was run. Some operators (LDS/FFMA in the climbed playbooks) use fixed `N` at the stock thread count for the line; say which.
3. **Burst isolation.** Preload every operand into registers first, then issue only the target opcode, then drain (checksum or store). The measured window holds only that opcode.
4. **Width packing.** Two fp16 per lane, one 32-bit load per lane: 128 bytes per warp issue instead of 64. Unpack in registers after the window. Verify from the trace that the issue count dropped and the bytes per issue rose; a narrow re-emit means the compiler saw a second load path.
5. **Window purity check.** Count the non-target opcodes between the first and last issue of the target opcode. Address adds, spills (`STK`), or stray loads/converts in the window hold the issue rate down. This check is what separates a real burst from a mixed stream. Barriers (`asc_syncthreads`) that align warp entry belong here when stagger is the limiter. A long blank where **every** warp issues nothing is an I-cache stall (`tilelang/techniques/i-cache-stall.md`) — not stagger. Split the repeated body into equal pieces and publish any one piece that has no gap.
6. **Size scale (loads/stores).** When hunting an absolute bandwidth peak, push `N` / work-per-thread at fixed threads until the rate plateaus without spills. Past the plateau, denser WPT can drop; more warps may be required. Record the peak cell separately from a small fixed-`N` pack cell.

The step-1 spelling, both ways, on a load:

```cpp
// refuse — one thread's elements consecutive, the warp's lanes scattered
for (int i = 0; i < kPerThread; ++i)
  v[i] = src[tid * kPerThread + i];

// write — a warp touches 32 consecutive elements per iteration
for (int i = 0; i < kPerThread; ++i)
  v[i] = src[tid + i * kThreads];
```

## Note layout per operator (required)

For each **opcode** section in the note (not a case schedule name), follow this structure (playbooks: `op-bursts.md`; TileLang ST home: `tilelang/techniques/single-opcode-rate.md`):

1. **Case line** — dtype, fixed `N` or fixed work/thread, sink rule, purity note.
2. **Per Schedule** (Schedule 1, 2, …):
   - short ` ```text ` diagram of one warp issue (and stagger vs barrier when it matters)
   - rate table sweeping **128 / 256 / 512 / 1024** under fixed work/thread (required in an ST study)
   - **one** chart set at the note's **single chart thread**: IPC figure + warps figure — not one chart pair per thread cell
   - one bullet naming a drop cause when the sensitivity table falls
3. **Comparison** table across Schedules at the chart thread count, then the winner line.

Do not draw charts for 128 and 256 of the same Schedule. Multi-thread evidence belongs in the table; the figure is the chart-thread picture. **Inside an ST study** the chart thread is the best thread from `Analysis.baseline.md` — one value for every opcode / Schedule in `simt-uarch/simt-uarch.md` (`analyze/st-analysis/spine.md`). Outside an ST study, stock is usually 256.

## Thread-sensitivity table

When the harness is fixed work/thread, every Schedule gets its rate table across **128 / 256 / 512 / 1024**. In an ST study that sweep is required. Outside an ST study, a fixed-`N` playbook cell may show stock threads only — say so, and put multi-thread context in the comparison or appendix if it exists.

**Expectation under fixed work/thread:** as threads grow, the rate (B/cyc or el/cyc) often **raises or holds** (LDS / STS / FFMA). If it **drops**, name the cause in one bullet under the table — typical causes:

- warp **stagger** into the band (no barrier) — busy-union grows faster than work
- pollution inside the window (`PRMT`, address adds, spills, other stages)
- **issue-window over-fill** — even a barrier-aligned band can collapse past a sweet spot (F2F Schedule 4: **107.79 @256t** → 39.57 @512 → 30.65 @1024)
- fixed-`N` by mistake (work/thread fell) — fix the harness, do not record the drop as a limit

A flat or rising line is common for clean streaming bands; do **not** assume flat for every barrier-aligned Schedule — record the measured sensitivity.

## Text illustration (required)

Every Schedule opens with a short ` ```text ` diagram (text only — never an image) of one warp issue: what one instruction moves, and how warps enter the band when that matters (stagger vs barrier). Say what **one thread owns** — its elements or bytes, any cut (lane width, packed pair) — and mark anything that crosses threads. The diagram is for the reader; the table carries the numbers. Keep it to a few lines.

Example shapes (LDS scalar vs packed; F2F barrier):

```text
UB fp16:  [e0 e1 … e31][e32 …]
warp issue: lane0→e0 … lane31→e31     ← 32 × 2 B = 64 B
```

```text
preload (per warp)     BARRIER      pure F2F band (aligned)
w0  ▓▓▓▓▓▓▓▓▓▓           |||          ████████████
w1    ▓▓▓▓▓▓▓▓▓▓         |||          ████████████     ← 4 warps co-issue / tick
```

## What limits the rate

Each constant below is a measured opcode fact on this target, fp16/fp32 in the unified buffer, read from the trace with `tilelang/techniques/single-opcode-rate.md`; the worked numbers are in the source at the end of this file and in `op-bursts.md`.

- **Issue spacing.** Active time (start tick to completion tick, both included) is the latency; the busy time divided by the issue count is the spacing. A packed burst reaches near one issue per cycle when enough independent issues are in flight: about 64 per thread hides the 8–11 cycle `F2F`/`FFMA` latency at 128 threads.
- **Address math.** One address add per load in the window caps the issue rate near 0.5–0.65 per cycle. A window with the adds folded out reaches 0.90. Removing them needs the compiler to fold the addresses; a `noinline` callee does not do it — the call boundary adds stack spills, which are worse than the adds.
- **mi_off** (`-enable-misched=false -enable-post-misched=false`) only helps when the window is already separated; on a spilling callee it changes nothing.
- **Warp stagger.** Without a barrier, warps enter the measured band at different ticks; busy-union stretches and the rate can fall as threads grow even under fixed work/thread.

## Measure

Same trace method as `tilelang/techniques/single-opcode-rate.md`: veccore0, pair by PC and ID — start tick from the popped log, completion tick from the instruction log — busy union of the target opcode's windows, both ticks included, computed by `tools/op-busy-cycles.py`, which takes both logs and refuses one. B/cycle for loads and stores; output elements per cycle for arithmetic. A wrong-result signature here is usually the checker, not the kernel: a checksum sink writes `threads` floats, not the tile.

## Source

Runnable Schedule bodies for LDS, F2F, FFMA, STS, FMNMX, FDIV, and FMUL live under `cce/examples/{lds,f2f,ffma,sts,fmnmx,fdiv,fmul}/` (params and write/refuse roles in each folder's README). Climbed constants and playbooks: `op-bursts.md`. Charts: `tools/instr-ipc-plot.py` per `visualization/instr-ipc.md` — Instr IPC and Warp IPC, one pair per Schedule at the note's chart thread.
