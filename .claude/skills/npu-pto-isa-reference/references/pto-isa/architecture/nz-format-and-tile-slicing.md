# NZ Format in L1 and Sub-Tile Slicing via TEXTRACT / TASSIGN

Practical reference distilled from two reference kernels:

- **Flash Attention** (`fa_performance_kernel.cpp`, `fa_performance_dn_kernel.cpp`,
  `pto_macro_matmul.hpp`) — UB→L1 ND2NZ producer + Cube consumer.
- **MXFP8 GEMM** (`matmul_mxfp8_performance/mxmatmul_performance_kernel.cpp`) —
  classic GM→L1→L0 super-panel walk with `TEXTRACT` offset slicing.

Use this skill when:

- Declaring an L1 `Mat` tile in NZ format that will feed the Cube (TMATMUL).
- Slicing an oversize L1 panel into Cube-sized L0A/L0B chunks with `TEXTRACT(_, _, row, col)`.
- Rebasing a tile by byte offset with `TASSIGN` to address a sub-region without copying.
- Producing an L1 NZ tile from a UB ND result (softmax `x_exp` → P matrix).
- Choosing `CompactMode::RowPlusOne` to dodge UB bank conflicts on `ND→NZ` `TMOV`.

### Quick decision matrix

| Question | Answer / jump-to |
| --- | --- |
| What `(BLayout, SLayout)` for an L1 A operand? | Normal NZ = `ColMajor` + `RowMajor` — §1 table |
| What `(BLayout, SLayout)` for an L1 B operand in NT? | Transposed NZ = `RowMajor` + `ColMajor` — §1 table |
| Walk a K-panel inside an L1 super-panel? | `TEXTRACT` offsets — §2.1 (Pattern A) |
| Generic K-walk in a layout-agnostic helper? | `TASSIGN` rebase + `TEXTRACT(_,_,0,0)` — §2.2 (Pattern B) |
| Convert a UB ND tile to L1 NZ? | `TMOV ND→NZ` (RowPlusOne) → `TINSERT` — §4 |
| Why is my `vsstb` stalling? | Missing `CompactMode::RowPlusOne` — §4.1 |
| What are the legal `TEXTRACT` operand layouts? | §2.0 static_assert table |

---

## 0. The `Tile` template — authoritative anatomy

Every claim in this doc derives from the `Tile` template signature in [`pto-isa/include/pto/common/pto_tile.hpp`](../../../../pto-isa/include/pto/common/pto_tile.hpp) (line ~1240). Read this section once; the rest of the doc assumes it.

```cpp
template <TileType            Loc_,
          typename            Element_,
          const int           Rows_,             // physical storage rows
          const int           Cols_,             // physical storage cols
          const BLayout       BFractal_     = BLayout::RowMajor,    // outer block-of-fractals
          const int           RowValid_     = Rows_,                // visible/logical rows
          const int           ColValid_     = Cols_,                // visible/logical cols
          const SLayout       SFractal_     = SLayout::NoneBox,     // inner intra-fractal
          const int           SFractalSize_ = TileConfig::fractalABSize,  // 512 B for A/B
          auto                PadVal_       = PadValue::Null,
          const CompactMode   Compact_      = CompactMode::Null>
struct Tile { ... };
```

### 0.1 What each parameter actually controls

| Param | Role |
| --- | --- |
| `Loc_` | Which on-chip memory the tile lives in: `Vec` (UB), `Mat` (L1 / cbuf), `Left` (L0A / ca), `Right` (L0B / cb), `Acc` (L0C / cc), `Bias`, `Scaling`/`ScaleLeft`/`ScaleRight` (MX scale tables). |
| `Element_` | Scalar dtype (`half`, `float`, `bfloat16_t`, `int8_t`, `float8_e4m3_t`, `float8_e8m0_t`, …). |
| `Rows_`, `Cols_` | **Physical** rows/cols actually allocated. The `+1` row trick (FA's `NzBufRows = Vec_S0 + 1`) inflates `Rows_` while keeping `RowValid_` at the logical value. |
| `BFractal_` | Layout **between** fractals (the outer grid). `RowMajor` = ND-style; `ColMajor` = the "N" of NZ. |
| `RowValid_`, `ColValid_` | **Visible/logical** extent reported by `GetValidRow()` / `GetValidCol()`. Most kernels set these equal to `Rows_/Cols_`; the +1 trick is the canonical exception. |
| `SFractal_` | Layout **inside** a fractal, *and* the discriminator the matmul macro reads to deduce NN/NT/TN/TT. `NoneBox` = "no inner fractalisation" (used for `Vec` ND tiles and reduce-tile slices). |
| `SFractalSize_` | Bytes per fractal block. Defaults to `TileConfig::fractalABSize = 512`. |
| `PadVal_` | Padding value for out-of-range loads: `Null=0`, `Zero=1`, `Max=2`, `Min=3`, or `CustomBase + raw_bits` for custom floats. |
| `Compact_` | `Null` (default), `Normal`, or `RowPlusOne`. Drives the `TEXTRACT*Compact*` lowerings and the `TMOV ND→NZ RowPlusOne` lowering. |

### 0.2 `TileConfig` constants

From [`pto_tile.hpp`](../../../../pto-isa/include/pto/common/pto_tile.hpp) (~lines 808–815):

| Constant | Value | Used for |
| --- | --- | --- |
| `alignedSize`   | 32 B   | Inner-row width of every fractal (a.k.a. `C0_SIZE_BYTE`, `BLOCK_BYTE_SIZE`). |
| `fixedRowSize`  | 16     | Fractal rows (`FRACTAL_NZ_ROW`). |
| `fixedColSize`  | 16     | Fractal cols when dtype is 2 B (e.g. fp16 → 16×16). For fp8 the fractal is 16×32 elements (still 32 B / 512 B). |
| `fractalABSize` | 512 B  | Default `SFractalSize_` for A/B operands (Mat / Left / Right). |
| `fractalCSize`  | 1024 B | Used by L0C / `Acc` tiles when fp32 channel-split kicks in (`SFractalSize == 2*CUBE_BLOCK_SIZE`). |
| `fractalMxSize` | 32 B   | MX scale-table fractal (e.g. `TileScaleA` in MXFP8 GEMM). |

### 0.3 The `TileLayoutCustom` shorthand

The pair `(BFractal, SFractal)` collapses to one of these named layouts (enum `TileLayoutCustom` in [`type.hpp`](../../../../pto-isa/include/pto/common/type.hpp)): `ND`, `DN`, `NZ`, `ZN`, `ZZ`, `NONE`. **Only `NZ` and `ZN` are valid L1 source operands for `TEXTRACT → L0A/L0B`** — see §1 for the operand-by-operand mapping.

---

## 1. NZ format in L1, in one paragraph

The Cube reads operands as **fractal blocks** — 16 rows by `32 / sizeof(Element)` cols of elements, **always 32 B per row × 16 rows = 512 B per fractal** (`TileConfig::fractalABSize`). For fp16 that is 16×16 elements; for fp8/int8 it is 16×32 elements; the L0C `Acc` fractal is 16×8 fp32 with `fractalCSize = 1024 B` when channel-split is enabled. NZ ("zN/Nz") layout stores those fractals **column-major across the matrix** while each fractal stays row-major inside. In PTO this is expressed on a `TileType::Mat` tile via two complementary fields:

- `BLayout` (the `BFractal_` template parameter, §0.1) — outer (block-of-fractals) traversal.
- `SLayout` (the `SFractal_` template parameter) — inner traversal **inside** each fractal; this is also what the matmul macro's `deduce_layout` reads to pick NN/NT/TN/TT.

Across both reference kernels only **two L1-NZ shapes** appear:

| Role                                         | `BLayout`  | `SLayout`  | Used for                                      |
| -------------------------------------------- | ---------- | ---------- | --------------------------------------------- |
| **"Normal"** NZ — Cube A in NT, A or B in NN | `ColMajor` | `RowMajor` | FA Q (NT-A), FA P (NN-A), FA V (NN-B), GEMM A |
| **"Transposed"** NZ — Cube B in NT           | `RowMajor` | `ColMajor` | FA K (NT-B), GEMM B                           |

The matmul macro deduces `layout_t` from the pair of `SLayout`s alone (see `deduce_layout()` in [`pto_macro_matmul.hpp`](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/pto_macro_matmul.hpp)):

| `SLayout(A)` | `SLayout(B)` | Deduced layout |
| ------------ | ------------ | -------------- |
| `RowMajor`   | `RowMajor`   | NN             |
| `RowMajor`   | `ColMajor`   | NT             |
| `ColMajor`   | `RowMajor`   | TN             |
| `ColMajor`   | `ColMajor`   | TT             |

### Concrete tile types

FA's four L1 operands ([`fa_performance_kernel.cpp` lines 848–864](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_kernel.cpp#L848)):

```cpp
// Q : NT-A (rows of S0, K=HEAD_SIZE)  — Normal NZ
using TileMatQData = Tile<TileType::Mat, half, Cube_S0, HEAD_SIZE,
                          BLayout::ColMajor, Cube_S0, HEAD_SIZE,
                          SLayout::RowMajor, 512>;

// K : NT-B (transposed)               — Transposed NZ
using TileMatKData = Tile<TileType::Mat, half, HEAD_SIZE, Cube_S1,
                          BLayout::RowMajor, HEAD_SIZE, Cube_S1,
                          SLayout::ColMajor, 512>;

// P : NN-A for PV                     — Normal NZ
using TileMatPData = Tile<TileType::Mat, half, Cube_S0, Cube_S1,
                          BLayout::ColMajor, Cube_S0, Cube_S1,
                          SLayout::RowMajor, 512>;

// V : NN-B                            — Normal NZ
using TileMatVData = Tile<TileType::Mat, half, Cube_S1, HEAD_SIZE,
                          BLayout::ColMajor, Cube_S1, HEAD_SIZE,
                          SLayout::RowMajor, 512>;
```

GEMM's super-panels ([`mxmatmul_performance_kernel.cpp` lines 295–301](../../../../pto-isa/kernels/manual/a5/matmul_mxfp8_performance/mxmatmul_performance_kernel.cpp#L295)):

```cpp
// A super-panel: [baseM, baseK*stepKa] — Normal NZ, K dim = inner
using TileMatA = Tile<TileType::Mat, U, baseM, baseK*stepKa,
                      BLayout::ColMajor, baseM, baseK*stepKa,
                      SLayout::RowMajor>;

// B super-panel: [baseK*stepKb, baseN] — Transposed NZ
using TileMatB = Tile<TileType::Mat, U, baseK*stepKb, baseN,
                      BLayout::RowMajor, baseK*stepKb, baseN,
                      SLayout::ColMajor>;
```

> Note: the trailing fractal-bytes parameter (`512`) is `TileConfig::fractalABSize` and may be omitted (GEMM does). For MX scale tiles use `TileConfig::fractalMxSize = 32`; for fp32 L0C with channel split use `2 * CUBE_BLOCK_SIZE = 1024` (`fractalCSize`).

### Physical vs visible — the `+1` trick at a glance

`Tile`'s 4th and 5th template positions (`Rows_`, `Cols_`) are **physical**; the 6th and 7th (`RowValid_`, `ColValid_`) are **visible**. FA's NZ scratch buffer exploits this:

```cpp
constexpr uint32_t NzBufRows = Vec_S0 + 1;          // physical row count
using TileDataH_NZ_T = Tile<TileType::Vec, half,
                            NzBufRows, Cube_S1,     // Rows_=Vec_S0+1, Cols_=Cube_S1  (PHYSICAL)
                            BLayout::ColMajor,
                            Vec_S0,    Cube_S1,     // RowValid_=Vec_S0, ColValid_=Cube_S1  (VISIBLE)
                            SLayout::RowMajor, 512,
                            PadValue::Null,
                            CompactMode::RowPlusOne>;
```

The Cube and downstream `TINSERT` only see `Vec_S0 × Cube_S1`; the extra row is invisible padding that breaks UB-bank periodicity for `vsstb` (see §4.1).

### Loading NZ from GM

`TLOAD` with a `GlobalTensor<..., Layout::NZ>` 5-D shape walks fractals in NZ order. Example from FA's PV path ([`fa_performance_dn_kernel.cpp` line 543](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_dn_kernel.cpp#L543)):

```cpp
using GlobalXexpTileT =
    GlobalTensor<half,
                 pto::Shape<1, Cube_S1/16, Cube_S0/16, 16, 16>,
                 pto::Stride<Cube_S0*Cube_S1, Cube_S0*16, 16*16, 16, 1>,
                 Layout::NZ>;
```

Shape encodes `[batch, fractal_col, fractal_row, inner_row, inner_col]`; strides walk fractals column-major (NZ).

GEMM uses higher-level `TileShape2D` / `BaseShape2D` helpers but with the same `Layout::ND`/`Layout::DN` semantics on the GM side — the **L1 tile metadata** is what makes the data NZ; `TLOAD` re-sequences fractals during the GM→L1 transfer.

---

## 2. `TEXTRACT` — L1 (NZ) → L0A / L0B Cube panel

`TEXTRACT(dst_left_or_right, src_mat, row_off, col_off)` copies a fractal-aligned sub-rectangle out of an L1 Mat tile into an L0A `TileLeft` or L0B `TileRight`. **The `(row_off, col_off)` arguments are element-space, fractal-aligned offsets into the source Mat tile** — they are the primary mechanism for slicing a larger L1 panel into Cube-sized chunks.

### 2.0 Source-of-truth: which `(BLayout, SLayout)` pairs are legal?

The `TExtractToLeft` / `TExtractToRight` dispatchers in [`TExtract.hpp`](../../../../pto-isa/include/pto/npu/kirin9030/TExtract.hpp) (lines ~300–333) enforce these `static_assert`s — copy them into your head:

| Direction | Src (L1 `Mat`) must satisfy | Dst (L0A/L0B) must satisfy |
| --- | --- | --- |
| `TEXTRACT → Left` (L0A)  | `(SFractal=ColMajor ∧ BLayout=RowMajor)` ∨ `(SFractal=RowMajor ∧ BLayout=ColMajor)` | `SFractal=RowMajor ∧ BLayout=ColMajor` |
| `TEXTRACT → Right` (L0B) | (same as Left — either NZ or ZN)                                                    | `SFractal=ColMajor ∧ BLayout=RowMajor` |

In `TileLayoutCustom` terms: **L1 source must be `NZ` or `ZN`**; L0A is always `NZ`; L0B is always `ZN`. ND-source-via-`SLayout::NoneBox` is **not** accepted by these static_asserts — to bring an ND tile into the Cube path you must convert through UB first (see §4).

### 2.0.1 Hardware alignment requirements

From the `TExtractToA` / `TExtractToB` Transpose-path `static_assert`s (lines ~46–50, 162–167) and the load-instruction lowering:

| Quantity | Must be a multiple of | Why |
| --- | --- | --- |
| `SrcTile::Rows`, `SrcTile::Cols` | `FRACTAL_NZ_ROW = 16` (or `c0Size = 32` if dtype is 1 B) | Whole number of fractals along each axis |
| `DstTile::Rows`, `DstTile::Cols` | same as above | Same |
| `indexRow`                       | 16                                                       | Lowering: `mStartPosition = indexRow >> SHIFT_BLOCK_LEN` |
| `indexCol * sizeof(Element)`     | 32 B                                                     | Lowering: `kStartPosition = (indexCol*size) >> SHIFT_BLOCK_BYTE` |
| `indexCol` (Vector path only)    | `fractalSize = CUBE_BLOCK_SIZE / sizeof(T)`              | `TExtractToAVector` enforces 512 B col grain |

Non-1 B types: 16-element grain on every axis. 1 B types (fp8, int8): 32-element grain on cols.

### 2.0.2 Compact-mode dispatch

The `Dst::Compact` field (and the source dtype) selects which lowering the dispatcher invokes:

| `DstTile::Compact` | L0A path                                                  | L0B path |
| --- | --- | --- |
| `Null` (default)   | `TExtractToA<…, Transpose=false/true>`                     | `TExtractToB<…, Transpose=false/true>` |
| `Normal`           | `TExtractToACompact` / `TExtractToATransCompact` (uses runtime `madM, madK`) | `TExtractToBCompact` / `TExtractToBTransCompact` |
| `RowPlusOne`       | (Vec-only — softmax NZ scratch; not used as a TEXTRACT dst) | — |

The `Compact::Normal` path also fires automatically when the source dtype is 1 B (fp8/int8) for the transpose case, because the b8 trans path requires the compact lowering.

`TEXTRACT` also has dispatch arms for `Acc → Mat` (L0C → L1, see `TExtractAccToMat`) and `Vec → Mat` (UB → L1, see `TExtractVecToMat`). FA does not use either; FA's UB→L1 path is the `TINSERT V→Mat` route (§4) because it pairs cleanly with `TPUSH/TPOP` over a `TMPipe<MAT_FIFO>`.

### 2.1 Pattern A — load a super-panel, walk it with TEXTRACT offsets (GEMM)

This is the cleanest form when you have spare L1 budget. Load `[baseM, baseK*stepKa]` once per `stepKa` Cube iterations, then `TEXTRACT` each `baseK` slice ([`mxmatmul_performance_kernel.cpp` lines 122–140](../../../../pto-isa/kernels/manual/a5/matmul_mxfp8_performance/mxmatmul_performance_kernel.cpp#L122)):

```cpp
// L1 tile is [baseM, baseK*stepKa]; we slice baseK columns out per iteration.
const uint32_t kModstepKa = kIter % stepKa;

WaitFlag<PIPE_M, PIPE_MTE1>(mte1DBFlag);          // L0 ping-pong vs Cube

// A: slice along the K (col) dim
TEXTRACT(aTile[mte1DBFlag], aMatTile[currMte2Idx], /*row*/ 0,
         /*col*/ kModstepKa * baseK);

// B: slice along the K (row) dim
TEXTRACT(bTile[mte1DBFlag], bMatTile[currMte2Idx], /*row*/ (kIter % stepKb) * baseK,
         /*col*/ 0);

if ((kIter + 1) % stepKa == 0)
    SetFlag<PIPE_MTE1, PIPE_MTE2>(currMte2Idx);    // release L1 slot

SetFlag <PIPE_MTE1, PIPE_M>(mte1DBFlag);
WaitFlag<PIPE_MTE1, PIPE_M>(mte1DBFlag);
TMATMUL_MX(cTile, aTile[mte1DBFlag], aScaleTile[mte1DBFlag],
                  bTile[mte1DBFlag], bScaleTile[mte1DBFlag]);
SetFlag <PIPE_M,    PIPE_MTE1>(mte1DBFlag);
```

Which axis the K offset lives on follows from the operand role, not the layout — A always has shape `(M, K)`, B always has shape `(K, N)`:

| Operand | Tile shape | K is on the … | TEXTRACT offset goes to | Examples |
| ------- | ---------- | ------------- | ----------------------- | -------- |
| A       | `(M, K)`   | col dim       | `col_off`               | GEMM A (Normal NZ); FA Q (NT-A); FA P (NN-A) |
| B       | `(K, N)`   | row dim       | `row_off`               | GEMM B (Transposed NZ); FA K (NT-B); FA V (NN-B, no K-walk in practice) |

The `(BLayout, SLayout)` pair (Normal vs Transposed NZ) only chooses how those rows/cols are physically laid out in memory; it does not move K from one axis to the other.

Offsets must be a whole number of fractals (multiples of 16 elements for fp16; `baseK` and `baseM/baseN` are always picked as multiples of 16 for this reason).

### 2.2 Pattern B — rebase the L1 Mat tile, keep TEXTRACT at `(0, 0)` (FA)

Algebraically equivalent to Pattern A; useful when `TEXTRACT` is called from a generic helper (the FA `pto_macro_matmul`) that doesn't know which axis K lives on. Move the L1 base address per K-segment with `TASSIGN`, then call `TEXTRACT(..., 0, 0)`:

```cpp
// pto_macro_matmul.hpp (NT only):
if constexpr (layout == layout_t::NT) {
    TASSIGN(aMatTile,
            (uint64_t)aMatTile.data() + k * Cube_K * Cube_M * sizeof(DType));
    TASSIGN(bMatTile,
            (uint64_t)bMatTile.data() + k * Cube_K * Cube_N * sizeof(DType));
}
TEXTRACT(al0[ping], aMatTile, 0, 0);
TEXTRACT(bl0[ping], bMatTile, 0, 0);
```

The pointer-rebase byte stride must equal one full Cube panel: `Cube_K * Cube_M * sizeof(DType)` for A, `Cube_K * Cube_N * sizeof(DType)` for B. Wrong strides silently produce garbage Cube outputs — there is no static check.

The macro restricts this rebase to the NT branch because for NN/TN/TT the fractal layout is more easily handled by Pattern A (TEXTRACT offsets) or by keeping `Tile_K == Cube_K` so no inner-K loop is needed at all. There is **no hardware restriction** that prevents TEXTRACT-with-offset on NN/TN/TT — the GEMM kernel (NT) demonstrates the offset path; other layouts work as long as offsets are fractal-aligned.

### 2.3 L0 ping-pong sizing

L0A and L0B each provide a 32 KiB ping-pong slot:

```cpp
// matmul_mxfp8_performance/mxmatmul_performance_kernel.cpp
constexpr uint32_t L0_PINGPONG_BYTES = 32 * 1024;
TASSIGN(aTile[0], 0x0);
TASSIGN(aTile[1], 0x0 + L0_PINGPONG_BYTES);

// pto_macro_matmul.hpp
#define L0A_BUF0 0x0
#define L0A_BUF1 0x8000        // = 32 KiB
```

The matmul macro picks the largest `Cube_K ∈ {256, 128, 64, 32}` such that both `Cube_M*Cube_K*sizeof(DType)` and `Cube_K*Cube_N*sizeof(DType)` fit in 32 KiB (`calculateFittingCubeK`). For the GEMM kernel the same constraint is enforced by hand at template-parameter time.

### 2.4 Sync recipe per L0 ping-pong slot

| Edge                    | Where                                               |
| ----------------------- | --------------------------------------------------- |
| `PIPE_M → PIPE_MTE1`    | wait before `TEXTRACT` (Cube finished using L0)     |
| `PIPE_MTE1 → PIPE_M`    | set after `TEXTRACT`, wait before `TMATMUL`         |
| `PIPE_M → PIPE_MTE1`    | set after `TMATMUL` (release L0 for next TEXTRACT)  |
| `PIPE_MTE2 → PIPE_MTE1` | set after `TLOAD` (only when L1 super-panel reused) |
| `PIPE_MTE1 → PIPE_MTE2` | set when L1 slot is fully drained by TEXTRACT       |

---

## 3. Sub-tile slicing by byte offset (`TASSIGN` pointer rebase)

`TASSIGN(tile, addr)` rewrites only the tile's base address. Combined with `tile.data()` it is the universal "view a sub-rectangle without copying" primitive — used at L1, UB, and L0 alike.

### 3.1 Statically partitioning L1 across multiple Mat tiles

GEMM lays out four L1 buffers (A×2, B×2) plus their MX scale tables by hand-computed byte offsets ([`mxmatmul_performance_kernel.cpp` lines 86–96](../../../../pto-isa/kernels/manual/a5/matmul_mxfp8_performance/mxmatmul_performance_kernel.cpp#L86)):

```cpp
TASSIGN(aMatTile[0], 0x0);
TASSIGN(aMatTile[1], 0x0 + baseM*baseK*stepKa*sizeof(U));
TASSIGN(bMatTile[0], 0x0 + baseM*baseK*stepKa*BUFFER_NUM*sizeof(U));
TASSIGN(bMatTile[1], 0x0 + baseM*baseK*stepKa*BUFFER_NUM*sizeof(U)
                         + baseK*baseN*stepKb*sizeof(U));
```

Each `TASSIGN` defines where in L1 that ping-pong slot lives; subsequent `TLOAD` and `TEXTRACT` operations use the slot's metadata (size + base) only. Misordered/overlapping addresses silently corrupt; no allocator verifies.

### 3.2 Per-row reduce-tile views in UB (FA softmax)

FA's softmax needs each vector subblock to address only its rows of `m1_local_max` etc. ([`fa_performance_kernel.cpp` line 614](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_kernel.cpp#L614)):

```cpp
using ReduceSliceTile = Tile<TileType::Vec, float, Vec_S0, 1,
                             BLayout::ColMajor, Vec_S0, 1>;
const uint64_t reduce_row_byte_offset =
    static_cast<size_t>(row_slice * Vec_S0) * sizeof(float);

ReduceSliceTile m1_slice;
TASSIGN(m1_slice, (uint64_t)m1_local_max.data() + reduce_row_byte_offset);
```

The slice tile **declares the smaller logical shape** it intends to use, and `TASSIGN` points it at the correct window. No data is moved.

### 3.3 Sub-column views in UB (FA `x_exp` columns)

Walking `kTileFactor` sub-columns of `x_expT` and converting each independently ([`fa_performance_dn_kernel.cpp` line 753](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_dn_kernel.cpp#L753)):

```cpp
using TileDataH_Sub_ND =
    Tile<TileType::Vec, half, Cube_S1, Vec_S0,
         BLayout::RowMajor, Cube_S1, Vec_S0>;
TileDataH_Sub_ND xExpSubND;
const uint64_t col_byte_offset = sub_col * Cube_S1 * Vec_S0 * sizeof(half);
TASSIGN(xExpSubND, (uint64_t)x_expT.data() + col_byte_offset);
TMOV(nzConvBuffer, xExpSubND);   // ND → NZ, one Cube_S1 column at a time
```

### 3.4 Address-rebase rules

| Want                                       | Use                                          |
| ------------------------------------------ | -------------------------------------------- |
| Move the **whole** tile to a new base      | `TASSIGN(tile, abs_addr)`                    |
| Move tile relative to its current base     | `TASSIGN(tile, (uint64_t)tile.data() + off)` |
| Sub-rectangle smaller than parent          | declare a smaller tile type, then `TASSIGN`  |
| Sub-rectangle Cube-aligned in L1 (general) | prefer the `(row, col)` args of `TEXTRACT`   |
| Generic K-walk in a layout-agnostic helper | `TASSIGN` rebase + `TEXTRACT(_, _, 0, 0)`    |

⚠️ Byte offsets must respect the tile's layout:

- **L1 NZ Mat**: stride along the inner fractal dim is `16 * 16 * sizeof(DType)`; outer stride is `outer_dim * 16 * sizeof(DType)`. K-offsets must be multiples of `Cube_K_step * outer_dim * sizeof(DType)`.
- **UB Vec**: row stride is the declared `BLayout` row pitch (in bytes).

---

## 4. UB → L1 NZ conversion (FA `x_exp → P` path)

The softmax produces `x_expT` in UB as **ND row-major**. The Cube needs the P operand in **L1 NZ**. FA does this in two stages:

```
UB (ND, RowMajor)  --TMOV ND→NZ-->  UB (NZ scratch, +1 row pad)
                                          |
                                          v
                                    TINSERT (PIPE_MTE3)
                                          |
                                          v
                                    L1 P (NZ, Mat)
```

### 4.0 `TINSERT` V→Mat — authoritative constraints

From [`pto-isa/include/pto/npu/a5/TInsert.hpp`](../../../../pto-isa/include/pto/npu/a5/TInsert.hpp) `TINSERT_IMPL` (~lines 433–445):

```cpp
static_assert(DstTileData::Loc == TileType::Mat,            // dst = L1/cbuf
              "TINSERT : Destination must be Mat tile (L1/cbuf)");
static_assert(SrcTileData::Loc == TileType::Vec,            // src = UB/ubuf
              "TINSERT : Source must be Vec tile (UB/ubuf)");
static_assert(!SrcTileData::isRowMajor &&                   // src must be NZ
              SrcTileData::SFractal == SLayout::RowMajor,
              "TINSERT NZ : Source must be NZ format (column-major, RowMajor fractal)");
// runtime: indexRow + Src::Rows <= Dst::Rows, indexCol + Src::Cols <= Dst::Cols
```

So the source UB tile must be the same `BLayout::ColMajor + SLayout::RowMajor` shape produced by `TMOV ND→NZ`; `(indexRow, indexCol)` paste a `Src::Rows × Src::Cols` window into the larger L1 tile.

`TInsertMode` (mode-explicit overload) covers four NZ writeback shapes — `NZ`, `NZ_PLUS_1`, `SPLIT2_NZ_PLUS_1`, `SPLIT4_NZ_PLUS_1`. The `*_NZ_PLUS_1` variants pair with `CompactMode::RowPlusOne` sources and skip the padding row at the destination (§4.1).

### 4.1 The NZ scratch buffer in UB

```cpp
constexpr uint32_t NzBufRows = Vec_S0 + 1;                // ← extra row!
using TileDataH_NZ_T =
    Tile<TileType::Vec, half,
         NzBufRows, Cube_S1,
         BLayout::ColMajor,             // outer fractals laid column-major
         Vec_S0,    Cube_S1,            // visible/virtual logical shape
         SLayout::RowMajor, 512,        // 16×16 fp16 fractals
         PadValue::Null,
         CompactMode::RowPlusOne>;      // ← +1 row of physical storage

TileDataH_NZ_T nzConvBuffer;

constexpr uint32_t nzBufSize   = NzBufRows * Cube_S1 * sizeof(half);
constexpr uint32_t nzBufOffset = MAX_VEC_UB_BYTES - nzBufSize;
TASSIGN(nzConvBuffer, nzBufOffset);    // park at top of UB
```

`CompactMode::RowPlusOne` reserves **`logical_rows + 1`** rows of physical storage even though the visible shape stays `Vec_S0 × Cube_S1`. This breaks the periodic stride that would otherwise cause UB **bank conflicts** on the `vsstb` half of the `TMOV ND2NZ` lowering (see [`pto_isa_a5_mapping.md`](../debug/isa_mapping/pto_isa_a5_mapping.md): `TMOV (UB→UB, ND→NZ RowPlusOne) → vlds + vsstb`).

Forgetting `RowPlusOne` does not corrupt data — it only **stalls** the vector pipe. Always pair `TMOV(nzConv, ndSrc)` with a `RowPlusOne` destination.

### 4.2 The ND2NZ + TINSERT pipeline

Per-column variant ([`fa_performance_dn_kernel.cpp` line 768](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_dn_kernel.cpp#L768)):

```cpp
TMOV(nzConvBuffer, xExpSubND);                    // PIPE_V (UB→UB, ND→NZ)

set_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);

uint16_t col_offset = static_cast<uint16_t>(Vec_S0 * get_subblockid());
TINSERT(pMatTile, nzConvBuffer,
        /*row*/ 0, /*col*/ col_offset);           // PIPE_MTE3 (UB→L1)
```

Whole-tile variant ([`fa_performance_kernel.cpp` line 672](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_kernel.cpp#L672)):

```cpp
TMOV(nzConvBuffer, x_expT);          // ND → NZ+1
set_flag (PIPE_V, PIPE_MTE3, EVENT_ID0);
wait_flag(PIPE_V, PIPE_MTE3, EVENT_ID0);
TPUSH(nzConvBuffer, pPipe);          // pipe expands to TINSERT V→L1
```

Required sync edges:

| From → To            | Reason                                    |
| -------------------- | ----------------------------------------- |
| `PIPE_V → PIPE_MTE3` | `TMOV` (vector) precedes `TINSERT` (MTE3) |
| `PIPE_MTE3 → PIPE_M` | L1 P fully written before Cube reads it   |
| `PIPE_M → PIPE_V`    | (next iter) UB scratch reusable           |

The `TMPipe`/`TPUSH`/`TPOP` machinery automates the `TINSERT_V2L1` op — see [`tpush_tpop_st.md`](../../pto-as/tpush_tpop_st.md) for the dataflow contract.

### 4.3 When to use TMOV+TINSERT vs the GM round-trip

FA's `FIFO_MODE` selects between the direct UB→L1 path (`USE_UB_TO_L1_PATH=1`) and a TSTORE→TLOAD GM round-trip. Use the direct path whenever:

- The producer (vector softmax) and consumer (Cube PV) live on the same AI core complex and can share an L1 slot via a `TMPipe`.
- L1 budget can host the extra `pMatTNBuffers` ping-pong (`USE_UB_TO_L1_PATH` requires `qkPreloadNum ≤ pMatTNBuffers`).

Fall back to GM only when L1 pressure forces it; the TMOV+TINSERT path saves an MTE2 trip and keeps the FIXP pipe free.

---

## 5. Quick reference — slicing operations

| Operation                                   | Instruction(s)                                                 | Pipe        | Notes                                                |
| ------------------------------------------- | -------------------------------------------------------------- | ----------- | ---------------------------------------------------- |
| L1 Mat → L0A/L0B Cube panel                 | `TEXTRACT(dst, src, r, c)`                                     | `PIPE_MTE1` | `(r,c)` are fractal-aligned element offsets          |
| Walk K inside a super-panel (preferred)     | `TEXTRACT(_, _, k_step*baseK, 0)` or `(_, _, 0, k_step*baseK)` | `PIPE_MTE1` | GEMM-style; offset axis depends on layout (§2.1)     |
| Walk K via pointer rebase (helper-friendly) | `TASSIGN` rebase + `TEXTRACT(_, _, 0, 0)`                      | `PIPE_MTE1` | FA-style; byte offset must be one Cube panel along K |
| Sub-rectangle view of any tile              | `TASSIGN(view, base + off)`                                    | n/a         | Declare smaller tile type, no copy                   |
| UB ND → UB NZ (with `+1` pad)               | `TMOV(nzBuf, ndTile)`                                          | `PIPE_V`    | Destination must use `CompactMode::RowPlusOne`       |
| UB NZ → L1 NZ                               | `TINSERT(pMat, nzBuf, r, c)`                                   | `PIPE_MTE3` | Or wrap with `TPUSH/TPOP` over `TMPipe`              |
| GM NZ → L1 NZ                               | `TLOAD(matTile, gmNZ)`                                         | `PIPE_MTE2` | `GlobalTensor<..., Layout::NZ>` 5-D shape/stride     |

---

## 6. Common pitfalls

1. **Wrong `BLayout`/`SLayout` pair on a Mat tile** — `TMATMUL` silently reads garbage; `deduce_layout` returns `NONE` and the macro's `static_assert` fires only when used inside the matmul macro. Stick to the two canonical patterns in §1.
2. **Non-fractal-aligned `TEXTRACT` offset or `TASSIGN` byte offset** — must be a whole number of fractals. For NZ that is `16 * 16 * sizeof(DType)` along the inner dim; for K-panel rebases it is `Cube_K * outer_dim * sizeof(DType)`.
3. **Missing `CompactMode::RowPlusOne`** on the NZ scratch tile — kernel still functions but vector pipe stalls on `vsstb` bank conflicts.
4. **Reusing the NZ scratch before `TINSERT` drains** — always set/wait `PIPE_V → PIPE_MTE3` between `TMOV` and `TINSERT`.
5. **Confusing the K-axis offset** — A operands have K on cols → `col_off`; B operands have K on rows → `row_off`. See §2.1 table.
6. **L0 buffer overflow** — re-run `calculateFittingCubeK(Cube_M, Cube_N)` (or hand-check) after changing tile sizes; the 32 KiB ping-pong slot is fixed.
7. **Overlapping L1 `TASSIGN` regions** — there is no allocator. Hand-compute non-overlapping byte ranges (see GEMM `InitBuffers`).

---

## 7. Cross-references

- [pto-isa/instructions/tassign.md](../instructions/tassign.md) — `TASSIGN` aliasing semantics
- [pto-isa/instructions/tload.md](../instructions/tload.md) — Mat-tile loads with `Layout::NZ`
- [pto-isa/instructions/tquant-mxfp8.md §8](../instructions/tquant-mxfp8.md) — another `RowPlusOne` NZ producer
- [pto-isa/debug/isa_mapping/pto_isa_a5_mapping.md](../debug/isa_mapping/pto_isa_a5_mapping.md) — `TMOV ND→NZ RowPlusOne` lowering to `vlds + vsstb`
- [pto-as/tpush_tpop_st.md](../../pto-as/tpush_tpop_st.md) — `TINSERT_V2L1` and `TMPipe<MAT_FIFO>` dataflow
- [pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/](../../pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/) — `TEXTRACT` IR-level layout flips
- Source kernels:
  - FA: [`fa_performance_kernel.cpp`](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_kernel.cpp), [`fa_performance_dn_kernel.cpp`](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/fa_performance_dn_kernel.cpp), [`pto_macro_matmul.hpp`](../../../../pto-isa_3085/kernels/manual/a5/flash_atten/pto_macro_matmul.hpp)
  - GEMM: [`mxmatmul_performance_kernel.cpp`](../../../../pto-isa/kernels/manual/a5/matmul_mxfp8_performance/mxmatmul_performance_kernel.cpp)
