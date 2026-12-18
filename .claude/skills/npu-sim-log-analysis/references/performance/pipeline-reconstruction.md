# Pipeline Interval Reconstruction from A5 Logs

Standalone methodology for reconstructing source-code-aligned pipeline intervals from large simulator logs.

## When to Use

Use this guide when you need to:

- map raw instruction logs back to source-code pipeline stages
- decide whether an interval should be defined by compute instructions or sync points
- separate real compute body from sync-bounded activity
- assign cross-core events to the correct logical tile
- explain overlaps, missing end markers, or skip-path special cases without inventing fake timing

This guide was distilled from FlashAttention-4 skip-rescale timeline analysis on Ascend A5, but the method is intended to generalize to other multi-pipe kernels.

## Goal

The target is not "draw a nice chart". The target is:

- one interval = one source-code stage meaning
- interval boundaries backed by the strongest available evidence
- fallback decisions visible instead of hidden
- overlap handled as a real hardware behavior, not treated as an error by default

## Log Inputs You Usually Need

Do not start interval reconstruction by reading every log equally. Most timeline work only needs a small subset as primary evidence and a few others as supporting evidence.

### Core log files

| File | Primary use | Why it matters for interval reconstruction |
|------|-------------|--------------------------------------------|
| `core0_summary_log` | run status, total cycles | Confirms completion and gives `kernel_ticks` for the end-to-end critical path |
| `core0.*.instr_popped_log.dump` | issue / dispatch timing | Useful for understanding when an instruction entered the pipe |
| `core0.*.instr_log.dump` | completion timing | Primary source for stage completion windows and overlap analysis |
| `core0.ssb.wr_log.dump` | producer-side SSBUF publish | Shows when Vec or another producer made control or data visible |
| `core0.ssb.rd_log.dump` | consumer-side SSBUF receive | Verifies that the consumer observed the intended publish |
| `core0.veccore0_su_perf_summary_log` | Vec0 PMU summary | Tells whether stalls or busy counters support the reconstructed story |
| `core0.veccore1_su_perf_summary_log` | Vec1 PMU summary | Same as above for the second Vec lane |
| `core0.cubecore0_su_perf_summary_log` | Cube PMU summary | Helps explain Cube-side wait or compute pressure |
| `core0.biu.bwif.wr_log.dump` | GM buffer writes | Useful when you must verify dataflow or extract debug outputs |

### Primary vs supporting evidence

For interval reconstruction, prefer:

- `instr_log.dump` as the primary evidence for completion-aligned stage windows
- `instr_popped_log.dump` as supporting evidence for start-side issue behavior
- `ssb.wr_log.dump` and `ssb.rd_log.dump` for cross-core publish / wait semantics

Use PMU summaries and BIU logs as supporting evidence, not as the direct source of interval boundaries.

### Issue time vs completion time

This distinction is critical:

- `instr_popped_log.dump` tells you when an instruction was dispatched or popped into the pipeline
- `instr_log.dump` tells you when that instruction completed

Use completion logs when you need:

- stage overlap
- publish readiness
- downstream visibility
- end-of-stage windows

Use issue logs when you need:

- front-end launch ordering
- whether a pipe was fed early but blocked later
- additional context for why a completion-aligned interval starts "late"

If the two disagree, do not force them into one timestamp. They answer different questions.

## Quick Problem -> Log Mapping

When the timeline still looks wrong, use this mapping to decide what to inspect next.

| Problem | Check first | What to look for |
|---------|-------------|------------------|
| A stage looks too long | `instr_log.dump` | Whether the interval accidentally used a sync envelope instead of a compute body |
| A stage looks missing | `instr_log.dump`, `instr_popped_log.dump` | Whether issue exists but completion anchor is missing or misclassified |
| Producer / consumer pairing looks wrong | `ssb.wr_log.dump`, `ssb.rd_log.dump` | Sync ID normalization, write/read parity, publish ordering |
| Skip control seems delayed | `ssb.*`, scalar instructions in `instr_log.dump` | Distinguish signal arrival from scalar control effect |
| Critical path changed after optimization | `core0_summary_log`, `*_su_perf_summary_log` | `kernel_ticks`, stall redistribution, newly exposed bottleneck |
| Output is wrong even though timing looks plausible | `biu.bwif.wr_log.dump` | Buffer addresses, write order, extracted debug payload |

## PMU Metrics That Help Explain a Timeline

PMU counters usually do not define interval boundaries, but they are useful for validating whether a reconstructed timeline makes sense.

| Metric | Meaning | How it helps |
|--------|---------|--------------|
| `kernel_ticks` | total critical-path cycles | Confirms whether your timeline explains the end-to-end runtime |
| `scalar_wait_sync_stall` | sync wait cycles | Supports claims that a stage spends time blocked on synchronization |
| `scalar_busy` | scalar control activity | Helps explain control-heavy paths such as skip handling |
| `bar_all_stall` | barrier wait cycles | Indicates inter-pipe or barrier pressure beyond one local wait |
| `vec_payloadQ_stall` | Vec queue backpressure | Useful when Vec bodies appear sparse because they are starved or blocked |
| `cube_payloadQ_stall` | Cube queue backpressure | Useful when Cube launch cadence is slower than expected |
| `fixp_cubecore0_busy_cycle` | Cube FIXP activity | Supports whether a Cube interval should really contain FIXP-heavy work |
| `SIMD busy / MTE2 busy / MTE3 busy` | compute vs memory utilization | Helps decide whether the bottleneck story is compute-bound or transfer-bound |

## Minimal Workflow Before Reconstructing Intervals

A practical starting sequence is:

1. Read `core0_summary_log` to confirm the run completed and record `kernel_ticks`.
2. Read the relevant `instr_log.dump` files for the owning pipes you want to reconstruct.
3. Read `instr_popped_log.dump` only after the completion-side picture is roughly understood.
4. Add `ssb.wr_log.dump` and `ssb.rd_log.dump` when the stage crosses cores or uses control-path signaling.
5. Add `biu.bwif.wr_log.dump` only if you need functional output confirmation or debug-buffer extraction.

This keeps the reconstruction grounded in the logs that actually define stage timing, rather than getting lost in secondary artifacts too early.

## Core Principle: Separate `body` from `envelope`

Never use one interval definition for every purpose.

- **Body** = the dense arithmetic region that represents real compute work on the owning unit
- **Envelope** = the broader sync-bounded region covering wait, handoff, queue release, publish, or control propagation

Use `body` to answer:

- how much real compute happened?
- where is the arithmetic payload?

Use `envelope` to answer:

- when was this stage logically active?
- when did it hold the pipeline or resource dependency?

The most common mistake is to plot an envelope and label it as compute. This makes stages such as `compute_p` or `compute_gu` look much longer than the actual math body.

## Evidence Hierarchy

When reconstructing one pipeline stage, trust evidence in this order:

1. Real compute instructions on the owning pipe
2. Semantic sync events
3. Structured fallback anchors
4. Last-resort inferred duration

### 1. Real compute instructions

Use these whenever the stage performs arithmetic and the log exposes the owning pipe clearly.

- `VEC` clusters for vector arithmetic stages such as `compute_p` and `compute_gu`
- `MMAD` and `FIXP` for Cube stages such as `compute_qk` and `compute_pv`

### 2. Semantic sync events

Use `SET` and `WAIT` to recover:

- producer -> consumer ownership transfer
- publish points
- ready points
- wait shells
- externally visible control events

### 3. Structured fallback anchors

Use these only when direct end evidence is absent:

- next `MMAD`
- next stage publish
- control-effect instructions after a wait

### 4. Inferred duration

Only use inferred duration as a last resort. It must be labeled explicitly. Never silently present an inferred end as if it were direct instruction evidence.

## Rule 1: Use Compute Instructions for Real Compute Bodies

If the question is "where is the stage really computing?", use compute instructions, not sync boundaries.

### Vec arithmetic stages

Typical examples:

- `compute_p`
- `compute_gu`

Recommended procedure:

1. Use sync semantics to identify the legal interval where the stage may live.
2. Collect `VEC` activity inside that interval.
3. Group dense `VEC` activity into clusters.
4. Choose the cluster that matches the source-code stage semantics.

#### `compute_p`

Practical rule:

- interval start = previous publish or first Vec activity of that tile
- interval end = tile's `sm2pvSync` publish
- body = the last dense `VEC` cluster before publish

Why the last cluster:

- earlier activity may include setup or residual work
- the final dense cluster is usually what directly produces the published result

#### `compute_gu`

Practical rule:

- interval start = `pv2guSync` readiness or Cube publish for that logical tile
- interval end = explicit GU publish if available, otherwise the next `P` publish
- body = the dense `VEC` cluster representing the actual GU math

Critical warning:

- do not label the whole `wait_pv -> set_pvub` interval as `GU body`
- that region is a GU envelope, not guaranteed to be pure compute

### Cube arithmetic stages

Typical examples:

- `compute_qk`
- `compute_pv`

Recommended procedure:

- use `MMAD` as the preferred start anchor
- use `FIXP` as the preferred end anchor when the code clearly finalizes or transforms the result there

#### Skip-path `PV` without `FIXP`

If the skip path keeps the result resident and omits a normal `FIXP`, do not relabel the stage as "no PV".

Instead:

- keep it as a real `PV` stage
- prefer `skip effect` as the end anchor
- otherwise use the publish point
- use the next `MMAD` only as a final fallback

The key rule is semantic fidelity to source code, not syntactic insistence on seeing a `FIXP` every time.

## Rule 2: Use Sync Points for Ownership Transfer and Envelopes

If the question is "when can the consumer proceed?" or "when does the effect become visible?", use sync points.

Good uses of `SET` and `WAIT`:

- `sm2pvSync`: `P` publish and Cube `wait_p`
- `pv2guSync`: `PV` publish and GU readiness
- skip-control sync IDs: Vec publish, Cube wait, then scalar control effect

Bad use:

- taking the whole sync-bounded interval and labeling it as the compute body

### Recommended interval types

#### Real compute body

Anchored by compute instructions:

- `compute_qk`: `MMAD -> FIXP`
- `compute_pv`: `MMAD -> FIXP` or a documented fallback end
- `compute_p`: last dense `VEC` cluster before `sm2pvSync` publish
- `compute_gu`: real `VEC` cluster after `pv2guSync` readiness

#### Publish or ready marker

Anchored by sync events:

- `p_ready`
- `pv_done`
- `skip_emit`

These should usually be markers or narrow windows, not wide compute bars.

#### Sync shell or envelope

Anchored mainly by sync events:

- `gu_sync_wait_window`
- `cube_wait_p_window`
- `cube_skip_wait_window`

These explain pipeline blocking or dependency structure. They are not substitutes for compute bodies.

#### Control-effect window

Anchored by scalar control instructions after a resolved wait.

For skip control, do not stop at the `WAIT_INTRA_BLOCK`. Keep tracing the scalar path:

- `CMP`
- `LD_XD_XN`
- `JUMPC`

This separates:

- "skip signal arrived"
- from
- "the branch that actually changes behavior executed"

## Rule 3: Assign Events to the Correct Logical Tile

Timestamp order alone is not enough. Cross-tile overlap and delayed control paths can easily mis-assign events.

### Normalize cross-lane sync IDs first

For dual-Vec designs, normalize lane-local sync IDs into the consumer-visible namespace before pairing producer and consumer events.

Example rule:

- if Cube observes Vec1 as `sync_id + 16`, normalize Vec1 first

If you skip this step, you can produce a clean-looking but wrong timeline because the wrong publish and the wrong wait still appear "pairable".

### Use publish intervals instead of raw ordinal position

For grouped skip-control events, a per-tile mapping based on the surrounding publish interval is usually safer than using array index.

Recommended mapping:

- left edge = current tile `P ready`
- right edge = next tile `P ready`
- assign skip publish and skip wait bundles inside that interval to the same logical tile

This is especially useful when control decisions are delayed relative to arithmetic bodies.

### Keep semantic populations separate

Do not merge these into a single interpretation bucket:

- boundary forced no-skip tiles
- middle dynamic skip-controlled tiles
- skip-off reference tiles

The same stage label can have different semantics across these cases.

## Rule 4: Overlap Does Not Mean "No Compute"

If `compute_gu` overlaps with the next tile's `compute_p`, that does not imply GU is fake or should be hidden.

It usually means one of these:

- hardware overlaps different logical work in time
- the two bodies belong to different logical tiles
- your stage windows are semantically correct but visually intersect

Correct response:

- keep the real compute body if instruction evidence exists
- optionally annotate overlap in the visualization

Incorrect response:

- deleting a real body just because another stage visually covers the same cycles

## Rule 5: Track Confidence Explicitly

Every reconstructed interval should carry a confidence level.

Recommended levels:

- `direct`: both ends come from strong instruction evidence
- `bounded`: one side is direct, the other is bounded by an explicit semantic event
- `inferred`: duration is estimated because direct end evidence is missing

Examples:

- `compute_p` from a real `VEC` cluster to publish: `direct`
- `compute_gu` ending at next `P` publish because no explicit GU-finish event exists: `bounded`
- skip-path `PV` ending at next `MMAD` because no `FIXP` or better end exists: `inferred`

Never mix direct and inferred bars without exposing that difference.

## Recommended Workflow

Use this order when analyzing a new kernel:

1. Read the source first and write down the intended pipeline stages.
2. Build a semantic table from sync ID to stage meaning.
3. Reconstruct compute bodies from compute instructions.
4. Reconstruct sync shells separately.
5. Map events to logical tiles using publish intervals when control paths lag behind arithmetic.
6. Add fallback anchors only where direct evidence is missing.
7. Validate invariants before drawing or reporting.

## Validation Checklist

Before trusting the result, verify:

- each logical tile has a coherent `QK -> P -> PV -> GU/control` chain
- bodies are not silently using envelope boundaries
- skip-path `PV` without `FIXP` is still represented if source-code semantics require it
- `GU` body is backed by real `VEC` instructions whenever such instructions exist
- cross-lane sync pairing was normalized correctly
- boundary tiles were not merged with middle-tile dynamic cases
- every fallback end point is visible in notes or confidence fields

## Practical Heuristics from FA4 Skip-Rescale

These heuristics generalized well during iterative timeline debugging:

- use the last dense `VEC` cluster before publish for `compute_p`
- use a real `compute_gu` `VEC` cluster for `GU body`
- treat `wait_pv -> wait_pvub -> set_pvub` as a GU envelope, not the GU compute body
- for skip control, follow scalar control instructions after the wait to determine when the decision really takes effect
- for Cube `PV` without `FIXP`, keep the stage as `PV` and end it with `skip effect`, publish, or next `MMAD`
- if a stage uses a synthetic end, mark it as inferred and record the fallback source

## Minimum Fields for Exported Artifacts

If you export timeline rows to TSV, CSV, JSON, or workbook tables, include at least:

- stage name
- logical tile id
- start timestamp
- end timestamp
- interval kind: `body` or `envelope`
- confidence level
- end-source or fallback reason
- notes for special cases such as `pv_no_fixp`, `boundary_forced_noskip`, or `skip_set_after_pv_start`

Without these fields, later chart iterations usually regress because the next debugging round has to rediscover the interval meaning from raw logs again.
