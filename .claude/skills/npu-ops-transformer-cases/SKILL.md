---
name: npu-ops-transformer-cases
description: >
  ops-transformer case corpus: the unified cases.yaml catalog for attention, FFN, MoE, and GMM ops (single-node, no mc2) plus per-op documentation from both the attention and ffn-moe case sets. Use when picking, extending, or reviewing benchmark cases for those op families. Not for EPC reference data (npu-benchmark-references).
relations:
  composes_with: [npu-fa-case-studies]
license: See references/LICENSE
category: npu-studies
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 6a2434d40064148bbab7cf968a018748c799c79b59d579e67902541ccc87226f
---

# npu-ops-transformer-cases

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

ops-transformer case corpus: the unified cases.yaml catalog for attention, FFN, MoE, and GMM ops (single-node, no mc2) plus per-op documentation from both the attention and ffn-moe case sets. Use when picking, extending, or reviewing benchmark cases for those op families. Not for EPC reference data (npu-benchmark-references).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/attention-cases/INDEX.md` | ops-transformer Case Corpus |
| `references/attention-cases/PLAN.md` | ops-transformer Case Corpus Plan |
| `references/attention-cases/cases.yaml` | ops-transformer case catalog — attention + FFN/MoE/GMM (no mc2) |
| `references/attention-cases/ops/INDEX.md` | Op option & compute-variant docs |
| `references/attention-cases/ops/OPTIONS_QUANT.md` | Quantization & dtype variants |
| `references/attention-cases/ops/OPTIONS_SHARED.md` | Shared Attention Options (CANN / ops-transformer) |
| `references/attention-cases/ops/_TEMPLATE.md` | `<op_dir>` |
| `references/attention-cases/ops/block_sparse_attention.md` | `block_sparse_attention` |
| `references/attention-cases/ops/causal_conv1d.md` | Causal Conv1d (Mamba local branch) |
| `references/attention-cases/ops/flash_attention_score.md` | `flash_attention_score` |
| `references/attention-cases/ops/flash_attention_score_grad.md` | `flash_attention_score_grad` |
| `references/attention-cases/ops/flash_attn.md` | `flash_attn` |
| `references/attention-cases/ops/fused_infer_attention_score.md` | `fused_infer_attention_score` |
| `references/attention-cases/ops/gated_delta_rule.md` | Gated Delta Rule (linear attention) |
| `references/attention-cases/ops/incremental_attention.md` | Incremental attention update ops |
| `references/attention-cases/ops/lightning_indexer.md` | Lightning indexer ops |
| `references/attention-cases/ops/mla_preprocess.md` | `mla_preprocess` |
| `references/attention-cases/ops/mla_prolog.md` | `mla_prolog` |
| `references/attention-cases/ops/nsa.md` | NSA ops (Native Sparse Attention) |
| `references/attention-cases/ops/page_attention.md` | PageAttention ops (`gather_pa_kv_cache`, `scatter_pa_kv_cache`) |
| `references/attention-cases/ops/prompt_flash_attention.md` | `prompt_flash_attention` |
| `references/attention-cases/ops/qwen_gdn_vllm_oracle.md` | Qwen GDN linear attention — vLLM-Ascend reference & oracle testing |
| `references/attention-cases/ops/sparse_flash_attention.md` | `sparse_flash_attention` |
| `references/attention-cases/ops/specialized_attention.md` | Specialized attention ops (in corpus) |
| `references/ffn-moe-cases/INDEX.md` | FFN + MoE + GMM — op docs (cases merged upstream) |
| `references/ffn-moe-cases/PLAN.md` | FFN + MoE + GMM Case Corpus (local / no HCCL) |
| `references/ffn-moe-cases/cases.yaml` | DEPRECATED — canonical cases merged into attention-cases/cases.yaml |
| `references/ffn-moe-cases/ops/INDEX.md` | FFN / MoE / GMM op docs |
| `references/ffn-moe-cases/ops/OPTIONS_SHARED.md` | Shared FFN / MoE / GMM options |
| `references/ffn-moe-cases/ops/ffn_fused.md` | Fused FFN ops |
| `references/ffn-moe-cases/ops/grouped_matmul.md` | Grouped MatMul (GMM) — MoE expert compute |
| `references/ffn-moe-cases/ops/moe_finalize.md` | MoE finalize routing |
| `references/ffn-moe-cases/ops/moe_permute.md` | MoE permute / unpermute (local) |
| `references/ffn-moe-cases/ops/moe_router.md` | MoE router ops (no collective) |

## Start here

Open `references/attention-cases/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
