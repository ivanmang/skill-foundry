# UB Layout & Predicate Debugging

> **Contributor**: Omar  
> **Prerequisite**: [Testcase Debugger](testcase-debugger.md) for general workflow.

## Purpose

Debug data corruption caused by UB buffer overlap, misaligned addresses, incorrect predicate masks, or VL-boundary store overflow. These are the most common root causes when a simulator test produces correct intermediate values but wrong final output.

## When to Use

- Test output has errors in a specific region (e.g., "128 errors at NZ row 27, cols 128-255") while the rest passes.
- Errors correlate with alignment boundaries (multiples of 64, 256, 2048).
- Errors appear only for non-power-of-two or non-VL-aligned tile dimensions.
- E8M0 exponents pass but FP8 data fails, or vice versa.

---

## Part 1: UB Layout Debugging

### Calculating UB Footprints

Every buffer in UB must be sized to account for hardware write granularity, not just logical data size.

**Key formula** for tile footprints:
```
footprint_bytes = PTO_CEIL(logical_size_bytes, alignment) 
```

Common alignment requirements:
| Data Type   | Store Mode | Write Granularity | Alignment Rule |
|-------------|-----------|-------------------|----------------|
| B32 (float) | NORM_B32  | 64 × 4 = 256 bytes (full VL) | Ceil to 256 bytes |
| B32 (float) | PK4_B32   | 64 / 4 = 16 bytes per VL     | Ceil to 16 bytes  |
| B8 (uint8)  | NORM_B8   | 256 × 1 = 256 bytes           | Ceil to 256 bytes |
| NZ layout   | —         | 16-row fractal blocks          | Ceil rows to 16   |
| Any         | Any       | UB address register            | Ceil to 32 bytes (0x20) |

### Overlap Detection Workflow

1. **List all UB buffers** with their start addresses and sizes.
2. **For each buffer**, compute actual footprint including VL-alignment:
   - If the buffer is written via NORM_B32 vsts, the last iteration writes a full VL (256 bytes) regardless of the predicate. Size accordingly.
   - If the buffer holds NZ data, rows must be ceiled to multiples of 16.
3. **Sort by start address** and verify `end_i ≤ start_{i+1}` for every adjacent pair.
4. **Check 32-byte alignment** of every start address (`addr % 0x20 == 0`).

### Common UB Sizing Bugs

**Bug: NORM_B32 vsts writes full VL past buffer end**
- Symptom: Adjacent buffer's first N bytes are corrupted.
- Root cause: Buffer sized for exact element count, but last NORM_B32 store writes 256 bytes.
- Fix: Use `PTO_CEIL(element_count, 64) * sizeof(float)` for the buffer size.

**Bug: NZ footprint calculated with exact rows**
- Symptom: Data corruption at the boundary between NZ buffer and next buffer.
- Root cause: NZ layout uses 16-row fractals; a 31-row tile occupies 32 rows of NZ space.
- Fix: Use `(rows + 15) / 16 * 16` for NZ row count in footprint calculation.

**Bug: Address not 32-byte aligned**
- Symptom: Silent data corruption or simulator hang.
- Root cause: Intermediate calculation produces address not divisible by 0x20.
- Fix: Apply `PTO_CEIL(addr, 0x20)` to every UB buffer start address.

### UB Debug Using Simulator Logs

**ub.wr_log.dump** — confirms actual write addresses and sizes:
```bash
# Find all writes to a specific UB region (e.g., scaling buffer at 0x7E00)
grep "0x7[eE]" core0.veccore0.ub.wr_log.dump | head -20
```

**ub.dump** — snapshot of UB contents at end of execution:
```bash
# Read a specific UB range (e.g., bytes 0x7E00-0x7FFF)
sed -n '/^0x7e00/,/^0x8000/p' core0.veccore0.ub.dump
```

---

## Part 2: Predicate Debugging

### How CreatePredicate Works

`CreatePredicate<T>(count)` maps to the PLT instruction:
```
plt_b32(count, POST_UPDATE)   // for T = float / int32 / uint32
plt_b16(count, POST_UPDATE)   // for T = bfloat16_t / half
plt_b8(count, POST_UPDATE)    // for T = uint8_t / int8_t
```

Behavior:
1. Creates a predicate with `min(count, VL)` active lanes.
2. **POST_UPDATE**: decrements `count` by VL (saturating to 0).

VL per data type:
| Type | VL (elements) | VL (bytes) |
|------|--------------|------------|
| B32  | 64           | 256        |
| B16  | 128          | 256        |
| B8   | 256          | 256        |

### Common Predicate Bugs

**Bug: Reusing a predicate across different granularities**

Example: A predicate created from group count (e.g., 248 groups) is reused for element-level stores after `vintlv` (which doubles elements). The predicate has 56 active lanes (for 56 remaining groups), but the first vintlv output register needs all 64 lanes (32 groups × 2 elements each).

- Symptom: Tail elements zeroed on store; downstream reads get zero scaling → output becomes 0 or sign-bit-only.
- Detection in `rvec_pv.dump`: Look at the `Pg[N]` dump for the NORM_B32 store instruction. If lanes 56-63 show `[00000000]` but the corresponding `Vd` data has valid non-zero values there, the predicate is masking valid data.
- Fix: Create a separate predicate counter based on element count (not group count). For vintlv'd data, use `count * 2` and call CreatePredicate twice (once per register).

**Bug: Single counter for two sequential CreatePredicate calls**

If you have two stores that need different predicates but share the same counter variable, the second CreatePredicate sees the value after POST_UPDATE from the first. This is correct when the two stores represent sequential chunks of the same flat buffer (e.g., vintlv output 0 and 1). But if you want the SAME predicate for both, you need TWO separate counter variables initialized to the same value.

**Bug: Counter exhaustion on last loop iteration**

When a counter reaches 0 after POST_UPDATE, all subsequent CreatePredicate calls on that counter produce empty (all-zero) predicates.

### Predicate Debug in rvec_pv.dump

The predicate register state is logged when read for a store instruction:

```
[info] [00002947] Rd Pg: P2:
[info] Address 00000000 = [11111111]    Address 00000004 = [11111111]
       Address 00000008 = [11111111]    Address 0000000c = [11111111]
       Address 00000010 = [11111111]    Address 00000014 = [11111111]
       Address 00000018 = [11111111]    Address 0000001c = [00000000]
```

Each 4-byte word controls 4 lanes (one bit per lane at B32). Reading left to right:
- `[11111111]` = 4 lanes active
- `[00000000]` = 4 lanes inactive

The above example: 7 × 4 = 28 active lanes at the B32 level... but this is at byte level. Each `[11111111]` at a 4-byte address controls 4 B32 lanes. So 7 active words × 4 lanes = 28? No — the predicate register is 32 bytes total (256 bits), one bit per B8 lane. For B32 predicates, every 4th bit matters.

**Practical shortcut**: For PLT_B32 with count N, active lanes = min(N, 64). The last word at address 0x1c covers lanes 56-63. If it's `[00000000]`, lanes 56-63 are masked.

### PLT Instruction in rvec_pv.dump

```
[info] [00002918] RVECEX : (Binary: 0xa42c0150) (ID: 001014) RV_PLT Dtype: B32  Pd[2], Sn[65]=0xf8,
```

- `Pd[2]` = destination predicate register P2
- `Sn[65]=0xf8` = scalar register 65, value 0xF8 = 248 decimal = the count BEFORE decrement
- After this instruction: P2 has 64 active lanes (248 ≥ 64), Sn[65] is decremented to 248-64 = 184

Track consecutive PLT instructions to verify the counter decrements correctly:
```
Sn[65]=0xf8 → 248, preg = 64 lanes
Sn[65]=0xb8 → 184, preg = 64 lanes
Sn[65]=0x78 → 120, preg = 64 lanes
Sn[65]=0x38 →  56, preg = 56 lanes  ← tail iteration
```

---

## Part 3: Debugging Data Transformation Chains

### vintlv + Predicate Interaction

`vintlv(dst_even, dst_odd, src0, src1)` where `src0 = src1`:
- `dst_even[2k] = dst_even[2k+1] = src[k]` for k in [0, 31]
- `dst_odd[2k] = dst_odd[2k+1] = src[k+32]` for k in [0, 31]

If source has N valid elements (N < 64):
- `dst_even`: all 64 elements valid if N ≥ 32, else only `N × 2` elements
- `dst_odd`: `max(N-32, 0) × 2` valid elements

A predicate based on N (the source count) has N active lanes. But `dst_even` needs `min(N, 32) × 2` active lanes and `dst_odd` needs `max(N-32, 0) × 2` active lanes. These are DIFFERENT from N.

**Solution**: Use a single counter initialized to `N × 2` and call CreatePredicate twice:
- First call: min(N×2, 64) lanes (for dst_even) → counter decremented by 64
- Second call: min(N×2 - 64, 64) lanes (for dst_odd)

### PK4_B32 vs NORM_B32 Store Behavior

| Aspect | PK4_B32 | NORM_B32 |
|--------|---------|----------|
| Packs | 4 B32 → 1 B8 (per lane) | No packing |
| Inactive lanes | Zeroed in output | Not stored (predicate-masked) |
| Output size | VL/4 = 16 bytes | VL × 4 = 256 bytes |
| Safe with PAT_ALL? | Yes (zeros padding) | Only if buffer is VL-aligned |

### E2B_B32 Load Behavior

`E2B_B32` (Element-to-Block expand): reads B8 source data and zero-extends each byte to a B32 element. Used to load packed scaling/exponent data into full-width registers for computation.

- Source: 64 bytes → Destination: 64 × B32 elements
- Address register stride determines which 64 bytes are selected each iteration

---

## Part 4: DINTLV_B16 Predicate Bug Pattern

> **Source**: BF16 MXFP8 quantization debugging session (April 2026).
> Affected functions: `AbsReduceMax_b16_ND`, `CalcQuantizedFP8Values<T>` in `TQuant.hpp`.

### DINTLV_B16 Semantics Recap

`DINTLV_B16` (de-interleave B16 load) reads **256 bf16 elements** (512 bytes) from UB and splits them into two destination registers:
- **Vd[even]**: elements at source positions 0, 2, 4, …, 254 → up to 128 elements
- **Vd2[odd]**: elements at source positions 1, 3, 5, …, 255 → up to 128 elements

When the source region contains exactly 256 valid elements, both registers hold exactly 128 = VL_B16 elements. The bug appears when less than 256 valid elements remain on the last iteration.

### The Bug: Sequential CreatePredicate with POST_UPDATE

**Incorrect pattern** (produces wrong predicates when `total_elements % 256 ≠ 0`):
```cpp
uint32_t total_count = total_elements;  // e.g. 448
for (int i = 0; i < loop_num; i++) {
    // DINTLV_B16 loads 256 elements, splits to even/odd
    vlds(..., DINTLV_B16);
    auto preg_even = CreatePredicate<bfloat16_t>(total_count);  // POST_UPDATE: subtracts VL=128
    auto preg_odd  = CreatePredicate<bfloat16_t>(total_count);  // POST_UPDATE: subtracts another 128
    vmul(dst_even, src_even, factor, preg_even);
    vmul(dst_odd,  src_odd,  factor, preg_odd);
}
```

**Walk-through with 448 elements (14 rows × 32 padded cols):**

| Iteration | Remaining | DINTLV loads | Even gets | Odd gets | Sequential preg_even | Sequential preg_odd | Correct even | Correct odd |
|-----------|-----------|-------------|-----------|----------|---------------------|--------------------|--------------:|------------:|
| 0         | 448       | 256         | 128       | 128      | 128 ✓               | 128 ✓ (320→128)   | 128          | 128         |
| 1         | 192       | 192         | 96        | 96       | **128** ✗           | **64** ✗           | 96           | 96          |

At iteration 1, 192 remaining elements are deinterleaved: 96 go to even, 96 to odd. But sequential subtraction gives:
- `preg_even = min(192, 128) = 128` → **32 excess active lanes** (operates on garbage/stale data)
- `preg_odd = min(192−128, 128) = 64` → **32 missing active lanes** (zeroes valid data)

### Why It Happens

`CreatePredicate<bfloat16_t>(count)` maps to `PLT_B16` with `POST_UPDATE`. Each call creates `min(count, 128)` active lanes and decrements count by 128. This assumes two consecutive calls consume **sequential** VL-sized chunks of a flat buffer (like VINTLV output). But DINTLV does **round-robin** distribution: element 0 → even, element 1 → odd, element 2 → even, …

For R remaining elements, DINTLV puts:
- **⌈R/2⌉** elements in the even register
- **⌊R/2⌋** elements in the odd register

Sequential subtraction (128, then R−128) does NOT equal (R/2, R/2) when R < 256.

### The Fix: Explicit Even/Odd Count

```cpp
constexpr uint32_t elements_per_dintlv = 256;
for (int i = 0; i < loop_num; i++) {
    uint32_t offset = i * elements_per_dintlv;
    uint32_t remaining = (offset < total_elements) ? (total_elements - offset) : 0;
    uint32_t even_count = (remaining + 1) / 2;
    uint32_t odd_count  = remaining / 2;

    vlds(..., DINTLV_B16);
    auto preg_even = CreatePredicate<bfloat16_t>(even_count);
    auto preg_odd  = CreatePredicate<bfloat16_t>(odd_count);
    // ... compute with preg_even and preg_odd
}
```

### When This Bug Is Invisible

When `total_elements % 256 == 0`, every iteration processes exactly 256 elements and both registers get exactly 128. Sequential subtraction (128, then 128) gives the correct result. This means:
- **`_ND_opt`** (requires `% 256 == 0`): Not affected
- **`_ND_largesizes`** (requires `% 2048 == 0`): Not affected
- **`_ND` generic path** (no size constraint): **Affected for non-256-aligned sizes**

This is why 32×128 (4096 elements, %256==0) passed while 14×16 (448 elements, padded to 14×32=448, %256≠0) failed.

### Detection in Simulator Logs

#### Symptom 1: Alternating zero bytes in FP8 output

When FP8 output is produced from DINTLV'd even/odd paths, wrong odd-register predicates cause every odd-indexed byte to be zero in UB writes:

```bash
grep "0xB580" core0.veccore0.ub.wr_log.dump
# Expected: 6e f4 38 f9 71 61 45 39
# Actual:   6e 00 f4 00 38 00 f9 00  ← every odd byte is 0x00
```

This alternating-zero pattern is the **signature symptom**.

#### Symptom 2: PLT counter in rvec_pv.dump

Track the scalar register used by PLT. For the broken pattern:
```
[info] [...] RV_PLT Dtype: B16  Pd[2], Sn[65]=0xC0,    ← 192: creates 128 lanes (too many for 96)
[info] [...] RV_PLT Dtype: B16  Pd[3], Sn[65]=0x40,    ←  64: creates 64 lanes (too few for 96)
```

For the correct pattern, you'd see two independent PLT calls with computed values:
```
[info] [...] RV_PLT Dtype: B16  Pd[2], Sn[65]=0x60,    ← 96: correct for even register
[info] [...] RV_PLT Dtype: B16  Pd[3], Sn[66]=0x60,    ← 96: correct for odd register
```

#### Symptom 3: Predicate register dump shows wrong active count

After PLT writes Pd[N], the register dump shows active bits:
```
[info] [...] Wr Pd: P3:
Address 00000000 = [11111111]    Address 00000004 = [11111111]
Address 00000008 = [11111111]    Address 0000000c = [11111111]
Address 00000010 = [00000000]    Address 00000014 = [00000000]    ← zeroed from here
Address 00000018 = [00000000]    Address 0000001c = [00000000]
```
For B16: each bit = one bf16 lane. 16 bytes × 8 bits = 128 bits total. Above shows 128 active bits in first 16 bytes only → 64 active B16 lanes. If you expected 96, the predicate is wrong.

#### Symptom 4: Errors only in specific rows, not all

The error region maps to the **tail iteration** of the DINTLV loop. For a 14×32 tile (448 elements, 2 DINTLV iterations):
- Iteration 0 (elements 0-255 = rows 0-7): Correct (256 elements, full VL split)
- Iteration 1 (elements 256-447 = rows 8-13): **Errors here** (192 elements, uneven split)

If errors appear only in the bottom portion of the tile, suspect tail-iteration predicate bugs.

### Contrast: DINTLV vs VINTLV Predicate Rules

| Operation | Direction | Per-op elements | Reg0 gets | Reg1 gets | Correct predicate method |
|-----------|-----------|----------------|-----------|-----------|-------------------------|
| **VINTLV** (interleave) | 2 regs → merged stream | N source → 2N output | — | — | Counter = N×2, two sequential `CreatePredicate` calls ✓ |
| **DINTLV** (de-interleave) | merged stream → 2 regs | R input → split | ⌈R/2⌉ | ⌊R/2⌋ | Compute even/odd counts explicitly; sequential `CreatePredicate` is **WRONG** for R < 2×VL |

The key difference: VINTLV output is sequential (first VL elements go to first store, next VL to second), so sequential POST_UPDATE subtraction works. DINTLV output is **interleaved** (round-robin), so each register gets half the remaining elements.

### Affected Functions in TQuant.hpp

| Function | DINTLV usage | Fix applied |
|----------|-------------|-------------|
| `AbsReduceMax_b16_ND` | Loads bf16 source for abs-max reduction | Yes — explicit even/odd predicate counts |
| `CalcQuantizedFP8Values<T>` (T=bfloat16_t) | Loads bf16 source before VMUL by scaling | Yes — explicit even/odd predicate counts |
| `AbsReduceMax_b16_ND_opt` | Same DINTLV but only runs when %256==0 | No fix needed — always 128/128 |
| `AbsReduceMax_b16_ND_largesizes` | Same DINTLV but only runs when %2048==0 | No fix needed — always 128/128 |

---

## Part 5: FP32 Reduction Predicate Bug Pattern — vsel for Inactive Lane Zeroing

> **Source**: FP32 MXFP8 quantization debugging session (April 2026).
> Affected functions: `AbsReduceMax_Naive`, `CalcQuantizedFP8Values` in `TQuant.hpp`.

### The Problem: Garbage in Inactive Lanes Contaminates Reductions

FP32 vector loads (`vlds` with NORM distribution) always read a full VL = 64 elements (256 bytes) from UB, regardless of the predicate. When `total_elements % 64 != 0`, the last iteration loads 64 elements but only `elem_count` are valid. The remaining `64 - elem_count` lanes contain whatever was in UB at those addresses (garbage / stale data).

For element-wise operations like `vabs`, the predicate masks inactive lanes — the hardware does not write to masked-off destination lanes. However, those lanes may still retain **non-zero values from the load**. When a subsequent **reduction operation** (like `vcmax`) runs with a fixed predicate (`preg_lower32` / `preg_upper32`), it reads ALL 64 elements including the garbage in inactive lanes. If any garbage value exceeds the true maximum, the group max is corrupted.

### Concrete Example: 15×32 FP32 MXFP8 Quantization

- `total_elements = 15 × 32 = 480`
- `VL = 64`, so `vl_count = ceil(480 / 64) = 8` iterations
- Last iteration: `elem_count = 480 - 7×64 = 32`
- `preg = CreatePredicate<float>(32)` → 32 active lanes
- `vabs(vreg, vreg, preg)` → only updates lanes 0–31; lanes 32–63 retain loaded garbage
- `vcmax(vreg_max, vreg, preg_lower32)` → reads lanes 0–31 (preg_lower32 = first 32 lanes = all valid ✓)
- `vcmax(vreg_max, vreg, preg_upper32)` → reads lanes 32–63 (preg_upper32 = last 32 lanes = **ALL GARBAGE** ✗)

### The Fix: vsel to Zero Inactive Lanes

Insert a `vsel` instruction after `vabs` and before the reduction to explicitly zero out lanes not covered by the dynamic predicate:

```cpp
vector_s32 vreg_zero;
vbr(vreg_zero, 0);
// ...
vabs(vreg_b32, vreg_b32, preg);
vsel((vector_s32 &)vreg_b32, (vector_s32 &)vreg_b32, vreg_zero, preg);
vcmax(vreg_max_0, vreg_b32, preg_lower32);
vcmax(vreg_max_1, vreg_b32, preg_upper32);
```

`vsel(dst, src_true, src_false, preg)` selects `src_true` for active lanes and `src_false` (zero) for inactive lanes. After this, all inactive lanes are guaranteed to be zero, which won't affect the max reduction.

### Why Not Just Use Dynamic Preg for vcmax?

`vcmax` performs a cross-lane reduction to find the maximum within a group of lanes. Its predicate determines which **output slots** are written, not which **input lanes** participate. The reduction always operates on the full register. To exclude lanes from the reduction, their **values** must be set to a safe value (zero for abs-max, since abs values are non-negative).

### CalcQuantizedFP8Values: Dynamic Preg for Tail Stores

A related issue: `CalcQuantizedFP8Values` (non-unrolled FP32 path) used `preg_ALL` for `vcvt` (FP32→FP8) and `vsts` (PK4_B32 store). For the tail iteration, this processes and stores 64 elements including garbage. The fix: use the dynamic `preg` from `CreatePredicate<float>(elem_count)` for both operations.

```cpp
MaskReg preg = CreatePredicate<float>(elem_count);
vcvt((vector_f8e4m3 &)vb8_out, (vector_f32 &)vb32_out, preg, ROUND_R, RS_ENABLE, PART_P0);
vsts((vector_u8 &)vb8_out, (__ubuf__ uint8_t *)dstPtr, i * elementsPerRepeat, PK4_B32, preg);
```

### When This Bug Is Invisible

When `total_elements % 64 == 0`, every iteration processes exactly 64 elements and the predicate covers all lanes. No garbage in inactive lanes. This is why 32×32 (1024 elements), 64×128 (8192), and 128×128 (16384) all passed while 15×32 (480 elements, 480%64=32) would have failed.

### Hybrid Dispatch for Large Non-256-Aligned Sizes

For sizes > 1024 where `total % 256 != 0`, the dispatch uses a hybrid approach:
1. Process the 256-aligned bulk with the optimized path (`AbsReduceMax_f32_opt` or `_largesizes`)
2. Process the remaining tail (< 256 elements) with `AbsReduceMax_Naive` (which has the vsel fix)

```cpp
uint32_t aligned_total = (total_elements_count / 256) * 256;
uint32_t tail_total = total_elements_count - aligned_total;
if (aligned_total > 0)
    AbsReduceMax_f32_opt(srcPtr, maxPtr, ...);
if (tail_total > 0)
    AbsReduceMax_Naive(srcPtr + aligned_total, maxPtr + aligned_groups, tail_total, ...);
```

The optimized path can only handle 256-aligned counts, so the tail must go through the naive path. The group maxes are stored contiguously: the opt path fills slots 0..aligned_groups-1, and the naive path fills slots aligned_groups..numGroups-1.
