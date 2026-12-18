# `flash_attention_score_grad`

| Field | Value |
|-------|-------|
| **aclnn API** | `aclnnFlashAttentionScoreGrad` |
| **phase** | backward |
| **layout_kind** | `standard_4d`, `varlen` |
| **Source** | `attention/flash_attention_score_grad/` |

## What this op computes

Backward pass for FlashAttention: given forward saved stats (softmax max/sum or LSE) and upstream `dO`, compute **dQ, dK, dV**.

Must match forward variant: same `sparseMode`, layout, GQA grouping, `innerPrecise`.

## Options

Inherits forward options from linked forward call:

| Option | Applies |
|--------|---------|
| sparseMode | ✅ (mask defines which score paths get gradient) |
| innerPrecise | ✅ |
| numKeyValueHeads | ✅ |
| layout | ✅ |
| actualSeqLengths | ✅ (TND) |

## Outputs

| Output | Shape |
|--------|-------|
| dQ | same as Q |
| dK | same as K (after GQA reduce) |
| dV | same as V |

## Compute variants

| variant_id | Description |
|------------|-------------|
| FASG-V001 | Causal backward, BSND |
| FASG-V002 | GQA backward |
| FASG-V003 | TND varlen backward |

## Semantic golden steps

1. Reconstruct forward context (or load saved softmax stats)  
2. `step_grad_softmax` — dScores from dO, V  
3. `step_grad_pv` — dP, dV  
4. `step_grad_qk` — dQ, dK with mask zeroing  
5. GQA: reduce dK across broadcast groups  

## cases.yaml

T0: `fas_grad_bsnd_bf16_B1_S64_H4_Kv4_D64_sparse1`  
T1/T2/T3: grad at S512/S2048, GQA, BNSD  
