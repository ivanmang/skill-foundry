# SkillPyramid Phase 2 — TileLang pilot

Phase 2 chooses one pilot and writes down the candidate atom/abstract.
No skills are rewritten here.

## Cluster

The 12 `category: tilelang` skills (origin: library). All are already
thin routers with the same skeleton (Files / Start here / Gotchas).

| Role | Skills |
|---|---|
| Abstract router | `skills-library-router` |
| Formula specializations | `formula-block-scale`, `formula-column-scale`, `formula-dot-product`, `formula-group-scale-broadcast` |
| Run backends | `cce-run`, `tilelang-run` |
| Analysis | `st-analysis`, `stage-model`, `trace-analysis` |
| Opcode | `cce-opcode-burst`, `single-opcode-rate` |

## Already decided

Formulas: **Candidate C** (do nothing). They are thin, and `similar_to`
already does the pick-one job. See `docs/SKILLPYRAMID_TILELANG.md`.

## Pilot chosen

**The run pair: `cce-run` and `tilelang-run`.**

Why this pair:

- They are the same job (compile, launch, read counters on Ascend) on two backends.
- They are already `similar_to` each other.
- An agent that says "run this on Ascend" should see the shared pattern
  before picking CCE vs TileLang.

## Candidate abstract

`run-on-ascend` — a thin parent that owns the shared procedure:

1. Compile the body.
2. Launch on Ascend.
3. Read the counters / dump.
4. Hand off to analysis (`trace-analysis` for CCE, `st-analysis` for TileLang).

It does not contain backend-specific spelling. The two run skills specialize it:

```yaml
# cce-run and tilelang-run
relations:
  specializes: [run-on-ascend]
  similar_to: [the other run skill]
```

The parent points at the router and at the two backends. No text is
removed from `cce-run` or `tilelang-run` (add-only).

## What this is not

- Not a merge of the two run skills (the language references differ).
- Not a change to the formulas (Candidate C stands).
- Not a rewrite of the analysis skills.

## Done when (Phase 3, if you want it)

1. `run-on-ascend` exists as a SKILL.md.
2. Both run skills have `specializes: [run-on-ascend]`.
3. `./harness skills --retrieve "run on Ascend"` ranks the parent or a backend.
4. `./harness skills --compile "run a TileLang body"` still orders
   `tilelang-run` before `st-analysis`.

## Recommendation

Proceed to Phase 3 for this pilot only. It is one new thin skill and two
relation lines. If `./harness skills --retrieve "run on Ascend"` already
returns a useful backend without the parent, skip Phase 3.
