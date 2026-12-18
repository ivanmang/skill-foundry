# `block_sparse_attention`

| Field | Value |
|-------|-------|
| **phase** | forward / backward |
| **layout_kind** | `standard_4d`, `varlen` |
| **Source** | `attention/block_sparse_attention/` |

## What this op computes

Attention at **block granularity**: only certain blocks of the \(S\times S\) matrix are computed. Typically **sparseMode=4 (block causal)**.

## Layouts

| Layout | A2A3 | A5 |
|--------|-------|-----|
| BNSD | ✅ | ✅ |
| TND | ✅ | ✅ |
| BSND | ❌ → ✅ | Added for A5 training alignment |

## Options

| Option | Role |
|--------|------|
| sparseMode | **4** block causal (primary) |
| block size | From tiling / attr (confirm op_host) |
| innerPrecise, GQA | as FA |

## Compute variants

| variant_id | Description |
|------------|-------------|
| BSA-V001 | Block causal BNSD |
| BSA-V002 | Block causal BSND (A5) |
| BSA-V003 | Backward BNSD |

## Semantic steps

1. Partition seq into blocks of size Bk  
2. `step_block_mask` — allowed block pairs (lower-triangular at block level for mode 4)  
3. Per-block FA tiles → merge O  

## cases.yaml

T0: BNSD sparse4; T1/T2: BSND on A5; `block_sparse_attention_grad` in T1/T3  
