# Fused FFN ops

**Source:** `~/projects/ops-transformer/ffn/`

| op_dir | ACLNN | Compute |
|--------|-------|---------|
| `ffn` | `aclnnFFN`, `aclnnFFNV2`, `aclnnFFNV3` | Fused two-layer MLP; with `expertTokens` → MoE FFN |
| `swin_transformer_ln_qkv` | Swin block piece | LN + QKV for Swin |
| `swin_transformer_ln_qkv_quant` | quant | Quant Swin QKV |
| `swin_attention_ffn` | — | Swin FFN block |
| `ffn_worker_scheduler` | `aclnnInplaceFfnWorkerScheduler` | Worker scheduling (infra) |
| `ffn_worker_batching` | — | Batching helper |

## FFN math (non-quant)

\[
y = (x W_1 + b_1) \xrightarrow{\text{activation}} \cdot W_2 + b_2
\]

**MoE mode:** `expertTokens` int array — token counts per expert; same formula per expert group inside one kernel.

## Variants

| variant_id | Description |
|------------|-------------|
| FFN-V001 | Dense FFN T=512, H=4096, I=14336, GELU |
| FFN-V002 | MoE FFN E=8 via expertTokens |
| FFN-V003 | quant deqScale path |
| FFN-V004 | FFNV3 + antiquant |

## cases.yaml

`ffn_dense_*`, `ffn_moe_*` rows.
