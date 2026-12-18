# ops-transformer: Linear / Recurrent / SSM Attention Variants

> Clone: `~/projects/ops-transformer` (master, June 2026)  
> Parent catalog: [ops-transformer-benchmark.md](./ops-transformer-benchmark.md)

---

## Summary

| Category | In `attention/` (production) | In `experimental/mamba/` | Named “linear attention”? |
|----------|------------------------------|---------------------------|---------------------------|
| **Gated Delta Rule (linear attn)** | `chunk_gated_delta_rule`, `recurrent_gated_delta_rule` | — | **Yes** (documented in op README) |
| **Mamba / SSM** | `fused_causal_conv1d*` only (conv piece) | `mamba2_*` (full Mamba2 prefill) | Via SSM, not `linear_attention` op |
| **Softmax attention (not linear)** | FA, FIA, sparse, NSA, lightning, … | — | No |
| **Incremental softmax decode** | `incre_flash_attention` (IFA V2–V4) | — | No (still softmax FA) |

There is **no** op directory named `linear_attention`, `mamba`, or `selective_scan` under production `attention/`.

---

## 1. Production: Gated Delta Rule (= linear attention mechanism)

CANN docs state GDR/RGDR are **also used as a linear attention mechanism** ([arXiv:2412.06464](https://arxiv.org/abs/2412.06464)).

| op_dir | ACLNN API | Phase | Compute |
|--------|-----------|-------|---------|
| `chunk_gated_delta_rule` | `aclnnChunkGatedDeltaRule` | Prefill / long seq | Chunk-parallel state update; outputs all \(o_t\) + \(S_L\) |
| `recurrent_gated_delta_rule` | `aclnnRecurrentGatedDeltaRule` | Decode / var step | Recurrent step; state \(S_t\) from \(S_{t-1}\), q,k,v, \(\alpha\), \(\beta\) |

**State update (conceptual):**

\[
S_t = \alpha_t S_{t-1}(\cdots) + \beta_t v_t k_t^\top,\quad o_t = S_t q_t \cdot \text{scale}
\]

**Inputs:** `query`, `key`, `value`, `beta`, `initialState`, optional `gOptional`, `actualSeqLengths`, `scaleValue`.  
**Outputs:** `out`, `finalState`.

**SOC (from README):**

| Op | A2/A3 | A5 |
|----|-------|-----|
| chunk_gated_delta_rule | ✅ | ❌ |
| recurrent_gated_delta_rule | ✅ | ✅ |

**Case corpus:** [attention-cases/ops/gated_delta_rule.md](../attention-cases/ops/gated_delta_rule.md)

---

## 2. Production: Causal Conv1d (Mamba building block only)

| op_dir | Role |
|--------|------|
| `fused_causal_conv1d` | Fused causal depthwise conv + activation |
| `inplace_fused_causal_conv1d` | In-place variant |
| `masked_causal_conv1d` / `_backward` | Masked conv |

Does **not** implement selective scan or full Mamba layer.

**Case corpus:** [attention-cases/ops/causal_conv1d.md](../attention-cases/ops/causal_conv1d.md)

---

## 3. Experimental: Mamba2 (full SSM prefill)

Path: `experimental/mamba/`

| op_dir | Role |
|--------|------|
| `mamba2_causal_conv1d` | Conv + SiLU (Nemotron-H) |
| `mamba2_chunk_cumsum` | Chunk cumulative sum for SSM |
| `mamba2_chunk_state` | Intra-chunk state |
| `mamba2_chunk_state_passing` | Inter-chunk state + inter-attn-like mix |
| `mamba2_chunk_scan` | **Selective scan** |
| `mamba2_rmsnormgated` | RMSNorm + gate |

Torch entry: `torch.ops.npu_ops_transformer_ext.mamba2_*` (extension build required).

**Not in** standard CANN `attention/` install — treat as **experimental benchmark tier E0**.

---

## 4. Not linear: `incre_flash_attention`

| op_dir | ACLNN | Note |
|--------|-------|------|
| `incre_flash_attention` | `aclnnIncreFlashAttention` V1–V4 | **Incremental FlashAttention** decode; softmax-based |

Present in clone but missing from earlier `npu_skills` attention inventory — add to FA/decode benchmark group.

---

## 5. Not linear: “Lightning” in repo name

`lightning_indexer*` = **top-k KV token selection** for sparse softmax attention, not linear attention.

---

## 6. Comparison table (research names → ops-transformer)

| Research | ops-transformer mapping |
|----------|-------------------------|
| Linear attention / GDR | `chunk_*` / `recurrent_gated_delta_rule` |
| RWKV WKV | Closest: gated delta family |
| Mamba-2 | `experimental/mamba/mamba2_*` + prod `fused_causal_conv1d` |
| RetNet / Performers / cosformer | **Not found** in tree |
| Sliding-window softmax | `sparseMode=3` on FA ops |
| Sparse softmax | `sparse_flash_attention`, NSA, lightning |

---

## 7. Qwen GDN on Ascend (vLLM-Ascend)

Production path is **not** one `aclnn*` call. See **[attention-cases/ops/qwen_gdn_vllm_oracle.md](../attention-cases/ops/qwen_gdn_vllm_oracle.md)**:

| Phase | vLLM op | CANN aclnn (isolated test) |
|-------|---------|----------------------------|
| Conv | `npu_causal_conv1d_custom` | `fused_causal_conv1d` (related) |
| Gating | `npu_fused_gdn_gating` | — (semantic only) |
| Prefill GDR | Triton `chunk_gated_delta_rule` + meta | `aclnnChunkGatedDeltaRule` |
| Decode GDR | `npu_recurrent_gated_delta_rule` (**custom**) | `aclnnRecurrentGatedDeltaRule` (parity TBD) |

Reference: [gdn.py L68+](https://github.com/vllm-project/vllm-ascend/blob/main/vllm_ascend/ops/gdn.py#L68).

---

## 8. Recommended benchmark tiers (linear/recurrent)

| Tier | Cases |
|------|-------|
| LR-T0 | chunk GDR smoke L=128; recurrent RGDR smoke S=1 |
| LR-T1 | chunk L=4K; recurrent decode B=32; causal conv1d smoke |
| LR-E0 | experimental mamba2_chunk_scan + causal_conv1d chain (manual build) |

---

## 9. Source paths (clone)

```text
~/projects/ops-transformer/
├── attention/chunk_gated_delta_rule/
├── attention/recurrent_gated_delta_rule/
├── attention/fused_causal_conv1d/
├── attention/incre_flash_attention/
└── experimental/mamba/
```
