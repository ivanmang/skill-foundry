# Qwen GDN linear attention — vLLM-Ascend reference & oracle testing

> Production reference: [vllm_ascend/ops/gdn.py](https://github.com/vllm-project/vllm-ascend/blob/main/vllm_ascend/ops/gdn.py) (`AscendGatedDeltaNetAttention`)  
> CANN ops: `~/projects/ops-transformer/attention/{chunk,recurrent}_gated_delta_rule/`  
> Related: [gated_delta_rule.md](./gated_delta_rule.md), [causal_conv1d.md](./causal_conv1d.md), [benchmarks/ops-transformer-linear-recurrent.md](../../benchmarks/ops-transformer-linear-recurrent.md)

This is the **Qwen3 / Gated Delta Net (GDN)** path on Ascend — **not** softmax FA. Use this doc to choose **oracle tier** and which **NPU op(s)** to call for gold generation.

---

## 1. End-to-end layer (what vLLM runs)

```text
hidden_states
  ├─ in_proj_qkvz / in_proj_ba / in_proj_z  (or split in_proj)     [PyTorch linear — CPU/GPU ref OK]
  ├─ fused_qkvzba_split_reshape_cat (optional, GQA interleaved)   [Triton — vllm_ascend]
  │
  ├─ torch.ops.vllm.qwen_gdn_attention_core(…)  OR  gdn_attention_core (v0.20.2)
  │     └─ _forward_core():
  │           ① causal conv on mixed_qkv
  │           ② rearrange → Q, K, V
  │           ③ fused gating → g, β
  │           ④ L2-norm Q, K
  │           ⑤ GDR: chunk (prefill) OR recurrent (decode/spec)
  │
  ├─ norm(core_attn_out, z)   (RMSNorm + gate)
  └─ out_proj
```

**Case corpus mapping:** treat as **multi-kernel pipeline** (`layout_kind: op_specific`), not a single `aclnn*` call.

---

## 2. NPU ops used in `gdn.py` (oracle checklist)

| Step | vLLM-Ascend API | Built-in CANN `aclnn*`? | ops-transformer dir | Notes |
|------|-----------------|-------------------------|---------------------|--------|
| Causal conv (prefill) | `torch.ops._C_ascend.npu_causal_conv1d_custom` `run_mode=0` | Partial — `fused_causal_conv1d` family | `attention/fused_causal_conv1d` | vLLM uses **custom** op + host `query_start_loc`, `cache_indices`, `initial_state_mode` |
| Causal conv (decode/spec) | `npu_causal_conv1d_custom` `run_mode=1` | Same | same | ACL graph capture updates host tuples |
| Causal conv (PCP>1 prefill) | `causal_conv1d_fn` (Triton) | — | — | Multi-card prefill fallback |
| Gating | `torch.ops._C_ascend.npu_fused_gdn_gating(A_log, a, b, dt_bias)` | **No** separate aclnn in inventory | — | Produces `g`, `beta` for GDR |
| L2 norm Q/K | `l2norm_fwd` (vLLM FLA) | — | — | Applied before GDR in vLLM |
| GDR **prefill** | `chunk_gated_delta_rule(...)` (Triton, `vllm_ascend.ops.triton.fla.chunk`) | `aclnnChunkGatedDeltaRule` | `chunk_gated_delta_rule` | vLLM passes `prebuilt_meta=get_non_spec_chunked_prefill_meta(attn_metadata)` — may tie to CANN tiling |
| GDR **decode** | `torch.ops._C_ascend.npu_recurrent_gated_delta_rule` | `aclnnRecurrentGatedDeltaRule` exists but **vLLM uses custom AscendC op** | `recurrent_gated_delta_rule` | Comment in gdn.py L647–650: custom op for dtype/state (e.g. FP32 state) |

**Important:** Qwen production decode gold **must not** assume `aclnnRecurrentGatedDeltaRule` ≡ `npu_recurrent_gated_delta_rule` without a parity case. Run both against **semantic Python** and document max diff.

---

## 3. Oracle tiers (recommended)

| Tier | Oracle source | Use when |
|------|---------------|----------|
| **O0 — Semantic** | Pure PyTorch/Python GDR + conv + gating formulas in [gated_delta_rule.md](./gated_delta_rule.md) | Agent input, cross-backend (CUDA/PTO/AscendC), aclnn vs custom parity |
| **O1 — CANN aclnn** | `aclnnChunkGatedDeltaRule` / `aclnnRecurrentGatedDeltaRule` via `torch_npu` | Testing **ops-transformer** kernels in isolation (no vLLM) |
| **O2 — vLLM custom bundle** | Eager `_forward_core` with `_C_ascend.npu_*` ops | **Qwen on Ascend production parity** |
| **O3 — Full layer** | vLLM `AscendGatedDeltaNetAttention.forward` incl. projections + norm | End-to-end one layer vs HF reference |

### Compare matrix (what to diff)

| A vs B | Expected |
|--------|----------|
| O0 vs O1 | Small drift if `innerPrecise` / dtype differ |
| O0 vs O2 | Should be tight if semantic matches vLLM gating+conv+GDR |
| O1 vs O2 | May **differ** on decode (custom RGDR) and prefill (Triton chunk vs aclnn) |
| O2 vs O3 | Only proj/norm outside core |

---

## 4. How to run oracle tests (by scenario)

### 4.1 Scenario A — Single CANN op (simplest `torch_npu`)

**Prefill chunk GDR only** (no conv, no vLLM gating):

```python
# After preparing q, k, v, beta, initialState, actualSeqLengths, scaleValue
import torch_npu
# torch_npu.npu_chunk_gated_delta_rule(...)  # bind per CANN Python API name in torch_npu
# See aclnnChunkGatedDeltaRule in ops-transformer docs/examples
```

**Inputs:** directly from `aclnnChunkGatedDeltaRuleGetWorkspaceSize` tensor list in  
`~/projects/ops-transformer/attention/chunk_gated_delta_rule/docs/aclnnChunkGatedDeltaRule.md`.

**Gold write:** `out.bin`, `finalState.bin` + `case_meta.json`.

**SOC:** A2/A3 only for chunk (A5 ❌ per product table).

---

### 4.2 Scenario B — Qwen decode step (vLLM op combination)

Minimal **combination** matching `gdn.py` §2.1 decode (`num_decodes > 0`):

| Order | Op | torch API |
|-------|-----|-----------|
| 1 | Causal conv update | `torch.ops._C_ascend.npu_causal_conv1d_custom(..., run_mode=1)` |
| 2 | Split Q,K,V | `rearrange_mixed_qkv` (PyTorch view) |
| 3 | Gating | `torch.ops._C_ascend.npu_fused_gdn_gating(A_log, a, b, dt_bias)` |
| 4 | L2 norm | `l2norm_fwd(q)`, `l2norm_fwd(k)` |
| 5 | Recurrent GDR | `torch.ops._C_ascend.npu_recurrent_gated_delta_rule(...)` |

**Oracle for step 5:** prefer **O0 semantic** or **O2** (re-run step 1–5 in eager mode without ACL graph).

**Do not use** `aclnnRecurrentGatedDeltaRule` alone as gold for this scenario unless **O1 vs O2 parity** case passes.

**Host args (from gdn.py):**

- `query_start_loc_opt`, `cache_indices_opt` — `get_causal_conv1d_update_host_args`
- `actual_seq_lengths`, `ssm_state_indices`, `num_accepted_tokens` (spec only)

---

### 4.3 Scenario C — Qwen prefill (vLLM op combination)

| Order | Op | torch API |
|-------|-----|-----------|
| 1 | Causal conv prefill | `npu_causal_conv1d_custom(..., run_mode=0)` + host args from `get_non_spec_causal_conv1d_host_args` |
| 2 | Gating | `npu_fused_gdn_gating` |
| 3 | L2 norm | `l2norm_fwd` |
| 4 | Chunk GDR | `chunk_gated_delta_rule(..., prebuilt_meta=..., use_qk_l2norm_in_kernel=True)` |

**Oracle options:**

- **O0:** semantic chunk GDR + semantic conv (CPU).
- **O1:** replace step 4 with `aclnnChunkGatedDeltaRule` only if tensors are rewound to aclnn layout (no `prebuilt_meta`).
- **O2:** run full `chunk_gated_delta_rule` Triton path as gold (needs vllm-ascend installed).

**PCP > 1:** conv uses Triton `causal_conv1d_fn` instead of `npu_causal_conv1d_custom` — separate case row.

---

### 4.4 Scenario D — Speculative decode branch

Extra path when `spec_sequence_masks is not None`:

- Conv: `get_spec_causal_conv1d_update_host_args` + `num_accepted_tokens`
- GDR: `npu_recurrent_gated_delta_rule` with `num_accepted_tokens` + `spec_state_indices_tensor`

**Case row:** `variant_tags: [qwen_gdn, spec_decode]` — host padding via `_pad_conv1d_host_args_to_capture` for ACL graph.

---

## 5. `torch_npu` / CANN vs custom — decision table

| Component | For ops-transformer CI gold | For Qwen vLLM parity gold |
|-----------|----------------------------|---------------------------|
| Conv | `fused_causal_conv1d` aclnn **or** custom if testing vLLM | **`npu_causal_conv1d_custom`** |
| Gating | Semantic only (no aclnn) | **`npu_fused_gdn_gating`** |
| GDR prefill | **`aclnnChunkGatedDeltaRule`** | **Triton `chunk_gated_delta_rule`** (+ meta) |
| GDR decode | **`aclnnRecurrentGatedDeltaRule`** (isolated) | **`npu_recurrent_gated_delta_rule`** (production) |
| Projections | N/A | PyTorch `linear` (bf16/fp16) |

---

## 6. Suggested `cases.yaml` rows (Qwen GDN)

| case_id | Scenario | Oracle tier | Ops |
|---------|----------|-------------|-----|
| `qwen_gdn_cann_chunk_T128` | A | O1 | aclnn chunk only |
| `qwen_gdn_cann_recurrent_B4_S1` | A decode | O1 | aclnn recurrent only |
| `qwen_gdn_vllm_decode_combo` | B | O0 vs O2 | custom bundle |
| `qwen_gdn_vllm_prefill_combo` | C | O0 vs O2 | conv+custom+gating+chunk |
| `qwen_gdn_parity_cann_vs_custom_decode` | B | O1 vs O2 | tolerance study |

Add `reference_impl: vllm_ascend/ops/gdn.py#L68` on each row.

---

## 7. Semantic golden pipeline (O0) — step list for agents

Copy into `golden_semantic/qwen_gdn.py`:

1. `step_in_proj` — optional for full layer  
2. `step_causal_conv1d` — depthwise causal conv + SiLU  
3. `step_split_qkv` — mixed_qkv → Q, K, V  
4. `step_fused_gdn_gating` — A_log, a, b, dt_bias → g, β (match `npu_fused_gdn_gating` math from vLLM)  
5. `step_l2norm_qk` — per-head L2 normalize  
6. `step_chunk_gated_delta_rule` OR `step_recurrent_gated_delta_rule`  
7. `step_rmsnorm_gate` — norm(out, z)  
8. `step_out_proj`  

Steps 2–6 are the **core** matching `_forward_core`.

---

## 8. Environment for O2/O3

```bash
# vllm-ascend custom ops (npu_recurrent_gated_delta_rule, npu_causal_conv1d_custom, ...)
export ASCEND_CUSTOM_OPP_PATH=<vllm-ascend built custom opp path>

# CANN for O1
source /usr/local/Ascend/.../set_env.sh
```

---

## 9. References

| Resource | URL / path |
|----------|------------|
| vLLM-Ascend GDN | https://github.com/vllm-project/vllm-ascend/blob/main/vllm_ascend/ops/gdn.py |
| CANN chunk GDR | `~/projects/ops-transformer/attention/chunk_gated_delta_rule/docs/` |
| CANN recurrent GDR | `~/projects/ops-transformer/attention/recurrent_gated_delta_rule/docs/` |
| cases (GDR smoke) | [cases.yaml](../cases.yaml) — `cgdr_*`, `rgdr_*` |
