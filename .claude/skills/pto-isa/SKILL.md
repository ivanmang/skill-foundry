---
name: pto-isa
description: >
  Run and triage pto-isa regression: CPU simulator ST and NPU simulator ST
  (A5/A3/A6, incl. the A6 dav_9201 / v200 workflow), plus env/soc handling and
  known failure patterns. Use when working in the pto-isa repo, running pto-isa
  tests, or asked for a pto-isa regression run or failure triage.
  Not for ST studies, tilelang exploration, or SIMT-vs-SIMD performance analysis
  (skill:st-analysis, skill:skills-library-router), nor kernel-authoring
  knowledge (skill:npu-pto-isa-reference), nor the pto-vmi target (skill:pto-vmi).
relations:
  composes_with: [npu-pto-isa-reference, npu-testcase-debugging]
license: CANN Open Software License Agreement Version 2.0
compatibility: Requires python3 and git. CPU-ST needs clang++>=15 or g++>=13; NPU-sim needs a CANN simulator (A6 dav_9201 runs on the yellow machine).
category: regression
origin: native
maturity: ready
owner: skill-foundry
---

# PTO-ISA regression adapter

Target-specific knowledge for the generic pipeline skills. The machine-readable
version is `config/suites.json` + `config/arches.json`; this skill documents the
commands, env, and triage.

## When NOT to use

This skill is only the runner/triage adapter for pto-isa regression suites. Do
not route it for:

- ST studies, tilelang exploration, or SIMT-vs-SIMD performance analysis — use
  `skill:st-analysis` (entry point `skill:skills-library-router`).
- Authoring PTO kernels or understanding instruction semantics — use
  `skill:npu-pto-isa-reference`.
- The pto-vmi (DSL) target — use `skill:pto-vmi`.
- Writing a single formula body (e.g. a dot-product) — use the formula skills
  (`skill:formula-dot-product`).

Here "ST" means pto-isa's single-test suites (CPU-ST, NPU-sim ST), not ST
studies of kernel performance.

## Repo

- `~/pto-isa` (override with `PTO_ISA_REPO`).
- Build/test/lint entry points are in `~/pto-isa/AGENTS.md` and
  `~/pto-isa/tests/README.md`.

## Suite commands (M1)

| Suite | Command |
|---|---|
| CPU-ST | `python3 tests/run_cpu.py --clean --verbose` (needs clang++>=15 or g++>=13) |
| NPU-sim A5 | `bash tests/run_st.sh --a5 --sim --all` |
| NPU-sim A3 | `bash tests/run_st.sh --a3 --sim --all` |
| NPU-sim A6 | `python3 tests/script/run_st.py -r sim -v a6 -t all` |

Via the workflow script (normalizes to run.json + reports + diffs):

```bash
python3 -m skill_foundry.workflow.status                       # what can run here (auto-detected)
python3 -m skill_foundry.workflow.run --all-suites --dry-run   # preview before running
python3 -m skill_foundry.workflow.run --all-suites --parallel  # runnable suites concurrently
python3 -m skill_foundry.workflow.run --suite npu-sim-a5              # full A5 ST suite (run_st.sh)
python3 -m skill_foundry.workflow.run --suite cpu-st --testcase tadd --filter 'TADDTest.case_*'   # one gtest case
```

Single testcase / filter (raw pto-isa runner):

```bash
python3 tests/run_cpu.py --testcase tadd --gtest_filter 'TADDTest.case_float_64x64_64x64'
python3 tests/script/run_st.py -r sim -v a5 -t tadd -g TADDTest.case_float_64x64_64x64
```

## Env

- `source <cann>/set_env.sh` sets `ASCEND_HOME_PATH` and friends (driver does
  this via `env_setup`).
- A6 (dav_9201): A6 support is split across CANN versions — some toolkits have
  the sim, some the headers. Check `references/cann-matrix.md`, and when
  compiling put `-I $PTO_ISA_PATH` FIRST.

## Arch / soc

| -v | soc | note |
|---|---|---|
| a3 | Ascend910B1 | A2/A3 (Ascend910B/C) |
| a5 | Ascend950PR_9599 → Ascend910_9599 | Ascend950 |
| a6 | dav_9201 | A6 sim, march dav-920r1-vec |

Full table: `references/env.md`.

## Triage

1. Read the first concrete error line from the raw log.
2. Classify: compile / link / camodel / numeric-wrong / alignment / soc-mismatch
   / env-leak / timeout.
3. Match against `references/known-failures.md` before treating as new.
4. If the user corrects the triage, or the cause is new and reusable, log it
   so it can be promoted: `./harness teach "symptom -> fix -> where"`.
5. Build/run failures are auto-drafted to `learnings/recent.md` by the workflow
   (`session_digest` after a run) and the ST runners (`ingest_error` on a build
   error); review the drafts and `./harness promote --pr` anything reusable.

## References

- `references/suite-matrix.md` — full regression surface + entry points
- `references/known-failures.md` — triage corpus
- `references/env.md` — arch/soc/env/version pins
- `references/cann-matrix.md` — which CANN supports which arch (compile + simulate)
- `references/ca-metrics.md` — CA-analysis constants (clock, SIMT widths, MTE3 write estimate)
- `references/porting-and-compliance.md` — OAT/license, build/layout, A6 porting, regression hygiene

## Gotchas

- CPU-ST cannot build on the blue laptop (g++11); run on ecs/yellow/b10.
- NPU-sim `-v` auto-derives the simulator soc; do not pass an extra soc flag.
- Comm async tests need CANN 9.0+ — keep them gated (M3).
- Lint pins: clang-format v18.1.8, `~/.local/bin/ruff` v0.14.14.
- A6 ST testcases are separate copies under `tests/npu/a6/src/st/testcase/<name>/` (not arch-guarded a5 reuse); register them in `ALL_TESTCASES`, use per-test `aclInit`/`aclrtSetDevice`/…/`aclrtResetDevice`/`aclFinalize`, and `tests/common/test_common.h`.
- generate TSEL integer inputs with np.random.randint over non-overlapping ranges like [0,64) and [64,128) instead of rand().astype(int); keep rand+astype for float dtypes (was: np.random.rand(...).astype(dtype) truncates integer dtypes to 0 so all inputs and golden are zero and mask branches are indistinguishable) — `TSEL test-data generator dtype sampling`
- in split-store loops, do not keep a parallel scalar counter beside plt/POST_UPDATE — let CreatePredicate own the decrement and compute full pairs as validCol/(2*E) with an explicit tail (was: manual sReg -= pred0 after CreatePredicate double-decrements because POST_UPDATE already zeroes or mutates pred0 and subtracts the full vector length; this leaves sReg stale and RemLoop overruns the valid tile) — `CreatePredicate POST_UPDATE in split-store loops`
- treat plt_b8/plt_b16/plt_b32 POST_UPDATE as always subtracting the full vector length — do not assume it decrements by active lanes only (was: assumed predicate setup decrements scalar only by the active lanes when issuing a partial store) — `plt_b8/plt_b16/plt_b32 POST_UPDATE scalar semantics`
- verify LSB-first mask generation with numpy.unpackbits(..., bitorder='little'), not the default 'big' (was: numpy.unpackbits defaults to bitorder='big' while TSEL golden logic unpacks mask bytes LSB-first, so an independent check can falsely mismatch) — `mask verification against numpy.unpackbits`
- regenerate committed baselines if a middle TSEL case switches rand→randint — the shared numpy RNG state shifts later float values (was: switching a middle case from np.random.rand to np.random.randint shifts the shared numpy RNG state and changes values for later float cases) — `shared global RNG in TSEL test generators`
- when polling a remote regression, expect no output during the build phase (build_project buffers it) — keep waiting for the suite markers (was: log showed only the start marker with no build output and the job looked stuck) — `monitoring a5 tsel tsels regressions on ecs`
