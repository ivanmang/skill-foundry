# ops-transformer Case Corpus Plan

> Source: [ops-transformer-benchmark.md](../benchmarks/ops-transformer-benchmark.md)  
> Upstream: [cann/ops-transformer](https://gitcode.com/cann/ops-transformer) — `attention/`, `ffn/`, `moe/`, `gmm/` (excludes `mc2/`)  
> **Canonical catalog:** [cases.yaml](./cases.yaml)

---

## 1. Goals

Unified case catalog for **attention** and **FFN/MoE/GMM** with two golden tracks:

| Track | Role | Consumer |
|-------|------|----------|
| **A — `torch_npu`** | Run real `aclnn*` ops on Ascend; dump `.bin` gold | Device correctness, regression |
| **B — Semantic Python** | Step-by-step math from ops-transformer host/tests | Agent input for CUDA / AscendC / PTO |

Per-case deliverables (later): `cases/<case_id>/` with `gen_inputs.py`, `run_torch_npu.py`, `golden_semantic.py`, `compare.py`, `manifest.json`.

---

## 2. Directory layout

```text
attention-cases/
├── PLAN.md
├── INDEX.md
├── cases.yaml              # unified: attention + ffn_moe (corpus field)
├── ops/                    # attention op variant docs
└── cases/                  # (future) per-case scripts

ffn-moe-cases/
├── ops/                    # MoE router / GMM / FFN variant docs
├── cases.yaml              # deprecated mirror — use attention-cases/cases.yaml
└── INDEX.md
```

**Case ID convention:**

- Attention: `<opShort>_<phase>_<layout>_<dtype>_B{b}_S{s}_...`
- MoE/FFN: `moe_*`, `gmm_*`, `ffn_*` with `tokens`, `num_experts`, `topk`

---

## 3. Case tiers

| Tier | Purpose | Count (cases.yaml) |
|------|---------|-------------------|
| **T0** | Smoke — all op families; **MoE router dtypes** (bf16/fp16/int8), normType, GMM dtypes | 42 |
| **T1** | Reference — prefill/decode/long-context + MoE 8K×256×top8 | 44 |
| **T2** | Matrix sweeps — attention W0/W1 + MoE normType/topk/experts | 60 |
| **T3** | Regression seeds | 16 |
| **Total** | | **162** (124 attention + 38 ffn_moe) |

**Corpus field:** `corpus: attention` | `corpus: ffn_moe` on every row.

---

## 4. Wave prioritization (implementation order)

| Wave | Domain | Op families |
|------|--------|-------------|
| **W0** | Attention | `flash_attention_score`, `flash_attn`, `fused_infer_attention_score` |
| **W1** | Attention | `flash_attention_score_grad` |
| **W2** | Attention | `sparse_flash_attention`, `block_sparse_attention` |
| **W3** | Attention | `mla_prolog`, `mla_preprocess` |
| **W4** | Attention | `prompt_flash_attention`, PageAttention gather/scatter |
| **W5** | Attention | NSA, Lightning, Rain/Floyd, specialized |
| **LR** | Linear recurrent | `chunk_gated_delta_rule`, `recurrent_gated_delta_rule`, causal conv, Qwen GDN |
| **W6** | FFN/MoE/GMM | Router → permute → GMM → finalize/unpermute; fused `ffn` |

**Excluded:** `mc2/` collective (all_gather, moe_distribute_*, matmul_all_reduce, …).

### W6 local MoE pipeline (single node)

```text
moe_gating_top_k → moe_init_routing → moe_token_permute
    → grouped_matmul[_swiglu_quant] → moe_finalize_routing → moe_token_unpermute
```

Fused alternative: `aclnnFFN` with `expertTokens`.

### T0 MoE smoke requirements (W6)

| Case type | Examples in cases.yaml |
|-----------|------------------------|
| Router bf16 softmax | `moe_gating_topk_bf16_*` |
| Router **fp16** | `moe_gating_topk_fp16_*` |
| Router **sigmoid** normType | `moe_gating_sigmoid_*` |
| Router **v2** softmax+topk | `moe_gating_topk_softmax_v2_*` |
| Routing **int8** quant | `moe_init_routing_quant_int8_*` |
| GMM bf16 / **fp16** / swiglu quant | `gmm_*`, `gmm_fp16_*`, `gmm_swiglu_quant_*` |
| Permute / unpermute / finalize | `moe_token_permute_*`, … |
| Fused FFN dense + MoE | `ffn_dense_*`, `ffn_moe_*` |

---

## 5. Track A — `torch_npu` oracle

- Clone `~/projects/ops-transformer`; CANN `set_env.sh`; `torch_npu`.
- MoE docs: [../ffn-moe-cases/ops/INDEX.md](../ffn-moe-cases/ops/INDEX.md).
- Attention docs: [ops/INDEX.md](./ops/INDEX.md).

---

## 6. Track B — Semantic Python

Same extraction workflow per `op_dir`; MoE steps: gating softmax/sigmoid → topk → permute → grouped matmul → finalize.

---

## 7. Phased timeline

| Phase | Deliverables |
|-------|----------------|
| P0 | T0 reviewed; scaffold W0 + **W6 router dtype** smokes |
| P1 | `run_torch_npu.py` for W0, W1, W6 gating+GMM |
| P2 | `golden_semantic.py` per wave |
| P3 | Agent manifests |
| P4 | T2/T3 expansion |

---

## 8. Related docs

- [ops-transformer-benchmark.md](../benchmarks/ops-transformer-benchmark.md)
- [ops-transformer-linear-recurrent.md](../benchmarks/ops-transformer-linear-recurrent.md)
- [ops/qwen_gdn_vllm_oracle.md](./ops/qwen_gdn_vllm_oracle.md)
- [../ffn-moe-cases/PLAN.md](../ffn-moe-cases/PLAN.md) — scope notes (mc2 excluded)
