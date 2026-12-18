# Shared FFN / MoE / GMM options

## normType (gating)

| Value | Name | Compute |
|-------|------|---------|
| 0 | Softmax | softmax(logits) → top-k |
| 1 | Sigmoid | sigmoid gating |
| 2 | Softplus | softplus (A5 / some ops) |

## MoE routing outputs

| Tensor | Meaning |
|--------|---------|
| expert_ids | Top-k expert index per token |
| expert_weights / scales | Router weights |
| expanded_row_idx | Token rows after init_routing |
| routing_map | Explicit [tokens, experts] mask |

## GMM (grouped matmul)

| Concept | Meaning |
|---------|---------|
| group_list | Per-expert token counts or offsets into M dimension |
| weight | Stacked expert weights `[E, K, N]` or NZ layout |
| split_item | How M is split across experts |

## FFN activation

| activation | Formula branch |
|------------|------------------|
| 0 / gelu | GELU |
| 1 / relu | ReLU |
| swiglu | `silu(xW1) ⊙ (xV)` fused in GMM+SwiGLU ops |

## Quantization (common)

| Option | Role |
|--------|------|
| deqScale1/2 | Per-tensor dequant |
| antiquantScale/Offset | Pseudo-quant |
| quant grouped matmul | INT8/FP8 expert GEMM |
