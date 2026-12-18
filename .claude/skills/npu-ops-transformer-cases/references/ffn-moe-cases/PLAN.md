# FFN + MoE + GMM Case Corpus (local / no HCCL)

> Clone: `~/projects/ops-transformer`  
> **In scope:** `ffn/`, `moe/`, `gmm/`  
> **Out of scope:** `mc2/` (matmul+allreduce, moe_distribute_*, alltoall, …)

**Canonical `cases.yaml`:** [../attention-cases/cases.yaml](../attention-cases/cases.yaml) — filter `corpus: ffn_moe`, `wave: W6`.  
Local [cases.yaml](./cases.yaml) is a deprecated mirror.

Same dual-track gold plan as [attention-cases](../attention-cases/PLAN.md):

- **Track A:** `torch_npu` / `aclnn*` on device  
- **Track B:** semantic Python (router softmax, grouped matmul, SwiGLU FFN)

## Groups

| Group | Directory | Role |
|-------|-----------|------|
| **Router** | `moe/moe_gating_*`, `moe_init_routing*`, `moe_fused_topk`, `moe_re_routing` | Expert scores, top-k, token→expert maps |
| **Permute (local)** | `moe_token_permute*`, `moe_token_unpermute*` (no `_ep`, no `_routing_map` in T0) | Sort tokens by expert on **single device** |
| **Finalize** | `moe_finalize_routing*` | Weighted combine expert outputs |
| **GMM** | `gmm/grouped_matmul*` | Expert-grouped GEMMs (MoE FFN body) |
| **FFN fuse** | `ffn/ffn` (V1–V3), `swin_*` | Fused MLP / MoE-FFN on one node |

## EP / routing_map / mc2

| Path | Include in this corpus? |
|------|-------------------------|
| `moe_*_with_ep*` | Optional T2 — layout for expert parallel **without** assuming HCCL in gold |
| `moe_*_with_routing_map*` | T1 — explicit routing tensor |
| `mc2/*` | **Excluded** — use separate `mc2-cases/` later |

## Layout

```text
ffn-moe-cases/
├── PLAN.md
├── INDEX.md
├── cases.yaml
└── ops/
    ├── INDEX.md
    ├── OPTIONS_SHARED.md
    ├── moe_router.md
    ├── moe_permute.md
    ├── moe_finalize.md
    ├── grouped_matmul.md
    └── ffn_fused.md
```
