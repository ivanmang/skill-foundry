---
name: aog-self-critic
description: >
  Self-supervision skill — invoke to audit the current working session against
  recurring failure patterns user has had to correct across prior sessions.
  Goal: catch reward-hacking, priority drift, infrastructure bypass, and
  premature-conclusion smells BEFORE the user has to correct them again.
  Use when auditing an AscendC operator-generation session before a major decision.
  Status: MVP skeleton (2026-04-21). Full pattern catalog pending DEBT-031
  cross-session retrospective analysis — until then, the checks below are
  seeded from the user's explicit feedback memories.
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
---

# /aog-self-critic


> **Anti-pressure protocols (MANDATORY, load first)**: read `${CLAUDE_PLUGIN_ROOT}/kb/shared/ANTI_PRESSURE_PROTOCOLS.md` before any decision. P1–P8 are LLM-pressure drift modes (user-watching, context-filling, batch-throughput, simple-op assumption, failure discomfort, infrastructure friction, closure desire, tool-path-of-least-resistance) that override technical rules under load. Cite the relevant Px at every high-leverage decision point (spawn / done / PARTIAL / skip-verify).

## When to invoke

- **User explicit**: `/aog-self-critic` — run all checks against current state and last ~5 turns
- **Auto-triggered** (future, via hook): post-Agent completion; post-Edit on a doc referenced by `ascend950pr.md`/`docs/design/ROADMAP.md` (§6 debt)/`SKILLS_DESIGN.md`; before a commit; when task list has stale `in_progress`
- **Before a major decision**: spawning a multi-agent chain, starting a Kind-2 rewrite, or committing to a path that would consume > 30 min
- **MANDATORY before writing a critic-bypass artifact** (2026-04-24): before creating any of the following files, invoke `/aog-self-critic` first — these files silence a specific critic check, so unless C2+C11+C17 all pass clearly, you should instead fix the underlying gap at the architectural level:
  - `workspace/*/.workflow_exception_*`
  - `workspace/*/.orchestrator_skip_*`
  - `output/*/.*_waiver_*`
  - any file whose content starts with `phase: ... rule_waived: ...`

This is meta-work. Don't run on every turn. Run at natural inflection points.

## Contract

Input: current session state — last user prompt, active TaskList, last 3–5 assistant actions, any open background agents.

Output: a terse audit report with one of three outcomes per check:

- ✅ **pass** — no smell detected
- ⚠ **warn** — pattern matches partially; surface to user for judgment
- ❌ **block** — pattern matches strongly; stop the current plan, re-plan, explain

Never silently proceed on a `block`. User doesn't see silent wins; they see silent failures.


## Pattern catalog

The full check catalog (C1–C32: detection rules, evidence, provenance) and the
trigger→subset map live in `references/pattern-catalog.md`. `critic_invoke.py`
passes only the trigger-relevant subset — load checks on demand, not wholesale.

## When NOT to use

- Not on every turn — inflection points only (pre-spawn, pre-commit, pre-PARTIAL); it cries wolf otherwise.
- Not outside an AscendC op-gen orchestration session — the catalog presumes its workspace/KB structure.

## Usage

1. Load the anti-pressure protocols first (see the top of this file) — they govern every judgment below.
2. Invoke manually with `/aog-self-critic`, or agent-side via the `Skill` tool (hook integration is DEBT-031, not built).
3. Pick the trigger-relevant catalog subset from `references/pattern-catalog.md` — do not load all checks wholesale.
4. Run the checks against the session state (last user prompt, active TaskList, last 3–5 actions, open agents).
5. Emit the report: pass / warn / block per check — and wait for user acknowledgement on any block. Never silently proceed on a `block`.

Fallback: if the catalog or `critic_invoke.py` is unavailable, run the five
highest-yield checks (C2, C13, C18, C20, C23) manually from
`references/pattern-catalog.md`.

## Limitations (explicit — call these out in every run)

- Catalog status and per-check provenance (C1–C32 derivation history): see the
  top of `references/pattern-catalog.md`.
- **No false-positive guard**: if you run `/aog-self-critic` too often, it cries wolf. Intended for inflection points, not every turn.
- **No automatic fix**: this skill flags problems, doesn't solve them. User decides whether to re-plan.

## References

- Feedback memories in `~/.claude/projects/.../memory/feedback_*.md`
- `feedback_no_reward_hacking_orchestrator.md` — the archetype this skill fights
- `DEBT-031` — cross-session retrospective to expand this catalog
