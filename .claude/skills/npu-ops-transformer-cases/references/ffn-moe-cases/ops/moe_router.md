# MoE router ops (no collective)

**Source:** `~/projects/ops-transformer/moe/`

## Op inventory

| op_dir | ACLNN (typical) | Compute variant |
|--------|-----------------|-----------------|
| `moe_gating_top_k` | `aclnnMoeGatingTopK` | logits → normType → top-k expert ids + weights |
| `moe_gating_top_k_softmax` | — | Fused softmax + top-k |
| `moe_gating_top_k_softmax_v2` | — | V2 + `finished` mask, `k` |
| `moe_gating_top_k_backward` | — | Grad w.r.t. logits |
| `moe_init_routing` | `aclnnMoeInitRouting` | Sort/expand tokens by expert assignment |
| `moe_init_routing_v2` / `v3` | versioned | Routing table v2/v3 |
| `moe_init_routing_quant` / `_v2` | quant | INT8/quant routing |
| `moe_fused_topk` | — | Fused gating + partial combine |
| `moe_re_routing` | — | Dynamic expert reassignment |
| `moe_compute_expert_tokens` | — | Per-expert token counts (binary search) |

## Router compute pipeline (local)

```text
hidden [T, H] → gating → topk (expert_ids, weights)
              → init_routing → expanded tokens + row indices
```

## Options

| Option | Applies | Variant |
|--------|---------|---------|
| normType | gating | 0=softmax, 1=sigmoid, 2=softplus |
| k / topK | all | experts per token |
| bias | gating | additive bias |
| groupCount, kGroup | grouped top-k | expert groups |
| eps | gating | numerical stability |
| finished | v2 | mask finished rows |

## Variant catalog

| variant_id | Description |
|------------|-------------|
| RTR-V001 | T=1024, E=8, topK=2, softmax |
| RTR-V002 | T=8192, E=256, topK=8 (benchmark ref) |
| RTR-V003 | sigmoid normType |
| RTR-V004 | init_routing_v3 + quant |

## cases.yaml

`moe_gating_*`, `moe_init_routing_*` rows.
