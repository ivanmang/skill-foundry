# SIMT Kernel Optimization Guide (A5 / A6)

> **Scope**: how to write optimized SIMT kernels on the A5 and A6 vector cores —
> launch configuration, memory-path optimization, **UB swizzling and bank-conflict
> avoidance**, warp-level programming, and code recipes in three flavors
> (PTO/CCE C++, VMI/ptodsl, TileLang). Every rule below is backed by a measured
> number; every measured number is labeled with its source:
> **[chip]** = Ascend 950PR/950DT (`dav-3510`, A5-class silicon, CANN ≥ 9.1.0),
> **[A5-sim]** / **[A6-sim]** = cycle-accurate simulator (`Ascend950PR_9599` /
> `dav-920r1-vec` `dav_9201`).
>
> **Prerequisites**: read `simt-model.md` (warps, MRF, scheduler, 14-condition
> issue gate) and `simt-dcache.md` (UB carve-out D-cache, MROB/BHU miss path)
> first. This guide is the *how-to* layer on top of those *what-it-is*
> references. Companions: `simt-scheduling-analysis.md` (the causal layer —
> each family's computing graph traced through the scheduling machinery to
> its measured number, with the optimal mapping per family),
> `simt-latency-model.md` (predict a kernel's cost
> before writing it — the estimator with its validation table) and
> `simt-perf-cases.md` (every per-case measured comparison behind the rules
> here, with the A6 extension per family).

---

## 1. The decision boundary: SIMT vs SIMD vs SFU vs hybrid

Before optimizing, confirm the engine choice. The measured boundary rule from
123 classified production kernels (49 SIMT-suitable of 75 vector patterns, plus
16 of 48 TileLang ports):

> **If memory access or control flow is data-dependent → SIMT.
> If it is regular and contiguous → SIMD (VF vector) or MTE (pure movement).**

| Pattern family | Best engine | Evidence |
|---|---|---|
| Element-wise on contiguous data (add/exp/gelu/quant cast) | SIMD | wide vector lanes, no scheduling overhead |
| Regular reduction, matmul-adjacent | SIMD / Cube | hardware reduce + Cube units |
| Contiguous GM↔UB movement | MTE (TLOAD/TSTORE, `asc_copy_*`) | DMA beats per-thread copy ~9× (§3.2) |
| Gather/scatter per element | **SIMT** | hardware VGATHER2 exists (25 cyc/64 lanes) but variable-length packing (vstur ISU deadlock) and GM scatter (no VF→GM store; MTE3 is block-granular) are unexpressible |
| Data-dependent branches per element | **SIMT** | SIMD masking executes both paths serially |
| Sort / TopK / rank / permutation | **SIMT** (A6) / SIMT+SFU (A5) | §7.3; A6 drops fixed-function sorts |
| Hash table, MoE routing, histogram | **SIMT** | atomics + branchy probing |
| UB-level tile transpose with swizzling | **SIMT** | per-thread padded addressing (§5.4) |
| Irregular + regular mix in one kernel | **hybrid** | SIMT does the irregular part, SIMD/MTE the regular part, in the same kernel |

Hybrid evidence [chip]: `gather+adds` (SIMT gather + SIMD contiguous add),
`matrix_transpose` (MTE GM↔UB + SIMT swizzled in-UB transpose),
`hash_table_mte_queue` (SIMT CAS probing + MTE ring-queue value copy,
**1.71–2.87×** over SIMT-direct-GM at dim 16→256), `adaptive_max_pool3d_grad`
(SIMT argmax scatter + SIMD zero-fill), and the production
`scatter_nd_update` family: `__VEC_SCOPE__` SIMD computes flat output
offsets (`Arange`+`Muls`+gather lookup), then a `__simt_vf__` kernel builds
the deterministic update mask with per-thread `asc_atomic_max` (unsorted and
sorted-by-unique-ID variants) and writes the variable-index map with
per-thread direct stores — SIMD for regular index math, SIMT for the
atomic/branchy mask, in one op.

**Forward roadmap** (compiler/vmi slides): automatic SIMT parallelization and
SIMT→SIMD vectorization are planned compiler features; mem_bar is removed on
newer cores; and a future generation **cuts the SIMD-SFU transpose
entirely**, implementing it via SIMDVF/SIMTVF instead of the fixed-function
path — the swizzled SIMT transpose patterns in §5 are the durable skill.

**Quantified cost of choosing wrong** [chip]: a SIMD branch-mask chain kernel
spends `aiv_vec_time` 509.99 µs where a SIMT version needs 301.47 µs
(−40.9%) — per-element branches on SIMD pay the both-paths tax; conversely a
SIMT element-wise stream pays ~9× vs MTE for movement (§3.2).

### 1.1 The expressibility gap (why SIMT also wins at the compiler layer)

A 164-case CCE/VMI/DSL corpus audit found the *entire* high-level corpus is
SIMD-VF — but at least 15 of its cases implement **natively-SIMT algorithms**
by vector emulation: radix-TopK with `chistv2` histograms held in vector
registers and `vsqz` compaction; hash-then-histogram with FNV bit-xor lanes;
predicate-interleave ladders (pdintlv/pintlv/punpack/ppack) that exist only to
move mask bits around; SPR-counter round-trips through UB. The high-level VMI
layer cannot express several of the primitives these need at all:

| Vector primitive (CCE has it) | VMI/DSL status | Emulation cost |
|---|---|---|
| `chistv2` cumulative histogram | missing | blocks radix-TopK → host fallback |
| `vsqz` compaction | missing (exists in IR, unexposed) | full-width `vsel` + zero tail |
| `vstur/vstar` variable-length store | missing (+ ISU deadlock even in CCE across rows) | dense store with zeros |
| predicate/SPR round-trip (`psts/plds/sprclr`) | missing | `vcmp+vsel`, UB round-trips |
| `vcvt` part= (P0–P3/EVEN/ODD) | param missing | 1.28–2.41× measured |
| `vmulscvt` fused mul+cast | missing | 3-instr split, 1.25× |
| s32 `vdiv` | crashes sim (F32-only unit) | f32 bridge +2 vcvt per div |

Every row is a pattern SIMT gives you *natively*: warp ballot ≈ predicate
algebra, `popc(ballot)` prefix-sum ≈ compaction, shared-memory atomics ≈
in-register histograms, per-lane branch ≈ variable-length store. The top
SIMT-potential conversions (radix top-k, equal-gather compaction, scatter-add,
histogram, hash-statistics, sparse-slice filter, computed-index gather,
repeat-interleave) are cataloged per-case in `simt-perf-cases.md` §6.

---

## 2. The SIMT cost model on one page

Numbers you need before writing code. Full derivation in `simt-model.md`.

### 2.1 Launch cost (A5 and A6, cycle-accurate)

```
C_vthread = 22 + 12 · ⌈N_threads / 32⌉          (VTHREAD CALC, ifu_log dump)
C_launch ≈ C_vthread + ~294                      (warp/IFU cold ramp + prologue)
```

Verified [A5-sim] against three grids: (32,32,1) = 1024 threads → formula 406,
measured 398; (32,4,1) = 128 → 70 vs 62; (32,2,1) = 64 → 46 vs 38 (constant −8
pipeline overlap). Calibrated total for a 1024-thread VF ≈ **700 cycles**
(bandwidth-tiny case). The launch term is *per VF* — a kernel that forks 1024
threads to move 512 B pays 175× the cost of the data.

### 2.2 Measured bandwidth ceilings (one 64×128 f32 tile)

| Path | Width | Cycles | B/cycle | Source |
|---|---|---:|---:|---|
| UB→UB copy (LDS+STS) | B32/thread | 976 | ~107–117 | [A5-sim] |
| UB→UB copy | B64/thread | 1475 | ~56–59 | [A5-sim] |
| UB→UB copy | B128/thread | 2312 | ~33–34 | [A5-sim] |
| GM→GM copy (LDG+STG) | B32/thread | 5874 | ~12.4–12.8 | [A5-sim] |
| Compute add (2×LDS+FADD+STS) | B32 | 1419 | FADD IPC 3.76 | [A5-sim] |
| MTE contiguous copy ceiling [chip] | — | — | ~1.34 TB/s (83.7% of ~1.6 TB/s GM peak) | 1024² f32 copy, 6.26 µs |

Three rules fall out:

1. **Stage in UB.** SIMT per-thread GM access is ~9× slower than UB — any
   kernel touching GM more than once per element should TLOAD→compute→TSTORE.
2. **Keep per-thread UB words at 4 B.** B64/B128 per-thread accesses *lose*
   1.5×/2.4× — the opposite of GPU intuition. The 950 SIMT VF is optimized for
   4-B-per-thread traffic; wider words serialize on subbank ports. Get width
   from warp coalescing (32 lanes × 4 B = 128 B/instruction), not wide LDS.
3. **Saturate at ≥1024 threads per VF.** Thread-shape search [A5-sim]: 1024
   threads → 957–997 cycles for the copy (any X×Y split within 1024 is flat);
   512 → ~990–1027; 256 → 2311–2417; 32 → 17205. Below 512 threads cycles
   scale ~linearly in 1/threads (UB/LSU slots idle). Note the exception: the
   2-read+1-write *add* kernel prefers (256,4) over (1024,1) — the read:write
   ratio shifts the optimum; always sweep, don't assume.

### 2.3 Estimation formulas (predict before you measure)

For the SIMD-VF twin (what you're comparing against), the validated
throughput-roofline model (replaces the broken latency-sum model):

```
Theory = (44 + max_instruction_latency)            ← one-time VF overhead
        + n_iters × max(load_cycles, store_cycles, compute_cycles)   ← roofline
```

with A5 unit budgets: ADD/MUL/MOV/LUT dual-issue 2/cyc; **SLIDE is EXQ0-only
1/cyc** (vcadd/vcmax/vpack/vdintlv — the structural serializer of reduce and
shuffle kernels); LNEXP throughput 4 (f32)/8 (f16), latency 13–17; LSU loads
2/cyc NORM but 1/cyc for DINTLV/BRC/UNPK modes; stores 1/cyc. Validated to
0% error on one kernel family, ±15% for dependency-bound kernels (correct
with an in-flight-iterations term N≈10).

Gather (GSU) cost per iteration is `max(dispatch, bank_drain)` — *not* a
latency sum: requests = gathers × elems-per-VL / coalesce (4; 2 for B8 with
cols ≥ 128), bank = `(byte_addr>>3) & 0xF`, 2 reads/bank/cyc. This is the
vector-side model of the same UB bank structure that governs SIMT swizzling
(§5.1).

For the SIMT side, §2.1's launch formula plus measured floor decomposition
of a 78-case SIMT suite [A5-sim]: `kernal_total ≈ rvec_busy (~1600 for
elementwise) + scalar (~1045, constant) + ~520 launch`; `mte2=5/mte3=0` —
SIMT direct-GM kernels bypass MTE entirely (they go through the D-cache
path), which is why the §3.2 staging rule matters.

### 2.4 The measured three-way baseline (what "good" looks like)

78 SIMT-ported cases measured against their CCE (VMI-C++) and DSL twins
[A5-sim, same math, N=64-class shapes]:

| Kernel class | SIMT ticks | CCE vf_real | VMI ticks | Lesson |
|---|---:|---:|---:|---|
| elementwise (add/mul/cast) | 3.0–4.0k | 50–60 | 2.2–2.5k (whole-kernel) | SIMT pays a ~3k floor (launch+scalar); vector wins at small N |
| reduces (row-max/softmax-grad) | 8.2–8.8k | 71–88 | ~2.4k | these ports scan all N per lane — see §6.3 |
| gather/compaction | 3.8–3.9k | 576 | (needs new ops) | SIMT **coverage** win: expressible at all |
| full softmax-256 | 49.5k | 152 | 2.5k | two full scan phases — the worst case |
| lane-0 serial sum-256 | 25.2k | — | — | ~93 ticks/elem on ONE lane — never serialize on lane 0 |

The single most important lesson in this table: **the naive SIMT ports lose
on every reduction because they don't use warp primitives** — every lane
scans all N (row-max 8229 vs CCE cascade 71). With REDUX/SHFL reductions
(§6.3) the scan collapses from N to log-depth per lane group. Write SIMT
*kernels* like warp programs, not like 1024 independent scalar programs.

---

## 3. Launch and grid configuration

### 3.1 Thread-block count vs physical cores [chip]

One vector core hosts **one thread block at a time**. Empty-kernel launch
overhead (2048 threads/block):

| Blocks | Task (µs) | vs 1 block |
|---:|---:|---:|
| 1 | 1.455 | 1× |
| 32 | 1.589 | 1.09× |
| 64 (= cores) | 2.160 | 1.48× |
| 128 | 3.373 | 2.32× |
| 1024 | 15.996 | **11×** |

Rules:
- **Match block count to the physical vector core count** for large shapes
  (`ACL_DEV_ATTR_VECTOR_CORE_NUM`, 64 on 950PR / 72 on 950DT) and loop tiles
  inside (persistent blocks, grid-stride). Measured win [chip]: gather
  large-shape 1024 blocks 78.9 µs → 64 blocks 59.1 µs (−25.1%).
- **For small shapes, test first** — overhead can exceed the parallelism gain
  (gather small-shape: 32 blocks 3.866 µs beat 64 blocks 4.115 µs, +6.4% for
  the extra blocks).
- **One `asc_vf_call` per kernel where possible**: a second VF call costs
  +12% at 32 blocks, +0.6 µs at 1024 blocks. If you must iterate, use a
  grid-stride loop *inside* one VF.

### 3.2 Thread count and the register budget [chip]

The SIMT register file is 128 KB per vector core, shared by the block. This is
`__launch_bounds__` physics — *fewer threads = more registers each*:

| Max threads (launch_bounds) | Registers/thread |
|---:|---:|
| 1025–2048 | 16 |
| 513–1024 | 32 |
| ≤512 | 64+ |

Measured consequences [chip]:
- A transpose at 2048 threads/16 regs **spilled 24 B to stack** and lost to the
  same kernel at 1024 threads/32 regs: 27.1 → 23.9 µs (−12%). Check with
  `--cce-res-usage`: `Used register number: 16, Stack size: 24 bytes` = spill.
- Spill traffic lands in the stack window (LDK/STK, +0x100000) and *also*
  pollutes the D-cache; one case cut D-cache writes 768→256 by removing spill
  (−6.1% task time).
- Stack > 1152 B per thread = runtime errcode 354; deep DVG nesting = errcode
  356. Prefer iterative over recursive.
- **Parameter registers**: >26 × 32-bit kernel params spill to UB — pass
  pointers, not structs by value.

### 3.3 Thread-shape mapping and warp-count tuning

Use `dim3` so that **warp lanes map to consecutive elements**: `i = tid +
k·N_threads` (grid-stride) keeps every warp access contiguous. The ldsthread
search [A5-sim] shows the X×Y split itself is irrelevant at fixed count (989–
995 cycles across all 1024-thread splits) — only *total warps in flight* and
the lane-contiguity matter.

Warp-count sweeps on real kernels (rank sort, 32-element blocks, rvec) show a
non-monotone optimum you must sweep, not guess [A5-sim]:

| Warps | 8 | 16 | 24 | 32 | 48 | 64 |
|---|---:|---:|---:|---:|---:|---:|
| rvec | 4,517 | 3,822 | 3,993 | **3,691** | 6,603 | 6,603 |

- **32 warps (1 task/warp) best for float**; 24 warps loses to load-tail
  imbalance (8×2 + 16×1 split leaves a tail); half/tail paths stay at 16
  warps (64 registers each).
- **1,536+ threads is the register cliff**: 21/16 regs triggers STK/LDK
  spill pairs ×3,072 → +73% rvec. `LAUNCH_BOUND` is simultaneously the warp
  cap and register budget; `__maxnreg__` is *incompatible* with it.
- Dispatch by dtype/shape (float→32W, half→16W) gave −2.5~−14.3% on float
  cases with zero regression elsewhere — tune per kernel family.

### 3.4 Launch hygiene (three measured traps) [A5-sim]

1. **One `async_invoke` site per kernel.** Eight template-dispatched launch
   points caused a ~540-cycle scalar icache miss that delayed VF enqueue past
   the TLOAD (multi-kernel case: 1,576 → 2,122 rvec).
2. **No `set_flag/wait_flag(PIPE_V, PIPE_S)` before the launch.** Without
   the pre-sync, the VF enqueue overlaps the TLOAD and the VF peek-prefetch
   hides ~460 cycles of cold start.
3. **Fixed-width `dim3` + in-kernel `blockDim` stride.** A runtime-computed
   warp count compiled to a constant dimension word (y=4) while the loop
   strided by the requested count → **3/4 of the output silently unwritten**.
   Verify the dimension word in `instr_log` (`VF_SIMT ... XM:Xn=`, bit[31:16]
   = y) — this failure mode is silent at compile time.

### 3.5 The 2 KB icache prefetch window [A5-sim]

The VF peek-prefetch fetches 16 × 128-B lines (2 KB) from the kernel start.
**Any code beyond 0x800 — even a trailing `SIMT_END` at 0x858 —
demand-misses for ~450–500 cycles** (case study: 700 → 1,500 rvec).
Rules:
- keep small kernels ≤ ~0x7f0 B; `#pragma unroll 1` outer loops;
- split size-class variants into separate `__simt_vf__` kernels (each gets
  its own window);
- delete dead variants (one kernel shrank 0x940 → 0x680 B);
- a UB spill between phases can be *cheaper* than the icache miss of one
  fused body (the 15-stage bitonic split: the split version is both correct
  and ~2.5× faster than the un-split >2 KB body).

---

## 4. GM access optimization

### 4.1 Coalescing and the transpose pattern [chip]

Naive GM transpose (write `output[col·height + row]`) costs **5.8×** the
contiguous-copy baseline (36.3 vs 6.26 µs, 1024² f32). The fix is the classic
staging ladder — full worked numbers in §5.4 and the casebook:

1. TLOAD (MTE) GM→UB for a 32×32 tile, warp-contiguous;
2. transpose *inside* UB (this is where SIMT swizzling lives);
3. TSTORE (MTE) UB→GM, now contiguous in the other direction.

### 4.2 Cache hints and D-cache pressure

For SIMT GM loads/stores the compiler exposes policy variants
(`asc_ldcg`/`asc_ldca`/`asc_stcg` — streaming / hot / write-through). Measured
[chip]: a thrashing workload cut task time −10.4% and D-cache GM reads −30.2%
by switching streaming data to `ldcg`. When the working set exceeds the
128 KB D-cache (UB carve-out, see `simt-dcache.md`), streaming hints prevent
one-pass data from evicting reuse data. Eviction-storm symptoms show as
`dcache_entry_full` LSU stalls in CA-model logs.

### 4.3 Integer address math [chip]

SIMT has no fast integer divide. Fixed divisors in index math (row/col
decomposition `i/width, i%width`) cost measurable time: magic-number multiply
+ shift lowered one kernel 117.2 → 103.9 µs (−11.4%, vec-time −45.6%). Prefer:
- multiply-by-reciprocal for compile-time-constant divisors;
- power-of-two shapes (mask instead of div);
- avoid `IMAD` **with immediate** in hot loops — the immediate form always
  costs the scheduler ≥1 extra cycle (read-split, `simt-model.md` §3.2).

---

## 5. UB optimization and swizzling

### 5.1 The UB model you must internalize (A5)

[chip, verified vs 950PR/DT] The 256 KB UB = **8 bank groups × 2 banks = 16
banks**, each 16 KB = 512 rows × 32 B. Address bits interleave at 32-B
granularity round-robin across banks: `bank = (addr>>5) & 0xF`, so the
**same-bank repeat distance is 512 B**. In SIMT mode each 32-B row is further
divided into **4 subbanks of 8 B**.

Conflict rule: within one warp's UB instruction, lanes hitting the **same bank
group + same subbank number** serialize; accesses inside the same 8-B subbank
row are **merged** (free).

Measured conflict cost [chip] (32-thread warp, 100 unrolled reads):

| Pattern | Stride | Cycles | vs baseline |
|---|---|---:|---:|
| Same address (all lanes) | 0 B | 1078 | 0.97× (merged) |
| Contiguous floats | 4 B | 1081 | 0.98× (pair-merged into 8 B) |
| Cross-subbank spread | 8 B | 1107 | 1.00× (baseline) |
| Same bank + subbank, different rows | **512 B** | **3760** | **3.40×** |
| Same group + subbank #, both banks | **256 B** | **3760** | **3.40×** |

**The two killer strides on A5 are 256 B and 512 B.** Both recur naturally:
512 B = 128 f32 = a 32×32 f32 tile row stride; 256 B = 64 f32 = a 16×16 f32
tile or a 32×16 half tile. Column reads of a power-of-two-tiled array are the
structural worst case.

### 5.2 Padding formulas (what to actually write)

**Pad the row stride so same-column accesses advance by an odd number of
subbanks:**

| Tile (SIMT UB) | Bad stride | Padded layout | Subbank advance | Measured |
|---|---|---|---|---|
| 32×32 f32 | 128 B (4 banks) | **`[32][34]`** (136 B = 17 subbanks) | 17/row → 32 distinct subbanks | **−36.6%** task time [chip] |
| b8/b16/b32 vector tiles (SFU vnchwconv path) | rowStride 512 B = bank period | **rowStride + 32 B, tmp + 64 B** | +1 bank/row (16-bank spread) | −31% rvec [A5-sim, case33] |
| bf16 tile (TileLang `alloc_shared`) | TILE_X cols | **`TILE_Y, TILE_X + TILE_K`** (e.g. 64×132) | K=4 extra | documented TileKernels pattern |

Why +2 floats (8 B) on a 32-float row is enough: 34 floats = 136 B = **17**
subbanks; 17 is coprime with every power of two up to 32, so 32 consecutive
same-column lanes hit 32 distinct subbank slots. General rule:
**padded_stride_in_subbanks must be odd (and ideally coprime with lane count)**.

**A6 carries the same pads.** The A6 simulator measurements of the identical
`+32 B/+64 B` padding on the vnchwconv path show the same −31% class of win —
with A6's 32-bank UB (§5.5), a 512+32 B stride advances 17 banks/row, still
coprime → still spreads. Design pads by the *odd-coprime* property, not by a
specific bank count, and they survive both architectures.

### 5.4 Worked example: the complete transpose ladder [chip]

1024×1024 f32, 64 cores, 8 steps (the canonical teaching case):

| Step | Kernel | Blocks×Threads | Task (µs) | What it teaches |
|---|---|---|---:|---|
| 0 | copy (ceiling) | 64×2048 | 6.262 | contiguous ceiling = 1.34 TB/s |
| 1 | copy | 64×1024 | 8.649 | fewer threads, same data → slower |
| 2 | naive GM transpose | 64×2048 | **36.337** | non-coalesced writes = 5.8× ceiling |
| 3 | UB staging, 32×32 tiles | 512×2048 | 28.190 | coalescing restored; block count too high |
| 4 | persistent 64 blocks | 64×2048 | 27.113 | but 16-reg cap spills 24 B |
| 5 | 1024 threads | 64×1024 | 23.912 | spill gone; now UB column conflicts bind |
| 6 | **UB pad `[32][34]`** | 64×1024 | **15.152** | **−36.6% for a pure layout change** |
| 7 | + double buffer | 64×1024 | **12.074** | −20.3%; removes 16 tail syncs/block |

Final = 3.01× over naive, 1.93× the copy ceiling. The two biggest single wins
are *layout* steps (staging + padding), not scheduling.

Step-6/7 code shape (the pattern to copy):

```cpp
constexpr int TILE_DIM = 32;
constexpr int TILE_PAD_STRIDE = TILE_DIM + 2;        // 34: 17 subbanks, odd
__ubuf__ float tile[2][TILE_DIM][TILE_PAD_STRIDE];   // double buffer
uint32_t cnt = 0;
for (uint32_t t = blockIdx.x; t < total_tiles; t += gridDim.x) {
    // ... compute tile_x/tile_y, tx/threadIdx.x, ty/threadIdx.y&31 ...
    tile[cnt][ty][tx] = input[x_index + y_index * width];   // GM read: row-contiguous
    asc_syncthreads();                                        // keep only this one
    output[x_index + y_index * height] = tile[cnt][tx][ty];  // column read: conflict-free
    cnt ^= 1;                                                 // overlap write w/ next load
}
```

### 5.5 A5 vs A6 UB differences (the swizzle delta)

| Property | A5 | A6 | Swizzle consequence |
|---|---|---|---|
| UB size | 256 KB | 384 KB | bigger staging tiles fit (§8) |
| Banks | 16 (8 groups × 2) | 32 (CA model `[UB].bank_num`) | same-bank stride moves 512 B → 1024 B; **256/512 B strides stay bad** (256 B = same subbank index across 2 banks; 512 B = same bank) |
| Subbank | 8 B (4 per 32-B row) | 16 B (CA model) | merging window doubles: same-16-B lane accesses merge free; pad units are 16-B-aligned |
| SIMT LDS width sweet spot | B32/thread | B32/thread (expect same — subbank ports still the limit; re-measure) | |
| Vector-load alignment | 32-B aligned rows | **`vsldb` requires 32-B-aligned scale/UB buffers** (A6 ports pad scale buffers to 32 B) | check UB buffer bases, not just strides |
| Measured pad wins | −36.6% [chip] / −31% [A5-sim] | −31% class [A6-sim], same `+32 B/+64 B` | odd-coprime pads survive both |
| SIMT transpose validation | all shapes PASS | **6 corner shapes FAIL** (16-row/col, 256-size tiles — PAD-logic edges) [A6-sim] | validate pads per shape on A6; mid shapes (32–128) PASS |

A6-specific guidance: re-derive the conflict table if your layout uses strides
that were *fine* on A5's 16 banks — e.g. a 1 KB stride is conflict-free on A5
but is the new same-bank stride on a 32-bank A6. The safe set is stride ≢ 0
(mod bank period) *and* subbank-advance odd — pick strides like 136 B (34
floats) or 544 B (512+32) that satisfy both on 16- and 32-bank organizations.

### 5.6 Atomics [chip]

| Scenario | Measured | Rule |
|---|---:|---|
| GM single-address, 1024 thr, no return | 87.60 µs | avoid same-address GM atomics |
| UB single-address | 1.84 µs (**48×** faster) | accumulate block-local in UB |
| GM 8192 thr | 351.5 µs; UB-local + writeback 2.25 µs (**156×**) | hierarchical: UB per block → one GM writeback |
| GM *with* return value | 421.6 µs vs 159.9 without (**2.64×**) | don't consume atomic returns |
| Histogram 262 144 adds, GM global | 424.2 µs; UB block-local 7.95 µs (**53×**) | the canonical UB-first win |
| Dense targets (12 288 adds in 1 sector) | 2164.7 µs; padded to 32 sectors 80.2 µs (**27×**) | pad atomic targets to different 128-B sectors |
| int64 atomics | 58.46 µs vs int32 1.89 (**31×**) | keep counters int32 |

### 5.7 When to swizzle and when not (the decision framework)

Swizzling = any address transform that spreads same-warp accesses across
banks. It costs ALU issue (address arithmetic) and locality (scattered 32-B
requests); it saves the 3.4× subbank-conflict serialization. Decide by
walking this tree, in order:

```
1. Is the access pattern column-wise over a power-of-two tile
   (stride 256 B / 512 B, or any stride ≡ 0 mod bank period)?
   │ no → STOP: contiguous/strided-odd patterns are already conflict-free
   │        (measured: contiguous 0.98×, cross-subbank 1.00×)
   yes ↓
2. Can you change the buffer layout (your own UB tile)?
   │ yes → PAD the row stride (§5.2). Cheapest, zero ALU, −31…−36.6% measured.
   │       Keep the pad 32-B aligned; design odd-coprime strides (136 B / 544 B)
   │       so one pad works on both 16- and 32-bank organizations.
   no (frozen layout: input/output format fixed) ↓
3. Is the dtype ≥ 32 bits (f32/f16-pairs) and the store side expressible
   as lanes-span-tokens?
   │ yes → COLOR: store conflict-free by construction + load-side hidden
   │       bijection hh_m=(m+rotg)&3 (§5.3). Keep register indices
   │       compile-time (0 SEL, 0 STK). Sweep COLTHR/HSP/TSK.
   │ no (b8/b16 heavy-token shapes) → SKEW=1 MAY help (only measured winner
   │       for narrow dtypes); fp32: SKEW is an anti-win (5,158 vs 3,740)
   ↓
4. Is the kernel already address-ALU-issue-bound?
   (signature: int-op count ≈ 2× mem-op count, or conflict-cycles removed
    without speedup) → STOP: more swizzle cannot help; the floor is ALU issue
    (COLOR floor 3,708 rvec: 2,140 int vs 1,024 mem ops).
   ↓
5. Is the conflict degree small (≤4-way)?
   Consider ACCEPTING it: one documented TileLang kernel explicitly accepts
   4× bank conflicts in one branch because the swizzle arithmetic costs more
   than it saves. Measure both variants.
```

Additional measured boundaries:
- **Diagnosis before treatment**: conflicts are invisible to msopprof task
  time at small scale — use the camodel `ub.rd_log/ub.wr_log` address dumps
  or the 3.4× cycle signature in per-instruction logs.
- **A pad that is legal is almost always better than a swizzle**: the PAD
  transpose ladder step (−36.6%) required zero extra instructions; COLOR's
  best config only recovers to 3.7K where padded per-thread reaches 2.9K and
  register-tile reaches 470 rvec.
- **Swizzle arithmetic must stay out of the register-index domain**: bijection
  on hidden indices (compile-time register addresses) = free; data-dependent
  permutation (SEL chains, live-value shuffling) = the anti-pattern.
- **A6 re-check**: 32 banks move the same-bank stride from 512 B to 1 KB, but
  256/512 B strides stay bad, and COLOR does not transfer to b8/b16 on A6
  (3.0–6.3× behind padded vector paths) — re-measure per arch.

---

## 6. Warp-level programming

### 6.1 Divergence control [chip]

SpMV thread-per-row (1–64 NNZ divergent loop lengths): 81.8 µs, 39 808 GM
reads. Warp-per-row (cooperative): 31.8 µs (−61.1%), 2 278 reads (−94.3%).
Rules:
- Make loop-trip conditions uniform per warp (warp-cooperative processing);
- Make branch conditions depend on `threadIdx.x / warpSize` (warp-uniform), not
  per-lane data, where possible;
- Simple either/or per-lane selects → predication (compiler does this for
  small branches; see merge-mode predication §6.4);
- `blockDim` must be a multiple of 32 (idle channels in the last warp
  otherwise).

### 6.2 The warp-cooperative hash-table pattern [chip]

The reference structure for branchy + atomic work (measured on 950PR):

```
per warp:  one key-value pair
  lane 0:   hash (MurmurHash3) → bucket_idx = hash & (cap-1)     [power-of-two table]
  lane 0:   probe loop: asc_atomic_cas(&bucket->flag, DEFAULT, WRITE)
              won  → write key; asc_threadfence(); state=1      [publication order]
              lost → volatile-spin until state==1; if key match → CAS(HOLD→WRITE)
                     else bucket_idx = (bucket_idx+1) & (cap-1) [linear probe]
  all lanes: success = asc_shfl(success, 0);  bucket = shfl(bucket, 0)
  all lanes: for j = lane; j < 32; j += 32: value[j] = ...       [one coalesced warp store]
  lane 0:   fence(); flag = HOLD                                 [publish values]
```

Key ideas reusable everywhere: **lane-0 branchy phase + shfl broadcast** (only
one lane walks the data-dependent path), **3-state CAS flag**
(DEFAULT→WRITE→HOLD) as the lock, **fence-ordered publication** (key before
state, values before flag), and **lane-strided stores** for the coalesced
payload write.

### 6.3 Sorting, ranking, TopK (the SIMT sort patterns)

**Rank sort (counting rank) beats compare-exchange networks on SIMT** — the
structural result of the 3-way sort study [A5-sim]: each element computes
`rank = #{v_j > v_i} + #{j<i : v_j == v_i}` as **32 independent 3-instruction
compares** (FSETP+SEL+IADD) fed by broadcast UB loads — no dependency chain,
no bank conflicts (whole warp reads the same address):

```cpp
struct Sort32Word { float v[2]; };                  // alignas(8): one broadcast
for (uint32_t step = 0; step < 2u; ++step)          //   load feeds 2 compares
    for (q...) for (h...)
        rank += (srcWords[q].v[h] > vi) ? 1u : 0u;  // tail lanes broadcast -inf
```

Tie fixup only when needed (warp collective, ~free detection):

```cpp
uint32_t sum = rank;
for (int m = 16; m > 0; m >>= 1) sum += __shfl_xor(sum, m);  // warp reduce
if (sum != permSum) {                          // permSum = n(n-1)/2: no ties
    uint32_t same = __ballot(act);
    for (uint32_t b = 0; b < 5u; ++b) {        // rank fits 5 bits (n<=32)
        const bool bit = ((rank >> b) & 1u) != 0u;
        same &= bit ? __ballot(bit) : ~__ballot(bit);   // set-intersection
    }
    rank += __popc(same & ((1u << lane) - 1u));          // equal lower lanes
}
```

Measured 3-way (rvec, A5): HW vbitsort 1,569 | **SIMT rank 3,691** | SIMD
bitonic 8,980 (16×128 floats; 2×8192: 8,329 | 28,131 | 89,596). SIMT is the
best *software* path (2.2–3.3× over bitonic) but still 2.2–3.4× behind the
SFU hardware sort. Quantified headroom: a predicated `@p IADD` (ccec emits
SEL materialization instead) or a rank-store instruction would cut the
compare core 3→2 instr (−17–21% est.); the *software sort body is 93.8% of
SIMT top-k total cost* — gather/mov/memory are not the problem.

One-pass **rank merge** (vs SFU vmrgsort4): `pos = i + Σcounts` over all
lists in one pass, one 8-B scatter write per struct, tie unification via a
**FloatBelow** predecessor trick (`(v>0)?u-1:u+1`, 0→−FLT_MIN) so every
binary-search step is a uniform `x > thr`; branchless interleaved binary
search (3 lists' searches in one loop overlap the ~56-cyc LEA→LDS→FSETP→SEL
chains; exact `iters = ceil(log2(maxN))` — surplus rounds waste ~110 cyc
each); volatile re-read of the own struct instead of keeping it live across
the search (a live value = 1 STK/LDK pair serialized over 16 warps ≈ 990
cyc). Result: 1.2–4.2× vmrgsort4 ticks (median 2.0×), theory
`T_simt ≈ 450 + ⌈N/512⌉·(150 + iters·110 + 400)`.

**TopK ladder** (kernel ticks, cross-solution):
- tiny K → SIMD iterative argmax (`vmax`+`vcmax` → `vdup` → equality `vsel`
  → `vmin`+`vcmin` winner → `-inf` mask-out; N128_K3: 2,037 ticks, wins 6/7
  MoE shapes);
- large N → SIMD radix (chist/dhist + squeeze compaction; N16384_K2048:
  55,158 vs simt 274,446);
- HW sort available + K not tiny → SFU vbitsort+vmrgsort (1.45–4.29× faster
  than the SIMT backend in-pipeline);
- **SIMT when HW ops are absent** (A6: SFU sorts removed — the SIMT rank
  pattern *is* the best software sort), **or to free the SFU/SIMD engines
  for concurrent work** (engine independence: mte2/mte3/scalar counts are
  backend-agnostic; the measured SIMT standalone cost buys schedulability).

The TileLang spelling of the argmax-maskout loop (32 threads, per-token):

```
for k in unroll(K):
    m      = warp_reduce_max(scores)                     # REDUX/SHFL
    winner = warp_reduce_min(idx if scores==m else MAX)  # min-index tie-break
    topk[k] = winner
    scores[winner] = -inf
```

with `num_aligned_experts = align(E, 32)` — the lane-symmetric form.

**16-bit data: word+shift, never bit_cast.** Half/16-bit lanes: read the
32-bit word then `>> ((i&1)*16) & 0xFFFF`. A half↔u16 `bit_cast` takes a
**~1,000-cycle stack round-trip**; 16-bit loads used as integers do the
same. Integer division by a constant: `q = (uint32_t)((float(e) + 0.5f) *
(1/d))` — exact for e < 2²¹, ~10 instructions cheaper than corrected integer
division.

### 6.4 Predication instead of branches (merge-mode) — and the A5/A6 strategy flip

For data-dependent select (not loops), predicated select beats branchy code —
documented in the merge-mode analyses: `y = mask ? (a+b) : old` lowers to one
predicated ADD with no DVG stack push, no drain, no reconvergence bubble.
In CCE: `vadd(..., MODE_MERGING)`; in SIMT C++: ternary on a per-lane
predicate compiles to predicated IADD — 17–21% of rank-sort cycles are
projected recoverable by replacing branches with predicated IADD.

The same corpus measured the *arch-dependent* choice between predicated
(MERGE) and two-pass (ZERO + `vor`) spellings for a bf16→MXFP8 convert+pack
(16 384 elements, 80-cell design-space sweep):

| Unroll | A5 ZEROING (cyc/IPC) | A6 ZEROING | A6 MERGING |
|---|---:|---:|---:|
| u1 | 554 / 1.50 | 520 / 1.60 | 1072 / 0.60 |
| u2 | 545 / 1.53 | 520 / 1.60 | 606 / 1.06 |
| u4 | 543 / 1.53 | 499 / 1.67 | **468 / 1.37** |
| u8 | 565 / 1.47 | 941 / 0.89 | 1306 / 0.49 |

- **A5**: ZEROING is ILP-saturated at u1 (IPC ceiling ~1.50); unrolling buys
  −2%; tolerates u8.
- **A6**: MERGING at u4 is the global optimum (beats A5's best by 13.8%) —
  but MERGING at u1/u8 is 2.3×/2.8× *worse* (u8 spills recreate serial
  dependencies: +179%).
- Rule: **the predication strategy and unroll factor are joint, arch-specific
  decisions** — A5: zeroing+vor, shallow unroll; A6: merging, exactly u4 for
  this class. Sweep (strategy × unroll × in-flight windows) per arch; a
  compiler pass should pick.

---

## 7. Code recipes (three flavors)

### 7.1 PTO / CCE C++ — SIMT kernel skeleton

The canonical structure (from the micro-benchmark suite, A5-sim verified):

```cpp
#include <pto/pto-inst.hpp>
#include <pto/npu/a5/common.hpp>

constexpr int kThreads = 1024;                    // or (256,4) for 2R+1W kernels

__simt_vf__ PTO_INTERNAL LAUNCH_BOUND(kThreads) void MySimtKernel(
    __ubuf__ float* dst, __ubuf__ const float* src)
{
    const uint32_t tid = threadIdx.x;
    for (uint32_t k = 0; k < kElemsPerThread; ++k) {
        const uint32_t i = tid + k * kThreads;    // grid-stride: warp lanes contiguous
        dst[i] = src[i] + 1.0f;                   // B32 per-thread access
    }
}

template <typename TileData>
__tf__ PTO_INTERNAL void MySimtCopy(
    typename TileData::TileDType __out__ dst, typename TileData::TileDType __in__ src)
{
    auto* dstPtr = (__ubuf__ float*)__cce_get_tile_ptr(dst);
    auto* srcPtr = (__ubuf__ float*)__cce_get_tile_ptr(src);
    cce::async_invoke<MySimtKernel>(cce::dim3{kThreads, 1}, dstPtr, srcPtr);
}

// outer kernel: TASSIGN UB offsets → TLOAD → flag/wait → SIMT VF → flag/wait → TSTORE
```

Rules encoded above: `LAUNCH_BOUND` pins the register budget (§3.2), the
`__tf__` wrapper launches from the tile function, `dim3` chooses the grid,
and the outer `__global__ AICORE` kernel brackets the VF with MTE
`set_flag`/`wait_flag` pairs (event IDs per buffer when double-buffering).

The 78-case port suite standardizes a second idiom — **per-warp grid, direct
GM** (no MTE staging, single thread block), from its common header:

```cpp
__simt_vf__ PTO_INTERNAL LAUNCH_BOUND(1024) void Kernel(...)
{
    const uint32_t tx = __cce_simt_get_TID_X();    // lane-in-warp: 0..31
    const uint32_t ty = __cce_simt_get_TID_Y();    // warp index within VF
    const uint32_t idx = ty * 32 + tx;             // thread id, warp-major
    ...                                            // plain C++ ternaries (predicated)
}
// host: numWarps = ceil(N / 32);
//   cce::async_invoke<Kernel>(cce::dim3{32, numWarps}, ...);
//   one outer <<<1, nullptr, stream>>> AICORE wrapper
```

Porting rules from the same suite: use device math from the SIMT API header
(never host `math.h` — the host `roundf`/`rintf` semantics differ and will
miss golden data), prefer ternary/predication over branches, and match
rounding mode per the reference (`roundf` vs `rintf`). Note this idiom's
measured floor (~3k ticks for elementwise at N=64-class shapes, §2.4) is
*launch+scalar dominated* — it is the correct shape for gather/scatter
kernels (which win on coverage) but the wrong one for reductions (which must
add §6.3 warp primitives to be competitive).

### 7.2 VMI / ptodsl — persistent SoftPipeline + SimdVF

The VMI idiom for a fused elementwise+quant stream (from the TileKernels-vmi
port suite, chip-verified at VL=64/256):

```python
@pto.jit(name="kernel", target="a5", backend="vpto", mode="explicit",
         kernel_kind="vector", insert_sync=False)
def kernel(y_ptr: pto.ptr(pto.f32, "gm"), x_ptr: pto.ptr(pto.bf16, "gm")):
    x_ub = pto.castptr(pto.const(0, pto.i64), pto.ptr(pto.bf16, "ub"))
    ...
    pto.mte_load(x_ptr, x_ub, 0, nbytes, nburst=(1, nbytes, nbytes))
    pto.set_flag("MTE2", "V", event_id=0)
    pto.wait_flag("MTE2", "V", event_id=0)
    x = pto.vmi.vload(x_ub, offset, size=64)
    y = pto.vmi.vcvt(x, "float32")
    pto.vmi.vstore(y, y_ub, offset, mask)
    pto.set_flag("V", "MTE3", event_id=0)
    pto.wait_flag("V", "MTE3", event_id=0)
    pto.mte_store(y_ub, y_ptr, nbytes, nburst=(1, nbytes, nbytes))
```

For multi-stage pipelines the tilelang-spelled form is
`with T.Kernel(num_cores) as core_id:` + `T.Persistent([...], num_stages=3)`
+ `T.annotate_buffer_versions({ub: 3})` + `T.SimdVF():` blocks of
`T.vmi.vload/vcvt/vstore`, with `T.copy` doing GM↔UB DMA per stage. Known
PTOAS idioms: `dist_mode='brc'` broadcast loads, `vcmax(group=8)` group
reductions, single saturating `vcvt(..., saturate='SAT')` for quant packing,
`vcadd(group=1)+vstore(group=1, stride=1)` for one-per-tile outputs, and
`pto.mem_bar(VST_VLD)` (not `PIPE_V`) for vector store→load ordering.

### 7.2a ptodsl SIMT mode (the DSL can write SIMT directly)

Beyond `SimdVF`, the DSL layer exposes a real SIMT path: kernels declared as
`simt_entry` are launched with `pto.simt_launch` (dims configured via
`pto.store_vfsimt_info`), and inside them the full warp-intrinsic set is
available at the `pto.*` level:

| Group | Intrinsics | Notes |
|---|---|---|
| thread/grid | `get_tid_x/y/z`, `get_block_dim_*`, `get_grid_dim_*`, `get_block_idx_*`, `get_veccoreid`, `get_laneid`, `get_clock32/64`, `get_lanemask_{eq,le,lt,ge,gt}` | lane masks make warp-prefix logic branchless |
| vote | `vote_all`, `vote_any`, `vote_uni`, `vote_ballot` | ballot returns the 32-bit predicate mask |
| shuffle | `shuffle_idx`, `shuffle_up`, `shuffle_down`, `shuffle_bfly` | i32/i64/f16/f32/v2f16; **width ∈ {16,32}** — half-warp algorithms possible |
| reduce | `redux_add`, `redux_max`, `redux_min` | i32/f16/f32; integers need signedness |
| sync | `syncthreads`, `threadfence`, `threadfence_block` | only inside `simt_entry` |
| atomics | `atomic_{cas,exch,add,sub,min,max,and,or,xor}` | ptr GM or UB, `l2cache` policy flag, **no i64 in UB**; packed v2f16/v2bf16 must be in `simt_entry` with the old value unused (beta.1) |
| cross-VF | `pto.keep(payload, slot)` / `pto.resume(slot)` | **carry a scalar across adjacent SIMT VF launches** (keep-epilogue → resume-prologue) — amortizes prologue state between back-to-back VFs |

Two implications for kernel authors: (a) the compaction/histogram
expressibility gap of §1.1 is *closable in SIMT mode* — `vote_ballot` +
lane-mask popcount is the warp-level squeeze, `redux_*` gives conflict-free
reductions; (b) `keep/resume` is the only mechanism that persists state
across VF launches without a UB round-trip — use it when a fused single-VF
body would exceed the 2 KB icache window (§3.5) but the split VFs share a
loop-carried scalar.

### 7.3 TileLang — GPU-pattern → SIMT mapping

The TileKernels reference kernels are written for GPU but map 1:1 onto SIMT
concepts; use this table when porting:

| TileLang construct | A5/A6 SIMT meaning |
|---|---|
| `T.Kernel(grid, threads=N)` | `cce::dim3` launch; N multiple of 32 |
| `T.alloc_fragment` | per-thread MRF registers (budget §3.2) |
| `T.alloc_shared` | UB tile — **apply §5.2 padding here** |
| `T.alloc_reducer('min', replication='all')` | REDUX/SHFL warp reduction |
| `T.reduce_max / T.reduce_absmax` | warp reduction + broadcast (vbrc) |
| `T.get_thread_binding` | `__cce_simt_get_TID_X/Y` |
| `T.vectorized(K)` | K-wide per-thread load (prefer K·4 B ≤ 8 B) |
| `T.Parallel` | lanes; keep access stride odd-subbank per §5.2 |
| `T.copy(..., disable_tma=True)` | MTE copy / STS→LDS |
| `T.Persistent(num_stages=k)` | double/multi-buffering (§5.4 step 7) |
| `TL_DISABLE_WARP_SPECIALIZED: True` | required (no warp-spec on A5/A6 SIMT) |

The swizzled-transpose reference (bf16→fp8 cast + transpose + SF, 256
threads, TILE 128×64×4):

```python
out_shared = T.alloc_shared((TILE_Y, TILE_X + TILE_K), in_dtype)  # pad: TILE_X+TILE_K
row, col = tid // (TILE_Y // TILE_K), tid % (TILE_Y // TILE_K)
for i_ in T.unroll(...):                       # register-tile staging
    for j in T.unroll(TILE_K):
        for k in T.vectorized(TILE_K):         # 4-wide vector load
            tmp_row[k] = x[pid_x*TILE_X + i*TILE_K + j, pid_y*TILE_Y + col*TILE_K + k]
        for k in T.unroll(TILE_K):
            tmp[k, j] = tmp_row[k]
    for j in T.unroll(TILE_K):
        swizzle_j = (j + tid // 4) % TILE_K    # rotation swizzle on write
        for k in T.vectorized(TILE_K):
            out_shared[col*TILE_K + swizzle_j, i*TILE_K + k] = tmp[swizzle_j, k]
# then multi-stage readout (4 stages) to bound register pressure
```

Two portability warnings from the same source: (a) the sibling fused kernel
explicitly *accepts* 4× bank conflicts in one branch because the swizzle
arithmetic costs more than it saves — **measure, don't swizzle blindly**;
(b) `T.unroll(K)` for in-register top-k but `T.serial(K)` + `mem_bar` when
K-iterations stream from UB (compiler drops loop-carried VF updates across
`T.serial` otherwise).

---

## 8. SIMT case-writing rules

The corpus conventions (from the 77-case port suite, the micro-benchmark
suite, and the three-way methodology) — follow these when adding SIMT cases
so results are comparable and golden-verifiable.

**Before any of the rules below: pick the mapping.** The M1–M10
optimal-mapping catalog in `simt-scheduling-analysis.md` §6 (elementwise
batching, partition+REDUX reduces, gather+reduce, ballot+popc compaction,
histograms, select chains, serial-semantics, scatter, hash, transpose)
is derived from the traced scheduling behavior of every measured family;
the naive ports in the 78-case suite are the *control group* that
quantifies each pathology (§7 there adds the protocol: write the
naive/optimal twin pair, sweep the boundary variable, record the
attribution split).

### 8.1 Kernel structure (mandatory idioms)

1. `__simt_vf__ PTO_INTERNAL LAUNCH_BOUND(kThreads) void Kernel(...)` —
   always pin the launch bound (it is the register budget, §3.2).
2. Thread id from `__cce_simt_get_TID_X/Y` (A5) or `threadIdx.x/y` (A6 —
   the intrinsics are unsupported there); `idx = ty*32 + tx`.
3. Warp-major grid: `dim3{32, numWarps}`, `numWarps = ceil(N/32)` for
   one-element-per-thread, or a fixed width + in-kernel `blockDim` stride
   for grid-stride (§3.4 rule 3 — never a runtime-computed dim3).
4. One `cce::async_invoke` site per kernel (§3.4 rule 1).
5. Plain C++ ternaries for select; no nested ternaries (START_DVG).
6. Device math only, from the SIMT API math header — never host `math.h`
   (semantics differ); match the reference rounding (`roundf` vs `rintf`) to
   the golden generator.
7. 32-bit address arithmetic; word+shift for 16-bit data (§6.3); no u64
   loads, no 64-bit pointer math.
8. `__ubuf__`/`__gm__` address-space qualifiers on every pointer;
   `static_assert` the UB budget (`src+dst+tmp ≤ UB size`) — the A5 half-256
   transpose overflowed UB and only A6's 384 KB fixed it.

### 8.2 Case shape and naming

- Shape-tagged case names (`kernel-<N>`), N=64-class for elementwise parity
  rows, plus explicit large-N cases (N=256, 8192) where the hypothesis is
  "SIMT amortizes at scale".
- Keep math-identical twins in the suite: identical twins must produce
  identical PMU rows (3183/3183 measured) — this is the determinism check
  that catches accounting bugs.
- One kernel per size class when the fused body would exceed ~0x7f0 B
  (§3.5); tail handling as a `bool` template parameter, not runtime branch.

### 8.3 Verification and measurement protocol

- Golden data from a seeded generator; compare with tolerance (0.001-class);
  PASS requires bitwise-or-tolerance match on **all** shapes including
  corners (16-row/col, 256-size tiles — the A6 port failed exactly these).
- The three-way honesty rule: SIMT (camodel `kernal_total` + rvec/scalar
  busy), CCE (sim `vf_real`), DSL (status ticks) are **protocol-valid, not
  cycle-identical** — never publish an unlabeled cross-stack winner. Label
  every number with its stack and machine.
- Per-instruction attribution: `simt_vf_cycles` = PUSHQ VF_SIMT retire −
  pop (from `instr_log.dump`/`instr_popped_log.dump` pairing); report
  `count/cycles/busy/real/bw/ipc`.
- Always include a contiguous-copy baseline of the same byte count (the
  bandwidth ceiling every result is judged against).
- Structural counters to log per case: rvec_busy, scalar_busy, mte2/mte3,
  spills (`--cce-res-usage`: registers, stack bytes), icache footprint.

### 8.4 A6 porting rules for cases

- `__NPU_ARCH__ == 9201` / bisheng `dav-920r1-vec`; make the target
  env-driven (`target=TARGET`) so one source serves both stacks.
- Replace TID intrinsics with `threadIdx.x/y` (14/14 cases pass after this
  single change).
- Pad scale/aux UB buffer *bases* to 32 B for `vsldb` alignment.
- Re-run the full shape matrix — mid shapes pass while edge shapes
  (fp16 16-row/col, int8-32/256, half-256) have exposed PAD-logic bugs.
- Budget the icache smaller (A6 L0 8 KB/2-way vs A5 16 KB/4-way).

---

## 9. Inferred optimizations (architecture-derived, not yet measured)

Each of these follows from a measured architectural fact plus a measured
technique elsewhere in this guide; they are hypotheses to A/B, ranked by
confidence. This is the generative layer the user asked for: what the
hardware *should* reward that no benchmark in the corpus has tried yet.

1. **Warp-scan by `redux_add` + `shuffle_up`** (replaces the vector
   prefix-sum op): the MI layer exposes both; a lane-local count plus a
   log-depth shuffle chain gives per-lane prefix sums with zero atomics.
   Target: MoE routing offsets, segmented reduce. Basis: REDUX TP 2, no
   bank traffic at all (vs UB atomics which serialize same-address).
2. **`vote_ballot` + lanemask popc = SIMT compaction** (the warp-level
   squeeze): `mask = ballot(pred); pos = popc(mask & lanemask_lt())`;
   compacted store at `base + pos`. Closes the §1.1 expressibility gap
   natively (no vector squeeze op needed). Basis: VOTE 10/1 + ballot merge
   free; the vector-side compaction costs 1.28–2.41× when emulated.
3. **Histogram by warp-local `redux` per bin, not atomics**: for ≤32-bin
   histograms, one pass per bin over lane-local counters (each lane counts
   its own elements) beats atomic serialization even in UB; 32 lanes ×
   redux_add per bin = conflict-free. Basis: GM atomics 48× UB, but UB
   same-address atomics still serialize; REDUX is crossbar, no memory.
4. **Producer/consumer warp split inside one VF** (software pipelining
   across warps): warps 0–15 issue LDG into UB staging slots while warps
   16–31 consume the previous tile — hides the ~550-cycle GM latency behind
   compute without MTE. Basis: measured D-cache depth (MSHR 256/384, BHU
   128/256) sustains many outstanding misses; the MTE-queue hybrid won
   1.71–2.87× by analogous overlap.
5. **`pto.keep/resume` to split oversized fused kernels**: when a fused body
   exceeds the 2 KB icache window, split into two VFs and carry the
   loop-carried scalar via keep/resume instead of a UB round-trip. Basis:
   icache miss ~450–500 cyc vs UB STS+LDS ~40 cyc + keep-path exists at MI
   level.
6. **Batch small tasks into one VF** (launch amortization): launch floor is
   ~450–700 cycles; any VF body cheaper than that loses unless ≥4–8 tasks
   ride one launch via grid-stride. Basis: B=1 fusion loses, B≥4 wins
   (engram); block-count overhead table.
7. **Half-warp `shuffle_bfly` with width=16**: for f16 pairs, width-16
   butterfly reductions halve the crossbar drain and pair with the subbank
   merge rule (2×f16 in one 8-B subbank). Basis: SHFL width param exists;
   subbank 8-B merging is free.
8. **A6: recompute addresses instead of hoisting** (S2R 6/1 on A6 vs 9/2 on
   A5): tid-derived address recomputation is nearly free on A6 — trade
   register pressure (spill risk) for cheap recompute. Basis: register cliff
   at 1,536 threads; S2R latency table.
9. **A6: interleave EXU classes in SIMT-adjacent vector code**: A6's 3-EXU
   split (EXU0/1 arithmetic, EXU2=LNQ) means SIMD-side reduce/shuffle ops
   serialize on LNQ while arithmetic idles — hybrid kernels should issue
   ADD/MUL-class work between cascade steps. Basis: merge-mode u4 flip (IPC
   0.60→1.37) was exactly this class of rebalancing.
10. **Packed v2f16 atomics for histogram-style updates** (2 elements per
    atomic): halves atomic issue count; must be in `simt_entry` with old
    unused (beta.1). Basis: MI intrinsics table + atomic cost table.
11. **Divergence-sorted task queues**: order tasks by trip-count class so
    each warp gets uniform trips (warp-level binning before the main loop).
    Basis: warp-per-row SpMV (−61%) is the two-bin special case; DVG
    regions serialize ~14 cyc per branch.
12. **Cross-bank sector spraying for atomic arrays**: hash atomic targets
    across 128-B D-cache sectors at buffer-design time (not stride padding
    at kernel time). Basis: sector padding 27×; the D-cache maps sectors,
    so target placement is a layout decision measurable in advance.

---

## 10. A5 → A6: what changes for the optimizer

| Topic | A5 | A6 | Optimization impact |
|---|---|---|---|
| Vector cores | 2 AIV/AIC (A5-class chip: 64 vec cores) | 1 AIV/AIC (950DT: 72) | block-count = device query, never a constant |
| UB | 256 KB, 16 banks, 8-B subbank | 384 KB, 32 banks, 16-B subbank (CA model) | §5.5 swizzle re-derivation; bigger staging tiles |
| SIMT threads/core | 2048 (4096/AIC) | 2048 | same per-VF budgets |
| SFU | vbitsort/vnchwconv/dhist-class fixed function | **histogram only** | A6: software sorts must be SIMT — the rank-sort pattern (§6.3) becomes the best software sort |
| MUFU f16 exp | 17 cy | 15 cy | cheap exp in f16 activation loops |
| SHFL | 20/8 | 21/8 | unchanged strategy |
| REDUX | single | dual-VALU cascade | still 1 source construct; 2 instructions on A6 — budget warp reductions accordingly |
| S2R | 9/2 | 6/1 | cheaper thread-ID/TID reads — more address recompute vs register hoisting |
| IADD | 7/2 | 6/1 | slightly cheaper index math |
| Icache | 16 KB/4-way | 8 KB/2-way | **keep hot-loop code small**; deep unroll can miss L0/ICache on A6 |
| D-cache ports | 2 | 1 | GM-heavy SIMT per-core throughput caps earlier; overlap more, stream with ldcg |
| DDR bandwidth | ~30 B/cy model | ~76 B/cy (~2.5×) | GM-bound SIMT (gather/hash at scale) wins more on A6 |
| MSHR / BHU | 256 / 128 | 384 / 256 | more outstanding misses — deeper prefetch pipelines pay |
| Retire delay | 5 | 6 | slightly longer per-warp tail |
| Vector-load alignment | 32-B rows | vsldb 32-B alignment enforced on scale buffers | pad UB buffer *bases* to 32 B on A6 |
| Barrier (cross-core) | FFTS | intra-block HSCB (wr 15/rd 20 cy) | cheaper in-block sync for hybrid kernels |
| Validation | transpose all-PASS | 6 corner-shape SIMT FAILs [A6-sim] | test PAD edge shapes (16/256 tiles) on A6 |

**A6 porting recipe** (from the A6 kernel-port branch): make target
env-driven (`target=TARGET`), keep one source with arch-ifdefs for alignment
asserts, pad every UB scale/aux buffer to 32 B for `vsldb`, and re-run the
thread-shape sweep — the (256,4)-vs-(1024,1) optimum can shift with the
cheaper S2R/IADD on A6.

---

## 11. Anti-patterns (each measured)

1. **Naive GM scatter/transpose writes** — 5.8× the copy ceiling [chip].
2. **256-B/512-B UB strides** — 3.4× cycle cost [chip]; structural in
   power-of-two tiles; fix with §5.2 pads.
3. **B64/B128 per-thread UB accesses** — 1.5×/2.4× slower than B32 [A5-sim].
4. **2048 threads when 32 registers are needed** — 24-B stack spill, −12%
   [chip].
5. **Same-address GM atomics with return values** — 421 vs 160 µs (2.64×)
   just for reading the return [chip].
6. **int64 atomic counters** — 31× int32 [chip].
7. **Unpadded atomic target arrays** — all hits in one 128-B sector serialize;
   27× for sector padding [chip].
8. **Block count ≫ cores for small shapes** — 11× launch overhead at 1024
   blocks; +6.4% going 32→64 blocks on small gathers [chip].
9. **Per-element GM re-reads** — 9× UB/GM SIMT bandwidth gap [A5-sim].
10. **Thread-per-row for irregular NNZ** — +61% vs warp-cooperative [chip].
11. **IMAD with immediate in hot loops** — structural ≥1-cycle scheduler
   stall per issue [A5-sim CA model].
12. **Deep recursion / big stack arrays** — errcode 354/356; spill traffic
    doubles as D-cache pollution [chip].
13. **Blind swizzling** — the fused quant+transpose kernel accepts 4×
    conflicts in one branch because swizzle arithmetic costs more; always A/B
    the pad [tilelang source note].
14. **Relying on A5 SFU sorts on A6** — fixed-function sorts are gone on A6;
    the SIMT rank pattern is the only software sort path.

---

## 12. The optimization checklist (in order)

1. **Classify** the kernel: data-dependent (→SIMT/hybrid) vs regular (→SIMD/MTE).
2. **Ceiling first**: measure a contiguous copy of the same bytes — everything
   is judged against it.
3. **Stage in UB**: TLOAD/TSTORE bracket the SIMT VF; per-thread GM only for
   true gather/scatter.
4. **Launch**: block count = vector-core count (persistent grid-stride);
   thread count = 1024 unless register budget says 512; X×Y shape from a
   small sweep; `LAUNCH_BOUND` to pin registers; verify zero stack with
   `--cce-res-usage`.
5. **Lane mapping**: warp lanes → consecutive elements (`i = tid + k·N`);
   B32 per-thread UB words.
6. **Swizzle**: any UB array read along a column → pad row stride to
   odd-subbank advance (34 for 32-wide, +32 B/+64 B for byte-stride tiles);
   re-derive for A6's 32 banks; A/B against unpadded.
7. **Divergence**: make trip counts warp-uniform; warp-cooperative for
   irregular work; predication for selects; `blockDim % 32 == 0`.
8. **Atomics**: UB-first hierarchy, sector-padded targets, int32, no returns.
9. **Pipeline**: double-buffer tiles (2 UB tiles + `cnt ^= 1`), distinct
   event IDs per stage; hybrid kernels move contiguous bulk to MTE/SIMD.
10. **Verify**: camodel per-instruction `real/bw/ipc` from
    `instr_log.dump`/`instr_popped_log.dump` pairing; device `clock()` for
    sub-msopprof effects (subbank conflicts are invisible to msOpProf);
    `--cce-res-usage` for spills; A/B with a 2% noise band.

---

## 13. Where the numbers live

- **Why a family wins or loses (the causal layer)**: `simt-scheduling-analysis.md`
  — computing graph → scheduling trace → attribution → verdict per family,
  the ~85 cyc/step chain law, the four loss pathologies, the vector-mirror
  asymmetry, and the M1–M10 optimal-mapping catalog for case writing.
- **Prediction before measurement**: `simt-latency-model.md` — the term-by-
  term estimator (launch, icache, floors, UB/GM/ALU rooflines, conflict,
  divergence, spill) with its validation table against every benchmark
  family in this corpus.
- Per-case A5/A6 measured comparisons (transpose 3-way, sorts, top-k,
  78-case SIMT suite, 77-case tilelang suite, quant family, tk-quant 3-way,
  on-device ports): `simt-perf-cases.md`.
- Execution-model details: `simt-model.md`; D-cache/miss path:
  `simt-dcache.md`; engine-selection evidence: `simt-vs-simd.md`.
- Micro-benchmark methodology (per-instruction real/bw/ipc extraction from
  camodel logs; `simt_vf_cycles` = PUSHQ VF_SIMT retire − pop): reproduced in
  the casebook §5 and the latency model §4.
