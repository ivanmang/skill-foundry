# `fused_infer_attention_score`

| Field | Value |
|-------|-------|
| **aclnn API** | `aclnnFusedInferAttentionScore` |
| **phase** | forward (inference) |
| **layout_kind** | `standard_4d`, `page_attention`, `varlen` |
| **Source** | `attention/fused_infer_attention_score/` |

## What this op computes

**Inference-optimized FlashAttention** — fused QK → softmax → PV with KV cache / paged cache / quant paths. One ACLNN op with **versioned** feature sets (V1…V9).

## Version axis (`fia_version`)

| Version | Typical new capabilities (per benchmark inventory) |
|---------|-----------------------------------------------------|
| V1 | Baseline infer FA, cache decode |
| V2–V4 | Mask/PSE/layout extensions |
| V5+ | **A5:** FP8, INT4/FP4 quant paths |
| V6–V8 | Further mask/quant/layout |
| V9 | HIFLOAT8, latest mask support |

**Rule:** each `cases.yaml` row with `fia_version: N` is a distinct **compute variant** — do not assume V1 options work on V9 without checking op README.

## Layouts

| Layout | Use |
|--------|-----|
| BSND | Prefill or non-PA decode |
| PA_BSND | PageAttention decode (block tables) |
| TND | Variable-length prefill (if supported on version) |

## Options

| Option | Inference role |
|--------|----------------|
| useCacheDecode | ✅ **Decode:** attend with cached K/V; usually S=1 |
| sparseMode | ✅ Prefill masks (causal, window, …) |
| numKeyValueHeads | ✅ GQA decode |
| quant scales | ✅ INT8/FP8/INT4 per [OPTIONS_QUANT.md](./OPTIONS_QUANT.md) |
| innerPrecise | ✅ if exposed |
| pseType | version-dependent |

## Compute variants (catalog)

| variant_id | Description | Key fields |
|------------|-------------|------------|
| FIA-V001 | Decode GQA + PA | PA_BSND, B=128, S=1, Kv8, useCacheDecode |
| FIA-V002 | Decode GQA no PA | BSND, useCacheDecode |
| FIA-V003 | Prefill causal | BSND, S>1, sparseMode=1 |
| FIA-V010 | FP8 decode (A5) | fia_version≥5, float8_e4m3fn |
| FIA-V011 | INT8 decode | int8 + dequantScale |
| FIA-V012 | INT4 decode (A5) | fia_version≥6, int4 |
| FIA-V020 | HIFLOAT8 (A5) | fia_version=9 |
| FIA-V030 | Batch decode sweep | B ∈ {16,64,128} |

## Semantic golden steps (decode + cache)

1. `step_load_kv_cache` — gather K/V from cache tensors (PA or dense)  
2. `step_append_new_kv` — write new token K/V  
3. `step_qk_matmul` — Q @ K^T (all cached positions + current)  
4. `step_apply_mask` — causal on cache positions if needed  
5. `step_online_softmax` + `step_pv`  
6. Optional `step_quant` before/after matmul  

## cases.yaml

T0: small decode GQA; T1: B128 decode BF16/FP8/INT8; T2: batch + fia_version sweeps  
