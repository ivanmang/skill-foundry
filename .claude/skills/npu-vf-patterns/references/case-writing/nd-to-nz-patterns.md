# ND → NZ Format Conversion Patterns (VSSTB / NZ+1)

How to convert data from ND (row-major) layout in UB to NZ (block-transposed) layout
for L1 ingestion by the Cube unit, using the `vsstb` (block-strided store) instruction.
Covers the critical NZ+1 bank-conflict avoidance optimization.

> **Prerequisites**: Read before this document:
> - [A5 Core Architecture](../architecture/a5-core.md) — UB bank structure
> - [Instruction Families](instruction-families.md) — store instruction reference
> - [Store Dist Modes](store-dist-modes.md) — store distribution modes
> - [NZ Format and Tile Slicing](../pto-isa/architecture/nz-format-and-tile-slicing.md) — L1 NZ format
> - [VF Fusion Guide](vf-fusion-guide.md) — when hand-fusing TMOV ND→NZ

---

## 1. What is ND → NZ Conversion?

**ND (Normal/Dense)** is row-major: data[row][col] is contiguous along columns.
**NZ** is block-transposed: the matrix is divided into 32-byte blocks, and the blocks
are arranged column-major (transposed) while data within each block stays row-major.

### Block Decomposition

A **block** in UB is 32 bytes. For FP16 (2 bytes/element), 1 block = 16 elements.
For FP32 (4 bytes/element), 1 block = 8 elements.

**Example: [128, 128] FP16 matrix**

```
ND layout (row-major, in blocks):
  Each row = 128 elements = 128 × 2B = 256B = 8 blocks
  Matrix = [128 rows, 8 block-columns] = 128 × 8 blocks

NZ layout (block-transposed):
  Transpose the block grid: [8 block-columns, 128 rows] 
  i.e., all 128 blocks from column 0 are stored first,
  then all 128 blocks from column 1, etc.
  
  Physical layout: [8, 128] blocks
  
ND blocks:                      NZ blocks:
  row0: [B0,0  B0,1  ... B0,7]    col0: [B0,0  B1,0  ... B127,0]
  row1: [B1,0  B1,1  ... B1,7]    col1: [B0,1  B1,1  ... B127,1]
  ...                               ...
  row127:[B127,0 ... B127,7]       col7: [B0,7  B1,7  ... B127,7]
```

The data **within** each 32-byte block is unchanged — only the block arrangement
in memory is transposed. This is what the Cube's fractal (16×16) access pattern expects.

---

## 2. VSSTB Instruction

`vsstb` is the **block-strided store** instruction that writes 32-byte blocks from a
vector register to UB with configurable block stride and repeat stride.

### Parameters

| Parameter | Description | Unit |
|-----------|-------------|------|
| `vreg` | Source vector register (256 bytes = 8 blocks of 32B) | — |
| `ptr` | Output UB pointer | bytes |
| `block_stride` | Distance between consecutive blocks in output | blocks (32B units) |
| `repeat_stride` | Post-update increment to output pointer | blocks (32B units) |
| `preg` | Predicate — controls which blocks are written | per-block granularity |
| `POST_UPDATE` | Whether to auto-advance ptr by repeat_stride | flag |

### Semantics

```
For block b in [0, blocks_per_VL):        // blocks_per_VL = 8 for 256B VL
    if preg[b]:
        UB[ptr + b * block_stride * 32] = vreg[b * 32 : (b+1) * 32]
if POST_UPDATE:
    ptr += repeat_stride * 32
```

### Key Insight for ND→NZ

In ND layout, one VL (256B) contains one full row = 8 blocks from the same row.
In NZ layout, these 8 blocks should be scattered to 8 different column groups,
each `num_rows * 32B` apart. Thus:

```
block_stride = num_rows    (in blocks: each column group is num_rows blocks apart)
repeat_stride = 1          (advance by 1 block = next row's position within column group)
```

---

## 3. The Bank Conflict Problem

### UB Bank Structure (A5)

From [A5 Core Architecture](../architecture/a5-core.md):
- UB size: 256 KB
- **16 banks total** (8 bank groups × 2 banks each)
- **32-byte line** per bank
- Bank selection: `bank_index = (address / 32) % 16`

### Why Naive ND→NZ Causes Bank Conflicts

**Example: [128, 128] FP16 with naive NZ (no +1)**

Each row is 256B = 8 blocks. The NZ output has 128 rows per column group.
So `block_stride = 128` (blocks).

When `vsstb` writes one VL (8 blocks), the 8 destination addresses are:

```
Block 0: ptr + 0 * 128 * 32 = ptr + 0
Block 1: ptr + 1 * 128 * 32 = ptr + 4096
Block 2: ptr + 2 * 128 * 32 = ptr + 8192
Block 3: ptr + 3 * 128 * 32 = ptr + 12288
Block 4: ptr + 4 * 128 * 32 = ptr + 16384
Block 5: ptr + 5 * 128 * 32 = ptr + 20480
Block 6: ptr + 6 * 128 * 32 = ptr + 24576
Block 7: ptr + 7 * 128 * 32 = ptr + 28672
```

Bank index for block `b`:
```
bank(b) = ((ptr + b * 128 * 32) / 32) % 16
        = ((ptr/32) + b * 128) % 16
        = ((ptr/32) % 16 + (b * 128) % 16) % 16
```

Since `128 % 16 = 0`:
```
bank(b) = (ptr/32) % 16    for ALL b ∈ [0,7]
```

**All 8 blocks hit the SAME bank.** This is the worst case — 8 bank conflicts
per `vsstb` instruction, serializing the 8-block write into 8 sequential cycles.

### General Proof

For a matrix with `R` rows and `C` columns in dtype `T`:
- Blocks per row: `BPR = ceil(C * sizeof(T) / 32)`
- Block stride: `R` blocks (for NZ output)
- Bank for block `b`: `bank(b) = ((base/32) + b * R) % 16`

Bank conflict occurs when `b1 * R ≡ b2 * R (mod 16)` for `b1 ≠ b2`.
This simplifies to `(b1 - b2) * R ≡ 0 (mod 16)`.

If `R` is a multiple of 16 (e.g., R=128, R=64, R=256 — common tile sizes),
then `(b1 - b2) * R ≡ 0 (mod 16)` for ALL `b1, b2`. **Every block pair conflicts.**

If `R` is a multiple of 2 but not 16 (e.g., R=18, R=34), then `gcd(R, 16) = 2`,
and conflicts occur when `(b1 - b2)` is a multiple of `16/gcd(R,16) = 8`.
For 8 blocks (b ∈ [0,7]), at most 1 conflict pair — much better.

---

## 4. NZ+1: The Bank Conflict Solution

### The +1 Trick

Instead of allocating the NZ output as `[BPR, R]` blocks, allocate it as
`[BPR, R+1]` blocks. This adds one extra "phantom" row of padding per column
group. The block stride becomes `R + 1` instead of `R`.

**Physical layout**: `[BPR, R+1]` blocks = `BPR × (R+1) × 32` bytes.

### Mathematical Proof

With NZ+1, `block_stride = R + 1`. Bank for block `b`:
```
bank(b) = ((base/32) + b * (R + 1)) % 16
```

Bank conflict between blocks `b1` and `b2` requires:
```
(b1 - b2) * (R + 1) ≡ 0 (mod 16)
```

**Case R = 128 (common tile size):**
```
R + 1 = 129
gcd(129, 16) = 1    (129 = 8 × 16 + 1, so 129 is coprime with 16)
```

Since `gcd(R+1, 16) = 1`, the equation `(b1 - b2) * 129 ≡ 0 (mod 16)` requires
`(b1 - b2) ≡ 0 (mod 16)`. For blocks `b ∈ [0, 7]`, `|b1 - b2| ≤ 7 < 16`.

**Zero bank conflicts.** All 8 blocks map to different banks.

**Verification for R=128:**
```
block_stride = 129
bank(b) = ((base/32) + b * 129) % 16

b=0: (base/32 + 0)   % 16 = (base/32)      % 16
b=1: (base/32 + 129)  % 16 = (base/32 + 1)  % 16    (129 mod 16 = 1)
b=2: (base/32 + 258)  % 16 = (base/32 + 2)  % 16    (258 mod 16 = 2)
b=3: (base/32 + 387)  % 16 = (base/32 + 3)  % 16
b=4: (base/32 + 516)  % 16 = (base/32 + 4)  % 16
b=5: (base/32 + 645)  % 16 = (base/32 + 5)  % 16
b=6: (base/32 + 774)  % 16 = (base/32 + 6)  % 16
b=7: (base/32 + 903)  % 16 = (base/32 + 7)  % 16
```

All 8 bank indices are distinct (consecutive modulo 16). **Perfect bank distribution.**

**General rule**: NZ+1 eliminates bank conflicts whenever `gcd(R+1, 16) = 1`, which
holds for any R where `R+1` is odd (i.e., R is even — which covers all power-of-2
tile sizes: 64, 128, 256, 512).

### Memory Overhead

The +1 row costs `BPR × 32` extra bytes per column group. For [128, 128] FP16:
- Without NZ+1: `8 × 128 × 32 = 32,768` bytes
- With NZ+1: `8 × 129 × 32 = 33,024` bytes
- Overhead: 256 bytes (0.8%) — negligible

---

## 4.5 Formal Statement: The ND→NZ Bank-Conflict Problem

Below is the formal model. Use it as the contract every ND→NZ pattern must satisfy
before being written into a fused kernel.

### Inputs / parameters

Let
- `R` ≜ logical row count of the ND source (the dimension that becomes the *inner*
  axis of NZ — i.e. the dimension that is strided over inside each NZ column group).
- `C` ≜ logical column count of the ND source (the dimension that becomes the *outer*
  block-grid axis of NZ).
- `T` ≜ element type (`sizeof(T)` in bytes).
- `BPR = ⌈C · sizeof(T) / 32⌉` ≜ blocks per row in ND. By contract `BPR ≤ 8`
  (one VL = 256B = 8 blocks of 32B), otherwise the row must be split.
- `base` ≜ UB byte address of the destination NZ tile (assumed 32-B aligned, so
  `base ≡ 0 (mod 32)`).
- `S` ≜ `block_stride` parameter passed to `vsstb`, in **32-B-block units**.
  Naïve NZ uses `S = R`; NZ+1 uses `S = R + 1`.

### UB bank model

A5 UB has **16 banks** (8 bank groups × 2 banks), 32-B line each. The bank index of
a 32-B-aligned address `addr` is

<p align="center">
<img src="https://latex.codecogs.com/svg.image?\dpi{120}\bg{white}\text{bank}(\text{addr})\;=\;\left\lfloor\dfrac{\text{addr}}{32}\right\rfloor\bmod%2016" alt="bank(addr) = floor(addr/32) mod 16" />
</p>

```latex
% LaTeX source (for re-rendering if the image fails):
\text{bank}(\text{addr}) \;=\; \left\lfloor \dfrac{\text{addr}}{32} \right\rfloor \bmod 16
```

A single `vsstb` issues up to 8 block-writes in one cycle. **Two block-writes in the
same cycle hitting the same bank cost 1 extra cycle each** (= the conflict cost).

### Address formula inside one vsstb

For an enabled block `b ∈ [0, B)` (where `B ≤ 8` is the number of active blocks),
the destination 32-B-aligned address is

<p align="center">
<img src="https://latex.codecogs.com/svg.image?\dpi{120}\bg{white}\text{addr}(b)\;=\;\text{base}+b\cdot%20S\cdot%2032\quad\Rightarrow\quad\text{bank}(b)\;=\;\left(\dfrac{\text{base}}{32}+b\cdot%20S\right)\bmod%2016" alt="addr(b) = base + b·S·32   ⇒   bank(b) = (base/32 + b·S) mod 16" />
</p>

```latex
\text{addr}(b) \;=\; \text{base} + b \cdot S \cdot 32
\quad\Rightarrow\quad
\text{bank}(b) \;=\; \left(\dfrac{\text{base}}{32} + b \cdot S\right) \bmod 16
```

### Theorem 1 (Naïve NZ — full conflict)

If `R` is a multiple of 16, then for `S = R`,

<p align="center">
<img src="https://latex.codecogs.com/svg.image?\dpi{120}\bg{white}\forall\,b_1,b_2\in[0,B):\quad\text{bank}(b_1)=\text{bank}(b_2)" alt="∀ b1, b2 ∈ [0,B):  bank(b1) = bank(b2)" />
</p>

```latex
\forall\,b_1,b_2 \in [0,B):\quad \text{bank}(b_1) = \text{bank}(b_2)
```

**Proof.** `b · R ≡ 0 (mod 16)` for every `b`, since `16 | R`. All blocks land in the
same bank.

**Consequence.** For all tile sizes `R ∈ {16, 32, 64, 128, 256, 512, …}` (every
power-of-2 ≥ 16 — the entire practical range), naïve NZ writes serialize all `B`
block-stores into `B` sequential bank cycles instead of 1.

### Theorem 2 (NZ+1 — zero conflict for typical R)

If `gcd(S, 16) = 1`, then `b ↦ bank(b)` is **injective** for `b ∈ [0, 16)`. In
particular, since `B ≤ 8 < 16`, **NZ+1 has zero bank conflicts** whenever
`gcd(R + 1, 16) = 1`.

<p align="center">
<img src="https://latex.codecogs.com/svg.image?\dpi{120}\bg{white}\gcd(S,16)=1\;\;\Longrightarrow\;\;\forall\,b_1\neq%20b_2\in[0,16):\;\text{bank}(b_1)\neq\text{bank}(b_2)" alt="gcd(S,16)=1 ⇒ bank function injective on [0,16)" />
</p>

**Proof.**
<p align="center">
<img src="https://latex.codecogs.com/svg.image?\dpi{120}\bg{white}\text{bank}(b_1)=\text{bank}(b_2)\;\Leftrightarrow\;(b_1-b_2)\cdot%20S\equiv%200\;(\bmod\,16)\;\Leftrightarrow\;(b_1-b_2)\equiv%200\;\left(\bmod\,\dfrac{16}{\gcd(S,16)}\right)" alt="bank(b1)=bank(b2) ⇔ (b1-b2)·S ≡ 0 mod 16 ⇔ (b1-b2) ≡ 0 mod 16/gcd(S,16)" />
</p>

With `gcd(S, 16) = 1` this reduces to `(b_1 − b_2) ≡ 0 (mod 16)`, which for
`b_1, b_2 ∈ [0, 16)` forces `b_1 = b_2`. ∎

**Sufficient condition for NZ+1.** `R + 1` is **odd** (i.e. `R` is even) is sufficient,
because `16 = 2^4` and any odd number is coprime with 16. **Every even `R` works.**
This covers all power-of-2 tile sizes (64, 128, 256, 512, …).

### Theorem 3 (When NZ+1 still leaves conflicts)

If `R + 1` is divisible by 2 but `gcd(R + 1, 16) = g > 1`, then bank collisions
recur every `16/g` blocks:

<p align="center">
<img src="https://latex.codecogs.com/svg.image?\dpi{120}\bg{white}\#\{\text{conflicts%20per%20vsstb}\}\;=\;\binom{B}{2}\cdot\mathbb{1}[\,16/g\;\le\;B-1\,]\;+\;\dots" alt="conflict count grows with B and shrinks with 16/g" />
</p>

Concretely:
- `R + 1` divisible by 2 but not 4 → `g = 2` → collisions every 8 blocks. For
  `B ≤ 8` this means at most one collision pair: tolerable.
- `R + 1` divisible by 4 but not 8 → `g = 4` → collisions every 4 blocks.
- `R + 1` divisible by 8 → `g ∈ {8,16}` → severe (or full) collisions.

**Practical rule of thumb.** If your `R` is odd (so `R+1` is even), do **not** use
"+1" — use "+2" or any odd stride coprime with 16. The general principle is
"choose any stride coprime with 16".

### Required NZ-buffer allocation

The destination tile must be **physically** allocated with the padded stride. For
NZ+1 in PTO this is `CompactMode::RowPlusOne` on the `Tile<>` template (see
[NZ Format and Tile Slicing §4](../pto-isa/architecture/nz-format-and-tile-slicing.md)).
For a hand-fused kernel that bypasses the PTO compiler, allocate
`BPR × (R + 1) × 32` bytes (or `BPR × (R + k) × 32` for any odd `k` if you chose
a different stride). Failing to allocate the padding **does not corrupt data** (the
consumer reads with the same stride), but missing the allocation breaks the
TINSERT pattern that consumes the tile.

### Pre-flight checklist (before writing any vsstb)

Before emitting a `vsstb` for ND→NZ:

1. Compute `BPR = ⌈C · sizeof(T) / 32⌉`. Require `BPR ≤ 8`.
2. Decide `S`. Default to `S = R + 1`; verify `gcd(S, 16) = 1`. If not, bump until
   coprime.
3. Verify the destination tile is allocated for stride `S` (not `R`).
4. If `BPR < 8`, prepare a per-block predicate (see §5) and account for the
   partial-VL bandwidth cost (see §4.6).
5. Verify the source ND tile pointer is 32-B aligned (loads use NORM).
6. Confirm the loop iteration count and `repeat_stride` are in **block** units, not
   bytes — `repeat_stride = 1` (block) means "advance to the next row's slot in the
   same column group".

---

## 4.6 VSSTB Bandwidth: Partial-Predicate Cost

`vsstb` posts up to 8 block-stores per instruction, but the **store port itself
remains 1 store/cycle** (LSU SHQ→STU). The store port is committed for one cycle
per vsstb regardless of how many predicate blocks are active.

### Per-issue throughput

| Active blocks per vsstb (after predicate mask) | Throughput (blocks/cycle) | Store-port occupancy |
|---|:---:|:---:|
| 8 (full VL — `BPR = 8`) | 8 | 1 cyc/vsstb |
| 4 (half VL — `BPR = 4`) | 4 | 1 cyc/vsstb |
| 2 (quarter VL — `BPR = 2`) | 2 | 1 cyc/vsstb |
| 1 (single block — `BPR = 1`) | 1 | 1 cyc/vsstb |

> **The key cost.** Each `vsstb` consumes one full store-port cycle even when most
> predicate slots are masked off. Halving `BPR` halves the effective ND→NZ
> bandwidth.

### Worked example — [128, 64] FP16 vs [128, 128] FP16

For tile `R = 128`, both layouts need `R = 128` `vsstb` instructions (one per row).
But the bandwidth differs:

| Tile | `BPR` | Bytes per vsstb | Total bytes | vsstb count | Store-port cycles | Effective BW |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| [128,128] FP16 | 8 | 256 | 32,768 | 128 | 128 | **256 B/cyc** (peak) |
| [128, 64] FP16 | 4 | 128 | 16,384 | 128 | 128 | **128 B/cyc** (half-peak) |
| [128, 32] FP16 | 2 |  64 |  8,192 | 128 | 128 | **64 B/cyc** (quarter-peak) |

For `BPR < 8`, the store port is the bottleneck and is half-idle for the masked
lanes. There are **two known mitigations**:

1. **Pair two half-VL rows into one full-VL vsstb.** If you can lay out the
   destination so two consecutive rows of an NZ column-group can be written from
   one full-VL register with `block_stride = 1` (each row's blocks adjacent), one
   vsstb covers two rows. This needs careful pointer math and a re-derivation of
   the conflict theorem with the new `S`.
2. **Use the partially-active vsstb but issue useful EXU work in the same cycle.**
   The store port is busy but EXQ0/EXQ1 remain free during the vsstb dispatch
   window. Pair the half-VL vsstb with a vmuls/vexpdif/vmax that has no RAW
   dependency on the vsstb data.

### Open question — exact partial-preg latency

> **TODO (measured cost).** The store-port-cycle accounting above assumes the
> partial-vsstb is "as fast as a full vsstb at 1 cycle". Empirically there are
> reports that partial-preg vsstb adds **extra LSU cycles** for SHQ housekeeping
> (the deactivated lanes still occupy SHQ slots). This needs a dedicated
> microbenchmark before quoting a precise number. Until measured, plan for `1 cyc/vsstb` as a
> lower bound and treat any observed excess as additional store-port cost.

---

## 4.7 Half-Density Trap: `vcvt PART_EVEN/ODD` → `vsstb`

When the producer of the data being scattered is a **narrowing `vcvt`** (e.g.
FP32 → FP16, INT32 → INT16, FP16 → INT8), the converted result occupies only
*half the lanes* of the destination vreg — the lanes selected by the
`PART_EVEN` (or `PART_ODD`) qualifier. The other lanes are written as zero.

**Why this matters for `vsstb`.** `vsts` accepts a `PK_B32` / `PK_B16` mode
that compresses the sparse vreg on the store path. **`vsstb` has no PK mode.**
A naive forward of a `PART_EVEN`-output vreg into `vsstb` writes the zero gaps
to UB, halving the effective data density of the NZ+1 tile.

**Mandatory packing step**: insert a `vdintlv` between the `vcvt` and the
`vsstb` to compact the active lanes into the contiguous lower half of the
output vreg:

```cpp
// FP32 → FP16, sparse: 64 valid halves in even lanes, zeros in odd lanes.
vcvt(v_h, v_f32, preg_b16, ROUND_A, RS_DISABLE, PART_EVEN);

// Pack: v_pack[0..63] = even lanes of v_h (= the 64 valid halves).
// v_pack[64..127] = even lanes of in1 (we pass v_h again; a harmless
//                   duplicate that the next vsstb predicate masks off).
// v_garbage_sink   = odd lanes (= zeros — ignored).
vector_f16 v_pack, v_garbage_sink;
vdintlv(v_pack, v_garbage_sink, v_h, v_h);

// Scatter the 4 valid blocks of v_pack (64 halves = 128 B = 4 blocks) to NZ+1.
vsstb((vector_u16 &)v_pack, dst_ptr, cfgVsstb, preg_4blk, POST_UPDATE);
```

### Why `vdintlv(v_pack, _, v_h, v_h)` packs correctly

`vdintlv(out0, out1, in0, in1)` is a 256-half deinterleave of the concatenation
`in0 || in1`:

```
concat = [in0[0], in0[1], …, in0[127],  in1[0], in1[1], …, in1[127]]
out0   = concat[0::2]   # even indices  ⇒ 128 halves
out1   = concat[1::2]   # odd  indices  ⇒ 128 halves
```

With `vcvt PART_EVEN`-sparse `v_h` (data in `v_h[0::2]`, zeros in `v_h[1::2]`):

- `out0[0..63]`   = `v_h[0::2][0..63]`    = `[h0, h1, …, h63]` ⇐ **packed!**
- `out0[64..127]` = even lanes of `in1` = duplicate (mask off with predicate)
- `out1`          = odd lanes of both = `[0, 0, …, 0]` (garbage sink)

### Cost & bottleneck

`vdintlv` runs on the **SLIDE** functional unit (throughput depends on the
specific op variant; typically 1/cyc for the f16-pack case). One extra issue
per row.

The new producer→consumer pair `vdintlv → vsstb` introduces a RAW hazard that
surfaces in PMU as:

- `c_cycle_phy_vreg_stall` — packing vreg live across the SLIDE→LSU handoff
- `c_cycle_shq_st_src_not_ready_all` — store queue waits on `v_pack` to retire
- `c_cycle_idu_not_disp.vec_stall` — IDU sees the chain as a stall barrier

In a typical fused softmax + NZ-store loop processing 128 rows, all three
counters land around 60–70 % of the VF window if you don't hide the latency
with inner-loop unroll. **Mitigation**: issue 2–4 rows per inner iter so
`vdintlv` of row `r+1` overlaps with `vsstb` of row `r` (the SLIDE and LSU
pipes are independent).

### Worked example

See [FA4 FP16 DN Softmax Opus Fusion §5.3–5.4](../performance/case-studies/fa4-fp16-dn-softmax-opus-fusion.md)
for a complete bug-find → fix → measured-impact walkthrough (8,192 zero halves
out of 16,384 reduced to 0; max-diff 10.15 → 1.21e-4).

---

## 5. Smaller Tiles: Predicate-Based VSSTB

When the row width is less than a full VL (e.g., [128, 64] FP16 → 4 blocks/row instead
of 8), each `vsstb` must only write the valid blocks. Use a predicate to mask out the
unused blocks.

**Example: [128, 64] FP16**

```
Blocks per row: 64 × 2B / 32 = 4 blocks
VL = 256B = 8 blocks → only lower 4 blocks are valid

NZ+1 output: [4 column-groups, 129 rows] blocks

Predicate: preg = pset_b32(PAT_VL128)  // lower 128B = 4 blocks active
Block stride: 129 (blocks)
Repeat stride: 1 (block)
```

```cpp
// Each vsstb stores 1 row's worth of blocks into NZ+1 layout
vector_bool preg_half = pset_b32(PAT_VL128);  // 4 blocks active
for (uint16_t row = 0; row < 128; ++row) {
    vlds(vreg, nd_src, cols_b32, NORM, POST_UPDATE);
    vsstb(vreg, nz_dst, /*blk_stride=*/129, /*rep_stride=*/1,
           preg_half, POST_UPDATE);
}
```

**Bank analysis for [128, 64] with NZ+1:**
```
block_stride = 129
4 active blocks: b ∈ {0, 1, 2, 3}
bank(b) = (base/32 + b * 129) % 16 = (base/32 + b) % 16  (since 129 mod 16 = 1)
→ Banks: {base/32, base/32+1, base/32+2, base/32+3} mod 16
→ All distinct. Zero conflicts.
```

Without NZ+1 (block_stride = 128):
```
bank(b) = (base/32 + b * 128) % 16 = base/32 % 16  (since 128 mod 16 = 0)
→ All 4 blocks hit same bank. 4 conflicts per store.
```

---

## 6. Hand-Fused ND→NZ Implementation

For VF fusion, you may need to hand-fuse the TMOV ND→NZ conversion. This involves
replacing the PTO `TMOV` macro with explicit `vlds` + `vsstb` sequences.

### Basic Pattern (Full VL Width)

```cpp
__VEC_SCOPE__ {
    constexpr uint16_t rows = 128;
    constexpr uint16_t blk_stride = rows + 1;  // NZ+1
    constexpr uint16_t rep_stride = 1;
    vector_bool preg_all = pset_b32(PAT_ALL);
    
    __ubuf__ half *nd_ptr = nd_base;
    __ubuf__ half *nz_ptr = nz_base;
    
    for (uint16_t r = 0; r < rows; ++r) {
        RegTensor<half> vreg;
        vlds(vreg, nd_ptr, elemPerVL, NORM, POST_UPDATE);
        vsstb(vreg, nz_ptr, blk_stride, rep_stride, preg_all, POST_UPDATE);
    }
}
```

### Optimized: Dual-Row Interleaved Loading

To hide load latency (~9 cycles), interleave loads from two different positions:

```cpp
__VEC_SCOPE__ {
    constexpr uint16_t rows = 128;
    constexpr uint16_t half_rows = rows / 2;
    constexpr uint16_t blk_stride = rows + 1;  // NZ+1
    vector_bool preg_all = pset_b32(PAT_ALL);
    
    __ubuf__ half *nd_lo = nd_base;                        // rows 0..63
    __ubuf__ half *nd_hi = nd_base + half_rows * cols;     // rows 64..127
    __ubuf__ half *nz_lo = nz_base;                        // NZ slot for row 0
    __ubuf__ half *nz_hi = nz_base + half_rows * 32;       // NZ slot for row 64
    
    for (uint16_t r = 0; r < half_rows; ++r) {
        RegTensor<half> v_lo, v_hi;
        
        // Load from two different rows — independent, can pipeline
        vlds(v_lo, nd_lo, elemPerVL, NORM, POST_UPDATE);   // LSU
        vlds(v_hi, nd_hi, elemPerVL, NORM, POST_UPDATE);   // LSU (pipeline)
        
        // Store both to NZ+1 layout
        vsstb(v_lo, nz_lo, blk_stride, 1, preg_all, POST_UPDATE);
        vsstb(v_hi, nz_hi, blk_stride, 1, preg_all, POST_UPDATE);
    }
}
```

This approach exploits the 2-load-per-cycle capability of the LSU while the vsstb
writes are serialized at 1-store-per-cycle.

---

## 7. PTO-Level Usage (TMOV with RowPlusOne)

At the PTO tile-macro level, ND→NZ+1 is expressed via `CompactMode::RowPlusOne`:

```cpp
using NZTile = Tile<TileType::Vec, half,
                    Vec_S0 + 1, Cube_S1,           // +1 physical row
                    BLayout::ColMajor,
                    Vec_S0, Cube_S1,                // logical size unchanged
                    SLayout::RowMajor, 512,
                    PadValue::Null,
                    CompactMode::RowPlusOne>;

NZTile nzBuffer;
TASSIGN(nzBuffer, nzBufOffset);
TMOV(nzBuffer, ndSourceTile);  // compiler generates vlds + vsstb with +1 stride
```

The compiler lowers `TMOV(nzDst, ndSrc)` with `RowPlusOne` to:
```
vlds + vsstb (block_stride = rows + 1)
```

Without `RowPlusOne`, it generates `block_stride = rows`, causing severe bank conflicts.
See [NZ Format and Tile Slicing](../pto-isa/architecture/nz-format-and-tile-slicing.md) §4.1.

---

## Related Documents

→ [NZ Format and Tile Slicing](../pto-isa/architecture/nz-format-and-tile-slicing.md) — complete NZ format reference
→ [A5 Core Architecture](../architecture/a5-core.md) — UB bank structure (16 banks, 32B line)
→ [Store Dist Modes](store-dist-modes.md) — all VST distribution modes
→ [POST_UPDATE Tradeoffs](post-update-and-fusion-tradeoffs.md) — pointer auto-increment
→ [VF Fusion Guide](vf-fusion-guide.md) — when to hand-fuse TMOV for VF fusion
→ [ISA Mapping](../pto-isa/debug/isa_mapping/pto_isa_a5_mapping.md) — TMOV ND→NZ lowering
