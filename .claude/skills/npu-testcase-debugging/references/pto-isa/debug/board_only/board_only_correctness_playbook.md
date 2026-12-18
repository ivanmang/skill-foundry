# Board-Only Correctness Playbook (sim passes, board fails)

> **Use when:** all sim tests pass bit-exact, but a subset fails on real
> NPU board with deterministic-looking offsets and/or all-zero outputs.
> The advice here is distilled from the BF16 MXFP8 4×2040 / 3×1023 /
> 2×1000 / fp16_2×1023 board failures in `pto-isa_4013` (TQuant.hpp).
> See `pto-isa/instructions/tquant-mxfp8.md` §14 for the full case study.

## TL;DR — first three things to check

1. **POST_UPDATE writes (`vstus` / `vstas`) anywhere on the path?**
   Replace with absolute-offset `vsts` before doing anything else.
   POST_UPDATE is a recurring board-only correctness hazard in this
   codebase.

2. **Decimal vs hex in the failing index.**
   `tests/common/test_common.h` prints failures as `idx: 0x<N>` but
   the `0x` is a **literal prefix and `<N>` is decimal**. Always
   convert and check: does `idx == paddedCols × N` for some row N?
   If yes, suspect a row-boundary store hazard.

3. **"Non-deterministic" is almost never actually non-deterministic.**
   In every case to date it was **two or more deterministic bugs
   interfering**. Fix one, the visible failure set shifts. Do not
   chase it as a timing race until you have eliminated the
   deterministic possibilities below.

## The hazard catalogue

These are board-only hazards observed in `pto-isa_4013` whose sim is
fully permissive. Sim passing is **not** evidence the kernel is correct.

### H1. POST_UPDATE `vstus` / `vstas` are unreliable

- Sim: always correct.
- Board: writes silently dropped or partially applied for some
  iterations of a per-row loop. Pattern: trailing pad columns of
  some-but-not-all rows remain garbage.
- **Fix:** plain `vsts` with absolute element offset and an
  appropriate predicate. No POST_UPDATE.
- Encountered in: `ZeroPadColumns_Unaligned`, multiple
  AbsReduceMax 2D variants.

### H2. Full-VL `vsts NORM_B8` 256-byte stores can drop the first byte
at row-boundary windows

- Sim: always correct.
- Board: in BF16/FP16 `CalcQuantizedFP8Values_B16_Window`, back-to-back
  full-VL `NORM_B8` stores were observed to drop the first byte of the
  window whose UB offset lands at `paddedCols × N`. Fingerprint: a
  zero in golden-vs-actual at exactly that offset, sometimes 1 byte,
  sometimes up to `paddedCols − validCols` bytes.
- **Fix:** for full-VL windows, store as `NORM_B32` (same 256 bytes
  as 64 × u32 lanes). Address arithmetic switches to u32 offset.
  Partial trailing windows must remain `NORM_B8` because the count
  may not be divisible by 4.
- This is byte-granularity-specific. NORM_B16 and NORM_B32 are
  unaffected.

### H3. `plt_b*(N == VL)` is not equivalent to `pset(PAT_ALL)`

- Sim: equivalent for any N ≤ VL.
- Board: a sequence of `plt_b8(256)` / `plt_b16(128)` calls feeding
  adjacent `NORM_B8` stores has been observed to drop the first byte
  of the next store. Use `pset(PAT_ALL)` / `pset_b8(PAT_ALL)` for
  full-VL fast paths and reserve `plt_b*` / `CreatePredicate` for
  genuinely partial windows.

### H4. Sub-VL `NORM_B8` stores at the boundary corrupt the next store

- Sim: always correct.
- Board: a `vsts NORM_B8` whose `b8_count < VL` placed at offset
  `k × VL` corrupts the first byte of the next VL-aligned `NORM_B8`
  store. Mitigation: keep partial windows at the **end** of the dst
  region (caller should not interleave partial and full windows
  back-to-back).

### H5. UB load alignment requirements are stricter on board than sim

- Sim: tolerates 16-byte-aligned `vlds` for any layout.
- Board: errcode 340 / subErrType 0x4 ("UB-alignment fault") on
  PK_B16 per-row offsets that aren't 32-byte aligned. Always
  ensure each row start is multiple of 32 bytes for `DINTLV_B16`,
  multiple of 32 bytes for `NORM_B8` writes, etc.

### H6. The 2D AbsReduceMax / Calc / Extract helpers are sim-only

- The `AbsReduceMax_b16_ND_2D`, `ExtractB8ExponentAndScaling_2D`,
  `CalcQuantizedFP8Values_2D` family in TQuant.hpp pass sim but
  exhibit H1 + H2 on board for any case with `validCols < srcCols`.
- **Use the unified 1D-flat dispatch** over a zero-padded UB buffer
  instead. Production path: `ZeroPadSourceTile` → flat
  `AbsReduceMax_b16_ND` → flat `ExtractB8ExponentAndScaling` → flat
  `CalcQuantizedFP8Values`.

## Diagnostic workflow

When a board-only failure appears:

1. **Map every failing decimal idx to `paddedCols`, `srcCols`, and
   per-row offsets.** If `idx % paddedCols == 0`, you almost certainly
   have a row-boundary store hazard (H2/H3/H4) or a row-boundary
   pad hazard (H1).

2. **Audit every write on the path for POST_UPDATE.** Replace
   `vstus` / `vstas` with absolute-offset `vsts` first. This is
   almost free and rules out the most common cause.

3. **Audit every full-VL `NORM_B8` store.** If the failing offsets
   correspond to its destinations, switch to `NORM_B32` for the
   full-VL fast path while keeping `NORM_B8` for partial trailing
   windows.

4. **Audit predicate generation.** Replace `plt_b*(N == VL)` and
   `CreatePredicate<T>(elemPerVL)` with `PSetTyped<T>(PAT_ALL)` /
   `pset_b8(PAT_ALL)` in full-VL fast paths.

5. **If two failures look "non-deterministic across runs":** assume
   they are independent bugs. Do not add `mem_bar` and call it done;
   bisect by case (which paddedCols, which validRows, which dtype)
   and apply the appropriate fix from the hazard catalogue.

## Patterns that did NOT work (don't repeat them)

The TQuant board failure resisted these for a long time. Avoid
repeating them as first-line attempts:

- `mem_bar(VST_VLD)` after `CalcQuantizedFP8Values` — made things
  worse.
- `mem_bar(VST_VLD)` inside the pad loop — neutral.
- `mem_bar(VV_ALL)` between Calc iterations — neutral, sometimes
  shifts the failure to a different case.
- Replacing the RMW pad pattern (`vlds → vsel → vsts`) with a
  write-only `vsts(zero, preg_pad)` — neutral, did not fix it
  (though it's a slightly cleaner pattern, keep it).
- `cce::printf` inside `__VEC_SCOPE__` — kernel fails to launch.

The actual fixes are **address-side** (replace POST_UPDATE; use
absolute offset) and **store-granularity-side** (use NORM_B32 for
full-VL FP8 stores), not barrier-side.

## Required regression coverage

A BF16/FP16 MXFP8-style kernel must include cases that exercise:

| Coverage axis              | Example case      | Why                          |
|----------------------------|-------------------|------------------------------|
| sub-VL row                 | `bf16_2×16`       | single-VL load, no pad VL    |
| Multi-VL-per-row + pad     | `bf16_2×1000`     | exercises pad arm of H1      |
| Max in-row padding         | `bf16_3×1023`     | 1 valid elem in last group   |
| Multi-VL pad + 2 pad VLs   | `bf16_4×2040`     | needs both H1 and H2 fixes   |
| FP16 variant               | `fp16_2×1023`     | FP16 of multi-VL pad         |
| No-pad happy path          | `bf16_128×128`    | exercises VLAligned arm      |

Without all six, you cannot conclude a kernel is correct on board.
The first 5 each isolate a different combination of the hazards.
