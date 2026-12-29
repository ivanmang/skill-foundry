# Skills IDE — Design Plan (Skills IR) · v2

- Status: **draft (pre-decision → decisions resolved)**
- Owner: TBD
- Related: `VISION.md`, `ARCHITECTURE.md`, `RULES.md`, `SKILLPYRAMID_PHASE2.md`
- Audit: `SKILLS_IDE_PLAN_AUDIT.md` — this v2 resolves A1, A2, B1, B2.

---

## 1. Problem statement

Today skills are authored **prose-first**: an AI writes human-readable `SKILL.md`,
and precision is lost the moment the prose is written. Two consequences:

1. **Accuracy is unverifiable.** A skill "fires too broadly" or "gives the wrong
   recipe" is only discoverable by reading prose; there is no machine check.
2. **Human edits and AI edits collide.** The human reads prose, the AI reasons in
   prose, and every fix is a prose rewrite — lossy, ambiguous, un-diffable at the
   semantic level.

The goal is a **Skills IDE**: the user edits either the human-readable text **or**
the AI's raw structured output; the AI understands the skill in clear, bounded
semantics; and a conversational loop turns a bug report into a precise, verified
fix.

> **Precision of claim (v2, resolves A2).** Structured IR does **not** make the AI
> write fewer mistakes. It makes mistakes **detectable and localizable**: a wrong
> `trigger` becomes a checkable contradiction (V1/V8) rather than a buried sentence.
> Accuracy improves because the verifier catches what prose hides — not because the
> raw output is intrinsically more accurate.

## 2. Design principles

- **P1 — IR is the source of truth; verifiability is the product.** The AI emits a
  typed Skill IR; human-readable prose is a *rendered projection*. The value is
  machine-checkable invariants, not raw accuracy.
- **P2 — LLVM-shaped pipeline, with one correction.** Frontend (parse) → IR →
  passes → verifier → backends (render). *Unlike* LLVM, the prose↔IR mapping is a
  **lossy semantic extraction**, not a lowering — so the round-trip is **generation
  + reviewed reconciliation**, never a bijective parse (see §6).
- **P3 — Clear semantic boundaries.** A typed schema divides *behavior* (semantic
  fields) from *presentation* (prose/examples). The boundary is enforced at
  **authoring time**, not at runtime (see Decision 2).
- **P4 — Deterministic generation, reviewed reconciliation.** IR→prose is
  deterministic and lossless. Prose→IR is best-effort and always reviewed when it
  touches a semantic region.
- **P5 — Human gate stays.** Promotion remains add-only and PR-gated (a human
  merges), exactly as today.

## 3. Resolved decisions (blocking questions from the audit)

### Decision 1 — IR-first or prose-first? → **IR-first.**

IR is canonical. Prose is a **generated, editable view**. Prose edits are
*reconciled* back into IR:

- A prose edit that maps cleanly to an IR node → IR updated automatically.
- A prose edit that is ambiguous or unmappable → the IDE opens a **reconcile
  conflict**: show the human's prose vs the current IR, and have the AI propose a
  semantic diff for the human to approve.

No "lossless round-trip" is promised. Instead: **IR→prose is deterministic;
prose→IR is a reviewed reconciliation.**

### Decision 2 — Do runtime agents consume IR or prose? → **Rendered prose, with semantic-diff review on prose edits.**

Runtime agents (Claude, Pi, the harness) keep consuming `SKILL.md` prose — this
preserves open Agent Skills interop and the 162-skill corpus unchanged. The IR is
the **authoring** source of truth, not the **runtime** artifact.

Consequence: since agents read prose, prose *can* change behavior. The
semantic/presentational boundary is therefore enforced **at edit time**:

- **Presentational edits** (title, examples, wording) → apply silently.
- **Semantic-region edits** (trigger, boundary, procedure, contract, relations) →
  the IDE generates a **semantic diff** (the IR delta the prose edit implies) and
  requires approval before applying.

This is what V7 becomes (see §8).

### Decision 3 — How are `trigger` intents matched? → **Keyword → embedding → LLM-judge cascade.**

A deterministic three-tier matcher, stored *in the IR* (not in prose), with a
fail-closed fallback:

```yaml
trigger:
  intents: [reduce, absmax, quantize]          # tier 1: keyword (exact/normalized)
  task_features: [vector-reduction, whole-tensor-max]  # tier 2: embedding
  exclusions: [roofline-modeling]              # hard negative, any tier → reject
  match:
    tier_order: [keyword, embedding, judge]
    keyword: {mode: normalized}                # lowercase, strip stop-words
    embedding: {model: <id>, threshold: 0.72}
    judge: {fallback: lexical}                 # word-overlap, fail-closed to "no"
```

Matching procedure (deterministic spec):

1. Normalize task text.
2. **Keyword tier** — any `exclusions` token matches → reject. Else any `intents`
   token matches → candidate.
3. **Embedding tier** — cosine(task, skill signature) ≥ θ → candidate.
4. **Judge tier** — if keyword and embedding disagree, or both below threshold but
   nonzero → LLM judge. No judge configured → lexical fallback; still ambiguous →
   **no match** (fail-closed, as the importer already does).
5. Emit a **ranked candidate list**.

This gives V8 a deterministic dedupe target (§8) and makes "fires too broadly"
testable: a broad trigger is an `exclusions`/`task_features` gap, fixable as an IR
diff.

## 4. LLVM mapping

| LLVM | Skills IDE | Meaning |
|---|---|---|
| C/C++ source | human-readable `SKILL.md` (text view) | friendly but lossy |
| **LLVM IR** | **Skill IR** (canonical model) | precise, typed, verifiable — source of truth |
| Clang frontend | Parser (text → IR) | **reviewed reconciliation** (not bijective) |
| `opt` passes | Normalize / dedupe / validate passes | transform IR safely |
| `opt -verify` | Verifier (semantic boundaries) | reject invalid IR before ship |
| backend codegen | Renderer (IR → prose + other targets) | deterministic, lossless |
| SSA types + invariants | Semantic schema + invariants | "very clear boundaries" |

## 5. Architecture

```
                 ┌──────────────────────────────────────────────┐
   USER (bug)    │                 Skills IDE                   │
   ────────────▶ │   ┌───────────┐    ┌───────────┐             │
   "trigger too  │   │ TEXT VIEW │◀──▶│  IR VIEW  │             │
    broad"       │   │ (prose)   │    │ (typed    │             │
                 │   └─────┬─────┘    │  model)   │             │
                 │         │reconcile │           │             │
                 │         ▼          └─────┬─────┘             │
                 │   ┌──────────────────────┴──────────────┐    │
                 │   │          SKILL IR (source of truth) │    │
                 │   └───────────────┬─────────────────────┘    │
                 │         passes ───┤ verifier ─── backends     │
                 └───────────────────┼──────────────────────────┘
                                     ▼
        SKILL.md (runtime, agents consume this) · GPT · Cursor · docs
```

## 6. The semantic IR

```yaml
skill:
  identity:
    name: block-scale-absmax          # unique id, [a-z0-9-]
    title: "Block-scale absmax"       # presentational — NOT semantic

  trigger:                            # SEMANTIC: when to activate (see Decision 3)
    intents: [reduce, absmax, quantize]
    task_features: [vector-reduction, whole-tensor-max]
    exclusions: [roofline-modeling]
    match: {tier_order: [keyword, embedding, judge], threshold: 0.72}

  boundary:                           # SEMANTIC: when NOT to use
    not_for: [general-elementwise, cycle-budget]

  contract:
    inputs:  [tensor-shape, dtype]
    outputs: [scale-scalar, scaled-tensor]
    preconditions: [A5|A6]
    tools: [read, bash]

  procedure:                          # SEMANTIC: ordered state machine
    - step: tile-into-UB
      action: {kind: call, ref: DataCopy}
    - step: reduce-absmax
      action: {kind: run, ref: scripts/run_absmax.py}
      on_error: {fallback: reduce-via-vcmax}

  knowledge:                          # presentational payload
    references: [references/formula.md]
    scripts:    [scripts/run_absmax.py]
    assets:     [assets/template.json]

  relations:                          # SEMANTIC: SkillDAG edges
    similar_to: [formula-column-scale]
    specializes: [run-on-ascend]
    composes_with: [npu-reduce-recipes]

  provenance:
    source: LRN-20261229-004
    maturity: ready
    fingerprint: <sha256>
```

### Semantic vs presentational (authoring-time boundary)

| Field | Kind | Edit policy |
|---|---|---|
| `trigger`, `boundary`, `contract`, `procedure`, `relations`, `provenance` | **semantic** | prose edit here → **semantic-diff review** before apply |
| `title`, examples, prose | **presentational** | apply silently |

## 7. Dual-editing model (IR-first)

- **IR view** — the typed model; always the source of truth.
- **Text view** — rendered `SKILL.md`, with source maps from prose blocks → IR
  nodes.

Edit flow:

```
edit prose ──▶ map to IR node ──┬─ clean ──────────────▶ apply to IR
                                └─ ambiguous ─▶ reconcile conflict ─▶ AI proposes
                                                  semantic diff ─▶ human approves
edit IR ──▶ re-render prose (deterministic) ─▶ diff shown
```

Every edit shows a **three-way diff**: `IR before ↔ after` and `prose before ↔
after`, semantic deltas highlighted separately from cosmetic deltas.

## 8. Conversational fix loop

```
user: "this skill fires on roofline questions — it shouldn't"
  1. AI LOCATES the bug to a semantic node:
       skill.trigger.exclusions += [roofline-modeling]
  2. AI proposes an IR DIFF (not prose) + reason
  3. AI RENDERS the human-readable delta (auto-generated prose)
  4. USER reviews both views, talks it out, approves/rejects
  5. VERIFIER runs (V1–V8)
  6. APPLY → re-render prose + regenerate catalog + open PR (human merges)
```

A bug report is always a **semantic diff**, never a prose edit.

## 9. Verifier (semantic boundaries, enforced)

| # | Invariant | Fails if |
|---|---|---|
| V1 | `trigger ∩ boundary = ∅` | claims and disclaims the same intent |
| V2 | `relations` is a DAG; `specializes` acyclic | inheritance cycle |
| V3 | every `ref` resolves | dangling `scripts/x.py` / `skill:` target |
| V4 | `contract.preconditions` match `compatibility` | "requires A6" but lists A5-only tools |
| V5 | every step has `on_error` fallback or is terminal | gate with no escape |
| V6 | `provenance.source` is a valid citation | new skill, no human source |
| **V7** | **a prose edit in a semantic region produced a reviewed semantic diff** | behavior-relevant prose changed without approval |
| V8 | `trigger` signature distinct across `similar_to` | two skills route identically under the §Decision-3 matcher |

> **V7 redefined (resolves B1).** Since runtime agents read prose, the boundary is
> an *authoring-time* guarantee: semantic-region prose edits must surface an IR
> delta for review. It no longer claims prose "never changes behavior."

## 10. Backends

One renderer, N targets: `SKILL.md` (human + runtime), Agent Skills (Claude/Pi),
OpenAI GPT JSON, Cursor `.mdc`, `hub/catalog.json` + HTML, and the PR/diff review
artifact.

## 11. Roadmap

| Phase | Deliverable | Reuses today |
|---|---|---|
| P0 | IR schema (JSON Schema / TS types) + parser for fixed-section `SKILL.md` + the §Decision-3 matcher spec | frontmatter + `relations` + style contract |
| P0.5 | IR-completeness marker (`full` / `partial` / `prose-only`) for the 162 existing skills | existing `origin`/`maturity` metadata |
| P1 | `skill-verify` implementing V1–V8 | `validate_skills.py` + `gates.py` + `reviewer.py` |
| P2 | Renderer IR → `SKILL.md` (deterministic, snapshot-tested) | `PRC_TEMPLATE` + checklist conventions |
| P3 | Split text/IR editors + three-way diff + reconcile conflict view | `hub/inbox` → `.claude/skills` promote |
| P4 | Fix loop (bug → semantic diff → render → verify → PR) | `teach`/`learn`/`promote` + `SKILL_REVIEWER` |
| P5 | Backends for Claude/GPT/Cursor | `hub/catalog.json` + MCP server |

## 12. Open questions (remaining)

1. **Migration** — how prose-only/partial skills are treated by the verifier
   (loose vs strict), and when (if ever) they are forced to full IR.
2. **Accuracy metric** — a routing evaluation (reuse `routing-report` +
   `eval-paired`) scoring held-out task queries before/after each fix.
3. **Non-functional** — multi-user concurrency, security/permission model on
   `procedure.action: run` (skills execute code), and verifier/renderer test
   strategy.
