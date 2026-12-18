# Reduction Patterns on A5

Three families of reduce instructions with fundamentally different pipeline characteristics.
Understanding the tradeoffs between them is critical for writing efficient kernels.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)
> **Pipeline reference**: → [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md)

---

## Pipeline Context: Why This Matters

All cross-lane reduce instructions (`vcmax`, `vcadd`, `vcmin`, `vcgmax`, etc.) and
shuffle instructions (`vintlv`, `vdintlv`) execute on the **SLIDE** sub-unit, which is
**pinned to EXQ0 only** — they cannot dual-issue with each other.

In contrast, element-wise instructions (`vadd`, `vmax`, `vmin`) execute on the **ADD**
sub-unit, which **round-robins between EXQ0 and EXQ1** — they can dual-issue (2/cycle).

| Instruction Family | Sub-Unit | EXQ | Throughput | Latency | Dual-issue? |
|-------------------|----------|-----|:----------:|:-------:|:-----------:|
| `vcmax`/`vcmin`/`vcadd` | SLIDE | EXQ0 only | ~1 cyc | 15-21 cyc | No |
| `vcgmax`/`vcgadd`/`vcgmin` | SLIDE | EXQ0 only | ~1 cyc | ~15 cyc | No |
| `vadd`/`vmax`/`vmin` | ADD | EXQ0 ⇄ EXQ1 | 1 cyc | 5-6 cyc | Yes (2/cyc) |

**Key tradeoff**: SLIDE-based reduces consume fewer instructions but serialize on EXQ0.
ADD-based (element-wise) reduces use more instructions but dual-issue and have lower latency.
The optimal choice depends on the kernel's instruction mix and which FUs are already saturated.

> **A6 difference (3 EXUs)**: A6 has THREE EXUs, one of which handles ONLY SLIDE
> and LNEXP. SLIDE still does not dual-issue (1/cyc within its own unit), but it
> no longer contends with element-wise issue — ADD/MUL dual-issuing on the other
> EXUs is unaffected by a concurrent SLIDE stream. So this document's
> SLIDE-minimization recipes are A5-centric; on A6 the goal is only that the
> SLIDE stream itself (1/cyc) is not the bottleneck, and per-row SLIDE reduces
> become attractive again when ADD/MUL work overlaps them. Real usage:
> `QuantBf16toMXFp4SquareKernel` (pto-vmi) — A5 stage 1 uses the 4-way vmax fold
> + ONE vcgmax per slab (this doc, §5), while the A6 twin deliberately keeps the
> horizontal per-row `vcgmaxv2` + a single `vpackv2` per slab (only the pack is
> SLIDE). LNEXP moves to the SLIDE EXU on A6 — budget vexp-heavy loops
> accordingly.

→ See [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §1.4 for EXQ allocation and §2.1 for sub-unit inventory.
→ See [performance/prediction.md](../performance/prediction.md) §8.3 Pattern D for reduce bottleneck analysis.

---

## 1. VL Reduce: vcmax / vcadd / vcmin

Reduce **one full VL** down to **1 element** of the same datatype. The result is stored at
the lowest position of the output VL; the rest of the VL is zeroed.

### Signatures (A5)

```cpp
vcmax(dst, src, pred, MODE_ZEROING);   // max across predicated lanes
vcmin(dst, src, pred, MODE_ZEROING);   // min across predicated lanes
vcadd(dst, src, pred, MODE_ZEROING);   // sum across predicated lanes
```

- `dst` / `src`: `RegTensor<T>` or `vector_fXX`
- `pred`: predicate register (`MaskReg`) — controls which lanes participate
- `MODE_ZEROING`: zeroes inactive output lanes (always use on A5)

### Semantics

For B32 with 64 elements per VL:
```
Input:   [a0 a1 a2 ... a63]    (64 elements)
Output:  [max(a0..a63) 0 0 ... 0]    (1 result + 63 zeros)
```

The result occupies the **lower portion** of the VL. For `vcmax`, this is 1 element.
The zeroed portion simplifies downstream stores — you can use `ONEPT_B32` to store
just the scalar result, or use `vstus` to accumulate multiple scalars.

### Predicate Trick: Upper/Lower Split

When you need per-half-VL reduction (e.g., separate max for upper and lower 32 elements):

```cpp
vector_bool preg_lower32 = pset_b32(PAT_VL32);       // lower 32 lanes
vector_bool preg_upper32;
pxor(preg_upper32, preg_ALL, preg_lower32, preg_ALL); // upper 32 lanes

vcmax(vreg_max_lo, vreg_data, preg_lower32);
vcmax(vreg_max_hi, vreg_data, preg_upper32);
vsts(vreg_max_lo, maxPtr, 2*i,   ONEPT_B32, preg_ALL);
vsts(vreg_max_hi, maxPtr+1, 2*i, ONEPT_B32, preg_ALL);
```

→ Real usage: `TQuant.hpp` `AbsReduceMax_Naive` — per-VL max with upper/lower predicates.
→ Real usage: `TRowReduce.hpp` — `vcadd`/`vcmax`/`vcmin` with `MODE_ZEROING` for row reduction.

### Type Casting Trick

Not all datatypes are directly supported by `vcmax`/`vcadd`. When the data representation
allows (e.g., unsigned integers that compare correctly as signed), use a cast:

```cpp
vcmax((vector_f16 &)vb16_max, (vector_f16 &)vb16_data, preg);
```

The `(vector_uX &)` or `(vector_fX &)` cast reinterprets the register's bits without
any conversion — it just tells the compiler which intrinsic overload to select.

→ Real usage: `TQuant.hpp` — `vcgmax((vector_f16 &)vb16_max, (vector_f16 &)vb16_in, preg)` for bf16 reduction.

---

## 2. Group Reduce: vcgmax / vcgadd / vcgmin

Reduce each **block** (32 bytes) independently to **1 element**. Since a VL = 8 blocks,
this produces **8 output elements** regardless of input datatype.

### Signatures (A5)

```cpp
vcgmax(dst, src, pred);   // per-group max
vcgadd(dst, src, pred);   // per-group sum
vcgmin(dst, src, pred);   // per-group min
```

### Semantics

A block is always 32 bytes. Elements per block depend on datatype:

| Dtype | Elements/Block | Elements/VL | Output Elements |
|:-----:|:--------------:|:-----------:|:---------------:|
| B32 | 8 | 64 | 8 |
| B16 | 16 | 128 | 8 (always!) |
| B8  | 32 | 256 | 8 (always!) |

For B32 (8 elements per block, 8 blocks per VL):
```
Input:  [blk0: a0..a7 | blk1: a8..a15 | ... | blk7: a56..a63]
Output: [max(blk0) max(blk1) ... max(blk7) 0 0 ... 0]    (8 results + zeros)
```

For B16 (16 elements per block):
```
Input:  [blk0: a0..a15 | blk1: a16..a31 | ... | blk7: a112..a127]
Output: [max(blk0) max(blk1) ... max(blk7) 0 0 ... 0]    (8 results + zeros)
```

Output is at the lower part of the VL, rest zeroed.

### The DINTLV + vdintlv + vmax + vcgmax Pipeline

For maximum efficiency when reducing large data, combine DINTLV loads with `vdintlv`
and pairwise `vmax` before `vcgmax`:

```cpp
// 4-VL unrolled: load 4 VLs, reduce to 8 group maxes
vlds(vreg_in_1, vreg_in_2, srcPtr, offset, DINTLV_B32, POST_UPDATE); // 2 VLs
vlds(vreg_in_3, vreg_in_4, srcPtr, offset, DINTLV_B32, POST_UPDATE); // 2 VLs
vabs(vreg_in_1, vreg_in_1, preg);  // abs all 4
vabs(vreg_in_2, vreg_in_2, preg);
vabs(vreg_in_3, vreg_in_3, preg);
vabs(vreg_in_4, vreg_in_4, preg);
vdintlv(vreg_a, vreg_b, vreg_in_1, vreg_in_3);  // re-arrange for 4-wide
vmax(vreg_max_0, vreg_a, vreg_b, preg);           // pairwise max
vdintlv(vreg_c, vreg_d, vreg_in_2, vreg_in_4);
vmax(vreg_max_1, vreg_c, vreg_d, preg);
vmax(vreg_max, vreg_max_0, vreg_max_1, preg);     // final pairwise
vcgmax(vreg_gp_max, vreg_max, preg);              // group reduce → 8 results
```

This amortizes the cost of the SLIDE `vcgmax` over 4 VLs of input.

→ Real usage: `TQuant.hpp` `AbsReduceMax_f32_opt` — the exact pattern above.
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) §4a.1 for full decomposition.

### Accumulating Group Results: vstus + vstas

When the group reduce loop produces more output than fits in one VL, use the
streaming store (`vstus` / `vstas`) to accumulate results:

```cpp
for (uint16_t j = 0; j < inner_iters; ++j) {
    // ... load, abs, vmax, vcgmax ...
    vstus(ureg_max, 8, vreg_gp_max, maxPtr + 64 * i + 8 * j);
}
vstas(ureg_max, maxPtr + 64 * i, 0);
```

→ See [strided-unaligned-access.md](strided-unaligned-access.md) for vstus/vstas details.
→ Real usage: `TQuant.hpp` `AbsReduceMax_f32_opt_largesizes` — 32-VL blocked inner loop.

---

## 3. Element-wise DN Reduce: vadd / vmax / vmin

For **axis-0 reduction** (`[M, N] → [1, N]`), use standard element-wise instructions
that operate lane-by-lane across rows. This is called a **DN** (Down) reduce because
you're collapsing the M dimension.

The **ND** reduce (`[M, N] → [M, 1]`) is the per-row reduction handled by vcmax/vcadd
(Section 1 and 2 above).

### Pattern: Accumulate Across Rows

```cpp
// DN reduce: [M, N] → [1, N] using vadd (axis-0 sum)
vlds(vreg_acc, src_ub, 0, NORM);           // load first row as accumulator
for (uint16_t row = 1; row < M; ++row) {
    vlds(vreg_row, src_ub, row * N, NORM);
    vadd(vreg_acc, vreg_acc, vreg_row, preg);  // accumulate
}
vsts(vreg_acc, dst_ub, 0, NORM_B32, preg); // store result [1, N]
```

### Why DN Reduce Is Instruction-Heavy But Fast

For an `[M, N]` → `[1, N]` reduce:
- Requires **M loads + (M-1) adds + 1 store** per VL-width of N
- For N=64 (1 VL of B32): M loads + (M-1) adds + 1 store
- For N=256 (4 VLs of B32): 4 × (M loads + (M-1) adds + 1 store)

This is **many more instructions** than vcmax/vcadd for the same element count. But:

1. `vadd`/`vmax` are **ADD sub-unit** → dual-issue (2/cycle), low latency (5-6 cycles)
2. `vcmax`/`vcadd` are **SLIDE sub-unit** → EXQ0 only, no dual-issue, high latency (15-21 cycles)
3. DN pattern is **fully pipelined** — next load can overlap with current add
4. Loads can issue 2/cycle from LDQ, overlapping with ADD execution

**When DN wins**: If the kernel already has heavy SLIDE usage (e.g., softmax with `vcmax` + `vcadd`),
adding more SLIDE ops will serialize on EXQ0. Using `vadd`/`vmax` for some reductions
offloads work to the ADD sub-unit on EXQ1.

**When ND (vcmax/vcadd) wins**: For `[M, N] → [M, 1]` (true per-row reduce), vcmax/vcadd
is far more efficient — it reduces an entire row in 1 instruction vs N/64 pairwise ops.

→ See [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.1 for sub-unit inventory.
→ See [performance/prediction.md](../performance/prediction.md) §8.4 Pattern D for reduce bottleneck analysis.

---

## 4. Optimal Group-Reduce Recipes by Datatype (MX-32 and HiFloat-64)

Quantization workloads reduce continuous groups of elements to one max (or sum):
**OCP MX = 32-element groups**, **HiFloat (HiF4) = 64-element groups**. The
optimal instruction sequence depends on the *input datatype* because the
datatype determines how many elements fit in a 32 B block (the `vcgmax` unit)
and in a 256 B VL (the `vcmax` unit). The recipes below are the minimal-EXU-cost
sequences, derived from `TQuant.hpp` (`AbsReduceMax_*`) and benchmarked.

### The key optimization principle: offload rearrangement to the LSU

`vlds`/`vsts` **distribution modes** — `DINTLV_B8/B16/B32`, `BDINTLV`, `INTLV`,
`PK_B16/B32/B64`, `PK4_B32`, `SSTB` — execute on the **LSU (load/store unit)**,
**not on the EXU/SLIDE**. They are separate `Dist` enums in
`__clang_cce_vector_intrinsics.h`, not EXU instructions.

| Operation | Unit | Cost | Dual-issue? |
|-----------|------|------|:-----------:|
| `vlds`/`vsts` plain (NORM) | LSU | 1 LD/ST slot | loads 2/cyc, stores via SHQ→LSU |
| `vlds DINTLV_*` / `BDINTLV` (2-dst) | LSU | **≈2 loads** (reads 2 VL, slightly less than 2 separate loads) | yes (LSU path) |
| `vsts INTLV` / 2-src pack that writes 2 VL | LSU | **≈2 stores** | yes |
| `vsts PK_*` / `PK4_B32` (1-dst narrowing) | LSU | **1 store** (writes ≤1 VL) | yes |
| `vcgmax`/`vcmax`/`vcgadd`/`vcadd` | **SLIDE (EXQ0)** | 1 EXQ0 slot, ~15 cyc latency | **no** |
| `vdintlv`/`vintlv` (the *instructions*, not the load modes) | **SLIDE (EXQ0)** | 1 EXQ0 slot | **no** |
| `vmax`/`vadd`/`vmin` (element-wise) | ADD (EXQ0⇄EXQ1) | 1 EXQ slot, 5-6 cyc | **yes (2/cyc)** |

> **Note on PK cost:** a pack store costs 2× only when it actually writes 2 VL
> (e.g. `INTLV`/2-src). A 1-dst narrowing pack like `PK_B32` (B32→B16, writes
> 128 B = half a VL) is just the usual 1-VL store cost. DINTLV loads always read
> 2 VL, so they are ≈2 loads.

**Implication for compute-bound (EXU-bound) kernels:** since quantization
kernels are typically EXU-bound, any data rearrangement you can move to the LSU
load/store path (`DINTLV`/`PK`/`INTLV` dist-modes) shortens the EXU critical
path for free. Reserve the SLIDE/EXQ0 instructions (`vcgmax`, `vdintlv`) for the
irreducible cross-lane reduce step that no load mode can perform.

> → See [load-dist-modes.md](load-dist-modes.md) §DINTLV/BDINTLV and
> [store-dist-modes.md](store-dist-modes.md) §PK for the full dist-mode catalog.
> → See [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.1:
> LDQ→LSU is a separate path (2 loads/cyc) that does **not** go through SHQ/EXQ.

### Element geometry (why datatype matters)

`vcgmax` reduces each **32 B block** to 1 element; `vcmax` reduces a whole
**256 B VL** to 1 element. The number of *original* elements covered per
`vcgmax`/`vcmax` result therefore depends on dtype:

| dtype | elem / 32 B block | elem / 256 B VL | `vcgmax` covers | `vcmax` covers |
|:-----:|:-----------------:|:---------------:|:---------------:|:--------------:|
| B8    | 32 | 256 | 32 elem | 256 elem |
| B16   | 16 | 128 | 16 elem | 128 elem |
| B32   | 8  | 64  | 8 elem  | 64 elem  |

For a **G-element group**, count how many blocks / VLs it spans — that dictates
whether one `vcgmax`/`vcmax` suffices or whether you need a DINTLV+`vmax` (LSU +
ADD, free) pre-collapse, or a `vdintlv` (SLIDE, costly) when even that is not
enough.

### Recipe table — MX group (32 elements)

| dtype | recipe | LSU (free) | SLIDE/EXQ0 (cost) | real usage |
|:-----:|--------|:----------:|:-----------------:|------------|
| **fp8 (B8)** | `vcgmax` cast `(vector_s8&)` | — | **1 vcgmax** / 8 grp | TQuant MXFP8 *(see A5 caveat below)* |
| **fp16/bf16 (B16)** | `vlds DINTLV_B16` → `vmax` → `vcgmax` | 1 dintlv (2 VL) | **1 vcgmax** / 8 grp | `AbsReduceMax_b16_DintlvWindow` *(A5: macro-only)* |
| **fp32 (B32)** | 2× `vlds DINTLV_B32` → 2× `vdintlv` → 3× `vmax` → `vcgmax` | 2 dintlv (4 VL) | **2 vdintlv + 1 vcgmax** = 3 / 8 grp | `AbsReduceMax_f32_opt` *(A5: macro-only)* |

> **A5 compiler caveat (validated via `treduce_bench`):** (1) **A5 has no B8 `vcgmax`** —
> the u8/s8 overloads are gated behind `__NPU_ARCH__==5102||5161`, not `3510` (A5). Real A5
> MXFP8 reduces its fp32/bf16 *source* in fp32/bf16, never in fp8. (2) The 2-dst intrinsics
> (`vlds DINTLV_B32`, `vdintlv`) **crash the bisheng backend** ("cannot split the result of
> this operator") in *hand-written* `__global__`/`PTO_INTERNAL` code. They only lower via the
> `TQUANT<>` macro path (and `AbsReduceMax_*` is dead code unless instantiated through it). So
> the B16/B32 MX recipes above are correct but currently **macro-only** on A5 — they cannot be
> written as standalone hand-written VF bodies. The HiF-64 vcmax recipe and all axis recipes
> *are* hand-writable (validated). Track compiler versions for when this lifts.

**fp8 (B8):** a 32 B block holds exactly 32 B8 elements = one MX group, so a
single `vcgmax` (cast to `(vector_s8&)` so the FP8 magnitudes compare correctly
as signed) reduces 8 groups per VL in **1 SLIDE op**. This is optimal — no load
mode can do better.

```cpp
vabs((vector_s8&)vb8_abs, (vector_s8&)vb8_in, preg, MODE_ZEROING);
vcgmax((vector_s8&)vb8_max, (vector_s8&)vb8_abs, preg);   // 8 MX groups → 8 maxes
```

**fp16/bf16 (B16):** a 32 B block holds only 16 B16 elements = *half* an MX
group, so `vcgmax` alone gives per-16, not per-32. The fix is a free LSU
pre-collapse: `vlds DINTLV_B16` loads 2 VL and de-interleaves on the LSU into
`even=[0,2,4,…]`, `odd=[1,3,5,…]`; then `vmax(even,odd)` (ADD, dual-issues)
produces `[max(0,1), max(2,3), …]` where each element now covers **2 originals**
→ the effective group halves to 16, and a 32 B block (=16 b16 × 2 coverage = 32
originals) is exactly one MX group. `vcgmax` then finishes in **1 SLIDE op**.

```cpp
vlds(vb16_even, vb16_odd, srcPtr, offset, DINTLV_B16);   // LSU: 2 VL, free of EXU
vabs((vector_f16&)vb16_even, (vector_f16&)vb16_even, preg, MODE_ZEROING);
vabs((vector_f16&)vb16_odd,  (vector_f16&)vb16_odd,  preg, MODE_ZEROING);
vmax(vb16_max, vb16_even, vb16_odd, preg, MODE_ZEROING); // ADD: pair-collapse, 2 orig per elem
vcgmax((vector_f16&)vb16_gp, (vector_f16&)vb16_max, preg); // SLIDE: 16 b16 × 2 = 32 → 1 MX group
```
→ Real usage: `TQuant.hpp` `AbsReduceMax_b16_DintlvWindow` (A5/A6).

**fp32 (B32):** a 32 B block holds only 8 B32 elements; an MX group of 32 spans
**4 blocks**. There is no load dist-mode that pre-arranges 4 consecutive blocks
into one, so a `vdintlv` *instruction* (SLIDE, EXQ0) is unavoidable to collapse
the 4-block window. The optimal unroll loads 4 VL (2× `DINTLV_B32`, LSU-free),
does 2× `vdintlv` + 3× `vmax` to collapse 4→1 coverage, then one `vcgmax`:
**3 SLIDE ops per 8 groups** (the 3 `vmax` are ADD and dual-issue for free).

```cpp
vlds(vin1, vin2, srcPtr, off,    DINTLV_B32);   // LSU: 2 VL
vlds(vin3, vin4, srcPtr, off+128, DINTLV_B32);   // LSU: 2 VL  (4 VL = 256 b32 = 8 MX groups)
vabs(vin1, vin1, preg); vabs(vin2, vin2, preg); vabs(vin3, vin3, preg); vabs(vin4, vin4, preg);
vdintlv(a, b, vin1, vin3);                       // SLIDE: rearrange for 4-wide collapse
vdintlv(c, d, vin2, vin4);                       // SLIDE
vmax(m0, a, b, preg); vmax(m1, c, d, preg); vmax(m, m0, m1, preg); // ADD (free): 4→1 coverage
vcgmax(gp_max, m, preg);                         // SLIDE: each block now = 32 originals → 1 MX group
```
→ Real usage: `TQuant.hpp` `AbsReduceMax_f32_opt` / `AbsReduceMax_f32_opt_largesizes`.

> **Why `vdintlv` is unavoidable here (and predicates don't help):** `vcgmax`
> reduces *within* each 32 B block; its predicate only includes/excludes lanes
> *inside* a block — it can never merge two blocks. Collapsing N blocks always
> requires either a pre-arranged `vmax` (if a load mode put the partners
> lane-aligned) or a `vdintlv`/`vintlv` shuffle (SLIDE). For B32 MX, no load
> mode aligns 4 consecutive blocks, so the shuffle is the cost.

### Recipe table — HiFloat group (64 elements)

| dtype | recipe | SLIDE/EXQ0 | real usage |
|:-----:|--------|:----------:|------------|
| **fp8 (B8)** | — (not a real workload) | — | inputs are bf16/b32, outputs b8/b4 |
| **bf16 (B16)** | two-stage: gp4 first, then `vcgmax` on gp4 | **1 vcgmax** per stage | `AbsReduceMax_gp4_Cont` + `AbsReduceMax_gp8_gp64_Cont` |
| **fp32 (B32)** | `vcmax` directly | **1 vcmax** / group | 64 b32 = 1 VL = 1 HiF group |

**fp32 (B32):** a 256 B VL holds exactly 64 B32 elements = one HiFloat group, so
a single `vcmax` (with `MODE_ZEROING`) reduces one group in **1 SLIDE op** —
optimal. (This is the one case where `vcmax` beats `vcgmax`: the group fits in a
VL but spans 8 blocks, so `vcmax`'s whole-VL reduce is exactly right.)

**bf16 (B16):** from raw bf16 you **cannot** reach a 64-element group in one
`DINTLV_B16 + vmax + vcgmax` pass — that sequence covers 32 elements (16 b16 per
block × 2 from the vmax). HiFloat therefore does it **hierarchically in two
stages**, which is also optimal *because HiF4 needs the intermediate per-4 (gp4)
and per-8 (gp8) maxima anyway for its Ea/Eb/Ec scale derivation:

1. **Stage 1 — per-4 (gp4):** 4-VL unrolled reduce from raw bf16.
   `2× vlds DINTLV_B32` (LSU, 4 VL) → `vabs` → `vmax` pairwise → `vdintlv`
   (SLIDE) → `vmax` → gp4 maxima. Each gp4 element covers 4 originals.
   → Real usage: `AbsReduceMax_gp4_Cont`.

2. **Stage 2 — per-64 (gp64) from gp4:** a single `vcgmax` on the gp4 maxima.
   A 32 B block holds 16 gp4 elements × 4 originals each = **64 originals**, so
   `vcgmax` directly yields the per-64 (HiFloat) max in **1 SLIDE op**.
   → Real usage: `AbsReduceMax_gp8_gp64_Cont_Body` line `vcgmax((vector_f16&)vb16_max_gp64, (vector_f16&)vb16_max_gp4, pgAll)`.

```cpp
// Stage 2: gp4 (each elem = 4 originals) → gp64 in one vcgmax
vcgmax((vector_f16&)vb16_gp64, (vector_f16&)vb16_gp4, pgAll);  // 16 gp4 × 4 = 64 → 1 HiF group
```

> The per-8 (gp8) byproduct is produced in the same stage-2 loop via a second
> `vlds DINTLV_B16` + `vmax` on the gp4 stream (pair-collapse → 2×4=8), which is
> free LSU+ADD work running alongside the gp64 `vcgmax`.
>
> **Standalone bf16 → per-64 max** (if you don't need gp4/gp8): the same
> two-stage recipe applies — there is no single-pass shortcut because 64 b16
> span 4 blocks and no load mode aligns them. Loading 4 VL is just an *unroll*
> of the stage-1 reduce, not a deeper DINTLV tree; the group target stays 64.

### Decision summary

| want max-per | dtype | best recipe | SLIDE ops |
|:------------:|:-----:|-------------|:---------:|
| 32 (MX) | B8  | `vcgmax` | 1 / 8 grp |
| 32 (MX) | B16 | `DINTLV_B16` + `vmax` + `vcgmax` | 1 / 8 grp |
| 32 (MX) | B32 | 2×`DINTLV_B32` + 2×`vdintlv` + 3×`vmax` + `vcgmax` | 3 / 8 grp |
| 64 (HiF)| B32 | `vcmax` | 1 / grp |
| 64 (HiF)| B16 | two-stage: gp4 (`DINTLV_B32`+`vdintlv`+`vmax`) then `vcgmax` on gp4 | 1 vdintlv + 2 vcgmax (amortized) |
| 64 (HiF)| B8  | n/a (not a real workload) | — |

**Rules of thumb:**
1. If the group fits in one `vcgmax` block (32 B) → `vcgmax` directly (1 SLIDE).
2. If the group fits in one VL (256 B) → `vcmax` directly (1 SLIDE).
3. Otherwise, pre-collapse with `vlds DINTLV_*` + `vmax` (LSU + ADD, free) until
   the group fits in a block, then `vcgmax`. Only reach for `vdintlv`/`vintlv`
   (SLIDE) when no load mode can align the collapse partners (e.g. B32 4-block).

### Critical evaluation: why each recipe is optimal (alternatives ruled out)

The goal is the *most optimal* kernel, not merely matching `TQuant.hpp`. Each
recipe above was compared against alternatives; the rejected ones are listed
here so the choice is auditable rather than incidental.

**fp8 MX (`vcgmax`, 1 SLIDE/8 grp):** irreducible — a cross-lane max of 32 elems
cannot be done in <1 SLIDE op. No alternative considered can beat it.

**fp32 HiFloat (`vcmax`, 1 SLIDE/grp):** vs `vcgmax`+3×`vmax` (per-8-block then
combine 8→1). Both are 1 SLIDE per 64 elems, but `vcmax` emits 1 result vs
`vcgmax`'s 8-then-combine, so `vcmax` is fewer total ops. `vcmax` wins.

**fp16/bf16 MX (`DINTLV_B16`+`vmax`+`vcgmax`, 1 SLIDE/8 grp):**
- vs 2× `NORM` load + `vmax`: NORM loads give [0..127] & [128..255], so `vmax`
  pairs (0,128),(1,129) — **wrong** (non-adjacent). DINTLV is the only LSU mode
  that aligns adjacent pairs (0,1),(2,3) for free. NORM rejected.
- vs `vcmax` on 32-elem predicate halves: 2× vcmax = 2 SLIDE for 2 groups vs
  1 vcgmax for 8 groups → vcgmax is 4× the throughput. vcmax rejected.
- No `vcpmax` exists, so no pairwise-max shortcut. DINTLV recipe is optimal.

**fp32 MX (2×`vdintlv`+`vcgmax`, 3 SLIDE/8 grp = 0.375/grp):**
- vs 2× `vcmax` on half-VL predicates: 1 SLIDE/grp → **2.7× worse** throughput.
  Rejected.
- vs a 4-way deinterleave load: **no such Dist mode exists** (only 2-way
  `DINTLV_B8/B16/B32` and block-level `BDINTLV`). So the 4-block collapse cannot
  be offloaded to the LSU. `vdintlv` (SLIDE) is genuinely unavoidable.
- vs `BDINTLV` (block deinterleave): splits even/odd *blocks* — separates
  rather than combines consecutive blocks. Wrong granularity for max-of-4.
- vs `vcgmax` then `vcmax` on the 8 results: vcgmax + 2× vcmax = 3 SLIDE/8 grp,
  **same cost** as the vdintlv recipe but more fiddly (predicate setup, 2 results
  vs 8). No benefit; vdintlv recipe preferred for cleaner 8-output streaming.

**bf16 HiFloat (two-stage gp4→gp64):**
- Stage-1 gp4 uses `DINTLV_B32`+`vdintlv`. vs `DINTLV_B16`: both need 1 `vdintlv`
  for the second collapse level (DINTLV_B16's even/odd vmax only reaches per-2;
  per-4 still needs a cross-lane op). **Same SLIDE cost** — a wash; TQuant's
  DINTLV_B32 choice is not suboptimal.
- Single-pass bf16→per-64 is **impossible**: 64 b16 span 4 blocks and no load
  mode aligns them, so a hierarchical two-stage (gp4 then vcgmax-on-gp4) is the
  minimal-SLIDE path. The 4-VL unroll in stage-1 is an *unroll*, not a deeper
  DINTLV tree — the group target stays 64.

**Open question worth revisiting if the ISA evolves:** if a future `vcpmax`
(pairwise-max, like `vcpadd`) or a 4-way deinterleave load is added, the B32 MX
and bf16 HiFloat recipes would drop their `vdintlv` SLIDE ops. Until then, the
recipes above are the floor.

---

## 5. Row-Reduce (axis-0 and axis-1) — Optimal Recipes by Reduction Length

Two reduction *directions* over a tile `[M, N]` have **fundamentally different optimal
recipes** because of how data lays out across VLs. Pick the axis first, then the recipe
by reduction length. Latencies used below (validated, §2.3 of
[a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md)): `vmax` lat=5 thpt=1
(ADD, dual-issues 2/cyc when independent); `vcmax`/`vcgmax` lat=15 thpt~1 (SLIDE,
EXQ0-only, **no dual-issue**); `vlds` lat~9 (LSU, separate path, overlaps EXU).

> **Why latency matters for dependencies:** a *direct* dependency `acc = vmax(acc, x)`
> makes the consumer wait the producer's **forward gap**, which is smaller than the retire
> latency thanks to the EXU bypass network. **Validated on the cycle-accurate A5 sim
> (`treduce_bench` probe kernels, all 9 cases PASS): vmax retire lat=5, dependent forward
> gap=2, vcmax retire lat=15; the vmax that consumes a vcmax scalar also issues at gap=2
> (forwarding works across SLIDE→ADD, NOT the full 15).** Independent ops pipeline at ~1 cyc
> (dual-issuing across EXQ0/EXQ1, measured steady gap=1). So a dependent vmax chain of k
> steps costs ~2k cycles, while an independent tree of k vmax costs ~⌈k/2⌉ cycles.
> **Inter-loop dependencies are costly** (see Proof P-A1-3) — eliminate them.
> *Note on the prior estimate:* an earlier validation (`case_bf16_64x128`) reported a
> forward gap of 3; the dedicated `probe_vmax_dep` kernel (a clean 64-iter dependent chain)
> measures steady-state median gap **2**. The 3 was an over-read from a mixed workload.

### Axis-0 `[M, N] → [1, N]` (column / "DN" fold)

Collapse M rows into 1 output row of N. Each output lane i = max of column i across rows.

**The key property:** `vmax` across rows is **element-wise (lane-aligned)** — lane i of
row 0 vs lane i of row 1 → directly produces column-i max. The output is already an
N-element vector, so **no cross-lane (SLIDE) reduce is ever needed**. Axis-0 uses
**0 SLIDE ops** — pure ADD, dual-issues 2/cyc.

**Rules:**
- **A0-1.** Use `vmax` over the M rows. **Never use `vcmax`/`vcgmax`** (the output is
  a vector, not a scalar; a cross-lane reduce would be wrong *and* waste a SLIDE op).
- **A0-2.** Use the **4-way accumulator fold** (the canonical `AbsReduceMax_DN` form), NOT a
  runtime binary tree. Keep 4 running accumulators `m0..3`; each iteration loads 4 rows
  (`vlds r0..3`) and folds each into its own accumulator (`vmax(mX, mX, rX)`) — the 4 vmax are
  independent (different accumulators) so they dual-issue at steady gap ~1. After the row loop,
  merge the 4 accumulators with 3 vmax (2 independent pairs + 1 dependent merge). 4-wide is the
  sweet spot (4 accumulators + 4 input VLs ≈ 8 live; wider risks spill). **Validated
  (`axis0_M64_N512`): 0 vcmax/vcgmax, 504 vmax at lat5/gap1 — pure ADD, 0 SLIDE. ✓**
- **A0-3.** Cost ≈ `(M/4)·per_group + merge` vmax cycles (independent, ~1/cyc steady), **0
  SLIDE**, M loads. Bottleneck = ADD throughput or LSU loads — never SLIDE.
- **A0-4.** The output (1 row of N) may itself need a follow-on axis-1 reduce (e.g. softmax:
  column-fold then per-row max) — that follow-on is an axis-1 problem, handled below.

```cpp
// Axis-0 [M,N]->[1,N]: vmax tree over rows, 0 SLIDE. Unroll 4.
vlds(v_r0, src + 0*stride, 0, NORM);                 // LSU
vlds(v_r1, src + 1*stride, 0, NORM);
vlds(v_r2, src + 2*stride, 0, NORM);
vlds(v_r3, src + 3*stride, 0, NORM);
vmax(v_m01, v_r0, v_r1, preg_all);                   // ADD, independent
vmax(v_m23, v_r2, v_r3, preg_all);                   // ADD, independent (dual-issues with v_m01)
vmax(v_acc, v_m01, v_m23, preg_all);                 // ADD, merge (depends on the pair)
// ... repeat for next groups of 4 rows, then merge the partial v_acc's ...
vsts(v_acc, dst, 0, NORM_B32, preg_all);             // output row of N
```
→ Real usage: `TQuant.hpp` `AbsReduceMax_DN` (4-way unrolled vmax + 3-vmax merge tree);
[vf-fusion-guide.md](vf-fusion-guide.md) §column-reduce (line ~696).

### Axis-1 `[M, N] → [M, 1]` (per-row collapse)

Collapse each row of N elements to 1 scalar. Output = M scalars. Each row's N elements
span `V = ⌈N / elemsPerVL⌉` VLs and must be collapsed cross-lane, so **≥1 SLIDE op
(`vcmax`) per row is unavoidable**. The recipe minimizes SLIDE and eliminates inter-loop
dependencies by using independent vmax trees + DINTLV pre-halving on the LSU.

**Rules (pick by V):**
- **A1-1.** **V = 1:** single `vcmax` (15 cyc). Trivial.
- **A1-2.** **V = 2–8 (Recipe D1 — DINTLV-halve + independent tree + 1 vcmax):** Load via
  `vlds DINTLV` (2 VL → even/odd, LSU ≈2 loads), `vmax(even,odd)` halves the row to V/2
  VLs **on LSU+ADD (free of SLIDE)**, repeat the independent vmax tree over V/2 VLs, then
  **1 vcmax**. The DINTLV+vmax pairs are independent → dual-issue. Cost ≈ `⌈V/4⌉ +
  treeCyc(⌈V/2⌉) + 15`.
- **A1-3.** **V = 9–16 (Recipe D2, u=4):** block the row into ⌈V/4⌉ blocks. Each block:
  load 4 VLs, independent vmax tree → 1 VL, `vcmax` → 1 scalar, **store scalar to UB**
  (no running accumulator). Blocks are fully independent → pipelined. Final: load the
  ⌈V/4⌉ scalars, 1 vcmax. Cost ≈ `⌈V/4⌉ + treeCyc(4) + 15`.
- **A1-4.** **V ≥ 17 (Recipe D2, u=8):** same as A1-3 with u=8 (wider block amortizes the
  15-cyc vcmax latency over more elements). **But the reduce is now LSU-load-bound**
  (loads ≈ V/2 cyc > EXU cyc) — so the EXU recipe is secondary; **double-buffer the loads
  to hide them under other work** (MTE2/VEC overlap, see
  [a5-core.md](../architecture/a5-core.md) §double-buffering).
- **A1-5 (anti-pattern).** **Never** do `vcmax`-per-VL (one vcmax per VL then combine) —
  proven dominated (Proof P-A1-1). And **never** carry a running scalar across loop iters
  via BRC+vmax (dependent chain → latency-bound, Proof P-A1-3).

**Recipe D1 pseudocode (V = 2–8):**
```cpp
// Row of V VLs (V<=8). DINTLV-halve + independent tree + 1 vcmax. 1 SLIDE op total.
vlds(v_even0, v_odd0, src, 0,      DINTLV_B32);      // LSU: VL pair 0 (elems 0..2V-1)
vlds(v_even1, v_odd1, src, 2*VL,   DINTLV_B32);      // LSU: VL pair 1 (if V>4)
vmax(v_h0, v_even0, v_odd0, preg_all);               // ADD indep: halves pair 0
vmax(v_h1, v_even1, v_odd1, preg_all);               // ADD indep: halves pair 1 (dual-issues)
// now have V/2 VLs (v_h0, v_h1, ...). independent tree to 1 VL:
vmax(v_t01, v_h0, v_h1, preg_all);                   // ADD (if >2 halves, build tree)
// ... tree merges ...
vcmax(v_rowmax, v_t01, preg_all, MODE_ZEROING);      // SLIDE: 1 vcmax -> 1 scalar
vstus(ureg, 1, v_rowmax, maxPtr, POST_UPDATE);       // LSU: stream scalar out
```

**Recipe D2 pseudocode (V ≥ 9, block u=8, dependency-free):**
```cpp
// Row of V VLs (V>8). Block-store: each block independent, final combine. No running dep.
uint16_t nblk = CeilDivision(V, 8);
for (uint16_t b = 0; b < nblk; ++b) {
    vlds(v0, src + b*8*VL + 0*VL, 0, NORM);          // LSU: 8 loads (block)
    vlds(v1, src + b*8*VL + 1*VL, 0, NORM);
    // ... v2..v7 ...
    vmax(m01, v0, v1, preg_all); vmax(m23, v2, v3, preg_all);   // ADD indep pairs
    vmax(m45, v4, v5, preg_all); vmax(m67, v6, v7, preg_all);
    vmax(m0123, m01, m23, preg_all); vmax(m4567, m45, m67, preg_all);
    vmax(mblk, m0123, m4567, preg_all);               // ADD: block -> 1 VL (8 VLs -> 1)
    vcmax(scalar_b, mblk, preg_all, MODE_ZEROING);    // SLIDE: -> 1 scalar (blocks independent)
    vstus(ureg, 1, scalar_b, partialPtr + b, POST_UPDATE);  // LSU: store block scalar (NO accumulator)
}
vstas(ureg, partialPtr, 0, POST_UPDATE);              // LSU: flush stream
mem_bar(VST_VLD);
// Final combine: load the nblk scalars (few, <1 VL), 1 vcmax.
vlds(v_partials, partialPtr, 0, NORM);
vcmax(v_rowmax, v_partials, preg_tail, MODE_ZEROING); // SLIDE: 1 vcmax over gathered scalars
```

**Tail handling (branch-free):** do **not** use runtime `if` on the tail. Instead keep a
`tail_count` and run a tail `for` loop that the compiler can see runs ≤1 time. This avoids
branching (which disrupts the hardware pipeline) while still handling the partial VL:

```cpp
uint16_t full_vls = N / elemsPerVL;
uint16_t tail_elems = N % elemsPerVL;
uint16_t tail_iters = CeilDivision(tail_elems, elemsPerVL);   // 0 or 1
for (uint16_t i = 0; i < full_vls; ++i) { /* full-VL body, static preg */ }
for (uint16_t t = 0; t < tail_iters; ++t) {                   // branch-free: runs 0 or 1 time
    MaskReg preg_tail = CreatePredicate<T>(tail_elems);        // generic: masks excess lanes
    // ... same body but with preg_tail instead of preg_all ...
}
```

### Recipe selection (summary)

| axis | reduction length | recipe | SLIDE ops | EXU cyc (latency-aware) |
|:----:|:----------------:|--------|:---------:|:-----------------------:|
| **0** | M rows | vmax-tree(M), unroll 4 | **0** | treeCyc(M) |
| **1** | V=1 | `vcmax` | 1 | 15 |
| **1** | V=2–8 | **D1**: DINTLV-halve + tree + 1 vcmax | 1 | ⌈V/4⌉+treeCyc(⌈V/2⌉)+15 |
| **1** | V=9–16 | **D2(u=4)** block-store + final vcmax | ⌈V/4⌉ | ⌈V/4⌉+treeCyc(4)+15 |
| **1** | V≥17 | **D2(u=8)** + double-buffer (LSU-bound) | ⌈V/8⌉ | load-bound (≈V/2) |

### Real LLM workloads → axis → recipe

Mapping reduction axes to NPU tiles (UB double-buffer sets rows/core; V = ⌈N/E⌉ is the
axis-1 length). Sources: [DSV4](https://arxiv.org/html/2606.19348v1),
[Qwen3-Next config](https://huggingface.co/Qwen/Qwen3-Next-80B-A3B-Instruct/blob/main/config.json),
[Kimi-K3 config](https://huggingface.co/moonshotai/Kimi-K3/blob/main/config.json).

| workload | reduce axis | length | V (bf16) | recipe |
|----------|:-----------:|:------:|:--------:|--------|
| softmax row-max over head_dim (Qwen3-Next 256) | 1 | 256 | 2 | D1 (DINTLV+vmax+vcmax) |
| softmax row-max over head_dim (Kimi K3 128) | 1 | 128 | 1 | vcmax |
| RMSNorm over hidden (DSV4-Pro 7168) | 1 | 7168 | 56 | D2(u=8) + double-buffer |
| RMSNorm over hidden (Qwen3-Next 2048) | 1 | 2048 | 16 | D2(u=4) |
| attention score max over KV (seq 8192) | 1 | 8192 | 64 | D2(u=8) + double-buffer |
| TQuant DN absmax (fold M rows) | **0** | M (32/64) | — | vmax-tree, 0 SLIDE |
| layernorm column-stats (fold rows→1 row) | **0** | M | — | vmax-tree, 0 SLIDE |

**A5 vs A6 tiling:** A6's larger UB (384 vs 256 KB) gives ~1.5× more rows/core, but V
(the reduction length) is unchanged → **same recipe**, only rows/core (throughput) differs.
A5 has 72 vec cores vs A6's 36, so A5 processes 2× the rows in parallel for the same V.

---

## Choosing the Right Reduce

| Reduction Shape | Direction | Best Instructions | Notes |
|:---------------:|:---------:|:-----------------:|-------|
| `[M, N] → [M, 1]` | ND (per-row) | `vcmax`/`vcadd`/`vcmin` | 1 instruction per row-VL |
| `[M, N] → [M, groups]` | ND (per-group) | `vcgmax`/`vcgadd` | 1 instruction per VL → 8 outputs |
| `[M, N] → [1, N]` | DN (across rows) | `vadd`/`vmax`/`vmin` | M loads + M-1 ops per VL |
| Large ND with output accumulation | ND | `vcgmax` + `vstus`/`vstas` | Amortizes SLIDE cost |
| ND when EXQ0 is saturated | ND | DINTLV + `vmax` + `vcgmax` | Offloads pre-reduction to ADD |

---

## Common Pitfalls

1. **SLIDE serialization**: Multiple `vcmax` + `vcadd` in the same loop iteration will queue
   behind each other on EXQ0. Interleave them with ADD/MUL work that can run on EXQ1.

2. **vcgmax output count**: Always 8 elements regardless of input dtype. For B16, each block
   has 16 elements → 8 group maxes. Don't assume output count = VL / block_size.

3. **vstus + vstas with < 32B**: If total streamed bytes < 32B, `vstas` will assert. Use a
   direct `vsts` with `ONEPT_B32` instead.
   → See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) §4b.5 pitfall #1.

4. **Predicate propagation in vcmax**: `vcmax` reduces only the predicated lanes. If you want
   the max of the entire VL, use `pset_b32(PAT_ALL)`, not a partial predicate.

5. **Type cast for unsupported dtypes**: Use `(vector_fXX &)` cast to reinterpret register bits.
   This only works when the bit representation is compatible (e.g., bf16 max works via f16 max
   because bf16 mantissa ordering matches comparison ordering).

---

## Related Documents

→ [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — SLIDE sub-unit details, EXQ0 pinning, throughput/latency table
→ [performance/prediction.md](../performance/prediction.md) — Bottleneck analysis decision tree, Pattern D
→ [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — Complete AbsReduceMax decomposition (all three reduce variants)
→ [intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) — Interleave/deinterleave ops (also SLIDE)
→ [strided-unaligned-access.md](strided-unaligned-access.md) — vstus/vstas pattern for accumulating reduce results
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) — §5 (peel iter-0 vs vbr-init), §6 (tail split), §8 (register-spill in the 4-way accumulator fold) consolidate this doc's §5

---

## Appendix: Proofs for §5 (Row-Reduce Recipes)

Notation: `V = ⌈N/E⌉` (VLs per row, E = elemsPerVL). Latencies (validated on the
cycle-accurate A5 sim — see "Ground-truth validation" below): vmax retire latency L=5,
thpt=1 (ADD); vcmax/vcgmax L=15 thpt~1 (SLIDE, EXQ0-only, no dual-issue); vlds L≈9 (LSU,
overlaps EXU). `treeCyc(k)` = cycles for an independent binary tree of k vmax leaves at
2/cyc ≈ ⌈log₂k⌉.

> **Critical dependency-latency distinction (validated):** a *direct* dependency
> (`acc=vmax(acc,x)`) does NOT wait the full retire latency (5). The EXU **bypass/forwarding
> network** lets the dependent consumer **issue 2 cycles** after the producer (measured by
> `treduce_bench/probe_vmax_dep`: steady-state median vmax→dependent-vmax forward gap = **2**
> cyc, not 5). So a dependent vmax chain of k steps costs ~2k cycles. The same gap-2
> forwarding applies **across SLIDE→ADD** — a `vmax` consuming a `vcmax` scalar also issues at
> gap 2 (`probe_vcmax_dep`), NOT the full vcmax retire latency 15. *Independent* ops cost
> throughput (vmax dual-issues at steady gap ~1). The 2-vs-5 distinction does not change
> the recipe crossovers but sharpens the absolute cost.

### Ground-truth validation (cycle-accurate sim, `treduce_bench`)

Validated on A5 sim (`Ascend950PR_9599`) with the throwaway `treduce_bench` testcase — 9
isolated micro-kernels, **all PASS correctness (max diff 0)**. Measured from
`core0.veccore0.rvec.EXU.dump` (issue + retire cycles):

| case | ticks | simd_busy | VMAX (n / lat / steady-gap) | VCMAX (n / lat / gap) |
|------|------:|----------:|-----------------------------|-----------------------|
| `probe_vmax_indep` (4 accums) | 4281 | 245 | 252 / 5 / 1 | — |
| `probe_vmax_dep` (1-acc chain) | 2653 | 180 | 64 / 5 / **2** | — |
| `probe_vcmax_dep` (vcmax→vmax) | 2675 | 258 | 63 / 5 / **2** | 64 / 15 / 2 |
| `grp_b32_hif` (vcmax×128) | 4099 | 267 | — | 128 / 15 / 1 |
| `axis0_M64_N512` (4-way fold) | 6779 | 562 | 504 / 5 / 1 | — |
| `axis1_D1_V2` (256 rows) | 8769 | 641 | 256 / 5 / 2 | 256 / 15 / 1 |
| `axis1_D2u8_V32` (dep-free) | 3101 | 144 | 31 / 5 / 1 | 5 / 15 / 10 |
| `axis1_D2u8_V128` (dep-free) | 3244 | 287 | 127 / 5 / 1 | 17 / 15 / 11 |
| `axis1_T3_V128` (running scalar) | 3443 | 447 | 127 / 5 / 2 | 128 / 15 / 2 |

- **vmax retire latency = 5** ✓ (every vmax, every case).
- **vcmax retire latency = 15** ✓ (every vcmax). `vabs` lat = 4 ✓.
- **Independent vmax dual-issue steady gap = 1** (not 0; the scheduler inserts 1 cyc).
- **Dependent vmax forward gap = 2** (NOT 3 — the prior `case_bf16_64x128` reading of 3 was
  an over-read from a mixed workload; the clean `probe_vmax_dep` chain measures 2).
- **SLIDE(vcmax)→ADD(vmax) consumer gap = 2** — forwarding works across SLIDE→ADD; the
  consuming vmax does NOT wait the full 15. (Earlier claim of "~15 cyc/step for SLIDE→ADD"
  was wrong.)
- **Anti-pattern T3 vs D2u8 (V=128):** simd 447 vs 287 → T3 is **1.56× slower**. Confirms D2
  wins; ratio smaller than the older "~2×" estimate due to the corrected gap=2.
- **LSU-bound regime:** D2u8 simd_busy scales ~linearly with V (144→287 for V=32→128) →
  loads dominate at large V. ✓
- **Compiler limitations found (documented in §4):** A5 has no B8 `vcgmax`; the 2-dst
  `vlds DINTLV_B32` / `vdintlv` intrinsics crash bisheng's backend in hand-written code
  (only the `TQUANT<>` macro path lowers them). The `grp_b32_hif` (vcmax) and axis cases
  validate what is hand-writable.

### P-A0-1: Axis-0 `[M,N]→[1,N]` needs 0 SLIDE ops

`vmax` is element-wise: lane i of the output = max of lane i across the M input rows. The
output is an N-element vector (one max per column) already in the correct lanes — there is
no cross-lane collapse to perform. `vcmax`/`vcgmax` reduce *across* lanes to a scalar,
which is the wrong operation (it would collapse the N columns to 1). Therefore axis-0 uses
only `vmax` (ADD, 0 SLIDE). Cost = `treeCyc(M)` cycles (independent vmax, 2/cyc), 0 SLIDE
ops, M loads. ∎

### P-A1-1: `vcmax`-per-VL is dominated (never optimal for axis-1)

Technique T1: one `vcmax` per VL (V of them) + a final combine. The V vcmax each consume
EXQ0 (SLIDE, no dual-issue) → V×1 = V cycles just for the vcmax chain, plus each has 15-cyc
latency but they pipeline at thpt 1 across independent VLs. Alternative D1 (V=2–8): DINTLV-
halve + independent tree + **1 vcmax**. D1 uses 1 SLIDE op; T1 uses V+1. D1's EXU cost
`⌈V/4⌉+treeCyc(⌈V/2⌉)+15` < T1's `V+1+15` for all V≥2 (e.g. V=8: D1=19, T1=24). At V=1 they
tie (both = 1 vcmax = 15). So T1 is **never strictly better** and worse for V≥2. ∎

### P-A1-2: D1 (DINTLV-halve) optimal for V=2–8

D1 cost = `⌈V/4⌉` (the V/2 independent DINTLV-pair vmax, ~1/cyc steady) + `treeCyc(⌈V/2⌉)` (independent
tree over the halves) + 15 (1 vcmax, retire latency paid once at the end). Compare D2(u=4) =
`⌈V/4⌉+treeCyc(4)+15` = `⌈V/4⌉+2+15`. For V≤8, `treeCyc(⌈V/2⌉) ≤ treeCyc(4)=2`, so D1 ≤ D2
(D1 reuses the DINTLV free-halve instead of a 4-wide block). The dependent chain T2dep =
`(V-1)·2 + 15` (validated forward gap 2/cyc per step, NOT retire latency 5) is worse
(V=8: T2dep=29, D1≈19). D1 wins for V=2–8. ∎

### P-A1-3: Inter-loop dependencies are costly (D2 block-store eliminates them)

A running-scalar pattern (T3): per block, vcmax → 1 scalar, then `BRC`-load running max +
`vmax` to fold. The fold `vmax(running, block_scalar)` is a **direct dependency** on the
previous iteration's running max → each iter waits **2 cyc** (validated vmax forward gap,
measured by `treduce_bench/probe_vmax_dep`; full retire is 5 but the EXU bypass forwards at
gap 2). For B blocks: ~2B cycles for the fold chain, plus B vcmax (15 cyc retire, but
throughput-1 across independent blocks). Total ≈ B·(2+1) = 3B. D2 (dependency-free): each
block produces a scalar **stored to UB** (no accumulator); blocks are independent → vcmax
across blocks pipeline at thpt 1. Final combine is 1 vcmax over the gathered B scalars.
D2 cost ≈ `B·1 + treeCyc(u) + 15` (the B vcmax are independent → thpt, not latency).
**Measured (`treduce_bench`, V=128, u=8, B=16):** D2u8 simd_busy=287, T3 simd_busy=447 →
**T3 is 1.56× slower** than D2. (The ratio is smaller than the older "~2×" estimate because
the corrected forward gap is 2, not 3, and the SLIDE→ADD consumer also forwards at gap 2 —
see below.) D2 still wins decisively because it removes the dependency chain.
**Important correction on SLIDE→ADD forwarding:** an earlier version of this proof claimed
the `vmax` consuming a `vcmax` scalar paid the full 15-cyc SLIDE latency (no forwarding).
That is **wrong** — `probe_vcmax_dep` measures the consuming vmax at steady issue gap 2,
identical to vmax→vmax. The EXU bypass forwards SLIDE→ADD at gap 2. The only true 15-cyc
dependency is SLIDE→SLIDE (vcmax→vcmax), which does not arise in the D1/D2/T3 recipes. ∎

### P-A1-4: Crossover to LSU-bound at V ≥ ~16

Loads needed = V VLs (or V/2 DINTLV-pairs ≈ V load-equivalents at ~2 LD each). LSU issues
2 loads/cyc → load cyc ≈ V/2. Best EXU cost (D2-u8) ≈ `⌈V/8⌉ + treeCyc(8) + 15` = `⌈V/8⌉+18`.
Solve `V/2 ≥ ⌈V/8⌉+18`: at V=16, LSU=8, EXU=20 → EXU-bound; at V=48, LSU=24, EXU=24 →
crossover; at V=64, LSU=32, EXU=26 → **LSU-bound**. So for V ≥ ~48 (e.g. DSV4-Pro 7168
bf16 V=56, attn 8192 fp32 V=128) the reduce is **load-bound**: no EXU recipe choice can
beat the load time. The only lever is **double-buffering** to hide loads under MTE2/VEC
(see [a5-core.md](../architecture/a5-core.md) §double-buffering). ∎

### P-A1-5: Block width u=8 optimal for V ≥ 17 (amortization)

D2 cost = `⌈V/u⌉ + treeCyc(u) + 15`. For fixed V, increasing u reduces ⌈V/u⌉ (fewer blocks
→ fewer vcmax) but raises treeCyc(u) (deeper per-block tree) and risks register spill (u
live VLs + accumulators). u=4: cost ≈ ⌈V/4⌉+17; u=8: ≈ ⌈V/8⌉+18. For V≥17, ⌈V/8⌉+18 <
⌈V/4⌉+17 (e.g. V=32: u8=22 < u4=25). u=16 would give ⌈V/16⌉+19 but needs ≥16 live VLs +
tree accumulators → spill risk on a loaded loop. **u=8 is the sweet spot** for V≥17. For
V=9–16, u=4 suffices (fewer live regs, ⌈V/4⌉ small). ∎
