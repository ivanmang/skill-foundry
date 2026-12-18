# A5 `TMOV(L0C->UB)` FIXP Feature Analysis for `TPipe` / `TPUSH` / `TPOP`

## Background

In `include/pto/npu/a5/TPush.hpp`, the current `pushAcc2VecFiFo()` path still routes Acc -> Vec FIFO transfers
through the basic `TMOV_IMPL<..., AccToVecMode::...>(dst, src)` family.

That is enough for the current plain C2V FIFO path, but it does not fully reflect the real FIXP normal-DMA
feature space behind `TMOV(L0C->UB)`.

## What FIXP Normal DMA Can Support

For normal DMA on FIXP, the capability surface is broader than the small set currently exposed by the FIFO path.
The relevant feature set includes:

- `Quant_PRE`
- `ReLU_PRE`
- int8 / int4 channel merge
- F32 channel split
- element-wise mode
- `Quant_POST`
- `ReLU_POST`
- bit mask
- layout transform features:
  - LoopEnhance
  - `NZ2ND`
  - `NZ2DN`
  - winograd-post

This means the design question is not only how to expose the already wrapped `TMOV` overloads, but how to let the
FIFO abstraction drive the full FIXP configuration that `TMOV(L0C->UB)` can carry.

## What A5 `TMOV(L0C->UB)` Currently Exposes

The current A5 `TMovCcToUb(...)` wrapper in `include/pto/npu/a5/TMov.hpp` already drives part of that space:

- `Quant_PRE`
- `ReLU_PRE`
- dual-destination control for split mode
- sub-block selection
- F32 channel split for specific NZ destinations
- `NZ2ND`
- `NZ2DN`

So the current A5 `TMOV` wrapper is already more capable than the previous note described.

However, the wrapper still hardcodes many FIXP / DMA controls to `0` or `false` in the final
`copy_matrix_cc_to_ub(...)` call. From the current code shape, the following advanced knobs are **not**
meaningfully exposed through the A5 `TMOV_IMPL` interface today:

- int8 / int4 channel merge
- generic element-wise options
- `Quant_POST`
- `ReLU_POST`
- bit mask
- winograd-post
- other advanced loop-enhance style controls beyond the current NZ transform setup

So there are two different gaps:

1. `TMOV(L0C->UB)` wrapper gap:
   - A5 `TMov.hpp` does not yet surface the full FIXP configuration space.
2. FIFO abstraction gap:
   - `TPipe` / `TPUSH` only route through a narrow subset of the existing `TMOV` interfaces.

## Current FIFO Gap

The current Acc-to-Vec FIFO path still calls only the basic `TMOV` forms:

- `TMOV_IMPL<TileDataVec, TileDataProd, AccToVecMode::DualModeSplitM>(vecTile, tile)`
- `TMOV_IMPL<TileDataVec, TileDataProd, AccToVecMode::DualModeSplitN>(vecTile, tile)`
- `TMOV_IMPL<TileDataCons, TileDataProd, AccToVecMode::SingleModeVec0>(vecTile, tile)`

That means the FIFO path cannot describe a general FIXP transfer policy for `L0C -> UB`.

## Key Design Conclusion

If the goal is to make `TPipe` / `TPUSH` / `TPOP` fully benefit from FIXP features by using `TMOV`, then the
first-class abstraction should no longer be just "plain TMOV vs scalar quant vs vector quant".

Instead, the abstraction should become:

- a general `TMOV(L0C->UB)` FIXP transfer configuration
- plus a FIFO routing layer that selects split mode and destination tile placement

In other words:

- `TMOV` should own the FIXP feature expression
- `TPUSH` should own FIFO routing and transfer dispatch
- `TPOP` should mainly consume the final Vec-form result

## Recommended Changes

### 1. Extend `TMov.hpp` with a general Acc -> Vec FIXP config

The current overload family is too narrow if we want to cover the real FIXP capability set.

Add a general configuration type for `TMOV(L0C->UB)`, for example:

- `quantPre`
- `reluPreMode`
- channel merge enable / mode
- channel split enable / mode
- element-wise enable / mode
- `quantPost`
- `reluPostMode`
- bit-mask enable / source
- layout transform mode:
  - none
  - `NZ2ND`
  - `NZ2DN`
  - winograd-post
  - loop-enhance related modes

Also include auxiliary operands when required, such as:

- scalar pre-quant value
- FP/scaling tile for vector quant
- optional mask / sideband tile if required by the underlying DMA mode

Then provide a new low-level helper, conceptually:

- `TMovCcToUbEx(dst, src, validRow, validCol, config)`

The existing `TMOV_IMPL(...)` overloads should remain as convenience wrappers that internally build this config.

### 2. Make `TPUSH` forward a FIXP config, not just a small overload family

For Acc -> Vec FIFO transfers, `TPUSH_IMPL` should accept a richer FIXP transfer description and forward it to
the producer-side `TMOV`.

The clean model is:

- `TPUSH_IMPL(tile, pipe)`
  - default config
- `TPUSH_IMPL(tile, pipe, fixpConfig)`
  - general FIXP path

Optional convenience overloads can still exist for common cases:

- relu-pre
- scalar quant
- vector quant

But these should just map into the same common config-based path.

### 3. Let `pushAcc2VecFiFo()` handle only routing

`pushAcc2VecFiFo()` should keep only the responsibilities that belong to FIFO routing:

- choose `SingleModeVec0`
- choose `DualModeSplitM`
- choose `DualModeSplitN`
- assign the correct FIFO storage tile / address

After that, it should call the new `TMOV` execution path with the selected mode plus the caller-provided FIXP
config.

This separation is important:

- `TMOV` owns FIXP semantics
- `pushAcc2VecFiFo()` owns FIFO placement and split dispatch

### 4. Add a transfer-policy layer to `TPipe`

Today, `TPipe` carries FIFO topology and synchronization metadata, but it does not describe the semantic contract
of an Acc -> Vec FIXP transfer.

Add a small transfer-policy layer to `TPipe` so the pipe can declare or validate:

- whether FIXP mode is enabled
- whether the path is plain / pre-quant / post-quant / transform mode
- whether sideband data is required
- whether the destination layout is ND / DN / NZ / winograd-post form

This policy does not need to hold all runtime values itself, but it should define the legal feature envelope for
the pipe.

### 5. Validate unsupported combinations at the FIFO boundary

Some combinations should be rejected before dispatching to `TMOV`.

From current A5 constraints, dual-destination split mode is already restricted. At minimum, the FIFO layer should
continue to reject unsupported cases such as:

- dual split + unsupported quant mode
- dual split + unsupported destination layout
- dual split + unsupported channel mode
- dual split + unsupported post-processing mode

This should be enforced with `static_assert` or equivalent compile-time checks close to the FIFO abstraction.

### 6. Keep `TPOP` focused on consuming the result

`TPOP` should not re-execute FIXP functionality.

For C2V UB FIFO, all FIXP work happens at producer time when `TMOV(L0C->UB)` writes the FIFO entry. By the time
the consumer pops the tile, the data in FIFO is already the final transformed Vec-form result.

So `TPOP` should mainly:

- preserve zero-copy pop semantics for UB FIFO
- preserve the final consumer tile type and layout
- validate that the consumer tile matches the pipe's transfer policy
- optionally handle any sideband agreement if a future FIXP mode introduces extra FIFO-visible metadata

## Proposed Interfaces

The sections above describe the design direction. This section turns that direction into a concrete interface
proposal for `TMov.hpp`, `TPush.hpp`, and the pipe contract.

The proposal is intentionally split into:

- a low-level FIXP config for `TMOV(L0C->UB)`
- a pipe-level legality policy
- public `TPUSH` entry points
- internal producer-side dispatch helpers
- a lightweight `TPOP` validation hook

### 1. Proposed FIXP enums and config in `TMov.hpp`

```cpp
namespace pto {

enum class FixpQuantMode : uint8_t {
    None,
    QuantPreScalar,
    QuantPreVector,
    QuantPost,
};

enum class FixpReluMode : uint8_t {
    None,
    ReluPre,
    ReluPost,
};

enum class FixpChannelMode : uint8_t {
    None,
    Int8ChannelMerge,
    Int4ChannelMerge,
    F32ChannelSplit,
};

enum class FixpElementwiseMode : uint8_t {
    None,
    Elementwise,
};

enum class FixpBitMaskMode : uint8_t {
    None,
    ConstMask,
    TileMask,
};

enum class FixpLayoutTransform : uint8_t {
    None,
    NZ2ND,
    NZ2DN,
    WinogradPost,
    LoopEnhance,
};

template <typename FpTileData = void, typename MaskTileData = void>
struct TMovCcToUbFixpConfig {
    QuantMode_t quantPre = QuantMode_t::NoQuant;
    ReluPreMode reluPreMode = ReluPreMode::NoRelu;

    FixpQuantMode quantMode = FixpQuantMode::None;
    FixpReluMode reluMode = FixpReluMode::None;
    FixpChannelMode channelMode = FixpChannelMode::None;
    FixpElementwiseMode elementwiseMode = FixpElementwiseMode::None;
    FixpBitMaskMode bitMaskMode = FixpBitMaskMode::None;
    FixpLayoutTransform layoutTransform = FixpLayoutTransform::None;

    bool enableQuantPost = false;
    bool enableReluPost = false;
    bool enableWinogradPost = false;
    bool enableLoopEnhance = false;

    uint64_t preQuantScalar = 0;
    FpTileData* fpTile = nullptr;
    MaskTileData* maskTile = nullptr;
    uint16_t constMask = 0;
};

} // namespace pto
```

Notes:

- `quantPre` and `reluPreMode` stay aligned with the existing A5 low-level programming model.
- `FixpQuantMode` / `FixpReluMode` describe the higher-level transfer intent.
- optional sideband operands are carried in the config instead of exploding the number of public overloads.

### 2. Proposed low-level `TMOV(L0C->UB)` execution entry

The current A5 wrapper should gain a config-driven entry point, while keeping the existing `TMOV_IMPL(...)`
overloads as convenience wrappers.

```cpp
namespace pto {

template <typename DstTileData, typename SrcTileData,
          typename FpTileData = void, typename MaskTileData = void>
PTO_INTERNAL void TMOV_FIXP_IMPL(
    DstTileData& dst,
    SrcTileData& src,
    const TMovCcToUbFixpConfig<FpTileData, MaskTileData>& config);

template <typename DstTileData, typename SrcTileData, AccToVecMode mode,
          typename FpTileData = void, typename MaskTileData = void>
PTO_INTERNAL void TMOV_FIXP_IMPL(
    DstTileData& dst,
    SrcTileData& src,
    const TMovCcToUbFixpConfig<FpTileData, MaskTileData>& config);

template <typename DstTileData, typename SrcTileData, AccToVecMode mode,
          typename FpTileData = void, typename MaskTileData = void>
__tf__ AICORE void TMovCcToUbEx(
    typename DstTileData::TileDType __out__ dst,
    typename SrcTileData::TileDType __in__ src,
    uint16_t validRow,
    uint16_t validCol,
    const TMovCcToUbFixpConfig<FpTileData, MaskTileData>& config);

} // namespace pto
```

Recommended wrapper behavior:

- existing plain `TMOV_IMPL(dst, src)` builds a default config and calls `TMOV_FIXP_IMPL(...)`
- existing scalar-quant and vector-quant overloads also map into the same config path
- new advanced FIXP combinations only need to be added in one place

### 3. Proposed pipe-level legality policy

`TPipe` should describe what kinds of FIXP transfers are legal on that FIFO path, without necessarily storing all
runtime operands.

```cpp
namespace pto {

struct DefaultC2VFixpPolicy {
    static constexpr bool kAllowQuantPreScalar = true;
    static constexpr bool kAllowQuantPreVector = true;
    static constexpr bool kAllowQuantPost = false;
    static constexpr bool kAllowReluPre = true;
    static constexpr bool kAllowReluPost = false;
    static constexpr bool kAllowChannelMerge = false;
    static constexpr bool kAllowChannelSplit = true;
    static constexpr bool kAllowElementwise = false;
    static constexpr bool kAllowBitMask = false;
    static constexpr bool kAllowNZ2ND = true;
    static constexpr bool kAllowNZ2DN = true;
    static constexpr bool kAllowWinogradPost = false;
    static constexpr bool kAllowLoopEnhance = false;
};

template <typename FixpPolicy = DefaultC2VFixpPolicy>
struct TPipeFixpTraits {
    using Policy = FixpPolicy;
};

template <uint8_t FlagID, FIFOType FiFoType, uint32_t SlotSize, uint32_t SlotNum, uint32_t LocalSlotNum = 2,
          bool EN_UNIT_FLAG = false, typename FixpPolicy = DefaultC2VFixpPolicy>
struct TPipe {
    using FixpTraits = TPipeFixpTraits<FixpPolicy>;
    // existing members...
};

template <uint8_t FlagID, FIFOType FiFoType, uint8_t FiFoDepth, uint8_t FiFoSyncT, typename TileDataProd,
          typename TileDataCons, bool EN_UNIT_FLAG = false, uint8_t LocalFiFoDepth = 2,
          VecCubeRatio VCRatio = VecCubeRatio::V2C1_VECS,
          typename FixpPolicy = DefaultC2VFixpPolicy>
struct TMPipe {
    using FixpTraits = TPipeFixpTraits<FixpPolicy>;
    // existing members...
};

} // namespace pto
```

This keeps the pipe responsible for legality, while `TMOV` remains responsible for programming the actual FIXP
DMA command.

### 4. Proposed public `TPUSH` interfaces

Keep the current plain entry point, and add a general config-based path for Acc -> Vec FIFO.

```cpp
namespace pto {

template <typename TileData, typename Pipe>
PTO_INTERNAL void TPUSH_IMPL(TileData& tile, Pipe& pipe);

template <typename TileData, typename Pipe, typename FpTileData = void, typename MaskTileData = void>
PTO_INTERNAL void TPUSH_IMPL(
    TileData& tile,
    Pipe& pipe,
    const TMovCcToUbFixpConfig<FpTileData, MaskTileData>& fixpConfig);

} // namespace pto
```

Optional convenience wrappers can remain for common user-facing cases:

```cpp
namespace pto {

template <ReluPreMode reluMode, typename TileData, typename Pipe>
PTO_INTERNAL void TPUSH_IMPL(TileData& tile, Pipe& pipe);

template <typename TileData, typename Pipe>
PTO_INTERNAL void TPUSH_IMPL(TileData& tile, Pipe& pipe, uint64_t preQuantScalar);

template <ReluPreMode reluMode, typename TileData, typename Pipe>
PTO_INTERNAL void TPUSH_IMPL(TileData& tile, Pipe& pipe, uint64_t preQuantScalar);

template <typename TileData, typename Pipe, typename FpTileData>
PTO_INTERNAL void TPUSH_IMPL(TileData& tile, Pipe& pipe, FpTileData& fpTile);

template <ReluPreMode reluMode, typename TileData, typename Pipe, typename FpTileData>
PTO_INTERNAL void TPUSH_IMPL(TileData& tile, Pipe& pipe, FpTileData& fpTile);

} // namespace pto
```

Recommended rule:

- all convenience overloads internally build `TMovCcToUbFixpConfig`
- only the config-based overload performs the actual producer-side dispatch

### 5. Proposed producer-side routing helpers in `TPush.hpp`

The internal helper should accept the FIXP config and only handle FIFO placement plus split-mode selection.

```cpp
namespace pto {

template <typename T, int ProdM, int ProdN, int ConsM, int ConsN, int VEC_CORES,
          typename DataFiFo, typename TileDataProd, typename TileDataCons,
          typename FpTileData = void, typename MaskTileData = void>
PTO_INTERNAL void pushAcc2VecFiFo(
    DataFiFo& fifo,
    TileDataProd& tile,
    const TMovCcToUbFixpConfig<FpTileData, MaskTileData>& fixpConfig);

template <typename TileDataProd, typename DataFiFo, typename FpTileData = void, typename MaskTileData = void>
PTO_INTERNAL void push(
    DataFiFo& fifo,
    TileDataProd& tile,
    const TMovCcToUbFixpConfig<FpTileData, MaskTileData>& fixpConfig);

} // namespace pto
```

Recommended internal dispatch shape:

```cpp
if constexpr (isSplitM) {
    ValidateAcc2VecFixpMode<TileDataVec, TileDataProd, AccToVecMode::DualModeSplitM, Pipe>(fixpConfig);
    TMOV_FIXP_IMPL<TileDataVec, TileDataProd, AccToVecMode::DualModeSplitM>(vecTile, tile, fixpConfig);
} else if constexpr (isSplitN) {
    ValidateAcc2VecFixpMode<TileDataVec, TileDataProd, AccToVecMode::DualModeSplitN, Pipe>(fixpConfig);
    TMOV_FIXP_IMPL<TileDataVec, TileDataProd, AccToVecMode::DualModeSplitN>(vecTile, tile, fixpConfig);
} else {
    ValidateAcc2VecFixpMode<TileDataCons, TileDataProd, AccToVecMode::SingleModeVec0, Pipe>(fixpConfig);
    TMOV_FIXP_IMPL<TileDataCons, TileDataProd, AccToVecMode::SingleModeVec0>(vecTile, tile, fixpConfig);
}
```

### 6. Proposed legality-check helpers

```cpp
namespace pto {

template <typename DstTileData, typename SrcTileData, AccToVecMode mode, typename Pipe,
          typename FpTileData = void, typename MaskTileData = void>
PTO_INTERNAL constexpr void ValidateAcc2VecFixpMode(
    const TMovCcToUbFixpConfig<FpTileData, MaskTileData>& config);

} // namespace pto
```

This helper should be responsible for checks such as:

- whether the pipe policy allows a requested FIXP mode
- whether the destination layout is compatible with the requested transform
- whether `DualModeSplitM` / `DualModeSplitN` support the requested feature combination
- whether required sideband tiles are present

### 7. Proposed `TPOP` interface and validation hook

`TPOP` should remain simple. The main addition is a consistency check against the pipe policy and destination tile.

```cpp
namespace pto {

template <typename TileData, typename Pipe>
PTO_INTERNAL bool TPOP_IMPL(TileData& tile, Pipe& pipe);

template <typename TileDataCons, typename Pipe>
PTO_INTERNAL constexpr void ValidateAcc2VecPopLayout();

} // namespace pto
```

Recommended behavior:

- `TPOP_IMPL(...)` stays zero-copy for UB FIFO
- `ValidateAcc2VecPopLayout()` ensures the popped tile type matches the layout / transform envelope declared by
  the pipe policy

### 8. Example user-facing usage

#### Plain path

```cpp
TPUSH_IMPL(accTile, pipe);
```

#### Scalar pre-quant + `ReLU_PRE`

```cpp
pto::TMovCcToUbFixpConfig<> cfg;
cfg.quantMode = pto::FixpQuantMode::QuantPreScalar;
cfg.quantPre = pto::GetScalarPreQuantMode<int32_t, half>();
cfg.reluMode = pto::FixpReluMode::ReluPre;
cfg.reluPreMode = pto::ReluPreMode::Relu;
cfg.preQuantScalar = scale;

TPUSH_IMPL(accTile, pipe, cfg);
```

#### `NZ2DN` transform

```cpp
pto::TMovCcToUbFixpConfig<> cfg;
cfg.layoutTransform = pto::FixpLayoutTransform::NZ2DN;

TPUSH_IMPL(accTile, pipe, cfg);
```

#### Vector quant with sideband scaling tile

```cpp
pto::TMovCcToUbFixpConfig<ScalingTile> cfg;
cfg.quantMode = pto::FixpQuantMode::QuantPreVector;
cfg.quantPre = pto::GetVectorPreQuantMode<int32_t, half>();
cfg.fpTile = &scaleTile;

TPUSH_IMPL(accTile, pipe, cfg);
```

## Practical Scope

### Single-destination C2V FIFO

This should be the main path for exposing advanced FIXP features, because layout-sensitive and post-processing
features are easiest to define when the destination is a single logical Vec tile.

This path should be the first target for:

- `Quant_PRE`
- `ReLU_PRE`
- channel merge / split where legal
- element-wise mode where legal
- `Quant_POST`
- `ReLU_POST`
- bit mask where legal
- `NZ2ND`
- `NZ2DN`
- winograd-post

### Dual split C2V FIFO

This path should expose only the subset that the backend and hardware actually allow.

The FIFO design should not assume that every FIXP feature valid in single-destination mode is also valid in
`DualModeSplitM` or `DualModeSplitN`.

So the rule should be:

- support only the hardware-legal subset
- reject the rest explicitly at compile time

## Suggested Implementation Order

1. Refactor `TMovCcToUb(...)` into a config-driven execution path that can represent the broader FIXP feature set.
2. Keep current `TMOV_IMPL(...)` overloads as sugar on top of that config path.
3. Add a config-based `TPUSH_IMPL(..., fixpConfig)` for Acc -> Vec FIFO.
4. Refactor `pushAcc2VecFiFo()` so it only computes FIFO routing and split mode, then forwards to `TMOV`.
5. Add pipe-level legality checks for unsupported split-mode / layout / post-process combinations.
6. Update `TPOP` only for stronger type/layout/policy consistency checks.
7. Add focused tests for:
   - `Quant_PRE`
   - `ReLU_PRE`
   - scalar quant
   - vector quant
   - `NZ2ND`
   - `NZ2DN`
   - channel split
   - invalid dual-mode feature combinations

## Summary

The correct model is not just "teach FIFO about a few extra `TMOV` overloads".

The real requirement is:

- recognize that FIXP normal DMA behind `TMOV(L0C->UB)` supports a broad feature set
- expand A5 `TMOV` so that this feature set can be expressed through a general config-based interface
- make `TPUSH` forward that config while still handling FIFO routing and split dispatch
- keep `TPOP` as the consumer-side typed view of the already transformed result

With this structure, `TPipe` / `TPUSH` / `TPOP` can benefit from FIXP features through `TMOV` without mixing
FIFO routing logic with low-level FIXP semantic control.
