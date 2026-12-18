# MoE finalize routing

Combines per-expert FFN outputs back to per-token hidden.

| op_dir | Compute |
|--------|---------|
| `moe_finalize_routing` | `expandedX`, scales, bias → combined output |
| `moe_finalize_routing_v2` | v2: expandedX + x1 + x2 + scales×(expandedX+bias) |
| `moe_finalize_routing_v2_grad` | backward |

## Variant

| variant_id | Description |
|------------|-------------|
| FIN-V001 | Standard finalize after GMM |
| FIN-V002 | v2 residual branches |

**Pipeline position:** after `grouped_matmul*` expert compute, before/next to `moe_token_unpermute` depending on framework.
