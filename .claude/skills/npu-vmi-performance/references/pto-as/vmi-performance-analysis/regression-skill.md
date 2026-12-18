---
name: vmi-regression-suite
description: Use when running the VMI/CCE performance regression after any pto-vmi DSL repo change, or when generating the consolidated performance report with shape variation and bound classification. Trigger keywords: regression, vmi dsl change, new version, pto-vmi pull, ecs, b10, shape variation, bound classification, CCE vs DSL, performance report, vf_real, IPC, EPC, auto-trigger, background worker.
---

# VMI/CCE Regression Suite — Auto-Trigger on pto-vmi DSL Changes

Automated performance regression that runs whenever the **pto-vmi DSL repo changes**
(new version, pull, kernel add/modify, VMI lowering update). Produces a full CCE+DSL
report with shape variation and compute-vs-memory bound classification.

## When to trigger

Run this regression when **any** of these happen:
- VMI/DSL releases a new version (`pto-vmi` repo pull)
- A kernel is added, modified, or removed in `pto-vmi/dsl/`
- VMI lowering changes (PTOAS update affecting instruction selection)
- CANN version update on any host
- Regular periodic check (e.g., weekly)

The suite **detects regressions** by comparing the new run's bound distribution + vf_real
to the previous run. If any kernel's bound classification or vf_real changes, it flags
`⚠️ Bound distribution changed — investigate regressions`.

## Architecture: b10-hosted, ecs-swept

```
pi agent (local)
  └─ subagent (hosted on b10, always-on 119GB)
       └─ b10 orchestrator (b10_orchestrate_ecs.sh)
            ├─ SSH to ecs (144, x86_64, 243GB)
            │    └─ sweep_host.sh — full CCE + DSL sweep
            │       (150 CCE kernels + 150 DSL kernels, full-chip, no truncation)
            └─ b10 local sweep (optional, CCE-only, beta.2 cross-check)
       └─ collect results → generate report → rsync to local
       └─ auto-update skills (SKILL.md, INDEX.md, regression-skill.md)
```

**Why b10 hosts it**: b10 is always-on (persistent, 119GB RAM). The local machine can
sleep — b10 keeps the orchestration alive. b10 SSHes to ecs to launch + monitor the sweep.

## Host model

| Role | SSH alias | Arch | CANN | RAM | Runs | DSL? |
|---|---|---|---|---|---|---|
| Sweep host | `ecs` | x86_64 | alpha.1 | 243GB | CCE + DSL (full) | ✅ Full dumps, no truncation |
| Orchestration host | `b10` | aarch64 | beta.2 | 119GB | CCE (cross-check) | ❌ aarch64 truncates at 4096B |

## SSH setup (one-time)

b10 must be able to SSH to ecs (passwordless). Set up on b10:

```bash
# On b10: add ecs to ~/.ssh/config (replace with your values)
cat >> ~/.ssh/config <<'EOF'
Host ecs
    HostName <ecs-ip-or-hostname>
    User <username>
    IdentityFile ~/.ssh/<your-key>
    IdentitiesOnly yes
EOF

# Verify: ssh ecs 'hostname'  (from b10)
```

Local must also be able to SSH to b10 (for the subagent to monitor).

## Prerequisites (one-time per host)

### ecs (x86_64, sweep host)
- CANN alpha.1 (provides bisheng + A5 camodel)
- ptoas venv: python3.10 + ptoas wheel + ptodsl + numpy
- pto-vmi repo (cce/ + dsl/) + pto-isa headers
- `sweep_host.sh` + `gen_dsl_grid.py` + `theory_predict.py` + `gen_final_report.py`

### b10 (aarch64, orchestration host)
- CANN beta.2 (provides bisheng + A5 camodel for CCE cross-check)
- pto-vmi repo (cce/) + pto-isa headers
- `b10_orchestrate_ecs.sh` + `sweep_host.sh` + report scripts
- SSH access to ecs (configured above)

## How to trigger a regression (3 methods)

### Method 1: One-command from local (both hosts in parallel)

```bash
cd <skills-dir>/pto-as/shape-sweep
./run_regression.sh          # single-shape (~1hr)
./run_regression.sh --grid   # 8-shape variation (~2-3hr)
```

### Method 2: b10-hosted background worker (ecs CCE+DSL, b10 monitors)

This is the **preferred method for VMI/DSL version bumps** — b10 stays alive even
if the local machine sleeps.

```bash
# Launch from local (b10 runs the orchestrator detached):
ssh b10 'cd ~/b10_sweep && nohup bash b10_orchestrate_ecs.sh [--grid] \
  > /tmp/b10_ecs_regression.log 2>&1 & echo $!'
```

`b10_orchestrate_ecs.sh` does:
1. Syncs scripts from b10 → ecs (rsync)
2. Launches `sweep_host.sh` on ecs (full CCE + DSL, x86_64, no truncation)
3. b10 polls ecs for completion (~2-3hr)
4. ecs generates the report via `gen_final_report.py`
5. b10 rsyncs report + JSONL from ecs → b10
6. Subagent rsyncs report from b10 → local + runs `update_skills.py`

### Method 3: Manual subagent launch (pi --print or TUI)

```
Launch a worker subagent with task:
"Run the b10-hosted ecs regression: ssh b10 'cd ~/b10_sweep && nohup bash b10_orchestrate_ecs.sh > /tmp/b10_ecs_regression.log 2>&1 &'
Poll b10 for ALL_DONE. When done, rsync the report to local and run update_skills.py."
```

## What happens after each regression run

`update_skills.py` automatically updates:
1. **`vmi-performance-final-report.md`** — canonical "live" report (copied from latest run)
2. **`SKILL.md`** — regression pointer at top (date + cases + kernels + memory-bound %)
3. **`INDEX.md`** — VMI row with latest stats + date
4. **`regression-skill.md`** — latest-report pointer

Plus the regression-diff: compares MEM-L count to the previous run, flags `⚠️` if changed.

## Shape rules (--grid mode)

| Rule | Shape | Regime | Tests |
|---|---|---|---|
| 1 | 0 < cols < VL | R1 | Mask/tail path |
| 2 | cols = VL | R2 | Single-vector baseline |
| 3 | cols > VL (×2) | R3 | VLOOP regime, bound visibility |
| 4 | rows = 8, 16 | — | Escapes overhead |

VL = 64 (fp32) / 128 (fp16/bf16) / 256 (int8).
DSL handles cols>VL natively (VMI tiles internally). CCE needs col-loop authoring.

## Configuration (env vars)

All scripts use env vars with `$HOME`-based defaults:

| Var | Default | Purpose |
|---|---|---|
| `ECS_HOST` | `ecs` | SSH alias for ecs host |
| `B10_HOST` | `b10` | SSH alias for b10 host |
| `ASCEND_HOME` | `$HOME/Ascend/cann-9.0.0-alpha.1` (ecs) | CANN install root |
| `PTOAS_VENV` | `$HOME/miniconda3/envs/ptoas` | ptoas python venv (ecs only) |
| `PTO_INC` | `$HOME/pto-isa/include` | pto-isa headers |
| `CCE_ROOT` | `$HOME/pto-vmi/cce` | CCE kernel sources |
| `DSL_ROOT` | `$HOME/pto-vmi/dsl` | DSL kernel sources |
| `HOST_TAG` | `host` | Tag for output filenames (ecs/b10) |

## Key scripts

| Script | Runs on | Purpose |
|---|---|---|
| `run_regression.sh` | local | One-command 2-host orchestrator (ecs+b10 parallel) |
| `b10_orchestrate_ecs.sh` | b10 | b10→ecs orchestrator (full CCE+DSL on ecs, b10 monitors) |
| `sweep_host.sh` | ecs/b10 | Unified CCE + optional DSL sweep (`--no-dsl` for aarch64) |
| `gen_final_report.py` | local/ecs | Consolidates JSONL → markdown report |
| `update_skills.py` | local | Auto-updates SKILL.md, INDEX.md, regression-skill.md, canonical report |
| `gen_dsl_grid.py` | ecs | Generates 8-shape grid DSL cases |
| `theory_predict.py` | local | Omar's analytical model + VL/grid/regime (single source of truth) |

## Output

```
results/
  regression-report-<timestamp>.md   # latest (2026-08-03)
  regression-report-<prev>.md          # previous (for diff)
vmi-performance-final-report.md       # canonical 'live' report (auto-copied)
```

Report sections: §1 Executive summary, §2 Shape problem, §3 CCE vs DSL comparison,
§4 Shape variation, §5 Low IPC root cause, §6 Kernels by bound, §7 Theory, §8 Full data.

## Known limitations

- **b10 DSL**: cannot run (aarch64 msprof truncates `instr_log.dump` at 4096B). DSL column comes from ecs only.
- **CCE cols>VL**: needs col-loop variant authored per kernel. Only B4ToB2Cast family has it.
- **ecs CCE source**: must be synced to ecs before the CCE sweep (b10 has it; rsync `pto-vmi/cce` from b10 → ecs).
- **bf16 on b10**: `__bf16` not supported by aarch64 bisheng. `sweep_host.sh` auto-fixes (sed → `uint16_t`, git checkout after).
- **pto_level compat**: DSL case files have a redundant `pto_level` override that breaks v0.1.3 ptodsl. `sweep_host.sh` auto-fixes via temp-copy.

## Regression detection

After each run, the system compares to the previous:
- **Bound distribution** (MEM-L count) — flags `⚠️` if changed
- **Per-kernel vf_real** — visible in the report's §3 CCE vs DSL table
- **New/removed kernels** — detected by kernel count change

This catches: new kernels, VMI lowering changes, CANN version changes, instruction selection regressions.
