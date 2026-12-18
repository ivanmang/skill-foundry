# DV121 Benchmark Container

The single bounded home for the **massive pto-vmi benchmark corpus** (~370
cce/dsl/vmi kernels) and the loop that keeps it honest: **capture → baseline →
regress**, every day. This replaces scattered README tables and raw per-case
logs with a machine-readable registry, dated immutable baselines, and an
automated regression diff.

> This is the data backing the **C2 Yellow Zone Regression** skill
> (`../c2-regression.md`). The C2 skill is the *workflow*; this container is
> the *state*. Read `../c2-regression.md` for when/how an agent runs regression.

## Why a container

Before this, benchmark truth lived in three places that drifted apart:

1. `pto-vmi/README.md` — hand-maintained tables of `Tests 2/2 ✅` (correctness
   only, no perf, goes stale the moment a run changes).
2. `pto-vmi/logs/run_*_logs/<case>/` — raw per-case `status` + `vf_ticks.txt`
   (accurate, but unaggregated and undiffable).
3. `seg_topics/.../regression_skill.md` "Known Good Baseline (date)" — the
   *pattern* the team already trusts, but applied to one study, not the corpus.

This container makes pattern #3 systematic across the whole corpus.

## Layout

```
bench/
  config.json            # log-root sources + perf tolerance (edit to add dsl/vmi runs)
  registry.json          # LIVE current state of every kernel (machine-readable)
  baselines/
    2026-07-28.json      # immutable dated snapshot (one per day; never edited after the day rolls)
    ...
  runs/                  # incoming fresh-run registries to regress (e.g. from CI / a new pull)
  README.md              # this file
```

## The daily loop

```
  ┌─────────────────────────────────────────────────────────────────────┐
  │  pto-isa repo (testcases) ── run_st.py -r sim -v a5 ──> gtest stdout │
  └─────────────────────────────────────────────────────────────────────┘
                         │  run_ptoisa.py wraps it, parses gtest,
                         │  writes per-test status + gtest.json
                         ▼
            capture  (scripts/bench_registry.py capture)
                         │  aggregates all suites (run_*_logs)
                         ▼
        registry.json  (live)  +  baselines/<today>_ptoisa.json  (snapshot)
                         │
                         │  next day: pull code, rerun, then:
                         ▼
            regress   (scripts/bench_registry.py regress)
                         │  diffs current logs vs latest ptoisa baseline
                         ▼
          report:  PASS→FAIL regressions | FAIL→PASS fixes
                   perf deltas (tolerance-gated) | new/removed cases
                   exit 1 if any regression, else 0  →  gate the pull
```

**Primary corpus: pto-isa** (`run_st.py -r sim -v a5 -t <test>`), which builds
with bisheng and runs the A5 (`Ascend910_9599`) camodel simulator. This is the
harness that runs locally. `scripts/run_ptoisa.py` wraps it, parses gtest
output, and writes per-test `status` + `gtest.json` into
`pto-isa/logs/run_ptoisa_a5_logs/` in the layout `bench_registry.py` scans.

**pto-vmi** is kept as **historical baseline data** (`baselines/*_ptovmi.json`)
only — it cannot compile locally (missing `pto/pto-inst.hpp` headers) and is
not the daily corpus. Baseline filenames are corpus-stamped
(`<date>_<corpus>.json`) so the two never collide, and `regress` refuses to
cross-compare them.

## ⚠️ RAM constraint (why a run can't complete on a small box)

The A5 camodel simulator builds a **full 32-core die model** — ~5.6 GB resident
per test. On this 7.4 GB skills box (with an editor running) every sim run is
**OOM-killed** (confirmed in `dmesg`: `tcvt` 5.6 GB RSS, `tadd` 6.2 GB RSS, both
`SIGKILL -9`). The harness itself works: `run_st.py` compiles cleanly with
bisheng and launches the sim + gtest — it just can't fit in RAM here.

**Run the daily regression on a host with enough RAM** (e.g. the A5 sim host, the
team's A5 sim host) or with heavy apps closed. `SKIP_RUN=1` runs the
capture+regress steps over existing logs without the sim rerun.

### 1. Capture (baseline what we have, today)

```bash
cd /path/to/skills/npu_skills/dv121
python3 scripts/bench_registry.py capture
```

Scans every `pto-vmi/logs/run_*_logs/` suite, reads each case's `status` and
`vf_ticks.txt`, and writes:

- `bench/registry.json` — the live registry (latest known state).
- `bench/baselines/<YYYY-MM-DD>.json` — today's immutable snapshot, stamped
  with the pto-vmi git SHA for provenance.

Run this at the end of every working day (or after any accepted benchmark
pull). Old day-files are never overwritten — they are the regression history.

### 2. Regress (did today's pull break or slow anything?)

```bash
# compare live logs vs the most recent baseline
python3 scripts/bench_registry.py regress

# compare a specific captured run vs a specific baseline
python3 scripts/bench_registry.py regress \
    --run bench/runs/2026-07-29.json \
    --baseline bench/baselines/2026-07-28.json \
    --out bench/runs/2026-07-29.report.json --markdown
```

Classifies every case into one bucket and exits nonzero on regression:

| Bucket | Meaning | Counts as regression? |
| --- | --- | --- |
| Correctness regression | `PASS` (baseline) → non-pass (now) | **yes** |
| Correctness fix | non-pass (baseline) → `PASS` (now) | no (good) |
| Perf regression | `vf_ticks` grew beyond tolerance | **yes** |
| Perf improvement | `vf_ticks` shrank beyond tolerance | no (good) |
| New case | present now, absent in baseline | no (informational) |
| Removed case | absent now, present in baseline | no (informational) |

Tolerance (in `config.json`): `perf_tolerance_pct: 5` and `perf_abs_ticks: 2`
(changes ≤2 ticks are ignored as noise on tiny kernels). Tune per-suite if a
kernel family needs tighter/looser bounds.

Exit code: `0` clean / fixes-only, `1` regressions found, `2` no baseline to
compare against. Wire this into the E1 dispatcher or CI to **gate** a code pull
— a pull that flips exit code to 1 does not merge until the regression is
explained or fixed (and a model/compiler defect is filed per E3).

### 3. Show (what is the current state?)

```bash
python3 scripts/bench_registry.py show            # per-suite totals + failing cases
python3 scripts/bench_registry.py show --markdown # for pasting into weekly notes
```

## Registry schema (v1)

```jsonc
{
  "version": 1,
  "generated_at": "2026-07-28T03:17:20+00:00",
  "provenance": { "repo": ".../pto-vmi", "sha": "fd7465c", "log_root": "...", "suite_glob": "run_*_logs" },
  "totals": { "pass": 61, "fail": 2, "unknown": 0, "total": 63 },
  "suites": {
    "run_cce_part1_logs": {
      "totals": { "pass": 51, "fail": 2, "unknown": 0, "total": 53 },
      "cases": {
        "BlkScaleMulKernel.case1_half_Rows_1_Cols_128": { "status": "PASS", "vf_ticks": 54 },
        "clippedSwigluKernel.case5_half_interleaved_Rows_1_Cols_64": { "status": "FAIL (exit=1)", "vf_ticks": null }
      }
    }
  }
}
```

A baseline file is the same object plus `"kind": "baseline"` and
`"baseline_date": "YYYY-MM-DD"`.

## Adding new benchmark suites (dsl, vmi, msprof runs)

The container is suite-agnostic: anything that drops per-case `status` +
`vf_ticks.txt` under a `run_*_logs/` directory is captured automatically. To
add a suite that lives elsewhere or uses a different perf metric, extend
`config.json` (multi-root support is a TODO) or symlink its log dir under
`pto-isa/logs/run_<name>_logs/` (or extend `config.json`).

| Suite | Cases | Pass | Fail |
| --- | --- | --- | --- |
| `run_cce_part1_logs` | 53 | 51 | 2 |
| `run_cce_part2_logs` | 10 | 10 | 0 |
| **total** | **63** | **61** | **2** |

Known non-pass cases as of the first baseline (`fd7465c`):

- `run_cce_part1_logs/clippedSwigluKernel.case5_half_interleaved_Rows_1_Cols_64` — `FAIL (exit=1)`
- `run_cce_part1_logs/clippedSwigluKernel.case6_half_interleaved_Rows_1_Cols_128` — `FAIL (exit=1)`

These two are the **seed known-failures**. They are recorded as fail in the
baseline (not regressions) until a pull fixes them, at which point they flip to
**fixes** in the regression report — the loop's first positive signal.

## Relationship to the plan

This realizes plan §4.4 Workstream D (corpus/coverage/regression) and the
benchmark-registry portion of §4.4 Workstream C, and systematizes the
"Known Good Baseline (date)" pattern from
`seg_topics/pypto_stack_overview_qwen_study/regression_skill.md`. It is the
data substrate the C2 skill operates on.
