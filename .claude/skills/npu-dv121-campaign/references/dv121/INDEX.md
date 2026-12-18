# DV121 Skills Index

Directory of DV121 PTO-ISA AI agent skills. The **E1 router** (`SKILL.md`) is the
entry point; it dispatches to the 16 specialized skills below via
`scripts/dispatch.py` (headless `pi --print`, no server).

> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` — read it for the full
> framework (architecture, guardrails, dispatch protocol, token accounting, open
> questions). Each skill file below is a Phase 1 placeholder; full workflow content
> lands in Phase 2 (A/B/C/D) / Phase 3 (E3).

## E — Router & Runtime

| Skill | File | Status | Purpose |
| ----- | ---- | ------ | ------- |
| **E1** Router | `SKILL.md` (this dir) + `e1-standardized-workflow-pi-agent.md` (spec) | ✅ Phase 1 | Routing brain + pi-agent execution shell |
| **E2** Dead-Loop Monitor | `e2-dead-loop.md` | placeholder (Phase 2) | Wrapper-level dead-loop detection (pi has no native `doom_loop`) |
| **E3** Agent Audit | `e3-audit.md` | placeholder (Phase 3) | Hallucination / workaround-masking / missed-issue audit |

## A — Performance

| Skill | File | Model tier | Purpose |
| ----- | ---- | ---------- | ------- |
| **A1** MoE Perf Loop | `a1-moe-perf.md` | balanced (`qwen3.7-max`) | Iterative MoE optimization; IPC/UB/EX attribution |
| **A2** CA Model Reverse | `a2-ca-reverse.md` | heavy (`deepseek-v4-pro`) | Reverse-engineer CA model from `.so`; throughput docs |
| **A3** Roofline | `a3-roofline.md` | balanced (`qwen3.7-max`) | Theoretical roofline vs measured; instruction gap |
| **A4** Microbench | `a4-microbench.md` | balanced (default) | Sweep + regression coefficients for projection |
| **A5** SIMT-GPU Compare | `a5-simt-gpu-compare.md` | balanced (default) | NPU SIMT vs GPU single-SM comparison |
| **A6** Unified Perf | `a6-unified-perf.md` | balanced (`qwen3.7-max`) | Perf entry point; bottleneck classification (accuracy-critical, §8.3) |

## B — Correctness

| Skill | File | Model tier | Purpose |
| ----- | ---- | ---------- | ------- |
| **B1** Golden | `b1-golden.md` | fast (`qwen3.6-plus`) | Python numpy golden from ISA/op spec (+ L0A/L0B/L0C) |
| **B2** Timing | `b2-timing.md` | balanced (default) | Single-commit timing correlation; PV debug |
| **B3** CV Sync | `b3-cv-sync.md` | fast (`qwen3.6-plus`) | Static `set_flag`/`wait_flag` check; hazard detection |
| **B4** .so Hook | `b4-so-hook.md` | heavy (`deepseek-v4-pro`) | Runtime `.so` instrumentation for A2/B2 |

## C — Coverage

| Skill | File | Model tier | Purpose |
| ----- | ---- | ---------- | ------- |
| **C1** Coverage | `c1-coverage.md` | fast (`qwen3.6-plus`) | Cluster + minimize ISA coverage testcases |
| **C2** Regression | `c2-regression.md` | balanced (default) | ✅ **L2** — daily benchmark regression: capture dated baseline → diff fresh run → gate pull on PASS→FAIL / perf regressions. Backed by `bench/` container + `scripts/bench_registry.py` |
| **C3** VMI Vector | `c3-vmi-vector.md` | balanced (default) | VMI vector kernel authoring (raw MLIR bridging) |

## D — Business Operators

| Skill | File | Model tier | Purpose |
| ----- | ---- | ---------- | ------- |
| **D1-D4** Business Ops | `d1-d4-business-ops.md` | reasoning (`glm-5.2`) | Generate SFA / LowBitFA / InferenceFA / MLA operators (combined skill) |

> D1-D4 is one combined skill file (the four operators share the GENERATE workflow,
> §5.4 of the spec). `--skill d1-d4-business-ops.md` is invoked with the operator
> type in the task prompt.

## Runtime

| Artifact | Path | Purpose |
| -------- | ---- | ------- |
| Dispatch wrapper | `scripts/dispatch.py` | JSONL-aware `pi --print` wrapper: model selection, usage extraction (final assistant `message_end`), dispatcher-enforced iteration cap, E2 dead-loop detection |
| **Benchmark container** | `bench/` + `scripts/bench_registry.py` | capture → baseline → regress loop over the pto-vmi corpus: `registry.json` (live), `baselines/<date>.json` (immutable daily snapshots, SHA-stamped), `regress` diffs with tolerance-gated perf deltas + nonzero exit on regression. Backs C2. See `bench/README.md` |
| Daily regression wrapper | `scripts/daily_regression.sh` | one-command everyday loop (rerun pto-isa A5 tests via `run_ptoisa.py` → capture today's baseline → regress vs yesterday). Runs on a host with enough RAM for the A5 camodel (~5.6 GB/test); `SKIP_RUN=1` for log-only regression. Exit code gates cron/PR |
| pto-isa A5 runner | `scripts/run_ptoisa.py` | wraps `pto-isa/tests/script/run_st.py -r sim -v a5 -t <test>`: runs tests, parses gtest `[ PASSED ]/[ FAILED ]`, writes per-test `status`+`gtest.json` into `pto-isa/logs/run_ptoisa_a5_logs/` for `bench_registry.py` to capture. `-t`/`-T`/`--all` |
| Pi provider config | `~/.pi/agent/models.json` (`provider: cannbot`) | CANNBot OpenAI-compatible gateway; 5 models |
| CANNBot credential | `~/.local/share/opencode/auth.json` | JWT (extracted dynamically into the `Authorization` header) |

## Existing `npu_skills` workflows (delegated to)

The router delegates build/run/debug/compare steps to the existing workflow skills
under `npu_skills/workflows/`:

- `workflows/author.md` — kernel authoring (PTO intrinsics / Ascend C)
- `workflows/runner.md` — build + run on simulator / board
- `workflows/debugger.md` — failure-type identification + reproduction
- `workflows/comparator.md` — baseline comparison
- `workflows/orchestrator.md` — existing orchestration pattern

## Status summary

- **Phase 1 (this directory):** ✅ router `SKILL.md`, `INDEX.md`, 16 placeholders,
  `scripts/dispatch.py` (tested: 2.8s fast call, usage extracted, tool-call path
  verified), `applyTo` integrated into `npu_skills/SKILL.md`.
- **Phase 2:** fill A/B/C/D workflow content, pre-condition pipeline, prompt
  assembly templates, parallel-dispatch validation.
- **Phase 3:** output-schema validation, E3 audit rules, execution-log format.
