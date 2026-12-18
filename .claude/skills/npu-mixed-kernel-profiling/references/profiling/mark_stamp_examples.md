# Mark-Stamp Instrumentation Examples

Use these examples when adding low-overhead stamps to a PTO-ISA mixed kernel.

## ID Contract and Macro Template

This example uses the FlashAttention stage names (`QK,P,PV,GU`). For a different kernel, replace the enum values with your own stage names and adjust `kProfileStageCount`.

```cpp
enum class ProfileStage : uint16_t
{
    QK,
    P,
    PV,
    GU,
};

#if defined(ENABLE_PROFILE_STAMP)
constexpr uint16_t kProfileStageCount = 4;
constexpr uint16_t kProfileStampStride = 4000 / kProfileStageCount;
#define PROFILE_STAMP(pipe, stage, sample) \
    bisheng::cce::mark_stamp<pipe>(static_cast<uint16_t>(stage) * kProfileStampStride + (sample))
#else
#define PROFILE_STAMP(pipe, stage, sample)
#endif
```

Rules:

- Keep `sample` below `kProfileStampStride`.
- Keep `4000..4095` unused for temporary debug stamps.
- Use the same stage enum order in the converter `--stage-names` argument.
- Guard stamps with a compile flag so final performance runs can remove them.

## Placement Pattern

Place the stamp after the operation being measured and before publishing the dependency when possible.

```cpp
TLOAD(qTile, qGlobal);
TLOAD(kTile, kGlobal);
PROFILE_STAMP(PIPE_MTE2, ProfileStage::QK, tileId);

TEXTRACT(al0, aL1, 0, 0);
TEXTRACT(bl0, bL1, 0, 0);
PROFILE_STAMP(PIPE_MTE1, ProfileStage::QK, tileId);

TMATMUL(qkAcc, al0, bl0);
PROFILE_STAMP(PIPE_M, ProfileStage::QK, tileId);

TMOV(qkVec, qkAcc);
PROFILE_STAMP(PIPE_FIX, ProfileStage::QK, tileId);
```

## Native Pipe Timestamp Rule

Use the native `tid` of each `MarkStamp` record to split that lane:

| Engine lane | Stamp `tid` to use |
| --- | --- |
| `MTE2` | `MTE2` |
| `MTE1` | `MTE1` |
| `CUBE` | `CUBE` |
| `Fixpipe` | `Fixpipe` |
| `VECTOR` | `VECTOR` |
| `MTE3` | `MTE3` |

Do not use scalar-pipe marks to split data movement lanes. Scalar marks can be useful for correlation, but they are not the retire timestamp of `MTE2`, `MTE1`, `Fixpipe`, or `MTE3`.

## Profiler Tail Fragment

`trace.json` can show a tiny active fragment after a native mark is retired. Keep it by default for timing fidelity. For readability, the reference converter supports:

```bash
--post-stamp-tail-epsilon-us 0.01
```

Start with `0.01 us`; increase only after checking the observed post-stamp tail histogram. This filter removes only the small remainder after an in-event native mark, not arbitrary short engine work.
