# FFN / MoE / GMM op docs

| Group | Doc | op_dirs |
|-------|-----|---------|
| Router | [moe_router.md](./moe_router.md) | gating, init_routing, fused_topk, re_routing, compute_expert_tokens |
| Permute | [moe_permute.md](./moe_permute.md) | token_permute/unpermute (+ grad) |
| Finalize | [moe_finalize.md](./moe_finalize.md) | finalize_routing v1/v2 |
| GMM | [grouped_matmul.md](./grouped_matmul.md) | grouped_matmul*, quant*, swiglu* |
| FFN | [ffn_fused.md](./ffn_fused.md) | ffn, swin_*, ffn_worker_* |

**Excluded:** `~/projects/ops-transformer/mc2/` (39 ops) — collective communication.

Shared enums: [OPTIONS_SHARED.md](./OPTIONS_SHARED.md).
