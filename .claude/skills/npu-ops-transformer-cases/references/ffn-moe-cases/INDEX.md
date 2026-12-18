# FFN + MoE + GMM — op docs (cases merged upstream)

**Canonical `cases.yaml`:** [../attention-cases/cases.yaml](../attention-cases/cases.yaml)  
Filter: `corpus: ffn_moe`, `wave: W6`.

This folder keeps **op documentation** only; case rows live in the unified catalog.

| File | Description |
|------|-------------|
| [PLAN.md](./PLAN.md) | Scope (no `mc2`), W6 pipeline |
| [ops/INDEX.md](./ops/INDEX.md) | Router, GMM, FFN variant catalogs |
| [cases.yaml](./cases.yaml) | **Deprecated mirror** — do not edit; use attention-cases |

## T0 MoE smoke (in unified catalog)

- Router: bf16 softmax, **fp16**, **sigmoid** normType, **softmax_v2**
- Routing: **int8** quant (`moe_init_routing_quant`)
- GMM: bf16, **fp16**, swiglu quant
- Permute, unpermute, finalize, fused FFN
