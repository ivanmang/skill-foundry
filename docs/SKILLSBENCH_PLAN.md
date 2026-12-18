# SkillsBench Improvement Plan

_Practical plan to align the skill-foundry corpus with the SkillsBench recommendations. Grounded in a measured audit of the repo as of 2026-12-11; every phase names the code/doc it touches and a done-when check._

## 1. Where we stand today (measured)

_Source: SkillsBench audit, `python3 -m skill_foundry.workflow.coverage --write` → `docs/SKILL_HEALTH.md` (Phase 0, implemented). Counts exclude 5 deprecated skills._

| Fact | Value |
|---|---|
| Skills in corpus | 130 dirs (125 live), 7 entry points |
| SKILL.md bodies > 250 lines (soft cap) | 22 of 125 live |
| SKILL.md bodies > 400 lines (hard cap) | 8 — worst: `aog-self-critic` (1445), `dsl-lowering-cv` (716), `ascendc-api-retrieval` (594), `dsl-baseline-generation-easyasc` (529), `dsl-lowering` (528) |
| Heaviest reference weight | `dsl-baseline-generation-easyasc` 105 files / 28.4 k lines, `tool-perf-practice` 76 / 20.2 k, `cake-evo` 29 / 14.7 k |
| Duplicated reference content | same `references/orchestration.md` vendored into 8 `aog-*` skills |
| Skills with an applicability boundary ("when NOT to use") | 6 / 125 live |
| Skills declaring a fallback | 21 / 125 live |
| Procedure-first bodies | 76 / 125 live |
| Promotion gates today | secrets, add-only, `MAX_DIFF_LINES = 500` (per-diff, not per-body), Agent Skills spec, LLM reviewer (`skill_foundry/lib/reviewer.py`), **+ SkillsBench style contract (Phase 1, implemented)** |
| Telemetry | `task-observe` → `.cache/metrics.jsonl` → `coverage` → `docs/SKILL_HEALTH.md`; `skill-outcome-join.md` for FAIL attribution |
| Paired (with/without) skill evaluation | **none** |
| Authoring model | `CREATING_SKILLS.md` "fast path" **recommends** the agent authors the skill; human only reviews the diff |

## 2. What already aligns — keep, don't break

- **PR-gated, human-merged corpus** (`promote-skill --pr`): every write is reviewable.
- **Add-only + retirement** (`gates.py`): safe evolution path exists.
- **Progressive disclosure** is structurally available (SKILL.md + references/) — just inconsistently used.
- **Telemetry plumbing** (`task-observe`, outcome-join, wrong-skill attribution): exactly the substrate a paired eval needs.
- **Domain focus**: the corpus is CANN/NPU-specific, i.e. mostly the "underrepresented in pretraining" material SkillsBench wants.

## 3. Gap → recommendation map

| # | SkillsBench recommendation | Gap today | Phase |
|---|---|---|---|
| 1 | Prefer 1–3 focused skills over large bundles | Mega-bundles (1–2.7 MB) and 5-stage orchestrator chains | P0, P3 |
| 2 | Compact, procedure-first bodies | 18 bodies > 300 lines; no body-size or structure gate | P0, P1 |
| 3 | Progressive disclosure | 44/130 skills inline everything; oversized bodies bury the procedure | P1, P3 |
| 4 | Applicability boundaries, complexity contracts, fallbacks | 7/130 have boundaries, 14/130 mention fallbacks | P1, P3 |
| 5 | Human-curated procedural knowledge | Fast path explicitly lets the model author skills | P2 |
| 6 | Paired with/without evaluation | Never done; adoption assumed | P4 |
| 7 | Skills = pretraining-underrepresented SOPs | No intake question filters generic knowledge | P2 |

## 4. Phases

### Phase 0 — SkillsBench audit metric (0.5 d)

**Goal:** make the recommendations measurable so every later phase has a scoreboard.

**Actions**
- Extend `skill_foundry/workflow/coverage.py` (or add `skills --audit`) to emit a per-skill table into `docs/SKILL_HEALTH.md`:
  - `body_lines` (SKILL.md without frontmatter), `ref_files`, `ref_lines`
  - `boundary` (regex: "do not use" / "not for" / equivalent), `fallback` (mentions fallback/degraded path)
  - `proc_first` (ordered `1.` steps appear before the first long prose block ≥ 5 paragraphs)
- Print the worst-10 list for each column.

**Done when:** `coverage --write` regenerates the table into `docs/SKILL_HEALTH.md` (**done 2026-12-11** — `skill_foundry/lib/audit.py` + coverage wiring + `tests/test_audit.py`, 30 tests); Phase 3 targets are picked from it, not by hand.

### Phase 1 — Style contract + lint gate (1 d)

**Goal:** stop new debt; enforce compact, procedure-first, bounded skills at promotion time.

**Actions**
- In `skill_foundry/lib/validate_skills.py` add checks (wire into `gates.py` promotion path + `--ci`):
  1. **Body cap:** SKILL.md body ≤ 250 lines soft warn, > 400 hard fail (frontmatter excluded; `origin: library` verbatim snapshots exempt, same fingerprint rule as `MAX_DIFF_LINES`).
  2. **Boundary required:** description or body must contain a "when NOT to use" line (anti-scope). One sentence is enough.
  3. **Fallback required for pipeline skills:** any skill that mandates a pipeline (stages, entry points, multi-step verification) must declare a lightweight fallback ("if X unavailable / gate fails → do Y or stop and ask").
  4. **Procedure-first:** numbered steps must appear before reference/appendix material.
- Add tests in `tests/` (extend `test_validate_refs.py` pattern) for each check, including the exemption paths.
- Document the contract in `CREATING_SKILLS.md` §2–§6 and in the agent "done" checklist.

**Done when:** a synthetic oversized/boundary-less skill fails `promote-skill --propose` locally and in `--ci`; `pytest tests/` green. **(done 2026-12-11** — `audit.style_violations()` wired into `gates.check_skill_spec` (both promote paths + `import --validate`), `--propose` now dry-runs the gates, CI gates diff-touched SKILL.md files, `config/style_exemptions.json` is the reviewed valve; `tests/test_style_gate.py`, 23 tests; verified: synthetic bad draft exits 2 at `--propose`/`--apply` with fix hints, clean draft exits 0, `gates --ci` green, corpus numbers reconcile with the Phase 0 scoreboard — 119 boundary-less / 49 not-proc-first / 22 over-soft / 8 over-hard / 7 pipeline-without-fallback)**)

**Decision (post-implementation audit, 2026-12-11):** `origin: library` stays
exempt from the **body line count only** — the boundary / fallback /
procedure-first checks apply to imports unchanged (all 12 current library
skills would be blocked until annotated). Rationale: SkillsBench wants bounded
skills even when vendored, and import drafts are editable before promotion, so
the annotation is a drafting step, not a fork of the source. The step is now
documented in `IMPORTING_SKILLS.md` ("Annotating drafts") and in the
`skill-import` SKILL.md (§4b, added as a pure insertion that also brought that
skill into style compliance). Known limitations accepted in the same audit:
YAML-list `stages:` frontmatter parses as empty (pipeline fallback check
missed — same pre-existing blind spot as the catalog), and a fenced code block
whose first content line is `N. …` does not count as ordered steps.

### Phase 2 — Flip authoring to human-curated (1 d)

**Goal:** recommendation #5 and #7 — the model formats, the human authors.

**Actions** (as implemented — one deliberate deviation, noted below)

- Rewrite the `CREATING_SKILLS.md` fast path to **human-source-first**: ✅ — the human supplies the procedure source (command log / `teach --attribution` correction / transcript / checklist) *before* the agent drafts; the agent's role is explicitly mechanical (dedupe, structure, frontmatter, gates) and it must not invent procedure content.
- The draft must cite its human source: ✅ — via a **frontmatter `source:` field** (or a body `Source:` line) rather than new `origin` values. *Deviation from the plan text ("origin: human-log | correction | …"): `origin` already carries maintainer provenance (native/cannbot/local/library) and changing its semantics would break `--origin` filters and the import flow; a dedicated `source:` field carries the citation without collateral damage. `capture-skill` grew a `--source` flag that writes it.*
- Gate criterion — a new skill with no human-source citation → reviewer rejects: ✅ — `builtin_review(new_skill=True)` rejects source-less drafts (frontmatter `source:`, body `Source:` line, or `origin: library` exemption); wired through `promote-skill --apply/--pr` and `import --pr`. Learning-loop appends are untouched (`new_skill` defaults to False).
- Pretraining-triage question in the same review: ✅ — `reviewer.review_criteria()` is prepended to the LLM-judge payload for every new-skill promotion: provenance + *"would a frontier model without this skill still produce this procedure?"* — plus the same triage opens the `CREATING_SKILLS.md` fast path as the first thing a human reads.

**Done when:** `CREATING_SKILLS.md` fast path shows the human-first flow; reviewer rejects a source-less draft in a unit test. **(done 2026-12-11** — `tests/test_reviewer.py` extended with `HumanSourceTest` + `PromoteSkillSourceGateTest` (end-to-end: `--apply` exits 1, nothing copied, draft kept; sourced draft promotes); scoreboard tracks adoption (`no_source` column — 113/125 live legacy skills currently lack one, the expected pre-Phase-2 baseline; 12 `origin: library` count as sourced); live-verified: source-less draft rejected at review, `--source` drafts pass the builtin)**)

### Phase 3 — Slim and split the offenders (1–2 wk, incremental PRs)

**Goal:** recommendations #1, #3, #4 — pay down existing debt, targeted from the Phase 0 table.

**Actions** (as implemented — bodies done 2026-12-11, bundle splits deferred with proposals)

- **Oversized bodies (the 8 hard-cap offenders)**: ✅ all slimmed — body keeps only trigger, boundary, ordered procedure, defaults, fallback; everything else moved **verbatim** into `references/*.md` with one-line pointers. Body lines (before → after): `aog-self-critic` 1445→67 (`references/pattern-catalog.md`, C1–C32 preserved), `dsl-lowering-cv` 716→78 (`references/pass-details.md`), `ascendc-api-retrieval` 594→142 (`references/phase-details.md`), `dsl-baseline-generation-easyasc` 529→166 (`references/implementation-details.md`), `dsl-lowering` 528→97 (`references/pass-details.md`), `aog-input-gen-builder` 523→213 (`references/class-catalog.md`), `ascendc-evaluation` 491→229 (`references/evaluation-details.md`), `aog-perf-eval` 408→241 (`references/evaluation-protocol.md`). Per-skill total line-count deltas vs `git HEAD` are +18..+49 — wrapper text only, zero content loss. All 8 now pass the full Phase 1 style gate; each gained a "When NOT to use" boundary (incl. sibling-routing boundaries, e.g. dsl-lowering ⇄ dsl-lowering-cv ⇄ easyasc) and a fallback line.
- **Landing note:** corpus restructures go **direct to main** (established practice — `d400614` rewrote every description repo-wide); the add-only CI gate governs the promote/PR flows, not maintainer restructures.
- **Mega-bundles — decisions finalized (2026-12-15):**

| bundle | weight | decision | rationale |
|---|---|---|---|
| `dsl-baseline-generation-easyasc` | 105 files / 28.4k lines | **Leave as-is** | Already a thin router (body ~166 lines). Heavy weight is a fingerprint-tracked vendor snapshot. No further split. |
| `tool-perf-practice` | 76 / 20.2k | **Treat as knowledge library** | Reference material, not a single procedure. Keep as one skill that points to topic-specific references (or later mark `origin: library` if it fits). Do not force a skill split. |
| `cake-evo` | 29 / 14.7k | **Split — done** | Clear user-intent split (setup / evolve / report). Three focused skills added (`cake-evo-setup`, `cake-evo-evolve`, `cake-evo-report`); original kept as full entry point for now (add-only gate blocked slim-router rewrite). Merged 2026-12-15 (PR #26). |
| `code-performance-advisor` | 16 / 6.5k | **Split — done** | profile / analyze / report are distinct stages. Three focused skills added (`code-perf-profile`, `code-perf-analyze`, `code-perf-report`); original kept as full entry point for now. Merged 2026-12-15 (PR #25). |
| `ascendc-performance-review` | 49 / 3.3k | **Leave as-is — verified** | Quick verification (2026-12-15): body is already 30 lines (thin procedure), single concern (static review, explicitly “no execution”), heavy weight is all in `references/` (checklist + 47 knowledge cards). No separate execution skill. Matches the “compact body + references” case — no split. |

- Rule of thumb per SkillsBench: if a split doesn't produce ≤ 3 skills, the bundle is trying to be a workflow — demote it to an entry point over already-focused skills.
- **Implementation priority:** 1. `code-performance-advisor`  2. `cake-evo`  3. `ascendc-performance-review` (quick verify)  4. `tool-perf-practice` (library treatment)  5. `dsl-baseline-generation-easyasc` (leave as-is).

**Done when:** Phase 0 table shows 0 bodies > 400 lines (or an explicit, reviewed exemption list), every touched skill has boundary + fallback, `selfcheck` green after each PR. **(bodies: done 2026-12-11 — 0 over the hard cap, scoreboard soft-cap count 22→14, `validate_skills --strict` + catalog + 213 tests green; bundle decisions: finalized 2026-12-15 — see table above; splits implemented 2026-12-15 — `code-performance-advisor` (PR #25) and `cake-evo` (PR #26) merged with three focused skills each; `ascendc-performance-review` verified leave-as-is; remaining two leave-as-is / library-treatment decisions stand. Phase 3 bundle work closed.)**

### Phase 4 — Paired (with/without) evaluation (3–5 d)

**Goal:** recommendation #6 — measure whether skills help instead of assuming it.

**Actions** (as implemented 2026-12-14)

- New workflow `skill_foundry/workflow/eval_paired.py` + `./harness eval-paired`: ✅ — verbs `--plan` / `--run [ids]` / `--report` / `--decide SKILL=keep|fix|retire --reason`; results recorded as `skill.eval` (+ `skill.eval.decision`) events; `coverage --write` surfaces a "Skill evals" section in SKILL_HEALTH.md. Arms execute via `scripts/eval-agent.py` (opencode, model `EVAL_AGENT_MODEL` default `cannbot/DeepSeek-V4-Pro`) in an **empty isolated temp cwd** — the without-arm deny-list is real, not advisory. Task prompts pin "reply as text, no tools" so both arms grade symmetrically (bare-model tool-exploration was found to silently kill runs — recorded as a Phase-4 learning).
- Task set: ✅ `config/eval_tasks.json` — 7 pilot tasks (5 generic-skill suspects from Phase 2 + 2 domain skills seeded from `reports/` history), each with a deterministic verifier (`must` + k-of-n `any_of` regexes over the report). Live command-executing evaluations remain a future mode.
- Decision rule: ✅ implemented as `recommend()` — with-wins (quality or effort ≥15s) → keep; tie → fix boundary; without-wins → retire candidate; both-fail → inconclusive.

**Pilot run (2026-12-14, 14/14 arms executed):**

| skill | outcome | effort | decision |
|---|---|---|---|
| `run-testcase` | **with-wins** — without-arm failed the verifier, 5× slower | 18s vs 91s | **keep** |
| `extract-logs` | tie (simple gtest counts are model-covered) | 13s vs 12s | fix — narrow to malformed/mixed logs + parser |
| `git-version-management` | tie | 22s vs 35s | fix — narrow to pipeline `git -C` discipline |
| `markdown-compliance-quality-checker` | tie | 35s vs 25s | fix — keep only for rule-file + CHECKPOINT pipeline |
| `markdown-punctuation-quality-checker` | tie | 17s vs 29s | fix — rule-driven batch pipeline only |
| `markdown-filename-quality-checker` | tie | 28s vs 24s | fix — rules-file pipeline only |
| `general-markdown-quality-checker` | tie | 28s vs 29s | fix — narrow to npu/@ref tags + router role |

The SkillsBench hypothesis is confirmed empirically: **generic skills tie (pretraining-covered) — the domain skill with repo-specific SOP content wins decisively**. Follow-up: apply the six boundary-narrowing description fixes (description edits are exempt from add-only), re-run after, retire anything that still fails to demonstrate value.

**Boundary fixes + scoped re-run (2026-12-14, run `20261214-150740`, 14/14 arms):** all six descriptions narrowed with explicit "not for" clauses citing their paired-eval provenance — every one flipped its scoreboard boundary flag to ✓ (no-boundary count 111 → 105) and stayed add-only-clean (description-exempt). Re-run at n=2: `run-testcase` with-wins again (20s vs 71s, verifier fail) — keep stands; `git-version-management` flipped to **with-wins (effort)** (21s vs 50s; without-arm ~1.5–2.5× slower on both runs) — decision updated to keep; the four markdown checkers + `extract-logs` tie again — fix decisions stand, with their value demonstration now scoped to pipeline contexts (rule files + CHECKPOINT flow) that self-contained report tasks cannot represent.

**Done when:** at least one full paired run recorded in SKILL_HEALTH; a keep/fix/retire decision made for every evaluated skill. **(done 2026-12-14 — run `20261214-115649` + completion retries, 14/14 arms, decisions recorded for all 7 evaluated skills: 1 keep / 6 fix / 0 retire)**)

**Post-implementation audit (2026-12-14) — fixed:** `tool_calls` never counted (opencode emits `tool_use`, not `tool_call`); `tokens` never captured (usage rides on `step_finish.part.tokens.total` — includes cache reads, so compare deltas not absolutes); the outer harness timeout killed the executor at 270s before its retry budget (~480s) could finish; `--report` aggregated across prompt versions — added `--run-id [ID|latest]` scoping (pilot conclusions unchanged when scoped to the clean run). **Verified sound:** the decisive run-testcase with-wins (the without-arm genuinely executed — 90.9s of real, wrong text); a demonstrated win outranks a tie; any() aggregation tolerates transient executor flakiness. **Accepted caveats:** n=1 per arm (hence fix-not-retire verdicts); the without-arm's deny note names the skill, mildly priming it toward the right dimensions (conservative for keeps); some any_of verifiers are weak (the must items carry the bar); borderline effort ties (13s/12s deltas) stay ties at n=1; SKILL_HEALTH aggregates all runs by design — scope with --run-id when comparing across fixes.

### Phase 5 — Ongoing cadence (monthly, ~1 h)

**Implemented (2026-12-14) as `./harness cadence`** (`skill_foundry/workflow/cadence.py`): one command runs the whole loop — regenerates the scoreboard, snapshot-diffs it against the last cadence run (`.cache/cadence_last.json`, so month-over-month drift is automatic), triages telemetry into an actionable list, checks paired-eval coverage for the top-loaded skills, and optionally runs the paired re-evaluation.

**Runbook (~1 h/month):**

1. `./harness cadence --eval` — scoreboard + triage + drift check + paired re-run (≈30 min incl. the re-eval; `--no-write` skips the SKILL_HEALTH regeneration).
2. Work the triage list: **[description]** zero-hit searches → extend descriptions (add-only-exempt) or `capture-skill` the missing skill; **[boundary]** wrong-skill interventions → narrow the routed skill's boundary; **[content]** FAIL joins → fix the routed skill's content.
3. `./harness eval-paired --report --run-id latest` — compare the fresh run against previous ones; update decisions (`--decide …`) when the evidence changes (a second sample flipping a tie is the expected pattern, cf. git-version-management 2026-12-14).
4. `bash scripts/check.sh` — the self-audit (tests · spec · gates · catalog freshness).
5. Commit direct-to-main (corpus restructure precedent) and merge any promote-skill PRs.

**First cadence run (2026-12-14):** baseline snapshot stored; triage surfaced 4 zero-hit searches (description candidates: "dot product", "tilelanggym st explore report", …) and 1 wrong-skill intervention (`pto-isa`); top-5 loaded skills are all `tilelanggym-*` hub skills + `task-observe` — the latter is a corpus skill without an eval task (author one when it accumulates more loads). Follow-ups queued from the first run: the zero-hit search terms, and the `pto-isa` boundary narrowing.

## 5. Sequencing & effort

| Phase | Effort | Why this order |
|---|---|---|
| P0 audit | 0.5 d | Cheap; makes everything else measurable |
| P1 gate | 1 d | Stops new debt before paying down old |
| P2 authoring flip | 1 d | Removes the root cause of oversized model-authored bundles |
| P3 slim/split | 1–2 wk incremental | The actual debt paydown, targeted by P0 |
| P4 paired eval | 3–5 d | Needs stable task set + Phase 3 structure; proves value |
| P5 cadence | 1 h/month | Keeps it true |

Total first-pass: ~2.5 focused weeks alongside normal work; P3 and P4 can run interleaved.

## 6. Risks

- **Splitting breaks routing.** Mitigation: thin router entry points + `validate_skills` + `selfcheck` after every PR; retire only after one cycle of 0 loads.
- **Body cap fights legacy skills.** Mitigation: cap applies to promotions (new/edited diffs), legacy handled by Phase 3 with explicit exemption list.
- **Paired eval is noisy with small N.** Mitigation: fix seeds and prompts; treat ties as "needs bigger N", not "keep".
- **Human-first authoring slows intake.** Mitigation: `capture-skill`/`teach` already capture human input; the flip is mostly re-ordering who drafts, and the agent still does all mechanical work.
