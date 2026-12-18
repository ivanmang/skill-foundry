# AI for AI: HW/SW Codesign Knowledge Map & Meeting Plan

> **Focus:** Using AI/ML techniques to optimize the ML stack — compiler-based kernel optimization, DSA feature exploitation, and emerging workload patterns.

---

## 🎯 Core Thesis

Use AI/ML to:
1. **Generate & optimize kernels** — replace hand-tuned code with learned/searched solutions
2. **Exploit DSA features** — low-bit compute, sparsity, specialized units
3. **Close the loop** — model design ↔ hardware efficiency co-optimization
4. **Address new workloads** — RAG, vector DB, agentic systems (e.g., OpenClaw-style)
5. **Enable extreme scale** — >1000 TPS inference, sub-10ms latency for real-time apps
6. **Optimize deployment economics** — $/token, chips per workload, DSA vs GPU tradeoffs
7. **Support agent memory & recall** — million-token context, persistent memory, hybrid retrieval

---

## 🗺️ Knowledge Map

### Track A: AI-Driven Compiler & Kernel Optimization

| Topic | Key Ideas | Examples |
|-------|-----------|----------|
| **Learned Cost Models** | Replace analytical models with ML predictors | TVM AutoScheduler, Halide learned cost |
| **RL/Search for Scheduling** | RL agents explore tile/fuse/parallel decisions | Chameleon, AutoTVM, Ansor, FlexFlow |
| **LLM-based Code Generation** | LLMs write/optimize kernels directly | AlphaDev, CodeLlama for CUDA, StarCoder |
| **Autotuning at Scale** | Distributed search + transfer learning | Meta Lorien, Google XLA autotuner |
| **Superoptimization** | Exhaustive/stochastic search for optimal sequences | STOKE, Souper, ML hybrids |

### Track B: DSA Features for AI Acceleration

| Feature | HW Support | Compiler/SW Challenge |
|---------|------------|----------------------|
| **Low-bit compute** | FP8/FP4 Tensor Cores, Ascend Cube, Groq LPU | Precision selection, mixed-precision graphs |
| **Structured sparsity** | NVIDIA 2:4, AMD sparse engines | Sparsity-aware tiling, format conversion |
| **MoE routing** | All-to-all interconnect, expert placement | Load balance, communication overlap |
| **Large tile / systolic** | TPU MXU, Habana MME, NPU Cube | Tile size selection, data layout |
| **On-chip memory** | Scratchpad, HBM hierarchy, L0/L1/UB | Explicit DMA, double buffering |
| **Disaggregated inference** | GPU + LPU (Dynamo), prefill/decode split | KV cache offload, scheduling |

### Track C: Model-Compiler Co-optimization

| Topic | Key Ideas |
|-------|-----------|
| **Hardware-aware NAS** | Search model arch constrained by HW cost model |
| **Quantization-aware training** | Train with target precision in the loop |
| **Sparsity-aware training** | Learn N:M patterns during training |
| **Operator design for HW** | Custom ops that map cleanly to DSA (e.g., fused MoE kernels) |

### Track D: Emerging Workloads & System Patterns

| Topic | Key Ideas | HW/SW Implications |
|-------|-----------|-------------------|
| **RAG (Retrieval-Augmented Generation)** | Retrieval + LLM fusion, chunking strategies | Memory bandwidth, vector search acceleration |
| **Vector DB / ANN Search** | HNSW, IVF, PQ quantization | Custom distance kernels, GPU/NPU offload |
| **Agentic Systems** | Multi-turn, tool use, branching execution | Speculative decode, dynamic batching |
| **Long Context** | 100K+ tokens, hierarchical attention | PagedAttention, ring attention, KV compression |
| **Multimodal** | Vision + language + audio fusion | Cross-modal attention, early/late fusion |
| **Continuous Batching** | Dynamic request scheduling | Iteration-level scheduling, preemption |

### Track E: High TPS / Ultra-Low Latency Inference

> **Target:** >1000 tokens/sec throughput, <10ms P99 latency — real-time chat, voice, trading, gaming

#### Why SRAM-based Architectures Excel

| Challenge | HBM-based (GPU) | SRAM-based (Groq LPU, Cerebras) |
|-----------|-----------------|--------------------------------|
| **Memory latency** | HBM: ~100ns, bottleneck for decode | SRAM: ~1ns, deterministic |
| **Bandwidth wall** | 3-5 TB/s (HBM3e), shared across ops | 100+ TB/s on-chip, dedicated |
| **Batching requirement** | Need large batch to amortize | Single-stream efficient |
| **Latency predictability** | Variable (scheduling, contention) | Deterministic (VLIW, no caches) |

#### NVIDIA Dynamo + LPU Architecture (GTC 2026)

| Component | Role | Key Specs |
|-----------|------|-----------|
| **Groq 3 LPU (LP30)** | Decode / FFN / MoE experts | 500MB SRAM, 150 TB/s BW, 1.2 PFLOPS FP8 |
| **Groq 3 LP35 (coming)** | + NVFP4 support | 4-bit MoE acceleration |
| **Rubin GPU** | Prefill, attention, KV cache | HBM4, high compute density |
| **Dynamo orchestrator** | GPU↔LPU disaggregation | Routes prefill→GPU, decode→LPU |
| **BlueField-4 STX** | KV cache offload | Extends HBM→NVMe, 5x token throughput |

#### MoE + SRAM: Why It Works

```
Traditional Dense Model:
  - Every token activates ALL parameters
  - Memory bandwidth = model_size × tokens/sec
  - At 70B params FP16: 140GB × 1000 TPS = 140 TB/s (impossible on HBM)

MoE (e.g., Mixtral 8x7B, DeepSeek-V3):
  - Only 2/8 experts active per token
  - Effective params/token: ~12B instead of 47B
  - 4x bandwidth reduction → fits in SRAM bandwidth budget

SRAM + MoE + FP4:
  - 500MB SRAM fits active experts
  - FP4: another 4x compression
  - 150 TB/s SRAM BW >> 5 TB/s HBM BW
  - Result: >1000 TPS single-stream decode
```

#### Key Research Questions

| Question | Why It Matters |
|----------|----------------|
| **Expert placement** | Which experts on which LPU? Load balance vs locality |
| **Prefill/decode split** | When to hand off from GPU→LPU? Context length threshold? |
| **KV cache management** | SRAM too small for long context; NVMe offload latency? |
| **Precision selection** | FP8 vs FP4 per layer? Quality/speed tradeoff |
| **Compiler scheduling** | VLIW packing for MoE sparse patterns |
| **Routing overhead** | All-to-all latency for expert dispatch |

#### Comparison: High TPS Architectures

| Architecture | Approach | Pros | Cons |
|--------------|----------|------|------|
| **Groq LPU** | Pure SRAM, VLIW, no caches | Deterministic, high BW | Limited capacity (500MB) |
| **Cerebras WSE** | Wafer-scale SRAM (40GB) | Massive on-chip, no off-chip BW | Power, cost, single-tenant |
| **SambaNova RDU** | Dataflow, reconfigurable | Flexible patterns | Software complexity |
| **GPU + batching** | HBM + large batch | Flexible, ecosystem | Latency suffers at low batch |
| **GPU + LPU (Dynamo)** | Hybrid disaggregated | Best of both | Orchestration complexity |

#### Workloads That Need >1000 TPS

| Use Case | Latency Req | Why High TPS? |
|----------|-------------|---------------|
| **Voice assistants** | <200ms E2E | Streaming output during speech |
| **Real-time translation** | <100ms | Live conversation, no buffering |
| **Trading / risk** | <10ms | Market data → decision loop |
| **Game NPCs** | <50ms | Interactive dialogue |
| **Code completion** | <100ms | Keystroke-level suggestions |
| **Multi-agent orchestration** | <500ms | Parallel agent calls |

### Track F: Deployment Economics — Chip Count & DSA Cost Effectiveness

> **Key Question:** How many chips? GPU vs DSA? What's the most cost-effective deployment for each workload?

#### Vera Rubin Platform: 7 Chip Types (GTC 2026)

| Chip | Type | Role | Key Metric |
|------|------|------|------------|
| **Rubin GPU** | General compute | Prefill, attention, training | PFLOPS, HBM4 BW |
| **Vera CPU** | Host/control | Orchestration, preprocessing | 88 ARM cores |
| **Groq 3 LPU** | SRAM inference | Decode, FFN, MoE | 150 TB/s SRAM BW |
| **BlueField-4 DPU** | Network/storage | KV offload, NVMe-oF | 5x token throughput |
| **ConnectX-9** | NIC | GPU-GPU, GPU-LPU fabric | 800Gb/s |
| **Spectrum-X** | Switch | Cluster networking | Low-latency fabric |
| **NVLink Switch** | Interconnect | Multi-GPU memory pooling | 1.8 TB/s bisection |

#### Cost-Effective Deployment Matrix

| Workload | Best Config | Why | $/1M tokens (est.) |
|----------|-------------|-----|-------------------|
| **Training (LLM)** | 8×GPU + NVLink | Compute-bound, need HBM | N/A (training) |
| **Batch inference (high throughput)** | 8×GPU, large batch | Amortize HBM latency | $0.10-0.50 |
| **Interactive (low latency)** | GPU + 4-8×LPU | Prefill→GPU, decode→LPU | $0.50-1.00 |
| **Ultra-low latency (<10ms)** | LPU-only cluster | SRAM determinism | $1.00-2.00 |
| **Long context (100K+)** | GPU + BlueField-4 | KV cache to NVMe | $0.20-0.80 |
| **MoE models** | LPU cluster | Expert fits in SRAM | $0.30-0.80 |

#### Chip Count Analysis: Serving 70B Model @ 1000 TPS

| Config | Chips | Memory | Latency | Cost/chip | Total CapEx |
|--------|-------|--------|---------|-----------|-------------|
| **8×H100 (batch=64)** | 8 GPU | 640GB HBM | ~100ms | $25K | $200K |
| **8×B200 (batch=32)** | 8 GPU | 1.4TB HBM | ~50ms | $35K | $280K |
| **4×Rubin + 8×LPU** | 12 chips | HBM+SRAM | ~20ms | ~$30K avg | $360K |
| **Cerebras CS-3** | 1 wafer | 40GB SRAM | ~10ms | $2M+ | $2M+ |
| **16×Groq LPU** | 16 LPU | 8GB SRAM | ~5ms | $20K? | $320K |

*Note: Prices are estimates based on public info; actual varies by volume/contracts*

#### DSA vs GPU: Decision Framework

```
Choose GPU when:
  ✓ Training workloads (gradient compute)
  ✓ Large batch inference (>32 concurrent)
  ✓ Flexible model support needed
  ✓ Existing CUDA ecosystem/skills
  ✓ Mixed workloads (train + infer)

Choose DSA (LPU/TPU/NPU) when:
  ✓ Latency-critical (<20ms P99)
  ✓ Single-stream or small batch decode
  ✓ MoE models (sparse activation)
  ✓ Predictable/deterministic timing
  ✓ Cost-per-token optimization at scale

Choose Hybrid (GPU + DSA) when:
  ✓ Mixed prefill (GPU) + decode (DSA)
  ✓ Long context + low latency
  ✓ Variable load patterns
  ✓ Best TCO at scale
```

#### CPX (Cloud Platform Configurations)

| Provider | Config Name | GPUs | Interconnect | Best For |
|----------|-------------|------|--------------|----------|
| **NVIDIA DGX** | DGX B200 | 8×B200 | NVLink 5 | Training, large batch |
| **NVIDIA DGX** | DGX GH200 | 256 Grace Hopper | NVLink | Supercomputing |
| **AWS** | p5.48xlarge | 8×H100 | EFA | Cloud training |
| **GCP** | a3-megagpu-8g | 8×H100 | GPUDirect | Cloud training |
| **Azure** | ND H100 v5 | 8×H100 | InfiniBand | Cloud training |
| **Groq** | GroqCloud | N×LPU | Proprietary | Low-latency inference |
| **Cerebras** | CS-3 cluster | Wafer-scale | SwarmX | Large model training |

#### TCO Analysis: Key Factors

| Factor | GPU Advantage | DSA Advantage |
|--------|--------------|---------------|
| **CapEx (chips)** | Lower per-chip | Higher per-chip |
| **OpEx (power)** | ~700W/GPU | ~300W/LPU, but more chips |
| **Utilization** | High w/ batching | High w/o batching |
| **$/token (batch)** | Better at high batch | Worse at high batch |
| **$/token (stream)** | Worse at low batch | Better at low batch |
| **SW investment** | CUDA ecosystem | New toolchains |
| **Flexibility** | Train + infer | Infer-optimized |

#### Crossover Points (Approximate)

```
Batch size vs Architecture (for decode):

Batch=1:   LPU wins (10x lower latency, similar cost)
Batch=8:   LPU still wins (lower latency)
Batch=32:  GPU catches up (amortized HBM latency)
Batch=64+: GPU wins (higher throughput per $)

Context length vs Architecture:

<4K tokens:  LPU fine (fits in SRAM)
4K-32K:      GPU prefill + LPU decode
32K-100K+:   GPU + BlueField (KV offload)
```

#### Key Research Questions — Economics

| Question | Impact |
|----------|--------|
| **LPU pricing at scale** | Cloud economics unclear; on-prem TCO? |
| **Power efficiency** | LPU claims 10x perf/W — real-world? |
| **Model fit** | Which models map well to 500MB SRAM? |
| **Hybrid orchestration cost** | Dynamo overhead? Prefill/decode split latency? |
| **Utilization curves** | At what utilization does DSA beat GPU? |

### Track G: Agent Memory, Recall & Very Large Context (NEW)

> **Key Trend:** AI agents need persistent memory, million-token context, and fast recall. This drives new HW/SW architectures.

#### The Agent Memory Stack

```
┌─────────────────────────────────────────────────┐
│  Agent Session (OpenClaw, Claude, GPT, etc.)    │
├─────────────────────────────────────────────────┤
│  Working Memory (Current Context Window)        │
│  └─ 100K-2M tokens in-context                   │
├─────────────────────────────────────────────────┤
│  Short-Term Recall (Session KV Cache)           │
│  └─ Multi-turn conversation, tool results       │
├─────────────────────────────────────────────────┤
│  Long-Term Memory (Vector DB + Structured)      │
│  └─ MEMORY.md, embeddings, knowledge graphs     │
├─────────────────────────────────────────────────┤
│  External Knowledge (RAG / Web / Tools)         │
│  └─ On-demand retrieval, API calls              │
└─────────────────────────────────────────────────┘
```

#### Context Length Evolution

| Year | Model | Context Length | Notes |
|------|-------|----------------|-------|
| 2022 | GPT-3.5 | 4K tokens | Baseline |
| 2023 | Claude 2 | 100K tokens | 25x jump |
| 2023 | GPT-4 Turbo | 128K tokens | Competitive |
| 2024 | Gemini 1.5 | 1M tokens | 10M in research |
| 2024 | Claude 3 | 200K tokens | Production |
| 2025 | Gemini 2.0 | 2M tokens | Multimodal |
| 2026+ | ? | 10M+ tokens | "Infinite" context? |

#### HW/SW Challenges at Million-Token Scale

| Challenge | Current Approach | Limitation | Emerging Solution |
|-----------|-----------------|------------|-------------------|
| **KV Cache Size** | HBM storage | 1M tokens × 70B = 100s of GB | NVMe offload (BlueField-4), compression |
| **Attention Complexity** | O(n²) full attention | 1M² = 1T ops per layer | Sparse attention, linear attention, hybrid |
| **Prefill Latency** | Process all tokens | 1M tokens = minutes | Chunked prefill, speculative |
| **Memory Bandwidth** | HBM 3-5 TB/s | Bottleneck for decode | Disaggregated memory, CXL |
| **Recall Accuracy** | In-context lookup | "Lost in the middle" | Retrieval-augmented, memory indexing |

#### Attention Architecture Trends

| Architecture | Complexity | Long Context Support | HW Affinity |
|--------------|------------|---------------------|-------------|
| **Full Attention** | O(n²) | Poor | GPU (high FLOPS) |
| **Sliding Window** | O(n×w) | Good, local only | Any |
| **Sparse (BigBird, Longformer)** | O(n√n) | Moderate | GPU |
| **Linear (Mamba, RWKV)** | O(n) | Excellent | Streaming HW, LPU |
| **Hybrid (Jamba, Zamba)** | Mixed | Balanced | Flexible |
| **Ring Attention** | O(n²) distributed | Excellent | Multi-GPU |
| **Infini-Attention** | O(n) + memory | Excellent | Memory-augmented HW |

#### KV Cache Management Strategies

| Strategy | Description | Latency Impact | HW Requirement |
|----------|-------------|----------------|----------------|
| **Full HBM** | Keep all KV in HBM | Fastest | 100s GB HBM per session |
| **PagedAttention** | Virtual memory for KV | Low overhead | vLLM software |
| **KV Compression** | Quantize to FP8/INT4 | ~0 | Compute for compress/decompress |
| **KV Eviction** | Drop old/less important KV | Quality tradeoff | Attention-based scoring |
| **NVMe Offload** | Swap cold KV to SSD | +ms latency | BlueField-4, CXL |
| **Persistent KV** | Cross-session KV store | Variable | Vector DB integration |

#### Agent Recall Patterns

| Pattern | Description | Latency | Accuracy |
|---------|-------------|---------|----------|
| **In-Context** | All history in context window | Fastest | Best (if fits) |
| **RAG (Sparse)** | Vector similarity search | ~10-50ms | Good for facts |
| **RAG (Dense)** | Full re-ranking | ~100-500ms | Better quality |
| **Hybrid** | Context + RAG fallback | Variable | Best overall |
| **Memory Indexing** | Learned memory compression | ~10ms | Emerging |
| **Knowledge Graph** | Structured entity lookup | ~5-20ms | Good for relations |

#### Vector DB Hardware Acceleration

| Approach | Description | Speedup | Deployment |
|----------|-------------|---------|------------|
| **CPU (SIMD)** | AVX-512, NEON | Baseline | Universal |
| **GPU** | FAISS-GPU, cuVS | 10-100x | Cloud, on-prem |
| **NPU/DSA** | Custom distance units | 10-50x | Emerging |
| **Near-Memory** | PIM (Processing-in-Memory) | 10x+ | Research |
| **FPGA** | Custom ANN accelerators | 5-20x | Specialized |

#### Emerging Memory Architectures

| Technology | What It Enables | Timeline |
|------------|-----------------|----------|
| **CXL 3.0** | Pooled memory across hosts, ~100ns latency | 2024-2025 |
| **HBM4** | 6.4 TB/s bandwidth, 48GB/stack | 2025-2026 |
| **PIM/CIM** | Compute-in-memory for embeddings | 2025+ |
| **Optical Interconnect** | >1 TB/s chip-to-chip | 2026+ |
| **3D Stacking** | Logic + memory integration | Ongoing |

#### Key Research Questions — Agent Memory

| Question | Why It Matters |
|----------|----------------|
| **Optimal context vs retrieval mix** | When to stuff context vs RAG? Quality/cost tradeoff |
| **KV cache sharing** | Can agents share KV across sessions? Multi-tenant serving |
| **Incremental context update** | Add new memory without full re-prefill? |
| **Memory consolidation** | Compress session history to long-term memory? |
| **Attention over memory** | Can attention mechanism learn to query external memory? |
| **Hardware for embeddings** | Specialized compute for cosine/L2 distance? |

#### Use Cases Driving Large Context

| Use Case | Context Needed | Why |
|----------|----------------|-----|
| **Codebase understanding** | 100K-1M | Full repo in context |
| **Document analysis** | 200K-500K | Long PDFs, legal docs |
| **Agent memory (OpenClaw)** | 50K-200K | Multi-day conversation history |
| **Video understanding** | 1M+ | Hour-long video as frames |
| **Scientific research** | 500K-2M | Multiple papers + data |
| **Enterprise search** | 100K + RAG | Hybrid context + retrieval |

#### System Design: Agent with Persistent Memory

```
┌──────────────────────────────────────────────────────────────┐
│                     Agent Runtime (OpenClaw)                  │
├──────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐   │
│  │   Current   │  │   Session   │  │    Long-Term        │   │
│  │   Context   │  │   KV Cache  │  │    Memory Store     │   │
│  │   (200K)    │  │   (GPU HBM) │  │    (Vector DB)      │   │
│  └──────┬──────┘  └──────┬──────┘  └──────────┬──────────┘   │
│         │                │                     │              │
│         ▼                ▼                     ▼              │
│  ┌─────────────────────────────────────────────────────────┐ │
│  │              Memory Controller / Orchestrator            │ │
│  │   - Context window management                            │ │
│  │   - KV cache eviction policy                             │ │
│  │   - RAG query routing                                    │ │
│  │   - Memory consolidation (session → long-term)           │ │
│  └─────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
                              │
         ┌────────────────────┼────────────────────┐
         ▼                    ▼                    ▼
   ┌───────────┐       ┌───────────┐        ┌───────────┐
   │   GPU     │       │ BlueField │        │  Vector   │
   │   HBM     │       │ NVMe-oF   │        │    DB     │
   │  (hot)    │       │  (warm)   │        │  (cold)   │
   └───────────┘       └───────────┘        └───────────┘
```

#### Compiler/Runtime Challenges

| Challenge | Description | Approach |
|-----------|-------------|----------|
| **Context scheduling** | What to keep in-context vs retrieve | Learned policy, attention scores |
| **Prefill optimization** | Parallelize long prefill | Ring attention, tensor parallelism |
| **Memory-aware tiling** | Tile attention for KV cache locality | Custom MLIR passes |
| **Async memory ops** | Overlap compute with NVMe/CXL access | DMA scheduling |
| **Adaptive precision** | FP16 for recent, FP8/INT4 for old KV | Per-layer quantization |

---

## 📅 Proposed Meeting Series (16 Sessions)

### Phase 1: Foundations (Weeks 1-3)

| # | Theme | Topics | Lead |
|---|-------|--------|------|
| 1 | **Landscape** | Overview of AI-for-compiler space; key papers & industry efforts | TBD |
| 2 | **Learned Cost Models** | TVM/Halide cost models; training strategies; accuracy vs speed | TBD |
| 3 | **RL/Search for Scheduling** | AutoTVM, Ansor, Chameleon; action space design; sample efficiency | TBD |

### Phase 2: AI-Driven Optimization (Weeks 4-5)

| # | Theme | Topics | Lead |
|---|-------|--------|------|
| 4 | **LLM Kernel Generation** | AlphaDev, LLM4Compiler, prompt engineering for CUDA/Triton | TBD |
| 5 | **Autotuning & Superoptimization** | Distributed tuning, transfer learning, STOKE-style search | TBD |

### Phase 3: DSA Deep Dive (Weeks 6-8)

| # | Theme | Topics | Lead |
|---|-------|--------|------|
| 6 | **Low-bit DSA** | FP8/FP4/NVFP4 HW; compiler precision insertion; calibration | TBD |
| 7 | **Sparsity DSA** | 2:4 HW; sparse tensor compilers; MoE routing HW/SW | TBD |
| 8 | **Architecture Comparison** | SIMD/SIMT vs VLIW; TPU vs GPU vs NPU tradeoffs | TBD |

### Phase 4: Emerging Workloads (Weeks 9-10)

| # | Theme | Topics | Lead |
|---|-------|--------|------|
| 9 | **RAG & Vector DB** | ANN algorithms, vector search HW, retrieval-compute fusion | TBD |
| 10 | **Agentic & Long Context** | Speculative decode, KV cache management, dynamic batching | TBD |

### Phase 5: High TPS / Low Latency (Weeks 11-12)

| # | Theme | Topics | Lead |
|---|-------|--------|------|
| 11 | **SRAM-based Architectures** | Groq LPU, Cerebras WSE, SambaNova; why SRAM wins for decode | TBD |
| 12 | **Disaggregated Inference** | Dynamo (GPU+LPU), prefill/decode split, KV offload, MoE routing | TBD |

### Phase 6: Deployment Economics (Weeks 13-14)

| # | Theme | Topics | Lead |
|---|-------|--------|------|
| 13 | **Chip Configurations** | Vera Rubin 7-chip platform; DGX vs cloud vs DSA configs | TBD |
| 14 | **TCO & Decision Framework** | $/token analysis; batch size crossovers; hybrid deployment | TBD |

### Phase 7: Agent Memory & Large Context (Weeks 15-16) — NEW

| # | Theme | Topics | Lead |
|---|-------|--------|------|
| 15 | **Million-Token Context** | Attention architectures (linear, sparse, hybrid); KV cache strategies; ring attention | TBD |
| 16 | **Agent Memory Systems** | Memory stack design; RAG vs in-context; persistent KV; memory consolidation | TBD |

### Ongoing: Industry Sync

- **Post-GTC debrief** — Vera Rubin, Dynamo, NVFP4, Groq 3
- **Post-CGO highlights** — Compiler research frontiers
- **Hot Chips preview** — Silicon deep dives
- **MLSys recap** — Systems research trends

---

## 📚 Key Papers & Resources

### AI for Compilers
- *Learning to Optimize Tensor Programs* (TVM, Chen et al., 2018)
- *Ansor: Generating High-Performance Tensor Programs* (Zheng et al., 2020)
- *AlphaDev* (DeepMind, 2023) — RL for assembly optimization
- *Large Language Models for Compiler Optimization* (Meta, 2024)
- *Chameleon: Adaptive Code Optimization via RL* (2020)

### DSA & Low-bit
- *FP8 Formats for Deep Learning* (NVIDIA/ARM/Intel whitepaper, 2022)
- *Microscaling (MX) Data Formats* (OCP spec, 2023)
- *Accelerating Sparse Deep Neural Networks* (NVIDIA 2:4, 2021)
- *Groq Architecture* (ISCA 2020, 2022 updates)

### High TPS / SRAM Architectures
- *Groq: A Software-Defined Tensor Streaming Processor* (ISCA 2020)
- *Cerebras: Architecture for Accelerating DNN Training* (Hot Chips 2019)
- *NVIDIA Dynamo* (GTC 2026) — GPU + LPU disaggregated inference
- *Efficient Memory Management for LLM Serving with PagedAttention* (vLLM, 2023)
- *DistServe: Disaggregating Prefill and Decoding* (2024)
- *Splitwise: Efficient Generative LLM Inference* (2024)

### Deployment Economics
- *The Llama 3 Herd of Models* (Meta, 2024) — training infrastructure
- *Efficiently Scaling Transformer Inference* (Pope et al., 2022)
- *Orca: A Distributed Serving System for Transformer-Based Generative Models* (2022)
- NVIDIA DGX / HGX product specs
- Cloud GPU pricing analyses (various)

### Agent Memory & Long Context (NEW)
- *Ring Attention with Blockwise Transformers* (2023)
- *LongRoPE: Extending LLM Context Window Beyond 2M Tokens* (2024)
- *Infini-attention: Efficient Infinite Context Transformers* (Google, 2024)
- *Mamba: Linear-Time Sequence Modeling* (2023)
- *Jamba: A Hybrid Transformer-Mamba Language Model* (AI21, 2024)
- *Leave No Context Behind: Efficient Infinite Context with Compressive Memory* (2024)
- *MemGPT: Towards LLMs as Operating Systems* (2023)
- *RAPTOR: Recursive Abstractive Processing for Tree-Organized Retrieval* (2024)
- *HippoRAG: Neurobiologically Inspired Long-Term Memory for LLMs* (2024)

### Co-design
- *Once-for-All* (MIT HAN Lab) — HW-aware NAS
- *HAQ: Hardware-Aware Automated Quantization* (2019)
- *SpAtten: Efficient Sparse Attention Architecture* (2021)

### Emerging Workloads
- *Retrieval-Augmented Generation for Knowledge-Intensive NLP* (Lewis et al., 2020)
- *PagedAttention / vLLM* (2023)
- *Ring Attention* (2023)
- *Medusa / Speculative Decoding* (2023-2024)

---

## 🔧 Industry Events Calendar

| Event | Timing | Focus |
|-------|--------|-------|
| **GTC (NVIDIA)** | Mar 2025/2026 | Blackwell/Rubin, CUDA, FP4, Dynamo |
| **CGO** | Mar annually | Compiler/codegen research |
| **ASPLOS** | Mar/Apr | Systems + architecture |
| **MLSys** | May annually | ML systems research |
| **ISCA** | Jun annually | Computer architecture |
| **Hot Chips** | Aug annually | Silicon deep dives |
| **NeurIPS** | Dec annually | ML research + systems track |

---

## ✅ Action Items

- [ ] Confirm meeting cadence (weekly 1hr? biweekly 1.5hr?)
- [ ] Assign topic leads for first 3 sessions
- [ ] Set up shared reading list / slide repo
- [ ] Create calendar invites
- [ ] Deep dive on Groq LPU programming model (VLIW, not CUDA!)
- [ ] Analyze MoE expert placement strategies for LPU clusters
- [ ] Benchmark: GPU-only vs Dynamo disaggregated for various context lengths
- [ ] Build TCO calculator: $/token vs batch size vs latency target
- [ ] Survey real-world DSA deployments and published benchmarks
- [ ] Profile KV cache memory usage at 100K/500K/1M context (NEW)
- [ ] Compare linear attention (Mamba) vs sparse attention quality/speed (NEW)
- [ ] Design agent memory consolidation pipeline prototype (NEW)

---

## 📝 Notes

*This document is a living knowledge map. Update as discussions progress and new topics emerge.*

**Created:** 2026-03-06  
**Last Updated:** 2026-03-06  
**Group:** HWSW Codesign Meeting Plan  
**Contributors:** Lok, TBD
