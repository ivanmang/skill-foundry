# `<op_dir>`

| Field | Value |
|-------|-------|
| **op_dir** | `<op_dir>` |
| **aclnn API** | `aclnn...` or — |
| **phase** | forward / backward / inference |
| **layout_kind** | `standard_4d` \| `varlen` \| `page_attention` \| `op_specific` |
| **Source** | `ops-transformer/attention/<op_dir>/` |

## What this op computes

(One paragraph: mathematical purpose, not implementation.)

## Inputs / outputs

| Tensor | Shape (symbolic) | dtype | Required |
|--------|------------------|-------|----------|
| … | … | … | yes/no |

## Options (this op only)

| Option | Type | Values | Effect on compute |
|--------|------|--------|-------------------|
| … | … | … | … |

## Shared options

Links to [OPTIONS_SHARED.md](./OPTIONS_SHARED.md): which of `sparseMode`, `innerPrecise`, … apply.

## Compute variants (catalog)

| variant_id | Tags | Option tuple | Notes |
|------------|------|--------------|-------|
| V001 | … | `sparseMode=1, layout=BSND, …` | … |

## cases.yaml coverage

| Tier | case ids |
|------|----------|
| T0 | … |

## Golden / semantic steps

1. `step_…`
2. …

## Open questions (fill from ops-transformer clone)

- [ ] Confirm output tensor names in `op_host`
- [ ] Confirm unsupported option combinations
