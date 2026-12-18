# TQUANT MXFP8 — FP32 to Microscaling FP8 Quantization

> **Branch**: `tmov_zz` (commit `b02ca46f`).
> TQUANT produces ND-only output; layout conversions (ND→NZ for FP8, ND→ZZ for
> E8M0 exponents) are handled by separate TMOV instructions.
>
> Analysis and benchmark data sourced from `thistogram_a5` branch
> (`TQuant.md`, `skills.md`).

---

## 1. What is MXFP8?

OCP Microscaling FP8 is a **block floating-point** format designed for efficient
inference on matrix engines. Each group of 32 contiguous elements shares a
single 8-bit exponent (E8M0), while the individual values are stored as FP8
e4m3 mantissas.

```
MXFP8 Group (G = 32 elements)
┌──────────────────────────────────────────────────────────────────┐
│  FP8 e4m3 values (32 × 8 bit = 32 bytes)                       │
│  v₀  v₁  v₂  … v₃₁                                            │
├──────────────────────────────────────────────────────────────────┤
│  Shared exponent: E8M0 (1 × 8 bit)                              │
│  s_g  — biased exponent of the group maximum                    │
└──────────────────────────────────────────────────────────────────┘

FP8 e4m3 format (per element):
  [sign:1][exponent:4][mantissa:3]   range: ±448,  precision: 3 mantissa bits

E8M0 format (per group):
  [exponent:8]                        encodes 2^(e − 127)  (no sign, no mantissa)
```

### Why MXFP8?

- **4× compression** vs FP32 (32 → 8 bits per element)
- **Matrix engine native**: Ascend Cube Unit consumes FP8+E8M0 directly
- **Minimal accuracy loss**: Shared exponent preserves dynamic range within each
  32-element group, while e4m3 captures local variation

---

## 2. Mathematical Formulation

### 2.1 Per-Group Quantization (group size $G = 32$)

Given a tile of FP32 values $x \in \mathbb{R}^{M \times N}$ and groups of 32
consecutive elements along the last dimension:

**Step 1 — Group absolute maximum:**

$$
m_g = \max_{i \in \text{group}_g} |x_i|
$$

**Step 2 — Extract biased exponent and shared exponent:**

$$
e_{\text{biased}} = \left\lfloor \log_2(m_g) \right\rfloor + 127
\qquad\text{(IEEE 754 biased exponent of } m_g\text{)}
$$

$$
s_g = e_{\text{biased}} - e_{\max}, \quad e_{\max} = 8 \text{ (max exponent of e4m3)}
$$

The E8M0 shared exponent stored is $s_g$ (uint8).

**Step 3 — Compute scaling factor:**

$$
\alpha_g = 2^{-(s_g)}\; = 2^{254 - s_g - 127}
$$

In practice, the scaling is constructed by placing $(254 - s_g)$ into the
IEEE 754 exponent field:

```
scaling_bits = (254 − s_g) << 23     (as uint32, reinterpreted as float)
```

**Step 4 — Quantize each element:**

$$
q_i = \text{cast}_{e4m3}\!\bigl(\text{clip}(x_i \cdot \alpha_g,\; -448,\; 448)\bigr)
$$

The clip to $\pm 448$ (the e4m3 MAX_NORM) is enforced by the hardware via
`SPR.CTRL[50] = 1`, and the cast uses stochastic rounding (`ROUND_R`,
`RS_ENABLE`).

### 2.2 Special Cases

| Condition | E8M0 | Scaling | Effect |
|-----------|:-----:|:-------:|--------|
| $m_g = \text{NaN/Inf}$ ($e_{\text{biased}} = 255$) | `0xFF` | `0x7FFF` | Group marked invalid |
| $m_g$ subnormal ($\alpha_g < 2^{-127}$) | `0xFF` | `0x7F800000` | Clamped to min representable |
| Normal | $s_g$ | $2^{254 - s_g}$ | Standard path |

### 2.3 Integer Formulation (as implemented)

The implementation avoids floating-point log/floor by operating directly on
IEEE 754 bit patterns:

```
max_bits      = reinterpret_as_uint32(abs_max)
exponent_b32  = (max_bits & 0x7F800000) >> 23       // biased exponent
e8m0          = exponent_b32 − 8                     // shared exponent
scale_exp     = 254 − e8m0                           // inverse exponent
scaling       = reinterpret_as_float(scale_exp << 23)
```

This is **exact** — no rounding error in the exponent/scaling computation.

---

## 3. TQUANT Instruction Interface

### 3.1 MXFP8 Overload (5-argument)

```cpp
// TQuant.hpp — ND mode only
template <QuantType quant_type, typename TileDataOut, typename TileDataSrc,
          typename TileDataExp, typename TileDataMax>
void TQUANT_IMPL(TileDataOut &dst,       // FP8 e4m3 output (ND layout)
                 TileDataSrc &src,       // FP32 / BF16 / FP16 input
                 TileDataExp *exp,       // E8M0 exponents output (ND layout)
                 TileDataMax *max,       // scratch: per-group max values
                 TileDataSrc *scaling);  // scratch: per-group scaling factors
```

- **Supported input dtypes**: `float32_t`, `bfloat16_t`, `half` (FP16).
  Dispatch is compile-time on `TileDataSrc::DType`: FP32 → `TQuant_MXFP8_F32`,
  BF16/FP16 → `TQuant_MXFP8_B16`. The scaling scratch tile must match the
  source dtype. See Section 4b for the B16 pipeline.
- **Output layout**: Both `dst` (FP8) and `exp` (E8M0) are written in **ND**
  (row-major) layout
- **Layout conversions** are separate instructions:
  - `TMOV(fp8NZ, fp8)` — 2-arg: ND → NZ for FP8 mantissas
  - `TMOV(e8Zz, e8, tmp)` — 3-arg: ND → ZZ for E8M0 exponents

### 3.2 Other Overloads (INT8)

TQUANT also supports `INT8_SYM` (3-arg: `dst, src, scale`) and `INT8_ASYM`
(4-arg: `dst, src, scale, &offset`). Both use a 5-stage cast chain
`FP32→S32→FP32→FP16→INT8` to avoid double-rounding. Not covered further here.

---

## 4. MXFP8 Internal Pipeline

```
┌────────────────────────────────────────────────────────────────────────────┐
│                    MXFP8 Quantization Pipeline                            │
│                                                                           │
│  ┌───────────┐    ┌────────────┐    ┌───────────┐    ┌───────┐   ┌──────┐│
│  │1. Reduce  │───▶│2. Extract  │───▶│3. Quantize│───▶│4. TMOV│──▶│5.TMOV││
│  │   Max     │    │   Exp &    │    │   FP8     │    │  NZ   │   │  ZZ  ││
│  │ (per-32)  │    │   Scale    │    │  (e4m3)   │    │(2-arg)│   │(3-arg)│
│  └───────────┘    └────────────┘    └───────────┘    └───────┘   └──────┘│
│   |x|→max_g       max→e8m0,α        x·α→fp8        FP8 ND→NZ  E8 ND→ZZ │
│                                                                           │
│  Phase 1–3: TQUANT (TQuant.hpp)     Phase 4–5: TMOV (TMov.hpp)           │
└────────────────────────────────────────────────────────────────────────────┘
```

### Phase 1: AbsReduceMax — Group Maximum Extraction

Computes $m_g = \max_{i \in g}|x_i|$ for each group of 32 FP32 elements.

Three algorithm variants selected by tile size:

| Variant | Condition | Strategy |
|---------|-----------|----------|
| `AbsReduceMax_Naive` | $RC \leq 1024$ | Per-VL `vabs` → `vcmax` with upper/lower 32-element predicates |
| `AbsReduceMax_f32_opt` | $RC > 1024$, $RC \bmod 2048 \neq 0$ | 4-VL unrolled: `DINTLV_B32` load → `vdintlv` → pairwise `vmax` → `vcgmax` |
| `AbsReduceMax_f32_opt_largesizes` | $RC \bmod 2048 = 0$ | 32-VL blocked: 8-iteration inner loop with `vstus`/`vstas` for packed output |

**Key intrinsics:**

- `vcmax(dst, src, pred)` — cross-lane max within predicated 32-element halves
- `vcgmax(dst, src, pred)` — cross-lane grouped max (reduces 64→8 elements)
- `vdintlv(out1, out2, in1, in2)` — deinterleave paired VLs for 4-wide reduction

### Phase 2: ExtractB8ExponentAndScaling — Exponent and Scaling Derivation

Converts each group maximum to an E8M0 shared exponent and a FP32 scaling factor
using pure integer bit manipulation on the IEEE 754 representation:

```
For each max value m_g:
  1. exponent_b32 = (m_g_bits & 0x7F800000) >> 23    // extract biased exponent
  2. shared_exp   = exponent_b32 − 8                  // subtract e4m3 emax
  3. scaling      = (254 − shared_exp) << 23           // inverse as float bits
  4. Handle NaN:  if exponent == 0xFF → e8m0 = 0xFF, scaling = 0x7FFF
  5. Handle subnormal: if scaling < 2^{-127} → clamp
```

**Template parameter `<unroll>`**: When the tile has > 1024 elements and is
256-aligned, the scaling output is interleaved via `vintlv` + dual `vsts` to
match the unrolled Phase 3 consumption pattern.

### Phase 3: CalcQuantizedFP8Values — FP8 Quantization

Multiplies each FP32 element by its group scaling factor and converts to e4m3:

```
For each element x_i in group g:
  1. scaled = x_i × α_g                    // vmul
  2. clipped = clip(scaled, −448, 448)      // hardware SPR.CTRL[50]
  3. q_i = cast_e4m3(clipped)              // vcvt with ROUND_R, RS_ENABLE
```

Two variants:

| Variant | Condition | Strategy |
|---------|-----------|----------|
| `CalcQuantizedFP8Values` | Small tiles ($RC \leq 1024$) | Per-VL: `BRC_B32` broadcast scaling → `vmul` → `vcvt PART_P0` → `PK4_B32` store |
| `CalcQuantizedFP8Values_Unroll2` | Large tiles ($RC > 1024$, 256-aligned) | 2-VL unrolled: `E2B_B32` scaling → `DINTLV_B32` loads → dual `vmul` → `vcvt PART_P0/P1` → `vor` merge → `PK_B32` store |

**In-place FP8 output**: The FP8 destination (`dstPtr`) points to address `0x0`,
overlapping the FP32 source. This is safe because:

- FP8 write at offset `i` writes 1 byte at address `i`
- FP32 read at the same logical element reads 4 bytes at address `4i`
- Write frontier: byte `i` | Read frontier: byte `4i`
- Gap: $4i - i = 3i$ bytes — **always positive and growing**

$$
\text{gap}(i) = 3i \geq 0 \quad \forall\, i \geq 0
$$

---


---

## 4b. B16 (BF16 / FP16) Input Path

FP32 is not the only source dtype — TQUANT also quantizes **BF16** and **FP16**
tiles to MXFP8. The three-phase pipeline is preserved, but each phase has a B16
specialization that handles packed 16-bit lanes, 256-byte DINTLV windows, and
the absence of a direct b16→e4m3 hardware path.

`TQUANT_IMPL` dispatches on `TileDataSrc::DType`:

```cpp
if constexpr (std::is_same<T, float32_t>::value)
    TQuant_MXFP8_F32<...>(srcPtr, ..., validRows, validCols);
else   // T = bfloat16_t or half
    TQuant_MXFP8_B16<T>(srcPtr, ..., totalElems);
```

### 4b.0 Zero-Padding the Source (both BF16 and FP16)

Because MXFP8 groups are **G = 32**, any source tile whose `validCols` is not
a multiple of 32 is first **zero-padded** up to `StaticCols`. This makes the
AbsReduceMax kernel group-aligned and avoids leaking random UB bytes into the
group-max computation.

```cpp
if constexpr (!std::is_same<T, float>::value) {          // applies to BF16 AND FP16
    if (validCols < StaticCols) {
        if constexpr (elemPerVL % StaticCols == 0)
            ZeroPadColumns_VLAligned<T, StaticCols>(srcPtr, validRows, validCols);
        else
            ZeroPadColumns_Unaligned<T, StaticCols>(srcPtr, validRows, validCols);
    }
}
```

- **VL-aligned path**: Write-only predicated store.
  Computes inverse predicate `preg_pad = pxor(pg_all, preg_valid)` and stores
  zeros at padding positions via `vsts(vreg_zero, srcPtr, vi * elemPerVL, NORM_B16, preg_pad)`.
  Every UB store is 256-byte-aligned. Selected when `StaticCols` divides `elemPerVL`.
  (Previously used an RMW pattern `vlds → vsel → vsts`; changed to write-only
  to avoid reading MTE2-written data. Both approaches produce identical results.)
- **Unaligned path**: per-row `vstus/vstas` streaming into the tail region.
  Selected when `StaticCols` does not divide `elemPerVL`.

**Why no padding for FP32?** FP32 groups are also 32 elements (128 B), but the
FP32 pipeline uses `AbsReduceMax_Naive` for small tiles which already handles
arbitrary element counts via predicated `vlds/vcmax/vsts` — no pre-pass needed.
The B16 reducer is structured around fixed 256-element `DINTLV_B16` windows
(Section 4b.1), which is why padding is mandatory there.

### 4b.1 Phase 1 — AbsReduceMax_b16 (ND vs largesizes dispatch)

```cpp
if (totalElems % 2048 == 0)
    AbsReduceMax_b16_ND_largesizes(srcPtr_b16, maxPtr_b16, vlCount, totalElems);
else
    AbsReduceMax_b16_ND(srcPtr_b16, maxPtr_b16, vlCount, totalElems);
```

Both variants share a common primitive, `AbsReduceMax_b16_DintlvWindow`, which
processes one 256-element (2 VLs) DINTLV window:

```
DINTLV_B16 load  →  vabs(even)  vabs(odd)  →  vmax  →  vcgmax
                                                         ↓
                                           8 × B16 group-maxes (16 B)
```

Note: both BF16 and FP16 reduce through the **same code path** by casting the
UB pointer to `bfloat16_t *`. Abs/max on positive 16-bit values preserves the
numerical order of raw u16 bit patterns for either format, and the exponent
extraction in Phase 2 uses format-specific masks anyway — so the reduction is
format-agnostic.

#### 4b.1.1 `_largesizes` — when `totalElems % 2048 == 0`

Outer loop over 32-VL blocks, inner loop fuses one DINTLV + one vcgmax + one
`vstus` (8 group-maxes = 16 B). After 8 inner iters the accumulated buffered
bytes form a full 256-B block, flushed by a single `vstas` at
`maxPtr + grps_per_outer_loop * i`. No alignment issues because everything
is a multiple of 32 B.

#### 4b.1.2 `_ND` — generic (`totalElems % 2048 != 0`)

This is where the subtlety lives. Each DINTLV iter emits **16 B** of group-maxes
(half of a 32-B block), and `loop_num = ⌈vl_count / 2⌉` is the number of DINTLV
windows. The function branches on `loop_num`:

**Branch A — `loop_num == 1`** *(e.g. 1×16, 1×32, 2×16, 3×32, 4×16, 8×16, 1×192,
1×198)*

The whole reduction emits only 16 B. Using `vstus`+`vstas` would leave 16 B
pending in the alignment register at `vstas` time, which the simulator
rejects with:

```
vstai.error: addr_tail < Ust.valid_data_size, addr_tail: 0x0, valid_data_size: 0x10
```

Instead we call one predicated `vsts` at `maxPtr` (always 32-B aligned):

```cpp
uint32_t out_count = CeilDivision(remaining, 32u);
MaskReg preg_out = CreatePredicate<T>(out_count);
AbsReduceMax_b16_DintlvWindow(srcPtr, 0u, remaining, vb16_max);
vsts(vb16_max, maxPtr, 0, distValue, preg_out);
```

**Branch B — `loop_num >= 2`** *(e.g. 14×16, 7×48, 5×96, 16×16, 18×138, 3×256,
5×256)*

Stream each window via `vstus`, then a single `vstas` flushes any remainder
held in the alignment register:

```cpp
for (uint16_t i = 0; i < loop_num; ++i) {
    ...
    AbsReduceMax_b16_DintlvWindow(srcPtr, offset, remaining, vb16_max);
    vstus(ureg_max, blks_per_vl, vb16_max, maxPtr + i * grps_per_dintlv);
}
vstas(ureg_max, maxPtr + loop_num * grps_per_dintlv, 0);
```

##### The `vstas` continuation address

This is the rule we kept tripping on. Per the A5 intrinsic spec
(`npu_skills/pto-isa/a5_intrinsic/a5_intrinsic_ir.md`):

```
vstus(src, st_align, base)      → writes the 32-B-aligned prefix to base,
                                  buffers the remainder in st_align.
vstas(st_align, base + len)     → flushes the remainder at base + len,
                                  i.e. the continuation point immediately
                                  after everything vstus already wrote.
```

Total bytes streamed by the `vstus` loop = `loop_num * 16 B`. The continuation
element offset is therefore `loop_num * grps_per_dintlv` (each group-max is 2 B
for BF16/FP16, and `grps_per_dintlv = 8`).

| `loop_num` | streamed | pending at vstas | vstas addr offset |
|:-:|:-:|:-:|:-:|
| 1        | 16 B  | 16 B (invalid — branch A) | n/a |
| 2, 4, 6… | 32 B, 64 B, 96 B… | 0 B (no-op) | still must be correct |
| 3, 5, 7… | 48 B, 80 B, 112 B… | 16 B (real flush) | **`maxPtr + loop_num * 8`** |

For even `loop_num`, `vstas` is a no-op regardless of the addr — but for odd
`loop_num >= 3` an incorrect address trips the same `addr_tail < valid_data_size`
assertion. Using `maxPtr + loop_num * grps_per_dintlv` covers both cases.

### 4b.2 Phase 2 — ExtractB8ExponentAndScaling (B16)

Integer bit manipulation on the 16-bit representation. Format-specific
constants are selected with `constexpr bool is_bf16 = ...`:

| Constant        | BF16      | FP16     | Role                              |
|-----------------|-----------|----------|-----------------------------------|
| `shr`           | 7         | 10       | mantissa width                    |
| `exp_mask_val`  | 0x7F80    | 0x7C00   | biased-exponent mask              |
| `nan_check`     | 0xFF      | 0x1F     | all-ones exponent (NaN/Inf)       |
| `exp_max_val`   | 0xFE      | 0x1E     | max non-Inf biased exponent       |
| `subnorm_val`   | 0x7F80    | 0x7C00   | +Inf sentinel for subnorm clamp   |
| `clamp_val`     | -127      | -15      | negative bias threshold           |

Outputs:
- `expPtr`  — packed E8M0 (written with `PK_B16`, 1 byte per group)
- `scalingPtr` — 16-bit scaling field (later broadcast 8-ways by `E2B_B16`)

### 4b.3 Phase 3 — CalcQuantizedFP8Values (B16)

There is **no direct** b16→e4m3 cast; we upcast to fp32 then downcast to fp8.
Each iter processes one 256-element DINTLV_B16 window
(`CalcQuantizedFP8Values_B16_Window`):

```
DINTLV_B16 load (even/odd)  ─┐
                             ├─▶ vmul by broadcast scaling (E2B_B16)
                             │
                             ▼
            b16 → fp32 via vcvt PART_EVEN / PART_ODD
            (splits each 128-lane b16 reg into 2×64 fp32 lanes,
             mod-4 indexing: 0, 2, 1, 3)
                             │
                             ▼
            fp32 → fp8 via vcvt PART_P0..P3
            (writes fp8 byte into byte 0..3 of each 32-bit slot)
                             │
                             ▼
            vor three times → sequential fp8 byte stream
                             │
                             ▼
            vsts NORM_B8
```

The critical detail is the mod-4 lane mapping:

| b16 source half | `vcvt` b16→fp32 | `vcvt` fp32→fp8 | fp8 byte index |
|:-:|:-:|:-:|:-:|
| even reg, EVEN half | `vb32_cvt_1` | `PART_P0` | mod 0 |
| odd  reg, EVEN half | `vb32_cvt_3` | `PART_P1` | mod 1 |
| even reg, ODD  half | `vb32_cvt_2` | `PART_P2` | mod 2 |
| odd  reg, ODD  half | `vb32_cvt_4` | `PART_P3` | mod 3 |

Pairing `PART_Px` with the correct b32 register is what gives the sequentially-
laid-out FP8 output. Per-window predicates (`preg_b16_1`, `preg_b16_2`,
`preg_b8`) clamp to the exact remaining element count, so the final partial
window is handled without a separate tail path.

### 4b.4 Verified Test Matrix

All cases below pass correctness on the A5 simulator:

| Case         | padded | loop_num | path                 | comment |
|--------------|:-:|:-:|----------------------|---------|
| 1×16         | 1×32   | 1  | `_ND` branch A       | min tile |
| 1×32         | 1×32   | 1  | `_ND` branch A       | |
| 2×16         | 2×32   | 1  | `_ND` branch A       | |
| 3×32         | 3×32   | 1  | `_ND` branch A       | |
| 4×16         | 4×32   | 1  | `_ND` branch A       | |
| 8×16         | 8×32   | 1  | `_ND` branch A       | |
| 1×192        | 1×192  | 1  | `_ND` branch A       | no pad |
| 1×198        | 1×224  | 1  | `_ND` branch A       | |
| 14×16        | 14×32  | 2  | `_ND` branch B       | even, no-op vstas |
| 7×48         | 7×64   | 2  | `_ND` branch B       | |
| 5×96         | 5×96   | 2  | `_ND` branch B       | |
| 16×16        | 16×32  | 2  | `_ND` branch B       | |
| 3×256        | 3×256  | 3  | `_ND` branch B       | **odd**, real vstas flush |
| 5×256        | 5×256  | 5  | `_ND` branch B       | **odd**, real vstas flush |
| 18×138       | 18×160 | 12 | `_ND` branch B       | |
| 18×136       | 18×136 | 10 | `_ND` branch B       | |
| 32×128       | 32×128 | —  | `_largesizes`        | `%2048==0` |
| 64×128       | 64×128 | —  | `_largesizes`        | |
| 128×128      | 128×128| —  | `_largesizes`        | |

### 4b.5 Common Pitfalls (learnt the hard way)

1. **Do not use `vstus+vstas` when total streamed bytes < 32 B.** Branch A
   exists for exactly that reason. `vstus` buffers a sub-block-sized remainder
   that `vstas` then refuses to flush.
2. **`CreatePredicate` requires an lvalue `uint32_t&`.** Assign expressions
   like `(remaining + 1) / 2` to a local first.
3. **`CalcQuantizedFP8Values<T>` must iterate `⌈vl_count / 2⌉`** — not
   `vl_count / 2`. The latter drops the final partial window for odd
   `vl_count` (symptom: all-zero FP8 output, no VCVT instructions emitted).
4. **`AbsReduceMax_b16_DintlvWindow` needs both `preg_vl0` AND `preg_vl1`.**
   DINTLV splits 256 elements into two 128-lane registers; the valid count
   for each register is `(remaining + 1) / 2` (even lanes) and `remaining / 2`
   (odd lanes), not a sequential subtraction.
5. **FP16 gets the same padding as BF16** (both go through the
   `!is_same<T, float>::value` branch). If you change one, change the other.

## 5. Layout Conversions: ND → NZ and ND → ZZ

After TQUANT produces ND output, two separate TMOV instructions convert the
data into the layouts expected by the Cube Unit.

### 5.1 FP8 ND → NZ (2-argument TMOV)

```cpp
TMOV(fp8TileNZ, fp8Tile);
```

NZ layout organizes data into 16-row fractal blocks. For a tile of shape
$M \times N$:

```
ND (row-major):                NZ (fractal, ColMajor + RowMajor inner):
┌──────────────────┐           ┌─────┬─────┬─────┬────┐
│ row 0:  0..N-1   │           │ B0  │ B1  │ B2  │ …  │  ← cols/32 blocks
│ row 1:  N..2N-1  │           │16×32│16×32│16×32│    │     per 16-row group
│ …                │    →      ├─────┼─────┼─────┼────┤
│ row 15: …        │           │ B0  │ B1  │ …   │    │  ← next 16-row group
│ row 16: …        │           └─────┴─────┴─────┴────┘
└──────────────────┘
```

The permutation in NumPy terms:
```python
data_reshaped = data.reshape(M, ceil(N/32), 32)
data_nz = np.transpose(data_reshaped, [1, 0, 2])
```

This is handled by the hardware TMOV tile engine — no software gather required.

### 5.2 E8M0 ND → ZZ (3-argument TMOV)

```cpp
TMOV(e8ZzTile, e8Tile, tmpTile);  // 3-arg: dst, src, scratch
```

ZZ ("ZigZag") layout interleaves **pairs** of exponent column-groups within
each 16-row block. This is the layout required by the Cube Unit for MXFP8
shared exponents.

#### 5.2.1 ZZ Layout Definition

For an E8M0 tensor of shape $M \times (N/32)$ (one exponent per 32-element
group), define:

- $P = (N/32) / 2$ — number of column-group **pairs**
- $R_b = M / 16$ — number of 16-row blocks

The ND→ZZ permutation reshapes `[M, N/32]` → `[R_b, 16, P, 2]` → transpose
to `[R_b, P, 16, 2]`:

```python
e8_zz = np.transpose(e8.reshape(R_b, 16, P, 2), [0, 2, 1, 3])
```

The inner `[16, 2]` box contains 16 rows × 2 adjacent exponents, consumed
contiguously by the Cube Unit.

#### 5.2.2 Gather Index Formula

For linear output position $j$ in ZZ order:

$$
\text{chunk} = \lfloor j / 16 \rfloor, \quad q = j \bmod 16
$$

$$
r_b = \lfloor \text{chunk} / P \rfloor, \quad p = \text{chunk} \bmod P
$$

$$
\text{src\_idx}(j) = 16 \cdot r_b \cdot P + q \cdot P + p
$$

Because E8M0 values are uint8 (1 byte each), but the gather operates on B16
(2-byte) units, adjacent pairs `(p, p+1)` are gathered as a single uint16.
The B16 gather index is:

$$
\text{gather\_idx}_{b16}[k] = \lfloor \text{src\_idx}(2k) / 2 \rfloor
= 16 \cdot r_b \cdot P + q \cdot P + p
$$

where each B16 position encodes a pair of adjacent exponents.

---

## 6. ND → ZZ Algorithm: V4a (BLK + E2B)

The ZZ reorder is implemented in `GenerateB8IndicesZZToUB` (TMov.hpp) using
a **two-component index construction** that achieves 100% vector-length
utilization with minimal gather count.

### 6.1 Core Insight

The gather index for position $j$ decomposes into:

$$
\text{idx}[j] = \underbrace{q \cdot P}_{\text{base}[q]} + \underbrace{16 \cdot r_b \cdot P + p}_{\text{offset}[r_b, p]}
$$

- **Base**: depends only on intra-block row $q \in [0,16)$ — same for every
  row-block and column-group → **one block, replicated**
- **Offset**: depends on row-block $r_b$ and pair $p$ — unique per chunk,
  but **uniform within a block** → **one value per block, broadcast**

### 6.2 Addressing Mode Mapping

| Component | Values | VEC Load Mode | Effect |
|-----------|--------|:-------------:|--------|
| Base (`q·P`) | 16 values: `{0, P, 2P, …, 15P}` | `vlds BLK` | Replicates 1 block (32 B) to all 8 blocks in VL |
| Offset (`16·r_b·P + p`) | $R_b \times P$ values | `vlds E2B_B16` | Broadcasts each of 8 values to fill its 16-element block |

Combined via `vadd`, each VL produces 128 complete B16 gather indices
covering 8 ZZ chunks simultaneously.

### 6.3 Algorithm (Pseudocode)

```
Setup (one-time):
  1. vci + vmuls → base[q] = {0, P, 2P, …, 15P}     (16 B16 → 1 block)
  2. vsts base to tmpBuf
  3. For each row-block rb:
       vci(offset, rb*16*P, INC_ORDER); vstus(ureg, P, offset, offPtr, POST_UPDATE)
  4. vstas flush + mem_bar(VST_VLD)

Hot loop (4 ops/iter):
  for i in 0..fullIters:
    vlds(vbase, basePtr, 0, BLK)                        // replicate base
    vlds(voff, offPtr, 8, E2B_B16, POST_UPDATE)         // 8 offsets → blocks
    vadd(vidx, voff, vbase, preg)                       // 128-elem index
    vgather2(vgathered, srcPtr, vidx, preg)             // gather 8 chunks
    vsts(vgathered, dstPtr, 128, NORM_B16, preg, POST_UPDATE)

  // Tail: CreatePredicate for remaining lanes
```

### 6.4 Operation Count (Example: 64×640)

$P = 10$, $R_b = 4$, $N_{\text{blk}} = 40$, fullIters = 5, tail = 0 →
**5 gathers** (vs 40 in V2 naive, **8× reduction**).

### 6.5 Why V4a is Optimal

The GSU (Gather/Scatter Unit) on A5 has a **4-entry timing buffer** and
processes full-VL gathers at ~10 cycles each. For 64×640:

$$
5 \text{ gathers} \times 10 \text{ cyc/gather} = 50 \text{ cycles minimum}
$$

Measured: 52 cycles gather span. This is at the **hardware limit** — no
software optimization can reduce the gather count below
$\lceil N_{\text{blk}} / 8 \rceil$.

---

## 7. UB Memory Layout

### 7.1 Buffer Allocation Strategy

The 256 KB Unified Buffer (UB) is statically partitioned. Key principle:
**reuse dead buffers** across phases to maximize tile sizes.

```
Address   Buffer        Size Formula                  Lifetime
─────────────────────────────────────────────────────────────────
0x0       src (FP32)    M × N_pad × 4 B              Phase 1–3 (R)
          fp8 (in-place) M × N_pad × 1 B             Phase 3 (W), 4 (R)
src_end   max (FP32)    M×N_pad/32 × 4 B             Phase 1 (W), 2 (R☠)
          e8Zz (reuse)  (same addr as max)            Phase 5 (W)
max_end   scaling (FP32) M×N_pad/32 × 4 B [×2 unroll] Phase 2 (W), 3 (R☠)
          tmp (reuse)   (same addr as scaling)        Phase 5 (rw)
scl_end   e8 (uint8)    M×N_pad/32 × 1 B             Phase 2 (W), 5 (R)
e8_end    fp8NZ         virtualRow × N_pad × 1 B     Phase 4 (W)
```

### 7.2 Buffer Lifetime and Reuse Safety

```
Phase           │ src │ max │ scal│ e8  │ fp8 │ e8Zz│ tmp │ fp8N│
────────────────┼─────┼─────┼─────┼─────┼─────┼─────┼─────┼─────┤
1 ReduceMax     │  R  │  W  │     │     │     │     │     │     │
2 ExtractB8Exp  │     │ R☠  │  W  │  W  │     │     │     │     │
3 CalcFP8       │ R☠  │     │ R☠  │     │  W  │     │     │     │
4 TMOV NZ       │     │     │     │     │ R☠  │     │     │  W  │
5 TMOV ZZ       │     │     │     │  R  │     │  W  │ rw  │     │

R=read  W=write  ☠=dead after this phase
e8Zz reuses max address    (max is dead after phase 2)
tmp reuses scaling address (scaling is dead after phase 3)
fp8 overwrites src in-place (4:1 size ratio ensures safety)
```

### 7.3 Capacity Budget

The total footprint (with $K = 2$ unroll factor for scaling):

$$
F = R \cdot C_{\text{pad}} \cdot 4 + \frac{R \cdot C_{\text{pad}}}{32}\cdot(4 + 8 + 1) + \lceil\frac{R}{16}+1\rceil \cdot C_{\text{pad}}
$$

Simplified upper bound:

$$
F \approx R \cdot C \cdot \frac{141}{32}, \quad F \leq 262{,}144 \implies \boxed{R \cdot C \leq 59{,}461}
$$

### 7.4 Maximum Tile Sizes (ZZ-aligned, $C \bmod 64 = 0$)

| Rows | Max Cols | Total Elements | UB Usage |
|:----:|:--------:|:--------------:|:--------:|
| 32   | 1856     | 59,392         | ~98%     |
| 64   | **896**  | 57,344         | ~95%     |
| 96   | 576      | 55,296         | ~91%     |
| 128  | 384      | 49,152         | ~81%     |
| 256  | 192      | 49,152         | ~81%     |

The ZZ constraint $C \bmod 64 = 0$ ensures an even number of exponent
column-groups (required for the B16 gather pair addressing).

### 7.5 Concrete Layout: 64 × 896

```
UB (256 KB = 0x40000)
0x00000 ┌──────────────────────────────────┐
        │ src (fp32): 229,376 B            │  ← fp8 in-place (57,344 B)
0x38000 ├──────────────────────────────────┤
        │ max (fp32): 7,168 B              │  ← e8Zz reuses after phase 2
0x39C00 ├──────────────────────────────────┤
        │ scaling (fp32): 14,336 B         │  ← tmp reuses after phase 3
0x3D400 ├──────────────────────────────────┤
        │ e8 (uint8): 1,792 B             │
0x3DB00 ├──────────────────────────────────┤
        │ fp8NZ: ~59,904 B                │  (overlaps fp8 region at 0x0+57344)
        │ ░░░ FREE: ~9,472 B (3.6%) ░░░   │
0x40000 └──────────────────────────────────┘
```

---

## 8. Tile Declarations and Kernel Pattern

### 8.1 Tile Types (from `tmov_zz_kernel.cpp`)

```cpp
// Source: FP32, RowMajor, ND
using SrcTile = Tile<TileType::Vec, float, M, N_pad,
                     BLayout::RowMajor, -1, -1, SLayout::NoneBox, 512>;

// FP8 output: int8 alias, RowMajor, ND (in-place over src)
using DstFP8Tile = Tile<TileType::Vec, int8_t, M, N_pad,
                        BLayout::RowMajor, M, N_pad, SLayout::NoneBox, 512>;

// E8M0 from TQUANT: 1D flat ND (contiguous exponents)
using E8NdTile = Tile<TileType::Vec, uint8_t, 1, G_flat,
                      BLayout::RowMajor, -1, -1, SLayout::NoneBox, 512>;

// E8M0 ZZ destination: 2D with fractalMxSize=32 for [16,2] inner box
using E8ZzTile = Tile<TileType::Vec, uint8_t, M, G_cols,
                      BLayout::RowMajor, -1, -1, SLayout::RowMajor, 32>;

// 1D flat alias for TSTORE (TSTORE has no dispatch for RowMajor+SLayout::RowMajor)
using E8StoreTile = Tile<TileType::Vec, uint8_t, 1, G_flat,
                         BLayout::RowMajor, -1, -1, SLayout::NoneBox, 512>;

// Scratch for TMOV ZZ gather-index generation
using TmpTile = Tile<TileType::Vec, uint8_t, 1, tmpBufSizeAligned,
                     BLayout::RowMajor, -1, -1, SLayout::NoneBox, 512>;

// FP8 NZ output: ColMajor outer + RowMajor inner fractal
using Fp8NZTile = Tile<TileType::Vec, int8_t, virtualRow, N_pad,
                       BLayout::ColMajor, M, N_pad, SLayout::RowMajor, 512,
                       PadValue::Null, CompactMode::RowPlusOne>;
```

### 8.2 Canonical Kernel Pattern

```cpp
// Load FP32 source from Global Memory
TLOAD(srcTile, srcGlobal);
set_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);
wait_flag(PIPE_MTE2, PIPE_V, EVENT_ID0);

// Phase 1–3: Quantize FP32 → MXFP8 (ND output)
TQUANT<QuantType::MXFP8>(fp8Tile, srcTile, &e8Tile, &maxPerGpTile, &scalingTile);

// Phase 4: Convert FP8 mantissas ND → NZ
TMOV(fp8TileNZ, fp8Tile);

// Phase 5: Convert E8M0 exponents ND → ZZ
TMOV(e8ZzTile, e8Tile, tmpTile);

// Store results to Global Memory
set_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
TSTORE(e8Global, e8StoreTile);
TSTORE(fp8GlobalNZ, fp8TileNZ);
```

### 8.3 Address Assignments

```cpp
TASSIGN(srcTile,       0x0);          // fp8 in-place here
TASSIGN(maxPerGpTile,  srcTileBytes);  // freed after phase 2 → reused by e8Zz
TASSIGN(scalingTile,   maxEnd);        // freed after phase 3 → reused by tmp
TASSIGN(e8Tile,        scalEnd);
TASSIGN(e8ZzTile,      maxTileAddr);   // reuses max space
TASSIGN(e8StoreTile,   maxTileAddr);   // 1D alias for TSTORE
TASSIGN(fp8Tile,       0x0);          // in-place over src
TASSIGN(fp8TileNZ,     fp8TileBytes); // after fp8 region
TASSIGN(tmpTile,       scalingAddr);   // reuses scaling space
```

Static assertions enforce layout safety:
```cpp
static_assert(layoutEnd <= 0x40000, "UB layout exceeds 256 KB");
static_assert(tmpBufSizeAligned <= scalingTileBytes, "Tmp exceeds reused scaling");
```

---

## 9. Golden Reference (Python)

The test infrastructure verifies TQUANT + TMOV output **bit-exactly** against a
NumPy golden reference.

### 9.1 End-to-End

```python
def quant_fp32_to_mxfp8_nz(src):
    tile_m, tile_n = src.shape
    group_max = get_group_max_last_dim(src, group_size=32)
    e8m0, scaling = fp32_maxes_to_fp8(group_max, emax=8)
    data_fp8 = scale_data(src, scaling, group_size=32)
    data_fp8_nz = nd2nz_mxfp8(data_fp8, tile_m, tile_n)
    e8m0_zz = nd2zz_e8m0(e8m0, tile_m, int(tile_n / 32))
    return data_fp8_nz.view(np.uint8), e8m0_zz.astype(np.uint8)
```

### 9.2 ZZ Reorder (NumPy)

```python
def nd2zz_e8m0(e8m0, tile_m, tile_n_div_32):
    P = tile_n_div_32 // 2
    R_b = tile_m // 16
    e8_reshaped = e8m0.reshape(R_b, 16, P, 2)
    e8_zz = np.transpose(e8_reshaped, [0, 2, 1, 3])
    return e8_zz
```

### 9.3 NZ Reorder (NumPy)

```python
def nd2nz_mxfp8(data_fp8, tile_m, tile_n):
    data_reshaped = data_fp8.reshape(tile_m, int(math.ceil(tile_n / 32)), 32)
    data_nz = np.transpose(data_reshaped, [1, 0, 2])
    return data_nz
```

---

## 10. Verified Test Cases

| Rows | Cols | Elements | Gathers (ZZ) | Status |
|:----:|:----:|:--------:|:------------:|:------:|
| 32   | 64   | 2,048    | 1            | ✅     |
| 64   | 64   | 4,096    | 1            | ✅     |
| 64   | 128  | 8,192    | 1            | ✅     |
| 64   | 256  | 16,384   | 2            | ✅     |
| 64   | 512  | 32,768   | 4            | ✅     |
| 64   | 640  | 40,960   | 5            | ✅     |
| 64   | 896  | 57,344   | 7            | ✅     |
| 128  | 128  | 16,384   | 2            | ✅     |
| 128  | 256  | 32,768   | 4            | ✅     |
| 128  | 384  | 49,152   | 6            | ✅     |
| 256  | 192  | 49,152   | 6            | ✅     |

Full test matrix: 32×64, 64×{64..896 step 64}, 128×{128,256,384}, 256×192
— all 19 cases verified with **max diff = 0** (bit-exact match).

---

## 11. Benchmark Data

Performance measured on Ascend910_9599 simulator (from `thistogram_a5` analysis):

### 11.1 ZZ Algorithm Comparison

| Version | Strategy | VL Utilization | Gathers (64×640) |
|---------|----------|:--------------:|:----------------:|
| V2 (naive) | Per-chunk gather | 12.5% | 40 |
| V3 | Full index table | 100% | 5 |
| **V4a (active)** | **BLK + E2B** | **100%** | **5** |
| V4b | BLK + E2B (block-aligned) | varies | ~8 |

### 11.2 Kernel-Level Timings

| Case | Kernel Ticks | RVEC Cycles | MTE2 Cycles | Scalar Cycles |
|------|:-----------:|:-----------:|:-----------:|:------------:|
| 32×64    | 2,474  | —    | —    | —    |
| 64×576   | 10,551 | 2,739 | 5,357 | 2,839 |
| 64×640   | 11,356 | 2,910 | 5,867 | 3,023 |
| 128×128  | 5,759  | —    | —    | —    |

### 11.3 ZZ Phase Timing (64×640, V4a)

| Metric | V2 (naive) | V4a | Improvement |
|--------|:----------:|:---:|:-----------:|
| `vgather2` count | 40 | 5 | **8× fewer** |
| GSU stalls | 77 | 6 | **−92%** |
| ZZ phase ticks | ~138 | ~40 | **−71%** |
| Kernel ticks | 11,537 | 11,356 | **−1.6%** |

> **Note**: Kernel-level speedup is modest (~1.6%) because ZZ is only ~1.2% of
> total time at 64×640. The pipeline is dominated by MTE2 load + ReduceMax.
> Benefits are more significant at larger tiles where the ZZ phase fraction grows.

---

## 12. Design Decisions

### 12.1 Why Separate TQUANT + TMOV?

| Aspect | Integrated (`thistogram_a5`) | Separated (`tmov_zz`) |
|--------|---------------------------|---------------------|
| API | `TQUANT<MXFP8, NZ>(...)` 7-arg | `TQUANT` 5-arg + `TMOV` 2-arg/3-arg |
| Composability | Layout tied to quant | Layout conversion reusable |
| Flexibility | Fixed ND→ZZ path | Can skip ZZ or pipe into other layouts |

### 12.2 Why `E8StoreTile` Alias?

TSTORE's dispatch logic does not handle `BLayout::RowMajor + SLayout::RowMajor`
(the ZZ tile's layout). The 1D `E8StoreTile` (NoneBox) provides a flat byte
view of the same UB address, enabling standard TSTORE.

### 12.3 Why `fractalMxSize = 32`?

The inner box of ZZ layout is `[16, 2]` = 32 bytes, matching the Cube Unit's
exponent consumption granularity. The `E8ZzTile` declares this via:

```cpp
Tile<..., SLayout::RowMajor, 32, ...>
//                           ^^^ fractalMxSize
```

### 12.4 Scratch Tile Sizing

TMOV ZZ scratch holds: base pattern (32 B) + offset table ($R_b \times P$ B16)
+ padding (32 B for `vstas` flush). Statically asserted to fit in reused
scaling space.

---

## 13. Constraints and Limitations

**Supported input dtypes (MXFP8 overload)**: `float32_t`, `bfloat16_t`, `half`. BF16 and FP16 route through the B16 pipeline (Section 4b) with mandatory source zero-padding when `validCols % 32 != 0`.

| Constraint | Reason |
|-----------|--------|
| $M \bmod 16 = 0$ | ZZ layout requires 16-row blocks |
| $N \bmod 64 = 0$ | ZZ requires even number of 32-element exponent groups |
| $N_{\text{pad}} \bmod 8 = 0$ | FP32 VL alignment (8 elements per block) |
| $R \cdot C \leq 59{,}461$ | UB capacity (256 KB) with buffer reuse |
| Input dtype = FP32 | Static assertion in TQUANT_IMPL |
| FP8 output dtype = `int8_t` (e4m3) | Alias for `float8_e4m3fn` |
| E8M0 output dtype = `uint8_t` | Unsigned 8-bit biased exponent |

---

## 14. Board-Only BF16 Failure: Investigation Log

> **STATUS (resolved 2026-04-29):** Root cause identified as **two
> independent board-only hazards** stacked on top of each other. Both fixes
> are required for 46/46 board pass. See §14.7 below for the resolution.
> The earlier sections (14.1–14.6) describe the failed-hypothesis journey
> that led there.

### 14.1 Problem Statement

**Failing cases**: 4×16, 8×16, 14×16, 16×16, 7×48 (all BF16 input)
**Passing cases**: 1×16, 2×16, 3×32, 5×96, 128×128, and all FP32 cases

**Symptoms**:
- FP8 output is **all zeros** for every failing case
- E8M0 exponents are **always correct** (bit-exact match)
- All cases **pass on the A5 simulator** (bit-exact)
- Failures are **non-deterministic** on board (affected rows vary between runs)
- The first group/row is usually correct; subsequent groups produce zeros

**Key observation**: Failures correlate with cases that have padding AND more
than one group (numGroups > 1). Single-group cases like 1×16 (1 group) pass.
Cases without padding at the VL level (e.g., 3×32 → 3 groups, all within one
VL) pass. The 5×96 case (15 groups, no column padding) passes.

### 14.2 UB Layout for BF16 (No Aliasing Found)

```
Address   Buffer        Max Size    Phase Written    Phase Read
─────────────────────────────────────────────────────────────────
0x0000    srcTile       32 KB       P0 (pad)         P1, P3
0x8100    maxPerGpTile  4 KB        P1 (ReduceMax)   P2
0x9200    scalingTile   4 KB        P2 (ExtractB8)   P3
0xA300    e8Tile        4 KB        P2 (ExtractB8)   —
0xB400    fp8Tile       16 KB       P3 (CalcFP8)     —

Gap between adjacent buffers: ≥ 4 KB (no overlap for any case)
FP8 output is NOT in-place for BF16 (unlike FP32 where dst=src=0x0)
```

All buffers are well-separated. The scaling store at 0x9200 has 4+ KB
gaps to both neighbors. **No address aliasing was found.**

### 14.3 Tried Solutions (all pass sim, none fix board)

#### Solution A — `mem_bar(VST_VLD)` after CalcQuantizedFP8Values
**Hypothesis**: FP8 stores from CalcQuantizedFP8Values might not be visible
to MTE3 (TSTORE) without an explicit store-load barrier.

**Change**: Added `mem_bar(VST_VLD)` after the `CalcQuantizedFP8Values` call
in `TQuant_MXFP8_B16`.

**Result**: **Made things worse.** Only 4 cases passed (128-element cases and
96-element case). The barrier may have introduced pipeline stalls that
exposed a different timing-dependent failure.

**Status**: Reverted.

#### Solution B — `mem_bar(VST_VLD)` inside ZeroPadColumns_VLAligned loop
**Hypothesis**: The padding store and the subsequent AbsReduceMax read might
race on hardware if they target the same UB region without a barrier.

**Change**: Added `mem_bar(VST_VLD)` after each `vsts` inside the
`ZeroPadColumns_VLAligned` padding loop.

**Result**: **No change.** Same 5 cases fail.

**Status**: Reverted.

#### Solution C — `cce::printf` diagnostics
**Hypothesis**: On-board printf could reveal which stage produces zeros.

**Change**: Added `cce::printf` calls at key points inside the VEC_SCOPE.

**Result**: **Didn't work.** The kernel failed to run at all with cce::printf
enabled. Printf inside VEC_SCOPE may not be supported.

**Status**: Reverted.

#### Solution D — Write-only predicated zero-fill (replace RMW padding)
**Hypothesis**: The Read-Modify-Write (RMW) pattern in `ZeroPadColumns_VLAligned`
(vlds → vsel → vsts) might race with MTE2-written source data. Replace with
a write-only store: compute the inverse predicate (`preg_pad = ~preg_valid`)
and `vsts(vreg_zero, srcPtr, ..., preg_pad)` without reading first.

**Change**: Replaced the RMW loop body:
```cpp
// OLD (RMW):
vlds(vreg_data, srcPtr, vi * elemPerVL, NORM);
vsel(vreg_data, vreg_data, vreg_zero, preg_valid);
vsts(vreg_data, srcPtr, vi * elemPerVL, NORM_B16, pg_all);

// NEW (write-only):
MaskReg preg_pad;
pxor(preg_pad, pg_all, preg_valid, pg_all);
vsts(vreg_zero, srcPtr, vi * elemPerVL, NORM_B16, preg_pad);
```

Also added `mem_bar(VST_VLD)` before the existing `mem_bar(VV_ALL)`.

**Result**: **No change.** Same 5 cases fail with the same all-zero FP8 pattern.
This rules out the RMW padding as the root cause.

**Status**: Kept (neutral — functionally equivalent, avoids unnecessary read).

### 14.4 Ruled-Out Hypotheses

1. **Scaling store aliasing**: Exhaustive address-range analysis shows NO
   overlap between scalingPtr (0x9200) and any other buffer. The E2B_B16
   read in CalcQuantizedFP8Values reads exactly from the range written by
   ExtractB8ExponentAndScaling. Barriers between phases are correct.

2. **Loop iteration count bug (vl_count / 2)**: The B16 CalcQuantizedFP8Values
   correctly uses `CeilDivision(vl_count, 2u)`, so partial DINTLV windows
   (odd vl_count, e.g., 4×16 with vl_count=1) are handled.

3. **FP32 in-place aliasing**: Does not apply to BF16. FP8 output is at
   0xB400, source is at 0x0. No overlap.

4. **Incorrect predicate in CalcQuantizedFP8Values**: Verified that even_count
   and odd_count correctly split the remaining elements, and MODE_ZEROING
   zeros out positions beyond the predicate, including garbage data from
   the second VL of a partial DINTLV window.

5. **E8M0 corruption causing scaling errors**: E8M0 output is always correct
   (bit-exact), which proves Phase 1 (AbsReduceMax) and Phase 2
   (ExtractB8ExponentAndScaling) produce correct results. The exponent
   extraction, scaling computation, and E8M0 store all work correctly.

### 14.5 Untried Solutions (Potential Directions)

#### E1 — Pre-zero the entire FP8 output region
**Rationale**: If stale UB data at the fp8 address (0xB400) is somehow
interfering with the NORM_B8 stores, pre-zeroing might help. This is
cheap (1-2 VL stores for small tiles).

```cpp
// Before CalcQuantizedFP8Values:
RegTensor<uint8_t> vb8_zero;
MaskReg pg = pset_b8(PAT_ALL);
vdup(vb8_zero, (uint8_t)0, pg, MODE_ZEROING);
for (uint16_t i = 0; i < CeilDivision(totalElems, 256u); ++i)
    vsts(vb8_zero, dstPtr, i * 256, NORM_B8, pg);
mem_bar(VST_VLD);
```

#### E2 — Non-DINTLV single-VL quantization path
**Rationale**: DINTLV_B16 reads 2 VLs (256 elements). For cases with
totalElems ≤ 256, the second VL reads from UB space beyond the source
tile. On hardware, this might cause undefined behavior even though the
data is masked by predicates. A single-VL path using `vlds NORM` avoids
the out-of-bounds read entirely.

```
For each VL:
  vlds(vb16_in, srcPtr, offset, NORM)         // single VL, no DINTLV
  vlds(vb16_scaling, scalingPtr, ..., BRC_B16) // per-element broadcast
  vmul(...)
  vcvt b16→fp32 (PART_EVEN, PART_ODD → 2 fp32 regs)
  vcvt fp32→fp8 (PART_P0, PART_P2 → pack)
  vor + vsts
```

This would be a separate code path for small tiles (totalElems ≤ 256
or totalElems < 2 * elemPerVL).

#### E3 — Add full VV_ALL barrier between each phase in TQuant_MXFP8_B16
**Rationale**: The current barriers between phases are `mem_bar(VST_VLD)`
+ `mem_bar(VV_ALL)`. Try `mem_bar(VV_ALL)` alone (which should be a
superset), or add `mem_bar(VST_VST)` to the barrier set.

#### E4 — Explicitly zero-initialize UB at the scaling and max addresses
**Rationale**: On board, UB is not zero-initialized. If ExtractB8ExponentAndScaling
reads uninitialized values at max positions beyond numGroups (even though
predicated), the hardware might behave differently than the simulator.
Pre-zeroing the max and scaling regions eliminates this variable.

#### E5 — Move the FP8 output to a different UB address
**Rationale**: Test if the specific UB bank at 0xB400 has a hardware issue.
Move fp8Tile to a different address (e.g., right after srcTile) to see
if the failure follows the code or the address.

#### E6 — Use vstus/vstas for FP8 output instead of NORM_B8
**Rationale**: The NORM_B8 store with a partial predicate might have a
hardware bug for certain element counts. The unaligned streaming store
path (vstus/vstas) uses a different hardware mechanism.

#### E7 — Separate per-group quantization (no DINTLV)
**Rationale**: Process one 32-element group at a time instead of 256-element
DINTLV windows. This avoids DINTLV entirely and simplifies the store
pattern to sequential 32-byte writes. Much slower but diagnostic.

### 14.6 Open Questions

1. **Why is the first group always correct?** Suggests the first VL or
   first DINTLV window works correctly. The failure might be in how
   subsequent windows interact with the first.

2. **Why are FP32 cases immune?** FP32 uses BRC_B32 (not E2B) for scaling
   broadcast, NORM loads (not DINTLV), and in-place output. Any of
   these differences could be the key.

3. **Why does 5×96 (no padding, 15 groups, 480 elements) pass?**
   paddedCols=96=validCols, so ZeroPadSourceTile is a no-op. But the
   quantization loop still uses DINTLV_B16 with partial final window
   (480 elements → 2 DINTLV windows, second window has 224 elements).
   This suggests the DINTLV partial-window handling IS correct.

4. **Is the non-determinism a clue?** Different rows fail on different
   runs, suggesting a timing-dependent issue (pipeline scheduling,
   memory controller arbitration, or write-buffer flush timing).

### 14.7 Resolution (2026-04-29)

The "non-determinism" was actually two independent deterministic bugs that
each affected a different subset of cases. Earlier runs misled us because
**fixing one exposed the other** as the only remaining failure. Both must
be fixed.

**Bug A — `ZeroPadSourceTile` dispatched to a POST_UPDATE-based path for
multi-VL-per-row tiles.**

The dispatch in `ZeroPadSourceTile` had only two arms:

```cpp
if constexpr (elemPerVL % StaticCols == 0)
    ZeroPadColumns_VLAligned<T, StaticCols>(...)   // many rows per VL
else
    ZeroPadColumns_Unaligned<T, StaticCols>(...)   // POST_UPDATE vstus/vstas
```

For BF16 (`elemPerVL=128`) and `paddedCols ∈ {1024, 2048}`, neither
`128 % 1024 == 0` nor `128 % 2048 == 0` holds, so dispatch fell through to
the **`Unaligned` path which uses `vstus`/`vstas` with `POST_UPDATE`**.
Per the established board quirk (§ POST_UPDATE non-reliability in
debug/post-update-write-bug.md), POST_UPDATE writes are unreliable on
board, so the trailing pad columns of each row were not always zeroed.
Garbage values polluted the per-group `AbsReduceMax`, the resulting scale
was wrong, and downstream `vmul → vcvt → fp8` produced 0 for the affected
groups.

**Fix:** add a third dispatch arm for `StaticCols % elemPerVL == 0`
(multi-VL-per-row), using plain `vsts NORM_B16` with absolute element offset
and a per-VL pad-only predicate. Only the trailing VL of each row carries
pad lanes; earlier VLs are entirely valid and skip the store.

```cpp
} else if constexpr (StaticCols % elemPerVL == 0) {
    constexpr unsigned vlsPerRow = StaticCols / elemPerVL;
    MaskReg pg_all = PSetTyped<T>(PAT_ALL);
    RegTensor<T> vreg_zero;
    vdup(vreg_zero, (T)0, pg_all, MODE_ZEROING);
    for (uint16_t r = 0; r < (uint16_t)validRows; ++r) {
        for (uint16_t v = 0; v < (uint16_t)vlsPerRow; ++v) {
            uint32_t vlStart = (uint32_t)v * elemPerVL;
            uint32_t vlEnd   = vlStart + elemPerVL;
            if (vlEnd <= (uint32_t)validCols) continue;     // entirely valid
            MaskReg preg_pad;
            if (vlStart >= (uint32_t)validCols) {
                preg_pad = pg_all;                          // entire VL is pad
            } else {
                MaskReg preg_valid = CreatePredicate<T>((uint32_t)validCols - vlStart);
                pxor(preg_pad, pg_all, preg_valid, pg_all);
            }
            uint32_t elemOffset = (uint32_t)r * StaticCols + vlStart;
            vsts(vreg_zero, srcPtr, elemOffset, NORM_B16, preg_pad);
        }
    }
}
```

**Bug B — Full-VL `vsts NORM_B8` 256-byte FP8 store dropped first byte at
row-boundary windows.**

After Bug A was fixed, `4×2040` and `fp16_2×1023` still failed
deterministically with zero(s) at exactly the first byte of the second-row
window: idx 4080 (= 2 × 2040) and idx 1023. The store side itself has a
hazard for back-to-back full-VL `NORM_B8` stores in the BF16/FP16 path.

**Fix:** for full-VL windows (`remaining == elementsPerDintlv`), store as
`NORM_B32` instead of `NORM_B8`. Same 256-byte payload, packed as
64 × u32 lanes; the address arithmetic switches from byte-offset to
u32-offset. Partial trailing windows must remain `NORM_B8` because
`b8_count` may not be divisible by 4.

```cpp
if (remaining == elementsPerDintlv) {
    constexpr uint32_t elementsPerVL_b32 = REPEAT_BYTE / sizeof(uint32_t);
    MaskReg preg_b32_all = pset_b32(PAT_ALL);
    vsts((vector_u32 &)vb8_out, (__ubuf__ uint32_t *)dstPtr,
         i * elementsPerVL_b32, NORM_B32, preg_b32_all);
} else {
    vsts((vector_u8 &)vb8_out, (__ubuf__ uint8_t *)dstPtr,
         i * elementsPerVL_b8, NORM_B8, preg_b8);
}
```

**Why this works:** the same byte payload reaches DDR via a different
lane-stride pattern. Empirically the byte-0-drop hazard is byte-granularity
specific; the u32-granularity store is unaffected. Sim is permissive for
both modes, which is why the bug doesn't surface there.

### 14.8 Diagnostic Tells

1. **"idx: 0x..." in the gtest log is misleading** — the `0x` is a literal
   prefix in `test_common.h`, but the integer that follows is **decimal**.
   When debugging, convert: idx=1023 → byte 1023 (start of row 1 in 3×1023);
   idx=2040 → byte 2040 (start of row 1 in 4×2040); idx=4080 → byte 4080
   (= 2 × 2040, start of row 2 in 4×2040).

2. **Failure offset = `paddedCols × N` for some row N** is a strong
   fingerprint of "first byte of a row-boundary VL store dropped." Always
   correlate the failing index with `paddedCols` first.

3. **"Non-deterministic" failures across runs** in this codebase have
   consistently turned out to be **multiple deterministic bugs interfering**.
   Fix one, the surface set shifts; this is not actual non-determinism.

4. **POST_UPDATE writes (`vstus`/`vstas`) failing while sim passes** is a
   recurring pattern. Whenever a board-only correctness gap appears in a
   path that uses POST_UPDATE, replace with absolute-offset `vsts` first
   before considering more exotic causes.

### 14.9 Required Test Matrix

To catch both bugs in regressions, the BF16/FP16 MXFP8 ND path must include:

| Case                | paddedCols | Why it covers |
|---------------------|------------|---------------|
| `bf16_2×16`         | 32         | sub-VL row, single-VL load. Should pass without either fix. |
| `bf16_2×1000`       | 1024       | Multi-VL-per-row pad path; fails on Bug A only. |
| `bf16_3×1023`       | 1024       | Same, with max in-row padding (1 element valid in last group). |
| `bf16_4×2040`       | 2048       | Two pad VLs per row; needs both fixes. |
| `fp16_2×1023`       | 1024       | FP16 variant of multi-VL pad + cross-row store. |
| `bf16_128×128`      | 128        | No padding, exercises VLAligned path. |


---

## 15. Source File Reference

| File | Branch | Purpose |
|------|--------|---------|
| `include/pto/npu/a5/TQuant.hpp` | tmov_zz | MXFP8 quantization (phases 1–3), INT8 SYM/ASYM |
| `include/pto/npu/a5/TMov.hpp` | tmov_zz | ND→NZ (2-arg TMOV), ND→ZZ (3-arg TMOV) |
| `tests/.../tmov_zz/tmov_zz_kernel.cpp` | tmov_zz | Reference kernel: TQUANT + TMOV NZ + TMOV ZZ |
| `tests/.../tmov_zz/gen_data.py` | tmov_zz | Python golden reference |
| `tests/.../tquant/TQuant.md` | thistogram_a5 | Pipeline analysis, UB layout, ZZ evolution |
| `tests/.../tquant/skills.md` | thistogram_a5 | A5 architecture, intrinsics, benchmarks |
