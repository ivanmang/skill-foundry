# `flash_attn`

| Field | Value |
|-------|-------|
| **aclnn API** | `aclnnFlashAttn` |
| **phase** | forward |
| **layout_kind** | `standard_4d` |
| **Source** | `attention/flash_attn/` |

## What this op computes

**Unified FlashAttention entry** — same family as `flash_attention_score` but single ACLNN surface (newer integration path). Math: online softmax attention with same mask/layout/GQA options.

## Difference vs `flash_attention_score`

| Aspect | flash_attention_score | flash_attn |
|--------|----------------------|------------|
| API age | Training FA canonical | Unified entry |
| Parity | — | T3 case `fatn_fas_parity_*` expects bit-close outputs for same tuple |

## Options

Same shared set as [flash_attention_score.md](./flash_attention_score.md) — confirm per version in op README.

## Compute variants

Mirror FAS variants **FAS-V00x** with prefix **FATN-V00x**.

## cases.yaml

T0: `fatn_fwd_bsnd_bf16_B1_S128_H4_Kv4_D64_sparse1`  
T1: `fatn_prefill_bsnd_bf16_B1_S4096_H32_Kv32_D128_sparse1`  
T3: parity vs `fas_seq512_*`  
