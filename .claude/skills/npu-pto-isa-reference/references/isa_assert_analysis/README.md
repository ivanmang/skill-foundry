# PTO-ISA Assert & Safety Check Analysis

> Analyzed from: `include/pto/npu/a5/`, `include/pto/npu/a2a3/`, `include/pto/common/`
> Date: 2026-05-13
> Source repo: `~/pto-isa-0513` (cloned from gitcode.com/cann/pto-isa)

---

## Overview

The PTO-ISA codebase uses two layers of safety checks:

1. **Static asserts** (`static_assert` / `PTO_STATIC_ASSERT`) — compile-time checks embedded in templated ISA implementations. These fire as compiler errors if the user instantiates an instruction with incorrect types, shapes, layouts, or memory locations. There are **~1,150+ static assert sites** across a5, a2a3, and common headers.

2. **Runtime asserts** (`PTO_CPU_ASSERT`) — active only in the CPU simulator (`include/pto/cpu/`). They check dynamic values (valid cols >= N, pointers not null, alignment) that cannot be known at compile time. There are **10 runtime assert sites** in cpu/.

Key constraint categories:
- **Data type checks**: valid dtypes per ISA (e.g., int8/half/float/uint32)
- **Layout checks**: row-major vs. fractal, NoneBox vs. RowMajor/ColMajor SFractal
- **TileType (Loc) checks**: Vec / Mat / Acc / Left / Right / Bias / Scaling
- **Shape/size checks**: Rows <= limit, Cols range, alignment to C0Size/16/512B
- **Cross-tile consistency**: src/dst same dtype, same shape, ValidRow <= Rows, ValidCol <= Cols
- **Synchronization checks**: pipe src != dst, cross-core event IDs, AutoToken rules
- **Memory/buffer checks**: UB size limits, fractal size alignment, GlobalTensor type

---

## Static Asserts (Compile-time)

### Category 1: Data Type Checks

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| TADD (a5) | TAdd.hpp:54 | `is_same_v<T, int32_t/uint32_t/float/...>` | Supported element types |
| TADD (a2a3) | TAdd.hpp:59 | `is_same<T, int32_t/int/int16_t/...>` | Note: a2a3 requires `int` alias, a5 does not |
| TSUB (a5/a2a3) | TSub.hpp | Same pattern as TADD | Supported types for subtraction |
| TMUL (a5/a2a3) | TMul.hpp | int32/uint32/float/half/... | Supported mul types |
| TDIV (a5) | TDiv.hpp:72 | int32/uint32/float/half/int16/uint16 | A5 adds uint32/uint16 vs A2A3 |
| TDIV (a2a3) | TDiv.hpp:55 | half/float16_t/float/int32/int | A2A3 narrower type set |
| TAND (a5) | TAnd.hpp:64 | `sizeof(T)==4 or 2 or 1` | b8/b16/b32 all supported |
| TAND (a2a3) | TAnd.hpp:75 | `sizeof(T)==2 or 1` | Only b16/b8 on A2A3 |
| TXOR (a5) | TXor.hpp:53 | uint8/int8/uint16/int16/uint32/int32 | Integer bitwise types |
| TTRANS (a5) | TTrans.hpp:741 | `sizeof(T)==4 or 2 or 1` | b8/b16/b32 |
| TTRANS (a2a3) | TTrans.hpp:791 | `sizeof(T)==4 or 2 or 1` | Same |
| TMATMUL (a5) | TMatmul.hpp:136 | CType in {int32_t, float}; AType/BType int8 or half/bf16 | Accumulator and input dtype combos |
| TMATMUL (a2a3) | TMatmul.hpp:80 | `(CType==int32&&A==int8&&B==int8) or (CType==float&&A==half&&B==half) or (A==bf16&&B==bf16)` | Strict matmul combo |
| TMatmulMX (a5) | TMatmul.hpp:107 | `(isFp4 or isFp8) && CType==float` | MX format only float acc |
| TQUANT (a5) | TQuant.hpp | bf16/half input; int8/uint8/fp4/fp8 output | Many quant format variants |
| TQUANT (a2a3) | TQuant.hpp:76 | float32 input; int8 sym or uint8 asym output | Simpler quant modes |
| TDEQUANT (a5) | TDeQuant.hpp | dst==paraType | Dst type must match para tile |
| TPRELU (a5) | TPrelu.hpp:53 | half or float only | No integer support |
| TRSQRT (a5) | TRsqrt.hpp | half/float or related | Floating-point only |
| TMov Bias/Scaling | TMov.hpp | int32/float (Bias); various (Scaling) | Fixpipe buffer type rules |
| TAXPY (a5) | TAxpy.hpp:85 | half/float/bf16 for T; T==U or (float,half) | Float types + cross-precision |
| TREM (a5) | TRem.hpp:102 | half/float/uint16/int16/int32 | Remainder supported types |
| TREM (a2a3) | TRem.hpp:125 | float/float32_t/int32 only | A2A3 narrower |
| TRANDOM (a5) | TRandom.hpp:150 | int32/uint32 | Integer random |
| THISTOGRAM (a5) | THistogram.hpp | DstT=uint32; IdxT=uint8; SrcT=uint16/uint32 | Fixed histogram types |
| TCI (a5) | Tci.hpp:24 | sizeof==4 or 2 | b16/b32 only |

### Category 2: Layout Checks

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| Most Vec BinOps (a5) | TAdd,TSub,TMul,etc. | `isRowMajor && src0/src1 isRowMajor` | All operands must be RowMajor |
| Most Vec BinOps (a2a3) | Same files | `isRowMajor` on dst/src | Same constraint |
| TTRANS (a5) | TTrans.hpp:747 | `SrcTile::isRowMajor` | Src must be RowMajor |
| TTRANS (a5) | TTrans.hpp:748-749 | `Cols * sizeof(T) % 32 == 0` | 32-byte alignment for both |
| TCOLEXPAND (a5) | TColExpand.hpp:30-32 | `isRowMajor && SFractal==NoneBox` | No boxed layouts |
| TCOLEXPAND (a2a3) | TColExpand.hpp:37-39 | Same | Same |
| TFILLPAD (a5) | TFillPad.hpp:203 | `!isRowMajor && SFractal==RowMajor` | Fractal tile for NZ fill |
| TINSERT Vec→Mat (a5) | TInsert.hpp:609 | `!SrcTileData::isRowMajor && SFractal==RowMajor` | NZ src fractal required |
| TEXTRACT (a5/a2a3) | TExtract.hpp | SFractal NZ/Zz/NoneBox rules | Various layout combos |
| TMov Fractal (a5) | TMov.hpp:356 | `isRowMajor && SFractal==NoneBox` → `SFractal==RowMajor` | Boxed src, fractal dst |
| TROWEXPAND (a5) | TRowExpand.hpp:31 | `SFractal==NoneBox` | No boxed input |
| TCOLREDUCEIDX (a5) | TColReduceIdx.hpp:29 | `SFractal==NoneBox` | Nd/Dn fractal only |
| TLOAD NZ tile (a5) | TLoad.hpp:206 | `SFractalSize==512` | NZ format 512B fractal |
| TSTORE NZ (a5) | TStore.hpp:248 | `staticShape[3]==FRACTAL_NZ_ROW` | 16-row fractal dimension |
| TRANDOM (a5) | TRandom.hpp:153 | `isRowMajor` | Row major destination |

### Category 3: TileType (Loc) Checks

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| Most Vec ops (a5/a2a3) | Various | `Loc==TileType::Vec` | Vec tile required for vector ISAs |
| TMATMUL (a2a3) | TMatmul.hpp:90-92 | Left=Left; Right=Right; Res=Acc | Strict cube tile types |
| TMATMUL (a5) | TMatmul.hpp:151 | Same | Same |
| TMov Acc→Vec (a5) | TMov.hpp:638,667 | `Dst::Loc==Vec` | Output must be Vec |
| TMov Scaling (a5) | TMov.hpp:688 | `Fp::Loc==Scaling` | FP tile must be Scaling type |
| TLOAD L1 (a5) | TLoad.hpp:1230 | `Loc==Mat` | L1 destination is Mat |
| TLOAD UB (a2a3) | TLoad.hpp:432 | `Loc==Vec or Mat` | UB tiles |
| TSTORE Acc (a5/a2a3) | TStore.hpp | `Loc==Acc` | Acc-only store variants |
| TINSERT Vec→Mat | TInsert.hpp:607-608 | `Dst==Mat; Src==Vec` | UB→L1 insert direction |
| TIMG2COL (a5) | TImg2col.hpp:108-109 | `ConvSrc==Mat; Dst==Left` | Conv tile requirements |
| TPush/TPop (a5) | TPush.hpp | FIFO type vs tile type combos | VEC_FIFO/MAT_FIFO/GM_FIFO |
| TALLOC/TFREE (a5) | TAlloc.hpp, TFree.hpp | `is_global_data_v<GlobalData>` | GM type for streaming |
| MGATHER (a5) | MGather.hpp:246-247 | `Dst==Vec; Idx==Vec` | Memory scatter/gather UB |
| MSCATTER (a5) | MScatter.hpp:367-368 | `Src==Vec; Idx==Vec` | Same |
| TTRANS Bias (a5) | TMov.hpp:36 | `Loc==Bias; Rows==1` | Single-row bias tile |
| TCI (a5) | Tci.hpp:26 | `Rows==1` | Single-row coefficient insert |

### Category 4: Shape / Size Checks

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| TLOAD L1 rows (a5) | TLoad.hpp:199 | `Rows <= 16384` | Max L1 rows |
| TLOAD L1 bytes (a5) | TLoad.hpp:200 | `Rows*Cols <= 512*1024` | Max 512KB L1 tile |
| TLOAD A2A3 rows | TLoad.hpp:70 | `Rows < 4096` | A2A3 stricter row limit |
| TSTORE cols range | TStore.hpp:551 | `Cols in [1, 4095]` | Hardware col limit |
| TSTORE rows range | TStore.hpp:552 | ND: Rows in [1, 8192]; NZ: exact | Layout-dependent limits |
| TMov Bias buffer | TMov.hpp:37-39 | `Cols*sizeof %BIAS_TABLE_UNIT==0; <= BIAS_TABLE_SIZE` | Bias buffer alignment |
| TMov Scaling buffer | TMov.hpp:71-73 | Alignment to FIXPIPE_BUFFER_UNIT; <= FIXPIPE_BUFFER_SIZE | Scaling buffer limits |
| TMRGSORT UB | TMrgSort.hpp | `(tmpSize+Src0Cols*elem) <= UB_SIZE` | Merge sort UB overflow |
| TMOV stride | TMov.hpp:124 | `dstStride*sizeof %C0_SIZE_BYTE==0; >0` | Stride must be C0-aligned |
| ValidRow/Col bounds | Many files | `ValidRow <= Rows; ValidCol <= Cols` | Tile valid shape in bounds |
| TEXTRACT alignment | TExtract.hpp | `srcRow/srcCol % 16==0` or `% c0Size==0` | Fractal row/col alignment |
| TQUANT VL padding | TQuant.hpp:1127 | `elemPerVL % StaticCols == 0` | VL-aligned column padding |
| TRANDOM rounds | TRandom.hpp:152 | `Rounds==10 or 7` | Only 7/10 rounds |
| TMATMUL K-alignment | TMatmul.hpp:108 | `TileLeft::Cols % BASEK==0` (64) | K dimension multiple of 64 |
| TMATMUL FP4 | TMatmul.hpp:110 | `Cols % 2 == 0` | FP4 K must be even |
| THISTOGRAM bins | THistogram.hpp:259,263,267 | Index rows == 1, 2, or 3 by byte mode | Fixed histogram index shapes |
| pto_tile.hpp | pto_tile.hpp:1423 | `Rows>0 && ValidRow<=Rows && Cols>0 && ValidCol<=Cols` | Base tile shape validity |
| pto_tile.hpp NZ | pto_tile.hpp:623-624 | `rows%16==0; cols%C0Size==0` | NZ layout alignment in constructor |
| TLOAD A2A3 fractal | TLoad.hpp:381 | `SFractalSize==512` | Fractal block size |
| TLOAD A2A3 rows/cols | TLoad.hpp:386,412 | `Rows<=16384; Cols<=16384` | Max tile dimensions |
| TAssign buffer check | tassign_check.hpp | capacity>0; tile_bytes<=capacity; end_addr<=capacity; alignment | Static buffer safety |
| TINSERT Rows/Cols fit | TInsert.hpp:520-522 | `SrcRows<=DstRows; SrcCols<=DstCols` | Src tile fits in dst |

### Category 5: Cross-tile Consistency

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| All BinOps (a5/a2a3) | TAdd,TSub,TMul,etc. | `is_same_v<T, Src0::DType> && is_same_v<T, Src1::DType>` | All operands same type |
| TTRANS (a5/a2a3) | TTrans.hpp | `sizeof(T)==sizeof(U)` | In/out same size |
| TFILLPAD | TFillPad.hpp | `sizeof(T)==sizeof(U)` | Src/dst same element size |
| TMOV (a2a3) | TMov.hpp:197 | `SrcRows==DstRows && SrcCols==DstCols` | Exact shape match |
| TMov Acc→Mat fractal | TMov.hpp:554 | Same | Shape must match |
| TMATMUL Bias type | TMatmul.hpp:203 | `Res::DType==Bias::DType` | Bias type matches output |
| TCONCAT (a5/a2a3) | TConcat.hpp | Data types all same | Concat operand consistency |
| TRESHAPE (a2a3) | TReshape.hpp:41-48 | Same Loc; total bytes match; SFractal compatibility | Reshape safety |
| TALIAS (a2a3) | TAlias.hpp:45-51 | Same Loc; same total bytes; SFractal rules | View safety |
| TEXTRACT Vec→Vec | TExtract.hpp:727 | `DstT==SrcT` | Same type for sub-tile extract |
| TINSERT Stride | TInsert.hpp:221-223 | `RowStride*sizeof %BLOCK_BYTE_SIZE==0` | 32-byte alignment |
| TROWREDUCE | TRowReduce.hpp | `idx || Dst::DType==In::DType` | Type match unless index mode |
| TROWEXPAND types | TRowExpand.hpp | `Dst::DType==In::DType` | Expand preserves type |

### Category 6: Synchronization Checks (TSync)

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| TSYNC single op (a2a3) | TSync.hpp:39 | `pipe==PIPE_V` | Single-op TSYNC only for Vec pipe |
| TSYNC pipe pair (a5/a2a3) | TSync.hpp | `SrcOp!=DstOp; dstPipe!=srcPipe` | Can't sync same pipe to itself |
| TSYNC cross-core (a5/a2a3) | TSync.hpp | `!IsCrossCore || !AutoToken` | Cross-core needs manual EventID |
| TSYNC intra-core (a5) | TSync.hpp:122,131 | `!IsCrossCore` for intra-core paths | Mode consistency |
| TSYNC cross-core ID (a5/a2a3) | TSync.hpp | `CrossCoreId!=0xff` | Reserved ID check |
| TSYNC pipe ALL (a5) | TSync.hpp:57-58 | `IsCrossCore || srcPipe!=PIPE_ALL` | PIPE_ALL only for cross-core |
| TSYNC_CUSTOM (a5/a2a3) | TSync_Custom.hpp | `ConsumerOp==TLOAD; is_cube_to_vec or vec_to_cube` | Custom sync pipe direction |
| TPUSH pipe (a5) | TPush.hpp:36 | `is_c2v or is_v2c or is_both or is_both_gm` | Valid pipe direction for push |
| TPUSH pipe (a2a3) | TPush.hpp:40 | Same but no `is_both_gm` | A2A3 lacks GM FIFO direction |
| TPUSH/TPOP GM (a5) | TPush.hpp:658,880 | `is_c2v_gm or is_v2c_gm or is_both_gm` | GM stream requires GM pipe |
| TPOP (a2a3) | TPop.hpp:63 | `is_c2v or is_v2c or is_both` | Same as TPush a2a3 |

### Category 7: GlobalTensor & Memory Type Checks

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| TLOAD (a5) | TLoad.hpp:836 | `sizeof(TileData::DType)==sizeof(GlobalData::DType)` | DType size must match |
| TSTORE (a5) | TStore.hpp:162 | Same | Same |
| TLOAD layout (a5) | TLoad.hpp:184 | `ND && Rows<=16384` or NZ constraints | Layout-specific limits |
| TSTORE type (a2a3) | TStore.hpp:267 | `T==__gm__ half/float/int32/...` | GM pointer type constraint |
| TALLOC (a5) | TAlloc.hpp:43 | `is_global_data_v<GlobalData>` | Must be GlobalTensor, not raw ptr |
| TASSIGN (a2a3) | TAssign.hpp:22-30 | Tile→int address; GlobalTensor→pointer; DType match | Address type safety |
| MGATHER/MSCATTER | MGather/MScatter.hpp | `GlobalTable::DType == __gm__ T` | Table pointer type |
| TIMG2COL layout | TImg2col.hpp:110 | `ConvLayout==NC1HWC0 or NDC1HWC0` | Convolution layout only |

---

## Runtime Asserts (PTO_CPU_ASSERT)

Runtime asserts exist only in `include/pto/cpu/` (CPU simulator). On NPU hardware, `PTO_CPU_ASSERT` is a no-op (`((void)0)`).

| ISA / Function | File | Assert Condition | What it checks |
|---|---|---|---|
| THISTOGRAM | cpu/THistogram.hpp:32,79 | `dst.GetValidCol() >= 256` | Minimum 256-bin histogram |
| SET_IMG2COL_RPT | cpu/SetImg2colRpt.hpp:18 | `src.GetRepeatTime() >= 0` | Metadata must be initialized |
| TRANDOM | cpu/TRandom.hpp:72 | `key!=nullptr && counter!=nullptr` | Null pointer check |
| TQUANT MX rows/cols | cpu/TQuant.hpp:218 | `rows%16==0 && groupCols%2==0` | MX alignment at runtime |
| TQUANT INT8 asym | cpu/TQuant.hpp:328 | `offset!=nullptr` | Offset required for asymmetric |
| TQUANT MX tiles | cpu/TQuant.hpp:357 | `exp!=nullptr && max!=nullptr && scaling!=nullptr` | All MX tiles present |
| TQUANT MX cols | cpu/TQuant.hpp:361 | `cols%32==0` | CPU sim MX column alignment |
| TQUANT MXFP8 NZ | cpu/TQuant.hpp:414 | `exp_zz!=nullptr` | NZ mode exponent tile required |
| SETFMATRIX | cpu/SetFmatrix.hpp:18 | `FmapH>0 && FmapW>0` | Feature map dimensions positive |

---

## Per-ISA Summary

### TLOAD
- **A5**: Rows ≤ 16384, Rows×Cols ≤ 512KB; NZ requires SFractalSize==512; DType size must match GM; NC1HWC0/FRACTAL_Z layouts for Conv; A5 supports wider layout options including DN
- **A2A3**: Stricter: Rows < 4096; NZ SFractalSize must be 512; staticShape[0-2]==1 for NZ/DN/Zz loads; Cols ≤ 16384 for row-expand mode

### TSTORE
- **A5**: Cols in [1,4095]; ND rows [1,8192]; NZ requires shape[3]==FRACTAL_NZ_ROW; Acc source only for acc-store variants; supports Vec/Acc sources
- **A2A3**: Same Cols range; same row limits; NZ shape checks; Acc-only for acc variants; `__gm__` pointer type checked

### TMATMUL
- **A5**: CType in {int32, float}; INT8×INT8 or half×half or bf16×bf16; FP4/FP8 MX formats (A5-only); K must be multiple of BASEK=64; FP4 K must be even; Bias type matches res
- **A2A3**: INT8×INT8→int32 or half×half→float or bf16×bf16→float; Left/Right/Acc tile types enforced; Bias type matches res; no MX formats

### TADD / TSUB / TMUL / TDIV
- **A5**: int32/uint32/float/half/bf16/int16/uint16/int8/uint8; All tiles must be RowMajor; types must match across src0/src1/dst
- **A2A3**: int32/int/int16/uint16/half/float16_t/float; `int` alias explicitly included; row-major enforced

### TMOV
- **A5**: Many variants: Bias (Rows==1, C0-aligned size), Scaling, Acc→Vec (mode enum), fractal extract/insert; more layout combos available
- **A2A3**: Bias (Rows==1, BURST_LEN_UNIT alignment), Scaling (uint64_t), Acc→Mat fractal, FP scaling tile

### TLOAD/TSTORE NZ (shared)
- `staticShape[3] == FRACTAL_NZ_ROW (16)` 
- `staticShape[4] == c0ElemCount` (varies by dtype: 32 for b16, 16 for b32)

### TGATHER / TSCATTER
- **A5**: 8/16/32-bit types; int32/uint32 index type; row major; matching type size; GT/EQ compare mode for conditional gather
- **A2A3**: Only 16/32-bit types; b32 index; narrower type support

### TSYNC
- **A5**: Supports PIPE_MTE2/MTE3/ALL for single-op mode; cross-core uses PIPE_ALL; manual EventID required for cross-core
- **A2A3**: Single-op only for PIPE_V; same cross-core rules; no PIPE_ALL for intra-core

### TQUANT
- **A5**: Rich: MXFP4/MXFP8/INT8/INT4 quantization; bf16/half input; many output formats; VL-alignment checks
- **A2A3**: INT8 only (sym/asym); float32 input required; simpler

### MGATHER / MSCATTER (A5-only)
- Valid dtypes via `IsValidGatherDType<T>` trait; int32/uint32 index type; `GlobalTable::DType==__gm__ T`; source/destination must be Vec tiles; Coalesce::Row shape checks

---

## Key Patterns & Observations

### 1. Consistent Constraint Patterns
Every ISA follows a similar check order:
1. Data type validity (dtype enum check)
2. Cross-tile type consistency (src/dst same dtype)  
3. TileType (Loc) check (Vec/Mat/Acc)
4. Layout check (isRowMajor, SFractal)
5. Shape bounds (ValidRow ≤ Rows, ValidCol ≤ Cols)

### 2. A5 vs. A2A3 Differences

| Aspect | A5 | A2A3 |
|---|---|---|
| Row limit (TLOAD) | ≤ 16384 | < 4096 |
| TAND dtype | b8/b16/b32 | b8/b16 only |
| TDIV dtype | wider (int32/uint32/float/half/int16/uint16) | narrower (half/float/int32) |
| MX formats | MXFP4/MXFP8 (TMatmulMX, TQuant) | Not present |
| Quantization | INT4/INT8/MX multi-mode | INT8 sym/asym only |
| TSYNC single-op | PIPE_MTE2/MTE3/ALL | PIPE_V only |
| TPUSH/TPOP | GM FIFO supported | No GM FIFO |
| MGATHER/MSCATTER | Present | Not present |
| TRandom | Present | Not present |
| THISTOGRAM | Present | Not present (or limited) |
| TDECONV/TRSQRT | Present | Limited |
| TMov AccToVec | SingleModeVec0/Vec1 enum | Different variant |
| TLOAD layout types | ND/NZ/DN/NC1HWC0/FRACTAL_Z/MX_* | ND/NZ/DN/NC1HWC0/FRACTAL_Z |
| int alias | Not used | `int` alongside `int32_t` |

### 3. Common Fractal Layout Patterns
- **NZ format**: requires `staticShape[3]==16 (FRACTAL_NZ_ROW)` and `staticShape[4]==c0ElemCount`
- **RowMajor fractal (Acc output)**: `!isRowMajor && SFractal==RowMajor`
- **ColMajor fractal (B matrix)**: `SFractal==ColMajor && isRowMajor`
- **NoneBox (standard ND)**: `isRowMajor && SFractal==NoneBox`

### 4. Notable Gaps
- **PTO_CPU_ASSERT coverage is thin**: Only 10 sites in `cpu/`, mostly in TQuant, THistogram, TRANDOM. Most dimension/alignment checks rely solely on static_assert.
- **Dynamic shape validation**: ValidRow/ValidCol are DYNAMIC in many tiles; static checks can only verify bounds when values are compile-time known.
- **No runtime shape checks for TLOAD/TSTORE**: The critical memory access ISAs have no CPU-side runtime shape validation beyond what's caught at compile time.
- **A2A3 lacks newer ISAs**: MGATHER, MSCATTER, THISTOGRAM, TRANDOM, full TQUANT MX are A5-only.

### 5. PTO_STATIC_ASSERT Macro
`PTO_STATIC_ASSERT` (defined in `common/type.hpp`) wraps `static_assert` and prepends `[PTO][SA]` to messages, making compiler errors easier to grep. Used primarily in `TSync.hpp` (pipe synchronization) and `common/utils.hpp` (mask index check).

---

## File Statistics

| Directory | .hpp files | assert sites |
|---|---|---|
| npu/a5/ | ~119 | ~780 |
| npu/a2a3/ | ~108 | ~420 |
| common/ | 15 | ~50 |
| cpu/ (runtime) | N/A | 10 (PTO_CPU_ASSERT) |
| **Total** | **~242** | **~1,260** |
