# Mixed-Kernel Pipeline Profiling

Profile PTO-ISA mixed Cube/Vector kernels on Ascend950PR_9599 with `msprof op`, add `mark_stamp` instrumentation, and convert `trace.json` into sampled swim-lane SVG and stage timing CSV.

**Workflow**: Identify Stages → Place Stamps → Profile Run → Convert to SVG/CSV → Read Table → Correlate to Code → Optimize

---

## Quick Start by Agent Type

### Performance Agent — "Why is my mixed kernel slow?"
1. [Mixed-Kernel Profiling](mixed-kernel-profiling.md) — Full 9-step profiling workflow (stage identification, stamp placement, SVG/CSV conversion, optimization loop)
2. [Mark-Stamp Examples](mark_stamp_examples.md) — C++ instrumentation patterns, native pipe tid rules, tail fragment handling
3. [Trace Schema Notes](trace_schema_notes.md) — `trace.json` field reference and known quirks

### Architecture Agent — "I need to understand the profiling data"
1. [Mixed-Kernel Profiling](mixed-kernel-profiling.md) §1-4 — Stage model, stamp index contract, placement rules
2. [FlashAttention Stage Map](flash_attention_stage_map.md) — Concrete FA example with stage order and converter arguments

### Debug Agent — "My profiling output is wrong or empty"
1. [Mixed-Kernel Profiling](mixed-kernel-profiling.md) §5 — Verify stamp count, audit cores for completeness
2. [Trace Schema Notes](trace_schema_notes.md) — Known quirks (missing marks, overlapping pipes, scalar vs data-pipe stamps)

### Measurement Agent — "I need to collect profiling data"
1. [Mixed-Kernel Profiling](mixed-kernel-profiling.md) §5-6 — Prepare profiling run, convert trace to SVG/CSV
2. → [measurement/](../measurement/INDEX.md) for throughput measurement workflows

---

## Files

### [Mixed-Kernel Profiling Workflow](mixed-kernel-profiling.md)
**Purpose**: Complete 9-step workflow for profiling mixed Cube/Vector kernels

**Use when**:
- Profiling a pipelined mixed kernel on A5 hardware with `msprof op`
- Adding `mark_stamp` instrumentation to kernel source code
- Converting `trace.json` into sampled swim-lane SVG for bottleneck visualization
- Generating a stage timing CSV for quantitative bottleneck analysis
- Correlating SVG blocks back to source code locations
- Running the optimization loop (stamp → profile → analyze → optimize → re-profile)

**Key content**:
- §1: Stage identification by dependency boundaries (not source file layout)
- §3: Mark-stamp ID contract (12-bit IDs, stride = 4000 / stage_count)
- §4: Stamp placement rules (after operation, before dependency publish)
- §5: Profiling run preparation (single kernel, core audit, stamp verification)
- §6: `trace_to_swimlane_svg.py` converter usage and behavior
- §7: CSV bottleneck diagnosis (which engine dominates each stage)
- §8: SVG-to-code correlation procedure
- §9: Optimization loop (8-step iterative cycle)

**Companion tool**: [`trace_to_swimlane_svg.py`](scripts/trace_to_swimlane_svg.py)
```bash
python3 scripts/trace_to_swimlane_svg.py trace.json \
  --stage-names qk,p,pv,gu \
  --stage-engines 'qk:MTE2,MTE1,CUBE,Fixpipe;p:VECTOR,MTE3;pv:MTE2,MTE1,CUBE,Fixpipe;gu:VECTOR,MTE3' \
  --engine-stamp-tids 'MTE2:MTE2;MTE1:MTE1;CUBE:CUBE;Fixpipe:Fixpipe;VECTOR:VECTOR;MTE3:MTE3' \
  --core core1 \
  --samples-per-phase 6 \
  --out-svg trace_swimlane.svg \
  --out-csv trace_stage_table.csv
```

---

### [Mark-Stamp Instrumentation Examples](mark_stamp_examples.md)
**Purpose**: Practical examples for adding `mark_stamp` instrumentation to PTO-ISA kernels

**Use when**:
- Adding or adjusting `mark_stamp` calls in kernel source code
- Choosing which `tid` source to use for each engine lane
- Handling profiler tail fragments with `--post-stamp-tail-epsilon-us`
- Setting up the `PROFILE_STAMP` macro with `ENABLE_PROFILE_STAMP` compile guard

**Key content**:
- ID contract and macro template (FA-specific example; adapt enum names for other kernels)
- Per-pipe stamp placement pattern (PIPE_MTE2, PIPE_MTE1, PIPE_M, PIPE_FIX, PIPE_V, PIPE_MTE3)
- Native pipe `tid` rule: use `tid=MTE2` for MTE2 lane, `tid=CUBE` for CUBE lane, etc. (not scalar)
- Profiler tail fragment handling

---

### [FlashAttention Profiling Stage Map](flash_attention_stage_map.md)
**Purpose**: Concrete example of stage mapping for FlashAttention mixed kernels

**Use when**:
- Profiling an FA-like kernel and needing the standard `qk,p,pv,gu` stage order
- Setting converter arguments for the FA example
- Understanding FA-specific `MTE3` behavior (tail-only output store)
- Choosing a demo core after auditing native marks

**Key content**:
- Stage order table: `qk` (0..999), `p` (1000..1999), `pv` (2000..2999), `gu` (3000..3999)
- Converter `--stage-names`, `--stage-engines`, `--engine-stamp-tids` arguments
- FA-specific notes (MTE2 prefetch, MTE3/gu at tail, core audit results for core0 vs core1/core3)

**Note**: This is an example only. For a different mixed kernel, build the same table from its own dataflow and dependency boundaries.

---

### [msprof `trace.json` Schema Notes](trace_schema_notes.md)
**Purpose**: Reference for `trace.json` fields and known quirks when adjusting the converter

**Use when**:
- Changing the converter for a new trace variant
- Debugging unexpected converter output
- Understanding why active engine blocks contain multiple `MarkStamp` events
- Reasoning about stamp tid vs scalar stamp for lane splitting

**Key content**:
- Useful fields table: `name`, `ph`, `pid`, `tid`, `ts`, `dur`
- Known quirks: multi-stamp active blocks, missing marks per core, independent pipe overlap, scalar stamps vs data-pipe lanes, sampled panels vs full traces

---

## Converter Tool

### [`trace_to_swimlane_svg.py`](scripts/trace_to_swimlane_svg.py)

Python converter that transforms `msprof` `trace.json` into sampled swim-lane SVG and stage timing CSV.

**Key features**:
- Decodes `MarkStamp<ID>` into (stage, sample_id, logical_block)
- Splits engine active intervals at stamp boundaries
- Filters stamps by stage-to-engine mapping and stamp-tid-to-engine mapping
- Builds 4 sampled panels (head, steady, between-logical-blocks, tail)
- Renders SVG with dark theme, swim-lane layout, full metadata tooltips
- Writes CSV with per-stage engine timing (wall_us, mte2_us, cube_us, etc.)

**Key CLI flags**:
| Flag | Purpose |
|------|---------|
| `--stage-names` | Ordered stage enum names (e.g. `qk,p,pv,gu`) |
| `--stage-engines` | Stage → valid engine lanes mapping |
| `--engine-stamp-tids` | Engine lane → stamp tid source mapping |
| `--core` | Physical core to display (omit = busiest) |
| `--samples-per-phase` | Samples per sampled panel |
| `--stage-stride` | Override stride (default = floor(4000 / stage_count)) |
| `--full-trace` | Draw entire trace (debug only) |
| `--show-split-lines` | Show dashed stamp alignment lines |
| `--keep-empty-lanes` | Show all lanes even if inactive |
| `--post-stamp-tail-epsilon-us` | Drop post-stamp tails below threshold |
| `--out-svg` | Output SVG path |
| `--out-csv` | Output CSV path |

---

## Problem → Profiling Step Mapping

| Problem | Start here |
|---------|-----------|
| No stamps in trace.json | §5: Verify build has `ENABLE_PROFILE_STAMP`; check stamp count |
| Missing marks on one core | §5: Audit native marks per (core, tid, stage); choose complete core |
| SVG is too dense | §2: Use sampled panels; do not draw full trace |
| Wrong stage labels on lanes | §4: Check `--stage-engines` and `--engine-stamp-tids` |
| Unrelated engine labeled | §4: Stamps from one stage must not label unrelated engine lanes |
| Long blocks look too big | §4: Place stamps after operation, not before dependency publish |
| Tail fragments clutter SVG | [mark_stamp_examples.md](mark_stamp_examples.md) §Profiler Tail Fragment |
| Need bottleneck numbers first | §7: Read CSV before SVG |
| Correlate SVG block to source | §8: Decode stamp_id → stage → engine → source region |

---

## Workflow Integration

### Profiling Flow
1. **Identify Stages** → Split kernel by dependency boundaries
2. **Place Stamps** → `mark_stamp` after operations, before dependency publish
3. **Profile Run** → `msprof op --aic-metrics=PipeTimeline,Default` with one kernel
4. **Audit Cores** → Check native mark completeness; pick a complete core
5. **Convert** → `trace_to_swimlane_svg.py` with `--stage-names`, `--stage-engines`, `--engine-stamp-tids`
6. **Read CSV** → Identify bottleneck engine per stage
7. **Inspect SVG** → Understand overlap, gaps, and pipeline behavior
8. **Correlate to Code** → Decode stamp_id → find source region
9. **Optimize** → Change one variable, re-profile, compare

### Relationship to Other Domains
- → [performance/](../performance/INDEX.md) — Simulator PMU log analysis, cycle prediction, pipeline reconstruction
- → [measurement/](../measurement/INDEX.md) — Throughput measurement (EPC) for individual instructions
- → [debugging/](../debugging/INDEX.md) — Correctness debugging (UB overlap, predicates, cross-core)
- → [architecture/](../architecture/INDEX.md) — A5 AI Core architecture, memory hierarchy, pipeline details

## Related Documentation

- [performance/msprof-simulator-profiling.md](../performance/msprof-simulator-profiling.md) — `msprof op simulator` setup (SIM mode, not hardware profiling with mark_stamp)
- [pto-isa/torch_jit/](../pto-isa/torch_jit/INDEX.md) — PTO kernel Python callable and msprof profiling from Python
