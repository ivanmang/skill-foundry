# ops-transformer Benchmark: Attention & MoE Kernels

> Source: [cann/ops-transformer](https://gitcode.com/cann/ops-transformer) — `master` branch
> Captured: June 2026
> Target HW: Ascend 910B (A2A3) / Ascend 950 (A5)

---

## Table of Contents

1. [Attention Ops Inventory](#1-attention-ops-inventory)
2. [MoE Ops Inventory](#2-moe-ops-inventory)
3. [Feature & Options Matrix](#3-feature--options-matrix)
4. [Data Types & Quantization](#4-data-types--quantization)
5. [Layout Support](#5-layout-support)
6. [Mask Modes](#6-mask-modes)
7. [Benchmark Methodology](#7-benchmark-methodology)
8. [Quick Reference](#8-quick-reference)

---

## 1. Attention Ops Inventory

### 1.1 Core Flash Attention

| Op Directory | ACLNN API | Phase | Description |
|---|---|---|---|
| `flash_attention_score` | `aclnnFlashAttentionScore` | Forward | Standard FlashAttention (training) |
| `flash_attention_score_grad` | `aclnnFlashAttentionScoreGrad` | Backward | FA backward pass |
| `flash_attn` | `aclnnFlashAttn` | Forward | Unified FlashAttention entry |
| `fused_infer_attention_score` | `aclnnFusedInferAttentionScore` | Inference | Optimized inference FA |

**Version chain:** `FusedInferAttentionScore` → V2 → V3 → V4 → V5 → V6 → V7 → V8 → V9
Each version adds features (new mask modes, quantization, PSE types, layout support).

### 1.2 Sparse & Block-Sparse Attention

| Op Directory | Phase | Description |
|---|---|---|
| `sparse_flash_attention` | Forward | Sparse FlashAttention (training) |
| `sparse_flash_attention_grad` | Backward | Sparse FA backward |
| `sparse_flash_mla` | Forward | Sparse Multi-Latent Attention |
| `sparse_flash_mla_grad` | Backward | Sparse MLA backward |
| `block_sparse_attention` | Forward | Block-sparse attention (supports BNSD/TND, A5+BSND) |
| `block_sparse_attention_grad` | Backward | Block-sparse backward |
| `kv_quant_sparse_flash_attention` | Forward | KV-quantized sparse FA |
| `mixed_quant_sparse_flash_mla` | Forward | Mixed-quant sparse MLA |

### 1.3 MLA (Multi-Latent Attention) Preprocessing

| Op Directory | Phase | Description |
|---|---|---|
| `mla_prolog` | Inference | MLA pre-processing (V1) — RmsNorm, downsample, upsample, ROPE, cache |
| `mla_prolog_v2` | Inference | MLA prolog V2 |
| `mla_prolog_v3` | Inference | MLA prolog V3 — supports `cacheMode` flag for cache write-back control |
| `mla_preprocess` | Inference | New MLA preprocess — RmsNormQuant + downsample(W^DQKV) |
| `mla_preprocess_v2` | Inference | MLA preprocess V2 |

**MLA Prolog 4-path pipeline:**
1. RmsNorm + downsample (W^DQ)
2. Upsample (W^UQ, W^UK)
3. ROPE (W^QR)
4. Cache (W^DKV, W^KR)

**MLA features:** quantization (`dequantScale`/`quantScale`), `smoothScales`, `cacheMode`, INT4/FP8 support.

### 1.4 NSA (Native Sparse Attention)

| Op Directory | Phase | Description |
|---|---|---|
| `nsa_compress` | Forward | NSA compression |
| `nsa_compress_grad` | Backward | NSA compression backward |
| `nsa_compress_attention` | Forward | NSA compress + attention |
| `nsa_compress_attention_infer` | Inference | NSA compress + attention (inference) |
| `nsa_compress_with_cache` | Inference | NSA with KV cache |
| `nsa_selected_attention` | Forward | NSA selected attention |
| `nsa_selected_attention_grad` | Backward | NSA selected backward |
| `nsa_selected_attention_infer` | Inference | NSA selected (inference) |

### 1.5 Lightning Attention / Token Selection

| Op Directory | Phase | Description |
|---|---|---|
| `lightning_indexer` | Forward | Select top-k important KV tokens by score |
| `lightning_indexer_grad` | Backward | Lightning indexer backward |
| `lightning_indexer_v2` | Forward | V2 — updated metadata format |
| `lightning_indexer_v2_metadata` | — | V2 metadata definitions |
| `quant_lightning_indexer` | Forward | Quantized version (INT8) |
| `quant_lightning_indexer_v2_metadata` | — | Quant V2 metadata |
| `dense_lightning_indexer_softmax_lse` | Forward | Dense softmax + LSE variant |
| `dense_lightning_indexer_grad_kl_loss` | Backward | Dense KL loss backward |
| `sparse_lightning_indexer_grad_kl_loss` | Backward | Sparse KL loss backward |
| `sparse_lightning_indexer_kl_loss_grad` | Backward | Sparse KL loss grad |
| `sparse_lightning_indexer_kl_loss_grad_metadata` | — | Metadata |

### 1.6 Prompt Flash Attention

| Op Directory | Phase | Description |
|---|---|---|
| `prompt_flash_attention` | Forward | Prompt-stage flash attention (supports MLA common path) |

### 1.7 Update & Incremental Attention

| Op Directory | Phase | Description |
|---|---|---|
| `attention_update` | Forward | Incremental attention update (online KV update) |
| `ring_attention_update` | Forward | Ring attention update (distributed) |

### 1.8 PageAttention (KV Cache Management)

| Op Directory | Phase | Description |
|---|---|---|
| `gather_pa_kv_cache` | Inference | Gather PageAttention KV cache |
| `scatter_pa_kv_cache` | Inference | Scatter PageAttention KV cache |
| `scatter_pa_cache` | Inference | Scatter PA cache (simplified) |

### 1.9 Rain Fusion Attention

| Op Directory | Phase | Description |
|---|---|---|
| `rain_fusion_attention` | Forward | Rain-style fused attention kernel |

### 1.10 Floyd Attention

| Op Directory | Phase | Description |
|---|---|---|
| `fused_floyd_attention` | Forward | Fused Floyd attention |
| `fused_floyd_attention_grad` | Backward | Floyd attention backward |

### 1.11 Causal Conv1d (related attention path)

| Op Directory | Phase | Description |
|---|---|---|
| `fused_causal_conv1d` | Forward | Fused causal convolution 1D |
| `inplace_fused_causal_conv1d` | Forward | In-place variant |
| `masked_causal_conv1d` | Forward | Masked causal conv1D |
| `masked_causal_conv1d_backward` | Backward | Masked causal conv1D backward |

### 1.12 Gated Delta Rule (RWKV-style)

| Op Directory | Phase | Description |
|---|---|---|
| `chunk_gated_delta_rule` | Forward | Chunk-based gated delta rule |
| `recurrent_gated_delta_rule` | Forward | Recurrent gated delta rule |

### 1.13 Metadata & Infrastructure

| Op Directory | Description |
|---|---|
| `flash_attn_metadata` | FlashAttention metadata structures |
| `attention_worker_combine` | Attention worker combine kernel |
| `attention_worker_scheduler` | Attention worker scheduler (AICPU OpDef-driven) |
| `common` | Shared attention infrastructure |
| `swin_attention_score_quant` | Swin transformer attention score quantization |

---

## 2. MoE Ops Inventory

### 2.1 Gating / Routing

| Op Directory | ACLNN API | Phase | Description |
|---|---|---|---|
| `moe_gating_top_k` | `aclnnMoeGatingTopK` | Forward | Top-K expert selection |
| `moe_gating_top_k_backward` | — | Backward | Gating backward |
| `moe_gating_top_k_softmax` | — | Forward | Softmax + Top-K gating |
| `moe_gating_top_k_softmax_v2` | — | Forward | V2 — k (topK count), finished mask |
| `moe_fused_topk` | — | Forward | Fused TopK (gating + combine) |

### 2.2 Init Routing (Token → Expert)

| Op Directory | Phase | Description |
|---|---|---|
| `moe_init_routing` | Forward | Initialize routing — tokens to experts |
| `moe_init_routing_v2` | Forward | V2 routing |
| `moe_init_routing_v2_grad` | Backward | V2 routing backward |
| `moe_init_routing_v3` | Forward | V3 routing |
| `moe_init_routing_quant` | Forward | Quantized init routing |
| `moe_init_routing_quant_v2` | Forward | Quantized init routing V2 |

### 2.3 Token Permutation (Data Movement)

| Op Directory | Phase | Description |
|---|---|---|
| `moe_token_permute` | Forward | Permute tokens by expert assignment |
| `moe_token_permute_grad` | Backward | Permute backward |
| `moe_token_permute_with_ep` | Forward | Permute with expert parallelism |
| `moe_token_permute_with_ep_grad` | Backward | EP permute backward |
| `moe_token_permute_with_routing_map` | Forward | Permute with explicit routing map |
| `moe_token_permute_with_routing_map_grad` | Backward | Routing map permute backward |
| `moe_token_unpermute` | Forward | Reverse permutation |
| `moe_token_unpermute_grad` | Backward | Unpermute backward |
| `moe_token_unpermute_with_ep` | Forward | Unpermute with EP |
| `moe_token_unpermute_with_ep_grad` | Backward | EP unpermute backward |
| `moe_token_unpermute_with_routing_map` | Forward | Unpermute with routing map |
| `moe_token_unpermute_with_routing_map_grad` | Backward | Routing map unpermute backward |

### 2.4 Finalize Routing (Expert Output → Combined)

| Op Directory | Phase | Description |
|---|---|---|
| `moe_finalize_routing` | Forward | Combine MoE FFN outputs |
| `moe_finalize_routing_v2` | Forward | V2 — expandedX + x1 + x2 + scales×(expandedX+bias) |
| `moe_finalize_routing_v2_grad` | Backward | V2 backward |
| `moe_re_routing` | Forward | Re-routing (dynamic expert reassignment) |

### 2.5 Expert Token Management

| Op Directory | Phase | Description |
|---|---|---|
| `moe_compute_expert_tokens` | — | Binary search: find last row per expert (numExperts ≤ 2048) |

---

## 3. Feature & Options Matrix

### 3.1 Attention — `sparseMode` (Mask Pattern)

| Value | Mode | Description |
|---|---|---|
| `0` | Dense | Full attention, no masking |
| `1` | Causal | Upper-triangular causal mask |
| `2` | Prefix Sparse | Prefix-based sparse pattern |
| `3` | Sliding Window | Sliding window attention |
| `4` | Block Causal | Block-level causal masking |
| `5` | Custom | User-defined sparse pattern |
| `6` | Outer Chunk | Outer-chunk partitioning |

### 3.2 Attention — `pseType` (Positional Shift Encoding)

| Value | Description |
|---|---|
| `0` | PSE type 0 — mul then add order |
| `1` | PSE type 1 — add then mul order |
| `2` | PSE type 2 |
| `3` | PSE type 3 |

Controls the order of multiply/add operations in positional encoding application.

### 3.3 Attention — RoPE Options

| Option | Values | Description |
|---|---|---|
| `rotaryMode` | Various | RoPE application mode |
| `neoxStyle` | bool | NeoX-style RoPE (interleaved pairs) vs GPT-J style |
| `scaleBase` | float | RoPE scaling base |
| `scaleSeq` | float | RoPE scaling sequence length |
| `keepDim` | bool | Keep dimension after rotary |

### 3.4 Attention — Additional Options

| Option | Type | Description |
|---|---|---|
| `useAttentionMask` | bool | Enable attention mask |
| `innerPrecise` | bool | Inner precision mode (FP32 accumulation) |
| `sparseMode` | int | Mask pattern (see above) |
| `pseType` | int | PSE type (see above) |
| `inputLayout` | string | BSH/SBH/BSND/BNSD/TND/PA_BSND |
| `scaleValue` | float | Attention scaling factor |
| `keepProb` | float | Dropout keep probability |
| `numKeyValueHeads` | int | KV heads (for GQA/MQA) |
| `preTokens` | int | Pre-token count |
| `nextTokens` | int | Next token count |
| `actualSeqLengths` | array | Variable-length sequence lengths |
| `numVirtualTokens` | int | Virtual token count (prefix tuning) |
| `virtualTokensOffset` | int | Offset for virtual tokens |
| `attMaskType` | int | Attention mask type |
| `attMaskShape` | string | Mask shape |
| `useSeqlens` | bool | Use sequence lengths |
| `useCacheDecode` | bool | Cache decode mode |
| `dequantScale` | tensor | Dequantization scale |
| `quantScale` | tensor | Quantization scale |
| `smoothScales` | tensor | Smooth quantization scales |
| `cacheMode` | int | MLA cache write-back control |

### 3.5 MoE Gating Options

| Option | Values | Description |
|---|---|---|
| `normType` | `0`=SoftMax, `1`=Sigmoid, `2`=Softplus (950) | Gating normalization |
| `bias` | optional | Gating bias vector |
| `groupCount` | int | Group count for grouped sorting |
| `kGroup` | int | K per group |
| `routedScalingFactor` | float | Scaling factor for routed tokens |
| `eps` | float | Epsilon for numerical stability |
| `k` | int | Top-K number of experts |
| `finished` | mask | Finished row mask (row filled with num_expert) |

### 3.6 MoE Permutation Options

| Option | Description |
|---|---|
| `expertParallel` | Expert parallelism mode |
| `routingMap` | Explicit routing map tensor |
| `expertGroupCount` | Number of expert groups |

---

## 4. Data Types & Quantization

### 4.1 Supported Data Types

| dtype | Ascend 910B (A2A3) | Ascend 950 (A5) |
|---|---|---|
| `float32` | ✅ | ✅ |
| `float16` | ✅ | ✅ |
| `bfloat16` | ✅ | ✅ |
| `int8` (quant) | ✅ | ✅ |
| `float8_e4m3fn` (FP8) | ❌ | ✅ |
| `hifloat8` | ❌ | ✅ |
| `int4` | ❌ | ✅ (inference only, FIA V5+) |
| `float4_e2m1` | ❌ | ✅ (inference only, FIA V5+) |

### 4.2 Quantization Modes

| Mode | Granularity | Ops |
|---|---|---|
| Per-tensor INT8 | Whole tensor | FIA, Lightning Indexer, MoE routing |
| Per-channel INT8 | Per-channel | FA score, MLA prolog |
| FP8 (E4M3FN) | Per-tensor | FIA (A5 only) |
| HIFLOAT8 | Custom | FIA (A5 only) |
| INT4 / FP4 | Per-tensor | FIA V5+ inference only (A5) |

---

## 5. Layout Support

### 5.1 Attention Layouts

| Layout | Shape | Description | Supported By |
|---|---|---|---|
| `BSH` | (Batch, Seq, Hidden) | 3D flat | Most training ops |
| `SBH` | (Seq, Batch, Hidden) | 3D flat | Most training ops |
| `BSND` | (Batch, Seq, NumHeads, HeadDim) | 4D standard | FlashAttention, BlockSparse |
| `BNSD` | (Batch, NumHeads, Seq, HeadDim) | 4D alt | FlashAttention |
| `TND` | (TotalSeqLen, NumHeads, HeadDim) | Variable-length | FA with seqlens |
| `PA_BSND` | (Batch, Seq, NumHeads, HeadDim) | PageAttention | PA cache ops, FIA |

**Note:** BlockSparseAttention recently added BSND support for A5 (training format alignment).

### 5.2 MoE Layouts

| Layout | Description |
|---|---|
| `(tokens, hidden)` | Standard token-level MoE |
| `(batch, seq, hidden)` | Sequence-level before flattening |
| `(expanded_tokens, hidden)` | After init_routing (expert-expanded) |

---

## 6. Mask Modes

### 6.1 Attention Mask Types

| Type | Shape | Usage |
|---|---|---|
| Dense mask | (B, N, S, S) or (B, 1, S, S) | Full custom mask |
| Causal mask | Generated | `sparseMode=1` — upper triangular |
| Sliding window | Generated | `sparseMode=3` — band around diagonal |
| Block causal | Generated | `sparseMode=4` — block-level triangular |
| Prefix sparse | Generated | `sparseMode=2` — prefix + local |
| Custom sparse | User-defined | `sparseMode=5` — via offsets/indices |
| Outer chunk | Generated | `sparseMode=6` — chunk partitioning |

### 6.2 RoPE Mask / Position Encoding

- **NeoX style:** Interleaved rotary pairs (cos/sin alternating)
- **GPT-J style:** Contiguous rotary halves (first half cos, second half sin)
- **YARN / NTK scaling:** Via `scaleBase` and `scaleSeq` parameters
- **Dynamic scaling:** Runtime-computed rotary embeddings

---

## 7. Benchmark Methodology

### 7.1 Running Attention Benchmarks

```bash
# On pto-b10 (192.168.0.106)
source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh

# Build ops-transformer tests
cd ~/ops-transformer/attention/flash_attention_score/build
make -j8

# Run specific test
./bin/flash_attention_score_test \
    --gtest_filter='FlashAttentionScoreTest.*'

# A5 simulator
cd ~/pto-isa/tests/npu/a5/src/st/build
export LD_LIBRARY_PATH=/usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/tools/simulator/Ascend910_9599/lib:$LD_LIBRARY_PATH
./bin/<test_binary> --gtest_filter='Suite.case'
```

### 7.2 Benchmark Dimensions

| Dimension | Values | Notes |
|---|---|---|
| Batch size | 1, 2, 4, 8, 16, 32 | Decode vs prefill |
| Seq length | 128, 512, 1K, 4K, 8K, 16K, 32K, 64K, 128K | Context window |
| Num heads | 32, 48, 64 | GQA/MQA support |
| KV heads | 8, 16, 32 | Grouped query attention |
| Head dim | 64, 128, 256 | D_k |
| sparseMode | 0-6 | All mask patterns |
| dtype | FP16, BF16, FP8, INT8 | Quantization variants |
| inputLayout | BSH, BSND, BNSD, TND, PA_BSND | Layout coverage |
| pseType | 0, 1, 2, 3 | Positional encoding modes |
| innerPrecise | true, false | FP32 accumulation |

### 7.3 Metrics to Collect

| Metric | Tool | Description |
|---|---|---|
| Latency (ms) | `msprof` / `profiler` | End-to-end kernel time |
| Throughput (TFLOPS) | Calculated | FLOPs / time |
| Memory bandwidth (GB/s) | `msprof` | GM read/write rate |
| L0C/L0A/L0B/L1/UB utilization | Sim dump | Buffer occupancy |
| AIC/AIV cycle split | Sim `instr_log` | Pipeline balance |
| EPC | Sim `simd_cycles`/`mac_cycles` | Elements per cycle |

### 7.4 Recommended Benchmark Configs

#### Prefill (Training)
```
batch=1, seq=4096, heads=32, kv_heads=32, head_dim=128
sparseMode=1 (causal), dtype=BF16, layout=BSND
innerPrecise=true
```

#### Decode (Inference)
```
batch=128, seq=1, heads=32, kv_heads=8, head_dim=128
dtype=FP8 or INT8, layout=PA_BSND
useCacheDecode=true
```

#### Long Context
```
batch=1, seq=32768, heads=32, kv_heads=32, head_dim=128
sparseMode=3 (sliding window, window=4096)
dtype=BF16, layout=TND
```

#### MoE Routing
```
tokens=8192, experts=256, topK=8, hidden=4096
normType=0 (SoftMax), dtype=BF16
```

---

## 8. Quick Reference

### 8.1 Ops Count Summary

| Category | Forward | Backward | Inference-only | Total |
|---|---|---|---|---|
| Core FlashAttention | 3 | 1 | 1 (FIA) | 5 |
| Sparse/Block-Sparse | 6 | 4 | 0 | 10 |
| MLA Preprocess | 3 | 0 | 2 (prolog+preprocess) | 5 |
| NSA | 4 | 2 | 2 | 8 |
| Lightning/Token Selection | 4 | 4 | 2 | 10 |
| Prompt/Rain/Floyd/Update | 4 | 1 | 1 | 6 |
| PageAttention | 0 | 0 | 3 | 3 |
| CausalConv1d/GatedDelta | 3 | 1 | 0 | 4 |
| Metadata/Infra | 4 | 0 | 0 | 4 |
| **Attention Total** | **31** | **13** | **11** | **55** |
| | | | | |
| MoE Gating | 3 | 1 | 0 | 4 |
| MoE Routing | 4 | 1 | 0 | 5 |
| MoE Permutation | 6 | 6 | 0 | 12 |
| MoE Finalize | 2 | 1 | 0 | 3 |
| MoE Misc | 1 | 0 | 0 | 1 |
| **MoE Total** | **16** | **9** | **0** | **25** |

### 8.2 Key Source Paths

```
ops-transformer/
├── attention/
│   ├── flash_attention_score/          # Core FA training
│   ├── flash_attention_score_grad/     # FA backward
│   ├── fused_infer_attention_score/    # Inference FA (V1-V9)
│   ├── sparse_flash_attention/         # Sparse FA training
│   ├── block_sparse_attention/         # Block-sparse
│   ├── mla_prolog/                     # MLA preprocessing
│   ├── mla_preprocess/                 # MLA new preprocess
│   ├── nsa_compress/                   # NSA compression
│   ├── lightning_indexer/              # Token selection
│   ├── prompt_flash_attention/         # Prompt attention
│   ├── rain_fusion_attention/          # Rain fusion
│   ├── fused_floyd_attention/          # Floyd attention
│   └── ...
├── moe/
│   ├── moe_gating_top_k/               # Expert gating
│   ├── moe_init_routing/               # Token→Expert routing
│   ├── moe_token_permute/              # Data movement
│   ├── moe_finalize_routing/           # Expert output combine
│   └── ...
└── common/                             # Shared infrastructure
    └── attn_infra/                     # Attention infra headers
```

### 8.3 Related Files in npu_skills

| File | Description |
|---|---|
| [INDEX.md](./INDEX.md) | Benchmark catalog index |
| [a5_epc_reference.md](./a5_epc_reference.md) | A5 instruction EPC data |
| [a2a3_epc_reference.md](./a2a3_epc_reference.md) | A2A3 EPC data |
| [long_context_benchmarks.md](./long_context_benchmarks.md) | Long-context LLM benchmarks |
| `../architecture/a5-core.md` | A5 core architecture |
| `../performance/prediction.md` | Performance prediction models |

---

## Appendix: Version Compatibility

| Feature | A2A3 (910B) | A5 (950) | Notes |
|---|---|---|---|
| FlashAttention V1-V4 | ✅ | ✅ | Baseline |
| FlashAttention V5+ | ❌ | ✅ | FP8, INT4 on A5 |
| FP8 (E4M3FN) | ❌ | ✅ | A5 hardware support |
| HIFLOAT8 | ❌ | ✅ | Huawei custom FP8 |
| INT4 inference | ❌ | ✅ | FIA V5+ only |
| MLA Prolog | ✅ | ✅ | |
| NSA | Limited | ✅ | Full support on A5 |
| BlockSparse BSND | ❌ | ✅ | Added recently for A5 |
| Softplus normType (MoE) | ❌ | ✅ | 950-only gating option |
