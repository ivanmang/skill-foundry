# TQUANT MXFP8 DN — Axis-0 Grouped Quantization and DN→ZZ Transformation

> **Branch**: `tquant_dn` (from `tmov_zz`).
> This document formalizes the mathematical transformation from DN (axis-0-grouped)
> E8M0 exponents to the Cube Unit's ZZ scale format, analogous to the ND→ZZ
> formalization in `tquant-mxfp8.md`. It proves that naive application of the
> existing ND→ZZ gather to DN-ordered E8M0 is incorrect in the general case,
> derives the correct DN→ZZ permutation (a direct gather equal to transpose⊕ND→ZZ
> but executable in one pass), and analyzes the vshls+vor packing as a
> size-specific instance of that transpose.
>
> **CORRECTION NOTE (verified against hardware logs, 2026-06-25).** Earlier
> drafts of this document assumed DN meant *ColumnMajor storage* and that the
> cube consumes a "DN-packed" scale that "bypasses ZZ." Both premises are wrong.
> "DN" denotes **MX grouping along axis 0 only**; all tiles (data and exponent)
> remain **RowMajor** in storage. The cube-verified path (FA `dnquant-fused`,
> FIFO_MODE=1, `o_out status: OK`, err count 0) loads **FP8 data into L0A/L0B as
> the NZ fractal** (`LOAD_2Dv2 Dtype:B8`) and **E8M0 scale into L0AMX/L0BMX as the
> ZZ fractal** (`LOAD_MX_2Dv2 Dtype:B16`), paired by `MMAD_MX`. The working recipe
> is therefore: emit RowMajor ND FP8 data → stock `ND→NZ`; transpose the
> `M̂×N` exponent to `N×M̂` → stock `ND→ZZ`. The vshls+vor byte-pack in the fused
> macro is, for `M̂=4, N=64`, *mathematically identical to that transpose*
> (`mem[c·4+g]=E_DN[g][c] ≡ Eᵀ[c][g]`) — which is precisely why it passed at that
> one size and silently corrupts at others. The general solution is the direct
> DN→ZZ gather derived in §5, which equals transpose⊕ND→ZZ but runs in one pass.

---

## 1. Problem Statement

TQUANT in ND (row-major) mode produces two outputs:

1. **FP8 e4m3 mantissas** in ND layout → converted to NZ via `TMOV(fp8NZ, fp8)`
2. **E8M0 shared exponents** in ND layout → converted to ZZ via `TMOV(e8Zz, e8, tmp)`

The ND→ZZ transformation for E8M0 is well-defined and formally proven in
`tquant-mxfp8.md` §5.2–§6. This document addresses the **DN (column-major) mode**
where data is stored in DN layout and MX groups of 32 span the column-contiguous
direction.

**Key question:** Can the same ND→ZZ gather indices be applied to DN-ordered E8M0
exponents? The answer is **no** — not in general, and not without proof that a
specific intermediate transformation (vshls+vor) makes it valid.

---

## 2. Mathematical Preliminaries

### 2.1 Data Layout Notation

Throughout this document, we use the following conventions:

- $X \in \mathbb{R}^{M \times N}$: data tile with $M$ rows and $N$ columns
- $G = 32$: MX group size
- $\hat{M} = \lceil M/32 \rceil$: number of row-groups
- $\Gamma_P = N/32$: number of column-groups (assume $N \bmod 32 = 0$)
- $e_g$: E8M0 shared exponent for group $g$

### 2.2 ND (Row-Major) Group Assignment

In ND storage, element $(r, c)$ has linear position:
$$l_{ND}(r,c) = rN + c$$

The group assignment for ND-ordered data:
$$g_{ND}(r, c) = r\Gamma_P + \lfloor c/32 \rfloor$$

E8M0 forms a 2D array $E_{ND}$ of shape $M \times \Gamma_P$:
$$E_{ND}[r][p] = e_{g_{ND}(r, 32p)} \quad \text{for } r \in [0,M),\ p \in [0,\Gamma_P)$$

### 2.3 DN (Column-Major) Group Assignment

In DN storage, element $(r, c)$ has linear position:
$$l_{DN}(r,c) = cM + r$$

The group assignment for DN-ordered data (assuming $M \bmod 32 = 0$):
$$g_{DN}(r, c) = \left\lfloor \frac{cM + r}{32} \right\rfloor = c\hat{M} + \left\lfloor \frac{r}{32} \right\rfloor$$

E8M0 forms a 2D array $E_{DN}$ of shape $\hat{M} \times N$:
$$E_{DN}[\hat{r}][c] = e_{g_{DN}(32\hat{r}, c)} \quad \text{for } \hat{r} \in [0,\hat{M}),\ c \in [0,N)$$

Note the **fundamental asymmetry**: $E_{ND}$ has dimensions $M \times \Gamma_P$ while
$E_{DN}$ has dimensions $\hat{M} \times N$. These are completely different shapes
and different element orderings.

---

## 3. ND→ZZ Review

### 3.1 Definition (ZZ Permutation for ND)

For ND-ordered E8M0 of shape $M \times \Gamma_P$:

$$\text{ZZ}_\text{ND}: E_{ND}[r][p] \mapsto E_{ZZ}[r_b, p, q, \delta]$$

where:
- $R_b = M/16$: number of 16-row blocks
- $P = \Gamma_P / 2 = N/64$: number of column-group pairs
- $r_b = \lfloor r / 16 \rfloor \in [0, R_b)$: 16-row block index
- $q = r \bmod 16 \in [0, 16)$: row-within-block index
- $p = \lfloor p' / 2 \rfloor \in [0, P)$: column-group-pair index (where $p'$ is the original column-group index)
- $\delta = p' \bmod 2 \in \{0, 1\}$: pair index within the pair

Equivalently, in NumPy:
```python
E_ZZ = np.transpose(E_ND.reshape(R_b, 16, P, 2), [0, 2, 1, 3])
```

### 3.2 Gather Index Formula (ND)

For linear output position $j$ in ZZ order:
$$\text{chunk} = \lfloor j / 16 \rfloor,\quad q = j \bmod 16$$
$$r_b = \lfloor \text{chunk} / P \rfloor,\quad p = \text{chunk} \bmod P$$
$$\text{src\_idx}_\text{ND}(j) = 16 r_b \Gamma_P + q \Gamma_P + 2p$$

This is implemented in `GenerateB8IndicesZZToUB` as a two-component index:
$$\text{idx}[j] = \underbrace{q \cdot \Gamma_P}_{\text{base}[q]} + \underbrace{16 r_b \Gamma_P + 2p}_{\text{offset}[r_b, p]}$$

---

## 4. DN→ZZ: The Transformation Problem

### 4.1 Why ND→ZZ Does NOT Apply to DN E8M0

**Claim:** Applying the ND→ZZ gather index formula to a DN-ordered E8M0 tensor
produces incorrect results.

**Proof (by dimension mismatch):**

The ND→ZZ gather operates on a tensor of shape $M \times \Gamma_P$ where
$\Gamma_P = N/32$. It produces output of shape $R_b P \cdot 16 \cdot 2 = M \Gamma_P / 2$
E8M0 values (plus B16 pair grouping).

The DN-ordered E8M0 tensor has shape $\hat{M} \times N$. For $M = 128, N = 128$:
- ND E8M0 shape: $128 \times 4$ (512 elements)
- DN E8M0 shape: $4 \times 128$ (512 elements — same cardinality, but different shape!)

Even though both have 512 elements, the ND→ZZ gather index formula references
positions in an $M \times \Gamma_P$ array ($M = 128$, $\Gamma_P = 4$), while the
DN-ordered array has dimensions $\hat{M} \times N$ ($\hat{M} = 4$, $N = 128$).

Specifically, the ND→ZZ index formula computes:
$$\text{src\_idx}_\text{ND}(j) = 16 r_b \Gamma_P + q \Gamma_P + 2p$$

When $\Gamma_P = 4$ and $M = 128$: $R_b = 8$, $P = 2$, and the maximum index is
$16 \times 7 \times 4 + 15 \times 4 + 2 = 448 + 60 + 2 = 510 < 512$. ✓

But for the DN E8M0 of shape $4 \times 128$: the stride is 128 (columns), not 4.
The ND formula's stride of $\Gamma_P = 4$ selects every 4th element in the flat
array, while the actual stride in DN order is $\hat{M} = 4$ — which **happens to
coincide** for this specific tile size, but does not hold generically.

**Counterexample:** Take $M = 64, N = 640$:
- ND E8M0 shape: $64 \times 20$ (1280 elements)
- DN E8M0 shape: $2 \times 640$ (1280 elements)
- ND→ZZ stride: $\Gamma_P = 20$, $R_b = 4$, $P = 10$
- DN flat stride: $\hat{M} = 2$

$$\text{src\_idx}_\text{ND}(j) = 16 r_b \cdot 20 + q \cdot 20 + 2p$$

Each source index references into a $64 \times 20$ matrix. But $E_{DN}$ viewed as
a flat array has stride $\hat{M} = 2$, so position $16 r_b \cdot 20$ in $E_{DN}$
maps to element $E_{DN}[\hat{r}][c]$ where $\hat{r} = (16 r_b \cdot 20) \bmod 2$
and $c = (16 r_b \cdot 20) / 2$. Since $\hat{M} = 2$, every odd stride position
jumps to the wrong row-group. The ND→ZZ formula is semantically meaningless
when applied to DN-ordered data. $\square$

### 4.2 The vshls+vor Packing as an Intermediate Step

The FA softmax fusion document (`fa-mxfp8-dn-softmax-fusion.md` §9c) describes
a vshls+vor packing that accumulates 4 E8M0 bytes into each B32 lane:

```cpp
for (uint16_t i = 0; i < NUM_CHUNKS; ++i) {
    vshls(vb32_shared_exp, vb32_shared_exp, i * 8, preg, MODE_ZEROING);
    vor(vb32_shared_exp_packed, vb32_shared_exp_packed, vb32_shared_exp, preg);
}
vsts(vb32_shared_exp_packed, expPtr, 0, NORM_B32, preg);
```

Resulting per-B32-lane layout:
$$\text{packed}[v] = e_{g(v,0)} \ | \ e_{g(v,1)}{\ll}8 \ | \ e_{g(v,2)}{\ll}16 \ | \ e_{g(v,3)}{\ll}24$$

where $g(v, i)$ denotes the group index computed in iteration $i$ at lane $v$.

**Critical observation:** The vshls+vor transformation is NOT the ZZ format. It
is a **DN-consistent byte packing** (groups stride along the "fast" dimension
within each lane) that satisfies a *different* hardware contract than ZZ.

The claim in a prior draft that "ND2ZZ should work normally" after vshls+vor is
incorrect for the general case. The vshls+vor packing reorganizes E8M0 values
within each B32 word but does not rearrange them *between* words. ND→ZZ, by
contrast, is a cross-word permutation that gathers elements from across the
entire UB buffer.

### 4.3 Formal Definition: DN Group Topology

**Definition (DN group grid):**

For $M \bmod 32 = 0$, group $g$ for element $(r,c)$ in DN storage satisfies:
$$g = c\hat{M} + \hat{r} \quad\text{where}\quad \hat{r} = \lfloor r/32 \rfloor$$

Inverse: given group $g$ and offset within group $k \in [0,31)$:
$$c = \lfloor g / \hat{M} \rfloor, \quad \hat{r} = g \bmod \hat{M}, \quad r = 32\hat{r} + (k \bmod M - 32c\hat{M}) \bmod 32$$

The E8M0 tensor $E_{DN}$ can be indexed as:
$$E_{DN}[\hat{r}][c] = e_{c\hat{M} + \hat{r}} \quad\text{for }\hat{r} \in [0,\hat{M}),\ c \in [0,N)$$

In flat (column-major) storage: position of $E_{DN}[\hat{r}][c]$ is at offset $c\hat{M} + \hat{r}$.

### 4.4 What the Cube Unit Expects

The Cube Unit's L0A/L0B consume FP8 data and L0AMX/L0BMX consume the E8M0 scale,
paired by fractal byte position inside `MMAD_MX`. **Verified from the A5 sim logs**
of the passing FA `dnquant-fused` kernel (FIFO_MODE=1, `o_out OK`), the per-MMAD
instruction sequence is:

```
LOAD_2Dv2   L1→L0A    Dtype:B8     (FP8 data,   NZ fractal)
LOAD_MX_2Dv2 L1→L0AMX Dtype:B16   (E8M0 scale, ZZ fractal)
LOAD_2Dv2   L1→L0B    Dtype:B8     (FP8 data,   NZ fractal)
LOAD_MX_2Dv2 L1→L0BMX Dtype:B16   (E8M0 scale, ZZ fractal)
MMAD_MX     dtype:E4M3E4M3         (pairs L0A↔L0AMX, L0B↔L0BMX by byte position)
```

**The cube always wants data in NZ and scale in ZZ**, regardless of the quantization
group axis. There is no separate "DN-packed scale" consumption path. The difference
between ND-quantized and DN-quantized inputs is therefore entirely in **how the
RowMajor TQuant output must be permuted to land in those same NZ/ZZ fractals**:

| Quant mode | FP8 data tile (RowMajor out of TQuant) | E8M0 exponent tile (RowMajor out of TQuant) | Transform to feed cube |
|---|---|---|---|
| **ND** (groups on axis 1) | `M×N` | `M×Γ` (`Γ=N/32`) | data: stock `ND→NZ`; exp: stock `ND→ZZ` |
| **DN** (groups on axis 0) | `M×N` | `M̂×N` (`M̂=M/32`) | data: stock `ND→NZ` (data layout is identical to ND case); exp: **`DN→ZZ`** (new — §5) |

Because the DN data tile is RowMajor `M×N` at the same addresses as the ND case,
**`DN→NZ` needs no new function** — the stock `ND→NZ` TMOV is reused unchanged.
The only new transform is `DN→ZZ` on the `M̂×N` exponent tile. (Earlier drafts
claimed DN data was ColMajor and consumed via a "DN-packed scale bypassing ZZ";
the hardware logs disprove this.)

---

## 5. Generalized DN→ZZ Transformation

### 5.1 The Transposition Insight

The relationship between ND and DN E8M0 tensors is a **full transposition**.

**Lemma 1 (ND–DN Transposition):**

$E_{ND}$ has shape $M \times \Gamma_P$ and $E_{DN}$ has shape $\hat{M} \times N$. For
$M \bmod 32 = 0$ (so $\hat{M} = M/32$), and defining $\hat{\Gamma}_P = N/32$:

$$E_{ND}[r][p] = E_{DN}[\lfloor r/32 \rfloor + p \bmod \hat{\Gamma}_P \cdot \hat{M},\ 32 \cdot \lfloor p / \hat{\Gamma}_P \rfloor + \ldots]$$

This is **not** a simple reshape or transpose — the relationship is complex because
the ND grouping (every 32 columns) and DN grouping (every 32 rows) subdivide the
tile differently.

However, for $\hat{M} = 1$ (i.e., $M = 32$, single row-group per column), the
E8M0 tensor simplifies:

$$E_{ND}[r][p] = e_{r\Gamma_P + p} \quad\text{(shape } M \times \Gamma_P\text{)}$$
$$E_{DN}[\hat{r}][c] = e_{c\cdot 1 + 0} = e_c \quad\text{(shape } 1 \times N\text{)}$$

But even this "simple" case requires care: $E_{ND}$ has one exponent per
(row, column-group) pair, while $E_{DN}$ has one exponent per column (since
each column is its own group when $M=32$).

### 5.2 DN→ZZ for the Cube's DN Consumption Contract

The Cube Unit, when consuming DN (ColumnMajor) data, reads E8M0 exponents in a
layout we denote **DN-ZZ**. This layout must satisfy two constraints:

1. **Inner pair structure**: E8M0 bytes are paired orthogonally to the group
   pairing in ZZ but along the **column-contiguous dimension** (which is the
   "fast" axis in DN storage).

2. **16-column block structure**: The Cube processes data in 16-column (or
   16-row in ND) blocks. For DN, the block structure aligns with 16 consecutive
   columns.

**Definition (DN-ZZ Permutation):**

For DN-ordered E8M0 of shape $\hat{M} \times N$ (where $\hat{M} = M/32$),

define:
- $\hat{R}_b = N / 16$: number of 16-column blocks (analogue of $R_b = M/16$ for ND)
- $\hat{P} = \hat{M} / 2$: number of row-group pairs (analogue of $P = \Gamma_P/2$ for ND)

The DN-ZZ permutation rearranges $E_{DN}$ as:

$$E_{DN\text{-}ZZ}[c_b, p, q, \delta] = E_{DN}[\delta + 2p][16c_b + q]$$

where:
- $c_b \in [0, \hat{R}_b)$: 16-column block index
- $q \in [0, 16)$: column-within-block index
- $p \in [0, \hat{P})$: row-group-pair index
- $\delta \in \{0, 1\}$: index within the row-group pair

Equivalently, in NumPy:
```python
E_DN_ZZ = np.transpose(E_DN.reshape(hat_M, N_Rb, 16).transpose(1, 0, 2).reshape(N_Rb, hat_M, 16),
                        [0, 2, 3])  # needs further reshape for pair structure
# More precisely:
E_DN_reshaped = E_DN.reshape(hat_P, 2, N_Rb, 16)
E_DN_ZZ = np.transpose(E_DN_reshaped, [2, 0, 3, 1])
# Shape: (N_Rb, hat_P, 16, 2)
```

Wait — this requires $N \bmod 16 = 0$ for the column-blocking and $\hat{M} \bmod 2 = 0$
for the row-group pairing.

**Comparison of ND-ZZ vs DN-ZZ:**

| Property | ND-ZZ | DN-ZZ |
|----------|-------|-------|
| Input shape | $M \times \Gamma_P$ | $\hat{M} \times N$ |
| Column blocks ($\hat{R}_b$) | $R_b = M/16$ | $\hat{R}_b = N/16$ |
| Pairs ($\hat{P}$) | $P = \Gamma_P/2 = N/64$ | $\hat{P} = \hat{M}/2$ |
| Inner block | $16 \times 2$ (rows × pairs) | $16 \times 2$ (cols × pairs) |
| Pair axis | $\Gamma_P$ (column-groups) | $\hat{M}$ (row-groups) |
| Block axis | $M$ (rows) | $N$ (columns) |

**The DN-ZZ and ND-ZZ permutations are structurally isomorphic** — both perform
a `[R_b, 16, P, 2] → [R_b, P, 16, 2]` transpose — but on **different tensors
with different dimensions and axes**. Applying ND-ZZ to $E_{DN}$ (or DN-ZZ to
$E_{ND}$) produces a semantically incorrect result because the axis interpretations
are swapped.

### 5.3 Direct Derivation of DN-ZZ Gather Index Formula

For linear output position $j$ in DN-ZZ order, analogous to the ND-ZZ formula:

$$\text{chunk} = \lfloor j / 16 \rfloor, \quad q = j \bmod 16$$
$$c_b = \lfloor \text{chunk} / \hat{P} \rfloor, \quad p = \text{chunk} \bmod \hat{P}$$

The source index in $E_{DN}$ (column-major flat, stride $\hat{M}$):
$$\text{src\_idx}_\text{DN}(j) = \hat{M} \cdot (16c_b + q) + 2p + \delta_\text{pair}$$

But since E8M0 is uint8 (1 byte each), the gather operates on uint16 pairs (2
adjacent E8M0 values from row-groups $2p$ and $2p+1$ in the same column). The B16
gather index:
$$\text{gather\_idx}_\text{DN}[k] = \lfloor \text{src\_idx}_\text{DN}(2k) / 2 \rfloor = \hat{M} \cdot (16c_b + q) / 2 + p$$

Wait — this is only valid if $\hat{M}$ is even. When $\hat{M} \bmod 2 = 1$, the
B16 pair alignment is broken and a different strategy is needed (see §5.5).

### 5.4 Two-Component Index Decomposition (DN-ZZ)

Analogous to the ND-ZZ V4a algorithm (BLK + E2B), the DN-ZZ gather index
decomposes as:

$$\text{idx}_\text{DN}[j] = \underbrace{q \cdot \hat{M}}_{\text{base}[q]} + \underbrace{16 c_b \hat{M} + 2p}_{\text{offset}[c_b, p]}$$

where:
- **Base**: $q \in [0, 16)$, values $\{0, \hat{M}, 2\hat{M}, \ldots, 15\hat{M}\}$
  → one BLK load replicates 16 × $\hat{M}$ B16 indices to all $\hat{R}_b \hat{P}$
  blocks in the VL
- **Offset**: $16 c_b \hat{M} + 2p$ — per-block offset, broadcast via E2B_B16

This enables the same V4a-style gather algorithm (BLK + E2B) for DN-ZZ,
with different parameters ($\hat{M}$, $\hat{R}_b$, $\hat{P}$ replacing $M$,
$R_b$, $P$).

### 5.4b DN→ZZ == transpose ⊕ ND→ZZ (and is cheaper than either alone)

**Theorem (composition).** Let the DN exponent tile be RowMajor
$E_{DN}[\hat r][c]$ of shape $\hat M \times N$ (flat $\hat r\cdot N + c$). Define
the transpose $E^T[c][\hat r] = E_{DN}[\hat r][c]$ of shape $N \times \hat M$, then
apply the stock ND→ZZ permutation with $R_b = N/16$, $P = \hat M/2$. The result is:

$$E_{ZZ}[c_b, p, q, \delta] \;=\; E^T[16c_b + q][2p + \delta] \;=\; E_{DN}[2p+\delta][16c_b + q]$$

which is exactly the DN-ZZ definition of §5.2. ∎ (This is the *target* the passing
FA kernel reaches via the size-specific vshls+vor transpose at $\hat M{=}4, N{=}64$.)

**Corollary (direct source index, one pass).** Composing the two transforms and
simplifying yields a single gather index into the *original* DN buffer:

$$\text{src\_idx}(c_b,p,q,\delta) \;=\; (2p+\delta)\cdot N \;+\; 16c_b + q$$

No intermediate transpose buffer is needed. This direct form is what an efficient
`TMovDnTo2Zz` implements.

**Why the direct form is cheaper than ND→ZZ.** In ND→ZZ the 16 intra-block indices
$q$ are stride-$\Gamma$ apart in the source (non-contiguous), forcing the
`vlds BLK` + `vlds E2B_B16` + `vgather2` machinery. In DN→ZZ the 16 $q$ values index
**contiguous source columns** of $E_{DN}$ (RowMajor), so the inner $16\times2$ ZZ box
is sourced by **two contiguous 16-byte loads** (rows $2p$ and $2p+1$ at column
$16c_b$) with a single stride-$N$ hop between the two rows. The hot path is plain
`vlds NORM` + `vsts`, with **no gather, no BLK, no E2B** — a strict subset of the
ND→ZZ cost. The $M \bmod 64 = 0$ constraint ($\hat M$ even) still applies for the
$\delta$-pairing; $M{=}32$ ($\hat M{=}1$) is the identity (§7.3).

### 5.5 Alignment Constraints for DN-ZZ

DN-ZZ requires:
1. $N \bmod 16 = 0$ (16-column blocks) — always satisfied since $N$ must be a
   multiple of 32 for MX groups, and $32 \bmod 16 = 0$.
2. $\hat{M} \bmod 2 = 0$ (row-group pairs) — i.e., $M \bmod 64 = 0$. This is
   a **stricter constraint** than ND-ZZ's $M \bmod 16 = 0$.
3. $\hat{M} \geq 2$ (at least one row-group pair) — i.e., $M \geq 64$.

When $M \bmod 64 \neq 0$ (e.g., $M = 32$), the DN-ZZ pairing of row-groups is
degenerate ($\hat{M} = 1$, no pairs possible). In this case:
- Each "pair" contains only one E8M0 value
- The ZZ inner box becomes $[16, 1]$ instead of $[16, 2]$
- Special handling is required (see §6.3)

---

## 6. The vshls+vor Packing and Its Relationship to DN-ZZ

### 6.1 Mathematical Definition of vshls+vor

The vshls+vor accumulation across $K$ iterations (where $K = \text{NUM\_CHUNKS}$):

$$\text{packed}[v] = \bigvee_{i=0}^{K-1} \left( e_{g(v,i)} \ll (8i) \right) = \sum_{i=0}^{K-1} e_{g(v,i)} \cdot 256^i$$

where:
- $v$ indexes the vector lane (0 to VL_SIZE-1)
- $g(v, i)$ is the group index for lane $v$ at iteration $i$
- $e_{g(v,i)}$ is the E8M0 byte at the corresponding position
- $\ll$ denotes bitwise left shift, $\bigvee$ denotes bitwise OR

The result is a B32 word where:
- Byte 0 (bits 0–7): $e_{g(v,0)}$
- Byte 1 (bits 8–15): $e_{g(v,1)}$
- Byte 2 (bits 16–23): $e_{g(v,2)}$
- Byte 3 (bits 24–31): $e_{g(v,3)}$ (for $K=4$)

### 6.2 When vshls+vor Is Sufficient (No ZZ Needed)

**CORRECTION.** Earlier text claimed vshls+vor "bypasses ZZ entirely" because the
cube "reads scaling in packed B32 format." The A5 sim logs of the *passing* FA
`dnquant-fused` kernel disprove this: the cube path issues `LOAD_MX_2Dv2 → L0AMX`
(ZZ-format scale) and pairs it via `MMAD_MX`, i.e. **the scale is consumed as ZZ,
not as a packed B32 lane layout.** What vshls+vor actually does is produce, *for
the single tile shape $\hat M{=}4, N{=}64$*, a byte layout that is mathematically
identical to the transpose $E_{DN}^T[64][4]$ — which the consumer then feeds to the
stock `ND→ZZ` TMOV. So ZZ is not bypassed; the transpose is folded into the pack.

The vshls+vor pack is "sufficient" only in the narrow sense that, at that one
shape, it happens to equal the transpose step of the transpose⊕ND→ZZ recipe. It
requires all three of:

1. **$N \le 64$** — all columns fit in one VL's lanes (one `NORM_B32` store covers
   the whole row of $E^T$).
2. **$\hat M \le 4$** — the $\hat M$ row-group exponents fit in the 4 bytes of a
   B32 word (shift slots $0,8,16,24$). For $\hat M > 4$ (e.g. $M=256 \Rightarrow
   \hat M=8$) the `vshls i*8` overflows and destroys the low bytes.
3. **The consumer applies stock `ND→ZZ`** to the packed buffer (treating it as the
   transposed $N\times\hat M$ tile).

Break (1) or (2) and the "transpose" silently corrupts — this is the
size-specificity of the csjlchen fused macro
(`static_assert(validCol == elemPerVL==64)`, `NUM_CHUNKS=4`). The general path is
the direct DN→ZZ gather of §5.4b, which makes no such assumptions.

### 6.3 When vshls+vor Is NOT Sufficient (ZZ Required)

For the **general TQuant DN mode** (standalone quantization, not fused), the
output E8M0 must be stored in a format compatible with the Cube Unit's standard
L0A consumption path. The Cube Unit expects E8M0 in ZZ format (or DN-ZZ format
for ColumnMajor tiles).

The vshls+vor packing produces E8M0 in a "lane-parallel" format that is NOT
ZZ. It is a **within-word** packing (4 bytes per B32 lane), while ZZ is a
**cross-word** permutation (rearranging elements across the entire buffer):

| Aspect | vshls+vor packing | ZZ / DN-ZZ |
|--------|-------------------|-------------|
| Scope | Within each B32 lane | Across the entire UB buffer |
| Operation | Byte-position OR accumulation | Gather with computed indices |
| Output element order | DN order (column-major) | Interleaved block-pair order |
| Flexibility | Fixed to NUM_CHUNKS=4 | Works for arbitrary $M, N$ |
| Applicability | Fused kernels (direct L0A) | Standalone TQuant + TMOV |

**Therefore, the general TQuant DN path requires DN-ZZ (not vshls+vor alone).**

### 6.4 Why vshls+vor + ND→ZZ is NOT Valid

The claim that "after vshls+vor, ND2ZZ should work normally" is incorrect because:

1. **vshls+vor packs 4 E8M0 values per B32 lane.** After vshls+vor, the E8M0
   buffer contains B32 words, each with 4 E8M0 bytes at positions [0, 8, 16, 24].
   The ND→ZZ gather operates on **B8 (uint8) elements**, not B32 words. Applying
   ND→ZZ to the vshls+vor result would treat each packed B32 word as one element
   and gather B32 words, not individual E8M0 bytes.

2. **The ND→ZZ indices are computed for an M × Γ_P tensor.** Even if the vshls+vor
   output were unpacked to individual E8M0 bytes, the DN-ordered E8M0 has shape
   $\hat{M} \times N$, not $M \times \Gamma_P$. The gather indices would reference
   wrong positions (see §4.1 counterexample).

3. **The fundamental group topology differs (§4.1).** ND E8M0 has one exponent per
   (row, column-group) pair, while DN E8M0 has one exponent per (row-group, column)
   pair. These are transposed with different cardinalities ($M$ vs $\hat{M}$,
   $\Gamma_P$ vs $N$).

**Proof by counterexample ($M = 64, N = 128$):**

- ND E8M0 shape: $64 \times 4$
- DN E8M0 shape: $2 \times 128$
- ND→ZZ gather: $R_b = 4$, $P = 2$, stride $\Gamma_P = 4$
  - Source indices: $16 r_b \cdot 4 + q \cdot 4 + 2p$ for $r_b \in [0,4)$,
    $q \in [0,16)$, $p \in [0,2)$
  - Max index: $16 \times 3 \times 4 + 15 \times 4 + 2 = 192 + 60 + 2 = 254$
- DN E8M0 flat array has $\hat{M} = 2$ stride (column-major)
  - Position 4 in DN E8M0 corresponds to $E_{DN}[\hat{r}=0][c=2]$
  - But position 4 in ND E8M0 corresponds to $E_{ND}[r=0][p=1]$ — a completely
    different group!
  - The ND→ZZ formula reads $E_{DN}[\hat{r} = 4 \bmod 2][c = 4/2] = E_{DN}[0][2]$
    (exponent for column 2, row-group 0) when it should read
    $E_{ND}[0][1]$ (exponent for row 0, column-group 1)

The gather indices are semantically unrelated to the DN-ordered data, producing
incorrect E8M0–data pairing.

---

## 7. DN-ZZ Algorithm: V4a-BLK+E2B Adaptation

### 7.1 Algorithm

The DN-ZZ gather uses the same V4a (BLK + E2B) structure as ND-ZZ, with
parameter substitutions:

| ND-ZZ Parameter | DN-ZZ Parameter | Value |
|-----------------|-----------------|-------|
| $M$ (rows) | $N$ (columns) | Data tile columns |
| $\Gamma_P = N/32$ (column-groups) | $\hat{M} = M/32$ (row-groups) | Exponent grid height |
| $P = \Gamma_P / 2 = N/64$ | $\hat{P} = \hat{M} / 2$ | Row-group pairs |
| $R_b = M / 16$ | $\hat{R}_b = N / 16$ | Column blocks |

**DN-ZZ GenerateB8IndicesZZToUB pseudocode:**

```
Input:  rows = M, groupedCols = N
        P = (M/32) / 2 = M/64      // row-group pairs
        R_b = N / 16                  // 16-column blocks
        N_blk = R_b * P

Setup:
  1. vci + vmuls → base[q] = {0, hat_M, 2*hat_M, ..., 15*hat_M}  (16 B16 values)
  2. vsts base to tmpBuf
  3. For each col-block c_b:
       vci(offset, c_b*16*hat_M, INC_ORDER); vstus(ureg, P, offset, offPtr, POST_UPDATE)
  4. vstas flush + mem_bar(VST_VLD)

Hot loop (4 ops/iter):
  for i in 0..fullIters:
    vlds(vbase, basePtr, 0, BLK)                         // replicate base
    vlds(voff, offPtr, 8, E2B_B16, POST_UPDATE)         // 8 offsets → blocks
    vadd(vidx, voff, vbase, preg)                       // 128-elem index
    vgather2(vgathered, srcPtr, vidx, preg)             // gather 8 chunks
    vsts(vgathered, dstPtr, 128, NORM_B16, preg, POST_UPDATE)

  // Tail: CreatePredicate for remaining lanes
```

### 7.2 Key Differences from ND-ZZ

1. **Base values**: ND-ZZ uses $\{0, P, 2P, \ldots, 15P\}$ with stride $P = N/64$.
   DN-ZZ uses $\{0, \hat{M}, 2\hat{M}, \ldots, 15\hat{M}\}$ with stride $\hat{M} = M/32$.
   These are different unless $M = 2N$ (an unusual case).

2. **Offset values**: ND-ZZ uses $16 r_b P + 2p$ with $r_b$ over row-blocks.
   DN-ZZ uses $16 c_b \hat{M} + 2p$ with $c_b$ over column-blocks.

3. **Source tile layout**: ND-ZZ gathers from an $M \times \Gamma_P$ ND-ordered
   E8M0 buffer. DN-ZZ gathers from an $\hat{M} \times N$ DN-ordered buffer.
   The source tile declaration must reflect DN ordering (likely `BLayout::ColMajor`
   or a flat 1D view).

4. **Constraint**: DN-ZZ requires $M \bmod 64 = 0$ (vs ND-ZZ requiring
   $M \bmod 16 = 0$ and $N \bmod 64 = 0$). For $M = 32$ (single row-group),
   $\hat{M} = 1$ is odd and cannot form pairs — a special case is needed.

### 7.3 Special Case: $M = 32$ (No Pairs)

When $\hat{M} = 1$:
- There are no row-group pairs
- Each "pair" has only one element ($\delta$ can only be 0)
- DN-ZZ reduces to a simple column-block rearrangement:
  $E_{DN\_ZZ}[c_b, q] = E_{DN}[0][16c_b + q]$
- This is just a transposition from $1 \times N$ to $\hat{R}_b \times 16$ (with
  $\hat{R}_b = N/16$)
- The gather index simplifies to $\text{idx}[j] = 16c_b + q = j$ (identity!)
  since $E_{DN}$ of shape $1 \times N$ is already in the correct column order

**Conclusion:** For $M = 32$, DN-ZZ is a no-op — the E8M0 is already in the
correct format (1 exponent per column, columns in sequential order). The Cube
Unit reads them directly.

---

## 8. Implications for TQuant DN Implementation

### 8.1 General TQuant DN Pipeline (Target)

```
┌───────────────────────────────────────────────────────────────────────────┐
│                     TQuant DN MXFP8 Pipeline                            │
│                                                                         │
│  ┌───────────┐    ┌────────────┐    ┌───────────┐    ┌───────┐          │
│  │1. Reduce  │───▶│2. Extract  │───▶│3. Quantize│───▶│4. TMOV│          │
│  │   Max     │    │   Exp &    │    │   FP8     │    │DN→NZ  │          │
│  │ (per-32)  │    │   Scale    │    │  (e4m3)   │    │       │          │
│  └───────────┘    └────────────┘    └───────────┘    └───┬───┘          │
│        │                │                  │             │              │
│        │          E8M0 in DN order    FP8 in DN order    │              │
│        │                │                  │             │              │
│        │          ┌─────▼──────┐          │        ┌─────▼──────┐       │
│        │          │5. TMOV     │          │        │ (FP8 NZ    │       │
│        │          │ DN→ZZ      │          │        │  handled   │       │
│        │          │ (DN-ZZ     │          │        │  separately)│       │
│        │          │  algorithm)│          │        └────────────┘       │
│        │          └────────────┘          │                              │
│        │                │                 │                              │
│        │          E8M0 in DN-ZZ format    │                              │
│        │                  │                │                              │
│        └──────────────────┴────────────────┘                             │
│                          ▼                                              │
│                    TSTORE to GM                                        │
└───────────────────────────────────────────────────────────────────────────┘
```

### 8.2 Implementation Approach Variants

**Variant A: Standalone DN-ZZ Gather (Recommended for general case)**

Implement `GenerateB8IndicesDN2ZZToUB` as the DN-ZZ analogue of
`GenerateB8IndicesZZToUB`, using the V4a BLK+E2B structure with DN-ZZ
parameters ($\hat{M}$, $\hat{R}_b$, $\hat{P}$).

New tile declarations needed:
```cpp
// E8M0 from TQUANT (DN): 1D flat DN (column-major exponents)
using E8DnTile = Tile<TileType::Vec, uint8_t, 1, G_flat,
                      BLayout::ColMajor, -1, -1, SLayout::NoneBox, 512>;

// E8M0 DN-ZZ destination: 2D with fractalMxSize = 32 for [16, 2] inner box
using E8DnZzTile = Tile<TileType::Vec, uint8_t, M, G_cols,
                        BLayout::ColMajor, -1, -1, SLayout::RowMajor, 32>;
```

**Variant B: Direct vshls+vor (Fusion kernels only)**

For fused kernels (like FA softmax), the vshls+vor pattern produces DN-packed
E8M0 that goes directly to L0A without any TMOV. This is already implemented
and works correctly for the specific FA tile sizes.

**Variant C: Hybrid (vshls+vor packing + light rearrangement)**

Pack E8M0 within iteration groups using vshls+vor, then apply a lightweight
byte-level shuffle to convert from DN-packed to DN-ZZ. This may be more
efficient than a full gather for specific tile sizes where the packing aligns
with the DN-ZZ structure. Analysis needed per tile size.

### 8.3 Phase-by-Phase Modifications for DN Mode

| Phase | ND Mode | DN Mode | Changes |
|-------|---------|---------|---------|
| 1. ReduceMax | Row-major abs-max per 32 | Column-major abs-max per 32 | Reduce along columns (DN fast dimension) |
| 2. ExtractB8 | Compute E8M0 per row-group | Compute E8M0 per col-group × row-subgroup-row | Store in DN-ordered buffer |
| 3. CalcFP8 | Scale by per-row-group factor | Scale by per-col-group factor (DN broadcast pattern) | E2B_B16 broadcast changes to BRC_B16 along columns |
| 4. TMOV NZ | ND→NZ convert | **stock ND→NZ** (DN data tile is RowMajor `M×N`, identical addresses to ND case) | No new function — reuse `TMovNd2Nz` |
| 5. TMOV ZZ | ND→ZZ convert (existing) | DN→ZZ convert (new algorithm, = transpose⊕ND→ZZ in one pass) | New `TMovDnTo2Zz` function |

---

## 9. Formal Proof: ND→ZZ ≠ DN→ZZ

### 9.1 Theorem (DN-ZZ Index Formula)

For DN-ordered E8M0 $E_{DN}$ of shape $\hat{M} \times N$ with $\hat{M} = M/32$,
$M \bmod 64 = 0$, $N \bmod 16 = 0$:

The DN-ZZ permutation is:
$$E_{DN\text{-}ZZ}[j] = E_{DN}[\hat{r}_j, c_j]$$

where, defining $\hat{P} = \hat{M}/2$, $\hat{R}_b = N/16$:
$$c_j = 16\left\lfloor \frac{\lfloor j/16 \rfloor}{\hat{P}} \right\rfloor + (j \bmod 16)$$
$$\hat{r}_j = 2\left(\lfloor j/16 \rfloor \bmod \hat{P}\right) + \delta$$

for the appropriate $\delta \in \{0, 1\}$ determined by whether $j$ corresponds
to the first or second element of a pair.

The B16 gather index:
$$\text{gather\_idx}_\text{DN}[k] = \hat{M} \cdot (16 c_b + q) / 2 + p$$

(Note: division by 2 is valid because $\hat{M}$ is even when $M \bmod 64 = 0$.)

### 9.2 Corollary (ND-ZZ generates wrong indices for DN data)

For any tile with $M \neq 2N$ (i.e., $\hat{M} \neq \Gamma_P / 16$), the ND-ZZ
gather indices applied to a DN-ordered buffer produce a permutation that does not
correspond to any meaningful Cube Unit consumption pattern.

**Proof sketch:** ND-ZZ stride is $\Gamma_P = N/32$. DN stride is $\hat{M} = M/32$.
These differ unless $N/32 = M/32$, i.e., $N = M$, which is a special (square tile)
case. Even when $N = M$, the group topologies differ: ND groups span columns
while DN groups span rows, so the "adjacent groups" that ZZ interleaves as pairs
are different groups. $\square$

### 9.3 Theorem (vshls+vor output is not in DN-ZZ format)

The vshls+vor packing produces:
$$\text{packed}[v] = \bigvee_{i=0}^{K-1} e_{g(v,i)} \cdot 256^i$$

This is a **within-word** packing that preserves the DN-flat order of groups
(g(v,0), g(v,1), ..., g(v,K−1) are consecutive DN groups). The DN-ZZ format
is a **cross-word** permutation that interleaves group-pairs and 16-column blocks.
These are structurally different operations that cannot be composed to yield each
other without a full cross-word rearrangement (gather).

**However**, for the specific case where NUM_CHUNKS = $\hat{P} = \hat{M}/2$ and
the iteration order exactly matches the DN-ZZ pair structure, the vshls+vor
output may be equivalent to DN-ZZ after byte-level unpacking. This equivalence
must be verified per tile size and cannot be assumed generically.

---

## 10. Summary and Action Items

| # | Task | Status | Notes |
|---|------|--------|-------|
| 1 | Prove ND→ZZ × DN-formal = wrong | ✅ Done (§4.1, §9.2) | Dimension mismatch + stride counterexample |
| 2 | Derive DN→ZZ gather formula | ✅ Done (§5.3, §7.1) | BLK+E2B with $\hat{M}$, $\hat{R}_b$, $\hat{P}$ |
| 3 | Prove vshls+vor ≠ DN-ZZ generically | ✅ Done (§9.3) | Within-word vs cross-word permutation |
| 4 | Identify DN-ZZ alignment constraints | ✅ Done (§5.5) | $M \bmod 64 = 0$ required; $M = 32$ is degenerate |
| 5 | Implement `TMovDnTo2Zz` | ☐ Pending | Analogous to `TMovNdTo2Zz` with DN-ZZ parameters |
| 6 | Implement DN-mode TQuant (ReduceMax, ExtractB8, CalcFP8) | ☐ Pending | Column-major group operations |
| 7 | Verify DN-ZZ correctness on A5 sim | ☐ Pending | Golden reference: adapt `nd2zz_e8m0` for DN |
| 8 | Benchmark DN-ZZ vs ND-ZZ gather performance | ☐ Pending | Same V4a structure ⇒ similar perf expected |

### Key Constraint Reiteration

**The DN-ZZ transformation requires $M \bmod 64 = 0$** (i.e., $\hat{M}$ even) for
the E8M0 pair structure. When $M \bmod 64 \neq 0$ (specifically $M = 32$, the
most common FA tile height), the DN-ZZ is degenerate: only one E8M0 per column,
and no pair interleaving is needed. For $M = 32$, the E8M0 is already in the
correct format (one B8 per column in sequential order) and the vshls+vor
packing is the correct approach — but this works precisely BECAUSE there are
no pairs to interleave, not because ND→ZZ applies.