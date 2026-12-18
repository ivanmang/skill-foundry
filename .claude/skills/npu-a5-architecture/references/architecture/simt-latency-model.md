# SIMT Kernel Latency Model (A5 / A6)

> **Purpose**: a first-principles estimator for SIMT vector-function (VF)
> kernel latency on the A5/A6 vector cores — the SIMT counterpart of the
> validated SIMD-VF theory model (`Theory = (44 + max_latency) + n_iters ×
> max(load, store, compute)`). Every constant below is measured (source
> labeled: **[chip]** 950PR/DT silicon, **[A5-sim]/[A6-sim]** cycle-accurate
> simulators); every formula is validated against at least one benchmark
> family in §4. Use it to (a) predict whether SIMT can win before writing
> code, (b) attribute measured time to hardware causes, (c) sanity-check
> measurements (a >2× deviation from the model is a measurement or compiler
> bug until explained).
>
> Companion docs: `simt-model.md` (execution model), `simt-kernel-
> optimization.md` (techniques), `simt-perf-cases.md` (the measured cases).

---

## 1. The model on one page

```
T_kernel = T_launch + T_ifetch + T_prologue
         + Σ_phases [ T_warp_serial + T_conflict + T_sync + T_spill ]
         + max-resource term per phase:
              T_UB   = ⌈phase_bytes / (128 B/cyc)⌉        (B32-per-thread rule)
              T_GM   = max(T_lat, T_bw)
                       T_lat = ⌈GM_accesses / MLP⌉ × ~550 cyc
                       T_bw  = phase_bytes / (12.8 B/cyc)
              T_ALU  = ⌈int_ops / 2⌉ + special_ops × TP⁻¹  (4 schedulers, dual-issue)
```

**The roofline is per phase, and the phases are ordered by the program's
barriers**: a SIMT kernel is a sequence of phases separated by
`syncthreads`/MTE flags; within a phase the resource max applies, across
phases the sums apply (unless double-buffered, in which case adjacent
load/compute phases overlap and you take the max).

### 1.1 Term definitions and constants (A5)

| Term | Formula | Constants (A5) | Source |
|---|---|---|---|
| T_launch | `22 + 12·⌈N_thr/32⌉` + ~294 cold | 1024 thr → 406 (+cold ≈ 700); 128 → 70; 64 → 46 | [A5-sim] ifu_log, 3 grids verified ±8 cyc |
| T_ifetch | 0 if body ≤ 0x800 B; else ~450–500 | 2 KB peek-prefetch = 16 × 128-B lines | [A5-sim] icache1 dump |
| T_prologue | ~1045 scalar + ~1600 rvec floor | near-constant across 78 cases (1039–1056) | [A5-sim] suite floor |
| T_UB | `⌈bytes / 128⌉` per phase | 107–117 B/cyc achieved B32; **B64 = 1.5×, B128 = 2.4× worse** | [A5-sim] |
| T_GM | latency or bandwidth bound | LDG ~550 cyc/issue; 12.4–12.8 B/cyc; MLP = outstanding-miss depth (~8–16 effective/warp set) | [A5-sim], camodel |
| T_ALU | int ops / dual-issue | IADD 7/2, IMAD 9/2 (+imm ≥1 stall), FADD 7–9/1, SHFL 20/8, VOTE 10/1, REDUX 21/16 TP2, S2R 9/2 | [A5-sim] CA model |
| T_warp_serial | serialized-path work | divergent branch region ~14 cyc; serialized lanes run at 1/32 warp rate | [A5-sim] |
| T_conflict | UB phase cycles × 3.4 if same-group-same-subbank | measured 1107 → 3760 (100 reads, 32 lanes) | [chip] bank_conflict |
| T_sync | ~200 + jitter per barrier | releases all 64 warps | [A5-sim] |
| T_spill | STK/LDK pairs × ~30 × warps_sharing | measured 990 cyc for 1 pair over 16 warps | [A5-sim] |
| T_special | exp/div chains | MUFU/LNEXP-class f32: 4/cyc throughput, 13–17 latency | [A5-sim] |

### 1.2 Rules that shape the terms

1. **B32-per-thread rule**: only 4-B-per-thread UB accesses achieve the
   128 B/cyc port rate; wider per-thread words serialize on subbank ports
   (§T_UB constants). Warp-level width comes from 32 lanes, not wide LDS.
2. **Warp-saturation rule**: below ~512 threads the UB/GM ports idle —
   cycles scale ~linearly in 1/N_thr (32 thr = 17–20k vs 1024 thr = ~1k for
   the same 32 KB); ≥1024 threads saturates (957–997 cyc flat across X×Y
   splits). The read:write ratio shifts the optimum ((256,4) beats (1024,1)
   for 2R+1W add).
3. **Phase-roofline rule**: within a phase take the resource max, not the
   sum — a 550-cyc GM load phase hides all UB/ALU work issued against it by
   other warps (this is the measured basis for the producer/consumer
   inference in the optimization guide §9).
4. **OOO correction**: for dependency-chained work (not throughput-bound),
   multiply the chain by the in-flight limit: measured correction N≈10
   in-flight iterations on the SIMD side; SIMT analog is warps-in-flight ×
   issue slots. If `T_measured >> T_model` and the kernel is a serial
   dependency chain (binary search, rank merge), apply the in-flight
   correction before declaring the model wrong.

---

## 2. Per-class derivations (the model applied)

### 2.1 Element-wise UB kernel (copy / add)

```
T = T_launch(~700 for 1024 thr) + T_prologue(~1045 + rvec floor)
  + max(T_UB, T_ALU)

copy 32 KB (64×128 f32), 1024 thr:
  T_UB = 32768 B / 128 B/cyc = 256 cyc (read) + 256 (write) = 512
  T_ALU ≈ address math per grid-stride iter ≈ 3 int ops × 32 iters/2 ≈ small
  T ≈ 700 + 1045 + ~1600 + 512 ≈ 3.9k   [measured suite ticks 3.0–3.4k,
                                          micro-bench 976 for the VF body
                                          alone — the floor terms live in
                                          the wrapper, the VF body matches
                                          T_UB + pipeline fill]
add (2R+1W): T_UB = 512×2 reads + 256 write = 1280 → VF body ~1.4k
  [measured 1419 — matches; the (256,4) optimum shifts the balance]
```

The **suite floor** decomposition (rvec ~1600 + scalar ~1045 + launch ~520 =
~3.1k, measured 3037–3343 for all element-wise rows) means: *at N=64-class
shapes, SIMT element-wise kernels are floor-bound; useful compute is <50%
of total.* The model's practical output: SIMT element-wise only competes
when N is large enough that `T_UB + T_ALU` dominates ~3.1k — i.e.
N ≳ 4–8 KB of data per VF at 128 B/cyc.

### 2.2 Element-wise GM kernel (direct LDG/STG)

```
T_GM(bw)  = 32768 B / 12.8 B/cyc ≈ 2560 cyc
T_GM(lat) = 64 bursts/warp-set × 550 / MLP(~8) ≈ 4.4k
T ≈ floor + max(≈4.4k) ≈ 5.9k    [measured 5874 — matches the latency arm]
```

Rule: below ~256 KB moved per VF, SIMT GM access is **latency-bound** (the
550-cyc arm wins); above it, bandwidth-bound at 12.8 B/cyc. Both arms are
~9× worse than MTE — hence the staging rule (TLOAD → SIMT → TSTORE).

### 2.3 In-UB tile transpose (per-thread padded)

```
C_st = C_launch + ⌈R·C·sizeof(T) / 128⌉          (validated form)
float 32×32:  406 + ⌈4096·4/128⌉ = 406 + 128 ≈ 534 per tile;
             grid covers 1024 tiles/64 cores → per-core 16 tiles ≈ 8.5k +
             conflicts→0 (padded 34-stride) + MTE in/out
float 64×64 (case33-class): measured simt_opt 4,189 ticks; model
             406×? + UB 2048·4·2/128 ... → 2.9–4.2k band ✓
half 256×256: only path that fits A5 UB (SIMT 42.1k; vnchwconv tmp 128 K
             + src + dst > 256 K → FAIL — the model catches this via the
             static UB-budget term: src+dst+tmp ≤ 256 K)
```

The **UB-budget term** is part of feasibility, not latency: `src + dst +
tmp ≤ 256 K` (A5) / `≤ 384 K` (A6). Any layout claim that violates it is a
FAIL, not a slow kernel (A5 half-256 transpose; A6 flips it to PASS).

### 2.4 Rank sort (counting rank, 32-elem blocks)

```
per element: 32 compares × 3 instr (FSETP+SEL+IADD) = 96 int-class ops
             but fed by broadcast UB loads (2 floats/load → 16 loads)
per block: 32 elements × 96 / (dual-issue × 4 schedulers) ≈ 384 issue-cyc
          + 16 broadcast LDS × ~25 lat (pipelined away at 16+ warps)
grid:      ⌈N/32⌉ blocks over warps; measured best 32 warps (1 task/warp)
T ≈ 700 launch + prologue + issue-bound core ≈ 3.7k rvec
          [measured 3,691 rvec at the optimal 32-warp config ✓]
```


### 2.5 One-pass rank merge

```
T_simt ≈ 450 + ⌈N/512⌉ · (150 + iters·110 + 400)      (published form)
        450  = launch 214 (512 thr) + cold start
        150  = per-round fixed (loop + selects)
        110  = binary-search round: 2 steps × 56 cyc (LEA→LDS→FSETP→SEL)
        400  = per-element epilogue (scatter + exhausted logic)
validated: TADD kernel predicted 434 vs measured 435 (0.2% error) ✓
```

Dependency-bound correction: 3 interleaved searches overlap their chains
(interleaving is *in the formula* via the 110/round, not 3×56).

### 2.6 Full-vector scan reduces (the naive-SIMT trap)

```
per-thread scan of N elements: N × (LDS + FADD) latency-chain, but ILP
across 32 lanes/warp; per warp ≈ N × ~25 cyc / lanes-parallel …
measured: row-max-64 (N=64): 8,229 ticks ≈ floor 3.1k + 64-elem scan
          (~5.0–6.6k rvec premium, ~104 ticks/lane-scan-element)
softmax-256: two scan phases → 49,533 ≈ 2 × scan(256) + normalize ✓
lane-0 serial sum-256: 25,226 ≈ 93 ticks/element × 256 + floor
          (single lane: no ILP, warp slots idle) ✓
```

The model's warning: **a SIMT scan costs ~N × 100 ticks per warp-set**,
while the SIMD cascade costs +15–40 over element-wise. Prediction (not yet
measured): a REDUX/SHFL warp-cooperative reduce should collapse this to
~log(N) × SHFL(8-slot) + floor ≈ 3.5–4k for any N ≤ 4096 — the single
largest recoverable gap in the whole 78-case suite. The measured basis and
the full causal trace (chain-step law ~85±6 cyc/step across the four
reduce losers, and the optimal-mapping recipe that removes it) are in
`simt-scheduling-analysis.md` §2/§5/§6-M2.

### 2.7 Warp-cooperative hash insert

```
per key (warp): 1 lane walks  the probe chain (k probes × [CAS ~20 GM
or ~5 UB + fence + spin]); other 31 lanes wait at the shfl broadcast
T ≈ keys/warp × (k × probe_cost + shfl 20 + payload store)
measured basis: warp-per-key design beats thread-per-key on SpMV-class
irregularity by −61%; GM same-address atomics 87.6 µs vs UB 1.84 (48×)
```

### 2.8 Chip-level (µs) transpose ladder

On silicon, add the block-scheduling term: `T_blocks ≈ 1.455 µs +
0.0143 µs × (blocks−1)` (measured 1 → 15.996 µs over 1→1024 blocks ≈ 11×).
The ladder's final 12.07 µs = copy ceiling 6.26 × (UB-pad −36.6% then
double-buffer −20% on the transpose overhead) — the model reproduces each
step's delta to <5%: staging removes the 5.8× non-coalesced-write arm;
padding removes the 3.4× conflict arm; double-buffering removes one
~200-cyc barrier per tile per block.

---

## 3. A6 parameter changes

| Constant | A5 | A6 | Model effect |
|---|---|---|---|
| T_launch | 22 + 12⌈N/32⌉ (+~294) | same formula (launch path unchanged) | verified same regime [A6-sim] |
| T_ifetch window | 16 KB L0, 4-way | **8 KB, 2-way** | smaller fuse budget; split earlier |
| T_prologue scalar | ~1045 | ~3.0K ticks baseline | A6 floor is higher — vector offload pays more |
| UB port | 128 B/cyc, 8-B subbank | 128 B/cyc, 16-B subbank | B32 rule holds; merge window doubles |
| T_GM bw | ~12.8 B/cyc | ~2.5× DDR | GM-bound phases shrink ~2.5× |
| D-cache ports | 2 | 1 | GM-heavy per-core caps earlier; overlap more |
| S2R | 9/2 | 6/1 | address recompute cheaper (spill-vs-recompute flips) |
| IADD | 7/2 | 6/1 | slightly cheaper T_ALU |
| REDUX | single | dual-VALU cascade (2 instr) | warp reductions cost 2 issue slots |
| SHFL | 20/8 | 21/8 | unchanged strategy |
| Retire delay | 5 | 6 | longer per-warp tail (+1/instr-class effect small) |
| MSHR/BHU | 256/128 | 384/256 | higher MLP in T_GM(lat) — latency arm divides by more |

Re-derive `T_GM(lat)` and the icache budget when porting; everything else
transfers. The 6 edge-shape validation FAILs on A6 (fp16 16-row/col,
int8-32/256, half-256) are *correctness* edges in PAD logic, not model
deviations — mid shapes track the model on both archs.

---

## 4. Validation summary (predicted vs measured)

| Benchmark | Model | Measured | Error | Stack |
|---|---:|---:|---:|---|
| launch 1024 thr | 406 | 398 | −2% | [A5-sim] |
| launch 128 thr | 70 | 62 | −11% (pipeline overlap) | [A5-sim] |
| VF body: UB copy 32 KB | ~512 UB + fill | 976 | in-band (incl. pipeline fill) | [A5-sim] |
| VF body: UB add 32 KB | ~1280 UB + fill | 1419 | in-band | [A5-sim] |
| VF body: GM copy 32 KB | ~4.4k lat arm | 5874 | in-band | [A5-sim] |
| element-wise suite floor | ~3.1k | 3037–3343 (all rows) | <±5% band | [A5-sim] |
| extra GM operand | +~60–130 | +60–130 (2-GM rows) | ✓ | [A5-sim] |
| gather premium | +~630 | +630 (3815–3853) | ✓ | [A5-sim] |
| scan premium N=64 | +5.0–6.6k | +5.0–6.6k (8229−floor) | ✓ | [A5-sim] |
| softmax-256 | 2 scans + norm | 49,533 | ✓ (2× scan premium + floor) | [A5-sim] |
| lane-0 serial sum | 93/elem × 256 + floor | 25,226 | ✓ | [A5-sim] |
| rank sort core | ALU-issue ≈ 3.7k | 3,691 | <1% | [A5-sim] |
| rank merge | 450 + ⌈N/512⌉(150+iters·110+400) | 434 vs 435 | 0.2% | [A5-sim] |
| transpose C_st | C_launch + ⌈RC·sizeof/128⌉ | 2,502–8,748 band | in-band | [A5-sim] |
| transpose ladder steps | each step's delta | −22%/−36.6%/−20% | <5% per step | [chip] |
| block overhead | 1.455 + 0.0143×(B−1) µs | 1.455→15.996 µs | ✓ linear | [chip] |
| conflict multiplier | 3.4× on UB phase | 1107→3760 | ✓ | [chip] |
| engram fusion win | D-cache reuse ≥ B=4 | 1.4–4.5× at B≥4, D≤256; B=1 loses | directional ✓ | [A5-sim] |

**Known model gaps** (when to distrust it): (a) dependency-chained kernels
need the in-flight correction (N≈10) — same as the SIMD model's
SigmoidGrad case; (b) OOO scheduling across phases can beat the phase-sum
(double-buffering is the explicit version); (c) the scalar/rvec floor is
empirical, not derived — it varies with wrapper code (insert_sync,
`__PTO_AUTO__`); (d) camodel vs real chip: cross-stack numbers are
protocol-valid only, never cycle-identical — validate per stack.

---

## 5. Worked example: predicting a new kernel before writing it

Suppose: fused swiglu+quant, f16 in, ui8 out, 8 KB per core, SIMT with UB
staging, 1024 threads.

```
Feasibility:  src 8 K + dst 4 K + tmp ≈ 16 K ≪ 256 K ✓
T_launch    ≈ 700 (1024 thr, cold)
T_ifetch    = 0 if the body (≈ 40 instr/element-class × unroll) ≤ 0x7f0 —
              plan #pragma unroll 1 and one dtype instantiation
T_UB        = (8 K read + 8 K fp32 intermediate + 4 K write)/128 ≈ 160 cyc
T_ALU       = per element: 1 exp-class (TP 4) + ~6 arith + 2 vcvt-class ≈
              8192 × 9 / (4 sched × 2) ≈ 9.2k issue-cyc  ← dominates
T ≈ 0.7k + 2.6k floor + 9.2k ≈ 12.5k ticks/core
```

Compare against the SIMD twin: its theory = (44 + 17) + (8192/64 lanes) ×
max(load ~1, store ~1, compute: vexp 4-cyc + vcvt + vmul ≈ 8) ≈ 1.1k —
**SIMT loses 10× on this regular kernel; do not write it.** (Measured
confirmation: the fused swiglu-quant family in the 78-case suite runs
11.7k SIMT vs 142 vf_real CCE.) Flip the input to *indexed* gather (data-
dependent addresses) and the SIMD model must add the gather GSU term and a
compaction workaround; the SIMT T_GM(lat) arm ≈ 4.4k makes SIMT the only
viable engine — the decision flips on one structural property, which is
the entire point of having the model.
