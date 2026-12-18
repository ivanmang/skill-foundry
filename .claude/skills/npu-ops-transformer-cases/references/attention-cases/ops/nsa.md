# NSA ops (Native Sparse Attention)

Family doc for ops in cases.yaml. Each sub-op has a distinct compute graph.

| op_dir | Phase | layout_kind |
|--------|-------|-------------|
| `nsa_compress` | forward | op_specific |
| `nsa_compress_attention_infer` | inference | standard_4d / op_specific |
| `nsa_selected_attention_infer` | inference | standard_4d |

**Source:** `attention/nsa_*`  
**HW:** Full NSA feature set biased to **A5** (see benchmark appendix).

---

## `nsa_compress`

**Compute:** Compress sequence/KV representation for sparse attention (learned or fixed compression — confirm kernel).

| variant_id | Description |
|------------|-------------|
| NSA-C-V001 | B=1 S=64 smoke |

**Options:** compression ratio / stride attrs in op_host (TBD).

---

## `nsa_compress_attention_infer`

**Compute:** Compression + attention in one inference fused path.

| variant_id | Description |
|------------|-------------|
| NSA-CA-V001 | S=2048 regression |

---

## `nsa_selected_attention_infer`

**Compute:** Attention only on **selected** token subsets (after indexer/compressor).

| variant_id | Description |
|------------|-------------|
| NSA-SA-V001 | S=512 selected pattern |

**Options:** selection indices / top-k (TBD from README).

---

## Shared semantic note

NSA variants are **not** controlled by `sparseMode` alone — sparsity comes from compression/selection metadata.

## cases.yaml

T0: `nsa_compress_fwd_*`; T1: `nsa_sel_attn_infer_*`; T3: `nsa_regr_compress_attn_infer_*`  
