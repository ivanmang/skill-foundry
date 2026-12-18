# Specialized attention ops (in corpus)

Ops with **non-standard** FA graphs — one section each.

---

## `rain_fusion_attention`

| layout_kind | standard_4d |
| **Compute** | “Rain” fused attention — vendor-specific fusion pattern (Rain attention architecture). Treat as FA-class with extra fusion constraints. |
| **Options** | sparseMode, layout as FA — confirm README |
| **cases** | `rain_fa_fwd_*` |

---

## `fused_floyd_attention`

| layout_kind | standard_4d |
| **Compute** | **Floyd attention** — nested/recurrent attention structure (Floyd sequence model), fused into one kernel. |
| **Grad** | `fused_floyd_attention_grad` (not in cases.yaml yet) |
| **cases** | `floyd_fwd_*` |

---

## `sparse_flash_mla`

| layout_kind | standard_4d + MLA tensors |
| **Compute** | Sparse FA on **MLA-compressed** Q/K/V (after prolog/preprocess). |
| **Options** | sparse pattern + MLA cache state |
| **cases** | `sfmla_fwd_*` |

---

## `kv_quant_sparse_flash_attention`

| layout_kind | standard_4d |
| **Compute** | [sparse_flash_attention.md](./sparse_flash_attention.md) + **KV quantized** (INT8) with dequant in matmul. |
| **Options** | `quant_kv: int8` in cases.yaml |
| **cases** | `kvq_sfa_fwd_*` |

---

## `mixed_quant_sparse_flash_mla`

Not in cases.yaml yet — mixed quant + sparse MLA; add doc when cases added.

---

## `sparse_flash_attention_grad`

Backward for sparse FA — mirror SFA forward options.

**cases:** `sfa_grad_*` (T1)

---

## Quick variant index

| op_dir | variant axis |
|--------|----------------|
| rain_fusion_attention | fusion pattern |
| fused_floyd_attention | floyd recurrence depth / blocks |
| sparse_flash_mla | MLA + sparse index |
| kv_quant_sparse_flash_attention | sparse + KV INT8 |
