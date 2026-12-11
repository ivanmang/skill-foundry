# ST analysis

Start at `procedure.md`. Section order is `spine.md`. Claim and comparison rules: `claims.md`, `comparison.md`. Which of SIMT and SIMD runs: `other-mode.md`.

`spine.md` defines instruction vs schedule, §2/§4 bullet style, and the best thread (the winner of the baseline sweep). `Analysis.baseline.md` holds the first bodies and that sweep. `ANALYSIS.md` holds the kept schedules and ends §4 at the operation breakdown. Single-opcode studies and `<case-name>-theoretical-simt.md` / `<case-name>-theoretical-simd.md` are written only when the theoretical model was asked for. Those studies look up `cce/techniques/op-bursts.md` (SIMT) and `cce/techniques/simd-op-bursts.md` (SIMD) first — cite a matching cell; climb only when none matches. Methods for those stages are under `tilelang/techniques/`. Do not open a note outside this library for the layout.

**Target shape:** `Analysis.baseline.md` + `ANALYSIS.md`. When theory was asked for, also `simt-uarch/` and, if SIMD is in the study, `simd-uarch/`. Procedure ends with a **done checklist** — do not mark `ok` until it passes.
