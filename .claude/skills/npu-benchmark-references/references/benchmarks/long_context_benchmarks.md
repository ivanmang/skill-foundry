# Long Context Benchmarks Deep Dive

Detailed analysis of benchmarks for evaluating 128K+ token context handling.

---

## 1. Why Long Context Matters

### Real-World Use Cases

| Use Case | Typical Context | Challenge |
|----------|-----------------|-----------|
| **Codebase understanding** | 50K-500K tokens | Multi-file reasoning |
| **Document analysis** | 10K-100K tokens | Multi-doc QA |
| **Conversation history** | 10K-50K tokens | Memory recall |
| **RAG with full docs** | 50K-200K tokens | Retrieval + reasoning |
| **Book/paper analysis** | 100K-1M tokens | Long-range deps |

### The Gap: Claimed vs Effective Context

```
Model claims: "128K context window"
Reality:
- Perfect at 4K
- Good at 16K  
- Degraded at 32K
- Broken at 64K+

RULER benchmark exposes this gap.
```

---

## 2. RULER (NVIDIA)

### Overview

| Property | Value |
|----------|-------|
| **Paper** | "What's the Real Context Size of Your Long-Context LMs?" |
| **Authors** | Hsieh et al. (NVIDIA) |
| **GitHub** | https://github.com/NVIDIA/RULER |
| **Conference** | COLM 2024 |
| **Context range** | 4K → 128K+ |

### Task Categories

#### 2.1 Retrieval (NIAH Variants)

| Task | Description | Difficulty |
|------|-------------|------------|
| **NIAH Single** | Find one needle | Easy |
| **NIAH Multi-Keys** | Find multiple different needles | Medium |
| **NIAH Multi-Values** | Find values for multiple keys | Medium |
| **NIAH Multi-Query** | Answer multiple questions | Hard |

```
Example (NIAH Single):
Context: [padding...] The capital of France is Paris. [padding...]
Query: What is the capital of France?
Expected: Paris
```

```
Example (NIAH Multi-Keys @ 3 needles):
Context: 
  [padding...] Key1: Value1 [padding...]
  [padding...] Key2: Value2 [padding...]
  [padding...] Key3: Value3 [padding...]
Query: What are the values for Key1, Key2, Key3?
Expected: Value1, Value2, Value3
```

#### 2.2 Multi-Hop Reasoning

| Task | Description |
|------|-------------|
| **Variable Tracking** | Track value through multiple assignments |

```
Example:
X = 1
Y = X
Z = Y
X = 5
W = Z
Query: What is W?
Expected: 1 (not 5 — track the chain)
```

#### 2.3 Aggregation

| Task | Description |
|------|-------------|
| **CWE** | Common Word Extraction — find words appearing in all lists |
| **FWE** | Frequent Word Extraction — find most frequent words |

```
Example (CWE):
List 1: apple, banana, cherry
List 2: banana, date, elderberry
List 3: banana, fig, grape
Query: What word appears in all lists?
Expected: banana
```

#### 2.4 QA

| Task | Description |
|------|-------------|
| **HotpotQA** | Multi-hop reasoning over Wikipedia |
| **SQuAD** | Reading comprehension |

### Key Findings

```
Model performance degradation (128K claimed):

Context   | GPT-4    | Claude-2 | Llama-2  |
----------|----------|----------|----------|
4K        | 98%      | 97%      | 95%      |
16K       | 95%      | 93%      | 88%      |
32K       | 90%      | 85%      | 72%      |
64K       | 82%      | 70%      | 45%      |
128K      | 68%      | 55%      | 20%      |

"128K context" ≠ "128K effective context"
```

### Running RULER

```bash
git clone https://github.com/NVIDIA/RULER.git
cd RULER

# Install
pip install -e .

# Run benchmark
python -m ruler.run \
    --model_name meta-llama/Llama-2-70b-chat-hf \
    --tokenizer_name meta-llama/Llama-2-70b-chat-hf \
    --max_seq_length 32768 \
    --task niah_single \
    --num_samples 100
```

---

## 3. LongBench v2

### Overview

| Property | Value |
|----------|-------|
| **URL** | https://longbench2.github.io/ |
| **Context** | 8K → 2M words |
| **Tasks** | 6 categories, 503 samples |
| **Focus** | Real-world applications |

### Task Categories

| Category | Tasks | Context |
|----------|-------|---------|
| **Single-Doc QA** | Qasper, MultifieldQA, NarrativeQA | 10K-50K |
| **Multi-Doc QA** | HotpotQA, 2WikiMQA, Musique | 20K-100K |
| **Summarization** | GovReport, QMSum, MultiNews | 10K-50K |
| **Few-Shot** | TREC, TriviaQA, SAMSum | 5K-20K |
| **Synthetic** | PassageCount, PassageRetrieval | 10K-100K |
| **Code** | LCC, RepoBench-P | 10K-50K |

### Metrics

- **Accuracy** — Exact match / F1
- **Faithfulness** — Output grounded in context
- **Completeness** — All relevant info included

---

## 4. Needle-in-a-Haystack (NIAH)

### Classic Implementation

```python
def create_niah_prompt(context_length, needle_position, needle, haystack_char="X"):
    # Create haystack
    haystack = haystack_char * context_length
    
    # Insert needle at position
    insert_pos = int(needle_position * len(haystack))
    context = haystack[:insert_pos] + needle + haystack[insert_pos:]
    
    return context

# Example
needle = "The secret password is 'opensesame'."
prompt = create_niah_prompt(
    context_length=100000,
    needle_position=0.5,  # Middle
    needle=needle
)
query = "What is the secret password?"
```

### Pressure Test (Position Sweep)

```python
positions = [0.0, 0.1, 0.2, ..., 1.0]  # 0% to 100% depth
lengths = [4096, 8192, 16384, 32768, 65536, 131072]

for length in lengths:
    for position in positions:
        accuracy = test_niah(model, length, position)
        heatmap[length][position] = accuracy
```

**Result: Heatmap showing model's "attention span"**

```
Depth    | 4K   8K   16K  32K  64K  128K |
---------|--------------------------------|
0%       | ✓    ✓    ✓    ✓    ✓    ✓    | (easy - start)
25%      | ✓    ✓    ✓    ✓    ✓    ⚠    |
50%      | ✓    ✓    ✓    ✓    ⚠    ✗    |
75%      | ✓    ✓    ✓    ⚠    ✗    ✗    |
100%     | ✓    ✓    ✓    ✓    ✓    ⚠    | (easy - end)
```

---

## 5. ∞Bench (InftyBench)

### Overview

| Property | Value |
|----------|-------|
| **Range** | 128K → 1M+ tokens |
| **Focus** | Beyond standard context limits |

### Tasks

| Task | Max Length | Type |
|------|------------|------|
| **Retrieve.PassKey** | 1M | Retrieval |
| **Retrieve.Number** | 1M | Retrieval |
| **Retrieve.KV** | 1M | Key-value |
| **Math.Find** | 500K | Computation |
| **Math.Calc** | 500K | Computation |
| **Code.Debug** | 500K | Reasoning |
| **Code.Run** | 500K | Execution trace |

---

## 6. HELM Long Context

### Overview

| Property | Value |
|----------|-------|
| **Org** | Stanford CRFM |
| **URL** | https://crfm.stanford.edu/helm/ |
| **Range** | 128K → 10M |

### Models Tested (2025)

```
Gemini 1.5 Pro (10M context)
Gemini 1.5 Flash (1M context)
Claude 3.5 Sonnet (200K context)
GPT-4o (128K context)
Llama 3.1 405B (128K context)
```

### Findings

- Performance degrades non-linearly with context
- Position bias: Start and end recalled better than middle
- Task complexity matters: Simple retrieval ≠ reasoning

---

## 7. OpenClaw-Relevant Metrics

### Use Case: Multi-Day Coding Assistant

```
Context components:
├── MEMORY.md (3K tokens)
├── Daily notes (5K tokens)
├── Current codebase (20K-100K tokens)
├── Chat history (10K tokens)
├── Tool outputs (variable)
└── Total: 40K-120K typical
```

### Relevant Benchmarks

| Benchmark | Relevance | Why |
|-----------|-----------|-----|
| **RULER NIAH** | High | Memory recall |
| **RULER VarTrack** | High | State tracking |
| **LongBench Code** | High | Code understanding |
| **LongBench MultiDoc** | Medium | Multi-file reasoning |

### Custom Evaluation Ideas

```python
# Memory recall test
def test_memory_recall(model, memory_content, chat_history):
    """
    Given memory file and recent chat, can model recall:
    - User preferences
    - Previous decisions
    - Project context
    """
    prompt = f"""
    <memory>
    {memory_content}
    </memory>
    
    <chat_history>
    {chat_history}
    </chat_history>
    
    Question: What did we decide about the database schema last week?
    """
    return model(prompt)

# State tracking test  
def test_state_tracking(model, code_changes):
    """
    Given sequence of code changes, can model track:
    - Current file state
    - Variable values
    - Function dependencies
    """
    ...
```

---

## 8. Benchmark Comparison

| Benchmark | Synthetic | Real-World | Max Length | Focus |
|-----------|-----------|------------|------------|-------|
| **RULER** | ✅ | ❌ | 128K+ | Retrieval, reasoning |
| **LongBench v2** | ❌ | ✅ | 2M | Applications |
| **NIAH** | ✅ | ❌ | ∞ | Pure retrieval |
| **∞Bench** | ✅ | ❌ | 1M+ | Extreme length |
| **HELM LC** | Mix | Mix | 10M | Comprehensive |

### Recommendation by Use Case

| Use Case | Primary | Secondary |
|----------|---------|-----------|
| **Model selection** | RULER | LongBench v2 |
| **RAG system** | LongBench Multi-Doc | RULER |
| **Code assistant** | LongBench Code | RULER VarTrack |
| **Conversation** | RULER NIAH | Custom memory test |
| **Research** | HELM | All |

---

## 9. Key Insights

### Lost in the Middle

**Problem:** Models attend better to start and end of context.

```
Attention distribution:
[START] ████████░░░░░░░░░░░░░░████████ [END]
        ↑ high                      ↑ high
              ↓ low (middle)
```

**Mitigation:**
- Put important info at start/end
- Use structured markers
- Chunked retrieval + summarization

### Effective vs Claimed Context

```
Rule of thumb:
Effective context ≈ Claimed context / 2 to 4

If model claims 128K:
- Reliable for retrieval: ~32K-64K
- Reliable for reasoning: ~16K-32K
```

### Context Utilization Strategies

1. **Hierarchical summarization** — Long doc → summaries → detail on demand
2. **Retrieval augmentation** — Only include relevant chunks
3. **Structured memory** — Use headers, tags, timestamps
4. **Sliding window** — Keep recent + key past info
