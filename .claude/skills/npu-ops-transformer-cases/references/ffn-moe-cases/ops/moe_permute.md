# MoE permute / unpermute (local)

Reorders token tensors by expert — **single-device** data movement (no `mc2` HCCL).

| op_dir | Phase | Compute |
|--------|-------|---------|
| `moe_token_permute` | fwd | tokens → expert-sorted layout |
| `moe_token_unpermute` | fwd | restore + apply router weights |
| `moe_token_permute_grad` / `moe_token_unpermute_grad` | bwd | Gradients |

**With routing map (local, explicit):**

| op_dir | Extra input |
|--------|-------------|
| `moe_token_permute_with_routing_map` | routing_map tensor |
| `moe_token_unpermute_with_routing_map` | routing_map |

**Expert parallel (multi-rank layout, not in T0):**

`moe_token_permute_with_ep*` — document in T2; may pair with EP runtime but kernel is still “permute”.

## Variants

| variant_id | Description |
|------------|-------------|
| PERM-V001 | permute T=512, E=8 |
| PERM-V002 | unpermute + probs combine |
| PERM-V003 | routing_map variant |
