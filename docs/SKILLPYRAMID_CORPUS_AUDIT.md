# SkillPyramid — corpus-wide audit

Audit date: 2026-12-21 · Corpus: `.claude/skills/` (160 skills at audit time; 162
after) · Method: parse frontmatter + relations from every `SKILL.md`, cross-check
against `docs/SKILLPYRAMID_TILELANG.md` (Phase 1) and `docs/SKILLPYRAMID_PHASE2.md`
(Phase 2).

> **Status: all recommended actions executed (PRs #100–#118), and the graph now
> renders the pyramid (three views).** Two corrections surfaced during
> implementation, both folded into the actions section below: (1) the `npu-*`
> port twins are `maturity: deprecated`, so links are one-directional
> **deprecated → active** (not bidirectional, which would surface retired skills
> in active expansions); (2) cv-variant → base uses **`specializes`**, not
> `similar_to`, to match the existing `dsl-lowering-cv → dsl-lowering` edge. The
> headline numbers below are the audit-time snapshot; the **final state is in the
> last section**.

## Scope & totals (audit-time snapshot)

- **160 skills** (155 `ready`, 5 `deprecated`) across **16 categories**.
  Largest domains: `ascendc-dev` 43, `triton` 17, `ops-dev` 12, `tilelang` 12.
- **80 / 160 (50%) carry no `relations` block** — half the corpus is unlinked.
- Relation edges by type (canonical set is `depends_on · specializes ·
  composes_with · similar_to · conflicts_with`):

| type | edges | role in the pyramid |
|---|---|---|
| `composes_with` | 116 | workflow composition (bundled-regression model) |
| `depends_on` | 31 | sequential pipeline stage |
| `similar_to` | 14 | sibling discovery ("pick one") |
| `specializes` | 2 | abstract-parent → child (the pyramid apex) |
| `conflicts_with` | 0 | — |

- Existing `specializes` (parent) edges — **2 total**:
  - `dsl-lowering-cv → dsl-lowering`
  - `npu-a5-exu-model → npu-a5-architecture`

Neither matches the docs' archetype of a *thin abstract parent owning a shared
procedure + N sibling specializations*.

## Two shapes, one "parent"

The SkillPyramid actually conflates two structures. Only the first has a parent.

1. **Sibling-specialization family** — one abstract parent owns the shared
   procedure; N siblings differ in a dimension (formula shape, backend,
   check-type, arch). Discovered via `similar_to`, anchored via `specializes`.
2. **Sequential pipeline** — stages ordered by `depends_on`; an orchestrator
   entry sits at the top. No abstract parent needed.

The audit separates them below.

---

## A. Sibling-specialization families — these *should* have an abstract parent

| # | Family | Members | Linked today | Parent? |
|---|---|---|---|---|
| 1 | **TileLang formulas** | `formula-block-scale`, `formula-column-scale`, `formula-dot-product`, `formula-group-scale-broadcast` | `similar_to` mesh | ❌ Candidate C "do nothing" (2026-12-15) |
| 2 | **Run-a-body backends** | `cce-run`, `tilelang-run` | `similar_to` each other | ❌ `run-on-ascend` pilot never built |
| 3 | **Markdown QA checkers** | `general-`, `-punctuation-`, `-compliance-`, `-filename-` `markdown-*-quality-checker` + `ascendc-markdown-quality-checker`, `api-doc-qc-aclnn` | 1 stray `composes_with` | ❌ 5/6 orphaned; no parent |
| 4 | **API doc generators** | `ascendc-doc-gen`, `aclnn-doc-gen` | none | ❌ 2/2 orphaned |
| 5 | **Cross-version "cv" pairs** | `ascend-call-generation-cv`, `dsl-baseline-generation-cv`, `dsl-lowering-cv` | only `dsl-lowering-cv` `specializes` its base | ⚠️ 2 of 3 unlinked to base |
| 6 | **generic → `npu-*` port pairs** | `single-opcode-rate`/`npu-single-opcode-rate`, `stage-model`/`npu-stage-model`, `cce-run`/`npu-cce-run`, `cce-opcode-burst`/`npu-op-burst` | none between each pair | ❌ should be `similar_to`/`specializes` |

### Notes

- `general-markdown-quality-checker` is *already designed as a router* (its
  description routes specialist checks to the corresponding skill) and
  `skills-library-router` already routes the whole formula/run/analysis
  cluster — but both wire their family with `composes_with`, **not**
  `specializes`/`similar_to`. The parents exist in spirit, with the wrong edge
  type.
- Families #1 and #2 are *documented* deferrals; #3–#6 were never inventoried.

---

## B. Sequential pipeline families — no abstract parent needed

Well-structured via `depends_on`, each with an orchestrator entry:

- `full-analysis-pipeline`: run-testcase → extract-logs → generate-report →
  review-inconsistencies → skill-maintainer
- `ops-perf-*` (8) — `ops-perf-optimize-workflow` orchestrates
- `code-perf-*` (3) + `code-performance-advisor`
- `cake-evo*` (4) — `cake-evo` entry
- `triton-npu-*` (16) — `triton-agent-loop` orchestrates
- `dsl-*` (8) — partial `depends_on` spine (`dsl-lowering`, `dsl-easyasc-codegen`)

These are stages, not siblings — no pyramid apex to build.

---

## C. Orphans & relation coverage

**80 / 160 (50%) have zero relation edges.** Named clusters that read as
families but carry no links:

| cluster | orphaned | unlinked members |
|---|---|---|
| `repo-*` | 6/7 | all but `repo-env-check` |
| `doc-quality` | 5/6 | all but `general-markdown-quality-checker` |
| `aog-*` | 5/8 | a3-author, input-gen-builder, knowledge-maintain, prior-art-verify, self-critic |
| `ops-direct-invoke-*` | 2/3 | flash, maintain |
| `doc-gen` | 2/2 | ascendc-doc-gen, aclnn-doc-gen |
| `ascend-call-generation-cv` | 1/1 | (no edge to its base) |

---

## Bottom line (audit-time)

- **6 clear sibling-families lack an abstract parent** (A.1–A.6); only A.1 and
  A.2 are documented deferrals, A.3–A.6 were never inventoried.
- **2 real parents exist** (`dsl-lowering`, `npu-a5-architecture`), but neither
  matches the "thin abstract parent + N formula-shaped children" archetype.
- **50% of the corpus is unlinked** — relation coverage, not just the missing
  apex, is the larger gap.

## Actions — completed (2026-12-21)

| # | action | outcome | PR |
|---|---|---|---|
| 1 | Draft **`run-on-ascend`** as the parent of `cce-run`/`tilelang-run` | ✅ added (owns shared run loop; children `specializes`) | #100 |
| 2 | Wire **`general-markdown-quality-checker`** as the markdown-QA router | ✅ 5 specialists `specializes` general + `similar_to` mesh | #101, #103 |
| 3 | Fix the two gate/relations conflicts uncovered by #1/#2 | ✅ `relations` now discovery metadata; style gate scoped to body edits | #102 |
| 4 | Link **generic → `npu-*` port pairs** | ✅ one-directional `similar_to` **deprecated `npu-*` → active** twin | #104 |
| 5 | Link the two unlinked **`-cv`** variants to their bases | ✅ `specializes` (matches `dsl-lowering-cv` precedent), not `similar_to` | #105 |
| 6 | Add `similar_to` to **`ascendc-doc-gen` ↔ `aclnn-doc-gen`** | ✅ reciprocal siblings | #105 |
| 7 | Render the SkillPyramid in the graph | ✅ Domains / Structured / Pyramid views (Pyramid is HTML) | #107–#115 |
| 8 | Add **`doc-gen`** as an abstract parent | ✅ `ascendc-doc-gen` + `aclnn-doc-gen` `specializes` it | #116 |
| 9 | Ship Tier-1 variant → base edges | ✅ `dsl-baseline-generation-easyasc`, `ops-direct-invoke-flash`/`-maintain` | #116 |
| 10 | Promote 10 text-only links to relations | ✅ `skill:`/backtick mentions → `composes_with`/`similar_to` | #117 |
| 11 | Wire the `repo-*` cluster | ✅ `repo-requirement` `composes_with` 5 guides; guides `similar_to` | #117 |
| 12 | Wire the 4 Bucket-1 workflow orphans | ✅ 3 AOG phases + 1 triton skill → their orchestrators | #118 |

## Final state (2026-12-21)

- **162 skills** (157 `ready`, 5 `deprecated`).
- `specializes` edges **2 → 16**; abstract parents **2 → 8**:
  `run-on-ascend`, `general-markdown-quality-checker`, `doc-gen`, `dsl-lowering`,
  `dsl-baseline-generation`, `ascend-call-generation`, `ops-direct-invoke`,
  `npu-a5-architecture`.
- Edges by type: `composes_with` 147 · `similar_to` 61 · `depends_on` 31 ·
  `specializes` 16 · `conflicts_with` 0.
- Zero-outgoing-edge skills **80 → 50**; fully-isolated **→ 11** (the remaining
  11 are standalone leaf utilities, correctly orphaned).

**Verdict:** skill-foundry *adopts* the SkillPyramid pattern where genuine
abstractions exist (8 families), while the corpus remains a mostly-flat library
with a thin hierarchy layer on top — the normal, healthy shape for this kind of
repository.
