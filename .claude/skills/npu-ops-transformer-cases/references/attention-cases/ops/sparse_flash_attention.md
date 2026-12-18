# `sparse_flash_attention`

| Field | Value |
|-------|-------|
| **phase** | forward (training) |
| **layout_kind** | `standard_4d` |
| **Source** | `attention/sparse_flash_attention/` |

## What this op computes

FlashAttention where sparsity is **structural** — only a subset of (query, key) pairs are computed. Uses **sparseMode=5 (custom)** with user-provided pattern tensors (offsets, indices, block mask — confirm names in op_host).

Math core same as FA; **variant** = which score cells exist.

## Options

| Option | Role |
|--------|------|
| sparseMode | Usually **5** (custom) for this op |
| sparse indices/offsets | ✅ Required — define active blocks |
| innerPrecise, layout, GQA | Same as [flash_attention_score.md](./flash_attention_score.md) |

## Compute variants

| variant_id | Description |
|------------|-------------|
| SFA-V001 | Causal-like sparse (generated index) |
| SFA-V002 | Custom block pattern sparseMode=5 |
| SFA-V003 | Long seq S4096 |

## Semantic steps

1. Build active (i,j) set from sparse metadata  
2. `step_qk_sparse` — only on active pairs (or dense + mask -inf)  
3. `step_online_softmax` / `step_pv` on active subgraph  

## Related

- `sparse_flash_attention_grad` — backward; same pattern  
- `kv_quant_sparse_flash_attention` — adds KV INT8 quant  

## cases.yaml

T0: `sfa_fwd_*_sparse1`; T1: `sfa_custom_sparse5_*`; T2: seq sweep  
