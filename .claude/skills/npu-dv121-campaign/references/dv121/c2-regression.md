---
name: c2-regression
description: >
  Yellow-zone + daily benchmark regression over the pto-vmi corpus. Captures a
  dated baseline, diffs a fresh run against it, and gates a pull on
  PASS→FAIL / perf regressions. USE FOR: regression, baseline, yellow zone,
  v121, v200, new feature, vf_ticks, perf delta, did this pull break anything.
  STATUS: L2 (runnable) — wired to bench/ container + scripts/bench_registry.py.
---

# C2. Yellow Zone & Daily Benchmark Regression

> **Status:** L2 (runnable). Canonical spec: `e1-standardized-workflow-pi-agent.md` §5.9 REGRESSION.
> **Data substrate:** `bench/` container (`bench/README.md`).
> **Dispatch:** `python3 scripts/dispatch.py --task "..." --skill c2-regression.md --complexity balanced`
> **Direct tool:** `python3 scripts/bench_registry.py {capture|regress|show}`
>
> **For VMI/DSL version-bump regression** (shape variation + bound classification + CCE-vs-DSL),
> use the newer [`vmi-performance-analysis/regression-skill.md`](../pto-as/vmi-performance-analysis/regression-skill.md)
> instead — it runs on ecs+b10 hosts with `./run_regression.sh [--grid]`.

## When to use

- A code pull touched kernels, the compiler (pypto/ptoas), or the runtime, and you need to prove it did not break or slow the corpus.
- End of a working day: snapshot today's state as the new baseline ("baseline what we have everyday").
- A v121/v200 new feature is being validated in the **blue→yellow** zone transition.
- Someone asks "did anything regress?" / "what's our known-good baseline?"

## The loop (3 commands)

```
capture  →  registry.json + baselines/<today>.json      (baseline today's truth)
regress  →  report: regressions / fixes / perf deltas   (gate the pull; exit 1 = stop)
show     →  per-suite totals + failing cases            (answer "what's the state?")
```

All three live in `scripts/bench_registry.py`. The container layout, schema,
and semantics are documented in `bench/README.md`.

## Inputs

- **Log root** with per-case `status` + `vf_ticks.txt` (default
  `/path/to/pto-vmi/logs/run_*_logs/`, from `bench/config.json`).
- A **baseline** to compare against — the latest `bench/baselines/<date>.json`,
  or an explicit `--baseline`.
- (Optional) a captured **run** registry to regress instead of live logs
  (`--run bench/runs/<name>.json`).

## Environment assumptions

- `pto-vmi` kernels have been run (e.g. `bash pto-vmi/scripts/run_cce_part1.sh`)
  so `logs/run_*_logs/<case>/{status,vf_ticks.txt}` exist and are fresh.
- Python 3.8+ only; no extra deps (stdlib only).
- `git` reachable at `pto-vmi` for provenance SHA (degrades to `"unknown"` if not).

## Exact commands

### Capture a baseline (end of day, or after an accepted pull)

```bash
cd /path/to/skills/npu_skills/dv121
python3 scripts/bench_registry.py capture
# writes bench/registry.json + bench/baselines/<YYYY-MM-DD>.json
# to refresh without snapshotting: --no-baseline
```

### Regress (did this pull break/slow anything?)

```bash
# live logs vs latest baseline — the everyday gate
python3 scripts/bench_registry.py regress

# explicit run vs explicit baseline, full report written out
python3 scripts/bench_registry.py regress \
    --run bench/runs/2026-07-29.json \
    --baseline bench/baselines/2026-07-28.json \
    --out bench/runs/2026-07-29.report.json --markdown
```

### Show current state

```bash
python3 scripts/bench_registry.py show --markdown   # paste into weekly notes
```

### Daily regression (one command — the everyday procedure)

```bash
# On the A5 sim host (e.g. the A5 sim host): full rerun + capture + regress vs yesterday
bash scripts/daily_regression.sh

# Local skills box (no A5 sim): regress over existing logs only
SKIP_RUN=1 bash scripts/daily_regression.sh
```

`daily_regression.sh` re-runs the corpus, captures today's snapshot, and regresses
it against the previous day's baseline. Exit code = the regress result
(0 clean / 1 regressions / 2 no prior baseline), so it can gate a cron job or a
pull. First-ever run adopts the initial baseline; every subsequent run diffs
today-vs-yesterday.

## Cheapest validation command

```bash
python3 scripts/bench_registry.py regress && echo CLEAN || echo REGRESSIONS
```

## Expected artifacts, metrics, exit codes

| Artifact | Path | Meaning |
| --- | --- | --- |
| Live registry | `bench/registry.json` | latest aggregated corpus state |
| Dated baseline | `bench/baselines/<date>.json` | immutable per-day snapshot (SHA-stamped) |
| Regression report | `bench/runs/<name>.report.json` | full diff (regressions/fixes/perf/new/removed) |

| `regress` exit | Meaning | Action |
| --- | --- | --- |
| `0` | clean — only fixes/improvements, or no change | pull is safe to merge |
| `1` | **regressions** — a PASS→FAIL or a beyond-tolerance perf slowdown | do not merge; investigate, file defect (E3) |
| `2` | no baseline to compare against | run `capture` first |

Report buckets: **correctness regression** (PASS→FAIL), **correctness fix**
(FAIL→PASS), **perf regression** (slower > tolerance), **perf improvement**
(faster > tolerance), **new case**, **removed case**.

## Interpretation rules

- A **correctness regression** is always blocking, even for one case. Treat it
  as a real defect until proven otherwise — do not re-baseline to make it
  disappear. If it is a genuine intended behavior change, update the golden
  (B1) first, then re-capture; record *why* in the dashboard.
- A **perf regression** beyond tolerance is blocking *only* if the case was
  pass-pass. A case that newly fails has no comparable ticks — count it under
  correctness, not perf.
- A **fix** (FAIL→PASS) is the loop's positive signal; promote it into the
  skill changelog and weekly summary.
- **New cases** are informational — usually a new kernel landed. After they
  stabilize, the next day's baseline absorbs them.
- The SHA in provenance ties a baseline to an exact repo state. If a
  regression report shows the *same* SHA on both sides, the regression came
  from the run environment (flaky sim, stale logs), not the code — re-run
  before concluding.
- Tolerance defaults (`perf_tolerance_pct: 5`, `perf_abs_ticks: 2`) ignore
  ≤2-tick changes. Tune in `bench/config.json` if a kernel family is noisy.

## Common failure modes

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `no baseline found` (exit 2) | `capture` never ran | run `capture` first |
| `log root not found` | wrong `--logs` / repo moved | fix `bench/config.json` `log_root` |
| Spurious perf regressions on tiny kernels | noise floor too low | raise `perf_abs_ticks` in config |
| A known-fail flips to "regression" | baseline captured it as PASS by mistake | re-capture the baseline from a clean run |
| Same SHA both sides but regression | stale logs / flaky simulator | re-run the suite, then re-regress |
| New suite not captured | not under `run_*_logs/` glob | symlink/renane its dir, or extend config |

## One next experiment

If a regression is real and not yet a filed defect: **bisect by suite** —
`regress --run` against a run captured from a single suite to localize whether
the breakage is in cce-part1, part2, or a new dsl/vmi suite. Then narrow to the
single case and diff its `run.log` / `*.instr_log.dump` against the baseline
run's logs (kept per-case under `pto-vmi/logs/.../<case>/`).

## Related skills

- **C1 coverage** (must run first per E1 §5.9 Step 3) — confirms the targeted
  features even have testcases before regression claims coverage.
- **B1 golden** — owns the correctness reference a regression validates against.
- **A6 unified perf** — owns the *interpretation* of a perf regression
  (roofline/IPC attribution) once C2 has *detected* it.
- **E3 audit** — file a defect for any real regression; never silently
  re-baseline over it.

## Dependencies

Requires: **C1** (must complete first). Feeds: **A6**, **E3**, weekly summary.

## Dashboard update rule

On every `regress` run, update the Skill Health Dashboard row for C2 with:
run date, baseline date+SHA, counts
(regressions / fixes / perf-deltas / new), and exit code. On every `capture`,
update the "latest baseline" field (date + SHA + totals). A regression that
blocks a pull is a dashboard event, not a footnote.

## Example prompt and final answer

**Prompt:**
> We pulled the latest pypto and reran the cce corpus. Did anything regress vs
> yesterday's baseline?

**Final answer shape:**
> Regressed 63 cases against baseline 2026-07-28 (sha fd7465c). Exit 1:
> 1 correctness regression — `BlkScaleMulKernel.case1_half_...` PASS→FAIL.
> 0 perf regressions within 5%/2-tick tolerance. 1 new case (BrandNewKernel).
> Blocking: do not merge until the regression is explained or fixed and an
> issue is filed (E3). Suggested next step: bisect by suite to localize, then
> diff `run.log` for that case against the baseline run.

## TODO (toward L3 diagnostic)

- [ ] Multi-root config (dsl/vmi/msprof log dirs not under `pto-vmi/logs/`)
- [ ] Per-suite tolerance overrides (noisy kernel families)
- [ ] Wire `regress` exit code into `dispatch.py` as a hard gate (REGRESSION task type)
- [ ] Auto-attach the failing case's `run.log` tail to the report
