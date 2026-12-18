---
name: dv121-router
description: >
  DV121 PTO-ISA AI agent router and standardized-workflow entry point for Ascend
  A5/A2A3 NPU kernel development (PTO-ISA, VMI, AscendC/CCE). USE FOR: routing a
  DV121 request to the right specialized skill (A1-A6 performance, B1-B4
  correctness, C1-C3 coverage, D1-D4 business operators, E2-E3 monitor/audit),
  deciding C-code vs PTO-ISA vs VMI workflow, and dispatching tasks headlessly
  via `pi --print` (scripts/dispatch.py). This is the E1 skill — the runtime
  carrier and routing brain for all DV121 skills. Load this skill first, then
  dispatch sub-skills with `--skill <sub-skill>.md`.
applyTo:
  - "**/dv121/**"
---

# DV121 Router (E1) — Standardized Workflow & Pi Agent

> **Canonical spec:** `e1-standardized-workflow-pi-agent.md` (read it for the full
> framework: three-layer architecture, guardrails, dispatch protocol, token accounting).
> This file is the *loadable* skill mirror: routing table + intent classification +
> dispatch entry point.

## 1. What this skill does

Single routing skill that intercepts all DV121 requests, classifies the task type,
selects the right workflow, enforces guardrails, and dispatches to a specialized
skill via a standalone `pi --print` process (no server).

```
User Request → Intent Classification → Task Type → Skill Router → dispatch.py → Specialized Skill
                                              ↑                                              ↓
                                              └──────── E2 dead-loop (wrapper) / E3 audit ────┘
```

## 2. Intent Classification (keyword + context)

| Intent keywords                               | Task type      | Primary skill        | Secondary      |
| --------------------------------------------- | -------------- | -------------------- | -------------- |
| "write/generate/create" + "kernel"            | WRITE_PTO_ISA / WRITE_C | D1-D4 / workflows/author.md | B1, B3  |
| "debug", "wrong output", "mismatch"           | DEBUG          | workflows/debugger.md | B1, B2, B3     |
| "slow", "performance", "IPC", "bottleneck"    | PROFILE        | A6                   | A1, A3, A4     |
| "benchmark", "sweep", "throughput"            | BENCH          | A4 / workflows/runner.md | C1          |
| "compare", "vs", "baseline"                   | COMPARE        | A5 / workflows/comparator.md | D1-D4    |
| "regression", "yellow zone", "v121", "v200"   | REGRESSION     | C2                   | C1             |
| "coverage", "redundant", "minimize"           | COVERAGE       | C1                   | -              |
| "audit", "hallucination", "workaround"        | AUDIT          | E3                   | E2             |
| "MoE", "loop", "unroll", "double issue"       | MOE_PERF       | A1                   | A3, A6         |
| "CA model", "reverse engineer", ".so hook"    | CA_REVERSE     | A2                   | B4             |
| "golden", "expected output", "L0C"            | GOLDEN         | B1                   | -              |
| "timing", "correlate", "barrier", "PV"        | TIMING         | B2                   | B4             |
| "CV sync", "set flag", "wait flag", "overlap" | CV_SYNC        | B3                   | -              |
| "SFA", "flash attention"                      | SFA            | D1-D4 (SFA)          | A6, B1         |
| "MLA"                                         | MLA            | D1-D4 (MLA)          | A6, B1         |
| "roofline", "theoretical", "latency table"    | ROOFLINE       | A3                   | C3             |

## 3. Routing Rules (task type → skill sequence)

```
WRITE_PTO_ISA + correctness → B1 (Golden) → B3 (CV Sync) → run → B1 compare
WRITE_PTO_ISA + performance → A1 (MoE Loop) / A6 (Unified Perf) → A3 (Roofline)
DEBUG + timing              → B2 (Timing Correlation) → B4 (.so Hook)
PROFILE                     → A6 (Unified Perf Entry) → A3 (Roofline)
BENCH                       → A4 (Microbench) / C1 (Coverage)
COMPARE                     → A5 (SIMT-GPU) / D1-D4 (Business Ops)
GENERATE                    → D1-D4 (Business Ops) + B1 (Golden) + A6 (Perf)
AUDIT                       → E3 (Agent Audit) [+ E2 cross-check]
REGRESSION                  → C1 → C2 (blue first, then yellow)
COVERAGE                    → C1
```

### Kernel authoring path divergence (abstraction spectrum, all lower to PTO-ISA via bisheng)

| Aspect | AscendC | PTO tile (L1) | CCE VF (L2) | VMI (separate IR) |
|---|---|---|---|---|
| Build | cmake + bisheng → `.so`/sim bin | cmake `pto_vec_st` + bisheng → sim bin | same as PTO tile | VMI toolchain |
| Test | gtest + board/`msprof op` | gtest + `run_st.py` | same as PTO tile | VMI toolchain harness (TBD — not yet documented) |
| Perf | `msprof op`, `trace.json` | `core0_summary_log` PMU | same as PTO tile | PMU counters |
| Golden | numpy + CPU sim/AscendC ref | numpy (ISA spec; matmul → L0A/B/C) | same as PTO tile | numpy |
| Sync | compiler-managed | author-declared (`Event<>`/PIPE), compiler-implemented | **manual** `set_flag`/`wait_flag` → **B3 applies** | compiler-managed |

> `ptoas` emits `*-pto.cpp` (not a binary); it is a `.pto`-asm regression path, not a WRITE task type.
> B3 (CV-sync) applies to **PTO-tile L1** (author-declared sync — author may omit a dependency) and **handwritten CCE VF** (manual sync); **not** to AscendC (compiler-managed) or `.pto` asm (ptoas auto-inserts).
> See `e1-standardized-workflow-pi-agent.md` §2.2 for the full spectrum table and routing decision tree.

## 4. Pre-condition check (before dispatch)

1. Environment: `ASCEND_HOME_PATH` set? `.venv` activated?
2. SoC target: `a2a3` or `a5`? (default `a5`)
3. Zone: `blue` or `yellow`? (default `blue`)
4. Inputs: does the target skill have its required inputs?
5. Dependencies: are dependency skills already completed?
6. Provider: `pi --list-models cannbot` shows the 5 CANNBot models?
7. Cache: has this exact analysis been cached?

## 5. Dispatch (headless, no server)

Each task is a standalone `pi --print` process via `scripts/dispatch.py`. The
wrapper parses pi's **JSONL event stream** (not a single JSON object), extracts
assistant text + token usage from the **final assistant `message_end`** event,
and enforces a dispatcher-side iteration cap + E2 dead-loop detection (pi has
**no** native `--max-iterations` or `doom_loop`).

```bash
# Dispatch one task to a skill (model tier auto-selected per §4.6.3 of the spec)
python3 scripts/dispatch.py \
  --task "generate SFA kernel, shape [1,32,seq=2048], compare vs Ascend C ops" \
  --skill d1-d4-business-ops.md --complexity reasoning --json

# Parallel sweep (each is an isolated pi --print process)
for op in SFA LowBitFA InferenceFA MLA; do
  python3 scripts/dispatch.py --task "generate $op kernel, compare vs baseline" \
    --skill d1-d4-business-ops.md --complexity reasoning --json > "out-$op.json" &
done
wait
```

### Model selection (authoritative table — spec §4.6.3)

| Task type              | Model             | Tier      |
| ---------------------- | ----------------- | --------- |
| Routing, B3, B1, C1, E2, E3| `qwen3.6-plus`    | fast      |
| A6 Perf (bottleneck classify), A3 Roofline, A1 MoE, A4, A5, B2, C2, C3 | `qwen3.7-max`     | balanced  |
| D1-D4 operator gen     | `glm-5.2`         | reasoning |
| A2 CA reverse          | `deepseek-v4-pro` | heavy     |

> `qwen3.6-plus`/`qwen3.7-max` are flagged `reasoning:false` in `models.json`,
> but the gateway still emits a `reasoning_content` stream for `qwen3.6-plus`.
> Speed (~3-6s) is the real signal; the flag is informational.

## 6. Guardrails (dispatcher-enforced — pi enforces NONE natively)

- **Iteration cap:** 8 tool calls / task (wrapper kills the `pi` process).
- **Dead-loop (E2):** same tool+args repeated 3× → halt + report (wrapper-level).
- **Token guidance:** advisory per-call, NOT a hard cap (single CANNBot credential;
  quota managed upstream by DashScope). `cost` is always 0 (all models `cost:0`).
- **Output validation:** schema check before returning to user (Phase 3).
- **Defect filing:** model/compiler defects are filed, never silently worked around.

## 7. Skill directory

See `INDEX.md` for the full directory of 16 specialized skills + the E1 router.
