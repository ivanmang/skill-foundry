# Skills IDE — Plan Audit

Audits `SKILLS_IDE_PLAN.md`. Verdict at the top, findings by severity, then what holds up.

---

## Verdict

**Conceptually strong, technically under-specified in the one place that matters.**
The IR schema and the verifier (V1–V8) are the right shape and are immediately
buildable on `skill-foundry` today. But the plan's central claim — *"edit either
view, lossless round-trip, prose never changes behavior"* — is internally
contradictory and would collapse under real free-form prose. One decision must be
made explicit before P0: **is the IR the source of truth, or is prose?**

---

## Critical

### A1. "Lossless round-trip" is the wrong borrow from LLVM — and contradicts the dual-editing goal

LLVM's IR is a *lowering* of the same language (C → IR → machine code), and LLVM
**never** promises "edit assembly and get C back." Prose → Skill IR is the
opposite: a *lossy semantic extraction*. There is no bijective mapping between
arbitrary English and a typed schema.

Concretely: `Option A (IR-as-truth + source maps)` only works while the prose is
**machine-generated and never hand-edited**. The moment a human freely rewrites a
sentence, the source map breaks and the "lossless" parse either fails or silently
mis-locates the edit. `Option B (structured prose)` survives hand-editing but only
by *removing* the prose freedom the user asked for.

**Recommendation:** drop P4's "both views editable, bijective" phrasing. Choose
one architecture:

- **(i) IR-first:** IR is canonical; prose is a **read-only rendering**. Prose
  edits are "annotations" that the AI re-parses back into IR on request (best-effort,
  with an explicit conflict view when it can't). This is what the plan *mostly*
  describes.
- **(ii) Prose-first:** prose stays the canonical artifact; IR is an **extracted
  index** (like `hub/catalog.json`). Fixes edit prose, the index regenerates. No
  round-trip promise at all.

Both are sound. The current text promises both, which is neither.

### A2. "AI raw output is more accurate" is asserted, not argued — and it's the wrong claim

Structured IR is not *more accurate* than prose; it is **more verifiable**. An AI
can write wrong IR just as easily as wrong prose. The IR's real value is that a
wrong `trigger` becomes a *checkable contradiction* (V1/V8), not that the AI
makes fewer mistakes.

The plan's framing ("we need the AI raw output which is more accurate") risks
building a cathedral to solve the wrong problem. The honest claim is:

> "IR makes errors **detectable and localizable**; it does not make them less
> frequent. Accuracy improves because the verifier catches what prose hides."

**Recommendation:** rewrite §2/P1 to claim *verifiability + localizability*, not
raw accuracy.

---

## High

### B1. V7 ("no semantic field changed by a prose edit") is false while agents read prose

Today every agent (Claude, Pi, the harness) loads `SKILL.md` prose and follows it.
Under that reality, rephrasing a `## When NOT to use` sentence **does** change
behavior. V7 is only true if runtime agents consume the **IR**, not the prose —
which is Open Question 2 and is left unanswered.

This is load-bearing: it decides whether the whole "semantic/presentational
boundary" is real or cosmetic.

**Recommendation:** answer Open Question 2 first. If agents keep consuming prose,
then V7 must be redefined ("prose edits are *flagged for semantic review*, not
assumed harmless"), and the "boundary" becomes a lint, not a guarantee.

### B2. Trigger semantics are undefined — and trigger is the whole accuracy problem

The IR declares `intents` / `task_features` / `exclusions` but never says how a
task is *matched* against them (keyword? embedding? LLM judge? threshold?). The
user's stated bug ("fires too broadly") is a **routing** bug, and routing accuracy
is exactly what this field must pin down. An IR that names the fields but not the
matcher hasn't solved the stated problem.

**Recommendation:** define the matching function in P0 — even a first cut
(`exact keyword OR → embedding cosine ≥ θ → LLM judge fallback`) — so V8 has a
deterministic target.

---

## Medium

### C1. Migration path for 162 existing skills is undefined

The corpus was authored prose-first. Parsing it into IR is **best-effort and
lossy** (see A1), so "existing skills" can't be assumed to round-trip. The plan
says nothing about: parse-failures, partial IR, or a `provenance.origin: prose`
marker for skills that never had a structured birth.

**Recommendation:** add a P0.5 — an "IR completeness" marker (`full` / `partial` /
`prose-only`), and treat prose-only skills as first-class citizens that the
verifier checks *loosely*.

### C2. No accuracy metric

The loop's exit criterion is "verified by V1–V8", but V1–V8 check *consistency*,
not *correctness*. A skill can pass all eight invariants and still route to the
wrong recipe. There is no measure of "did this fix actually improve routing."

**Recommendation:** define a routing evaluation (reuse the existing
`routing-report` + `eval-paired` machinery): a held-out set of task queries with
expected skill, scored before/after each fix.

### C3. Missing non-functional concerns

Not addressed: multi-user concurrent editing (two editors on IR + prose), the
security/permission model (skills **run scripts** — a bad IR `procedure` is code
execution), and the verifier/renderer's own test strategy.

**Recommendation:** add a "non-functional" section — single-writer-per-skill (or a
merge/conflict policy), an explicit `allowed-tools`/sandbox boundary on
`procedure.action: run`, and property tests for the renderer round-trip on
`origin: library` snapshots.

---

## Low

### D1. Over-engineering risk

The actual user need — "find bug → tell AI → talk → fix → more accurate" — may be
served by a *semantic diff + lint* over the existing `SKILL.md`, without a full
compiler, dual editors, and N backends. The plan should state the **minimum viable
slice** (probably: IR schema + verifier + renderer + one editor, nothing else) and
treat backends/multi-view as later.

---

## What holds up (do not change)

- **IR field choice.** `trigger / boundary / contract / procedure / relations /
  provenance` is the right decomposition; it matches what `skill-foundry` already
  encodes in frontmatter + `relations` + the style contract.
- **V1–V8 invariants** are concrete, correct, and mostly implementable against
  `validate_skills.py` + `gates.py` + `reviewer.py` today.
- **Fix loop mapping.** bug → semantic diff → render → verify → PR is a clean
  generalization of the proven `teach → promote --pr` loop; it does not require a
  new trust model.
- **LLVM framing** is pedagogically useful *as an analogy* — provided A1 is
  acknowledged (it's a lossy extraction, not a lowering).

## Required decision before P0 (blocking)

1. IR-first or prose-first? (A1)
2. Do runtime agents consume IR or prose? (B1)
3. How are `trigger` intents matched? (B2)

Answer these three, and the plan is buildable. Until then it's a good shape with a
contradiction at its core.
