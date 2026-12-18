# Correctness Debugging Guides

Systematic approaches to diagnosing functional correctness issues on Ascend A5 (Ascend910_9599) architecture.
Covers golden mismatch root-cause analysis, UB/predicate bugs, cross-core SSBUF communication, and mask-controlled op quirks.

> **Scope note**: This folder focuses on **correctness debugging** — "my kernel output is wrong."
> For **performance analysis** (why is it slow?), see [performance/](../performance/INDEX.md).
> For **hardware architecture** reference, see [architecture/](../architecture/INDEX.md).
> For **throughput measurement** workflows, see [measurement/](../measurement/INDEX.md).

> **Note on FA4 specificity**: The `fa4/` subfolder uses FlashAttention-4 as its concrete case study. The methodology (control-flow branching debug, cross-core skip decision passing) generalizes to any conditional kernel with inter-core communication. Use labels like "skip-rescale" → "conditional branch" and "FA4 tile" → "your kernel tile" to apply these patterns elsewhere.

---

## Quick Start by Agent Type

### Debug Agent — "My kernel output is wrong"
1. [Testcase Debugger](testcase-debugger.md) — Golden mismatch root cause workflow
2. [UB/Predicate Debugging](ub-predicate-debugging.md) — Buffer overlap, alignment, predicate mask bugs
3. [SSBUF Debug](ssbuf-debug.md) — Cross-core communication deadlocks and corruption
4. [A2/A3 Mask-Controlled Ops](a2a3-mask-controlled-ops.md) — Mask-controlled op overlap with multiple repeats

### FA4 Debug Agent — "FA4 conditional rescaling is wrong"
1. [FA4 Main Guide](fa4/conditional-rescaling-debug.md) — Per-vec vs per-warp branching analysis
2. [FA4 Quick Reference](fa4/conditional-rescaling-quick-ref.md) — Condensed decision table
3. [FA4 Simulation Debug](fa4/simulation-skip-rescale-debug.md) — Simulator-level debugging

### Performance Agent (debugging path)
1. Start at [performance/log-analysis.md](../performance/log-analysis.md) — Identify PMU bottleneck
2. Then [performance/pipeline-reconstruction.md](../performance/pipeline-reconstruction.md) — Map to source stages
3. If cross-core sync is the culprit → [SSBUF Debug](ssbuf-debug.md) here

---

## Files

### [Testcase Debugger](testcase-debugger.md)
**Purpose**: Debug PTO ST testcase failures by correlating golden, kernel, and runtime logs

**Contributor**: Omar

**Use when**:
- Investigating golden mismatch, crash, hang, or unexpected output
- Correlating gen_data.py, kernel code, and simulator logs
- Finding first divergence point in GM output

**Key content**:

#### Log Reference Table
| File | Purpose |
|------|---------|
| `biu.brif.rd_log.dump` | GM read trace |
| `biu.bwif.wr_log.dump` | GM write trace |
| `instr_log.dump` / `instr_popped_log.dump` | Instruction flow |
| `rvec_pv.dump` | Per-instruction operand trace |
| `ub.rd_log.dump` / `ub.wr_log.dump` / `ub.dump` | UB access traces |
| `exu_log.dump` | Execution unit activity |
| Cube L1 logs | Cube core debugging |

#### Debug Workflow
1. Establish expected math (gen_data.py + kernel)
2. Identify output region in GM
3. Compare output writes against golden
4. Trace back to first bad compute
5. Verify data movement setup
6. Classify root cause

#### Correctness Debug Recipes
- Wrong Output Value
- UB Access Issues
- Predicate (Pg) Issues
- Wrong GM Output Layout

---

### [UB Layout & Predicate Debugging](ub-predicate-debugging.md)
**Purpose**: Debug data corruption from UB buffer overlap, misaligned addresses, and incorrect predicate masks

**Contributor**: Omar

**Use when**:
- Test output has errors in a specific spatial region while the rest passes
- Errors correlate with alignment boundaries (64, 256, 2048)
- Errors appear only for non-VL-aligned dimensions (e.g., 31×256 but not 32×64)
- E8M0 passes but FP8 fails (or vice versa), suggesting an intermediate buffer issue

**Key content**:
- UB footprint calculation with VL-alignment (NORM_B32 writes full VL)
- NZ footprint requires ceiling rows to 16
- 32-byte alignment for all UB addresses
- Overlap detection workflow
- Predicate debugging: `CreatePredicate` / `plt_b32` with `POST_UPDATE`
- **DINTLV_B16 predicate bug pattern** (April 2026): round-robin even/odd distribution breaks sequential `CreatePredicate` assumptions
- Data transformation chains: `vintlv` + predicate interaction

**Cross-references**:
- → [architecture/isa-reference.md](../architecture/isa-reference.md) for distribution mode details
- → [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) for LSU/EXU pipeline context

---

### [SSBUF Debug](ssbuf-debug.md)
**Purpose**: Implement and debug cross-core communication via SSBUF (Shared Synchronization Buffer)

**Use when**:
- Passing skip decisions or control data between Vector and Cube cores
- Debugging deadlocks in cross-core synchronization
- Investigating data corruption in SSBUF payloads
- Analyzing control path overhead (`scalar_wait_sync_stall`)

**Architecture**:

```
┌─────────────────────────────────────────────────────────────┐
│                        AI Core                               │
├─────────────┬─────────────┬─────────────┬──────────────────┤
│   Vec Core  │   Vec Core  │ Cube Core   │   Scalar Unit    │
│     0       │     1       │             │                  │
├─────────────┴─────────────┴─────────────┴──────────────────┤
│                      SSBUF (Shared Buffer)                  │
│  - Vec0 at 0x00, Vec1 at 0x40 (Cube perspective)           │
│  - Write: Vec cores write control payloads                  │
│  - Read: Cube core reads combined decisions                 │
├─────────────────────────────────────────────────────────────┤
│                     FFTS (Flag Registers)                   │
│  - set_intra_block / wait_intra_block synchronization       │
└─────────────────────────────────────────────────────────────┘
```

**Implementation checklist**:

Producer (Vec):
1. Write payload to SSBUF slot
2. Signal completion via `set_intra_block(PIPE_S, sync_id)`

Consumer (Cube):
1. Wait for both Vec lanes via `wait_intra_block(PIPE_S, sync_id)` and `sync_id+16`
2. Read and combine payloads from Vec0 and Vec1 slots
3. Validate sentinel to detect corruption

**Debug methodology**:
1. Add debug buffers to GM
2. Register addresses in `device_addrs.toml`
3. Extract from BIU write log when host WriteFile doesn't work
4. Validate sentinel, tile_id, and skip decisions

**Common issues**:

| Issue | Root Cause | Check |
|-------|-----------|-------|
| Deadlock | set/wait pairing mismatch | sync_id correctness, ring size |
| Data corruption | Ring slot calculation error | Race conditions, address offsets |
| Stall increase | `wait_intra_block(PIPE_S, ...)` blocks Scalar | `scalar_wait_sync_stall` counter |
| Vec0/Vec1 disagreement | Algorithm bug or tile_id mismatch | Compare payloads from both slots |

**Performance analysis**:
- Benefits: SIMD/FIXP cycles saved, payload queue stalls reduced
- Overhead: `scalar_wait_sync_stall`, `scalar_busy`, ring management
- Net = Benefits - Overhead (scales with sequence length)

**Case study**: FlashAttention-4 skip-rescale optimization

---

### [A2/A3 Mask-Controlled Operations Overlap](a2a3-mask-controlled-ops.md)
**Purpose**: Debug data corruption caused by mask-controlled vector ops (`vand`, `vector_dup`, `vor`, `vnot`) overlapping between consecutive hardware repeats on A2/A3

**Use when**:
- vand/vor/vector_dup produce wrong results with multiple repeats and hwStride < mask width
- GenCastCallFp16ToInt8_NonSatTorch fails for tiles where srcRepeatStride >= 4 (e.g., 8×128)
- TCvtTail remainder path corrupts data when numRemainPerLine > 64 elements
- Need to distinguish mask-controlled vs stride-controlled instructions

**Key content**:
- Mask-controlled vs stride-controlled instruction classification table
- Root cause: `mask_elements > repeatStride * elemsPerBlock` causes overlap
- Fix pattern: `SetContinuousMask(elemsPerHwRepeat)` before mask-controlled ops
- A2/A3 constraint: no `get_vector_mask()` — mask register is write-only

---

### [FA4 Conditional Rescaling](fa4/INDEX.md)
**Purpose**: Debug FlashAttention-4 conditional rescaling mismatches between kernel and golden

**Use when**:
- Kernel and golden diverge on global_max or exp_max updates
- Interleaved skip-rescale and rescale paths fail correctness
- Vec-core granularity and warp-level logic mismatch

**Included references**:
- [FA4 Main Guide](fa4/conditional-rescaling-debug.md) — Full analysis
- [FA4 Quick Reference](fa4/conditional-rescaling-quick-ref.md) — Condensed decision table
- [FA4 Simulation Debug](fa4/simulation-skip-rescale-debug.md) — Simulator-level debugging
- [FA4 Session Log](fa4/session-log-2026-04-02.md) — Debugging session record

---

## Key A5 Constants

| Constant | Typical Value | Purpose |
|----------|---------------|---------|
| Ring Size | 6-8 | SSBUF slots (must > pipeline depth) |
| FFTS Flag Base | 10 | Vec0 flags 10-15, Vec1 flags 26-31 |
| Vec0 SSBUF Base | 0x00 | Vec0 payload start address |
| Vec1 SSBUF Base | 0x40 | Vec1 payload start address |
| Sentinel | 0xDEADBEEF | Corruption detection marker |

## Log Extraction Commands

```bash
# PMU stall comparison (cross-core overhead)
grep "scalar_wait_sync_stall" build/*_su_perf_summary_log

# SSBUF message sequence
grep "Address" build/core0.ssb.wr_log.dump | head -20

# GM output extraction (for correctness check)
grep "wr_data" build/core0.biu.bwif.wr_log.dump | head -20

# UB access trace (check for overlaps)
grep "wr_addr" build/core0.veccore0.ub.wr_log.dump | sort -t: -k2 -n

# Instruction operand trace
grep "VADD\|VMUL\|VCVT" build/core0.veccore0.rvec_pv.dump | head -20

# Enable full debug dumps (275+ file types)
export CAMODEL_LOG_PATH=/path/to/output/dir
```

## Workflow Integration

### Functional debugging workflow
1. **[Testcase Debugger](testcase-debugger.md)** — Establish expected math, find first divergence
2. **[UB/Predicate](ub-predicate-debugging.md)** — If errors are spatial or alignment-correlated
3. **[SSBUF Debug](ssbuf-debug.md)** — If cross-core control data is corrupted
4. **[A2/A3 Mask Ops](a2a3-mask-controlled-ops.md)** — If mask-controlled ops with multiple repeats

### Performance → Debugging crossover
1. Start at [performance/log-analysis.md](../performance/log-analysis.md) — Identify PMU bottleneck
2. [performance/pipeline-reconstruction.md](../performance/pipeline-reconstruction.md) — Map to source stages
3. If `scalar_wait_sync_stall` dominates → [SSBUF Debug](ssbuf-debug.md)

## Related Documentation

- [case-writing/](../case-writing/INDEX.md) — Writing kernels and test cases from scratch (load/store dist modes, VF patterns)
- [architecture/](../architecture/INDEX.md) — Hardware reference (AI Core, pipeline, ISA)
- [performance/](../performance/INDEX.md) — Performance analysis, log analysis, case studies
- [measurement/](../measurement/INDEX.md) — Throughput measurement and simulator verification
- [workflows/debugger.md](../workflows/debugger.md) — Simplified ST testcase debugging workflow
- [pto-isa/testing/INDEX.md](../pto-isa/testing/INDEX.md) — General testing guidance

## Legacy Navigation

Files previously in this folder have been reorganized:

| Old Path | New Location |
|----------|-------------|
| `a5-architecture.md` | [architecture/a5-core.md](../architecture/a5-core.md) |
| `a5-vector-pipeline.md` | [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) |
| `low-level-isa-reference.md` | [architecture/isa-reference.md](../architecture/isa-reference.md) |
| `a5-performance-prediction.md` | [performance/prediction.md](../performance/prediction.md) |
| `a5-validated-results.md` | [performance/validated-results.md](../performance/validated-results.md) |
| `a5_vec_perf_predictor.py` | [performance/predictor.py](../performance/predictor.py) |
| `log-analysis.md` | [performance/log-analysis.md](../performance/log-analysis.md) |
| `vf-latency-extraction.md` | [performance/vf-latency.md](../performance/vf-latency.md) |
| `pipeline-reconstruction.md` | [performance/pipeline-reconstruction.md](../performance/pipeline-reconstruction.md) |
| `case-studies/` | [performance/case-studies/](../performance/case-studies/INDEX.md) |
| `a5-instr-throughput.md` | [measurement/a5-throughput.md](../measurement/a5-throughput.md) |
| `a2a3-instr-throughput.md` | [measurement/a2a3-throughput.md](../measurement/a2a3-throughput.md) |
| `throughput-sweep.md` | [measurement/throughput-sweep.md](../measurement/throughput-sweep.md) |
| `camodel-isa-verification.md` | [measurement/camodel-verification.md](../measurement/camodel-verification.md) |
| `a5-vector-unit-pipeline-model.md` | Split across architecture/ and performance/ |
| `fa-kernel-analysis.md` | [performance/case-studies/](../performance/case-studies/INDEX.md) |

### [Cube Buffer-ID Sync Failures](cube-bufid-mismatch.md)
**Purpose**: Debug get_buf/rls_buf sync failures in cube matmul kernels (CPU passes, A5 sim fails)

**Contributor**: AI assistant (2026-04-21)

**Use when**:
- CPU sim passes but A5 sim fails with ~50% bad elements
- Using get_buf/rls_buf in a cube kernel (L1/L0A/L0B/L0C pipeline)
- TSTORE of AccTile gives wrong results

**Key content**:
- Correct pipe pairings: MTE2↔MTE1 (L1), MTE1↔PIPE_M (L0A/B), PIPE_M↔PIPE_FIX (L0C)
- TSTORE AccTile uses PIPE_FIX not PIPE_MTE3
- How to read core0.cubecore0.instr_log.dump for speculative acquisition
- Ordering rule: get_buf<PIPE_M>(id_l0) must precede get_buf<PIPE_M>(C_BUF_ID)
