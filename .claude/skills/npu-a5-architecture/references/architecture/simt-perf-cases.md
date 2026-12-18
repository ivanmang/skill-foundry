# SIMT Performance Casebook (A5 / A6)

> **Purpose**: the per-case measured record behind `simt-kernel-optimization.md`
> and `simt-latency-model.md` — every SIMT-vs-SIMD/SFU comparison in the
> source corpora, organized by kernel family, with the A6 extension for each
> family (what is optimal on A6 and why). Every number is labeled with its
> stack: **[chip]** = Ascend 950PR/950DT silicon (`dav-3510`, CANN ≥ 9.1.0),
> **[A5-sim]** = `Ascend950PR_9599` cycle-accurate simulator,
> **[A6-sim]** = `dav-920r1-vec`/`dav_9201` simulator.
>
> **Metric honesty rules** (apply to every table below):
> 1. Cross-stack numbers are **protocol-valid, not cycle-identical** — SIMT
>    `kernal_total`, CCE `vf_real`, DSL whole-kernel ticks measure different
>    spans on different simulators. Never publish an unlabeled cross-stack
>    winner; compare *bands and premiums*, not single-cell deltas.
> 2. Whole-kernel ticks include launch+scalar floors (~2.2–2.5k); `vf_real`
>    is the VF body only (50–60 for one ADD-class op).
> 3. Every claim below was extracted from measured logs (`kernal_total`,
>    `rvec` busy split, `vf_real_execute_time`, msopprof task duration) —
>    none are instruction-count extrapolations.

---

## 1. The engine boundary, measured (transpose family)

The canonical 3-way: SFU fixed-function (`vnchwconv`) vs SIMD
(`simdvf`/vselr) vs SIMT (per-thread, PAD/SPAD) — the same transpose at
every dtype×shape, kernel ticks [A5-sim] / [A6-sim]:

### 1.1 A5 best-of table

| Shape/dtype | Best engine | Ticks | Runners-up |
|---|---|---:|---|
| f32 32×32 | SIMD simdvf | ~2.0–2.5k | SIMT 2,502 |
| f32 64×64 | **SIMT simt_opt** | 4,189 | SIMD ~4.9–6.4k; vselr 4,960 |
| f32 128×128 | **SIMT** | 8,748 | (vnchwconv loses on f32) |
| f16 64×64 | **SIMT** | 3,627 | — |
| f16 128×128 | **SIMT** | 6,533 | — |
| f16 256×256 | **SIMT** (only PASS) | 42,142 | vnchwconv tmp overflows 256 K UB |
| i8 64×64 | **SIMT** | 3,606 | — |
| i8 128×128 | **SFU vnchwconv_opt** | 5,287 | SIMT close behind |
| i8 256×256 | **SFU vnchwconv_opt** | 13,132 | SIMT loses on int8 at scale |

**Boundary**: floats and half → SIMT from 32 elements up; int8 at ≥128 →
padded SFU path. Small 16/32-element shapes → SIMD (SIMT launch floor
dominates). The `vnchwconv_opt` padding (+32 B src / +64 B tmp row stride)
buys −31% rvec (4,623→3,190; 195→95 cyc/instr) — the §5.2 pad of the
optimization guide.

### 1.2 A6 results (dav-920r1-vec)

| Shape/dtype | A6 best | A6 ticks | vs A5 |
|---|---|---:|---|
| f32 32×32 | SIMD | — | same trend |
| f32 64×64 | **SIMT** | 5,863 | slower than A5 4,189 (higher A6 floor) |
| f32 128×128 | **SIMT** | 6,662 | *faster* than A5 8,748 |
| f32 256×256 | **SIMT** | 8,507 | — |
| i8 128/256 | SFU vnchwconv (padded) | 12,705-class | same winner as A5 |
| f16 256×256 | vnchwconv **FAIL→PASS** | — | UB 384 K fits the tmp |
| corner shapes | — | — | **6 SIMT edge FAILs**: fp16 16-row/col, int8-32/256, half-256 PAD-logic edges |

A6 synthesis: mid shapes (32–128) PASS and track the model; the UB growth
flips half-256 from infeasible to PASS for the SFU path; the SIMT ports
need PAD edge-shape validation (16-row/col, 256-size) — the concrete porting
hazard list. 3-EXU shortens the SIMD RAW chain (83→73 cyc) but the engine
boundary itself barely moves.

---

## 2. Sorts, merge, TopK (A5; A6 = software-only)

| Problem | SFU (HW) | SIMD | SIMT | Verdict |
|---|---:|---:|---:|---|
| sort 16×128 f32 (rvec) | vbitsort **1,569** | bitonic 8,980 | rank **3,691** | HW wins; SIMT = best software (2.2–3.3× over bitonic, 2.2–3.4× behind HW) |
| sort 2×8192 f32 (rvec) | 8,329 | 89,596 | rank **28,131** | same ordering at scale |
| merge (ticks) | vmrgsort4 baseline | — | one-pass rank **1.2–4.2×** faster (median 2.0×) | SIMT merge is the software winner |
| top-k MoE small-K | vbs_vms edges | argmax **2,037** (N128_K3; wins 6/7) | 3,665 | SIMD argmax for tiny K |
| top-k large N | vbs_vms 69,715 | radix **55,158** (N16384_K2048) | 274,446 | radix; simt 3.9–5.1× slower |
| top-k in full pipeline | sfu backend **1.45–4.29×** faster than simt | — | sort body = 93.8% of simt cost | HW when available |

**A6 extension**: SFU sorts are removed (histogram only) — the SIMD radix
(argmax/radix columns) and the SIMT rank patterns become the whole menu.
For small-K MoE on A6, the SIMD argmax ladder stays first choice; the SIMT
rank sort is the fallback when the vector engine is saturated (engine
independence), and the §9.1–9.3 inferred optimizations (ballot compaction,
redux scan) target exactly this family.

---

## 3. The 78-case SIMT port suite (three-way, A5)

All 78 SIMT ports PASS; numbers = `kernal_total` (SIMT, dav_3510) vs
`vf_real` (CCE, Ascend950PR_9599) vs whole-kernel ticks (DSL). Class bands
[A5-sim]:

| Class | n | SIMT band | CCE vf_real | DSL ticks | SIMT premium vs CCE |
|---|---:|---:|---:|---:|---|
| element-wise 1-GM | ~45 | 3,037–3,343 | 52–60 | 2,209–2,417 | floor-dominated (~3.0k floor: rvec 1.5–1.75k + scalar 1.04k + launch 0.52k) |
| element-wise multi-GM/dual-out | 8 | +60–700 over 1-GM | 56–202 | — | one extra GM round-trip ≈ +60 ticks/operand |
| f16+exp chains | 6 | 3,112–3,325 | 96–140 | 2,252–2,364 | exp adds ~30–60 vf_real; SIMT flat |
| casts (int/fp mix) | 10 | 3,037–3,254 | 54–115 | 2,219–2,327 | narrow/widen flat |
| reduce (row-max/softmax-grad) | 5 | 8,229–8,800 | 71–88 | 2,327–2,414 | **per-thread full scan: +5–8k** |
| fused amax+math+quant | 3 | 7,672–11,664 | 90–142 | 2,303–2,502 | scan + exp per element |
| softmax-256 full | 1 | **49,533** | 152 | 2,514 | two scan phases |
| lane-0 serial sum | 2 | 25,226 | 80–90 (cascade) | 2,414 | ~93 ticks/element on one lane |
| gather (indexed) | 3 | 3,815–3,853 | 576 (compaction twin) | n/a | SIMT **coverage** win (CCE dump lacks vf_real; DSL needed new ops) |
| signed-vshrs family | 5 | 3,184–3,251 | **no CCE ST exists** | — | SIMT-only capability |
| b2→b4 (bf16 host cast) | 1 | 3,174 | CCE host-side FAIL | — | SIMT covers CCE gaps |

Notable single rows (determinism twins measured identical PMU):
`relu-clip-64` 3,192 / CCE 54; `sigmoid-half-64` 3,112 / 120; `row-max-64`
8,229 / 71†; `softmax-unroll-256` 49,533 / 152; `group-index-small` 25,226
/ 90; `gather-64` 3,853 / n-a; `adam-apply-one-assign` 3,205 / 56 (3-GM FMA).

**The lesson hierarchy** (causal traces per family in
`simt-scheduling-analysis.md`; band summary in the guide §2.4): (1) the
~3.1k floor makes SIMT non-competitive on regular element-wise at N=64 —
the hypothesis "larger N amortizes" remains unmeasured; (2) reductions lose
catastrophically *without warp primitives* — the traced cause is the
~85 cyc/step serial-chain law (four losers measured at 78.7–90.7
cyc/step); with partition+REDUX/SHFL the scan term collapses (predicted
~3.4k, scheduling-analysis §5); (3) SIMT wins coverage: gather, shifts,
bf16 — the cases the other stacks cannot express or run.

---

## 4. The 77-case TileLang port suite (A5, per-case)

77/77 PASS via the 3-layer pattern (vkernel template → `@pto.jit` explicit
launch → ctypes runner). Launch bodies are line-for-line the DSL op
sequences, so DSL twin ticks are the performance proxy; CCE ticks from 63
log entries (41 map to 19 exact twins). `t/e` = DSL ticks/element [A5-sim]:

| # | case | math | CCE | DSL | t/e | pattern / notable |
|---|---|---|---:|---:|---:|---|
| 1 | acts-ulq-s16-128 | clip ±500 si16 | — | (sib 78) | — | native si16 clamp |
| 2 | acts-ulq-u8-256 | clip 50–200 ui8 | — | 78 | 0.30 | widen→clamp→narrow, 256 lanes |
| 3 | adam-apply-one-assign-64 | y=c+a·b | — | 57 | 0.89 | vmula FMA, 3 inputs |
| 4 | b2-to-b1-cast-64 | (i8)round low byte | 54 | 94 | 1.47 | 3-stage cast chain |
| 5 | b2-to-b4-cast-64 | f16→f32 | 53* | 80 | 1.25 | single vcvt |
| 6 | b2-to-b4-int-cast-64 | si16→f32 | — | (sib 80) | — | needs i32 widen |
| 7 | b4-to-b1-cast-64 | (i8)round(x) | 119 | 65 | 1.02 | wrap-negatives, no clamp |
| 8 | b4-to-b1-uint8-cast-64 | (u8)round(x) | 119 | 65 | 1.02 | identical body |
| 9 | b4-to-b2-cast-64 | f32→f16 | 115 | 55 | 0.86 | simplest narrow |
| 10 | b4-to-b2-int-cast-64 | f32→si32 RNE | 116 | 62 | 0.97 | single fptosi |
| 11 | blk-scale-mul-128 | x·blk-scale | 54 | 54 | 0.42 | host-tiled scale |
| 12 | block-epilogue-quant-64 | bitcast XOR | 52 | 52 | 0.81 | ui32 reinterpret |
| 13 | brc-add-64 | x+s(GM lane0) | 53 | 53 | 0.83 | BRC broadcast load |
| 14 | broadcast-dup-64 | relu+bias | 117 | 55 | 0.86 | DSL −53% (drops vbr/plt plumbing) |
| 15 | clipped-swiglu-64 | silu(min)·clip | 108‡ | 98 | 1.53 | CCE twin f16-interlv FAIL |
| 16 | compute-gelu-tanh-64 | tanh-GELU | — | 96 | 1.50 | poly+sigmoid form |
| 17 | confusion-softmax-grad-64 | g−Σ(g·y) | 84 | 88 | 1.38 | reduce→broadcast |
| 18 | cross-entropy-loss-64 | (x−max)−ln Σ | — | 68 | 1.06 | scalar args |
| 19 | deintlv-f16-128 | even/10, odd/20 | — | 55* | 0.21 | host split (no in-kernel dintlv) |
| 20 | deintlv-mul-64 | x0·x1 | — | 54* | 0.42 | host pre-split |
| 21 | exp-max-deintlv-64 | max(e^x0,e^x1) | ≈69* | 70* | 0.55 | CCE twin in-kernel dintlv |
| 22 | exp-store-64 | e^(αx) f16 | — | 103 | 1.61 | f16↔f32 sandwich |
| 23 | fp16-convert-64 | f16 & 0xF000 | 120 | 62 | 0.48 | DSL −48% |
| 24 | gather-64 | y[i]=x[idx[i]] | — | 76* | 1.19 | vgather (template stub) |
| 25 | gather-repeat-64 | capped j//3 | — | 76* | 1.19 | identical body |
| 26 | gelu-dyn-quant-64 | ui8(q/(amax/127)) | 106 | 125 | 1.95 | slowest t/e: double vdiv+amax |
| 27 | gelu-dyn-quant-ws-64 | x·s + maxval merge | 74 | 80 | 1.25 | dual output, lane0 |
| 28 | gelu-tanh-64 | tanh-GELU | — | 112 | 1.75 | e^{2z} quotient |
| 29 | gelu-v2-erf-post-64 | erf epilogue | — | 59 | 0.92 | erf precomputed |
| 30 | glu-deintlv-64 | x2·σ(x1) | — | 98* | 0.77 | host split |
| 31 | group-index-large-64 | Σ256→lane0 | 80* | 44* | **0.086** | fastest t/e: OOO hides 8-load tree |
| 32 | group-index-small-64 | Σ256→lane0 | 90 | 74 | 0.29 | byte-identical launch |
| 33 | int-widen-128 | i8→i16 | — | — | — | sign extend |
| 34 | int-widen2-128 | i8→i32 | — | — | — | 2-step, N=256 |
| 35 | log-softmax-grad-64 | g−e^x·Σg | — | 70 | 1.09 | Σg scalar arg |
| 36 | log-softmax-v2-64 | (x−max)−ln Σ | — | 68 | 1.06 | max/sum args |
| 37 | masked-fill-64 | x>t ? v : x | — | 54 | 0.84 | runtime scalars |
| 38 | masked-gather-64 | m≠0 ? x : 0 | 54 | 54 | 0.84 | **select, not gather** |
| 39 | muls-blk-128 | copy | 50 | 50 | 0.39 | pure copy (name!) |
| 40 | muls-brc-64 | s·x | 54 | 62 | 0.97 | BRC splat |
| 41 | narrow-int-128 | sat16(round 1000x) | 133 | 68 | 0.53 | DSL −49% |
| 42 | quant-64 | f16(10x+128) | 65 | 91 | 1.42 | affine sandwich |
| 43 | relu-clip-64 | clamp | 114 | 54† | 0.84 | DSL −53% |
| 44 | rotary-64 | RoPE dual-out | 95 | 67 | 0.52 | pad 32→64, 6 GM ptrs |
| 45 | row-max-64 | broadcast max | 71* | 69† | 0.54 | cascade+vbrc |
| 46 | scalar-axpy-64 | αx+β | 117 | 57 | 0.89 | canonical |
| 47 | scalar-fill-64 | αx+β | 117 | 57 | 0.89 | duplicate of axpy |
| 48 | scale-store-64 | f16(1.5x) | 60 | 89 | 1.39 | sandwich |
| 49 | select-gather-64 | idx==2 ? val : 0 | 54 | 54 | 0.84 | select (name!) |
| 50 | sigmoid-grad-64 | g·σ·(1−σ) f16 | 98 | 97 | 1.52 | σ once |
| 51 | sigmoid-half-64 | σ f16 | 90 | 117 | 1.83 | DSL +30% (vdiv mismatch) |
| 52 | silu-grad-64 | = #50 | 98 | 97 | 1.52 | identical math |
| 53–57 | signed-vshrs ×5 | shifts | — | — | — | i16-vs-si32 shift contract |
| 58 | softmax-ce-split-r-64 | loss+bprop | 85 | 93 | 1.45 | dual out, 4 UB bufs |
| 59 | softmax-grad-64 | g−y·Σ(g·y) | 88 | 79† | 1.23 | reassoc vcadd |
| 60 | softmax-unroll-256 | 4×64 tree | 152 | 159† | 0.62 | 38 vecscope ops |
| 61 | split-cast-64 | [e·10+128 \| o·10] | 139 | 70 | 0.55 | DSL −50% |
| 62 | static-quant-block-64 | ui8(round(xs+o)) | 64 | 72 | 1.13 | per-element s,o |
| 63 | store-mxfp8-scale-64 | ui8(round) | 117 | 63 | 0.98 | 4:1 shrink |
| 64 | store-output-unalign-64 | f32→f16 | 113 | 53 | 0.83 | simplest |
| 65 | swiglu-intlv-64 | 2·x1·x2 | 126 | 65 | 1.02 | host split |
| 66 | swish-half-64 | x·σ(x) | 94 | 119 | 1.86 | silu w/o gate |
| 67 | threshold-select-64 | x>0 ? g : gx | 57 | 57 | 0.89 | scalar→vector cmp |
| 68 | vf-compute-data-mxfp4-256 | x·s pairs | 64 | 56 | 0.22 | hand-unrolled chunks |
| 69 | vf-compute-max-exp-mxfp4-64 | max abs exp | 93 | 44† | 0.34 | lane-0 select |
| 70 | vf-compute-scale-mxfp4-64 | maxval/6 | 119 | 65 | 1.02 | scalar-only |
| 71 | vf-process-swiglu-group-quant-64 | fused silu·x·127/amax | 142 | 100† | 1.56 | fused swiglu+quant |
| 72 | vf-process-swiglu-mxfp8-invscale-64 | e/o·(448/amax) | 184 | 107† | 0.84 | 2×amax cascade |
| 73 | vf-process-swiglu-vf-64 | silu·x f16 | 96 | 96 | 1.50 | canonical |
| 74 | vf-process-swiglu-vf-quant-64 | silu·x·w | 100 | 120 | 1.88 | no quant ops (name!) |
| 75 | vf-shift-vector-64 | x−max(r0,r1) | 58 | 58 | 0.45 | cross-row max |
| 76 | vf-swiglu-64 | silu·x f32 | 90 | 90 | 1.41 | f32 baseline |
| 77 | vf-swiglu-quant-64 | = #76 | 90 | 90 | 1.41 | placeholder dup |

Coverage: 52/77 rows carry twin tick data (19 exact CCE+DSL, 33 doc pairs,
16 DSL-only); 9 floor-band single-op rows have none (vshrs×5, int-widen×2,
acts-ulq-s16, b2-to-b4-int).

**Family verdicts** [A5-sim]:
- **CCE-vs-DSL**: bulk within ±10%; DSL −40…−63% on element-wise where CCE
  carries predicate/BRC plumbing (broadcast-dup 117→55, relu-clip 114→54,
  fp16-convert 120→62); DSL +19…+40% only where VMI coverage gaps force
  workarounds (multi-stage casts 54→94, sigmoid-half vdiv 90→117).
- **Cost anatomy** (matches latency-model §2): one ADD-class op = 50–59;
  one LNEXP/SLIDE op = 60–95; compound σ chains = 90–125; slowest per
  element = double-vdiv + amax + wrap (gelu-dyn-quant 1.95); fastest t/e =
  amortized overhead (group-index-large 0.086 over 512 elements).
- **Per-element recipe**: ≥128 elements per vector op, ≤1 serialized
  special op, host pre-shaping (tile/BLK, deintlv splits, 32→64 padding).
- **Name ≠ math in 7 cases** — the golden generator is the source of truth,
  not the case name (relevant when quoting numbers).

**SIMT connection**: these DSL twins are exactly the vector twins the
78-case SIMT suite (§3) competes against; the tilelang ports themselves have
no tick logs yet (in-process PASS only) — the open measurement TODO flagged
by the port authors.

---

## 5. Micro-benchmarks (the constant tables) [A5-sim]

One 64×128 f32 tile (32,768 B), VF body cycles:

| Test | Cycles | Derived |
|---|---:|---|
| LDS+STS B32 copy | 976 | 107–117 B/cyc UB port |
| LDS+STS B64 copy | 1475 | 1.5× worse (subbank serialization) |
| LDS+STS B128 copy | 2312 | 2.4× worse |
| LDG+STG B32 copy | 5874 | 12.4–12.8 B/cyc; ~550 cyc/issue latency arm |
| 2R+1W add | 1419 | read:write shifts optimum to (256,4) |
| thread sweep | 957 (1024thr) → 17–20k (32thr) | ≥512 thr to keep ports busy |
| bank conflict | 1107 → 3760 | 3.4× for 256-B/512-B strides |
| merged same-8B | 1078–1081 | same-address/same-8B merging is free |

[chip] additions: block overhead 1.455 µs → 15.996 µs (1→1024 blocks);
2048-thread/16-reg spill = 24 B stack (−12% when fixed); D-cache hints
−10.4% task; atomics: UB 48× GM, hierarchical histogram 53×, sector padding
27×, no-return 2.64×, int32 vs int64 31×; int div → magic number −11.4%;
ldcg/ldca/stcg −10.4%; second VF call +12%.

---

## 6. Chip transpose ladder [chip]

(1024×1024 f32, 64 cores — the optimization-guide §5.4 worked example;
task duration µs): copy 6.262 → naive 36.337 → UB-staged 28.190 →
persistent 27.113 → 1024thr 23.912 → **UB-pad 15.152** → **double-buffer
12.074**. Final 3.01× over naive, 1.93× the copy ceiling; the two biggest
wins are layout steps.

---

## 7. On-device quant/MoE/MHC ports (950DT) [chip]

ASC TileLang kernels ported to VMI (VL 64/256, persistent SoftPipeline):

| Family | Cases measured | VMI vs ASC | Notes |
|---|---:|---|---|
| cast_back (e4m3→bf16/f32) | 100% pass | up to **3.2×** (~3.2 TB/s, near HBM peak) | regular streaming = VMI wins |
| swiglu forward/backward | 100% | ~2.0× | fused exp/div chains |
| MHC post / pre_apply_mix | 100% | matches/beats | FMA chains, brc loads |
| per_token quant | 45% | 0.36–1.0× | N=8001 tail shapes lose |
| per_channel | 41% | — | e4m3 rescale SF layout gap |
| per_block | 54% | — | FP4/e2m1 unavailable |
| multilayer_recompute | **0%** | **0.24–0.32×** | large persistent tiles — the open TODO |
| topk_gate | E≤384 ok | E=512 0.66× | argmax fold; PTOAS parse bug |

Lesson: VMI matches ASC on regular streaming shapes and loses on
irregular/large-tile cases — the mirror image of the SIMT boundary (§1, §3):
regular → vector paths; irregular → SIMT.

---

## 8. DSL-vs-CCE at production shapes (147 kernels) [A5-sim]

Full-stack corpus verdict at Rows=128: bulk ±10%; exact ties 183–313 cyc
(AdamMulAddDst, ActMinMaxClamp, B4ToB2Cast, WeightQuantBmmV2BlockStore).
Concern gaps (>50%) are VMI-coverage issues: B4ToB2IntCast +114% (no
f32→i32), intWiden2 +108%, FusedBiasLeakyRelu +66% (VLRELU), AmaxPerBlock
+352% (no vcgmax → 4×vcmax+4×vsel). DSL wins: quantKernel −80% (auto-fused
MXFP8), ConfusionSoftmaxGradArV2 −65% (nburst), PackHigher −63%,
GroupNormSwishGrad −58%, rotary −56%, deintlvF16 −44% (HW dintlv 6 vs 28
EXU instrs). Merge-mode design space: A5 ZEROING u1–u4 (ILP-saturated
~1.50 IPC), A6 MERGING u4 global optimum 468 cyc (IPC 1.37) — u8 spills on
A6 (+179%); the u8 cliff is 32-architectural-VREG live-range pressure
(SMEM_BAR>0 ⟺ merge∧u8, perfect classifier over 80 cells).

---

## 9. A6 measured suite (quant family) [A6-sim]

A6 wins 10 of 14 comparable cases; A6-only capability DequantHiF4 (269/501
SIMD ticks):

| Kernel (case) | A5 SIMD | A6 SIMD | Δ |
|---|---:|---:|---:|
| QuantBf16toMXFp8 (128×128) | 848 | 819 | −3.4% |
| QuantFP32toMXFp8 | 1,442 | 982 | **−31.9%** |
| QuantBf16toMXFp4 | 1,025 | 567 | **−44.7%** |
| QuantBf16toMXFp4 (128×256) | 1,550 | 1,044 | −32.6% |
| QuantFP32toMXFp4 | 1,431 | 1,180 | −17.5% |
| QuantBf16toNVFp4 | 1,143 | 699 | −38.8% |
| DequantMXFp8→FP32 | 580 | 487 | −16.0% |
| DequantMXFp8→BF16 | 514 | 555 | +8.0% |
| AbsReduceMax (128×256) | 462 | 553 | **+19.7%** |
| Square sq16 / sq32 | 841 / 800 | 931 / 731 | +10.7% / **−8.6%** |

A6 drivers visible in the numbers: FP4/FP8 convert chains win big (native
FP8 convert support + MODE_MERGING pack); the AbsReduceMax regression is
the v2-lowering tax (vcgmax → 2 instructions, one on LNQ); sq16 vs sq32
split shows the 16-B subbank alignment preference. Scalar PMU on the square
kernel shows the A6 bottleneck: `ld_hazard_cycle` 2413 / `icache_miss_cycle`
3571 vs rvec busy 247 — **scalar address generation is the A6 limiter**,
which the POST_UPDATE addressing transform (LSU-side address update) removes.
`rvec_veccore0_simt_busy_cycle = 0` on these logs confirms the A6 quant
suite is pure SIMD/VF — the SIMT measurements for A6 live in §1.2.

**A6 porting recipe** (from the A6 branch, 14 kernel families): pto-isa
headers first + `dav-920r1-vec` flag; POST_UPDATE LSU addressing (universal
transform); vcvt MODE_MERGING vor-tree folding (4 FP8 kernels, −192 instr);
vintlv-free dequant via UNPK4_B8+INTLV_B32 (HiF4 −33/−34%); vsldb 32-B
scale-buffer padding (5 bf16 variants); setdev-before-pto init order;
env-driven target. Per-kernel diffs: 2 byte-identical (compiler-only
twins), 12 with optimized A6 paths (~140–250 changed lines each).

---

## 10. Top-10 SIMT-potential conversions (vector-emulation cases)

Cases in the 164-case corpus that implement natively-SIMT algorithms with
vector emulation — ranked by expected SIMT upside (structural analysis,
per-case reasoning):

| # | Case family | Vector emulation today | SIMT native form |
|---|---|---|---|
| 1 | radix top-k (DSA lightning indexer) | chistv2 histogram in vreg lanes + vsqz compaction + vstur/vstar, 11 stages | warp ballot+popc compaction, per-lane probe |
| 2 | equal-gather compaction | vsel full-width + zero tail (no true compaction) | ballot mask → compacted scatter |
| 3 | scatter-add grad | vscatter + atomic emu | per-thread UB/GM atomics (48× rule) |
| 4 | expert-token histogram | FNV lanes + dhistv2 | warp-local redux histogram |
| 5 | index statistics (hash) | multi-pass hash + sort | warp hash + CAS lock pattern |
| 6 | sparse-slice filter | predicate round-trips via UB | ballot + popc prefix |
| 7 | gather with computed indices | 2-phase UB materialization of indices | per-lane index math, 1 phase |
| 8 | element gather (bounds-checked) | vci flaky + precomputed index vectors | per-lane clamp + LDG |
| 9 | scatter-nd unique-ID | atomic_max mask (already SIMT in production) | keep (already optimal) |
| 10 | repeat-interleave / reverse-seq | f32-bridged division + UB round-trip | per-lane counts, direct gather |

The expressibility gaps (chistv2/vsqz/vstur/psts missing in VMI; vcvt part
missing → 1.28–2.41×; vmulscvt → 1.25×) are all *vector-side* problems that
SIMT mode solves natively (ballot/popc/redux/per-lane branches) — see the
guide §7.2a and §9.1–9.3.

---

## 11. A6 extension: what is optimal per family, and why

| Family | A5 optimum | A6 optimum | Why it moves |
|---|---|---|---|
| Element-wise stream | SIMD/MTE | SIMD (bigger win) | 3-EXU + FP8 native converts (−31…−45%); SIMT floor higher (scalar baseline 3.0K vs 1.0K) |
| UB transpose f32/f16 | SIMT PAD/SPAD | SIMT (mid shapes), validate edges | UB 384 K; same pad formulas (odd-coprime survives 32 banks); 6 edge FAILs to test |
| UB transpose i8 ≥128 | SFU vnchwconv_opt | SFU padded (unchanged) | fixed-function path retained for narrow dtypes |
| Sort | SFU vbitsort/vmrgsort | **SIMD radix / SIMT rank** | SFU sorts removed on A6 |
| TopK small-K | SIMD argmax | SIMD argmax (unchanged) | ladder is engine-symmetric |
| Gather/scatter | SIMT | SIMT (more headroom) | DDR ×2.5 shrinks the GM-latency arm; MSHR 384 raises MLP |
| Hash tables | SIMT warp-cooperative | SIMT (unchanged pattern) | atomics/SHFL costs static |
| Histogram | SFU dhistv2 / UB atomics | SFU histogram stays + SIMT redux | histogram is the one SFU survivor |
| Quant FP4/FP8 | SIMD (workarounds) | SIMD (native) | vcvtff family under `__NPU_ARCH__==9201` |
| Fused swiglu+quant | SIMD/VMI | SIMD/VMI (u4 MERGING) | merge-mode flip; PK2 pack-in-store 61% of peak |
| Predicated select | ZEROING+vor | native MERGE (u4) | A6 predication in HW; u8 cliff from VREG live ranges |
| Broadcast (scalar→vector) | vselr (slow) / E2B | **E2B / BRC** (vselr 2.2–3.9× slower) | A6 LSU modes; compiler default is the slow one — override |
| Warp collectives | REDUX/SHFL/VOTE | same + REDUX = 2-instr cascade | budget 2 issue slots per reduction |
| Fused SIMT pipelines (engram-class) | B≥4 D≤256 wins | wider D wins more | D-cache 1 port but deeper miss pipe |

**The A6 grand picture**: SIMD gets stronger on regular data (3rd EXU,
native FP8, merge predication), the SFU retreats to histogram-only, and
SIMT's territory *widens* — every sort/compaction/histogram-adjacent job
that A5 gave the SFU becomes software, and SIMT is the only engine with
native compaction semantics (ballot+popc) and per-lane branches. The
measured A6 SIMT surface is still thin (§1.2 + validation edges); the
latency model's A6 parameter table (§3 of that doc) is the tool for
predicting before porting.

---

## 12. Cross-references

- Techniques → `simt-kernel-optimization.md` (all sections keyed to these
  numbers); prediction → `simt-latency-model.md` (validation table §4);
  execution model → `simt-model.md`; D-cache → `simt-dcache.md`;
  engine-selection evidence → `simt-vs-simd.md`.
- Methodology gems used throughout: per-instruction `real/bw/ipc` from
  camodel log pairing; `--cce-res-usage` spill check; device `clock()` for
  sub-msopprof effects; contiguous-copy ceiling per shape; 2% noise band on
  A/B; deterministic-twin PMU equality as the accounting check.
