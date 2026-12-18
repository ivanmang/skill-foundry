# AI/NPU Benchmarks Reference

Catalog of key benchmarks for evaluating AI accelerators, inference systems, and long-context LLMs.

---

## Files

| File | Description |
|------|-------------|
| [a2a3_epc_reference.md](a2a3_epc_reference.md) | **A2A3 instruction EPC data** (183 cases, April 2026) — per-instruction throughput table, TEST_F name parsing guide, collection script |
| [a5_epc_reference.md](a5_epc_reference.md) | **A5 instruction EPC data** (Ascend910_9599, April 2026) — EPC via `simd_cycles`/`mac_cycles`, A5 vs A2A3 parser differences, collection script |
| [long_context_benchmarks.md](long_context_benchmarks.md) | LLM long-context benchmark deep dive (RULER, LongBench, NIAH) |
| [ops-transformer-benchmark.md](ops-transformer-benchmark.md) | **ops-transformer Attention & MoE kernels** - ops inventory, feature matrix, mask modes, dtypes, layouts, benchmark configs, A2A3 vs A5 compatibility |
| [../attention-cases/](../attention-cases/) | **Attention case corpus** — tiered `cases.yaml` (T0–T3) + plan for torch_npu / semantic gold |
| [ops-transformer-linear-recurrent.md](ops-transformer-linear-recurrent.md) | **GDR / Mamba / linear attn** — findings from `~/projects/ops-transformer` clone |
| [../attention-cases/cases.yaml](../attention-cases/cases.yaml) | **Unified catalog** — attention + FFN/MoE/GMM (`corpus: ffn_moe`, wave W6) |
| [../ffn-moe-cases/ops/](../ffn-moe-cases/ops/) | MoE/GMM/FFN op docs (cases merged into attention-cases) |

---

## 📊 Benchmark Categories

| Level | Focus | Examples |
|-------|-------|----------|
| **E2E System** | Full inference pipeline | MLPerf Inference, vLLM bench |
| **Model Quality** | Accuracy, reasoning | MMLU, HumanEval, LongBench |
| **Inference Speed** | Throughput, latency | Artificial Analysis, LMSys |
| **Long Context** | 128K+ token handling | RULER, LongBench v2, NIAH |
| **Operator/Kernel** | Single op perf | Custom microbenchmarks |
| **Memory/Bandwidth** | HW limits | STREAM, roofline |

---

## 1. End-to-End System Benchmarks

### 1.1 MLPerf Inference
**The industry standard for AI inference**

| Info | Details |
|------|---------|
| **Org** | MLCommons |
| **URL** | https://mlcommons.org/benchmarks/inference/ |
| **GitHub** | https://github.com/mlcommons/inference |
| **Latest** | v5.0 (2025) — Added Llama 3.1 405B |

**Scenarios:**
- **Offline** — Batch, maximize throughput
- **Server** — Random arrivals, latency SLA
- **SingleStream** — Sequential, minimize latency
- **MultiStream** — Edge devices, multiple inputs

**Models (v5.0):**
| Model | Task | Size |
|-------|------|------|
| Llama 3.1 405B | LLM generation | 405B |
| Llama 2 70B | LLM generation | 70B |
| Stable Diffusion XL | Image gen | 3.5B |
| GPT-J | Summarization | 6B |
| BERT-Large | QA | 340M |
| ResNet-50 | Image classification | 25M |
| 3D-UNet | Medical imaging | 45M |
| RetinaNet | Object detection | 64M |
| RNNT | Speech recognition | 123M |
| DLRM-v2 | Recommendation | ~100B embeddings |

**Metrics:**
- Samples/second (offline)
- 99th percentile latency (server)
- Power consumption (optional)

### 1.2 MLPerf Client
**On-device AI for laptops/phones**

| Info | Details |
|------|---------|
| **URL** | https://mlcommons.org/benchmarks/client/ |
| **Latest** | v0.6 (2025) |
| **Focus** | NPU/iGPU inference |

**Tasks:**
- Llama 2 7B text generation
- Summarization
- Content generation

**Targets:** Intel NPU, AMD NPU, Qualcomm Snapdragon

### 1.3 InferenceX (SemiAnalysis)
**The gold standard for continuous inference benchmarking**

| Info | Details |
|------|---------|
| **Org** | SemiAnalysis |
| **URL** | https://inferencex.semianalysis.com/ |
| **GitHub** | https://github.com/SemiAnalysisAI/InferenceX |
| **License** | Apache 2.0 |
| **Latest** | v2 (Feb 2026) |

**Why InferenceX matters:**
- **Continuous updates** — Not static point-in-time; tracks software releases
- **Pareto frontier** — Throughput vs latency curves, not single numbers
- **Multi-SKU** — ~1000 GPUs: B200, B300, GB200/GB300 NVL72, H100, H200, MI300X, MI325X, MI355X
- **Production configs** — Disagg prefill, wideEP, FP4/FP8, real serving setups
- **Industry validated** — Endorsed by OpenAI, Microsoft, Google Cloud, Oracle, vLLM, SGLang

**Benchmark Configurations:**
| Technique | Description |
|-----------|-------------|
| **Disagg Prefill** | Separate prefill/decode GPU pools |
| **Wide EP** | Expert parallelism across nodes for MoE |
| **FP4/FP8** | Quantized inference |
| **MTP** | Multi-token prediction |
| **Aggregated** | Single-node baseline |

**Key Findings (v2):**
- GB300 NVL72: Up to **100x** vs H100 (FP8 vs FP4 disagg+wideEP)
- GB200 NVL72: Up to **55x** vs H100 at 75 tok/s/user
- B200 vs H100: **4x** throughput at similar latency
- AMD MI355X FP8 disagg+wideEP matches NVIDIA SGLang (but not TRT-LLM)
- AMD FP4+disagg composability needs work

**Frameworks Tested:**
- vLLM
- SGLang
- TensorRT-LLM (Dynamo)

**Running InferenceX:**
```bash
git clone https://github.com/SemiAnalysisAI/InferenceX.git
cd InferenceX

# See available configs
ls configs/

# Run benchmark (example)
python run_benchmark.py --config configs/llama-70b-b200-fp8.yaml
```

### 1.5 ByteMLPerf / xpu-perf (ByteDance)
**AI Accelerator Benchmark from production perspective**

| Info | Details |
|------|---------|
| **Org** | ByteDance |
| **GitHub** | https://github.com/bytedance/xpu-perf |
| **Website** | https://bytemlperf.ai/ |
| **Focus** | ASIC evaluation, compiler usability, multi-vendor |

**Categories:**

| Category | Focus | Examples |
|----------|-------|----------|
| **Inference (General)** | Common models | ResNet-50, BERT |
| **Inference (LLM)** | Large language models | LLaMA, etc. |
| **Micro** | Op-level performance | GEMM, Softmax, Comm ops |
| **Training** | Training perf (WIP) | — |

**Supported Vendors:**

| Vendor | SKU | Notes |
|--------|-----|-------|
| Intel | Xeon | CPU baseline |
| Stream Computing | STC P920 | 128 TFLOPS FP16 |
| Graphcore | C600 IPU | 280 TFLOPS FP16, 900MB SRAM |
| Moffett-AI | S30 SPU | 1440 TFLOPS BF16 (sparse) |
| Habana | Gaudi2 | 24 TPCs, 96GB HBM2E |

**Why xpu-perf matters:**
- **Production-aligned** — Models/configs from real ByteDance workloads
- **ASIC-friendly** — Evaluates compiler coverage, not just raw perf
- **Multi-vendor** — Neutral ground for comparing diverse accelerators
- **Micro benchmarks** — Op-level granularity for kernel optimization

**Running xpu-perf:**
```bash
git clone https://github.com/bytedance/xpu-perf.git
cd xpu-perf

# General inference benchmark
cd byte_infer_perf/general_perf
python run.py --backend <vendor> --model resnet50

# LLM benchmark
cd byte_infer_perf/llm_perf
python run.py --backend <vendor> --model llama-7b

# Micro benchmark (op-level)
cd byte_micro_perf
python run.py --op gemm --backend <vendor>
```

### 1.6 vLLM Benchmark
**LLM serving throughput**

| Info | Details |
|------|---------|
| **GitHub** | https://github.com/vllm-project/vllm |
| **Focus** | Throughput with PagedAttention |

```bash
# Example benchmark
python benchmarks/benchmark_throughput.py \
    --model meta-llama/Llama-2-70b-hf \
    --input-len 1024 --output-len 128 \
    --num-prompts 1000
```

**Metrics:**
- Requests/second
- Tokens/second
- Time-to-first-token (TTFT)
- Inter-token latency (ITL)

---

## 2. Model Quality Benchmarks

### 2.1 MMLU (Massive Multitask Language Understanding)
| Info | Details |
|------|---------|
| **Tasks** | 57 subjects (STEM, humanities, etc.) |
| **Format** | Multiple choice |
| **Status** | Saturated (GPT-4o > 90%) |

### 2.2 HumanEval / MBPP
| Info | Details |
|------|---------|
| **Focus** | Code generation |
| **Metric** | Pass@k |
| **Status** | Still challenging |

### 2.3 GPQA (Graduate-Level Science QA)
| Info | Details |
|------|---------|
| **Focus** | PhD-level science |
| **Metric** | Accuracy |
| **Status** | Differentiates frontier models |

### 2.4 Arena Elo (Chatbot Arena)
| Info | Details |
|------|---------|
| **Org** | LMSys |
| **URL** | https://chat.lmsys.org/ |
| **Method** | Human preference voting |
| **Metric** | Elo rating |

---

## 3. Inference Speed & Cost

### 3.1 Artificial Analysis
**Real-time inference provider comparison**

| Info | Details |
|------|---------|
| **URL** | https://artificialanalysis.ai/ |
| **Focus** | Speed + cost + quality |

**Metrics:**
- **Output speed** — Tokens/second
- **TTFT** — Time to first token
- **Price** — $/million tokens
- **Quality index** — Composite score

**Tracks:**
- API providers (OpenAI, Anthropic, Google, etc.)
- Models (GPT-4, Claude, Gemini, Llama, etc.)
- Hosting (cloud vs self-hosted)

### 3.2 ThunderKittens / FlashAttention Benchmarks
**Attention kernel performance**

| Info | Details |
|------|---------|
| **GitHub** | https://github.com/HazyResearch/ThunderKittens |
| **Focus** | GEMM + Attention TFLOPS |
| **Metric** | % of peak FLOPS |

---

## 4. Long Context Benchmarks

### 4.1 RULER
**Synthetic long-context evaluation**

| Info | Details |
|------|---------|
| **Paper** | "What's the Real Context Size of Your Long-Context LMs?" |
| **GitHub** | https://github.com/NVIDIA/RULER |
| **Org** | NVIDIA |
| **Range** | 4K → 128K+ tokens |

**Tasks:**
| Task | Description |
|------|-------------|
| **NIAH** | Needle-in-a-haystack retrieval |
| **Multi-Keys** | Multiple needles |
| **Multi-Values** | Multiple values per key |
| **Multi-Query** | Multiple queries |
| **VarTrack** | Variable tracking |
| **CWE** | Common word extraction |
| **FWE** | Frequent word extraction |
| **QA** | Reading comprehension |

**Key finding:** Models claiming 128K often degrade significantly beyond 32K on RULER.

### 4.2 LongBench v2
**Real-world long-context tasks**

| Info | Details |
|------|---------|
| **URL** | https://longbench2.github.io/ |
| **Range** | 8K → 2M words |
| **Tasks** | 6 categories, 20+ tasks |

**Categories:**
- Single-doc QA
- Multi-doc QA
- Summarization
- Few-shot learning
- Synthetic
- Code

### 4.3 HELM Long Context
**Stanford comprehensive evaluation**

| Info | Details |
|------|---------|
| **URL** | https://crfm.stanford.edu/helm/ |
| **Focus** | 128K-10M context |

### 4.4 Needle-in-a-Haystack (NIAH)
**Classic retrieval test**

```
Context: [random text...] The secret number is 42. [more random text...]
Query: What is the secret number?
```

**Variants:**
- Single needle
- Multi-needle
- Multi-hop reasoning
- Pressure test (needle at various positions)

### 4.5 ∞Bench (InftyBench)
**Beyond 128K**

| Info | Details |
|------|---------|
| **Paper** | "InftyBench: Extending Long Context Evaluation Beyond 128K" |
| **Range** | 128K → 1M+ tokens |

---

## 5. Operator / Kernel Benchmarks

### 5.1 CUTLASS Profiler
**NVIDIA GEMM/Conv benchmarks**

```bash
# GEMM benchmark
./tools/profiler/cutlass_profiler \
    --operation=gemm \
    --m=4096 --n=4096 --k=4096 \
    --A=f16 --B=f16 --C=f32
```

### 5.2 Triton Benchmarks
**Custom kernel profiling**

```python
@triton.testing.perf_report([
    triton.testing.Benchmark(
        x_names=['M', 'N', 'K'],
        x_vals=[128 * i for i in range(2, 33)],
        line_arg='provider',
        line_vals=['triton', 'cublas'],
        ...
    )
])
def benchmark(M, N, K, provider):
    # ... benchmark code
```

### 5.3 Custom Attention Benchmarks

```python
# Compare attention implementations
configs = [
    ("PyTorch SDPA", torch.nn.functional.scaled_dot_product_attention),
    ("FlashAttention-2", flash_attn_func),
    ("FlashAttention-3", flash_attn_3_func),
    ("xFormers", xformers.ops.memory_efficient_attention),
]

for name, fn in configs:
    for seq_len in [1024, 4096, 16384, 65536]:
        time_ms = benchmark_attention(fn, batch=8, heads=32, seq_len=seq_len)
        print(f"{name} @ {seq_len}: {time_ms:.2f}ms")
```

---

## 6. Memory & Bandwidth Benchmarks

### 6.1 STREAM
**Memory bandwidth baseline**

```bash
./stream_c.exe
# Reports: Copy, Scale, Add, Triad bandwidth
```

### 6.2 GPU Memory Bandwidth Test

```python
import torch
import time

def bandwidth_test(size_gb=1.0):
    n = int(size_gb * 1e9 / 4)  # float32
    a = torch.randn(n, device='cuda')
    b = torch.randn(n, device='cuda')
    
    torch.cuda.synchronize()
    start = time.time()
    
    for _ in range(100):
        c = a + b
    
    torch.cuda.synchronize()
    elapsed = time.time() - start
    
    bytes_moved = 3 * n * 4 * 100  # read a, read b, write c
    bandwidth_gbps = bytes_moved / elapsed / 1e9
    print(f"Bandwidth: {bandwidth_gbps:.1f} GB/s")
```

### 6.3 Roofline Analysis

```
Peak FLOPS: 312 TFLOPS (H100 FP16)
Peak BW: 3.35 TB/s (HBM3)
Ridge point: 312 / 3.35 ≈ 93 FLOP/byte

If op intensity < 93: Memory bound
If op intensity > 93: Compute bound
```

---

## 7. Agentic / Long-Running Benchmarks

### 7.1 SWE-bench
**Software engineering tasks**

| Info | Details |
|------|---------|
| **GitHub** | https://github.com/princeton-nlp/SWE-bench |
| **Focus** | Real GitHub issues |
| **Metric** | % resolved |

### 7.2 WebArena / OSWorld
**Browser/OS agent benchmarks**

| Info | Details |
|------|---------|
| **Focus** | Multi-step web/desktop tasks |
| **Context** | Requires long context for state |

### 7.3 OpenClaw Use Case Analysis 🔧
**Long-running assistant context**

| Scenario | Context Profile |
|----------|-----------------|
| **Multi-day coding** | Memory files + codebase + chat history |
| **Research assistant** | Papers + notes + web results |
| **DevOps monitoring** | Logs + alerts + runbooks |

**Relevant benchmarks:**
- LongBench (multi-doc QA)
- RULER (information retrieval)
- Custom: Memory recall accuracy

---

## 8. Quick Reference

### By Use Case

| Use Case | Primary Benchmark | Secondary |
|----------|-------------------|-----------|
| **Datacenter inference** | MLPerf Inference | InferenceX, vLLM bench |
| **HW comparison (NVIDIA vs AMD)** | InferenceX | MLPerf |
| **Edge/mobile** | MLPerf Client | Geekbench AI |
| **LLM quality** | Arena Elo | MMLU, GPQA |
| **Long context** | RULER | LongBench v2 |
| **Code generation** | HumanEval | SWE-bench |
| **ASIC/NPU evaluation** | xpu-perf (ByteMLPerf) | MLPerf, custom |
| **Kernel/op perf** | xpu-perf Micro | CUTLASS, Triton bench |
| **Cost/speed** | Artificial Analysis | — |

### By Hardware

| Hardware | Benchmark | Notes |
|----------|-----------|-------|
| **NVIDIA GPU** | MLPerf, CUTLASS | Full ecosystem |
| **AMD GPU** | MLPerf (ROCm) | Growing support |
| **Intel NPU** | MLPerf Client | Llama 2 7B focus |
| **Qualcomm** | MLPerf Client | Snapdragon NPU |
| **Apple ANE** | Geekbench AI | Limited visibility |
| **TPU** | MLPerf (Google) | Internal + public |
| **Custom NPU** | Custom kernels | Case-by-case |

---

## 9. Running Benchmarks

### MLPerf Quick Start
```bash
git clone https://github.com/mlcommons/inference.git
cd inference
pip install -r requirements.txt

# ResNet-50 benchmark
cd vision/classification_and_detection
./run_local.sh pytorch resnet50 gpu
```

### RULER Quick Start
```bash
git clone https://github.com/NVIDIA/RULER.git
cd RULER

# Run on your model
python -m ruler.run \
    --model_name meta-llama/Llama-2-70b-chat-hf \
    --max_seq_length 32768 \
    --task niah_single
```

### vLLM Benchmark
```bash
pip install vllm

python -m vllm.entrypoints.openai.api_server \
    --model meta-llama/Llama-2-70b-hf

# Benchmark
python benchmarks/benchmark_serving.py \
    --backend vllm \
    --model meta-llama/Llama-2-70b-hf \
    --request-rate 10
```

---

## 10. Links

| Resource | URL |
|----------|-----|
| MLPerf Results | https://mlcommons.org/benchmarks/inference-datacenter/ |
| Artificial Analysis | https://artificialanalysis.ai/ |
| Chatbot Arena | https://chat.lmsys.org/ |
| RULER | https://github.com/NVIDIA/RULER |
| LongBench v2 | https://longbench2.github.io/ |
| HELM | https://crfm.stanford.edu/helm/ |
| SWE-bench | https://swe-bench.github.io/ |
| Geekbench AI | https://www.geekbench.com/ai/ |

---

## 5.4 ops-transformer (CANN) - Ascend Attention & MoE Kernels

**Source:** https://gitcode.com/cann/ops-transformer (master)
**Target:** Ascend 910B (A2A3) / Ascend 950 (A5)

**Coverage:** ~55 attention ops + ~25 MoE ops, including FlashAttention (V1-V9), MLA, NSA, sparse/block-sparse, Lightning token selection, PageAttention, MoE gating/routing/permutation/finalize.

**Key options documented:**
- `sparseMode` (0-6): Dense, Causal, Prefix, SlidingWindow, BlockCausal, Custom, OuterChunk
- `pseType` (0-3): Positional shift encoding variants
- Quantization: FP8/E4M3FN (A5), HIFLOAT8 (A5), INT8, INT4/FP4 (A5 inference V5+)
- Layouts: BSH/SBH, BSND/BNSD, TND (variable-length), PA_BSND (PageAttention)
- MLA: RmsNorm -> downsample -> upsample -> ROPE -> Cache pipeline
- MoE: normType SoftMax/Sigmoid/Softplus, bias, groupCount, routing maps

**Quick benchmark configs:**
- Prefill: batch=1, seq=4K, heads=32, BF16, causal, BSND
- Decode: batch=128, seq=1, heads=32/kv=8, FP8/INT8, PA_BSND
- Long context: seq=32K, sliding window=4K, BF16
- MoE: tokens=8K, experts=256, topK=8, BF16

See [ops-transformer-benchmark.md](ops-transformer-benchmark.md) for full ops inventory and methodology.
