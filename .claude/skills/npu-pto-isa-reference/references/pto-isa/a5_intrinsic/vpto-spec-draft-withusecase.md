# VPTO Spec

Updated: 2026-03-23 (with use case examples)

> **Note:** This draft adds use case examples (marked with `#### Use Case:`)
> after relevant ISA sections, plus new sections for ops currently in the
> inventory but not yet surfaced as `pto.v*` families. Based on real
> implementations from `pto-isa/include/pto/npu/a5/` and AscendC `dav_c310/`.

## Table Of Contents

- [Overview](#overview)
- [A5 VecCore Profile](#a5-veccore-profile)
- [Architectural State](#architectural-state)
- [Core Types](#core-types)
- [Address Space Conventions](#address-space-conventions)
- [Element Type Constraints](#element-type-constraints)
- [Special Types](#special-types)
- [Tokens And Control Fields](#tokens-and-control-fields)
- [A5 Instruction Inventory](#a5-instruction-inventory)
- [1. Sync And Resource Control](#1-sync-and-resource-control)
- [2. Vector Thread And Loop Control](#2-vector-thread-and-loop-control)
- [3. Vector, Predicate, And Align Loads](#3-vector-predicate-and-align-loads)
- [4. Vector, Predicate, And Align Stores](#4-vector-predicate-and-align-stores)
- [5. Reduction, Conversion, And Sort](#5-reduction-conversion-and-sort)
- [6. Vector Arithmetic And Unary Math](#6-vector-arithmetic-and-unary-math)
- [7. Compare, Select, And Predicate Construction](#7-compare-select-and-predicate-construction)
- [8. Data Rearrangement And Transpose](#8-data-rearrangement-and-transpose)

## Overview

This document defines the VPTO ISA contract for the A5 VecCore profile used by
PTOAS. VPTO preserves ISA-visible behavior while removing binary encodings and
making selected hidden state explicit in SSA form.

## A5 VecCore Profile

This profile is limited to the A5 VecCore instruction and register surface. It
models the vector core itself, the scalar-side control that launches or
configures vector execution, and the Vector tile buffer storage seen by VecCore
load, store, sort, and histogram instructions.

Enabled A5 extensions in this profile: `Basic Set`, `int8 add Extension`, `int16 add Extension`, `int16 mul Extension`, `int16 redux Extension`, `int redux Extension`, `F32 Extension`, `FMIX Extension`, `S64 Extension`, `BF16 Extension`, `Sort F32 Extension`, `HIST Extension`, `S64 CVT Extension`, `BF16 CVT Extension`, `HiF8 CVT Extension`, `FP8 CVT Extension`, `FP4 CVT Extension`.

The programmer's model has three structural domains:

- Main-scalar control domain: launches vector-thread work, pushes parameter
  buffers, configures loop topology, configures address generation, and stores
  or clears selected SPR state.
- Vector-thread execution domain: executes VecCore instructions over vector
  registers, predicate state, align state, shared-register inputs, and selected
  SPR state.
- Vector tile buffer domain: holds the byte-addressed storage consumed and
  produced by VecCore loads, stores, gather, sort, and histogram families.

PTOAS compiles mixed tiles, vectors, and scalars by preserving that structural
boundary. `pto.t*` tile ops and `!pto.tile_buf<loc=vec,...>` describe tiled
views of the same Vector tile buffer storage that `pto.v*` families address
through `!llvm.ptr<6>`. Scalar and shared-register state remain architectural
state, not compiler-internal decoration.

## Architectural State

The A5 VecCore profile in this document uses the following architectural state:

- Vector registers: carried in VPTO as `!pto.vreg<NxT>` values.
- Predicate registers: carried in VPTO as `!pto.mask` values.
- Align state: carried in VPTO as `!pto.align` values for unaligned load and
  store streams.
- Shared registers and scalar registers: carried in VPTO as integer or pointer
  SSA operands whose width matches the consuming ISA family.
- Address-register and SPR state: modeled as explicit operands, attributes, or
  store/clear effects rather than hidden compiler temporaries.
- Vector tile buffer storage: addressed through `!llvm.ptr<6>` and shared with
  the tile-world `loc=vec` storage model.

Core SPRs listed for this profile:
`BLOCKDIM`, `BLOCKID`, `CLOCK`, `COREID`, `FFTS_THREAD_DIM`, `FFTS_THREAD_ID`, `LANEID`, `LANEMASK_EQ`, `LANEMASK_GE`, `LANEMASK_GT`, `LANEMASK_LE`, `LANEMASK_LT`, `SUBBLOCKDIM`, `SUBBLOCKID`, `SYS_VA_BASE`, `VECCOREID`, `VTHREADDIM.x`, `VTHREADDIM.y`, `VTHREADDIM.z`, `VTHREADID.x`, `VTHREADID.y`, `VTHREADID.z`, `PC`, `WARP_STACK_SIZE`

Vector SPRs listed for this profile:
`VPC`, `VL`, `SQZN`, `AR`, `VMS4_SR`, `CTRL`, `PAD_CNT_NDDMA`, `PAD_VAL_NDDMA`, `LOOP0_STRIDE_NDDMA`, `LOOP1_STRIDE_NDDMA`, `LOOP2_STRIDE_NDDMA`, `LOOP3_STRIDE_NDDMA`, `LOOP4_STRIDE_NDDMA`

## Core Types

- `vreg<T>`: `!pto.vreg<NxT>`
  Fixed-width VPTO vector type with total width exactly 256 bytes.
- `mask`: `!pto.mask`
  Opaque predicate-register type. Predicate granularity is defined by the
  consuming or producing ISA family, not by a type parameter.
- `align`: `!pto.align`
  Opaque align-state carrier for unaligned VecCore load and store streams.
- `buf`: buffer-like LLVM pointer type accepted by the dialect.
- `idx`: `index`
- `i32`: `i32`
- `i64`: `i64`

VPTO is an ISA-level contract without an encoding layer. Each `pto.v*` op below
preserves the visible ISA behavior of one A5 VecCore instruction or instruction
family, with only encoding details removed and with hidden state updates made
explicit where SSA needs them.

## Address Space Conventions

| `AS` | PTO mnemonic | Working interpretation in this spec |
|------|--------------|-------------------------------------|
| `0` | `Zero` | Default or unspecified pointer space; treated as GM-like by the current verifier |
| `1` | `GM` | Global Memory |
| `6` | `VEC` | Vector tile buffer |

This profile uses `!llvm.ptr<6>` for Vector tile buffer storage. A `loc=vec`
`!pto.tile_buf` value is a tile-shaped view of the same storage, not a separate
memory system.

## Element Type Constraints

- `!pto.vreg<NxT>` requires `N * bitwidth(T) = 2048`.
- `T` denotes the element type accepted by the named ISA family. In this A5
  profile that includes integer and floating-point lane types such as `i8`,
  `i16`, `i32`, `i64`, `f16`, `bf16`, and `f32`, subject to each op family's
  narrower legality rules.
- Conversion families use exact source and destination pairings from the A5
  profile inventory. `pto.vcvt` is not a free-form bitcast.
- Offset and index vectors use integer element types.
- Reduction families may place a scalar reduction result in the low lane of a
  vector-shaped carrier and zero-fill the remaining lanes.

## Special Types

### `!pto.mask`

`!pto.mask` models an A5 predicate register. It is not an integer vector.
Predicate granularity comes from the instruction family. In this profile it is
produced by predicate-load families and consumed by predicate-store,
stateful-store, reduction-compression, and histogram families.

### `!pto.align`

`!pto.align` models the A5 align-state carrier used by `VLDAS`, `VLDU` /
`VLDUS` / `VLDUI`, `VSTA` / `VSTAI` / `VSTAS`, `VSTU` / `VSTUI`, `VSTUS`,
`VSTUR`, and `VSTAR`. It is explicit in VPTO so the unaligned stream state is
visible to verification and lowering.

## Tokens And Control Fields

This profile uses the following control tokens and fields in op syntax:

- `SRC_PIPE`, `DST_PIPE`, `EVENT_ID`: synchronization channel selectors used by
  `pto.vset_flag` and `pto.vwait_flag`.
- `DIST`: distribution selector used by aligned vector load and store families
  and predicate load and store families.
- `MODE`: post-update or family submode selector used by stateful stores.
- `ROUND_MODE`, `SAT_MODE`, `PART_MODE`: conversion control fields used by
  `pto.vcvt`.
- `layer`, `last`, `target_mode`, and `dispatch`: loop and fetch-control fields
  that preserve the scalar-side VecCore launch contract.

## A5 Instruction Inventory

The A5 VecCore profile in this document is limited to the ISA instructions and special registers listed below. Every instruction not enumerated here is outside this profile.

### Vector Control And Sync

- Basic Set: `MOVEMASK`, `MOVEVA`, `LDVA`, `PUSH_PB`, `VFI`, `VF`, `VF_SIMT`, `VFI_RU`, `VF_RU`, `RELEASE_PBID`, `MOV_UB_TO_UB`, `MOV_VSPR`, `VLOOPv2`, `VAG`, `VTRANSPOSE` (`b16`), `VBS32` (`f16`), `VMS4v2` (`f16`), `VNCHWCONV` (`b8`, `b16`, `b32`)
- Sort F32 Extension: `VBS32` (`f32`), `VMS4v2` (`f32`)
- Block Sync Extension: `WAIT_FLAG_DEV_V`, `WAIT_FLAG_DEVI_V`, `SET_CROSS_CORE_V`
- BUFID Extension: `GET_BUF_V`, `GET_BUFI_V`, `RLS_BUF_V`, `RLS_BUFI_V`
- MIX-MODE Extension: `SET_INTRA_BLOCK_V`, `SET_INTRA_BLOCKI_V`, `WAIT_INTRA_BLOCK_V`, `WAIT_INTRA_BLOCKI_V`
- DFX Extension: `DFX_REGION_V`

### Scalar Control And Memory Inventory

- control_flow: `BRANCH_IND`, `BRANCH`, `CALL`, `CALLI`, `CALL_IND`, `END_DVG`, `END`, `RET`, `START_DVG`
- misc: `BREV`, `CLZ`, `MOV`, `MOVI`, `P2R`, `POPC`, `PRMT`, `R2P`, `S2R`, `S2RL`, `SEL`
- sync_and_barrier: `BAR.THREAD_BLOCK`, `JOIN`, `NOP`, `MEMBAR`
- stores_and_cache: `DCCI`, `ST`, `STG`, `STK`, `STS`
- warp_collective: `REDUX`, `SHFL`, `VOTE.ballot`, `VOTE`

### Inner-Scalar Control Inventory

- control: `SJUMP`, `SJUMPI`, `SNOP`, `SEND`, `FORK`

### Vector Load Inventory

- Supported mnemonics: `VLD`, `VLDS`, `VLDI`, `VLDA`, `VLDAS`, `VLDU`, `VLDUS`, `VLDUI`, `VSLDB`, `PLD`, `PLDS`, `PLDI`, `VGATHERB`

### Vector Store Inventory

- Supported mnemonics: `VST`, `VSTI`, `VSTS`, `VSTA`, `VSTAI`, `VSTAS`, `VSTU`, `VSTUI`, `VSTUS`, `PST`, `PSTS`, `PSTI`, `VSTUR`, `VSTAR`, `SPRSTI`, `SPRSTS`, `SPRCLR`

### Vector Move And Predicate Logic Inventory

- No additional A5 VecCore instructions are listed in this category.

### Vector Arithmetic Inventory

- No additional A5 VecCore instructions are listed in this category.

### Vector Reduction Inventory

- `VSQZ`: `b8`, `b16`, `b32`
- `VUSQZ`: `b8`, `b16`, `b32`
- `VCADD`: `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- `VCMAX`: `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- `VCMIN`: `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- `VCGADD`: `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- `VCGMAX`: `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- `VCGMIN`: `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- `VCPADD`: `f16`, `f32`
- `DHISTv2`: `base`
- `CHISTv2`: `base`

### Vector Convert Inventory

- `VCVTFI`: `f322s16`, `f322s32`, `f322s64`, `f162u8`, `f162s8`, `f162s16`, `f162s32`, `f162s4`, `bf162s32`
- `VCVTFF`: `f322f16`, `f322bf16`, `f322HiF8`, `f322e4m3`, `f322e5m2`, `f162f32`, `f162bf16`, `f162HiF8`, `bf162f32`, `bf162f16`, `HiF82f32`, `HiF82f16`, `e4m32f32`, `e5m22f32`
- `VCVTFF2`: `e2m12bf16`, `e1m22bf16`, `bf162e2m1`, `bf162e1m2`
- `VCVTIF`: `s42f16`, `s42bf16`, `u82f16`, `s82f16`, `s162f32`, `s162f16`, `s322f32`, `s642f32`
- `VCVTII`: `u82u16`, `u82u32`, `s82s16`, `s82s32`, `u162u8`, `u162u32`, `s162u8`, `s162u32`, `s162s32`, `u322u8`, `u322u16`, `u322s16`, `s322u8`, `s322u16`, `s322s16`, `s322s64`, `s642s32`, `s42s16`, `s162s4`

Instructions that appear in the inventory but do not yet have a standalone `pto.v*` heading below are still part of the A5 ISA profile. This document records them in the inventory and keeps the detailed SSA contract only for the currently surfaced VPTO families.

## 1. Sync And Resource Control

These ops execute in the scalar-control domain and affect later VecCore
execution through ordering, resource ownership, or parameter-buffer state.

### `pto.vset_flag`

- covered ISA mnemonics:
  `SET_CROSS_CORE_V`, `SET_INTRA_BLOCK_V`, `SET_INTRA_BLOCKI_V`
- syntax:
  `pto.vset_flag["SRC_PIPE", "DST_PIPE", "EVENT_ID"]`
- operand roles:
  `"SRC_PIPE"` names the producer pipeline or source side of the flag,
  `"DST_PIPE"` names the consumer pipeline or destination side of the flag,
  and `"EVENT_ID"` names the architecturally visible event channel.
- data types:
  `SRC_PIPE`, `DST_PIPE`, and `EVENT_ID` are symbolic ISA selectors carried as
  string attributes in VPTO.
- ISA family:
  `SET_CROSS_CORE_V` / `SET_INTRA_BLOCK_V` / `SET_INTRA_BLOCKI_V`
- semantics:
  Publishes one synchronization event from `SRC_PIPE` to `DST_PIPE`. The event
  becomes visible to the matching wait instruction on the named channel and
  orders the corresponding producer and consumer domains exactly as the ISA
  flag form specifies. Immediate and register-configured forms are both carried
  by the same VPTO event triple; VPTO removes the encoding difference but not
  the synchronization effect.

### `pto.vwait_flag`

- covered ISA mnemonics:
  `WAIT_FLAG_DEV_V`, `WAIT_FLAG_DEVI_V`, `WAIT_INTRA_BLOCK_V`, `WAIT_INTRA_BLOCKI_V`
- syntax:
  `pto.vwait_flag["SRC_PIPE", "DST_PIPE", "EVENT_ID"]`
- operand roles:
  `"SRC_PIPE"` names the producer side being observed, `"DST_PIPE"` names the
  consumer side that is stalled, and `"EVENT_ID"` selects the architecturally
  visible event channel.
- data types:
  `SRC_PIPE`, `DST_PIPE`, and `EVENT_ID` are symbolic ISA selectors carried as
  string attributes in VPTO.
- ISA family:
  `WAIT_FLAG_DEV_V` / `WAIT_FLAG_DEVI_V` / `WAIT_INTRA_BLOCK_V` / `WAIT_INTRA_BLOCKI_V`
- semantics:
  Blocks the consumer side until the matching event published for the same
  `(SRC_PIPE, DST_PIPE, EVENT_ID)` tuple is observed. The wait does not retire
  early, and it preserves the ISA ordering relation between the producer and
  consumer domains. Immediate and register-configured wait forms differ only in
  encoding; the visible synchronization contract is the same.

### `pto.vget_buf`

- covered ISA mnemonics:
  `GET_BUF_V`, `GET_BUFI_V`
- syntax:
  `pto.vget_buf "PIPE_*", %buf_id, %mode : i64, i64`
- operand roles:
  `"PIPE_*"` selects the owning pipeline, `%buf_id` is the requested buffer
  identifier or immediate-selected slot, and `%mode` carries the ISA-defined
  acquisition mode bits.
- ISA family:
  `GET_BUF_V` / `GET_BUFI_V`
- semantics:
  Acquires the named VecCore buffer resource on the selected pipeline. The
  operation reserves the ISA-defined slot or token selected by `%buf_id` and
  `%mode`, and later instructions may rely on that reservation until the
  matching release completes.

### `pto.vrls_buf`

- covered ISA mnemonics:
  `RLS_BUF_V`, `RLS_BUFI_V`
- syntax:
  `pto.vrls_buf "PIPE_*", %buf_id, %mode : i64, i64`
- operand roles:
  `"PIPE_*"` selects the owning pipeline, `%buf_id` is the buffer identifier
  or immediate-selected slot being released, and `%mode` carries the ISA-defined
  release mode bits.
- ISA family:
  `RLS_BUF_V` / `RLS_BUFI_V`
- semantics:
  Releases the previously held VecCore buffer resource selected by `%buf_id`
  and `%mode` on the chosen pipeline. After retirement, later acquisition ops
  may reuse that resource exactly as the ISA permits.

## 2. Vector Thread And Loop Control

These ops launch vector-thread work, define loop topology, configure address
progression, or store and clear architecturally visible SPR state.

### `pto.vthread_fetch`

- covered ISA mnemonics:
  `VFI`, `VF`, `VF_SIMT`, `VFI_RU`, `VF_RU`
- syntax:
  `pto.vthread_fetch %target, %instr_count {target_mode = "pc_rel|absolute", dispatch = "scalar|simt", pbid = %pbid?} : T, i16`
- operand roles:
  `%target` is either the relative vector-PC delta or the absolute vector-PC
  start address, `%instr_count` is the unsigned instruction count of the fetched
  vector body, `dispatch` selects ordinary vector-thread execution versus the
  SIMT dispatch form, and `pbid` names the parameter-buffer resource attached to
  RU forms.
- data types:
  `%target` is a signed 16-bit PC-relative displacement for `VFI`-family forms
  and a scalar absolute address for `VF`-family forms. `%instr_count` is an
  unsigned 16-bit count.
- semantics:
  Starts one vector-thread fetch window. For `target_mode = "pc_rel"`, the
  fetched vector PC equals `sign_extend(target * 4) + PC_of_main_scalar`, where
  `PC_of_main_scalar` is the address of the first 4-byte slot of the fetch
  instruction. For `target_mode = "absolute"`, the fetched vector PC equals
  `%target`. RU forms additionally bind the fetch to `PBID`. `dispatch = "simt"` preserves the ISA SIMT launch behavior of `VF_SIMT`.
- assertions and exceptions:
  One fetch op launches exactly one vector body. `%instr_count` MUST match the
  ISA-visible body length that follows the fetch target.

### `pto.vparam_buffer`

- covered ISA mnemonics:
  `PUSH_PB`, `RELEASE_PBID`
- syntax:
  `pto.vparam_buffer "push" %xd, %xn, %xm, %xt : T, T, T, T`
  `pto.vparam_buffer "release" %pbid : T`
- operand roles:
  `%xd`, `%xn`, `%xm`, and `%xt` are the four scalar words pushed into the
  parameter buffer in order; `%pbid` is the parameter-buffer identifier being
  released.
- data types:
  Push consumes four scalar register-width words and writes one 256-bit PB
  entry. Release consumes one scalar resource identifier.
- semantics:
  `push` writes `{%xt, %xm, %xn, %xd}` into the next vector-thread parameter
  buffer entry. In a multi-push parameter sequence, the lowest 32 bits of the
  first pushed word are the SREG update bitmap; each set bit names one pair of
  16-bit SREGs to initialize, and the reserved bitmap bits for the special SREG
  slots, including the low pair and the final two pairs, MUST remain clear.
  Additional pushes extend the same PB slot and do not carry a new bitmap.
  `release` returns a previously used parameter-buffer identifier so software
  may reuse that slot after the retained-parameter sequence is finished.

### `pto.vloop`

- covered ISA mnemonics:
  `VLOOPv2`
- syntax:
  `pto.vloop %count, %instr_count {layer = i4, last = true|false} : T, i16`
- operand roles:
  `%count` is the unsigned loop trip count, `%instr_count` is the instruction
  count of the loop body, and `layer` plus `last` describe the ISA nesting
  topology for this loop header.
- data types:
  `%count` is a 16-bit unsigned loop count. `%instr_count` is a non-zero 16-bit
  unsigned body length.
- semantics:
  Begins one counted hardware vector loop at the selected loop layer. If `%count`
  is zero, the loop body is skipped. Otherwise the vector thread executes the
  next `%instr_count` instructions `%count` times using the ISA loop nesting and
  loop-boundary rules of `VLOOPv2`.
- assertions and exceptions:
  `%instr_count` MUST be non-zero. The `layer` / `last` fields MUST encode a
  valid nesting topology. The bound register used by the loop MUST NOT be
  post-updated inside that loop body. There MUST NOT be any `SJUMP`, `SJUMPI`,
  or `SEND` instruction inside the loop body.

### `pto.vaddr_gen`

- covered ISA mnemonics:
  `VAG`
- syntax:
  `pto.vaddr_gen %ad, %i1_stride, %i2_stride, %i3_stride, %i4_stride : T, T, T, T, T`
- operand roles:
  `%ad` is the destination address-register state, and the four stride operands
  are the loop-layer contributions for `i1` through `i4`.
- data types:
  The stride operands are unsigned shared-register values interpreted in address
  units for the corresponding loop layer.
- semantics:
  Defines the affine address evolution used by vector load/store instructions:
  `Ad = const1*i1 + const2*i2 + const3*i3 + const4*i4`, omitting absent outer
  layers. When multiple declarations target the same address register, the last
  declaration overwrites earlier ones.
- assertions and exceptions:
  `VAG` MUST be outside `VLOOPv2` bodies. Its source shared registers are drawn
  from the architecturally fixed `S0..S31` set and preserve the ISA even-ID
  rule for 32-bit address contributions. When the address register is also used
  by post-update load/store forms, the resulting address stream MUST remain
  consecutive across loop boundaries.

### `pto.vspr_store`

- covered ISA mnemonics:
  `SPRSTI`, `SPRSTS`, `SPRCLR`
- syntax:
  `pto.vspr_store "store_imm" %spr, %base, %offset {post_update = true|false}`
  `pto.vspr_store "store_reg" %spr, %base, %offset_reg {post_update = true|false}`
  `pto.vspr_store "clear" %spr`
- operand roles:
  `%spr` is the special register being stored or cleared, `%base` is the base
  address shared register, `%offset` is the signed immediate displacement,
  `%offset_reg` is the signed byte displacement from a shared register, and
  `post_update` selects whether the base register is updated after the store.
- data types:
  `%base` is a shared-register address value, `%offset` is a signed 8-bit
  immediate scaled by the stored-SPR width, and `%offset_reg` is a signed
  32-bit byte displacement.
- semantics:
  Stores the selected SPR to memory at the architecturally addressed location or
  clears the SPR to zero. If `post_update` is set, the base register itself is
  used as the store address and then advanced by the scaled immediate or by the
  register offset.
- assertions and exceptions:
  The access address MUST satisfy the alignment requirement of the named SPR.
  Current ISA text only admits `AR` as the stored or cleared SPR in this family.

### `pto.vmove_ub`

- covered ISA mnemonics:
  `MOV_UB_TO_UB`
- syntax:
  `pto.vmove_ub %dst, %src, %config : T, T, T`
- operand roles:
  `%dst` and `%src` are Vector tile buffer addresses, and `%config` is the ISA-defined control
  word that determines the transfer submode.
- data types:
  `%dst` and `%src` are Vector tile buffer address operands. `%config` is a family-specific
  scalar control word.
- semantics:
  Performs the Vector-tile-buffer-to-Vector-tile-buffer movement defined by the configuration word. VPTO treats
  the addressing, element grouping, and submode fields as part of the
  architectural contract of `%config`; no encoding bits are elided.
- assertions and exceptions:
  This family remains configuration-driven. Any frontend that lowers to this
  VPTO family MUST preserve the full control word rather than rewriting it into
  a narrower helper sequence.

## 3. Vector, Predicate, And Align Loads

All loads in this chapter address the Vector tile buffer through `!llvm.ptr<6>`.
The selected load form determines alignment, distribution, and whether the load
produces vector, predicate, or align state.

### `pto.vlds`

- covered ISA mnemonics:
  `VLD`, `VLDS`, `VLDI`
- syntax:
  `%result = pto.vlds %source[%offset] {dist = "DIST"} : !llvm.ptr<AS> -> !pto.vreg<NxT>`
- operand roles:
  `%source` is the Vector tile buffer base pointer, `%offset` is the load displacement from that base, `"DIST"` selects the ISA distribution mode, and `%result` is the loaded vector.
- ISA family:
  `VLD` / `VLDS` / `VLDI`
- semantics:
  Let `addr = source + offset`. `pto.vlds` performs the aligned load form
  selected by `DIST`. `NORM` reads one full vector from `addr`. Broadcast and
  unpack forms read the ISA-defined smaller source footprint and expand it into
  the destination lane layout. Any dual-destination distribution is outside this A5 profile. `addr` MUST satisfy the alignment rule of the selected
  distribution token.
- CCE correspondence:
  `vld(...)`, `vlds(...)`
  `__builtin_cce_vldsx1_*`
  related extended families:
  `__builtin_cce_vldix1_*`, `__builtin_cce_vldsx1_post_*`

#### Use Case: Broadcast Load — `vlds BLK`

Load a single 32B DataBlock and replicate it across all 8 DataBlocks. Used in
`TRowExpand` where a reduced scalar (stored in one block) must be broadcast for
element-wise ops like `x - rowmax` in softmax.

```mlir
// Load 1 block, broadcast to full register
%bcast = pto.vlds %addr[%c0] {dist = "BLK"} : !llvm.ptr<6> -> !pto.vreg<128xf16>
```

Source ref: `TRowExpand.hpp` — `vdup(vreg1, vreg0, pg0, POS_LOWEST, MODE_ZEROING)`
broadcasts reduction result to all lanes.

#### Use Case: Predicated Tail-Safe Load

Load a partial vector (fewer than VL elements) without reading past the valid
data boundary. Inactive lanes produce zero (default zeroing predication).

```
sreg = remaining_elements            // e.g., 47 of 128
preg = plt_b16(sreg, POST_UPDATE)    // activate first 47 lanes
vlds(vreg, src, offset, NORM)        // lanes [47:127] zeroed
```

Source ref: `TCmp.hpp:75`, `TGather.hpp:141`, `TSort32.hpp:98` — all use
`plt_bN(count, POST_UPDATE)` for tail handling.

#### Use Case: Dequantize Load — `vlds UNPK_B8`

Load int8 data from UB, unpacking each byte to 16-bit on the fly:

```
// s8 → s16 on load (1 byte/elem → 2 bytes/elem)
vlds(vreg, src, offset, UNPK_B8)
vcvt_s2f(tmp, vreg, preg)    // s16 → f16
vmuls(dst, tmp, scale, preg) // scale
vadds(dst, dst, zp, preg)    // + zero_point
```

### `pto.vldas`

- covered ISA mnemonics:
  `VLDA`, `VLDAS`
- syntax:
  `%result = pto.vldas %source[%offset] : !llvm.ptr<AS> -> !pto.align`
- operand roles:
  `%source` is the Vector tile buffer base pointer, `%offset` is the align-initialization displacement, and `%result` is the produced align state.
- ISA family:
  `VLDA` / `VLDAS`
- semantics:
  Let `addr = source + offset`. `pto.vldas` reads the 32-byte block at
  `floor(addr / 32) * 32`, records the low address bits of `addr`, and produces
  the align carrier required by a subsequent unaligned load stream. `addr`
  itself need not be 32-byte aligned.
- CCE correspondence:
  `vldas(...)`
  `__builtin_cce_vldas_*`

### `pto.vldus`

- covered ISA mnemonics:
  `VLDU`, `VLDUS`, `VLDUI`
- syntax:
  `%result = pto.vldus %align, %source[%offset] : !pto.align, !llvm.ptr<AS> -> !pto.vreg<NxT>`
- operand roles:
  `%align` is the incoming align state, `%source` is the Vector tile buffer base pointer, `%offset` is the load displacement, and `%result` is the assembled vector result.
- ISA family:
  `VLDU` / `VLDUS` / `VLDUI`
- semantics:
  Let `addr = source + offset` and let `aligned_tmp = ceil(addr / 32) * 32`.
  `pto.vldus` forms the returned vector by concatenating the bytes in `%align`
  that cover `[addr, aligned_tmp)` with the bytes fetched from the newly loaded
  aligned vector that cover `[aligned_tmp, aligned_tmp + VL - (aligned_tmp -
  addr))`. If `addr` is already 32-byte aligned, the result is the newly loaded
  aligned vector itself. `%align` MUST have been produced by a matching
  `pto.vldas` stream before the first dependent `pto.vldus`.
- CCE correspondence:
  `vldus(...)`
  `__builtin_cce_vldus_*`, `__builtin_cce_vldus_post_*`

#### Use Case: Unaligned Load Stream

Load data from UB addresses that are not 32B-aligned using the 3-phase
protocol: Pre → Main (repeated) → Post.

```mlir
// Phase 1: Initialize alignment state
%align0 = pto.vldas %src[%c0] : !llvm.ptr<6> -> !pto.align

// Phase 2: Main loop — each loads one VL and aligns
%data0 = pto.vldus %align0, %src[%c0] : !pto.align, !llvm.ptr<6> -> !pto.vreg<128xf16>
%data1 = pto.vldus %align0, %src[%c256] : !pto.align, !llvm.ptr<6> -> !pto.vreg<128xf16>
```

Used in: compare result spill (predicate → memory), GatherMask output
streaming, any tile-tail processing where start address isn't block-aligned.

### `pto.vplds`

- covered ISA mnemonics:
  `PLDS`
- syntax:
  `%result = pto.vplds %source[%offset] {dist = "DIST"} : !llvm.ptr<AS> -> !pto.mask`
- operand roles:
  `%source` is the Vector tile buffer base pointer, `%offset` is the load displacement, `"DIST"` selects the predicate-load distribution, and `%result` is the loaded predicate.
- ISA family:
  `PLDS`
- semantics:
  Loads predicate state from `source + offset` using the selected predicate
  distribution. `DIST = "NORM"` loads `VL/8` bytes directly, `DIST = "US"`
  loads `VL/16` bytes and duplicates each loaded bit twice, and `DIST = "DS"`
  loads `2*VL/8` bytes and keeps every other bit. The effective address MUST
  satisfy the alignment rule of the selected distribution.
- CCE correspondence:
  `plds(...)`
  `__builtin_cce_plds_b8`

#### Use Case: Load Predicate for Tile-level Select (`TSel`)

When a compare result is stored as packed bits in UB (via `psts PK`), the
select operation must load it back. For b32 data, the predicate is packed at
b16 density, requiring unpack on load:

```
// For b32 select: load packed, then split for 2 repeats
plds(tmpMask0, maskPtr, offset, US)             // load VL/16 bytes, unpack
pintlv_b16(selMask0, selMask1, tmpMask0, allMask) // split even/odd

// For b16/b8 select (simpler): load directly
plds(maskreg, maskPtr, offset, US)              // load and use directly
```

Source ref: `TSel.hpp` — `TSelHead` for b32, `TSel_b16_8` for b16/b8.

### `pto.vpld`

- covered ISA mnemonics:
  `PLD`
- syntax:
  `%result = pto.vpld %source[%offset], "DIST" : !llvm.ptr<AS>, index -> !pto.mask`
- operand roles:
  `%source` is the Vector tile buffer base pointer, `%offset` is the index-style displacement, `"DIST"` selects the predicate-load distribution, and `%result` is the loaded predicate.
- ISA family:
  `PLD`
- semantics:
  Loads predicate state from `source + offset` using the selected predicate-load
  distribution token. `NORM`, `US`, and `DS` preserve the same bit-level
  layouts and alignment rules as the corresponding `PLDS` forms.
- CCE correspondence:
  `pld(...)`
  `__builtin_cce_pld_b8`

### `pto.vpldi`

- covered ISA mnemonics:
  `PLDI`
- syntax:
  `%result = pto.vpldi %source, %offset, "DIST" : !llvm.ptr<AS>, i32 -> !pto.mask`
- operand roles:
  `%source` is the Vector tile buffer base pointer, `%offset` is the immediate-style scalar displacement, `"DIST"` selects the predicate-load distribution, and `%result` is the loaded predicate.
- ISA family:
  `PLDI`
- semantics:
  Loads predicate state from `source + offset` using the immediate-offset
  predicate-load form. The offset is scaled by the alignment size of the chosen
  distribution token exactly as in the ISA immediate form.
- CCE correspondence:
  `pldi(...)`
  `__builtin_cce_pldi_b8`, `__builtin_cce_pldi_post_b8`

### `pto.vgatherb`

- covered ISA mnemonics:
  `VGATHERB`
- syntax:
  `%result = pto.vgatherb %source, %offsets, %active_lanes : !llvm.ptr<AS>, !pto.vreg<NxI>, index -> !pto.vreg<NxT>`
- operand roles:
  `%source` is the Vector tile buffer base pointer, `%offsets` is the per-lane offset vector, `%active_lanes` bounds how many lanes participate, and `%result` is the gathered vector.
- ISA family:
  `VGATHERB`
- semantics:
  `pto.vgatherb` is the block-gather form, not a byte-element gather. For each
  active block `i < active_lanes`, it computes `block_addr[i] = source +
  offsets[i]`, where each offset is a 32-bit byte offset that MUST be 32-byte
  aligned, and loads one 32-byte block from `block_addr[i]` into block `i` of
  the destination vector. `%source` MUST be 32-byte aligned. Inactive blocks do
  not issue memory requests and their destination block is zeroed.
- CCE correspondence:
  `vgatherb(...)`
  `__builtin_cce_vgatherb_*`, `__builtin_cce_vgatherb_v300_*`, `__builtin_cce_vgatherb_v310_*`

#### Use Case: Gather-Based General Transpose

Arbitrary dimension permutations (e.g., [0,2,1,3]) that don't align with
the NCHW↔NHWC fast path decompose to gather with computed index vectors:

```
// Build index vector for gather
vci(idx_reg, 0)                    // [0,1,2,...,N-1]
vmuls(idx_reg, idx_reg, stride)    // scale by source stride
vadds(idx_reg, idx_reg, offset)    // add row offset
// Execute gather-based transpose
vgatherb(dst, src, idx_reg, active_lanes)
```

Source ref: AscendC `confusion_transpose_c310_impl.h` — uses `DataCopyGather`
with computed `Arange` → `Muls` → `Add` index vectors.

### `pto.vsldb`

- covered ISA mnemonics:
  `VSLDB`
- syntax:
  `%result = pto.vsldb %source, %offset, %mask : !llvm.ptr<AS>, i32, !pto.mask -> !pto.vreg<NxT>`
- operand roles:
  `%source` is the Vector tile buffer base pointer, `%offset` is the scalar displacement, `%mask` is the predicate control, and `%result` is the loaded vector.
- ISA family:
  `VSLDB`
- semantics:
  Interprets `%offset` as the packed block-stride configuration word whose
  upper 16 bits are the block stride and whose lower 16 bits are the repeat
  stride. The op loads `VL_BLK` 32-byte blocks. If any bit in the governing
  32-bit predicate slice of a block is 1, the whole block is loaded. If that
  predicate slice is all 0, the block load is suppressed, the destination block
  is zeroed, and no overflow exception is raised for that block address.
- CCE correspondence:
  `vsldb(...)`
  `__builtin_cce_vsldb_*`, `__builtin_cce_vsldb_post_*`

## 4. Vector, Predicate, And Align Stores

All stores in this chapter write the Vector tile buffer through `!llvm.ptr<6>`.
Stateless forms address one explicit destination, while stateful forms make the
ISA align or post-update chain explicit in SSA form.

### `pto.vsts`

- covered ISA mnemonics:
  `VST`, `VSTI`, `VSTS`
- syntax:
  `pto.vsts %value, %destination[%offset] {dist = "DIST"} : !pto.vreg<NxT>, !llvm.ptr<AS>`
- operand roles:
  `%value` is the vector being stored, `%destination` is the Vector tile buffer base pointer, `%offset` is the store displacement, and `"DIST"` selects the ISA store distribution mode.
- ISA family:
  `VST` / `VSTI` / `VSTS`
- semantics:
  Stores `%value` to `destination + offset` using the store form selected by
  `DIST`. `DIST` determines the stored element width, lane layout, packing or
  channel-merge behavior, and the required destination alignment. Interleaving two-source store forms are outside this A5 profile.
- CCE correspondence:
  `vst(...)`, `vsts(...)`
  `__builtin_cce_vstx1_*`, `__builtin_cce_vstsx1_*`

#### Use Case: Narrowing Store — f32 → f16 with `PK_B16`

Pack b32 register data to b16 on-the-fly during store. This is the inverse of
`UNPK_B16` on the load side. Used in `TCvt` for type conversion:

```mlir
// Convert f32 → f16, then pack-store
%f16_val = pto.vcvt %f32_val {round_mode = "RINT", part = "EVEN"}
    : !pto.vreg<64xf32> -> !pto.vreg<128xf16>
pto.vsts %f16_val, %dst[%offset] {dist = "PK_B16"} : !pto.vreg<128xf16>, !llvm.ptr<6>
```

ISA trick from `TCvt.hpp`: `vcvtff` converts f32→f16 in register (result is
still in 4B lanes), then `vsts(..., PK_B16)` packs 4B lanes to 2B on store.

#### Use Case: Quantize — f16 → int8

Per-tensor symmetric quantization `dst[i] = round(src[i] * scale)`:

```
vmuls(tmp, src, scale, preg)         // scale
vcvt_f2s(tmp_int, tmp, preg, ROUND)  // f16 → s16
vsts(tmp_int, dst, offset, PK_B8, preg)  // pack s16 → s8 on store
```

Source ref: AscendC `kernel_operator_vec_mulcast_impl.h` — `Mul` → `Cast` →
`Pack` with `StoreDist::DIST_PACK_B16`.

### `pto.vpsts`

- covered ISA mnemonics:
  `PSTS`
- syntax:
  `pto.vpsts %value, %destination[%offset] : !pto.mask, !llvm.ptr<AS>`
- operand roles:
  `%value` is the predicate being stored, `%destination` is the Vector tile buffer base pointer, and `%offset` is the store displacement.
- ISA family:
  `PSTS`
- semantics:
  Stores predicate state to `destination + offset`. The stored predicate data
  type is always `b8`, regardless of the surrounding vector element type. The
  effective address MUST satisfy the alignment rule of the predicate-store
  family.
- CCE correspondence:
  `psts(...)`
  `__builtin_cce_psts_b8`, `__builtin_cce_psts_post_b8`

#### Use Case: Store Compare Result as Packed Bits (`TCmp`)

Tile-level compare produces a packed bit-mask in UB. The compare result
predicate is stored via `psts PK` for later use by `TSel`:

```
// For b16 types: 1 bit per element, 128 bits = 16 bytes per repeat
preg0 = plt_b16(sreg, POST_UPDATE)
vlds(vreg0, src0, offset, NORM)
vlds(vreg1, src1, offset, NORM)
vcmp_lt(preg1, vreg0, vreg1, preg0)
psts(preg1, dstPtr, offset, PK)      // store predicate as packed bits
```

For b32 types, two consecutive repeats produce half-width predicates. These
are merged via `pdintlv_b8` before a single `psts`:

```
vcmp_lt(preg1, ...)   // repeat 0: 64-bit result
vcmp_lt(preg2, ...)   // repeat 1: 64-bit result
pdintlv_b8(preg3, preg4, preg1, preg2)  // merge into 128-bit
psts(preg3, dstPtr, offset, PK)
```

Source ref: `TCmp.hpp` — `TCmp` for b16, `TCmp_32B` for b32.

### `pto.vpst`

- covered ISA mnemonics:
  `PST`
- syntax:
  `pto.vpst %value, %destination[%offset], "DIST" : !pto.mask, !llvm.ptr<AS>, index`
- operand roles:
  `%value` is the predicate being stored, `%destination` is the Vector tile buffer base pointer, `%offset` is the store displacement, and `"DIST"` selects the predicate-store distribution token.
- ISA family:
  `PST`
- semantics:
  Stores predicate state to `destination + offset` using the predicate-store
  distribution token. `DIST = "NORM"` stores the full `VL/8` predicate image.
  `DIST = "PK"` packs the source predicate by keeping every other bit and
  stores `VL/16` bytes.
- CCE correspondence:
  `pst(...)`
  `__builtin_cce_pst_b8`

### `pto.vpsti`

- covered ISA mnemonics:
  `PSTI`
- syntax:
  `pto.vpsti %value, %destination, %offset, "DIST" : !pto.mask, !llvm.ptr<AS>, i32`
- operand roles:
  `%value` is the predicate being stored, `%destination` is the Vector tile buffer base pointer, `%offset` is the scalar displacement, and `"DIST"` selects the predicate-store distribution token.
- ISA family:
  `PSTI`
- semantics:
  Stores predicate state using the immediate-offset predicate-store form. The
  offset is scaled by the alignment size of the chosen distribution token
  exactly as in the ISA immediate form.
- CCE correspondence:
  `psti(...)`
  `__builtin_cce_psti_b8`, `__builtin_cce_psti_post_b8`

### `pto.vsta`

- covered ISA mnemonics:
  `VSTA`, `VSTAI`
- syntax:
  `pto.vsta %value, %destination[%offset] : !pto.align, !llvm.ptr<AS>, index`
- operand roles:
  `%value` is the align payload being stored, `%destination` is the Vector tile buffer base pointer, and `%offset` is the store displacement.
- ISA family:
  `VSTA` / `VSTAI`
- semantics:
  Flushes the valid tail bytes buffered in `%value` to the aligned Vector tile
  buffer address determined by `dst_addr = destination + offset` and
  `aligned_addr = floor(dst_addr / 32) * 32`. The flush address MUST equal the
  post-updated address of the last dependent unaligned-store stream that wrote
  `%value`. After the flush, the align flag is cleared.
- CCE correspondence:
  `vsta(...)`
  `__builtin_cce_vsta_*`

### `pto.vstas`

- covered ISA mnemonics:
  `VSTAS`
- syntax:
  `pto.vstas %value, %destination, %offset : !pto.align, !llvm.ptr<AS>, i32`
- operand roles:
  `%value` is the align payload being stored, `%destination` is the Vector tile buffer base pointer, and `%offset` is the scalar displacement.
- ISA family:
  `VSTAS`
- semantics:
  Performs the same buffered-tail flush as `pto.vsta`, but with the scalar
  register offset form of the addressed flush.
- CCE correspondence:
  `vstas(...)`
  `__builtin_cce_vstas_*`, `__builtin_cce_vstas_post_*`

### `pto.vstar`

- covered ISA mnemonics:
  `VSTAR`
- syntax:
  `pto.vstar %value, %destination : !pto.align, !llvm.ptr<AS>`
- operand roles:
  `%value` is the align payload being stored and `%destination` is the base pointer used by the register-update store form.
- ISA family:
  `VSTAR`
- semantics:
  Flushes the buffered tail bytes in `%value` using the base-plus-`AR`
  addressing form of the ISA. The address implied by the live `AR` SPR MUST
  equal the post-updated address of the last dependent `pto.vstur` stream.
  After the flush, the align flag is cleared.
- CCE correspondence:
  `vstar(...)`
  `__builtin_cce_vstar_*`

### `pto.vstu`

- covered ISA mnemonics:
  `VSTU`, `VSTUI`
- syntax:
  `%align_out, %offset_out = pto.vstu %align_in, %offset_in, %value, %base, "MODE" : !pto.align, index, !pto.vreg<NxT>, !llvm.ptr<AS> -> !pto.align, index`
- operand roles:
  `%align_in` is the incoming align state, `%offset_in` is the current index displacement, `%value` is the vector being stored, `%base` is the current base pointer, `"MODE"` selects post-update behavior, `%align_out` is the updated align state, and `%offset_out` is the updated index displacement.
- ISA family:
  `VSTU` / `VSTUI`
- semantics:
  Stores `%value` through the stateful unaligned-store form addressed by
  `dst_addr = base + offset_in`. The store merges any valid prefix bytes held in
  `%align_in` with the new vector data, commits every byte that reaches an
  aligned 32-byte store boundary, and returns the residual suffix in
  `%align_out`. If `MODE` is `POST_UPDATE`, `%offset_out` is the ISA successor
  displacement after advancing by one vector length; otherwise `%offset_out`
  preserves `%offset_in`.
- CCE correspondence:
  `vstu(...)`
  `__builtin_cce_vstu_*`

### `pto.vstus`

- covered ISA mnemonics:
  `VSTUS`
- syntax:
  `%align_out, %base_out = pto.vstus %align_in, %offset, %value, %base, "MODE" : !pto.align, i32, !pto.vreg<NxT>, !llvm.ptr<AS> -> !pto.align, !llvm.ptr<AS>`
- operand roles:
  `%align_in` is the incoming align state, `%offset` is the variable byte count
  to store and the post-update distance of the ISA form, `%value` is the vector
  being stored, `%base` is the current base pointer, `"MODE"` selects
  post-update behavior, `%align_out` is the updated align state, and
  `%base_out` is the updated base pointer.
- ISA family:
  `VSTUS`
- semantics:
  Stores only the least-significant `%offset` bytes of `%value` through the
  variable-size unaligned-store form. Bytes that do not yet complete a 32-byte
  aligned destination block remain buffered in `%align_out`; aligned destination
  bytes are committed immediately. `%base_out` is the ISA successor base when
  `MODE` requests post-update; otherwise it preserves the incoming base.
- CCE correspondence:
  `vstus(...)`
  `__builtin_cce_vstus_*`, `__builtin_cce_vstus_post_*`

### `pto.vstur`

- covered ISA mnemonics:
  `VSTUR`
- syntax:
  `%align_out = pto.vstur %align_in, %value, %base, "MODE" : !pto.align, !pto.vreg<NxT>, !llvm.ptr<AS> -> !pto.align`
- operand roles:
  `%align_in` is the incoming align state, `%value` is the vector being stored, `%base` is the current base pointer, `"MODE"` selects post-update behavior, and `%align_out` is the updated align state.
- ISA family:
  `VSTUR`
- semantics:
  Stores a variable-size suffix of `%value` through the register-update
  unaligned-store form. The effective address is `base + AR`, the stored byte
  count is the live value of `SQZN`, and `%align_out` carries the residual
  buffered tail after committing every full 32-byte aligned destination block.
  If `MODE` requests post-update, the live `AR` SPR is advanced by `SQZN`; if
  not, `AR` is preserved.
- CCE correspondence:
  `vstur(...)`
  `__builtin_cce_vstur_*`

### Chained Usage Example

Stateful store ops make the implicit ISA update chain explicit in SSA form.
A typical sequence starts from an align-producing load-side op such as
`pto.vldas`, then threads the returned align or base values through each store.

```mlir
%align0 = pto.vldas %src[%c0] : !llvm.ptr<6> -> !pto.align
%align1, %offset1 = pto.vstu %align0, %c0, %value0, %dst, "POST_UPDATE"
    : !pto.align, index, !pto.vreg<64xf32>, !llvm.ptr<6> -> !pto.align, index
%align2, %base1 = pto.vstus %align1, %c32_i32, %value1, %dst, "POST_UPDATE"
    : !pto.align, i32, !pto.vreg<64xf32>, !llvm.ptr<6> -> !pto.align, !llvm.ptr<6>
%align3 = pto.vstur %align2, %value2, %base1, "NO_POST_UPDATE"
    : !pto.align, !pto.vreg<64xf32>, !llvm.ptr<6> -> !pto.align
```

In this form, VPTO makes the ordering and the address-state evolution visible to
verification and later lowering passes instead of leaving them as hidden side
effects on an implicit alignment register or base pointer.

## 5. Reduction, Conversion, And Sort

This chapter covers the A5 VecCore profile's supported reduction,
compression, conversion, sort, and histogram families.

### `pto.vcadd`

- covered ISA mnemonics:
  `VCADD`
- syntax:
  `%result = pto.vcadd %input : !pto.vreg<NxT> -> !pto.vreg<NxT>`
- operand roles:
  `%input` is the source vector and `%result` is the vector-shaped reduction
  result carrier.
- data types:
  `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- ISA family:
  `VCADD`
- semantics:
  Reduces all active source elements to one sum and writes that reduced value to
  the lowest destination lane. Every remaining destination lane is zero-filled.
  Inactive lanes contribute `0` for integer types and `+0` for floating-point
  types. Frontends MUST preserve the ISA reduction width of the low lane; for
  example, 16-bit integer inputs reduce into the ISA 32-bit result width.

### `pto.vcmax`

- covered ISA mnemonics:
  `VCMAX`
- syntax:
  `%result = pto.vcmax %input : !pto.vreg<NxT> -> !pto.vreg<NxT>`
- operand roles:
  `%input` is the source vector and `%result` is the vector-shaped reduction
  result carrier.
- data types:
  `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- ISA family:
  `VCMAX`
- semantics:
  Reduces all active source elements to one maximum value and writes that value
  to the lowest destination lane. Every remaining destination lane is zero-
  filled. Inactive lanes contribute the ISA identity value for max: the literal
  minimum integer value for integer types and `-inf` for floating-point types.

#### Use Case: Row-wise Argmax

`vcmax` produces **two outputs**: the column-maximum value and its index
(position) per DataBlock. Full-row argmax requires a cross-block tree reduce:

```
// Phase 1: intra-block max via vcmax
vcmax(preg_all, blk_max, blk_idx, row_data)

// Phase 2: cross-block reduce — compare block maxima, select winner index
// (uses vadd/vmax tree across blocks, then vcmps + vsel for final index)
```

Source ref: `TRowReduce.hpp` — uses `vcmax`/`vcmin` with `vmax`/`vmin` for
cross-block tree reduction. The result includes both value and argmax index.

### `pto.vcmin`

- covered ISA mnemonics:
  `VCMIN`
- syntax:
  `%result = pto.vcmin %input : !pto.vreg<NxT> -> !pto.vreg<NxT>`
- operand roles:
  `%input` is the source vector and `%result` is the vector-shaped reduction
  result carrier.
- data types:
  `u16`, `s16`, `u32`, `s32`, `f16`, `f32`
- ISA family:
  `VCMIN`
- semantics:
  Reduces all active source elements to one minimum value and writes that value
  to the lowest destination lane. Every remaining destination lane is zero-
  filled. Inactive lanes contribute the ISA identity value for min: the literal
  maximum integer value for integer types and `+inf` for floating-point types.

### `pto.vreduce_group`

- covered ISA mnemonics:
  `VCGADD`, `VCGMAX`, `VCGMIN`, `VCPADD`
- syntax:
  `pto.vreduce_group %dst, %src, %pg {mode = "add32B|max32B|min32B|pair_add"}`
- operand roles:
  `%dst` is the shortened-vector reduction result, `%src` is the source vector,
  and `%pg` selects the active input lanes.
- data types:
  `add32B`, `max32B`, and `min32B` accept `u8`, `s8`, `u16`, `s16`, `u32`,
  `s32`, `f16`, or `f32`. `pair_add` accepts `f16` or `f32`.
- semantics:
  `add32B` reduces all active elements within each 32-byte block and packs the
  block results contiguously into the low lanes of `%dst`. `max32B` and `min32B`
  compute the maximum or minimum of each block with the same block-wise packing.
  `pair_add` reduces every adjacent pair of lanes and writes the pairwise sums
  into the lower half of `%dst`.
- assertions and exceptions:
  Inactive lanes contribute `0` to additive reductions, `-inf` or the literal
  minimum to max reductions, and `+inf` or the literal maximum to min
  reductions. If all lanes of an additive reduction are inactive, the reduced
  value is `0` or `+0`.

### `pto.vsqueeze`

- covered ISA mnemonics:
  `VSQZ`, `VUSQZ`
- syntax:
  `pto.vsqueeze %dst, %src?, %pg {mode = "squeeze|unsqueeze", element_type = "b8|b16|b32", store_hint = true|false, sqzn = "SQZN"?}`
- operand roles:
  `%dst` is the squeezed or unsqueezed vector result, `%src` is the input vector
  for `squeeze`, `%pg` is the governing predicate, `store_hint` carries the
  ISA's `#st` hint, and `sqzn` names the SPR receiving the surviving-byte count.
- data types:
  `squeeze` and `unsqueeze` use `b8`, `b16`, or `b32` lane interpretation.
- semantics:
  `squeeze` compacts the active `%src` elements toward the least-significant end
  of the logical result sequence, writes the packed sequence into `%dst`, and
  zero-fills the remaining lanes. It writes the number of surviving bytes into
  `SQZN`. `unsqueeze` computes the prefix count of active predicate bits, with
  `dst[0] = 0` and `dst[i] = dst[i-1] + 1` when `pg[i-1]` is true.
- assertions and exceptions:
  When `store_hint` is set, the current `SQZN` value is queued for a later
  `VSTUR`; the total number of queued hints MUST match the total number of
  consuming stateful stores, and a `VSTUR` MUST separate consecutive squeezed
  results with `store_hint = true` to avoid hardware deadlock.

#### Use Case: Stream Compaction with GatherMask

Compact active-lane elements under a mask and pack them contiguously. The
count of extracted elements is stored in the `AR` SPR:

```
ClearSpr<AR>()                         // reset element counter
loadMask = CreateMask<T>(PAT_ALL)
// load + compact loop:
DataCopy<T, POST_MODE_UPDATE>(srcReg, src, ..., loadMask)
GatherMask<T, STORE_REG>(dstReg, srcReg, patternMask)
DataCopyUnAlign(dst, dstReg, ureg)     // stream out packed data
// after loop:
DataCopyUnAlignPost(dst, ureg)
rsvdCnt = GetSpr<AR>() / sizeof(T)    // actual count written
```

Squeeze patterns (bit masks):
- `0x5555...` → every even lane (stride-2 downsample)
- `0xAAAA...` → every odd lane
- Custom mask from `vcmp` → conditional filter (e.g., values > threshold)

Source ref: AscendC `GatherMaskSqueezeNormal` — used in sort/TopK to compact
elements matching a predicate.

### `pto.vcvt`

- covered ISA mnemonics:
  `VCVTFI`, `VCVTFF`, `VCVTFF2`, `VCVTIF`, `VCVTII`
- syntax:
  `%result = pto.vcvt %input {round_mode = "ROUND_MODE", sat = "SAT_MODE", part = "PART_MODE"} : !pto.vreg<NxT0> -> !pto.vreg<NxT1>`
- operand roles:
  `%input` is the source vector, `"ROUND_MODE"` selects the rounding behavior, `"SAT_MODE"` selects saturation or truncation behavior, `"PART_MODE"` selects the even or odd conversion part when required by the ISA form, and `%result` is the converted vector result.
- ISA family:
  `VCVTFI` / `VCVTFF` / `VCVTFF2` / `VCVTIF` / `VCVTII`
- semantics:
  Converts `%input` lane-wise according to the source type, destination type, rounding rule, saturation rule, and part-selection rule encoded by the op form. Width-changing forms consume only the selected source part or produce only the selected destination part exactly as required by the ISA conversion family.
  For conversions from wider lanes to narrower lanes, the selected destination
  part receives the converted result and the unselected part is zero-filled. For
  conversions from narrower lanes to wider lanes, only the selected input part
  is consumed. Saturating signed-to-unsigned forms preserve the ISA special
  case that negative `s16 -> u32` inputs saturate to zero.
- CCE correspondence:
  `vcvt(...)`
  builtin families:
  `__builtin_cce_vcvt*`, `__builtin_cce_vcvtfi_*`, `__builtin_cce_vcvtif_*`, `__builtin_cce_vcvtii_*`, `__builtin_cce_vcvtff_*`

#### Use Case: f32 → f16 Narrowing Conversion (`TCvt` ISA Trick)

The `TCvt.hpp` narrowing conversion uses UNPK on load, conversion in register,
and PK on store:

```mlir
// Step 1: Load f32 data (already in 4B lanes)
%f32 = pto.vlds %src[%offset] {dist = "NORM"} : !llvm.ptr<6> -> !pto.vreg<64xf32>

// Step 2: Convert f32 → f16 in register (result still in 4B lane positions)
%f16 = pto.vcvt %f32 {round_mode = "RINT", part = "EVEN"}
    : !pto.vreg<64xf32> -> !pto.vreg<128xf16>

// Step 3: Pack-store (4B lanes → 2B lanes on store)
pto.vsts %f16, %dst[%offset] {dist = "PK_B16"} : !pto.vreg<128xf16>, !llvm.ptr<6>
```

For narrowing via `PART_EVEN`/`PART_ODD` + `VOR` (two f16 results merged into
one register), see `TCvt.hpp:347-436`.

#### Use Case: Dequantize s8 → f16

```mlir
// Load s8, unpack to s16
%s16 = pto.vlds %addr[%c0] {dist = "UNPK_B8"} : !llvm.ptr<6> -> !pto.vreg<128xs16>
// Convert s16 → f16
%f16 = pto.vcvt %s16 {round_mode = "NONE"} : !pto.vreg<128xs16> -> !pto.vreg<128xf16>
// Scale and offset: dst = src * scale + zero_point
// (requires vmuls/vadds — see Section 6)
```

### `pto.vbitsort`

- covered ISA mnemonics:
  `VBS32`
- syntax:
  `pto.vbitsort %destination, %source, %indices, %repeat_times : !llvm.ptr<AS>, !llvm.ptr<AS>, !llvm.ptr<AS>, index`
- operand roles:
  `%destination` is the Vector tile buffer output buffer, `%source` is the Vector tile buffer score buffer, `%indices` is the Vector tile buffer index buffer, and `%repeat_times` is the repeat count for consecutive sort invocations.
- ISA family:
  `VBS32`
- semantics:
  Sorts 32 proposals per iteration by score and writes the ordered proposal
  structures to `%destination`, with the highest score at the lowest address.
  `%source` supplies the score stream and `%indices` supplies the index stream;
  the ISA combines them into one 8-byte `{index, score}` structure per sorted
  proposal, with the index in the upper 4 bytes. When two scores are equal, the
  proposal with the lower original index wins. `%destination`, `%source`, and
  `%indices` MUST be 32-byte aligned. `repeat_times = 0` performs no execution.
- CCE correspondence:
  `vbitsort(...)`
  `__builtin_cce_vbitsort_*`

### `pto.vmrgsort4`

- covered ISA mnemonics:
  `VMS4v2`
- syntax:
  `pto.vmrgsort4 %destination, %source0, %source1, %source2, %source3, %count, %config : !llvm.ptr<AS>, !llvm.ptr<AS>, !llvm.ptr<AS>, !llvm.ptr<AS>, !llvm.ptr<AS>, i64, i64`
- operand roles:
  `%destination` is the Vector tile buffer output buffer, `%source0` through `%source3` are the four Vector tile buffer input list bases, `%count` is the total work or encoded list-count payload, and `%config` is the ISA merge-sort configuration word.
- ISA family:
  `VMS4v2`
- semantics:
  Merges four sorted proposal lists from the Vector tile buffer into one sorted
  output stream. The four source bases may be discrete, but each individual
  input list MUST be continuous in the Vector tile buffer. On equal scores,
  entries from the lower-numbered input list win. `%count` and `%config` carry
  the ISA list-count and repeat-mode configuration, including the repeat-mode
  restrictions that all four lists be continuous and have equal list lengths.
  Source and destination regions MUST not overlap.
- CCE correspondence:
  `vmrgsort4(...)`
  `__builtin_cce_vmrgsort4_*`

### `pto.vhistogram`

- covered ISA mnemonics:
  `DHISTv2`, `CHISTv2`
- syntax:
  `pto.vhistogram %dst, %src, %pg, #bin {mode = "distribution|cumulative"}`
- operand roles:
  `%dst` is the destination vector of `u16` bin accumulators, `%src` is the
  source vector of `u8` samples, `%pg` selects active input elements, and `#bin`
  chooses which contiguous range of the 256 total histogram bins is represented
  by the destination vector.
- data types:
  `%src` is `u8`, `%dst` is `u16`, and `#bin` is a 4-bit unsigned immediate.
- semantics:
  `distribution` accumulates the per-bin counts for the selected bin range.
  `cumulative` accumulates the cumulative histogram for the same range. `%pg`
  filters which input elements contribute, but it does not mask destination
  writes: every destination bin accumulator is updated.
- assertions and exceptions:
  `#bin` MUST be less than `256 / VL_16` for the active vector length.

## 6. Vector Arithmetic And Unary Math

These ops are present in the A5 VecCore ISA (via `vadd`, `vsub`, `vmul`, etc.)
and used extensively in AscendC basic API (`kernel_operator_vec_binary_impl.h`,
`kernel_operator_vec_unary_impl.h`) and pto-isa tile ops (`TBinOp.hpp`,
`TUnaryOp.hpp`). They are listed in the A5 inventory but do not yet have
standalone `pto.v*` headings. The ops below are self-explanatory and listed
for completeness; detailed use case examples are not required.

### Vector Arithmetic (self-explanatory)

| ISA Mnemonic | Op | Semantics | Data Types |
|-------------|------|-----------|------------|
| `VADD` | `pto.vadd` | `dst[i] = src0[i] + src1[i]` | u8, s8, u16, s16, u32, s32, f16, bf16, f32 |
| `VSUB` | `pto.vsub` | `dst[i] = src0[i] - src1[i]` | u8, s8, u16, s16, u32, s32, f16, bf16, f32 |
| `VMUL` | `pto.vmul` | `dst[i] = src0[i] * src1[i]` | u16, s16, u32, s32, f16, bf16, f32 |
| `VDIV` | `pto.vdiv` | `dst[i] = src0[i] / src1[i]` | f16, f32 |
| `VMAX` | `pto.vmax` | `dst[i] = max(src0[i], src1[i])` | u16, s16, u32, s32, f16, f32 |
| `VMIN` | `pto.vmin` | `dst[i] = min(src0[i], src1[i])` | u16, s16, u32, s32, f16, f32 |

### Scalar-Vector Arithmetic (self-explanatory)

| ISA Mnemonic | Op | Semantics |
|-------------|------|-----------|
| `VADDS` | `pto.vadds` | `dst[i] = src[i] + scalar` |
| `VMULS` | `pto.vmuls` | `dst[i] = src[i] * scalar` |
| `VAXPY` | `pto.vaxpy` | `dst[i] = a * src[i] + dst[i]` (FMA) |

### Bitwise (self-explanatory)

| ISA Mnemonic | Op | Semantics |
|-------------|------|-----------|
| `VAND` | `pto.vand` | `dst[i] = src0[i] & src1[i]` |
| `VOR` | `pto.vor` | `dst[i] = src0[i] \| src1[i]` |
| `VXOR` | `pto.vxor` | `dst[i] = src0[i] ^ src1[i]` |

Note: `VOR` is used in the narrowing convert merge pattern (`TCvt.hpp`) where
`PART_EVEN` and `PART_ODD` results are merged via bitwise OR.

### Unary Math (self-explanatory)

| ISA Mnemonic | Op | Semantics | Data Types |
|-------------|------|-----------|------------|
| `VEXP` | `pto.vexp` | `dst[i] = exp(src[i])` | f16, f32 |
| `VLN` | `pto.vln` | `dst[i] = ln(src[i])` | f16, f32 |
| `VSQRT` | `pto.vsqrt` | `dst[i] = sqrt(src[i])` | f16, f32 |
| `VRSQRT` | `pto.vrsqrt` | `dst[i] = 1/sqrt(src[i])` | f16, f32 |
| `VRECIP` | `pto.vrecip` | `dst[i] = 1/src[i]` | f16, f32 |
| `VABS` | `pto.vabs` | `dst[i] = \|src[i]\|` | s16, s32, f16, f32 |
| `VNEG` | `pto.vneg` | `dst[i] = -src[i]` | s16, s32, f16, f32 |

### Broadcast

| ISA Mnemonic | Op | Semantics |
|-------------|------|-----------|
| `VBR` | `pto.vbr` | `dst[i] = scalar` (broadcast immediate to all lanes) |
| `VDUP` | `pto.vdup` | `dst[i] = scalar` (broadcast with predicate control) |

#### Use Case: Broadcast for Row-Expand

```
// Initialize accumulator register with identity value
vbr(vregdst, ReduceOp::InitVal)  // e.g., 0 for sum, -inf for max

// After row reduction, broadcast result to all lanes for element-wise op
vdup(vreg1, vreg0, preg, POS_LOWEST, MODE_ZEROING)
// Now vreg1[i] = vreg0[0] for all i (e.g., rowmax broadcast for softmax)
```

Source ref: `TRowReduce.hpp:120,132` — `vbr` for init; `TRowExpand.hpp:54` —
`vdup POS_LOWEST` for broadcast of reduced value.

## 7. Compare, Select, And Predicate Construction

These ops are present in the A5 VecCore ISA but not yet surfaced as standalone
`pto.v*` families. They are critical for conditional computation (ReLU, clamp,
masking) and tile-tail handling.

### `pto.vcmp` / `pto.vcmps`

- covered ISA mnemonics:
  `VCMP_EQ`, `VCMP_NE`, `VCMP_LT`, `VCMP_GT`, `VCMP_GE`, `VCMP_LE`,
  `VCMPS_EQ`, `VCMPS_NE`, `VCMPS_LT`, `VCMPS_GT`, `VCMPS_GE`, `VCMPS_LE`
- syntax:
  `%preg_out = pto.vcmp %src0, %src1, "cmp_mode", %preg_in : !pto.vreg<NxT>, !pto.vreg<NxT>, !pto.mask -> !pto.mask`
  `%preg_out = pto.vcmps %src, %scalar, "cmp_mode", %preg_in : !pto.vreg<NxT>, T, !pto.mask -> !pto.mask`
- data types:
  `s8`, `u8`, `s16`, `u16`, `s32`, `u32`, `f16`, `bf16`, `f32`
- semantics:
  Element-wise comparison under governing predicate `%preg_in`. For each active
  lane `i`, sets `preg_out[i] = (src0[i] <cmp_mode> src1[i])`. `vcmps` compares
  against a scalar broadcast value. Inactive lanes produce `false` in the output
  predicate.

#### Use Case: ReLU — `vcmps` + `vsel`

```
// dst[i] = max(src[i], 0)
%zero   = pto.vdup  0.0 : !pto.vreg<128xf16>
%p_all  = pto.pset  PAT_ALL, b16 : !pto.mask
%p_neg  = pto.vcmps %src, 0.0, LT, %p_all : !pto.mask
%dst    = pto.vsel  %zero, %src, %p_neg : !pto.vreg<128xf16>
```

Source ref: AscendC `kernel_operator_vec_unary_impl.h` — Rsqrt uses
`CompareScalar` + `Select` for the x=0 special case.

#### Use Case: Clamp to Range

```
// dst[i] = clamp(src[i], -6.0, 6.0)  — used in HardSwish
%lo     = pto.vdup  -6.0 : !pto.vreg<64xf32>
%hi     = pto.vdup   6.0 : !pto.vreg<64xf32>
%p_all  = pto.pset  PAT_ALL, b32 : !pto.mask
%p_lo   = pto.vcmps %src, -6.0, LT, %p_all : !pto.mask
%tmp    = pto.vsel  %lo, %src, %p_lo : !pto.vreg<64xf32>
%p_hi   = pto.vcmps %tmp,  6.0, GT, %p_all : !pto.mask
%dst    = pto.vsel  %hi, %tmp, %p_hi : !pto.vreg<64xf32>
```

#### Use Case: Rsqrt with Zero Guard

```
// dst[i] = (src[i] == 0) ? 0 : 1/sqrt(src[i])
%one    = pto.vdup  1.0 : !pto.vreg<64xf32>
%zero   = pto.vdup  0.0 : !pto.vreg<64xf32>
%p_all  = pto.pset  PAT_ALL, b32 : !pto.mask
%p_zero = pto.vcmps %src, 0.0, EQ, %p_all : !pto.mask
%sq     = pto.vsqrt %src, %p_all : !pto.vreg<64xf32>
%inv    = pto.vdiv  %one, %sq, %p_all : !pto.vreg<64xf32>
%dst    = pto.vsel  %zero, %inv, %p_zero : !pto.vreg<64xf32>
```

Source ref: AscendC `VecUnaryLevel2ImplFloat` — exact Compare→Sqrt→Div→Select.

#### Use Case: Triangular Mask for Causal Attention

Generate lower triangular matrix of 0s/1s for autoregressive masking:

```
// For each row i, threshold = i + diagonal + 1
%ones  = pto.vdup 1.0 : !pto.vreg<64xf32>
%zeros = pto.vdup 0.0 : !pto.vreg<64xf32>
%idx   = pto.vci  0   : !pto.vreg<64xs32>    // [0,1,2,...,63]
%p_all = pto.pset PAT_ALL, b32 : !pto.mask
%p_cmp = pto.vcmps %idx, %threshold, LT, %p_all : !pto.mask
%row   = pto.vsel  %ones, %zeros, %p_cmp : !pto.vreg<64xf32>
```

Source ref: `TTri.hpp` — `vci` + `vcmps_lt` + `vsel` for triangular masks.

### `pto.vsel`

- covered ISA mnemonics:
  `VSEL`
- syntax:
  `%result = pto.vsel %src_true, %src_false, %sel_mask : !pto.vreg<NxT>, !pto.vreg<NxT>, !pto.mask -> !pto.vreg<NxT>`
- data types:
  `s16`, `u16`, `s32`, `u32`, `f16`, `bf16`, `f32`
- semantics:
  For each lane `i`: `result[i] = sel_mask[i] ? src_true[i] : src_false[i]`.
  The select mask can come from a `vcmp` result, a `plds` load, or a `pset`
  pattern.

#### Use Case: Tile-level Select (`TSel`) with Predicate Load

For b32 data, the predicate stored at b16 density requires unpacking:

```mlir
// Load packed predicate from UB
%packed = pto.vplds %mask_ptr[%offset] {dist = "US"} : !llvm.ptr<6> -> !pto.mask
// Split into two halves for paired b32 repeats (via pintlv)
// ... (see predicate manipulation below)
// Select
%dst = pto.vsel %src0, %src1, %sel_mask : !pto.vreg<64xf32>, ...
```

Source ref: `TSel.hpp` — `plds US` + `pintlv_b16` for b32, direct `plds US`
for b16/b8.

### `pto.pset`

- covered ISA mnemonics:
  `PSET`
- syntax:
  `%preg = pto.pset "pattern", "element_width" : !pto.mask`
- patterns:
  `PAT_ALL` (all lanes active), `PAT_ALLF` (all lanes false/inactive)
- element widths:
  `b8`, `b16`, `b32`
- semantics:
  Creates a predicate register from a fixed pattern. `PAT_ALL` sets all lanes
  active. `PAT_ALLF` clears all lanes. The element width determines how many
  bits are set (256 for b8, 128 for b16, 64 for b32).

#### Use Case: Full Mask — Used Everywhere

Nearly every compute sequence starts with `pset(PAT_ALL)`:

```
preg = pset_b16(PAT_ALL)   // 128 active lanes for f16
preg = pset_b32(PAT_ALL)   // 64 active lanes for f32
preg = pset_b8(PAT_ALL)    // 256 active lanes for s8
```

Source ref: `TCvt.hpp:347`, `TFillPad.hpp:24-28`, `TSels.hpp:35`,
`TRowExpandBinOp.hpp:37` — all start with `pset_bN(PAT_ALL)`.

### `pto.plt`

- covered ISA mnemonics:
  `PLT`
- syntax:
  `%preg, %count_out = pto.plt %count_in, "element_width", "POST_UPDATE" : i32 -> !pto.mask, i32`
- element widths:
  `b8`, `b16`, `b32`
- semantics:
  Creates a predicate that activates only the first `min(count_in, VL)` lanes.
  With `POST_UPDATE`, the count is decremented by VL: `count_out = count_in - VL`.
  This enables a simple loop where each iteration processes up to VL elements
  and the tail is automatically handled.

#### Use Case: Variable-Length Tail Handling

The `plt + POST_UPDATE` pattern makes loop tails trivial:

```
sreg = total_elements              // e.g., 200 elements of f16
loop:
    preg = plt_b16(sreg, POST_UPDATE)  // iter0: 128 active, sreg→72
    vlds(vreg, src, offset, NORM)      // iter1: 72 active, sreg→0
    // ... compute under preg ...
    vsts(vreg, dst, offset, NORM, preg) // only active lanes stored
```

Source ref: `TCmp.hpp:75-77`, `TGather.hpp:141`, `TScatter.hpp:113`,
`TSort32.hpp:98-99` — all use `plt_bN(count, POST_UPDATE)` for tail handling.

### Predicate Manipulation

The following predicate manipulation ops are used in `TCmp.hpp` and `TSel.hpp`
for managing predicates between different element widths:

| ISA | Op | Semantics |
|-----|------|-----------|
| `PINTLV` | `pto.pintlv` | Split one packed predicate into even/odd halves |
| `PDINTLV` | `pto.pdintlv` | Merge two predicates into packed form |
| `PPACK` | `pto.ppack` | Narrow a predicate (b32 → b16 density) |
| `PUNPACK` | `pto.punpack` | Widen a predicate (b16 → b32 density) |

#### Use Case: b32 Compare + Select Pipeline

When computing b32 compare, the result predicate is at b32 density (64 bits).
To store efficiently or to use with two b32 repeats:

```
// Compare two b32 repeats
vcmp_lt(preg1, ...)  // repeat 0: 64-bit predicate
vcmp_lt(preg2, ...)  // repeat 1: 64-bit predicate

// Merge for storage
pdintlv_b8(merged, unused, preg1, preg2)
psts(merged, dstPtr, offset, PK)

// Later, for select: load and split
plds(packed, maskPtr, offset, US)
pintlv_b16(even, odd, packed, allMask)
// Use even for repeat 0, odd for repeat 1
vsel(dst0, src0a, src1a, even)
vsel(dst1, src0b, src1b, odd)
```

## 8. Data Rearrangement And Transpose

### `pto.vtranspose`

- covered ISA mnemonics:
  `VTRANSPOSE`
- syntax:
  `%result = pto.vtranspose %src : !pto.vreg<NxT> -> !pto.vreg<NxT>`
- data types:
  `b16` (f16, bf16, s16, u16)
- semantics:
  Transposes within a single 256B register (8 DataBlocks of 32B). For b16,
  each DataBlock contains 16 elements, so this is effectively a 16×8 → 8×16
  transpose. The mapping between logical matrix dimensions and DataBlocks
  depends on element width.

#### Use Case: In-Register Sub-Matrix Transpose

Used in matmul micro-kernels to transpose a small sub-matrix within a register
before accumulation:

```mlir
%transposed = pto.vtranspose %src : !pto.vreg<128xf16> -> !pto.vreg<128xf16>
```

Source ref: AscendC `kernel_operator_vec_transpose_impl.h` —
`bisheng::cce::vtranspose(dst_reg, src_reg)`.

### `pto.vnchwconv`

- covered ISA mnemonics:
  `VNCHWCONV`
- syntax:
  `pto.vnchwconv %va_dst, %va_src, %repeat, %dst_stride, %src_stride, "element_width"`
- element widths:
  `b8`, `b16`, `b32`
- semantics:
  Transposes a 16×N or N×16 block between channel-first (NCHW) and
  channel-last (NHWC) memory layouts. Uses 16 source and 16 destination
  addresses loaded into VA registers (VA0-VA3).

#### Use Case: NCHW ↔ NHWC Layout Conversion

```
// Set up 16 src/dst addresses in VA registers
set_va_reg_sb(VA0, dstList)       // dst [0..7]
set_va_reg_sb(VA1, dstList+8)     // dst [8..15]
set_va_reg_sb(VA2, srcList)       // src [0..7]
set_va_reg_sb(VA3, srcList+8)     // src [8..15]

// Execute hardware transpose
scatter_vnchwconv_b16(VA0, VA2, repeatTimes, dstRepStride, srcRepStride)
PipeBarrier<PIPE_V>()
```

For b32 types, 16 addresses are paired (8×2):
```c++
for (int m = 0; m < 16; m += 2) {
    dstList[m]   = &dst[8 * (m/2)];
    dstList[m+1] = &dst[8 * (m/2) + blockSize];
}
```

For b8 types, 4 passes with `dstHighHalf`/`srcHighHalf` flags:
```
(dst=lo, src=lo) → (dst=hi, src=lo) → (dst=lo, src=hi) → (dst=hi, src=hi)
```

Source ref: AscendC `TransDataTo5HDImpl` — all dtype dispatches through
`scatter_vnchwconv_bN`, with `PipeBarrier<PIPE_V>()` between stages.

### Data Movement

| ISA | Op | Semantics |
|-----|------|-----------|
| `VMOV` | `pto.vmov` | Register-to-register move |
| `VINTLV` | `pto.vintlv` | Interleave two registers (even/odd lanes) |
| `VDINTLV` | `pto.vdintlv` | Deinterleave one register into even/odd |
| `VSLIDE` | `pto.vslide` | Lane shift / sliding window |

These are used internally by AscendC for b64 path handling (Interleave +
Duplicate for 64-bit broadcast), mask manipulation, and layout conversion.
