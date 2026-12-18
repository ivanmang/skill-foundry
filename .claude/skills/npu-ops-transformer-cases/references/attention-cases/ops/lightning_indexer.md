# Lightning indexer ops

Token **selection** for sparse/long attention — scores KV positions and picks top-k.

| op_dir | In cases.yaml | layout_kind |
|--------|---------------|-------------|
| `lightning_indexer` | T0 | standard_4d |
| `quant_lightning_indexer` | T1 | standard_4d + quant |
| `dense_lightning_indexer_softmax_lse` | T3 | standard_4d |

**Source:** `attention/lightning_indexer*`, `quant_lightning_indexer*`, `dense_lightning_indexer_softmax_lse`

## What these ops compute

| Op | Compute |
|----|---------|
| **lightning_indexer** | Score each KV position; output **top-k indices** (+ scores) |
| **quant_lightning_indexer** | Same with **INT8** quantized scores |
| **dense_lightning_indexer_softmax_lse** | Dense softmax over scores + **log-sum-exp (LSE)** for training stability |

**Not** full attention output O — downstream sparse FA uses indices.

## Options

| Option | Type | Variant |
|--------|------|---------|
| topk | int | Number of selected tokens per query/group |
| dtype | fp16/bf16/int8 | Quant path for quant_* op |

No `sparseMode` — sparsity is output **index list**, not mask enum.

## Compute variants

| variant_id | Description |
|------------|-------------|
| LIX-V001 | topk=8, S=128 |
| LIX-V002 | topk=32, S=4096 quant |
| LIX-V003 | dense + LSE S=1024 |

## Semantic steps (indexer)

1. `step_score_kv` — dot-product or learned scorer  
2. `step_topk_select` — indices + scores  
3. (dense LSE) `step_softmax_lse` — full distribution stats  

## cases.yaml

`lidx_fwd_*`, `quant_lidx_*`, `lidx_regr_dense_softmax_lse_*`  
