# SkillPyramid inventory — TileLang formulas

Phase 1 report. No skills were rewritten. This lists what is shared,
what is unique, and the consolidation candidates.

## Cluster

| Skill | Lines | Structure |
|---|---|---|
| `formula-block-scale` | 42 | thin router + 4 reference files |
| `formula-column-scale` | 42 | thin router + 4 reference files |
| `formula-dot-product` | 46 | thin router + 4 reference files (+ CCE variants) |
| `formula-group-scale-broadcast` | 42 | thin router + 4 reference files |

All four are already thin entry-style routers. The body of each is a
Files table, a "Start here" pointer, and two gotchas. The real content
lives in `references/`.

## Shared structure (every skill)

| Piece | Same across all four? |
|---|---|
| Frontmatter shape (name, description, category, origin, owner) | Yes |
| `relations: similar_to` the other formulas | Yes |
| Files table with the same four jobs | Yes |
| Start here → `formula.md` | Yes |
| Gotchas (snapshot + job → one open) | Yes, word for word |

### The four jobs (same names, different content)

| Job file | Role |
|---|---|
| `formula.md` | Signature: when to match, when to reject, the math |
| `simt.md` | SIMT spelling to write vs refuse |
| `measure.md` | Measured grid / numbers for comparison |
| `analyze.md` | Run/read recipe: how to build, launch, and check counters |

`analyze.md` is the most shared. The run/read recipe (build from simt,
compile with `tilelang/run/ascend.md`, record with `npusim`, read
veccore0 counters, pass check) is the same procedure with formula-specific
numbers filled in.

## What is unique

| Skill | Unique part |
|---|---|
| `formula-block-scale` | One scale for the whole input, then divide. Reduce is max-abs floored at eps. |
| `formula-column-scale` | One scale per column, multiply by the inverse. |
| `formula-group-scale-broadcast` | One scale per group, then broadcast-multiply. |
| `formula-dot-product` | One sum per output row. Also has CCE reference files. |

The unique part is the math and the match/reject signature in `formula.md`.
Everything else is the shared procedure with different numbers.

## Consolidation candidates

### Candidate A — abstract parent (recommended)

Add a `formula-skeleton` skill that owns the shared procedure:

- The Files table pattern (formula / simt / measure / analyze)
- The "Start here → formula.md" rule
- The job → one open rule
- The run/read recipe outline in `analyze.md`

The four formula skills become specializations:

```yaml
relations:
  specializes: [formula-skeleton]
  similar_to: [the other formulas]
```

They keep their own `formula.md` / `simt.md` / `measure.md` / `analyze.md`.
The parent does not replace them; it is the pattern an agent reads first
when it does not yet know which formula shape it has.

### Candidate B — atomic run/read recipe

Extract the shared `analyze.md` procedure (build, launch, record, read
counters, pass check) into one atom, e.g. `formula-analyze`. Each formula
keeps a short `analyze.md` that points at the atom and fills in its
numbers (REDUX/BAR expectations, pass check).

Smaller change than A. Do this if the run/read recipe is the only
duplication you want to remove.

### Candidate C — do nothing

The four skills are already thin routers with `similar_to` links.
`./harness skills --retrieve "TileLang block-scale formula"` already
returns `formula-block-scale` and expands to the similar formulas.
Further extraction removes little text and adds a skill an agent must
load. Reasonable to stop here.

## Recommendation

Start with **Candidate A** only if you want an agent to discover the
formula family before picking a shape. Otherwise **Candidate C** is
enough: the skills are already focused, and the `similar_to` edges
do the SkillPyramid "pick one" job.

If you proceed with A:

1. Draft `formula-skeleton` as a new SKILL.md (procedure only, no math).
2. Add `specializes: [formula-skeleton]` to the four formulas.
3. Do not remove any text from the four skills (add-only).
4. Check with `./harness skills --retrieve "TileLang formula"` and
   `./harness skills --compile "write a block-scale formula"`.

## Not in scope

- Rewriting the reference files.
- Merging the four formulas into one skill (they have different match/reject signatures).
- Touching the other TileLang skills (`tilelang-run`, `cce-run`, `st-analysis`).

## Decision

**Candidate C — do nothing.** Chosen 2026-12-15.

The four formula skills stay as thin routers. The `similar_to` edges
already let an agent pick one shape. No `formula-skeleton` will be added
unless a later query shows the family is hard to discover.
