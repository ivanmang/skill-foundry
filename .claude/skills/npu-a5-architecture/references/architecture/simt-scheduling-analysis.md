# Why SIMT Wins and Loses: The Scheduling Trace (A5)

> **Purpose**: the causal layer under `simt-kernel-optimization.md` (how-to),
> `simt-latency-model.md` (estimator) and `simt-perf-cases.md` (record).
> For each kernel family this document traces the **computing graph**
> (the actual kernel source) through the **scheduling machinery** (launch
> envelope, warp dispatch, issue gate, memory ports, dependency chains) to
> the **measured number**, and derives from that trace the **optimal
> mapping** to use when writing new cases.
>
> **Evidence labeling**: [code] = read from the kernel source (cited);
> [measured] = the 78-case suite's split table (dav_3510 `kernal_total` /
> rvec busy / scalar busy; Ascend950PR_9599 `vf_real` for twins —
> protocol-valid, not cycle-identical); [derived] = arithmetic on the
> measured splits using the latency-model constants; [model] = predicted,
> not yet measured. Hardware constants from `simt-model.md` /
> `simt-latency-model.md`.

---

## 0. Method

Every claim below follows the same chain:

```
kernel source → computing graph (ops, order, per-thread work, ILP)
             → scheduling trace (what the launch envelope, scalar unit,
                warp schedulers, LSU/UB ports, and dependency chains do
                with that graph)
             → attribution (decompose the measured total)
             → verdict (which term dominates) → optimal mapping
```

Attribution form [derived, closure-checked]: `kernal_total ≈ launch
(22 + 12·⌈threads/32⌉ + ~294 cold-start; ~0.34–0.52k effective) + scalar
busy (~1.04k) + rvec busy (floor 1.47–1.75k + workload premium) + tail
(+107…+183: STG write-through drain, JOIN, scalar epilogue)`. This
decomposition **closes to ±3 ticks on 11 of 14 traced cases** (softmax-grad
8,799 vs 8,800 measured; softmax-unroll 49,535 vs 49,533) — the near-exact
additivity is itself a finding: the scalar wrapper and the SIMT body are
serial phases (SU and rvec time-multiplexed), and **memory latency lives
inside rvec busy** (the engine counts busy from first issue to last
retire, so ~550-cyc GM cold misses are embedded in that term — the
utilization paradox). Two structural facts anchor every number below:
the D-cache is **cold at kernel entry** (host I/O is DMA and bypasses it),
and mte2 = 5 / mte3 = 0 in every row (no MTE staging anywhere — all 78
cases are direct-GM). The scalar term (1,039–1,056) is the fixed `__tf__`
wrapper — launch config, arg marshaling, `pipe_barrier`, teardown —
invariant across N = 64→256 and 3k→49k kernels; it is *not* address math,
loop control, or DMA setup. One honesty boundary, machine-verified: the
corpus's only cycle-level stall dumps are the quant-family camodel runs,
and in all 11 of them **the SIMT engine is parked** (SIMT busy = 0, SFU
busy = 0; per-scheduler `ts` dumps hold only the 14-entry CheckBitMask
legend with zero entries; SIMT scoreboards and EXU traces empty) — so no
*live* SIMT warp-scheduler trace exists anywhere in the tree, and the
SIMT-side traces below are code-read + split-table + model-reconstructed,
as labeled (§4.5 documents what the PMU does show).

---

## 1. The floor: what every launch pays

### 1.1 The trace of a trivial kernel [code: relu-clip-64]

```cpp
const uint32_t idx = ty*32 + tx;  if (idx >= n) return;
float x = gmIn[idx];                       // 1 GM load
float clipped = x < kCap ? x : kCap;       // SEL (ternary → predicated)
float y  = clipped > 0 ? clipped : 0;      // SEL
gmOut[idx] = y;                            // 1 GM store
```

dim3{32,2} = 64 threads = **2 warps on 4 schedulers** (2 idle from cycle 0).
Measured [measured]: `kernal_total 3192 = launch 340 + scalar 1045 +
rvec 1628 + tail 179`. The body is ~10 instructions; its useful work is
~2 warp-instructions × 2 warps ≈ a few tens of issue cycles — **<1% of
the total**. The rvec term (51% of the kernel) is itself ~90% machine
path: warp startup, the serialized load→compute→store critical path with
**2 cold 128-B D-cache line misses** (~360–550 cyc each, partly overlapped
across the 2 warps), STG drain, END/JOIN. The floor is *cold-line latency,
not math*.

**Verdict**: at N=64-class shapes, an elementwise SIMT kernel is >99%
floor. This is why the whole elementwise band sits at 3,037–3,343
[measured] regardless of op count — and why the band is **N-invariant**:
int-widen-128 (4 warps) costs only +42 over the N=64 cases (3 cold lines ≈
2 cold lines; 1 warp/scheduler is still too thin to hide anything), and
sigmoid-half (exp + divide, 6-op transcendental chain) is *cheaper* than
relu-clip (3,112 < 3,192) because f16 halves the I/O to 2 cold lines —
the special-op chain hides entirely under the memory critical path. Floor
sensitivity is **line count and dependent-load rounds, not op count**.

### 1.2 The MLP demonstration [code: adam-apply-one-assign-64]

```cpp
gmOut[idx] = gmC[idx] + gmA[idx] * gmB[idx];   // 3 loads, FMA, 1 store
```

Measured: 3,205 = relu-clip 3,192 **+ 13 ticks for two extra GM operands**
(+88 vs the cheapest 1-load floor row) [measured]. The three loads are
independent addresses that overlap the same miss window (per-thread
MLP = 3), and across 64 lanes the misses overlap — the GM latency arm is
hidden by lane parallelism, leaving only issue cost. Corollary [measured]:
a *broadcast* operand costs +45 (brc-add's `gmScalar[0]` — same-address
merge) — so "one extra GM round-trip ≈ +45…+88", not a linear tax. This
is the floor's one mercy: **more operands are nearly free; more launches
are not** (a second VF call costs +12% [chip]).

### 1.3 The amortization law

The floor is per-launch, so the mapping question is *how much useful work
rides one launch*. At the measured 12.8 B/cyc SIMT GM stream rate, a
3.2k-tick floor is amortized by ≥8–16 KB of moved data (grid-stride over
≥4–8 tiles); below that the floor dominates — the same conclusion as the
engram fusion table (B≥4, D≤256: 1.4–4.5×; B=1 loses). N=64 (256 B) sits
25–60× below the amortization point: SIMT element-wise at these shapes is
structurally uncompetitive, no matter the op count. Corroborating
N-invariance [measured]: the elementwise band 3.0–3.4k spans N=64→256
across the whole suite — at thin warp counts (≤1/scheduler) doubling N
buys no latency hiding, so the floor simply repeats; the amortization
crossover needs *work per thread*, not just more threads.

---

## 2. The four loss pathologies (why the big losers lose)

The suite's losers are not random: each exhibits a specific, traceable
scheduling pathology, and the worst case compounds all four.

### P1 — Redundant work (every thread scans everything) [code: row-max-64]

```cpp
float m = gmIn[0];
for (i = 1..n) { float v = gmIn[i]; if (v > m) m = v; }  // EVERY thread, all N
gmOut[idx] = m;                                            // identical m in all 64 threads
```

64 threads each walk all 64 elements: O(N²) element-reads by design (the
header comment says so: "each thread scans all N (O(N^2) OK at N=64)" —
the asymptotics were accepted deliberately; the measurement adds that the
*constant* is a latency artifact one REDUX instruction removes, so the
acceptance was unnecessary, not merely risky). The loads coalesce (same
address per iteration merges into one request per warp), so memory is not
the cost — **redundant issue and the serial chain are**. Note also that
more threads fix nothing here: row-max already has 64, and they all scan
the same vector — the fix is *cooperation* (each thread owns a slice, then
one collective), not more scanners.

### P2 — Serial dependency chains: the ~85 cyc/step law

In P1's loop, `m` is loop-carried: each step depends on the previous
(load → compare → update). Per-thread ILP = 1, so wall time ≈ chain
latency, independent of thread count. Attribution across all four reduce
losers [derived from measured splits, rvec premium ÷ chain length]:

| Case | chain steps/thread | rvec premium | cyc/step |
|---|---:|---:|---:|
| row-max-64 (2 warps) | 64 | 6,665−1,630 = 5,035 | **78.7** |
| softmax-grad-64 (one scan + EW) | 64 | 7,228−1,630 = 5,598 | **87.5** |
| softmax-unroll-256 (2 scans) | 255+256 = 511 | 47,969−1,630 = 46,339 | **90.7** |
| group-index (1 lane!) | 256 | 23,740−1,630 = 22,110 | **86.4** |

**The law: a loop-carried per-thread chain costs ~85 ± 6 cycles per step**
on this stack — ~40× the throughput cost of the same operations (FMAX TP1,
LDG pipelined). A step = LDG-use (~20–25 hit) + FSETP/FMAX + branch
resolution + loop control + LSU issue slot; when the compiler cannot
software-pipeline across the branch, the full load-to-use latency lands in
the chain every step. The 1-lane case (group-index: **one lane** scans
while 31/32 are predicate-masked — the worst possible ILP shape, and its
"large" twin is byte-identical at the same 25,226) paying the same
per-step rate as the 8-warp case proves it: **the chain is latency-bound,
warp parallelism does not shorten it** — only partitioning the input or
using cross-lane collectives does. The throughput cross-check: row-max's
total ALU work (4,096 FMNMX) would cost ~2k issue-cycles if
throughput-bound; it measured 5.0k latency-bound [derived].

### P3 — Loop-carried divergence (statement-`if` vs ternary)

`if (v > m) m = v;` is a data-dependent branch *inside* the chain: `m`
differs per lane, so lanes diverge per iteration (~14 cyc serialization
per divergent region [A5-sim DVG]). 63 iterations ≈ 0.9k ticks of pure
divergence tax inside row-max's 5.0k premium. Contrast relu-clip's
*Ternaries* — `x < kCap ? x : kCap` compiles to predicated SEL, no DVG,
which is why it sits exactly at the floor; and masked-fill's predicated
select lands within **1 tick** of relu-clip (3,193 vs 3,192 [measured]) —
per-instruction predication means no branch, no divergence, no mask setup;
the ternary compiles to the same graph shape as the clip. And gather-64
uses statement-`if` for its clamps *outside any loop* (2 regions) —
invisible inside its +661 premium. **The rule is topological, not
stylistic: branch-in-loop pays per-iteration; branch-once is noise;
ternary-in-loop is free.**

### P4 — Special ops inside the chain, and the phase barrier
[code: softmax-unroll-256]

```cpp
float sum = 0;
for (i = 0..n) sum += expf(gmIn[i] - xmax);   // exp INSIDE the serial chain
```

`expf` is LNEXP-class (latency 13–17, TP 4). Measured, its in-chain tax is
small: the step anatomy reads 1-load step ≈ 79 (row-max), 2-load step ≈
87.5 (softmax-grad), 1-load + sub + exp ≈ 90.5 (softmax-unroll phase 2) —
exp+sub adds ~+11.5 over the 1-load base, or only ~+3 vs the 2-load chain
that is its fair op-count comparator; either way **a special op in a chain
is a minor tax (+3…+12) on a ~85 base, not a multiplier** — at 1 special
op per thread the TP-4 pipe hides most of its own latency [measured]. What
*does* serialize is the **cross-phase barrier**: `xmax` is loop-carried
out of phase 1 into phase 2, so the two chains run end-to-end — 511 steps
≈ 46k premium would cost ~44k *even without the exp*. P4's real lesson for
case writing: (a) don't fear one transcendental per thread (sigmoid-half
with exp+div is cheaper than relu-clip — §1.1); (b) fear *phases* whose
only dataflow is a serial accumulator — the same P2 law, applied between
scans; (c) the A6 watch-point: ops that lengthen the critical path *and*
have no dual-issue partner (vdiv 16–17 on LNQ) are the ones that will
matter in chains there.

### The compound accounting [measured]

softmax-unroll-256 = P1 (redundant 256-thread scan) × P2 (511-step chain
across a phase barrier) × P3 (branch per step) × P4 (minor exp tax) =
**49,533 ticks** — the suite maximum — vs floor ~3.3k and vs its CCE
twin's **152**. And despite its name it contains **zero unrolling**: the
name is inherited from the VMI twin's 4×64 register tree; the SIMT port
is a plain runtime-bounded `for` loop, twice, per thread — it is the
slowest case in the suite precisely because of what its name promises it
avoided (name ≠ code). The dominant factors are P1+P2 (the chain law at
~90/step × 511 steps ≈ 46k of the 49.5k); P3 and P4 are per-step taxes
inside that product. The optimal mapping (§5) removes P1+P2 outright —
partition + REDUX — and with them the relevance of P3/P4.

---

## 3. The win anatomy: why gather wins [code: gather-64]

```cpp
int32_t j = gmIdx[idx];                    // per-lane index load
if (j < 0) j = 0;                          // clamp (once — noise)
if ((uint32_t)j >= srcN) j = srcN-1;       // clamp (once — noise)
gmOut[idx] = gmX[j];                       // per-lane indexed data load
```

Measured 3,853 = floor 3,192 + **661 premium** [measured]. Decomposition
[derived]: +~550–650 = one exposed dependent-load round (index return →
address compute → data return) — the *first-touch* miss on the data lines;
after first touch, the 64 random indices land in ≤8 of the 1-KB table's 8
lines and same-line lanes merge. The graph is 7 instructions/thread (2
ISETP + 2 SEL + 2 LDG + 1 STG), ~1.5 KB moved — bandwidth irrelevant.

**Why this is the win pattern — lane-parallel MLP, not thread ILP**.
Thread-internal MLP for the data load is exactly 1 (the address depends on
a loaded value). The win is that 64 lanes give 64 *independent dependent
chains*: the warp's LSU presents up to 32 simultaneous requests, the
256-entry MSHR file absorbs them, and the miss latencies overlap. The
vector engine *does* have a hardware gather (VGATHER2, 25 cyc/64 lanes —
the swiglu-grad twin's whole body is 73), but its CCE column for this
case family is n/a, and where compaction is involved the hard part is
compaction-out, not gather-in (§4.3): variable-length packing is
structurally unavailable and the emulating cousin's 576 ticks are 92%
launch-path scheduling. Every SIMT-coverage winner in the
suite has this shape — per-lane index math, one dependent load, per-lane
store: gather (3,853), gather-repeat (3,815), masked-gather (3,846),
select-gather (3,846) [measured] — indices stay per-lane scalars and the
D-cache coalescer does the "gather unit" work: no compaction, no mask
plumbing, no UB round-trip, no index vector in registers. The same
coverage logic holds for the capability rows that run at plain-floor
price: signed-vshrs signbit (1 arithmetic shift the vector stack cannot
run — `vf_real` n/a; 3,184) and b2-to-b4 widen (covers the CCE `__bf16`
host-cast gap; 3,174) [measured]. The generalization to *dense*
compaction (ballot → popc-prefix → compacted store) is the guide's
inferred optimization #2; to histograms (per-lane counters → REDUX), #3.

---

## 4. The vector mirror: what the twins' graphs show

Same math, other engine, from the twin sources [code]:

### 4.1 Row reduce — the 4-instruction graph [RowMaxKernel]

Per row: `vlds → vcmax (cascade: whole row → lane 0, 16 cyc) → vdup
(lane-0 broadcast, 11) → vsts`. The reduce is **log-depth dataflow inside
the register file**: the data is already lanes; one SLIDE-class op
collapses it. vf_real 71 ticks for 2×64 (= GAP ~20 + EXEC ~44 + drain 7).
The cascade is the structural answer to P1+P2 — there is no per-thread
chain to serialize.

### 4.2 Softmax — the 30-instruction graph [softmaxUnrollKernel]

4-way unrolled register tiles: `vmuls×4 → vmax-tree → vcmax → vdup →
vsub×4 → vexp×4 (16 each) → vadd-tree → vcadd (22) → vdup (11) →
vdiv×4 (17) → vsts`. Both reduces are tree+cascade (log-depth), exps are
64-elements-per-issue, and nothing is loop-carried per element — the body
is a 5–14-deep serial dependency chain of cheap single ops, loads 2/cyc,
stores 1/cyc [measured, twin traces]. vf_real 152 for N=256 — 325× under
the naive SIMT port, because the graph has no serial chain at all.

### 4.3 Filter/compaction — the launch-path lesson [TGatherB32EqKernel, traced]

The twin's body is 13 instructions; the compaction chain is
`VCI(7) → VCMPS_EQ(6) → VSQZ(18) → VSTI(9)` — and the whole EXEC window
is **40 cycles**. Yet `vf_real` = **576 = GAP 529 + EXEC 40 + drain 7**
[measured, issue/retire log pairing]. **92% of the "9.0 t/e" cost is
launch-path scheduling, 7% is compute**: the scalar prologue takes its own
DDR round-trips (273–392 cyc each, D-cache miss) for tensor descriptors;
then **three MTE2 GM→UB transfers retire serially** (first cold ~840,
next two ~90); and this is the only case in the corpus with
`WAIT_FLAG MTE2→SCALAR` — the compute function reads `k_scalar` from UB
on the scalar pipe, so the *scalar* pipe waits for all MTE2, which
defers `PUSH_PB` to cycle 1,683, which means the ~528-cycle cold code
fetch starts ~560 cycles later than in every other twin and lands
**entirely inside the measured window** (body issues only at 2,213).
The instruction-trace verdict: a compiler/sync-scheduling artifact
(hoisting the param push, as every other twin's codegen does, would hide
the fetch behind the data wait) — *not* a vector-engine compute limit.
The count is free (VSQZ accumulates into the SPR register — no round-trip).

What the trace *does* expose as structural limits of the vector graph:

1. **Variable-length compaction output is unavailable**: the contiguous
   variable-length store (`vstur`/`vstar`) deadlocks the ISU on this
   simulator (documented in the twin's source); the fallback is
   full-width stores with zero tails — **O(VL) store traffic regardless
   of match count**, and multi-row packing unsolved in-vector.
2. **No VF→GM scatter**: no VF instruction writes GM at all (stores are
   UB-only; GM output is MTE3's job, block-granular) — ScatterNdAdd
   emulates "scatter" as a predicate UB round-trip (PSTI+PLDI, 18 cyc
   on-path) + select.
3. **Mask plumbing is expensive**: every predicate
   interleave/pack/unpack is an 11-cycle SLIDE op on the 1/cyc pipe
   (SparseSlice spends 6×11 + VSQZ inside its 46-cycle window); SIMT gets
   masks as free per-thread state.
4. **Small-tile re-entry**: each `__VEC_SCOPE__` costs GAP (19–529) +
   drain 7 — 0.4–8.4 t/e of pure overhead at 64 elements. The escape is
   the Fa2 pattern: **loop inside one VF** (below).

And the positive result the trace corrects: **hardware gather itself is
cheap** — `VGATHER2` is 25 cycles for 64 lanes (SwiGluGradGather's whole
body is 73; its drivers are the load/store chain, nothing else). The
expensive twin is *compaction-out*, not *gather-in* — which re-aims M4:
the SIMT ballot+popc mapping wins not on beating a 576-tick compute but
on producing variable-length packed output the vector side cannot
express, with O(matches) stores instead of O(VL) zero-tails.

### 4.4 The structural asymmetry (the boundary, stated once)

Per-op latencies for the vector side, from issue/retire log pairing
[measured]: VEXP 16, VDIV 17, VSQZ 18, VCADD 22, VGATHER2 25, VCMAX 16,
VLDI/VSTI 9, predicate pack/unpack 11; drain 7 constant. Cheap bodies are
**5–14-op serial dependency chains** over one tile (loads 2/cyc, stores
1/cyc) — a chain, not a throughput exercise; the second EXU only helps
when independent ops coexist.

| Property | Vector engine | SIMT engine |
|---|---|---|
| Reduce | one-instruction cascades in registers (VCMAX 16, VCADD 22) | per-thread chains (naive) / REDUX+SHFL (optimal) |
| Broadcast | vdup, 1 op (11) | SHFL/REDUX spread or UB round-trip |
| Elementwise | 64/instr, 50–60-tick bodies; whole-kernel ≈ 2.05–2.3k | 128 B/cyc UB, ~3.1k whole-kernel floor |
| Indexed read | hardware VGATHER2, 25 cyc/64 lanes | native per-lane LDG (1 dependent load, +661 whole-kernel) |
| Variable-length pack | **unavailable** (vstur/vstar deadlock ISU; fallback = full-width zero-tail, O(VL) stores) | ballot + popc prefix, O(matches) stores |
| Scatter to GM | **none** (VF stores UB-only; MTE3 block-granular) | native per-lane STG |
| Masks/predicates | 11-cyc SLIDE-class plumbing per pack/unpack | free per-thread state |
| Per-element branch | predicate plumbing per repeat | ternary SEL free; statement-if ~14 cyc/region |
| Special math | 64/issue (VEXP 16, VDIV 17) | 32 lanes/issue (TP4) — comparable |
| Small-tile re-entry | GAP (19–529) + drain 7 per `__VEC_SCOPE__` = 0.4–8.4 t/e at 64e; escape = loop inside one VF (Fa2) | one ~3.1k floor per launch; grid-stride amortizes |
| Launch/entry | VF entry: GAP (code-fetch exposure: 19–21 warm, 79–85 cold-tail) + body + 7 | launch 22+12·warps+294 + scalar 1.04k + rvec floor |

The engine choice is a **graph-shape question**: register-resident
log-depth dataflow → vector; per-lane dependent addressing, match-density
work, variable-length packing, or GM scatter → SIMT; everything regular
and large → the floor + stream rate decides.

### 4.5 The machinery, as the PMU sees it [measured: quant-family camodel dumps, 11 runs, A5 + A6]

The quant kernels are pure-SIMD (SIMT/SFU busy = 0 in all 11 runs — §0), so
these dumps cannot price SIMT chains; what they *do* ground is the
machinery behavior both engines share, and the vector side of §4.1–4.3:

- **"Busy" means stalled, not issuing — on the scalar side too.** The CCE
  scalar unit runs 1,129–3,275 busy cycles on only ~100–270 issued
  instructions (IPC 0.03–0.1): the window is `icache_miss` +
  `ld_miss_hazard` (97–99% of ld_hazard — GM/D-cache parameter returns) +
  a fixed DCCI drain tail (~330 cyc A5 / ~450–500 A6). It is a DMA
  sequencer (PARA_BASE load → DC_PRELOAD → MTE descriptors → wait →
  drain) whose cost is **per-launch and tile-size-independent** — the
  CCE-side twin of the SIMT wrapper's fixed ~1.04k. M1's fusion law
  (amortize per-launch cost across tiles) transfers across engines.
- **The vector side, when it runs, is an operand-delivery chain, never
  frontend-bound**: SRC_NOT_READY_VREG dominates stalls (159/269 A5,
  146/175 A6), top producer RV_VLD (95 on both archs); rvec icache misses
  are zero everywhere. Machine-grounding for §4's core claim — once data
  is in registers the cascade is log-depth; the cost is *getting it
  there*.
- **A5's DST_PORT_LIMIT (96 stalls, dual-EXU writeback contention)
  vanishes on A6** — the 3-issue-port front end absorbs it (only 26
  VALU_THRPUT_CFLT remain). The A6 SIMT story (3 EXUs, LNQ for
  slide/exp) is visible in the same dumps: A5 pins SLIDE/cascade to EXQ0
  (EXQ1 never); A6 routes 4–576 SLIDE issues to EXU2/LNQ while EXQ0/EXQ1
  round-robin arithmetic within ±1.
- **The vector side has its own phase-barrier disease**: the square quant
  kernel reads its input **twice** from UB (absmax pass, then quant pass)
  on both archs — the mirror of softmax-unroll's two chained scans (§2).
  Restructure to one pass (keep the 256-B row in vregs, group-max and
  quantize before overwriting) and the RV_VLD-producer chains — most of
  the vector stall slots — halve. Store shape matters too: beat-by-beat
  1-B/2-B stores (8.7–9.1k beats; A6 exposes `stu_bank_cflt`, A5 only
  `stu_blocked`) vs the perfectly aligned 256-B loads — pack scale bytes
  into wider VSTs.
- **A6 warning for every port**: the A6 scalar tax *grows* — icache_miss
  cycles run 2.6–7× A5 (492→3,537 on AbsRM; the A6 core's 16→8 KB icache
  halving makes the same orchestration loop miss where it fit on A5), and
  A6 totals exceed A5 for the same CCE kernels (square 6,662 vs 5,238;
  AbsRM 6,531 vs 4,514). A6 porting rule: fuse tiles per launch, shrink
  the scalar footprint, preload parameters once — *before* tuning any
  vector body. (Whether the SIMT launch machinery's ~1.04k wrapper cost
  moves the same way on A6 is unmeasured — no A6 SIMT suite runs exist.)
- **The Fa2 amortization winner — the vector-side M1 mirror** [measured,
  twin traces]: Fa2VsstbNz (256×64 elements) is the largest `vf_real`
  (1,035) but the cheapest per element (**0.063 t/e**): EXEC 1,009 = 510
  cyc of NZ-container zero-fill (a store-BW-bound *format tax* at the
  1/cyc STU ceiling) + 488 cyc of load-bound hardware-loop steady state —
  the loop runs **inside one VF** for 64 iterations with zero re-entry,
  keeping every unit saturated. Whole kernel 9,424 is GM-transfer
  dominated (~2.6k MTE2 in + ~4.65k MTE3 out vs 1,009 VF). The lesson
  for both engines is the same law: amortize the per-launch/per-entry
  cost by looping inside one entry — SIMT's grid-stride (M1) and the
  in-VF loop are the same mapping on different machines.

---

## 5. The reduce boundary, quantified (naive vs optimal vs vector)

The naive suite measured only the losing end. Completing the picture with
the optimal mapping [model, latency-model §2.6]:

**Optimal SIMT softmax-256** [model]: 256 threads, thread t owns element t
(chain length 1) → `REDUX max` (1 instr, 21/16 — the SIMT analogue of
vcmax) → broadcast → per-lane `expf` (1/thread, TP4) → `REDUX add` →
broadcast → per-lane `vdiv` → store. Critical path ≈ load 25 + redux 21 +
bcast ~10 + exp 17 + redux 21 + bcast 10 + div 17 ≈ 120 cyc; total ≈
floor 3.3k + 0.1–1.2k ≈ **3.4–4.5k** — **11–14× better than the naive
49.5k**, and ~1.5–2× over the CCE whole-kernel scale (elementwise CCE
whole-kernels run 2.05–2.3k) rather than 325× on the body. (REDUX exposes
per-thread load ILP too: N/32 elements
per thread with 8 loads outstanding is the MLP the scan never had; the
cross-warp combine is one SHFL butterfly per warp pair or a ~200-cyc
block barrier at 8 warps.)

**The N-crossover** [model]: the vector cascade wins while the row is
UB-resident — and UB is large (256 KB = 64K f32): N=4096 is one MTE2
(~160 cyc) + ~64 vcmax repeats + a cross-partial tree ≈ a few hundred
cycles of vector work, so **regular reduces stay vector-side up to N ≈
64K**. The flip requires one of: (a) the row outgrows UB (multi-pass
through GM — then per-pass MTE+loop overhead competes with SIMT's flat
~3.4k), (b) the input is *indexed* (gather-reduce — then the vector side
pays §4.3 emulation per pass while SIMT pays only the +0.7k gather
premium), or (c) engine independence is required. **The precise crossover
points are unmeasured** — no reduce case beyond N=256 exists in the corpus;
the M2 sweep at N = 256 / 4K / 64K / 256K against CCE twins is the case to
write. The corrected claim: optimal mapping moves SIMT reduces from 325×
worse to ~2–3× worse at register scale, and to *competitive-or-better* at
gather-input or multi-UB-pass scale — the mapping law, not a blanket
boundary flip.

**Availability caveat** [code survey]: the C++ `__simt_vf__` layer exposes
TID intrinsics + device math (`simt_api/math_functions.h`: expf, roundf,
rintf) — **no warp collectives** (not in `pto-inst.hpp`/`pto_instr.hpp`;
the suite's only SIMT include is the math header, and none of the 78
kernels references any collective — the naive suite *could not* have used
them). The complete collective surface lives at the MI-intrinsic level,
exposed by **ptodsl SIMT mode** (`simt_entry`): `redux_add/max/min`
(i32/f16/f32 — one-instruction whole-warp reduce), `vote_all/any/uni/
ballot` (i1→i32 mask) + `get_lanemask_eq/le/lt/ge/gt` (the popc-prefix
arithmetic), `shuffle_idx/up/down/bfly` (width 16/32), `atomic_add/sub/
min/max/cas/exch` with **GM or UB pointers**, `syncthreads` (block
barrier — the cross-warp combine), `threadfence(_block)`, and `keep`/
`resume` (scalar retention across adjacent SIMT VF entries — a launch-
batching tool for M1). Raw-ISA costs: REDUX 21/16, SHFL 20/8, VOTE 10/1
[CA model]. **Optimal-mapping cases must be written in ptodsl SIMT mode**
until the C++ surface catches up — a tooling gap, not a hardware gap.

---

## 6. The optimal-mapping catalog (what to write, per family)

Each entry: the mapping to write, the why-chain (from §1–§5), and the
predicted/measured anchor. Format for direct use in case writing.

**M1 — Regular elementwise (any dtype)**: don't use SIMT below 8–16 KB
per launch. If engine independence forces SIMT: grid-stride one launch
over ≥4–8 tiles (amortize the 3.1k floor), ternary selects, batch loads
per lane (MLP ≥ 3 — free per §1.2). Anchor: adam +13/operand;
[chip] B≥4 fusion 1.4–4.5×.

**M2 — Reduce (max/sum/norm), N ≤ 4K**: **partition + REDUX**, never
per-thread scans. Thread t owns elements {t, t+T, t+2T…} (chain = N/T ≤ 4,
batch the loads per thread first — the loads pipeline, the reduce chain is
log), then `pto.redux_add`/`pto.redux_max` (one instruction = whole-warp
reduce) or `pto.shuffle_bfly` × 5 (width 16 packs two f16 rows per warp)
where REDUX isn't exposed, and `pto.syncthreads` or a lane-0 butterfly for
the cross-warp combine. Write the output from lane 0 (or PAT_VL1-style select) —
a lane-0 write is free; a lane-0 *compute* is the 25.2k anti-pattern.
Predicted ~3.4–4.5k flat vs 8.2–49.5k naive; measure at N = 256 / 4K / 64K /
256K to bracket the vector crossover (§5).

**M3 — Gather + reduce (indexed input, e.g. MoE routing, embedding bag)**:
per-lane `idx = gmIdx[t]` → dependent data load → REDUX. The gather premium
is one exposed miss chain (+~550) and the reduce is M2's — total ≈ floor +
0.7k at any fan-in. The vector side pays gather emulation per §4.3 — this
family is SIMT's home turf at every N.

**M4 — Filter/compaction (top-k masks, unique, non-zero extract)**:
`mask = ballot(pred)` (1 VOTE) → `pos = popc(mask & lanemask_lt)` →
compacted store at `base + pos` by matching lanes only. The win is
structural, not a body-speed race: the vector side's squeeze (VSQZ, 18
cyc) front-packs and counts fine, but its **variable-length store is
unavailable** (vstur/vstar deadlock the ISU; fallback = full-width
zero-tail, O(VL) store traffic regardless of match count) — SIMT's
O(matches) packed stores produce the exact output shape the vector graph
cannot. Write with 25%/50%/75% match-density sweeps: the SIMT store
traffic scales with matches; the vector zero-tail is density-blind (the
measured signature of the asymmetry).

**M5 — Histogram/bincount**: per-lane counters in registers (≤32 bins) →
`redux_add` per bin (conflict-free crossbar, no UB atomics); or warp-aggregated
`atomic_add` to UB (48× cheaper than GM [chip]) with one GM flush per warp.
Anti-pattern: per-thread GM atomics (serialization 48×).

**M6 — Data-dependent select chains (activation gating, quant clip)**:
ternaries end-to-end (`y = pred ? a : b`), one launch, MLP-batched loads.
relu-clip is the template [code §1.1]. Never statement-if inside the loop
(P3); A6 note: MERGING-mode predication makes the vector side stronger
here — SIMT only if the graph also has M3/M4 structure.

**M7 — Serial-semantics outputs (lane-0 sums, running scalars)**: partition
the *input* across threads (M2), keep the serial part only for the final
combine (≤ log steps). The contract is the output layout, not the compute
layout — group-index's 25.2k came from confusing the two.

**M8 — Scatter (grad scatter, embedding updates)**: per-lane target =
f(idx) → UB STG with sector-hashed targets (27× [chip]) or warp-batched
UB atomics. The structural edge is absolute: **no VF instruction writes
GM at all** (vector stores are UB-only; GM output is MTE3, block-granular)
— any data-dependent GM scatter is SIMT-native or requires a restructure.
SIMT wins when targets are data-dependent; MTE wins when the scatter map
is regular (then it's a permute, not a scatter).

**M9 — Hash/probe (dedup, grouping)**: warp-cooperative — lane 0..31 own
slots, probe via SHFL broadcast (20/8), CAS in UB (~5) not GM (~20 + fence).
Never thread-per-key GM CAS (the 48× table). Anchor: warp-per-key −61% on
SpMV-class irregularity.

**M10 — In-UB transpose (tiled)**: keep the measured winner — per-thread
padded access (34-stride class), B32 per thread, `__ubuf__` staging, one
`async_invoke`, static_assert src+dst+tmp ≤ UB. Anchor: 2.5–8.7k band
[measured]; the graph is already optimal — the losses elsewhere in the
ladder were layout (guide §5.2 pads, 3.4×) and sync (double-buffer, −20%).

**Cross-family rule**: the *first* question for any new case is not "SIMT
or SIMD" but "**does the graph contain (a) per-lane dependent addressing,
(b) match-density work, (c) stream-scale reduce**" — any yes → SIMT with
the matching collective; all no → vector engine, and SIMT only for engine
independence with M1's batching.

---

## 7. Case-writing protocol additions (extends guide §8)

1. **Map before you write**: pick the family's mapping (M1–M10) first; the
   naive ports in the 78-case suite are the *control group*, not the
   template. A new reduce case written as a per-thread scan measures the
   compiler, not the hardware.
2. **Write the twin pair**: naive + optimal in the same case set (e.g.
   `softmax-256-naive` / `softmax-256-redux`) — the delta is the
   measurement of the mapping law (predicted 11–14×), and the naive row
   anchors the ~85 cyc/step constant.
3. **Sweep the boundary variable**: reduces at N = 256 / 4K / 64K / 256K
   (the vector crossover); compaction at match density 25/50/75%
   (density-blind vs density-flat); gather at fan-in 4/64/256.
4. **Attribution columns**: record rvec/scalar busy and the envelope split
   per case (the 78-case suite's split-table discipline) so
   chain-vs-floor-vs-memory is visible without re-derivation; label
   cross-stack numbers protocol-valid.
5. **Tooling note in the case header**: warp collectives via ptodsl SIMT
   mode / MI intrinsics (C++ `__simt_vf__` surface lacks them today) —
   state which layer the case uses, or the naive/optimal comparison is
   invalid.
6. **Divergence audit**: count statement-`if`s inside loops (each ≈ 14
   cyc/iteration/region [A5-sim]); ternaries are free. The audit is one
   grep: `grep -n "if (" kernel.cpp` inside loop bodies.

---

## 8. Open measurements (ranked)

1. Optimal reduce vs vector across the N sweep (M2 at N=256/4K/64K/256K vs
   CCE twins) — where the register/UB-resident advantage ends and the
   flat-cost SIMT mapping takes over [model §5].
2. Ballot+popc compaction density sweep (M4) vs vsqz twin — the O(matches)
   signature.
3. Gather+REDUX (M3) at fan-in 64/256 — MoE routing shape.
4. The floor amortization curve (M1): one launch over 1/4/16/64 tiles —
   where the 3.1k floor stops mattering. Vector-side twin: the Fa2 in-VF
   loop already demonstrates the law (0.063 t/e); the SIMT grid-stride
   twin is the missing measurement.
5. expf chains: per-lane TP4 vs vector LNEXP at N=4K (P4's throughput-side
   counterpart).
6. The twin-trace open questions [measured, unresolved]: (a) warm-vs-cold
   code-fetch bimodality (GAP ≈ 440 vs ≈ 530) has no resolvable mechanism
   in these logs; (b) the TGather PUSH_PB deferral is fixable codegen
   (hoist the param push) — a re-run with the fix would confirm the
   529→~20 GAP collapse and with it the "compaction is 40 cycles" claim
   at whole-kernel scale.
