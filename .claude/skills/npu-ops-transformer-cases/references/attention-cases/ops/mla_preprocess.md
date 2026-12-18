# `mla_preprocess`

| Field | Value |
|-------|-------|
| **phase** | inference preprocessing |
| **layout_kind** | **`op_specific`** |
| **tensor contract** | `mla_preprocess_v1` |
| **Source** | `attention/mla_preprocess/` |

## What this op computes

**Newer MLA preprocess path** (vs prolog): **RmsNormQuant** + downsample with **W^DQKV** — produces compressed KV representation for downstream MLA attention.

Not standard flash attention; no `sparseMode`.

## Options

| Option | Role |
|--------|------|
| use_quant | Enables quantScale/dequantScale path |
| smoothScales | SmoothQuant |

## Outputs (semantic names in cases.yaml)

| Output | Role |
|--------|------|
| compressed_kv | Low-rank / compressed KV for attention |

## Compute variants

| variant_id | Description |
|------------|-------------|
| MLAPR-V001 | B=1 S=1 smoke |
| MLAPR-V002 | Quant enabled |

## Semantic steps

1. `step_rmsnorm_quant`  
2. `step_downsample_dqkv`  
3. `step_pack_compressed_kv`  

## cases.yaml

`mla_prep_fwd_*`, `mla_prep_quant_*`, T3 `mla_regr_*`  
