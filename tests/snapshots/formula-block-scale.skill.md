---
name: formula-block-scale
description: >
  block-scale: write block-scale, check block-scale. Use when the task involves
  whole-tensor-reduce, single-scale-factor, divide-by-scale. Not for
  column-scale, group-scale-broadcast.
category: tilelang
license: Apache-2.0
relations:
  similar_to: [formula-column-scale, formula-group-scale-broadcast]
maturity: ready
origin: library
owner: skills-library
completeness: partial
metadata:
  fingerprint: d427883260af2fc8225f288078c83c8e0c3c029f9157dcea8e68a023d573f211
---

# block-scale

block-scale: write block-scale, check block-scale. Use when the task involves whole-tensor-reduce, single-scale-factor, divide-by-scale. Not for column-scale, group-scale-broadcast.

## When to use
### Intents
- block-scale
- write block-scale
- check block-scale

### Task features
- whole-tensor-reduce
- single-scale-factor
- divide-by-scale

## When NOT to use
- column-scale
- group-scale-broadcast

## Routing exclusions
- column-scale
- per-group-scale
- roofline
- cycle-budget

## Matcher
- tier: keyword → embedding → judge
- keyword: normalized
- embedding: model=text-embedding-3 threshold=0.72
- judge: fallback=lexical

## Procedure
1. **match-job** — Read `references/tilelang/formulas/block-scale/formula.md`
2. **write-signature** — Write `scale = max(eps, max|X|); Out = X / scale`
3. **check-simt-spelling** — Read `references/tilelang/formulas/block-scale/simt.md`
4. **measure** — Read `references/tilelang/formulas/block-scale/measure.md`

## Contract
| Inputs | Outputs | Preconditions | Tools |
|---|---|---|---|
| formula signature, task description | correct formula, SIMT spelling, measured rows | — | read |

## Files
### References
- references/tilelang/formulas/block-scale/analyze.md
- references/tilelang/formulas/block-scale/formula.md
- references/tilelang/formulas/block-scale/measure.md
- references/tilelang/formulas/block-scale/simt.md

## Source
skills-library (imported, ~/skills-library)
