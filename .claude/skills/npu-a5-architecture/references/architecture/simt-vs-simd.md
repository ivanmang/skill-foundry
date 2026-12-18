# SIMT vs SIMD on the Vector Core — When Each Engine Wins, and Why

> **Scope**: Why the same region of code can run faster or slower in SIMT (`__simt_vf__` /
> `RV_FORK`) versus SIMD (vector VF) mode on the same vector core — with the measured record.
> Execution-model background: [simt-model.md](simt-model.md); SIMD pipeline:
> [a6-vector-pipeline.md](a6-vector-pipeline.md), [a5-vector-pipeline.md](a5-vector-pipeline.md).
>
> **Sources**: CA-model analysis (both archs), npusim kernel measurements (sort/merge suite,
> embedding-lookup kernel, quantization kernels), and instruction-mix dumps. All numbers are
> A5 CA/sim values unless noted.

---

## 1. The engines share a core — and never run at the same time

Both engines live in the same vector core (`PemRvecTop`: `simdCa_` + `simtCa_` + `sfuCa_`,
one shared icache) and are **mutually exclusive in time** — the dispatch guards block
`SendSimdInstr` while any SIMT instruction is in flight and vice versa ([simt-model.md](simt-model.md) §1.2).

So "SIMT vs SIMD" is never a concurrency question. It is a **per-region mode choice**, paid in
switch cost:

| Overhead | Measured |
|---|---|
| SIMT launch (config + first barrier + cold D-cache startup) | **~1,100 cycles** (A5, embedding kernel) |
| Flat per-kernel launch overhead in tiled-kernel measurements | 210–218 ticks |
| Scalar prologue/epilogue around the SIMT body | 1.0–1.3 K ticks, 68–88 issues (zero inside the body) |
| Cold icache floor | ~400–500 cycles (2 KB peek-prefetch window at VF start) |

A region that alternates modes per tile pays the switch every time. Ping-ponging is the first
way to lose.

## 2. Structural cost model — what each engine charges

| Resource | SIMD (vector VF) | SIMT (warp mode) |
|---|---|---|
| Instruction semantics | 1 instr = 256 B of state transition | 1 instr = 32 lanes × 4 B = 128 B |
| Issue rate | dual-issue (A5) / 3-EXU issue (A6) per cycle | 4 schedulers × 1 instr/cycle = **4 IPC**, no dual issue |
| Register file | VRF 68 phys × 256 B ≈ 17.4 KB, whole-vector | MRF 128 KB partitioned per warp (§ below) |
| Per-element decisions | 8-op `vcmp/pand/por/pxor/vsel` select chains | **free**: lane predicates (`FSETP/ISETP` + predicated issue) |
| Cross-lane movement | `vselr`-class SLIDE ops, EXQ0-only on A5 (latency 13, issue gap 4) | one `SHFL` (lat 18, TP 8) |
| Warp-collective reduction | `vcgmax/vcgadd` cascade chain | one `REDUX.*` (whole-warp sum in 1 instr, no barrier) |
| Memory path | MTE DMA → UB staging → vector loads | per-thread LDG/STG through D-cache (hit 19 cy / miss ~550 cy) |
| Address generation | ASU scalar unit (can become the bottleneck) | per-thread `IMAD` (billed to the warp) |
| Spill | VRF scoreboard stalls | per-warp stack (`LDK/STK`, 128 B/thread) — visible in the issue mix |
| Extra taxes | MTE2 wait on short rows; SLIDE serialization | MRF read-split **stalls the whole scheduler** (IMAD+imm always ≥1 cycle); launch overhead |

**The scaling law**: for uniform elementwise math, SIMD's 256 B/instr means half the instruction
count of SIMT's 128 B/instr — but SIMT issues from 4 schedulers, so *arithmetic-bound* throughput
is comparable (2× instrs ÷ 4× issue slots). The engines diverge on everything **not uniform**:

- data-dependent per-element decisions → predication makes them free on SIMT, expensive on SIMD;
- cross-lane data movement → one SHFL on SIMT vs serialized SLIDE chains on SIMD;
- irregular addresses → per-thread IMADs on SIMT vs gather instructions/ASU limits on SIMD;
- bulk regular movement → MTE DMA on SIMD vs 550-cycle D-cache misses on SIMT.

## 3. SIMT win conditions (each with the measured record)

### 3.1 Irregular gather/scatter with no fixed-function op

The transpose/permute family (`ttrans`): large shapes run **0.52 vs 1.01 rvec/elem** (SIMT wins
~2×) — per-thread address math is native, while the SIMD path pays permute-assembly overhead and
cannot amortize it. Transposed stores in a quantization kernel cost SIMD +69% when forced
through vector lanes (134,885 vs 79,868 ticks); in SIMT the same pattern is address arithmetic.

### 3.2 GM→register dataflow fusion (killing MTE2 serialization)

Embedding-lookup kernel (A5, CA-measured): the SIMD baseline is MTE-DMA + UB-staging serialized
against compute; the SIMT kernel reads GM directly into per-thread registers and reduces with
`REDUX`. Result across the batch×dimension sweep: **1.4×–4.5×**, peaking at **4.50×** (B=64,
D=128). The win is *structural*: SIMT removes the staging copy and the MTE2-wait stalls
(measured 65–87 cycles of MTE2 wait, 50–75% of VF time at Rows=1, in tiled SIMD kernels).

### 3.3 Per-element branchy logic → predication

SIMT issue mixes show `SIMT_SEL/ISETP/PLOP3` up to 28% of issues with **no** select-chain
amplification — each is one predicated instruction. The equivalent SIMD select chain is 8
instructions per chunk. Branchy activation/quantization logic maps to SIMT predication at
1 instruction per decision.

### 3.4 Warp-collective reductions

A 32-lane sum is **one `REDUX.ADD`** (FULL_LAT 21–23, TP 2, no barrier, no cross-warp traffic);
SIMD needs a `vcgmax/vcgadd` cascade (SLIDE, EXQ0-serialized on A5) or a UB round trip.
Single-warp-per-output kernels eliminate `__sync_workitems` entirely — measured: the
zero-barrier warp-dot pattern beats the naive block-reduce mapping that needs one barrier per
output (barrier cost ~200 cycles + jitter each).

### 3.5 Cross-lane exchange in a fixed network (same algorithm, two engines)

Controlled experiment — identical 15-stage bitonic network, both engines (32-elem blocks, A5):

| dtype | SIMT bitonic | SIMD bitonic | SIMT advantage |
|---|---:|---:|---:|
| f32 (2×8192) | 54,197 rvec | 89,596 rvec | **1.65×** |
| f32 (16×128) | 7,452 | 8,980 | 1.2× |
| f16 (2×8192) | 54,269 | 56,309 | ~tie |

Mechanism: every stage exchanges (value, idx) across lanes — SIMT pays one `__shfl_xor` warp
instruction per exchange; SIMD pays 2 `vselr` per chunk pinned to the single EXQ0 SLIDE port
(latency 13, issue gap 4), plus an 8-op select chain per chunk per stage. The 15 stages are one
RAW chain either way, but the SIMD chain is ~47 cycles/stage (bypass-aware floor 30). The f16
tie is the b16 case: SIMD packs 4 half-blocks per 256 B register, halving its instruction count —
**packing density is SIMD's structural counterattack**.

### 3.6 Tail-native shapes (no padding)

SIMT is index-native: tail blocks (2×8190 = non-multiple of 32) stay within 2% of the aligned
case. Tiled SIMD generators pad: one cast-back kernel computed **128× oversubscription**
(1,048,576 slots for 8,192 elements) and a swiglu kernel 4×. When the tiler pads, SIMD loses to
its own schedule — SIMT sidesteps the whole class.

### 3.7 Duplicate/tie handling

Rank sort with duplicates: 5 shuffle-butterfly rank-sums + 5 ballots + `popc` fix duplicates in
a handful of warp instructions; the SIMD key-bitonic pays `vcmp_eq` + index-compare in **every**
select chain (or a third payload lane, +66% measured).

## 4. SIMD win conditions (with the measured record)

### 4.1 Uniform elementwise math (the default)

Quantization kernels on both engines are compute-bound (`compute_frac` 0.89–0.99); the winning
formulation is a **32-wide fused vector pass** — jointly-feasible bounds (measured):
memory 384 vs 1408 issues, payload 1248 vs 2090 issues — SIMD-style width eliminates SIMT's
per-thread bills (integer/address IMADs, predicate issue slots) *and* avoids tiler padding.

### 4.2 Fixed-function ops when they exist

A5 SFU `vbitsort`/`vmrgsort4` beat *every* software path on *every* shape — 2.4×–3.4× vs the
best software (SIMT rank) on f32, 1.2×–4.2× on merges. Sorting is compare-decision-dominated and
the SFU *is* the decision tree (2 structs/cycle, 0.5 cycle/element floor). No software engine
competes: the best SIMT sort issues ~157 instructions per 32-element block, ~47× the SFU's count,
and still only lands 2.4–3.4× slower (the gap is cushioned by SIMT's 4 IPC).

**A6 note**: the A6 SFU is histogram-only (`DHISTv2/CHISTv2`) — the fixed-function sorts do not
exist. On A6, the best *software* sort becomes the ranking criterion, and the SIMT rank sort
(§3.5's engine advantage + §3.6) wins it on both dtypes.

### 4.3 Small batches (launch overhead not amortized)

Embedding kernel at B=1: SIMT **loses** (0.79–0.83× vs the DMA baseline) — the ~1,100-cycle
launch + cold-start floor exceeds the whole kernel. Crossover is B≈3–4. Same story per-tile: a
mode switch per small tile is a guaranteed loss.

### 4.4 GM-bandwidth-bound regions

Neither engine beats the bus. Measured GM return-path ceiling ≈ **25 B/cycle** aggregate;
a single warp sustains only ~0.23 B/cycle (one 128 B line per ~550-cycle miss chain), so SIMT
needs ~8 warps/scheduler to approach the ceiling (measured 4.89 → 24.82 B/cy from 1 → 8 warps
per scheduler). If the region is already bus-bound through MTE, SIMT can only tie, and pays the
launch.

### 4.5 MTE-friendly bulk DMA

When the data movement is regular and large, DMA + UB staging is unbeatable per byte; SIMT's
per-thread loads add issue slots, MSHR pressure, and D-cache misses for the same bytes.

### 4.6 Packing density (b16 and narrower)

SIMD packs 4× f16 (or 16× int8) blocks per 256 B register — the f16 bitonic near-tie (§3.5) and
int8 pipelines are SIMD structural wins. SIMT registers are fixed 32-bit/lane; narrow data does
not shrink its instruction count.

## 5. The measured record (consolidated)

### 5.1 Sort/merge matrix (A5, npusim rvec; same shapes)

| Implementation | engine | algorithm | 16×128 f32 | 2×8192 f32 | 2×8192 f16 |
|---|---|---|---:|---:|---:|
| SFU baseline | sfu | fixed-function `vbitsort` | **1,569** | **8,329** | **8,329** |
| simtvf rank | simt | rank/enumeration | 3,691 | 28,131 | 31,018 |
| simtvf bitonic | simt | bitonic | 7,452 | 54,197 | 54,269 |
| simdvf v0 | simd | bitonic | 8,980 | 89,596 | 56,309 |
| simdvf v1 | simd | key-bitonic | 20,569 | 155,085 | 92,049 |
| radix | simd+sfu | LSD radix ×4 | 49,963 | 398,954 | 254,731 ✗ |

Readings: algorithm choice beats engine choice (rank vs bitonic on the *same* SIMT engine =
**1.9×**); at fixed algorithm, engine matters (bitonic: SIMT 1.65× over SIMD on f32); SIMT rank
beats every SIMD software sort on every shape. Merging punishes SIMT harder than block sorting:
the binary-search rank merge is a dependent-load chain (56–110 cycles/round × ⌈log₂N⌉) that only
4 warps/scheduler can hide — the SFU gap grows 1.5×→3.3× with N.

### 5.2 Embedding-lookup sweep (A5, CA)

| Condition | SIMT vs DMA baseline |
|---|---|
| B=1 | **0.79–0.83× (loses)** |
| B=3–4 | crossover |
| B=64, D=128 | **4.50×** |
| GM→register fusion family | **1.4×–4.5×** |
| 1 → 8 warps/scheduler GM BW | 4.89 → 24.82 B/cy (ceiling ≈25) |

### 5.3 Tiled-kernel scheduling findings (both engines, from sim logs)

**SIMD-side stalls:**
- **SLIDE serialization**: `vcgmax` (EXQ0-only, latency 15) makes an Amax kernel 12.6 cyc/iter
  vs a 7 resource-bound floor; 13 more kernels run +36%…+116% over roofline on unhidden
  LNEXP/SLIDE RAW chains.
- **ASU-bound**: two kernels +257%/+233% over throughput roofline — vector engine idles waiting
  for scalar address math.
- **MTE2 wait**: 65–87 cycles (50–75% of VF time) at Rows=1; cured to 21 cycles at Rows=128
  (EPC +8–22×) — tile-shape, not engine, fixes this.

**SIMT-side stalls:**
- **Phase starvation**: per-block phase B launches 1024 threads but `tid==0` serially scans 1024
  scratch floats — 8/1024 threads active over ~12,000 ticks for 648 issues. Warp-collectives
  (REDUX) or re-blocking fix it.
- **Stack spill**: one pack case burns 1024 `LDK/STK` issues (28.7% of its mix) vs a 384-issue
  GM bound — register pressure becomes memory traffic (A5 measured: 33 GPRs with an 8-element
  local array = +30% SIMT busy).
- **Launch/config floor**: flat 210–218 ticks launch + ~1K-tick scalar prologue — pure overhead
  on tiny kernels.
- **Lowering quality**: integer ops 52–68% of issue mix on CUDA-style SIMT vs 6–46% on tiled
  SIMD paths (worst case ~30 integer/elem from a software e4m3 encode) — SIMT pays a compiler
  tax SIMD doesn't; predicated-IADD codegen would cut the rank sort 17–21%.
- **Utilization paradox**: 98.4% SIMT busy with only 1.13× speedup — stalled LDGs count as busy;
  always read busy% together with the stall mix (scoreboard stalls are 72–88% of all SIMT
  stalls in memory-bound phases; MSHR only 1–5%).

## 6. Decision procedure

```
1. Fixed-function op exists (A5 sort/merge, histogram both archs)? → SIMD/SFU. Stop.
2. Bulk regular movement, bus-bound already?                    → SIMD + MTE. Stop.
3. Small batch / tiny region / mode-switch-per-tile?            → SIMD. Stop.
4. Irregular gather/scatter, branchy per-element logic,
   fusible GM→register dataflow, warp-level reductions?         → SIMT. Amortize ≥ B3–4.
5. Same algorithm fits both engines? Count the cross-lane moves:
   many  → SIMT (SHFL vs serialized SLIDE)
   few   → SIMD (issue-count scaling law favors 256 B/instr)
6. Narrow dtypes with SIMD packing (f16/int8)?                   → leans SIMD (§4.6).
7. On A6: remember the SFU is histogram-only — sorting/merging
   fall through to step 5, where SIMT rank wins.
```

## 7. Why the difference happens (first principles)

The engines share EXU-family silicon (ADD_CONV/MOV/MUL ↔ EXQ0/EXU1; LNEXP+SLIDE ↔ EXU2/LNQ) —
so the arithmetic units are not the differentiator. The difference is **how state is organized
and scheduled**:

1. **Register-file organization**: SIMD's VRF is a small (17.4 KB) whole-vector file — one
   instruction transitions 256 B of state, amortizing issue. SIMT's MRF is 7× larger but
   per-thread, *because* its purpose is keeping **32 warp contexts live** for latency hiding.
   The MRF buys latency tolerance with instruction count.

2. **Scheduling**: SIMD is statically scheduled (one VF body, scoreboard stalls visible as
   SRC_NOT_READY_VREG); SIMT is 4 dynamically arbitrated warp schedulers with a software
   stall/yield contract — it can hide a 550-cycle miss behind 31 other warps *if* the occupancy
   and the mix allow (8 warps/scheduler saturates GM BW; 1 warp cannot).

3. **Per-element expressiveness**: SIMT's lane predicates make data-dependent decisions free;
   SIMD must materialize decisions as select chains or mask arithmetic. This is the single
   largest instruction-count multiplier in the sort record (§3.3, §3.5).

4. **Data movement paths**: SIMD's MTE/UB staging is a bulk highway with a serialization tax on
   small or irregular shapes; SIMT's D-cache path is a per-thread road with a 19/550-cycle
   latency split. Fusion (SIMT) vs staging (SIMD) decides the embedding-kernel record.

5. **Compiler surface**: tiled SIMD lowering emits dense vector ops; CUDA-style SIMT lowering
   emits integer/address/predicate bills (52–68% integer in the worst mixes). Neither engine's
   advantage survives a bad lowering — measure issue mixes, not intentions.

**Bottom line**: SIMT is the right engine for *irregular, decision-dominated, fusion-friendly*
regions at amortizable batch sizes; SIMD is the right engine for *uniform, wide, bulk-movable*
regions and anything a fixed-function unit already does. When both are applicable, count
cross-lane movement and per-element decisions — those two counters predict the measured winner
in every case in the record.
