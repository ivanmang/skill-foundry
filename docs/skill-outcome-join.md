# Skill ↔ task outcome join (design)

_Companion to `SKILL_HEALTH.md`. Draft — read-only aggregation, no schema for the
LRN/promote loop changes._

## Problem

The observability layer today answers **"which skills fired"** and **"what was
missed"**, but not **"did the task the skill guided succeed"**. That is the same
gap every agent platform has: a `skill.load` (or `skill_activated`) event records
that a skill was *loaded*, not that its work succeeded.

Closing it turns a "used" signal into three actionable ones:

| Outcome | Skill loaded? | Signal |
|---|---|---|
| task PASS | yes | working — no action |
| task FAIL | yes | **`wrong_skill`** or **`not_followed`** candidate |
| task FAIL | no | **`missing_skill`** candidate |

## Data sources today

1. **Skill telemetry** — `.cache/metrics.jsonl`
   `skill.load` / `skill.search` / `intervention` with
   `ts`, `skill`, `trigger`, `reason`, `via`, `found`/`hits`.
2. **Task outcomes** — per-repo result files (examples):
   - tilelangGym: `benches/<id>/RESULT.tsv` · `RESULT.md` (arm, PASS/FAIL, `el_cyc`)
   - pto-isa / pto-vmi: normalized `passed/failed/skipped + per-case status`
     (the `extract-logs` skill output)

## Gap

The two sources do not share a join key. `metrics.jsonl` carries only a
timestamp; result files carry no skill linkage. A time-only join is ambiguous in
multi-task or long-running sessions.

## Proposed join

Add **optional, backwards-compatible** scoping fields to skill events:

| field | meaning | example |
|---|---|---|
| `session` | agent session id | `PI_SESSION_ID` (pi) |
| `task` | task / bench id | `tilelangGym/sv8` |
| `cwd` | repo/case dir the agent was working in | `/home/…/tilelangGym` |

Join:

```
key = (session, task)          # preferred
key = (cwd, time-window)       # fallback when task id is absent
outcome = read_result(key).status + kpi (el_cyc / pass count)
```

## Render (new section in the coverage report)

```
## Skill ↔ task outcome

| task | skill | signal | outcome | kpi |
|------|-------|--------|---------|-----|
| tilelangGym/sv8 | tilelanggym-st-explore | used | PASS  | el_cyc 8.45 … |
| tilelangGym/sv8 | —                | missing_skill | FAIL  | — |
```

## Minimal v1 (no schema change)

Reuse what already exists: `skill_foundry/cli/session_report.py` buckets skill
events into prompt windows by timestamp. Extend it to also read the task result
file under `cwd` and annotate each window with **outcome + kpi**, surfacing
FAIL→`wrong_skill`/`not_followed` and FAIL-no-skill→`missing_skill`.

## Acceptance

- A FAIL task whose loaded skill was wrong / not followed is surfaced as a
  *signal*, not just counted as "used".
- The LRN capture / promote loop is untouched (this is read-only aggregation).
- Backwards compatible: existing `metrics.jsonl` without `session`/`task`/`cwd`
  still renders as before (just no outcome column).