# Shared Attention Options (CANN / ops-transformer)

Canonical definitions for options reused across multiple ops.  
Per-op docs in this folder list **which** of these apply and **compute variants** each combination implies.

> Source: [ops-transformer-benchmark.md](../../benchmarks/ops-transformer-benchmark.md)  
> Verify against cloned `ops-transformer/attention/<op_dir>/` README and `op_host` before golden implementation.

---

## Layout kinds (how to read `layout` in cases.yaml)

| `layout_kind` | `layout` value | Meaning |
|---------------|----------------|---------|
| `standard_4d` | `BSND`, `BNSD`, `BSH`, `SBH` | Q/K/V (or hidden) use documented 4D/3D attention layouts |
| `varlen` | `TND` | Packed tokens; requires `actualSeqLengths` / `useSeqlens` |
| `page_attention` | `PA_BSND` | PageAttention KV cache block tables + BSND-shaped tensors |
| `op_specific` | *(see op doc)* | Not a global layout enum — tensor contract defined per op |

---

## `inputLayout` / layout enum (standard attention)

| Layout | Tensor shape (conceptual) | Compute note |
|--------|---------------------------|--------------|
| **BSND** | `(B, S, N, D)` | Default training/inference; head dim innermost in seq slice |
| **BNSD** | `(B, N, S, D)` | Heads outside seq; affects cube tiling and stride |
| **BSH** | `(B, S, H)` with `H = N×D` | Flattened heads; kernel unpacks to per-head math |
| **SBH** | `(S, B, H)` | Seq-major batch; same math, different GM stride |
| **TND** | `(T_total, N, D)` | Variable-length batching; segment boundaries from `actualSeqLengths` |
| **PA_BSND** | `(B, S, N, D)` + cache metadata | Logical shape as BSND; physical KV in paged blocks |

**Variant axis:** same math, different memory traversal → golden must reshape to a canonical `(B,N,S,S)` or online-softmax tile order before compare.

---

## `sparseMode` — mask / sparsity pattern

Controls **which positions in the attention score matrix** participate before softmax (unless op uses explicit dense `attn_mask` only).

| Value | Name | Compute variant |
|-------|------|-----------------|
| **0** | Dense | All `(i,j)` allowed (no structural mask); may still use `useAttentionMask` + dense tensor |
| **1** | Causal | `j ≤ i` (decoder / autoregressive prefill) |
| **2** | Prefix sparse | Prefix region + local window pattern (prefix-LM style) |
| **3** | Sliding window | Band mask: `\|i-j\| ≤ window`; window from `preTokens`, `nextTokens` |
| **4** | Block causal | Causal at block granularity (block size from op tiling) |
| **5** | Custom | Pattern from user indices/offsets — used with `sparse_flash_attention` |
| **6** | Outer chunk | Attention partitioned by outer chunks along seq |

**Golden rule:** implement mask application as a separate step `step_apply_mask(scores, sparseMode, …)`; masked positions → `-inf` (or large negative) before softmax.

---

## `pseType` — positional shift encoding order

Applies **positional shift encoding (PSE)** to scores or intermediate tensors (op-specific).

| Value | Compute variant |
|-------|-----------------|
| **0** | Mul then add |
| **1** | Add then mul |
| **2** | Type 2 (see op README) |
| **3** | Type 3 (see op README) |

Only on ops that expose PSE (core FA, FIA on supported versions).

---

## `innerPrecise`

| Value | Compute variant |
|-------|-----------------|
| **true** | QK matmul / softmax accumulation in **FP32** (or wider inner), cast to output dtype |
| **false** | Accumulate in output dtype (fp16/bf16) |

Affects numeric tolerance vs PyTorch reference.

---

## GQA / MQA

| Option | Role |
|--------|------|
| `num_heads` | Query head count `N_q` |
| `num_kv_heads` / `numKeyValueHeads` | KV head count `N_kv`; if `N_kv < N_q`, repeat KV heads: `N_q / N_kv` groups |

**Compute variant:** K/V broadcast across query head groups before attention scores.

---

## Sequence / cache (inference)

| Option | Compute variant |
|--------|-----------------|
| `useCacheDecode` | Single new token attends over cached K/V (+ current); `S=1` typical |
| `useSeqlens` | Enable variable-length (with TND) |
| `actualSeqLengths` | Per-batch segment lengths in TND packing |
| `preTokens` / `nextTokens` | Sliding-window reach backward/forward |
| `useAttentionMask` | Add explicit dense mask tensor |
| `attMaskType` / `attMaskShape` | Dense mask format |

---

## Dropout (training)

| Option | Compute variant |
|--------|-----------------|
| `keepProb` | Attention dropout after softmax; `keepProb=1` → no dropout |
| `seed` | RNG seed for reproducible gold |

---

## RoPE (when fused in FA / prompt FA)

| Option | Compute variant |
|--------|-----------------|
| `neoxStyle` | Interleaved cos/sin pairs vs GPT-J half-split |
| `scaleBase` / `scaleSeq` | YaRN/NTK-style length scaling |
| `rotaryMode` / `keepDim` | Application mode and dim retention |

---

## Quantization (when enabled)

| Option | Compute variant |
|--------|-----------------|
| `dequantScale` / `quantScale` | Per-tensor or per-channel rescale before/after matmul |
| `smoothScales` | SmoothQuant-style scales (MLA) |
| `quant` (case yaml) | Hint: `per_tensor` INT8, FP8, etc. |

See [OPTIONS_QUANT.md](./OPTIONS_QUANT.md) for dtype × op matrix.

---

## How options combine into a “compute variant”

A **compute variant** is a unique tuple:

```text
(op_dir, phase, layout_kind, dtype, sparseMode, innerPrecise, pseType,
 num_heads, num_kv_heads, useCacheDecode, quant_mode, fia_version, …)
```

Documented per op in `ops/<op_dir>.md` as a table of **supported** tuples.  
`cases.yaml` rows should reference `variant_tags` that map to rows in that table.
