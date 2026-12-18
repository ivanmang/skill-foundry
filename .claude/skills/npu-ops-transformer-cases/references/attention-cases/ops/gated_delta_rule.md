# Gated Delta Rule (linear attention)

| op_dir | ACLNN | layout_kind |
|--------|-------|-------------|
| `chunk_gated_delta_rule` | `aclnnChunkGatedDeltaRule` | op_specific (state matrix) |
| `recurrent_gated_delta_rule` | `aclnnRecurrentGatedDeltaRule` | op_specific |

**Source:** `~/projects/ops-transformer/attention/{chunk,recurrent}_gated_delta_rule/`  
**Paper:** [Gated Delta Networks (2412.06464)](https://arxiv.org/abs/2412.06464)  
**CANN states:** used as **linear attention mechanism** (not softmax FA).

## Compute difference from FlashAttention

| | FlashAttention | Gated Delta Rule |
|--|----------------|------------------|
| Complexity | \(O(S^2)\) scores | \(O(S)\) recurrence on state \(S \in \mathbb{R}^{D_v \times D_k}\) |
| Core op | softmax\((QK^\top)V\) | state update + \(o_t = S_t q_t\) |
| `sparseMode` | ✅ | ❌ (N/A) |

## chunk_gated_delta_rule (prefill)

**Variant:** parallel over sequence chunks; all timesteps’ outputs + final state.

| Option | Role |
|--------|------|
| scaleValue | \(1/\sqrt{d_k}\) style scaling on \(q\) |
| actualSeqLengths | Varlen batches |
| gOptional | Optional gate tensor (see op README) |
| initialState | \(S_0\) |

| variant_id | Use |
|------------|-----|
| CGDR-V001 | L=128 smoke |
| CGDR-V002 | L=4096 prefill |
| CGDR-V003 | varlen 2 segments |

**SOC:** A2/A3 ✅, A5 ❌ (per product table in README).

## recurrent_gated_delta_rule (decode)

**Variant:** one or few timesteps; updates state recurrently.

| Option | Role |
|--------|------|
| Variable step | “变步长” recurrent (per API) |
| \(\alpha_t\), \(\alpha_{kt}\), \(\beta_t\) | Decay / gating |

| variant_id | Use |
|------------|-----|
| RGDR-V001 | S=1 decode |
| RGDR-V002 | B=32 multi-seq decode |

**SOC:** A2/A3 ✅, A5 ✅.

## Semantic golden steps

1. `step_init_state` — \(S_0\)  
2. `step_gated_delta_update` — apply GDR formula for step/chunk  
3. `step_emit_output` — \(o_t = S_t q_t \cdot scale\)  
4. `step_final_state` — export \(S_L\)  

## Qwen / vLLM-Ascend (production stack)

Real Qwen GDN on Ascend uses **several ops in sequence**, not a single `aclnn*`:

- `npu_causal_conv1d_custom` → `npu_fused_gdn_gating` → `l2norm_fwd` → `chunk_gated_delta_rule` (prefill) or `npu_recurrent_gated_delta_rule` (decode, **custom** AscendC, not guaranteed equal to `aclnnRecurrentGatedDeltaRule`).

Full oracle tiers and op matrix: **[qwen_gdn_vllm_oracle.md](./qwen_gdn_vllm_oracle.md)** (reference: [vllm_ascend/ops/gdn.py](https://github.com/vllm-project/vllm-ascend/blob/main/vllm_ascend/ops/gdn.py#L68)).

## cases.yaml

T0: `cgdr_*`, `rgdr_*` (CANN-isolated aclnn gold).  
Qwen combo cases: see **§6** in [qwen_gdn_vllm_oracle.md](./qwen_gdn_vllm_oracle.md).
