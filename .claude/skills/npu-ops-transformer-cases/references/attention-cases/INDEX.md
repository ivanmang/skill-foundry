# ops-transformer Case Corpus

Unified catalog for **attention**, **FFN**, **MoE**, and **GMM** (single-node; no `mc2` collective).

| File | Description |
|------|-------------|
| [PLAN.md](./PLAN.md) | Plan, waves **W0–W6** + **LR**, dual golden tracks |
| [cases.yaml](./cases.yaml) | **Canonical** tiered cases (162 total) |
| [ops/](./ops/) | Attention op variant docs |
| [ops/qwen_gdn_vllm_oracle.md](./ops/qwen_gdn_vllm_oracle.md) | Qwen GDN oracle tiers |
| [../ffn-moe-cases/ops/](../ffn-moe-cases/ops/) | MoE router / GMM / FFN docs |

## Corpus split (`cases.yaml`)

| corpus | Count | wave |
|--------|-------|------|
| `attention` | 124 | W0–W5, LR |
| `ffn_moe` | 38 | W6 |

## Tier summary

| Tier | Total | T0 highlights |
|------|-------|----------------|
| T0 | 42 | Attention families + **MoE router bf16/fp16/int8**, sigmoid, topk_v2, GMM fp16, permute, FFN |
| T1 | 44 | Prefill/decode refs + MoE 8192×256×top8 |
| T2 | 60 | FA/FIA sweeps + MoE normType/topk/experts |
| T3 | 16 | Multi-axis regression |

## Review workflow

1. Filter T0: `corpus: ffn_moe` for W6 MoE smoke (router dtype coverage).
2. Approve attention T0 (`corpus: attention`) separately if needed.
3. Scaffold `cases/<id>/` per approved row.

## Related

- [ops-transformer-benchmark.md](../benchmarks/ops-transformer-benchmark.md)
- [ops-transformer-linear-recurrent.md](../benchmarks/ops-transformer-linear-recurrent.md)
