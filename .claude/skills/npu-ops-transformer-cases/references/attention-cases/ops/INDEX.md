# Op option & compute-variant docs

Each file defines **what the op computes**, **which options apply**, and a **variant catalog** (`*-V001`, …).  
Shared enums (`sparseMode`, layouts, quant): [OPTIONS_SHARED.md](./OPTIONS_SHARED.md), [OPTIONS_QUANT.md](./OPTIONS_QUANT.md).

New op: copy [_TEMPLATE.md](./_TEMPLATE.md).

## op_dir → doc

| op_dir | Doc | layout_kind |
|--------|-----|-------------|
| `flash_attention_score` | [flash_attention_score.md](./flash_attention_score.md) | standard_4d, varlen |
| `flash_attention_score_grad` | [flash_attention_score_grad.md](./flash_attention_score_grad.md) | standard_4d |
| `flash_attn` | [flash_attn.md](./flash_attn.md) | standard_4d |
| `fused_infer_attention_score` | [fused_infer_attention_score.md](./fused_infer_attention_score.md) | standard_4d, page_attention |
| `sparse_flash_attention` | [sparse_flash_attention.md](./sparse_flash_attention.md) | standard_4d |
| `sparse_flash_attention_grad` | [sparse_flash_attention.md](./sparse_flash_attention.md) | standard_4d |
| `block_sparse_attention` | [block_sparse_attention.md](./block_sparse_attention.md) | standard_4d |
| `block_sparse_attention_grad` | [block_sparse_attention.md](./block_sparse_attention.md) | standard_4d |
| `mla_prolog` | [mla_prolog.md](./mla_prolog.md) | **op_specific** |
| `mla_preprocess` | [mla_preprocess.md](./mla_preprocess.md) | **op_specific** |
| `prompt_flash_attention` | [prompt_flash_attention.md](./prompt_flash_attention.md) | standard_4d |
| `gather_pa_kv_cache` | [page_attention.md](./page_attention.md) | page_attention |
| `scatter_pa_kv_cache` | [page_attention.md](./page_attention.md) | page_attention |
| `nsa_compress` | [nsa.md](./nsa.md) | op_specific |
| `nsa_selected_attention_infer` | [nsa.md](./nsa.md) | op_specific |
| `nsa_compress_attention_infer` | [nsa.md](./nsa.md) | op_specific |
| `lightning_indexer` | [lightning_indexer.md](./lightning_indexer.md) | standard_4d |
| `quant_lightning_indexer` | [lightning_indexer.md](./lightning_indexer.md) | standard_4d |
| `dense_lightning_indexer_softmax_lse` | [lightning_indexer.md](./lightning_indexer.md) | standard_4d |
| `attention_update` | [incremental_attention.md](./incremental_attention.md) | standard_4d |
| `ring_attention_update` | [incremental_attention.md](./incremental_attention.md) | standard_4d |
| `rain_fusion_attention` | [specialized_attention.md](./specialized_attention.md) | standard_4d |
| `fused_floyd_attention` | [specialized_attention.md](./specialized_attention.md) | standard_4d |
| `sparse_flash_mla` | [specialized_attention.md](./specialized_attention.md) | op_specific |
| `kv_quant_sparse_flash_attention` | [specialized_attention.md](./specialized_attention.md) | standard_4d |
| `chunk_gated_delta_rule` | [gated_delta_rule.md](./gated_delta_rule.md) | op_specific (linear attn) |
| **Qwen GDN (vLLM stack)** | [qwen_gdn_vllm_oracle.md](./qwen_gdn_vllm_oracle.md) | multi-op combo + oracle tiers O0–O3 |
| `recurrent_gated_delta_rule` | [gated_delta_rule.md](./gated_delta_rule.md) | op_specific (linear attn) |
| `fused_causal_conv1d` | [causal_conv1d.md](./causal_conv1d.md) | op_specific |
| `incre_flash_attention` | [flash_attention_score.md](./flash_attention_score.md) | page_attention / decode (softmax) |

**Linear / SSM survey:** [ops-transformer-linear-recurrent.md](../../benchmarks/ops-transformer-linear-recurrent.md)  
**Experimental Mamba2:** `~/projects/ops-transformer/experimental/mamba/`

## How to read `cases.yaml`

| Field | Meaning |
|-------|---------|
| `layout` | Memory format enum when `layout_kind` is standard / PA / TND |
| `layout_kind` | `standard_4d` \| `varlen` \| `page_attention` \| `op_specific` (add on case rows) |
| `op_doc` | Path to this folder’s markdown (add on case rows) |
| `options` | Tuple selecting a row in the op’s **Compute variants** table |
| `variant_id` | (optional) explicit id e.g. `FAS-V002` matching op doc |

## Review order

1. [OPTIONS_SHARED.md](./OPTIONS_SHARED.md) — global enums  
2. W0 op docs (flash_*, fused_infer_*)  
3. MLA / NSA / PA (`op_specific`)  
4. Cross-check [cases.yaml](../cases.yaml) T0 → T1  
