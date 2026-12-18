# Flash Attention MXFP8 DN Softmax: Fused vs Unfused Performance Analysis

Cycle-accurate comparison of handwritten fused DN (column-reduce) softmax vs PTO tile-macro
softmax on A5 (Ascend910_9599), using `csjlchen/pto-isa`, branch `fa4_mxfp8_new`.

**Source**: `kernels/manual/a5/flash_atten_mxfp8/pto_macro_fa_dn_softmax_fused.hpp`
**Config**: H=128, S0=128, S1=256, CUBE_S0=128, TILE_S1=128 (2 tiles: 1 init + 1 not-init)
**Simulator**: CA model, `bash run.sh -r sim -v Ascend910_9599 --mode_dn --fused`

---

## 1. Results Summary (post-TQuant mem_bar fix)

| Metric | Unfused | Fused (softmax-only) | Delta | % Change |
|--------|---------|-------|-------|----------|
| **veccore0 system ticks** | **33,471** | **29,528** | **-3,943** | **-11.8%** |
| veccore0 kernel ticks | 33,255 | 29,312 | -3,943 | -11.9% |
| veccore1 kernel ticks | 33,254 | 29,330 | -3,924 | -11.8% |
| cubecore0 kernel ticks | 30,763 | 26,807 | -3,956 | -12.9% |
| **SIMD busy cycles** | **24,666** | **20,926** | **-3,740** | **-15.2%** |
| Scalar busy cycles | 3,038 | 2,885 | -153 | -5.0% |
| MTE3 busy cycles | 2,664 | 2,571 | -93 | -3.5% |

**Bottleneck**: veccore remains the critical path in both versions (33.5k > 31.0k for unfused;
29.5k > 27.0k for fused). AIC completes ~4k ticks faster than AIV, so AIV softmax fusion
directly reduces end-to-end latency.

---

## 2. DN vs ND: Why This Fusion Is Different

The [ND softmax fusion case study](fa-softmax-fusion.md) achieved a 66% SIMD reduction by fusing
row-reduce operations. This DN case is fundamentally different:

| Aspect | ND (row-reduce) | DN (column-reduce) |
|--------|-----------------|---------------------|
| Tile layout | 128 rows x 128 cols (FP32) | 128 rows x 64 cols (1 VL per row) |
| Reduce dimension | Across columns within each row | Across rows for each column position |
| Reduce instruction | `vcmax`/`vcadd` (SLIDE, EXQ0-only) | `vmax`/`vadd` (ADD, dual-issue) |
| SLIDE usage | Heavy — each row reduces via cross-lane ops | **Zero** — element-wise ops only |
| UB traffic per pass | 64 KB (128x128x4B) | 32 KB (128x64x4B = 128 VLs) |
| Key bottleneck (unfused) | SLIDE serialization + UB round-trips | UB round-trips + VF overhead |

**Critical architectural insight**: DN format avoids SLIDE instructions entirely because
column-reduce is just element-wise `vmax`/`vadd` across rows. Each row is one VL (64 FP32
elements), and reducing 128 rows to 1 VL requires 128 element-wise operations — all on the
ADD sub-unit with dual-issue capability. This makes DN softmax inherently more efficient than
ND softmax per reduce operation, but the unfused version still pays heavy UB round-trip costs
between the 5 PTO macros.

---

## 3. Unfused PTO Macro Expansion

The unfused init-path softmax executes 5 separate PTO macros, each creating its own VF:

```
TCOLMAX(max, X)              →  VF1: load 128 VLs, vmax fold → store 1 VL (max)
TCOLEXPANDSUB(X, X, max)     →  VF2: load 128 VLs + broadcast max, vsub → store 128 VLs
TMULS(X, X, scale)           →  VF3: load 128 VLs, vmuls → store 128 VLs (compiler auto-fuses
TEXP(X, X)                          with TMULS + TCOLSUM into 1 VF)
TCOLSUM(sum, X, tmp, false)  →  ↑ merged into VF3
```

### Per-VF Ticks (Unfused Init Path)

| VF | Operation | Ticks | Loads | Stores | ExOps | UB Read (B) | UB Write (B) |
|----|-----------|------:|------:|-------:|------:|------------:|-------------:|
| 1 | TCOLMAX | 180 | 128 | 1 | 128 | 32,768 | 256 |
| 2 | TCOLEXPANDSUB | 1,627 | 256 | 128 | 256 | 65,536 | 32,768 |
| 3 | TMULS+TEXP+TCOLSUM | 618 | 384 | 257 | 640 | 98,304 | 65,792 |
| **Total** | | **2,425** | **768** | **386** | **1,024** | **196,608** | **98,816** |

VF3 shows the compiler auto-fused TMULS + TEXP + TCOLSUM into a single VF (note: 384 loads =
3 passes over 128 rows; 640 ExOps = 128 vmuls + 128 vexp + 128 vadd + padding). This is the
compiler's VF fusion at work — it can merge adjacent PTO macros because they don't use
`POST_UPDATE` or `__VEC_SCOPE__` boundaries.

### The Cost of Not Fusing: UB Traffic Analysis

The 5-macro sequence touches the full tile **multiple times**:

| Operation | Reads | Writes | Running UB total |
|-----------|:-----:|:------:|:----------------:|
| TCOLMAX | 128 VLs | 1 VL | 32 KB read |
| TCOLEXPANDSUB | 128+128 VLs | 128 VLs | 97 KB read, 33 KB write |
| TMULS | 128 VLs | 128 VLs | 130 KB read, 65 KB write |
| TEXP | 128 VLs | 128 VLs | 163 KB read, 98 KB write |
| TCOLSUM | 128 VLs | 1 VL | 195 KB read, 98 KB write |

**Total unfused: 195 KB read + 98 KB write = ~293 KB of UB traffic** for a 32 KB tile.
The tile data is read/written ~9x its size.

---

## 4. Fused Implementation

The fused version replaces all 5 macros with a single `__VEC_SCOPE__` containing two
register-resident passes:

### Phase 1: Column Max (128 rows → 1 VL)

```
load rows 0-3 into 4 accumulator regs (v_max0..v_max3)
for row = 4 to 127, step 4:
    load row → vmax(v_maxN, v_maxN, v_row)   // 4-way interleaved to hide 5-cyc vmax latency
merge: vmax(max0, max0, max1); vmax(max2, max2, max3); vmax(max0, max0, max2)
store max0
```

- 128 loads + 124 vmax ops + 3 merge vmax ops + 1 store = ~256 instructions
- No UB writes for intermediates; max stays in register

### Phase 2: exp(scale*(x-max)) + column sum

```
pre-compute: v_scale_max = vmuls(max, scale)   // 1 instruction, stays in register
zero 4 sum accumulators (v_sum0..v_sum3)
for row = 0 to 127, step 4:
    4x vlds (POST_UPDATE)
    4x vmuls(v, v, scale)        // MUL sub-unit
    4x vsub(v, v, v_scale_max)   // ADD sub-unit
    4x vexp(v, v)                // LNEXP sub-unit
    4x vadd(v_sumN, v_sumN, v)   // ADD sub-unit
    4x vsts (POST_UPDATE)        // in-place writeback for TTRANS
merge sums; store sum0
```

- 128 loads + 128 vmuls + 128 vsub + 128 vexp + 128 vadd + 128 stores = ~768 instructions
- **Only 2 UB round-trips** (1 read pass + 1 write pass) vs 9x in the unfused version

### Per-VF Ticks (Fused Init Path)

| VF | Operation | Ticks | Loads | Stores | ExOps | UB Read (B) | UB Write (B) |
|----|-----------|------:|------:|-------:|------:|------------:|-------------:|
| 1 | Fused softmax | 512 | 256 | 130 | 648 | 65,536 | 33,280 |

**Fused: 65 KB read + 33 KB write = ~98 KB of UB traffic**. This is 3x less than unfused.

---

## 5. Softmax-Specific Speedup

| Path | Unfused (ticks) | Fused (ticks) | Speedup |
|------|----------------:|--------------:|--------:|
| Init softmax | 2,425 | 512 | **4.74x** |
| Not-init softmax | 2,697 | 675 | **4.00x** |
| **Total softmax** | **5,122** | **1,187** | **4.31x** |

The softmax portion is reduced by **76.8%** (3,935 ticks saved). However, softmax accounts
for only ~15% of total veccore work (5,122 / 33,351), so the end-to-end improvement is 11.8%
(3,941 ticks saved out of 33,351). The remaining 85% is dominated by **TQUANT<MXFP8>**
(~10,900 ticks per tile = ~60% of total AIV time).

---

## 6. Instruction Selection Analysis (Corrected)

### The exp(scale*(x-max)) Decision: Three Options Evaluated

The inner loop computes `exp(scale * (x - max))` for each of 128 rows. Three instruction
sequences were evaluated.

**Critical correction**: All LNEXP instructions (vexp, vexpdif, vdiv, etc.) have **thpt=4 per
EXQ** on A5. Both vexp and vexpdif have identical throughput. Previous analysis incorrectly
assumed vexp thpt=1 — this was wrong and led to incorrect instruction selection.

#### Option A: vmuls + vsub + vexp (current implementation)

```
vmuls(v, v, scale)                    // MUL sub-unit, thpt=1, lat=7
vsub(v, v, scale_max)                 // ADD sub-unit, thpt=1, lat=6
vexp(v, v)                            // LNEXP sub-unit, thpt=4, lat=15
```

3 instructions per row, all on DIFFERENT sub-units.

**Throughput analysis (128 rows, 4x unroll, dual-EXQ):**

| Resource | Instructions | Wall-clock cycles |
|----------|:-----------:|:-----------------:|
| MUL (vmuls) | 128 | 64 (round-robin EXQ0/EXQ1) |
| ADD (vsub + vadd) | 256 | 128 |
| **LNEXP (vexp)** | **128** | **256** (thpt=4 × 128 / 2 EXQs) |
| Store port | 128 | 128 (1/cyc limit) |
| **Bottleneck** | | **256 (LNEXP-limited)** |

#### Option B: vmadd + vexp (re-examined)

```
vmadd(v, scale_vec, neg_scale_max)    // MUL sub-unit, thpt=1, lat=7
vexp(v, v)                            // LNEXP sub-unit, thpt=4, lat=15
```

2 instructions per row. `vmadd(Vd, Vn, Vm) = Vn * Vd + Vm`, so:
`v = scale_vec * v + neg_scale_max = scale*x + (-scale*max) = scale*(x - max)`.

**Throughput analysis:**

| Resource | Instructions | Wall-clock cycles |
|----------|:-----------:|:-----------------:|
| MUL (vmadd) | 128 | 64 |
| ADD (vadd only) | 128 | 64 |
| **LNEXP (vexp)** | **128** | **256** |
| Store port | 128 | 128 |
| **Bottleneck** | | **256 (LNEXP-limited, same as A)** |

**Status**: Initially rejected due to 3-30% correctness errors. Root cause was **wrong operand
mapping**: `vmadd(Vd, Vn, Vm)` computes `Vd = Vn * Vd + Vm` (Vd is both multiplicand and
output). Our initial implementation had the operands reversed, producing incorrect results that
were then amplified by vexp. With correct operand ordering and pre-computed `neg_scale_max =
-scale * max`, the FMA semantics produce `scale * x - scale * max = scale * (x - max)`.

**Potential**: Saves 128 vsub + 128 vmuls → just 128 vmadd. Fewer instructions (16 vs 24 per
4-row iteration) reduce dispatch pressure. Same LNEXP bottleneck (256 cycles), but fewer total
instructions may reduce pipeline overhead. Worth re-testing with corrected operand order.

#### Option C: vmuls + vexpdif (re-evaluated — now attractive)

```
vmuls(v, v, scale)                    // MUL sub-unit, thpt=1, lat=7
vexpdif(v, v, scale_max)             // LNEXP sub-unit, thpt=4, lat=17
```

2 instructions per row. `vexpdif(a, b) = exp(a - b)` fuses subtract + exp.

**Throughput analysis:**

| Resource | Instructions | Wall-clock cycles |
|----------|:-----------:|:-----------------:|
| MUL (vmuls) | 128 | 64 |
| ADD (vadd only) | 128 | 64 |
| **LNEXP (vexpdif)** | **128** | **256** (thpt=4 × 128 / 2 = same as vexp!) |
| Store port | 128 | 128 |
| **Bottleneck** | | **256 (LNEXP-limited, identical to A)** |

**Previous rejection was wrong.** The earlier analysis assumed vexp thpt=1 and vexpdif thpt=4,
making vexpdif 4x worse. In reality both have thpt=4. vexpdif saves 128 vsub instructions
(eliminates 64 ADD-unit cycles) with zero additional LNEXP cost. Total instructions per 4-row
iteration: 20 (vs 24 in Option A).

### Summary: LNEXP thpt=4 is the True Bottleneck

| Option | LNEXP cyc | ADD cyc | MUL cyc | Store cyc | Total instr | Bottleneck |
|--------|:---------:|:-------:|:-------:|:---------:|:-----------:|:----------:|
| A: vmuls+vsub+vexp | 256 | 128 | 64 | 128 | 768 | LNEXP (256) |
| B: vmadd+vexp | 256 | 64 | 64 | 128 | 512 | LNEXP (256) |
| C: vmuls+vexpdif | 256 | 64 | 64 | 128 | 640 | LNEXP (256) |

All three options are **LNEXP-bottlenecked at 256 cycles** — the instruction selection does not
change the throughput bottleneck. The difference is in dispatch pressure and pipeline overhead:
Option B has fewest instructions, Option C is second. Both are improvements over the current
Option A. Option B requires correct vmadd operand mapping (needs re-verification). Option C
works with the existing vexpdif instruction, which is known correct.

### Why 4x Unroll?

The inner loop uses 4 independent register sets (v0..v3 with v_sum0..v_sum3) to hide
write-after-read latencies:

| Instruction | Sub-unit | Latency | Cycles hidden by 4x unroll |
|-------------|----------|:-------:|:--------------------------:|
| vmax | ADD | 5 | 4 (sufficient: next use at cycle 4) |
| vmuls | MUL | 7 | 4 (consumer vsub delayed by 4) |
| vsub | ADD | 6 | 4 |
| vexp | LNEXP | 15 | 4 (but consumer vadd can overlap via bypass) |
| vadd | ADD | 6 | 4 |

With 5-cycle vmax latency and 4x unroll, there is a potential 1-cycle stall per accumulator
rotation. Increasing to 5x or 8x unroll would eliminate this, but the benefit is marginal
(< 5 cycles over the full loop) and increases register pressure.

---

## 7. VF Count Increase: Why More VFs But Fewer Cycles

The fused version has MORE VFs (28 vs 21) despite being faster. This is because:

1. **`__VEC_SCOPE__` prevents compiler VF fusion**: The hand-fused `__VEC_SCOPE__` blocks
   create hard VF boundaries. The compiler cannot merge them with adjacent PTO macros
   (TMAX, TSUB, TMULS on 1-VL tiles). In the unfused version, the compiler auto-fuses
   some PTO macros together (e.g., TMULS+TEXP+TCOLSUM into 1 VF).

2. **Second tile subset has finer VF granularity**: The fused not-init path creates separate
   VFs for Phase 1 (colmax), intermediate PTO ops, and Phase 2 (exp+sum). The unfused version
   merges more of these into mega-VFs (e.g., VF 44 in unfused accumulates 953 KB of UB traffic
   in a single VF).

**Each VF has ~30-50 cycles of entry/exit overhead.** The extra 7 VFs cost ~210-350 cycles.
But the fusion saves ~3,935 cycles from eliminated UB round-trips, so the net is still a
large positive.

---

## 8. What Limits Further Improvement

### TQUANT<MXFP8> Dominates AIV Time

| Component | Ticks (fused) | % of veccore |
|-----------|:------------:|:------------:|
| TQUANT (×2 tiles) | ~21,800 | 74% |
| Fused softmax (×2 tiles) | ~1,187 | 4% |
| TTRANS + TMUL + TADD + other | ~3,000 | 10% |
| VF overhead + pipeline | ~3,400 | 12% |

TQUANT<MXFP8> accounts for ~74% of AIV time. Each TQUANT invocation takes ~10,900 ticks
(8,429 main body + 2,471 continuation + cleanup VFs). Fusing TQUANT would require
reimplementing its complex dintlv → group-max → scale → quant → NZ-reorder pipeline
in CCE intrinsics — a much larger effort with high risk.

### LNEXP thpt=4 is the Inner-Loop Bottleneck

With corrected throughput data, the dominant bottleneck in Phase 2 is the **LNEXP sub-unit at
256 cycles** (128 vexp × thpt=4 / 2 EXQs), not the store port (128 cycles) or ADD sub-unit
(128 cycles). No instruction selection change can improve this — all three options (vmuls+vsub+vexp,
vmadd+vexp, vmuls+vexpdif) are equally LNEXP-limited at 256 cycles. The only way to reduce this
would be to reduce the number of rows (smaller tile) or avoid vexp entirely (impossible for softmax).

---

## 9. Key Takeaways for DN Fusion

1. **DN reduce avoids SLIDE entirely**: Column-reduce uses element-wise `vmax`/`vadd` across
   rows, not cross-lane `vcmax`/`vcadd`. This means DN softmax doesn't suffer from EXQ0
   serialization. The gains from fusion come purely from UB traffic elimination.

2. **Two-pass structure is mandatory**: Unlike ND softmax where a single-pass DINTLV trick
   can process 2 rows simultaneously, DN softmax needs the column max before computing exp.
   There is no way to avoid reading the tile twice (once for max, once for exp+sum).

3. **LNEXP thpt=4 is the fundamental limit**: With 128 vexp/vexpdif and thpt=4 per EXQ, the
   minimum Phase 2 LNEXP time is 256 cycles (128 × 4 / 2 EXQs). This exceeds the store port
   bottleneck (128 cycles). No instruction selection can beat this — only reducing the number
   of rows or avoiding vexp entirely would help.

4. **vexp and vexpdif have IDENTICAL throughput (thpt=4)**: Previous analysis wrongly claimed
   vexp thpt=1 — this led to incorrect rejection of vexpdif. For DN softmax, `vmuls + vexpdif`
   is equal or better than `vmuls + vsub + vexp` (same LNEXP cost, fewer instructions).
   Similarly, `vmadd + vexp` is attractive (fewest instructions) if operand mapping is correct.

5. **`__VEC_SCOPE__` breaks compiler VF fusion**: Hand-fused blocks create VF boundaries that
   prevent the compiler from merging them with adjacent operations. This adds ~30-50 cycles
   of overhead per extra VF. Account for this when estimating fusion benefits — the savings
   must exceed the VF overhead cost.

6. **vmadd semantics: `Vd = Vn * Vd + Vm`**: The destination register is the multiplicand.
   Previous correctness failure was due to wrong operand mapping, not FMA precision. With
   correct operand ordering (`vmadd(v, scale_vec, neg_scale_max)` where v contains x),
   the result is `scale * x - scale*max = scale*(x-max)`. Needs re-verification.

---

## 9b. DN-Native TQuant: MX Group Alignment Challenge

### The TTRANS Overhead Problem

The current pipeline (both fused and unfused softmax) requires **TTRANS** (DN→ND transpose)
before TQUANT, costing **~8,371 cycles** per tile — the single most expensive VF, dominated
by the gather unit and store port saturation. Eliminating TTRANS would remove ~28% of
the total vector pipeline time.

### DN-Native TQuant Approach

A DN-native TQUANT skips TTRANS and quantizes directly on DN-formatted softmax output:
- Reads data column-by-column (DN contiguous direction)
- Groups 32 consecutive bytes (= 32 consecutive rows) under one MX shared exponent
- Produces FP8 data in DN order and E8M0 scales in DN order

### The MX Group Alignment Issue

In standard ND MXFP8, the 32-element MX groups cover **32 consecutive columns** per row.
For P×V matmul, this aligns with the **reduction dimension** (K = columns of P).

In DN MXFP8, the 32-element MX groups cover **32 consecutive rows** per column group.
For P×V matmul, this aligns with the **output dimension** (M = rows of P), NOT the
reduction dimension.

| Approach | MX groups along | For P×V matmul |
|---|---|---|
| ND (standard) | 32 columns per row (K dim) | Aligned with reduction ✓ |
| DN (native) | 32 rows per column (M dim) | Aligned with output dimension |

### Why ND Scales + DN Data Fails

An attempt to reformat only the scales to ND order while keeping FP8 data in DN order
produced `p=OK` (dequantized comparison passes) but `pv=FAIL` (cube matmul wrong):

- The P check in main.cpp uses **software index arithmetic** to pair data↔scale → correct ✓
- The cube hardware pairs data↔scale based on **L0A fractal byte position** → wrong ✗
- Root cause: scales and data must use the SAME MX group alignment for the cube to pair correctly

### Correct Path Forward

Keep **everything DN-consistent**: FP8 data, scales, and TileMatPData all in DN/ColMajor:

```
Softmax (FP32, DN)  →  DN-native TQUANT  →  ColMajor Mat tile  →  L0A
     no TTRANS              ↓                     ↓
                     DN FP8 + DN scales    ColMajor fractal ensures
                     MX groups along       cube pairs data↔scale
                     rows (M dim)          using row-contiguous groups
```

The `TileMatPData` must use `BLayout::ColMajor` to match DN data ordering.
This ensures the L0A fractal's contiguous-byte direction matches the MX groups.

See `flash_atten_mxfp8/DN_MXFP8_DATA_FLOW.md` for the full analysis.

---

## 9c. DN-Native TQuant Stage 2: Explicit Exponent Packing (case study)

**Symptom observed.** The DN-fused-softmax path passed correctness on a particular
build of the kernel (Apr-26 .so, md5 `786e8b1e…`) but a *byte-identical-source*
rebuild (md5 `ab89e771…`) failed with the unmistakable DN↔ND rotation
fingerprint:

```
FAIL[r·128+c] = PASS[(2r + 1{c≥64})·128 + (c mod 64)]
err count: 16223,  max diff: 0.7545
```

Stage 1 (max reduce) and Stage 3 (FP8 data) were byte-identical between the two
binaries. Only Stage 2 (`ExtractB8ExponentAndScaling`) differed. PC × dist-mode
tally for both dumps inside the Stage-2 PC range:

| Build | Inside-loop exponent stores | Post-loop exponent store |
|---|---|---|
| **Working (Apr-26)** | — | 1× `RV_VSTI` `dist:NORM_B32` of a packed accumulator |
| **Broken (today)**   | 8× `RV_VST`  `dist:PK4_B32` of `vb32_shared_exp` | (none) |

The two layouts at `expPtr` are transposes of each other:

- **NORM_B32 of packed accumulator** (working): each B32 word at `expPtr[lane]`
  packs 4 chunk-bytes via `<< i·8 | OR`. MX groups for `lane` are contiguous
  in one B32 word → **DN-consistent** (groups stride along rows = lanes).
- **PK4_B32 × NUM_CHUNKS** (broken): bytes `[0..63]` = chunk-0 exps across
  lanes, `[64..127]` = chunk-1, etc. MX groups stride along bytes
  (lane-minor) → **ND-like**.

The cube/MMAD downstream pairs scales with FP8 data by L0A fractal byte
position; only the DN packing satisfies that contract (§9b).

**Source the working binary was emitted from.** The original Stage 2 was the
"obvious" loop:

```cpp
for (uint16_t i = 0; i < NUM_CHUNKS; ++i) {
    /* …compute vb32_shared_exp, vb32_scaling… */
    vsts(vb32_shared_exp, expPtr,     i * elemPerVL / 4, PK4_B32,  preg);
    vsts(vb32_scaling,    scalingPtr, i * elemPerVL,     NORM_B32, preg);
}
```

The Apr-26 compiler had folded the four `PK4_B32` stores into a single packed
NORM_B32 store via `vshls + vor` across iterations. The today's compile no
longer applies that peephole. The source was **silently relying on an
undocumented compile-time fusion** to produce the DN packing the cube consumer
expects.

**The fix: express the DN packing in source.** Make the byte-slot accumulation
explicit and emit ONE contiguous NORM_B32 store post-loop:

```cpp
vector_s32 vb32_shared_exp_packed;
vbr(vb32_shared_exp_packed, 0);

for (uint16_t i = 0; i < NUM_CHUNKS; ++i) {
    /* …compute vb32_shared_exp, vb32_scaling as before… */

    // Place chunk-i's low-byte exponent into byte-slot i of each B32 lane,
    // then OR into the running accumulator. Shift sequence: 0, 8, 16, 24.
    vshls((vector_u32 &)vb32_shared_exp, (vector_u32 &)vb32_shared_exp,
          static_cast<int>(i * 8), preg, MODE_ZEROING);
    vor(vb32_shared_exp_packed, vb32_shared_exp_packed, vb32_shared_exp, preg);

    vsts(vb32_scaling, scalingPtr, i * elemPerVL, NORM_B32, preg);
}

// Single DN-ordered exponent store for the whole tile.
vsts(vb32_shared_exp_packed, expPtr, 0, NORM_B32, preg);
```

Resulting per-B32 word at `expPtr`:
```
word[lane] = exp_chunk0[lane]
           | exp_chunk1[lane] << 8
           | exp_chunk2[lane] << 16
           | exp_chunk3[lane] << 24
```
i.e. MX groups stride along rows (DN-consistent) — exactly what the working
binary produced, but now guaranteed by source rather than by a compiler
peephole.

**Outcome (case_float_H128_S0_128_S1_256, sim, FIFO_MODE=2):**

| Build | err count | max diff | Total tick | Status |
|---|---:|---:|---:|---|
| Apr-26 working .so (peephole-fused) | 0 | ~6e-7 | 24007 | OK |
| Today broken .so (peephole missing) | 16223 | 0.7545 | 16084 | FAIL |
| Today + explicit packing (this fix) | 0 | 5.96e-7 | **15955** | **OK** |

The fix is also faster than the old peephole-fused binary: the explicit
`vshls + vor + 1×NORM_B32` is 8 EXU + 1 store, versus the old peephole
sequence's residual scalar setup plus 8× strided VSTS in the working binary.

**Generalisable rule.** Whenever an MX-group-bearing tensor must be written
in a DN layout and the per-iteration "natural" intrinsic is `PK*_BN` (a
narrowing pack), do **not** rely on a multi-store-fusion peephole to convert
that into the DN packing. Build the DN word in a vector register with
`vshls + vor` and emit a single `NORM_BN` store. This holds for E8M0
exponent output (B32 → 4 bytes, this case), and by analogy for any
`PK_B16`/`PK_B32` consumer that needs row-contiguous MX groups.

This pattern is the DN counterpart of the ND-native pattern in
[`flash_atten_mxfp8_pred_exp/TQuant_local.hpp`](../../../pto-isa-worktree/kernels/manual/a5/flash_atten_mxfp8_pred_exp/TQuant_local.hpp)
where `PK4_B32` directly is the correct emission because that kernel's
downstream consumer reads ND-ordered scales.

---

## 10. Bottleneck Analysis and Architectural Suggestions

### PMU-Based Top-2 Bottlenecks (both fused and unfused)

| PMU Counter | Unfused | Fused | Description |
|-------------|:-------:|:-----:|-------------|
| `c_cycle_phy_preg_stall` | **11,576** | **11,302** | OOO stalled — no free physical PREGs |
| `c_cycle_phy_vreg_stall` | 672 | 802 | OOO stalled — no free physical VREGs |
| `c_cycle_phy_reg_stall` (total) | **12,248** | **12,104** | **~37% of kernel ticks wasted on register stalls** |
| `c_shq_st_stall.fu_cflt` | **14,977** | **14,848** | Stores in SHQ blocked by STU busy |
| `c_cycle_shq_st_src_not_ready_all` | 6,412 | 4,099 | Stores waiting for source data |
| `c_stat_stu_blocked` | 16,719 | 16,673 | STU blocked cycles |

**Bottleneck #1: Physical Predicate Register Starvation (PREG)**

The A5 has only **32 physical PREGs** (`phy_preg_num = 32`) for 32 architectural PREGs — this
means **zero rename headroom**. The OOO engine cannot rename any predicate register without
first freeing a physical PREG, causing 11,500+ cycles of pipeline stalls. This is **35% of
total kernel ticks** wasted purely on PREG pressure.

Softmax fusion barely helps (274 fewer stall cycles) because the PREG pressure primarily comes
from TQUANT phases (which use multiple predicates for DINTLV windows, group-max channels, and
vcvt channeling) that remain unfused in both versions.

**Bottleneck #2: Store Port Throughput**

With `max_st_iss_width = 1` (1 store/cycle max) and `stu_time_buf_depth = 6`, the store unit
creates sustained backpressure. The SHQ shows 14,977 cycles of store fu_cflt (stores waiting
for the single STU port) and 6,412 cycles of stores waiting for source data. Together, store
operations consume the majority of SHQ occupancy (`c_shq_st_busy = 23,190` out of 24,666 SIMD
busy cycles in the unfused version).

### Architectural Change Suggestions

**Suggestion 1 (High impact, implementable): Increase `phy_preg_num` from 32 to 48**

Current: `phy_preg_num = 32` with 32 architectural PREGs → 0 rename slots.
Proposed: `phy_preg_num = 48` → 16 rename slots.

This directly addresses the 11K+ cycles of PREG stall. With 16 rename slots, the OOO engine
can keep multiple loop iterations in flight without waiting for PREGs to be freed. PREGs are
small (1 bit per element × 256 elements = 32 bytes each), so 16 extra PREGs = 512 bytes of
additional register file — negligible area cost.

**Estimated impact**: Conservatively, eliminating 50-70% of PREG stalls saves 5,800-8,100
cycles → **17-24% reduction in kernel ticks** for the unfused version, and proportionally
similar for the fused version. This single change would be larger than the entire softmax
fusion benefit (~4K cycles).

**Suggestion 2 (Moderate impact, implementable): Increase `stu_time_buf_depth` from 6 to 12**

The STU timing buffer at depth=6 means only 6 stores can be in the STU pipeline simultaneously.
When stores arrive faster than they can drain (common in compute-heavy fused kernels), the
buffer fills and backpressures the SHQ. Doubling to 12 would absorb burst stores without
stalling the SHQ, reducing the 14K+ cycles of `st_stall.fu_cflt`.

This is less impactful than PREG increase because stores are already only 1/cycle maximum, so
buffering helps absorb bursts but doesn't change sustained throughput. However, it would reduce
the ISU stall/stuck warnings observed in the simulator output.

**Hard feature for maximum gain: 2nd store port (`max_st_iss_width = 2`)**

Adding a second STU port would double store throughput from 1/cycle to 2/cycle, directly halving
the store-bottleneck portion of every VF. For the fused softmax Phase 2 (128 stores at 1/cyc =
128 cycles), this would reduce to 64 cycles — bringing stores below the LNEXP bottleneck (256
cycles) and eliminating stores as a concern entirely. This is a more significant hardware change
(second UB write port, arbitration logic) but would benefit every vector kernel on the chip.

### Unchanged Between Fused and Unfused

| PMU Counter | Unfused | Fused | Notes |
|-------------|:-------:|:-----:|-------|
| `c_stat_ub_gsu_busy` | 16,388 | 16,388 | GSU (TQUANT gather) — identical |
| `c_shq_ga_stall.fu_cflt` | 12,684 | 12,696 | Gather stalls — identical |
| SLIDE instructions | 264 | 264 | Identical (DN softmax uses no SLIDE) |
| LNEXP instructions | 385 | 385 | Same exp count (softmax unchanged in count) |

The TQUANT phases (74% of AIV time) are completely unchanged, confirming that softmax fusion
only affects the ~15% of AIV time spent on softmax operations.

---

## 11. Architectural Exploration

### 11.1 Per-VF Bottleneck Map (Baseline Config: phy_vreg_num=68, phy_preg_num=32)

Each VF has a distinct bottleneck profile. Data from per-VF PMU, OOO rename logs, and EXU dumps.

#### Fused Init Path (tile 0)

| VF | Operation | real_exec (cyc) | Bottleneck | Key Evidence |
|----|-----------|:---------------:|------------|--------------|
| 1 | **Fused Softmax** | **523** | **LNEXP thpt** | 128 vexp/vexpdif at thpt=4, 64/EXQ → 256 cyc minimum. `c_busy_exu_fu_lnexp`=324/325. `c_time_least_throughput`=256. |
| 2 | TTRANS (gather) | 8,371 | **GSU + store port** | `c_shq_st_stall.fu_cflt`=7,340. `c_shq_ga_stall.fu_cflt`=6,348. `c_cycle_rvec_back_st_st_busy`=8,693. Single store port saturated. |
| 3 | TQUANT (MXFP8) | 599 | **PREG starvation + store** | `c_cycle_phy_preg_stall`=5,556 (cumulative). Complex predicate usage for dintlv/vcvt channels. |
| 4 | TMOV ND→NZ | 128 | Store port | Straightforward strided store. |
| 5 | TMOV ND→ZZ | 81 | Store port | Small tile copy. |

#### Unfused Init Path (tile 0)

| VF | Operation | real_exec (cyc) | Bottleneck | Key Evidence |
|----|-----------|:---------------:|------------|--------------|
| 1 | Setup/TMOV | 191 | Pipeline fill | Initial data movement from L0C. |
| 2 | **TCOLMAX** | **1,568** | **Scalar/VLOOP overhead** | `c_cycle_idu_sreg_stall`=918, `c_cycle_idu_ports_stall.asu`=777, `c_cycle_vloop_stall`=408. Zero LNEXP. |
| 3 | **Rest of softmax** | **602** | **LNEXP + PREG** | 128 vexp (`c_instr_exq0_fu_lnexp`=64/EXQ). `c_cycle_phy_preg_stall`=199. |
| 4 | TTRANS | 8,368 | GSU + store (same as fused) | Identical to fused VF2. |
| 5 | TQUANT | 587 | PREG + store (same) | Identical to fused VF3. |

**Key insight**: Unfused TCOLMAX (VF2) burns 1,568 cycles with ZERO LNEXP instructions — it's
entirely scalar-loop overhead from PTO's hardware-loop (VLOOP) code generation. Fusion eliminates
this by replacing VLOOP with explicit 4x-unrolled software loops and POST_UPDATE pointers.

### 11.2 OOO Register Pressure Analysis

Physical register availability during softmax VF execution, extracted from `rvec.OOO.dump`
(`vreg_avail` / `preg avail` after rename):

| Config | VF | min vreg_avail | min preg_avail | Notes |
|--------|-----|:--------------:|:--------------:|-------|
| **Fused baseline** (68V/32P) | Softmax | **1** | 25 | VREG completely exhausted; 4x unroll × (load+store+4 compute regs) = 36 live VREGs |
| Fused PREG=64 | Softmax | **1** | 63 | PREG headroom ample; VREG still exhausted |
| Fused VREG=96 | Softmax | **4** | 31 | VREG headroom restored; +28 rename slots |
| **Unfused baseline** (68V/32P) | TCOLMAX | 1 | 0 | **Both** register types exhausted! |
| Unfused baseline | Rest (VF3) | varies | **0** | PREG=0 during vexp+predicated compute |

The fused softmax VF drives vreg_avail to **1** (only 1 of 68 physical VREGs free), confirming
near-total register exhaustion. The 4x unrolled inner loop simultaneously holds: 4 loaded rows
(v0-v3), 4 sum accumulators (v_sum0-3), 1 scale_max, 1 predicate, plus pipeline in-flight
destinations — consuming ~36 architectural + renamed VREGs at peak.

However, this VREG exhaustion **overlaps with LNEXP execution** (both happen simultaneously in
the OOO pipeline). Increasing phy_vreg_num 68→96 reduced vreg_stall from 223→0 cycles but only
improved the VF by 7 cycles (523→516), because LNEXP throughput remains the binding constraint.

### 11.3 Architectural Experiments

Three configurations were benchmarked against the baseline (phy_vreg=68, phy_preg=32):

#### Experiment 1: phy_preg_num 32 → 64

**Hypothesis**: 11,576 cycles of PREG stall (35% of kernel ticks) should drop to ~0.

| Metric | Baseline | PREG=64 | Delta |
|--------|:--------:|:-------:|:-----:|
| Unfused total ticks | 33,478 | 33,461 | **-17 (-0.05%)** |
| Fused total ticks | 29,556 | 29,533 | **-23 (-0.08%)** |
| c_cycle_phy_preg_stall | 11,576 | **0** | -11,576 |
| c_cycle_shq_stall | 1,133 | **15,003** | +13,870 |
| Fused softmax VF | 523 | 523 | **0** |

**Result**: PREG stalls eliminated completely, but **bottleneck shifted to SHQ (store queue)**.
The faster dispatch rate saturated the single store port, causing 15K cycles of SHQ stalls —
nearly identical to the removed PREG stalls. End-to-end: **no improvement**.

**Why the softmax VF was unaffected**: The softmax VF already had `c_cycle_phy_preg_stall`=0
(per-VF PMU). The 11,576 kernel-wide PREG stalls came entirely from TTRANS and TQUANT VFs,
which use many predicates for gather-transpose and dintlv channeling.

#### Experiment 2: phy_vreg_num 68 → 96

**Hypothesis**: 223 cycles of VREG stall in the softmax VF should be eliminated.

| Metric | Baseline | VREG=96 | Delta |
|--------|:--------:|:-------:|:-----:|
| Unfused total ticks | 33,478 | 33,450 | **-28 (-0.08%)** |
| Fused total ticks | 29,556 | 29,511 | **-45 (-0.15%)** |
| Softmax VF c_cycle_phy_vreg_stall | 223 | **0** | -223 |
| Softmax VF real_execute_time | 523 | **516** | **-7 (-1.3%)** |
| OOO min vreg_avail | 1 | **4** | +3 |

**Result**: VREG stalls eliminated in softmax VF, but only 7 cycles saved. The 223 cycles of
VREG stall were **overlapping with LNEXP pipeline execution** — they weren't on the critical
path. LNEXP throughput (256 cycles for 128 vexp across 2 EXQs) is the true floor.

#### Experiment 3: vexpdif instruction (vmuls+vexpdif instead of vmuls+vsub+vexp)

**Hypothesis**: Eliminating 128 vsub instructions reduces dispatch pressure and dependency
chain length (28→24 cycles per row), which should improve overlap and slightly reduce the VF.

| Metric | Baseline (vexp) | vexpdif | Delta |
|--------|:---------------:|:-------:|:-----:|
| Fused total ticks | 29,556 | **29,444** | **-112 (-0.38%)** |
| **Softmax VF real_exec** | **523** | **466** | **-57 (-10.9%)** |
| c_slot_idu_disp_total | 1,040 | 912 | -128 (vsub eliminated) |
| c_slot_idu_disp_rvecex | 648 | 520 | -128 |
| c_cycle_phy_vreg_stall | 223 | 153 | -70 (less pressure) |
| c_busy_exu0_fu_lnexp | 324 | 271 | -53 |
| c_busy_exu0_fu_addconv | 459 | 394 | -65 |
| c_cycle_rvec_back_st_st_busy | 351 | 294 | -57 |
| c_time_least_throughput | 256 | 256 | 0 (same LNEXP floor) |

**Result**: The most effective optimization. Despite the same LNEXP throughput floor (256 cyc),
vexpdif saves **57 cycles** on the softmax VF by:
1. **128 fewer dispatch slots** → IDU dispatches 912 vs 1040 instructions
2. **Shorter dependency chain** (24 vs 28 cyc/row) → consumer `vadd` starts 4 cycles earlier
3. **Less VREG pressure** (stall 223→153) → fewer rename stalls in the OOO engine
4. **Less ADD sub-unit contention** (addconv busy 459→394) → more dual-issue opportunities

### 11.4 EXU Instruction Issue Pattern (Fused Softmax Baseline)

From `rvec.EXU.dump`, the vexp issue pattern during Phase 2 (cycles 3862-4118):

```
issue=3862  retire=3877  exu_id:1    (gap from prev: —)
issue=3863  retire=3878  exu_id:0    (gap: 1 — back-to-back dual issue)
issue=3866  retire=3881  exu_id:1    (gap: 3)
issue=3867  retire=3882  exu_id:0    (gap: 1)
issue=3871  retire=3886  exu_id:0    (gap: 4 — throughput-limited)
issue=3874  retire=3889  exu_id:1    (gap: 3)
...pattern continues at ~2 cycles average across both EXQs...
```

The vexp instructions issue every ~2 cycles across both EXQs (alternating EXQ0/EXQ1), confirming
**thpt=4 per EXQ**. Each EXQ processes 64 vexp at 4 cycles each = 256 cycles. retire-issue gap
is consistently 15 cycles (= vexp latency). The 4x unrolling successfully hides the 15-cycle
latency by keeping 4 independent vexp chains in flight.

### 11.5 Summary: What Matters for Larger Tiling

For larger tiles (e.g., 256×128 or 512×128), the bottleneck hierarchy shifts:

| Bottleneck | Impact at 128×64 | Impact at 256×128 | Mitigation |
|------------|:-----------------:|:-----------------:|------------|
| **LNEXP throughput** | 256 cyc (dominant in softmax VF) | 1024 cyc (4× worse, dominant) | Can't change via config. Hard feature: 2nd LNEXP unit or halved thpt. |
| **Store port** | 128 cyc (hidden by LNEXP) | 512 cyc (may become visible) | `stu_time_buf_depth` 6→12 helps bursts. Hard: 2nd STU port. |
| **VREG pressure** | 223 cyc stall (hidden) | Higher pressure with more rows | `phy_vreg_num` 68→96 eliminates stalls but doesn't help latency (overlaps with LNEXP). |
| **PREG pressure** | 0 in softmax, 11K in TTRANS/TQUANT | Scales with TQUANT complexity | `phy_preg_num` 32→64 eliminates PREG stalls but exposes SHQ stalls. Only helps if TTRANS/TQUANT is optimized. |
| **Scalar/VLOOP overhead** | 918+777 cyc in unfused TCOLMAX | Proportional to VF count | Fusion eliminates entirely. The strongest argument for fusion at any tile size. |

**Recommended priorities for larger tiling:**
1. **Always fuse softmax with vexpdif** — eliminates scalar overhead and saves 57 cycles per VF
2. **LNEXP throughput is the hard wall** — at 256×128, softmax Phase 2 takes 1024 cycles minimum
3. **Store port becomes critical** — 512 stores at 1/cycle. Consider `stu_time_buf_depth` increase
4. **PREG increase only helps after TTRANS/TQUANT are also fused** — otherwise the saved cycles shift to SHQ stalls
5. **For maximum gain**: fuse TTRANS+TQUANT (eliminates VF boundaries and PREG pressure from those phases), then increase `phy_preg_num` to 64 to eliminate remaining stalls

---

## 12. Theoretical Register Pressure Analysis

This section provides a first-principles analysis of VREG and PREG consumption for every
major loop in the pipeline, verified against OOO dump measurements. The goal is to predict
bottlenecks before running the simulator and to understand what happens when one bottleneck is
removed (i.e., what becomes the next wall).

### 12.1 Hardware Budget

| Resource | Count | Notes |
|----------|:-----:|-------|
| Physical VREGs | 68 | Each is 256B (1 VL of b32). Shared between architectural + rename. |
| Physical PREGs | 32 | Predicate registers. Each instruction with a predicate operand holds 1 PREG. |
| Architectural VREGs | ~16 | Compiler-visible. OOO renames to physical pool. |
| Architectural PREGs | ~8 | Compiler-visible. |
| Rename headroom (VREG) | 68 - arch_live | Available for OOO to overlap long-latency ops. |
| Rename headroom (PREG) | 32 - arch_live | Available for overlapping predicated ops. |

**Key principle**: A register is "in flight" from the cycle it is allocated (as a destination) until
the cycle it is freed (when all consumers have read it AND the next write to the same architectural
register has committed). Long-latency operations (vexp: 15 cyc, vgather2: ~50 cyc) keep registers
allocated much longer than short ones (vadd: 6 cyc).

### 12.2 Fused Softmax — Phase 1: Column Max

```
Architectural registers live at peak (inside inner loop):
  v_max0, v_max1, v_max2, v_max3  — 4 VREGs (accumulators)
  v_row                            — 1 VREG (loaded row, reused)
  preg                             — 1 PREG (PAT_ALL, static)
  src_ptr                          — 1 scalar (not a VREG/PREG)
```

**Per-iteration pattern** (4 rows):
```
  vlds(v_row, ...)    → allocates 1 VREG dst
  vmax(v_max0, ...)   → frees old v_max0 rename, allocates new; frees v_row after read
  vlds(v_row, ...)    → allocates 1 VREG dst (reuses v_row arch reg)
  vmax(v_max1, ...)   → same pattern
  ... ×4
```

**Theoretical peak VREG consumption**: 4 accumulators + 1 load target + pipeline in-flight
(vmax latency = 5 cyc, vlds latency = ~8 cyc). With OOO overlap, about **7-9 VREGs** at peak
across 2 iterations. Very modest — leaves ~59 free for rename.

**Theoretical peak PREG consumption**: 1 (static `preg`). Every vmax reuses the same predicate.

**Measured (OOO dump)**: vreg_avail stays 60+ during Phase 1. Confirmed — no pressure.

**Bottleneck**: Load port (128 loads at 1/cycle = 128 cycles) + 128 vmax at thpt=1. Dual-issue
(load + vmax) brings this to ~128 cycles for 128 rows.

### 12.3 Fused Softmax — Phase 2: exp+sum (vmuls+vsub+vexp variant)

```
Architectural registers live at peak (inside inner loop):
  v0, v1, v2, v3       — 4 VREGs (loaded rows, then overwritten by vmuls→vsub→vexp→vadd→store)
  v_sum0..v_sum3        — 4 VREGs (sum accumulators, live across all iterations)
  v_scale_max           — 1 VREG (scale*max, live across all iterations)
  preg                  — 1 PREG (PAT_ALL, static)
Total architectural:    9 VREGs, 1 PREG
```

**Per-iteration pipeline (4 rows, 24 instructions)**:
```
  4× vlds    → 4 new VREG destinations
  4× vmuls   → 4 new VREG destinations (old vlds results freed after read)
  4× vsub    → 4 new VREG destinations (old vmuls results freed after read)
  4× vexp    → 4 new VREG destinations (old vsub results freed after read; lat=15!)
  4× vadd    → 4 new VREG destinations (old vexp results freed; old sums freed)
  4× vsts    → 0 new VREGs (store reads v0-v3, then frees them)
```

**Critical observation**: `vexp` has latency **15 cycles**. Each vexp allocates a renamed VREG
that stays live for 15 cycles before the result is available for `vadd`. With 4× unrolling,
4 vexp results are in-flight simultaneously. Meanwhile, `vmuls` (lat=7) and `vsub` (lat=6) each
have their own in-flight results.

**Worst-case VREG in-flight count** (at the moment vexp[3] is issued and vlds[0] of next iteration starts):
- 4 vexp results being computed (15 cyc each) — **4 renamed VREGs**
- 4 vadd results from previous group not yet freed — **up to 4**
- 4 sum accumulators — **4**
- 1 v_scale_max — **1**
- 4 new vlds destinations — **4**
- 4 vmuls results — **4**
- 4 vsub results — **4**
- = **~25 VREGs** at absolute peak

But OOO frees registers as soon as all readers have executed, so the actual peak depends on
pipeline overlap. With 24 instructions per iteration and 2-wide dispatch, one iteration takes
~12 dispatch cycles but the pipeline depth means ~2-3 iterations overlap.

**Measured (OOO dump, fused baseline)**: `vreg_avail` drops to **1** (67 of 68 consumed).

This means the actual peak consumption is ~67 VREGs — far exceeding the 25 architectural estimate.
Why? Because vexp's 15-cycle latency, combined with continuous 2-wide dispatch, means the OOO
engine has results from **5+ loop iterations** simultaneously in-flight. Each iteration has 9
VREG destinations (4 loads, 4 compute, 1 store-consumed) × 5 overlapping iterations = ~45
renamed VREGs, plus the 9 long-lived architectural ones = ~54, plus speculative prefetch =
explains the 67 observed.

This is why `c_cycle_phy_vreg_stall` = 223 cycles in the baseline — the OOO engine stalls
waiting for a free physical VREG. However, as measured, these stalls overlap with LNEXP execution,
so they don't add to the critical path.

**PREG**: Only 1 architectural PREG (static `preg = pset_b32(PAT_ALL)`) reused by all instructions.
Renamed: each predicated instruction temporarily holds its own PREG rename until retirement, but
since `preg` doesn't change, the OOO engine can short-circuit: `preg_avail` stays at 25-31
throughout Phase 2. Confirmed — no PREG pressure in fused softmax.

### 12.4 Fused Softmax — Phase 2: vexpdif variant

Same as 12.3 but with **3 instructions per row instead of 4**:
```
  4× vlds    → 4 VREGs
  4× vmuls   → 4 VREGs (overwrites v0-v3)
  4× vexpdif → 4 VREGs (overwrites v0-v3; lat=17, 2 more than vexp)
  4× vadd    → 4 VREGs (overwrites v_sum0-3)
  4× vsts    → 0 VREGs
```

**Per iteration**: 20 instructions (vs 24). **128 fewer total instructions**.

**Peak VREG**: Same depth of pipeline, but one fewer stage means:
- Fewer in-flight results per iteration: ~8 renamed VREGs vs ~9
- Fewer overlapping iterations before vexpdif retires (17 cyc vs 15 but fewer instructions
  between, so similar overlap depth)

**Measured**: `vreg_avail` drops to **0** (compared to 1 for vexp variant).
Wait — this seems worse? The 0 occurs at VF boundary resets. During steady-state Phase 2,
`c_cycle_phy_vreg_stall` = **153** (vs 223 for vexp). So fewer stall cycles despite the
occasional 0-dip. The reduced instruction count means fewer rename allocations per cycle,
reducing average pressure even though the vexpdif latency is 2 cycles longer.

**Key result**: vexpdif reduces `c_slot_idu_disp_total` 1040→912 and `c_cycle_phy_vreg_stall`
223→153 while also reducing the VF execution time 523→466 (-57 cycles, -10.9%).

### 12.5 Unfused TCOLMAX (PTO macro, VF2 in unfused)

The PTO compiler generates TCOLMAX as a VLOOP (hardware loop) over 128 rows:

```
Per-VLOOP iteration:
  1× vlds (load row)              — 1 VREG
  1× vmax (accumulate into max)   — 1 VREG
  Total per iter: 2 VREGs, 1 PREG (from VLOOP predicate)
```

**Architectural**: 1 accumulator + 1 temp = 2 VREGs, 1 PREG.

But the VLOOP mechanism has severe scalar overhead:
- `c_cycle_idu_sreg_stall` = **918 cycles** (scalar register dependency stalls)
- `c_cycle_idu_ports_stall.asu` = **777 cycles** (ASU port contention)
- `c_cycle_vloop_stall` = **408 cycles** (loop control overhead)

These account for 2,103 of the 1,627 kernel ticks (overlapping). The VLOOP controller uses
scalar registers for loop bounds, index, and predicate generation. Since the scalar unit (ASU)
has limited ports and the VLOOP controller contends for them, the machine stalls even though
the vector data path is nearly idle.

**Measured from PMU**:
- `c_slot_idu_disp_rvecsu` = **1,036** (scalar dispatches — over half of all 1,938 dispatches!)
- `c_slot_idu_disp_rvecex` = 384 (vector EXU), `c_slot_idu_disp_rvecld` = 384 (loads)
- `c_instr_exq0_fu_lnexp` = **0** (zero LNEXP!)
- `c_cycle_phy_preg_stall` = **0**, `c_cycle_phy_vreg_stall` = 69

The fused version eliminates this entirely: zero VLOOP overhead, zero ASU contention, zero
scalar stalls. This is the primary source of the 1,568→523 cycle reduction (-1,045 cycles)
for the column-max phase.

### 12.6 TTRANS: TTransB32ColWise (VF2 fused / VF4 unfused)

For our 128×64 DN → 64×128 ND transpose, `TTransB32ColWise` runs:
- Outer loop: 64 columns
- Inner loop: 2 chunks per column (128 rows / 64 elements_per_VL = 2)
- Total: 128 iterations

```
Per inner-loop iteration:
  preg = CreatePredicate<float>(sreg)  — 1 PREG (dynamic, changes each chunk)
  vci(vreg0, ...)                      — 1 VREG (index register)
  vmins(vreg0, ...)                    — 1 VREG (reuses vreg0)
  vmuls(vreg0, ...)                    — 1 VREG (reuses vreg0)
  vadds(vreg0, ...)                    — 1 VREG (reuses vreg0)
  vgather2(vreg1, ..., vreg0, preg)    — 1 VREG (gathered data) + reads vreg0 + preg
  vsts(vreg1, ...)                     — 0 VREGs (reads vreg1)
```

**Architectural**: 2 VREGs (vreg0, vreg1), 1 PREG per iteration.

But `vgather2` has **very high latency** (~50 cycles for random access patterns). This means
each iteration's vreg1 stays allocated for ~50 cycles. With 2-wide dispatch of subsequent
iterations, many gather results are in-flight simultaneously.

**Measured**:
- vreg_avail minimum: **7** during TTRANS (TTRANS uses fewer VREGs than softmax)
- `c_shq_ga_busy` = 6,628 cycles, `c_shq_ga_stall.fu_cflt` = 6,348
- `c_shq_st_stall.fu_cflt` = **7,340** (stores waiting for gather to finish)
- `c_cycle_phy_preg_stall` = 5,556 (cumulative VF3 which includes TTRANS+TQUANT)

The PREG pressure comes from `CreatePredicate<float>(sreg)` in each iteration: this generates
a **new predicate** each time (the `sreg` variable is modified by POST_UPDATE pattern via the
CreatePredicate side effect). With 128 iterations and gather latency of ~50 cycles, about 50
iterations' PREGs are in-flight simultaneously. 50 PREGs needed from a pool of 32 = complete
exhaustion.

**Critical insight**: TTRANS is bottlenecked by the **gather unit** (single-port, high-latency
random access from UB) and the **store unit** (single-port, can't drain gathers fast enough).
Neither VREG nor PREG increase would help — the gather/store pipeline is the binding constraint.

### 12.7 TQUANT Phase 1: AbsReduceMax_f32_opt_largesizes

For 64×128 ND tile = 8,192 elements. `vl_count` = 8192/64 = 128 VLs.
Outer loop: `vl_count/32` = 4 outer iterations.
Inner loop: 8 iterations per outer (handling 4 VLs per inner).

```
Per inner-loop iteration (4 VLs):
  4× CreatePredicate<float>(total_count)    — 4 PREGs (dynamic, different each!)
  1× vlds(vreg_in_1, vreg_in_2, DINTLV_B32) — 2 VREGs (dual load)
  1× vabs(vreg_in_1, ...)                    — 1 VREG (overwrites)
  1× vabs(vreg_in_2, ...)                    — 1 VREG (overwrites)
  1× vlds(vreg_in_3, vreg_in_4, DINTLV_B32) — 2 VREGs (dual load)
  1× vabs(vreg_in_3, ...)                    — 1 VREG
  1× vabs(vreg_in_4, ...)                    — 1 VREG
  1× vmax(vreg_in_1, vreg_in_1, vreg_in_2)  — 1 VREG (overwrites)
  1× vmax(vreg_in_3, vreg_in_3, vreg_in_4)  — 1 VREG
  1× vdintlv(out_1, out_2, in_1, in_3)      — 2 VREGs (new outputs)
  1× vmax(vreg_max, out_1, out_2)            — 1 VREG
  1× vcgmax(vreg_gp_max, vreg_max)           — 1 VREG (SLIDE instr, thpt=4!)
  1× vstus(ureg_max, ..., vreg_gp_max, ...)  — 1 unalign reg
```

**Architectural VREGs per iteration**: `vreg_in_1..4` (4) + `vreg_dintlv_out_1..2` (2) +
`vreg_max` (1) + `vreg_gp_max` (1) = **8 VREGs**.

Plus long-lived: `preg_ALL_B32` (1 PREG).

**PREGs per iteration**: 4 dynamic (`preg_vl0..3`) + 1 static (`preg_ALL_B32`) = **5 PREGs** at
peak. Each dynamic predicate lives until the instruction that last reads it retires. With
vcgmax (SLIDE, thpt=4, lat≥8), the preg_vl0 from 2 iterations ago might still be in-flight
when 4 new ones are allocated.

**Why 32 PREGs is insufficient**: With 8 inner iterations per outer loop and 4 PREGs per inner
iteration, if 3-4 iterations overlap (due to OOO out-of-order execution), that's **16-20 PREGs**
simultaneously in-flight from CreatePredicate alone, plus the static one, plus any from vstus.
The measured `c_cycle_phy_preg_stall` = 5,556 (in the VF that includes TTRANS+TQUANT) confirms
severe PREG exhaustion. From the OOO dump, `preg_avail` drops to **1** during this phase.

**What would happen if we remove PREG stall**: As shown in Experiment 1 (PREG 32→64), the PREG
stalls disappear but `c_shq_st_stall.fu_cflt` jumps from 7,340 to 15,003 — the store port
becomes the next wall. Dispatch runs faster → stores pile up faster → same execution time.

### 12.8 TQUANT Phase 2: ExtractB8ExponentAndScaling (unroll=true)

For 8,192 elements / 32 elements per group = 256 groups. `exp_max_loop_count` = 256/64 = 4 VLs.

```
Per-loop iteration:
  1× CreatePredicate<float>(total_count)                     — 1 PREG
  1× vlds (load max values)                                  — 1 VREG
  1× vand (extract exponent)                                 — 1 VREG
  1× vshrs (shift right)                                     — 1 VREG
  1× vsub (shared_exp = exp - emax)                          — 1 VREG
  1× vsub (scaling = exp_max - shared_exp)                   — 1 VREG
  1× vshls (shift left)                                      — 1 VREG
  1× vcmps_ne + vsel (NaN clamping)                          — 1 PREG + 2 VREGs
  1× vcmps_ge + vsel (subnorm clamping)                      — 1 PREG + 2 VREGs
  1× vsts (shared_exp, PK4_B32)                              — 0 VREGs
  With unroll=true:
    1× vintlv (scaling_0, scaling_1, scaling, scaling)        — 2 VREGs
    2× CreatePredicate<float>(scaling_elem_count)             — 2 PREGs
    2× vsts (scaling_0, scaling_1)                            — 0 VREGs
```

**Architectural VREGs**: `vb32_max` + 7 broadcast constants (preloaded before loop) + `vb32_exponent`,
`vb32_shared_exp`, `vb32_scaling` + `vb32_scaling_0/1` = **~12 VREGs**.

**PREGs per iteration**: 1 (main preg) + 1 (preg_inf from vcmps_ne) + 1 (preg_inf from vcmps_ge) +
2 (scaling predicates) = **5 PREGs at peak**.

With only 4 loop iterations and relatively simple operations (no LNEXP), this phase is short.
`c_cycle_phy_preg_stall` contribution is minimal here — the PREGs from Phase 1 are mostly freed
by the mem_bar boundary.

### 12.9 TQUANT Phase 3: CalcQuantizedFP8Values_Unroll2

For 8,192 elements. `vl_count/2` = 64 iterations.

```
Per-loop iteration:
  1× vlds(vb32_scaling, E2B_B32)                             — 1 VREG (broadcast load)
  1× vlds(vb32_in_even, vb32_in_odd, DINTLV_B32)            — 2 VREGs (dual load)
  1× vmul(out_1, in_even, scaling)                           — 1 VREG
  1× vmul(out_2, in_odd, scaling)                            — 1 VREG
  1× vcvt(vb8_out_P0, vb32_out_1, PART_P0)                  — 1 VREG
  1× vcvt(vb8_out_P1, vb32_out_2, PART_P1)                  — 1 VREG
  1× vor(vb8_out, P0, P1)                                    — 1 VREG
  1× vsts(vb8_out, PK_B32)                                   — 0 VREGs
```

**Architectural VREGs per iteration**: `vb32_scaling` + `vb32_in_even/odd` + `vb32_out_1/2` +
`vb8_out_P0/P1` + `vb8_out` = **8 VREGs**.

**PREGs**: 2 static (`preg_ALL`, `preg_ALL_b8`). No dynamic predicates. **2 PREGs total**.

This is very PREG-light. The bottleneck in this phase is:
- `vcvt` (convert, thpt varies)
- Store port (64 stores at 1/cycle = 64 cycles minimum)
- DINTLV load is 2 VLs, so 128 VLs loaded / 2 per cycle = 64 cycles

### 12.10 Empirical PREG Lifetime Analysis (from OOO Dump)

The OOO dump provides exact PREG allocation (`REMAP DST, reg_type: P`) events, allowing us to
measure the true lifetime of each physical PREG — from allocation to re-allocation of the same
physical register.

**Source**: `logs_fused_v3/core0.veccore0.rvec.OOO.dump`, 953 total PREG allocation events.

All PREG allocations in the TQUANT VF come from a single instruction: `RV_PLT` at PC
`0x13D1AA20`, which is the `CreatePredicate<float>(total_count)` call in
`AbsReduceMax_f32_opt_largesizes`. Every PLT writes to the same **logical PREG #1**, so the
OOO engine must rename each to a different physical PREG.

#### Timeline (AbsReduceMax, first outer iteration)

```
Phase 1: Fast fill (cycles 4222-4323, ~100 cycles)
  32 PLTs allocated at ~1 per 4 cycles. avail: 31 → 8.
  Each PLT has 5 consumers: vabs, vabs, vmax, vmax, vcgmax/vstus.
  Consumer dispatch span: ~1 cycle (all 5 consumers dispatched immediately).

Phase 2: Slowdown (cycles 4330-4371, ~40 cycles)
  8 more PLTs allocated, avail → 1. Slight back-pressure.

Phase 3: PREG-starved (cycles 4388-4670, 282 cycles)
  Only 6 allocations! avail=0 after each → OOO stalls for ~64 cycles
  waiting for the previous PREG's consumers to retire.
    4388 → 4414:  26 cycle wait
    4414 → 4478:  64 cycle wait  ← steady-state retirement delay
    4478 → 4542:  64 cycle wait
    4542 → 4606:  64 cycle wait
    4606 → 4670:  64 cycle wait

Phase 4: Dead zone (cycles 4670-6687, 2017 cycles)
  ZERO PREG allocations. This is TTRANS executing in a different VF.
  PREGs from Phases 1-3 can't be freed until this VF retires.
```

#### Measured PREG Lifetimes

| PREG Group | Physical IDs | Alloc Range | Lifetime (cyc) | Why |
|------------|:----------:|:----------:|:---------:|-----|
| Fast-fill (TTRANS+TQUANT VF) | 6-31 | 4249-4371 | **2,438** | VF boundary: not freed until VF retires at ~6687 |
| Recycled during exhaustion | 0-5 (1st recycle) | 4388-4670 | **166-428** (mean 284) | True pipeline retirement delay |
| Post-VF-boundary | 6-7 (2nd alloc) | 6687-6689 | **2,023** | Next VF boundary again |

**Critical insight**: The 2,438-cycle lifetime of PREGs 6-31 is NOT because their consumers
are slow. Their 5 consumers all dispatch within 1-5 cycles. The problem is that in an OOO
engine, a physical register is freed only when its **successor** (next write to the same
logical register) **commits**. Since all PLTs write to logical PREG #1, this creates a chain:

```
phy_preg=6 freed when → phy_preg=7's consumers retire
phy_preg=7 freed when → phy_preg=8's consumers retire
...
phy_preg=31 freed when → phy_preg=0's (next VF) consumers retire
```

The chain only breaks at a VF boundary. So phy_preg=6, allocated at cycle 4249, waits until
cycle 6687 (when the subsequent VF begins re-allocating PREGs) — a **2,438-cycle hold** for
registers whose actual work completed in **~5 cycles**.

#### The 64-Cycle Recycling Delay

During Phase 3 (PREG-starved), the steady-state wait is **64 cycles** between successive
allocations. This represents the full pipeline depth from the oldest in-flight PREG's last
consumer:

```
PLT dispatched → OOO renames → ISU issues → EXU executes (vabs: 6, vmax: 5, vcgmax: 8 cyc)
→ writeback → ROB retirement → predecessor PREG freed → available for rename
```

The 64-cycle figure matches: `vcgmax` has lat=8 + SLIDE thpt=4 + ROB retirement delay (~20 cyc)
+ freelist update (~5 cyc) ≈ 40-50 cycles, plus additional queuing from store-port contention
(vstus following vcgmax).

#### Implications for PREG Pool Sizing

With 32 PREGs and an allocation rate of 1/4 cycles (2 PLTs per inner iteration, 7 cycles per
iteration), all 32 PREGs are consumed in:
  32 × 4 = **128 cycles** → Phase 1+2 = ~150 cycles (close match).

The retirement rate during exhaustion is 1/64 cycles. So the theoretical steady-state throughput
with 32 PREGs is: **1 iteration per 64 cycles** instead of 1 per 4 cycles — a **16× slowdown**.

With `phy_preg_num=64`: all 32 inner-loop iterations' PREGs (32 iterations × 2 PLTs = 64)
would fit without exhaustion. BUT: as measured (Experiment 1), the store port then becomes the
bottleneck — `c_shq_st_stall.fu_cflt` jumps to 15K cycles.

### 12.11 Theoretical Predictions and Log Verification

| Loop | Theoretical Peak VREGs | Theoretical Peak PREGs | Measured vreg_avail min | Measured preg_avail min | Bottleneck if reg pressure fixed |
|------|:----------------------:|:----------------------:|:-----------------------:|:-----------------------:|--------------------------------|
| **Fused Phase 1 (colmax)** | ~9 | 1 | 60+ | 25+ | Load port (128 cyc) |
| **Fused Phase 2 (vexp)** | ~25 arch, ~67 in-flight | 1 | **1** | 25 | **LNEXP thpt (256 cyc)** |
| **Fused Phase 2 (vexpdif)** | ~21 arch, ~65 in-flight | 1 | **0*** | 25 | **LNEXP thpt (256 cyc)** |
| **Unfused TCOLMAX** | 2 | 1 | 60+ | 32 | **VLOOP scalar overhead (1568 cyc)** |
| **TTRANS (gather)** | 2 arch, ~50 in-flight | ~50 in-flight | 7 | **1** | **Gather unit latency** |
| **TQUANT AbsReduceMax** | 8 | 5 per iter, ~20 in-flight | ~10 | **1** | **Store port + PREG** |
| **TQUANT ExtractExp** | 12 | 5 | ~40 | ~20 | Short phase, not critical |
| **TQUANT CalcQuant** | 8 | 2 | ~30 | 28 | Store port (64 cyc) |

\* vexpdif's 0 occurs at VF boundary resets; steady-state minimum is ~1-2.

### 12.12 Bottleneck Waterfall: What Happens When You Fix Each?

Understanding the bottleneck chain is critical for prioritizing optimization work:

```
Fused Softmax VF (current: 466 cyc with vexpdif):
  1. LNEXP throughput: 256 cyc floor (128 ops / 2 EXQs × thpt=4)
     └─ If fixed (e.g., thpt=2): store port becomes visible at ~128 cyc
        └─ If fixed (2nd STU): ADD throughput at ~128 cyc (256 vadd / 2 EXQs)
           └─ If fixed (3rd EXQ): load port at ~128 cyc
              └─ All 4 resources balanced at ~128 cyc ← theoretical minimum

TTRANS VF (current: 8,371 cyc):
  1. Gather unit throughput: ~50 cyc/gather × 128 gathers / 2 overlap = ~3,200 cyc
     └─ Single-port gather is the hard wall
  2. Store port: 128 stores, but must wait for gather → 6,348 cyc of fu_cflt
     └─ If gathers were faster, stores would be 128 cyc

TQUANT VF (current: ~600 cyc per tile, with AbsReduceMax ~256 of that):
  1. PREG starvation (5,556 cumulative in the VF containing TTRANS+TQUANT):
     └─ If fixed (PREG=64): store port saturates (+15K SHQ stalls)
  2. SLIDE throughput (vcgmax: thpt=4): 32 vcgmax / 2 EXQs × 4 = 64 cyc
  3. Store port: 64 stores minimum
```

### 12.13 Implications for Fusion Strategy

1. **Fusing TTRANS would eliminate the VF boundary** but the gather-store pipeline (8,371 cyc)
   is fundamentally limited by `vgather2` latency. Inlining it saves VF setup/teardown (~30 cyc)
   but not the gather throughput.

2. **Fusing TQUANT would help significantly** if the fused version:
   - Uses static predicates instead of `CreatePredicate` per iteration (eliminates PREG pressure)
   - Unrolls AbsReduceMax to use 2× accumulators (reduces vcgmax SLIDE stalls)
   - Chains directly from softmax output registers (saves 128 loads + 128 stores of intermediate)

3. **For 256×128 tiles**: LNEXP bottleneck scales to 1024 cyc, TTRANS to ~33K cyc, TQUANT
   AbsReduceMax to ~1024 cyc. TTRANS becomes the dominant term. Optimizing TTRANS (e.g.,
   block-transpose using vlds DINTLV + vsts interleaved) would have the highest ROI at larger tiles.

4. **Register pressure at 256×128**: Phase 2 inner loop is identical (4x unroll over 256 rows
   instead of 128 — same peak VREGs). TQUANT AbsReduceMax has 4× more elements but same inner
   loop structure, so same PREG pressure but 4× longer duration.

---

## Related Documents

- [ND Softmax Fusion Case Study](fa-softmax-fusion.md) — Row-reduce version (66% SIMD reduction)
- [A5 Vector Pipeline](../../architecture/a5-vector-pipeline.md) — LNEXP throughput, EXQ allocation
- [Instruction Families](../../case-writing/instruction-families.md) — vexp vs vexpdif throughput
- [VF Fusion Guide](../../case-writing/vf-fusion-guide.md) — Fusion patterns and mandatory rules
