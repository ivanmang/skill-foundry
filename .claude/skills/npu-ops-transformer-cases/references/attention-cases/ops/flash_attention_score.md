# `flash_attention_score`

| Field | Value |
|-------|-------|
| **aclnn API** | `aclnnFlashAttentionScore` |
| **phase** | forward (training) |
| **layout_kind** | `standard_4d`, `varlen` |
| **Source** | `attention/flash_attention_score/` |

## What this op computes

**FlashAttention forward (training):** tiled attention with **online softmax** (streaming max/sum) to avoid materializing full \(S\times S\) scores.

\[
\text{scores} = \frac{Q K^\top}{\sqrt{d}}, \quad \text{mask}, \quad P=\text{softmax}(\text{scores}), \quad O = P V
\]

Optional: dropout on \(P\), PSE on scores, RoPE on Q/K (if passed/fused per API).

## Layouts (`inputLayout`)

| Layout | Applies | Variant |
|--------|---------|---------|
| BSND | ✅ primary | `(B,S,N,D)` Q,K,V |
| BNSD | ✅ | `(B,N,S,D)` |
| BSH / SBH | ✅ | `(B,S,N·D)` flattened heads |
| TND | ✅ with seqlens | packed `(T,N,D)` + `actualSeqLengths` |
| PA_BSND | ❌ | use FIA or PA ops for paged decode |

## Options

| Option | Applies | Definition |
|--------|---------|------------|
| [sparseMode](./OPTIONS_SHARED.md#sparsemode--mask--sparsity-pattern) | ✅ | Structural mask before softmax |
| [innerPrecise](./OPTIONS_SHARED.md#innerprecise) | ✅ | FP32 inner accum vs output dtype |
| [pseType](./OPTIONS_SHARED.md#psetype--positional-shift-encoding-order) | ✅ | PSE apply order |
| scaleValue | ✅ | Override \(1/\sqrt{d}\); default \(1/\sqrt{\text{head\_dim}}\) |
| numKeyValueHeads | ✅ | GQA: \(N_{kv} < N_q\) |
| useAttentionMask | ✅ | Extra dense mask tensor |
| keepProb / seed | ✅ | Attention dropout (training) |
| preTokens / nextTokens | ✅ | Required for sparseMode=3 sliding window |
| actualSeqLengths / useSeqlens | ✅ | TND segments |
| numVirtualTokens / virtualTokensOffset | optional | Prefix tuning |
| attMaskType / attMaskShape | optional | Dense mask layout |
| RoPE attrs | optional | If API exposes fused RoPE |

## Outputs (typical — confirm in op_host)

| Output | Purpose |
|--------|---------|
| O | Attention output, same layout as Q |
| softmax_max / softmax_sum | Online softmax stats for backward |

## Compute variants (catalog)

| variant_id | Description | Key options |
|------------|-------------|-------------|
| FAS-V001 | Dense prefill | `sparseMode=0`, BSND, bf16, innerPrecise=true |
| FAS-V002 | Causal training | `sparseMode=1`, BSND |
| FAS-V003 | Prefix sparse | `sparseMode=2` |
| FAS-V004 | Sliding window | `sparseMode=3`, preTokens/nextTokens set |
| FAS-V005 | Block causal | `sparseMode=4` |
| FAS-V006 | Outer chunk | `sparseMode=6` |
| FAS-V010 | GQA | `num_kv_heads < num_heads` |
| FAS-V020 | TND varlen | `layout=TND`, useSeqlens, actualSeqLengths |
| FAS-V030 | Layout sweep | BSND vs BNSD vs BSH (same math, stride variant) |
| FAS-V040 | innerPrecise off | fp16/bf16 accum throughout |
| FAS-V050 | Dropout | keepProb < 1, fixed seed |
| FAS-V060 | PSE | pseType 0–3 |

## Semantic golden steps

1. `layout_to_bsnd` — canonical layout  
2. `step_qk_matmul` — scale, GQA broadcast K/V  
3. `step_apply_mask` — sparseMode + optional dense mask  
4. `step_apply_pse` — if pseType enabled  
5. `step_online_softmax` — streaming max/sum, produce P  
6. `step_dropout` — if keepProb < 1  
7. `step_pv` — O = P @ V  
8. `layout_from_bsnd` — write O in requested layout  

## cases.yaml

T0: `fas_fwd_bsnd_bf16_B1_S128_H4_Kv4_D64_sparse0`  
T1: prefill 4K, long TND 32K, GQA, PSE, dropout, …  
T2: seq/layout/sparseMode/dtype/head sweeps  
