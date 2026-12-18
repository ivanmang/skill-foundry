# `mla_prolog`

| Field | Value |
|-------|-------|
| **phase** | inference preprocessing |
| **layout_kind** | **`op_specific`** |
| **Source** | `attention/mla_prolog/` (v2/v3: separate dirs) |
| **tensor contract** | `mla_prolog_v1` (below — refine from README) |

## What this op computes

**MLA prolog** prepares low-rank Q/K/V representations for Multi-Latent Attention (DeepSeek-style), **not** a single Q@K^T softmax.

### Pipeline (4 paths)

| Step | Compute | Typical inputs |
|------|---------|----------------|
| S1 | RmsNorm + downsample | hidden, W^DQ, norm weight |
| S2 | Upsample | W^UQ, W^UK |
| S3 | RoPE | W^QR, cos/sin |
| S4 | Cache write | W^DKV, W^KR → kv_cache, kr_cache |

Outputs feed a separate attention kernel (e.g. compressed KV attention).

## Why there is no `BSND` layout here

`layout: op_specific` in cases.yaml means:

- Do **not** use [OPTIONS_SHARED.md](./OPTIONS_SHARED.md) layout table for Q/K/V.
- Shapes in cases.yaml (`batch`, `seq`, `num_heads`, `head_dim`) are **size hints only** until `tensor_contract` is filled from ops-transformer.

## Options (MLA-specific)

| Option | Type | Compute variant |
|--------|------|-----------------|
| cacheMode | int | **0** = default cache write; **1** = alternate write-back / skip (confirm v3 README) |
| dequantScale / quantScale | tensor | Quantized downsample/upsample |
| smoothScales | tensor | SmoothQuant |
| neoxStyle / rope attrs | if exposed | RoPE variant in S3 |

## Tensor contract (draft — verify in op_host)

| Tensor | Role | Shape hint |
|--------|------|------------|
| hidden_states | input | `(B, S, hidden)` |
| w_dq, w_uq, w_uk, w_qr, w_dkv, w_kr | weights | per model |
| kv_cache, kr_cache | in/out cache | model-specific ranks |
| q_nope, q_rope | outputs | split Q for MLA attention |

> **Action:** After cloning ops-transformer, replace this table with exact names/dtypes from `op_host/*_def.cpp`.

## Compute variants

| variant_id | Description |
|------------|-------------|
| MLAP-V001 | Single token decode B=1 S=1 |
| MLAP-V002 | Batch decode B=128 |
| MLAP-V003 | cacheMode=1 |
| MLAP-V004 | Quant scales enabled |

## Semantic golden steps

1. `step_rmsnorm`  
2. `step_downsample_wq_wkv`  
3. `step_upsample_q`  
4. `step_rope_q`  
5. `step_write_cache`  

## Related ops

- `mla_prolog_v2`, `mla_prolog_v3` — version bumps; `cacheMode` in v3  
- `mla_preprocess` — different entry (RmsNormQuant + W^DQKV)  

## cases.yaml

All MLA rows: `layout_kind: op_specific`, `tensor_contract_ref: ops/mla_prolog.md`  
