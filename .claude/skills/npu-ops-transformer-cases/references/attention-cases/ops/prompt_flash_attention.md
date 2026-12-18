# `prompt_flash_attention`

| Field | Value |
|-------|-------|
| **phase** | forward (inference — prompt / prefill stage) |
| **layout_kind** | `standard_4d` |
| **Source** | `attention/prompt_flash_attention/` |

## What this op computes

**Prompt-stage FlashAttention** — processes **long prompt chunk** (prefill) with optimizations for MLA “common path” when model uses MLA.

Same core as FA forward + optional fused MLA-specific shortcuts (`mla_common_path: true` in cases.yaml).

## Options

| Option | Role |
|--------|------|
| sparseMode | ✅ Usually causal (1) for autoregressive prompt |
| mla_common_path | Case tag — fused path when Q/K/V already in MLA layout |
| innerPrecise, GQA, layout | As [flash_attention_score.md](./flash_attention_score.md) |

## Compute variants

| variant_id | Description |
|------------|-------------|
| PFA-V001 | Long prompt S=4096 GQA |
| PFA-V002 | S=8192 regression |

## cases.yaml

`pfa_fwd_*`, `pfa_prompt_mla_*`, T3 `pfa_regr_prompt_S8192_*`  
