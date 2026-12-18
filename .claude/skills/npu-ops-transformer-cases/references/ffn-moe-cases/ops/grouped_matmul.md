# Grouped MatMul (GMM) — MoE expert compute

**Source:** `~/projects/ops-transformer/gmm/`

Expert-parallel GEMM: one launch over **groups** (experts) with variable M per group.

## Op inventory

| op_dir | ACLNN | Compute variant |
|--------|-------|-----------------|
| `grouped_matmul` | `aclnnGroupedMatmul` V1–V5 | Base grouped GEMM |
| `grouped_matmul_add` | `aclnnGroupedMatmulAdd` | GEMM + bias add |
| `grouped_matmul_finalize_routing` | `aclnnGroupedMatmulFinalizeRouting` V1–V3 | GMM + fuse finalize |
| `grouped_matmul_swiglu_quant` | `aclnnGroupedMatmulSwigluQuant` | SwiGLU + quant expert MLP |
| `grouped_matmul_swiglu_quant_v2` | V2 | Weight NZ layouts |
| `quant_grouped_matmul_dequant` | dequant weights | INT8/FP8 weights |
| `quant_grouped_matmul_inplace_add` | inplace add | Accum into output |

## Core math (per expert e)

\[
Y_e = X_e W_e \quad (\text{optional: } + b,\ \text{SwiGLU},\ \text{quant scale})
\]

`group_list` defines token ranges per expert.

## Options / axes

| Axis | Values |
|------|--------|
| dtype | fp16, bf16, int8, fp8 |
| weight layout | ND, NZ (WeightNz APIs) |
| fusion | +SwiGLU, +finalize_routing |
| split_item | M split policy (op attr) |

## Variant catalog

| variant_id | Description |
|------------|-------------|
| GMM-V001 | E=8, T=1024, hidden=4096, bf16 |
| GMM-V002 | E=256, topK routing → effective E groups |
| GMM-V003 | SwiGLU quant |
| GMM-V004 | GMM + finalize_routing fused |
| GMM-V005 | quant dequant NZ weights |

## Relation to `ffn/ffn`

`aclnnFFN` with `expertTokens` is **fused MoE-FFN** on one node; GMM is **explicit** expert matmul used in disaggregated MoE stacks (router → permute → GMM → unpermute).
