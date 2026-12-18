# PTO Mixed-Kernel Pipeline Profiling

Profile one mixed Cube/Vector kernel on `Ascend950PR_9599` with `msprof op`, add low-overhead `mark_stamp` instrumentation, and convert `trace.json` into a readable sampled swim-lane SVG plus a stage timing CSV.

The workflow is kernel-agnostic. FlashAttention is only an example of how to name stages.

## Companion Documents

Load these only when the task needs the extra detail:

- [mark_stamp_examples.md](mark_stamp_examples.md): read before editing kernel code to add or adjust `mark_stamp` instrumentation, native pipe tid rules, and profiler tail fragment handling.
- [flash_attention_stage_map.md](flash_attention_stage_map.md): read when using the FlashAttention example, checking `qk,p,pv,gu` stage order, or reasoning about FA-specific `MTE3` behavior.
- [trace_schema_notes.md](trace_schema_notes.md): read when changing the converter, debugging a new `trace.json` variant, or explaining msprof trace fields and quirks.

## 1. Identify Mixed-Kernel Stages

Read the kernel before adding stamps. Split work by dependency boundaries, not by source file layout. A good stage is a unit of pipeline work that can be named as `producer -> consumer` and usually ends with a flag, FIFO publish, or output buffer becoming available.

For each stage, record:

| Field | What to write |
| --- | --- |
| Stage enum/name | Short stable name such as `load_a`, `qk`, `softmax`, `store_o` |
| Code region | Function/macro and source lines |
| Input dependency | Flag/FIFO/buffer consumed |
| Output dependency | Flag/FIFO/buffer produced |
| Expected pipes | Any of `MTE2`, `MTE1`, `CUBE`, `Fixpipe`, `VECTOR`, `MTE3` |
| Sample ID | Loop tile, K block, logical block tile, or other monotonically increasing local index |

Typical stage shapes:

- Cube stage: `MTE2` GM->L1 load, `MTE1` L1->L0 extract, `CUBE` matmul, `Fixpipe` L0C drain.
- Vector stage: `MTE2` GM->UB load, `VECTOR` compute, `MTE3` UB->GM/L1 or FIFO publish.
- Mixed stage: one cube producer followed by vector consumer. Split it when a flag/FIFO transfer makes the boundary visible.

## 2. Slice The Trace For Readability

Do not draw the full trace by default. If every physical core runs the same workload, show one representative core such as `core0`. Draw four sampled panels:

| Panel | What to show | Default sample count |
| --- | --- | --- |
| `head` | First samples of the first logical block, including warmup/preload | 4 to 10 |
| `steady` | Middle samples where the software pipeline is full | 4 to 10 |
| `between logical blocks` | Last samples of one logical block plus first samples of the next | 4 to 10 total |
| `tail` | Final samples and drain work | 4 to 10 |

Use the full trace only for sanity checking. The sampled SVG is the artifact for human review and agent reasoning.

If the first visible block starts at a later sample such as `stage3`, the trace likely has one continuous active engine event covering earlier stamps. The converter must split active blocks at mark-stamp timestamps, because `trace.json` can report a long active interval while `MarkStamp0`, `MarkStamp1`, and `MarkStamp2` appear inside it.

Also provide a stage-to-engine map. `trace.json` does not preserve the template pipe from `mark_stamp<PIPE_*>`, so a stamp from one pipe can otherwise split an unrelated active interval on another pipe. For example, an uninstrumented MTE2 prefetch block that only brings the first Q/K/V data into cache should not be labeled as `p0` or `p1` simply because vector-stage stamps occur while that MTE2 interval is active.

For the `steady` panel, select sample IDs from the middle of the sample range, not the middle of the first decoded block. In a pipelined mixed kernel, preload and cross-stage overlap can make the first decoded block contain only a few warmup samples; steady should show middle tile IDs such as `tile_count / 2`.

## 3. Mark-Stamp Index Contract

`mark_stamp` ID is 12 bit, so valid IDs are `0..4095`. Use this generic convention:

```cpp
enum class ProfileStage : uint16_t
{
    STAGE0,
    STAGE1,
    STAGE2,
    STAGE3,
};

constexpr uint16_t kProfileStageCount = 4;
constexpr uint16_t kProfileStampStride = 4000 / kProfileStageCount;
constexpr uint16_t ProfileStamp(ProfileStage stage, uint16_t sampleId)
{
    return static_cast<uint16_t>(static_cast<uint16_t>(stage) * kProfileStampStride + sampleId);
}
```

For four stages, `kProfileStampStride = 1000`; IDs are:

| Stage enum | ID range |
| --- | --- |
| `0` | `0..999` |
| `1` | `1000..1999` |
| `2` | `2000..2999` |
| `3` | `3000..3999` |

Rules:

- `sampleId` must be smaller than `kProfileStampStride`.
- If there are more stages, the stride gets smaller. For 8 stages, stride is `500`.
- Keep IDs below `4000` and leave `4000..4095` unused for temporary debug stamps.
- Keep the same stage enum order in the converter `--stage-names`.

## 4. Place Stamps Correctly

Place stamps immediately after the operation being measured and before publishing the dependency when possible. The converter assigns an engine interval to the next stamp in the same trace pid, so late stamps make blocks look longer than the actual operation.

When a profiler active interval contains multiple stamps, the converter should split the large interval at each stamp. For example, if a `PIPE_M` stamp with ID `10` appears inside a long `CUBE` active block, the interval ending at that stamp is the portion where sample `10` became ready in L0C.

Because msprof does not expose the stamp pipe in `trace.json`, the converter must only use stamps whose stage is valid for the current engine lane. For an FA-like split, `qk/pv` are valid on `MTE2,MTE1,CUBE,Fixpipe`, while `p/gu` are valid on `VECTOR,MTE3`.

Use the native `tid` of each `MarkStamp` record as the stamp source for each engine lane — see [mark_stamp_examples.md](mark_stamp_examples.md) §Native Pipe Timestamp Rule for the per-engine `tid` mapping and rules about scalar vs data-pipe stamps.

Placement template:

| Pipe | Place after | Why |
| --- | --- | --- |
| `PIPE_MTE2` | GM->L1/UB `TLOAD` or equivalent data movement | Input movement time |
| `PIPE_MTE1` | L1->L0A/L0B `TEXTRACT` or macro extraction | Cube operand staging |
| `PIPE_M` | Cube compute call, for example `TMATMUL` | Cube compute time |
| `PIPE_FIX` | L0C->UB/L1/OUT `TMOV`/`TSTORE` | Cube output drain |
| `PIPE_V` | Vector macro/VF body | Vector compute time |
| `PIPE_MTE3` | UB->L1/GM or publish/store movement | Output movement time |

Example for a four-stage FA-like kernel (see [mark_stamp_examples.md](mark_stamp_examples.md) for the full macro template and instrumentation pattern):

```cpp
TLOAD(qTile, qGlobal);
TLOAD(kTile, kGlobal);
PROFILE_STAMP(PIPE_MTE2, ProfileStage::QK, tileId);

TEXTRACT(al0, aL1, 0, 0);
TEXTRACT(bl0, bL1, 0, 0);
PROFILE_STAMP(PIPE_MTE1, ProfileStage::QK, tileId);

TMATMUL(qkAcc, al0, bl0);
PROFILE_STAMP(PIPE_M, ProfileStage::QK, tileId);

TMOV(qkVec, qkAcc);
PROFILE_STAMP(PIPE_FIX, ProfileStage::QK, tileId);
```

Do not stamp every instruction. Too many stamps perturb the kernel and make the graph dense. Stamp only the boundary needed to answer the current optimization question. Start with compute-pipe stamps; add data-pipe stamps only when the compute-only result shows a movement or overlap question.

## 5. Prepare The Profiling Run

Important constraints:

- Only one kernel should launch in the profiled program. Comment out warmup kernels and any validation/helper kernels.
- Use one representative shape first. Large production shapes are useful only after the plot is readable.
- `mark_stamp` changes timing. Compare no-stamp, compute-stamp, and data-pipe-stamp runs when measuring final numbers.
- On hosts without an A5 card, use simulator only for checking instrumentation and converter behavior.

Example hardware run:

```bash
msprof op --aic-metrics=PipeTimeline,Default \
  bash run.sh -r npu -v Ascend950PR_9599 --cases "128,14336,14336,128,128,128" -m 1
```

Example simulator sanity run with a smaller shape:

```bash
bash run.sh -r sim -v Ascend950PR_9599 --cases "128,128,1024,128,128,128" -m 1
```

After profiling, verify the trace has stamps:

```bash
python3 - <<'PY'
import json
p = "prof_output/OPPROF_xxx/trace.json"
events = json.load(open(p))["traceEvents"]
print(sum(str(e.get("name", "")).startswith("MarkStamp") for e in events))
PY
```

If it prints `0`, the kernel was not built with profile stamps or the profiler did not capture them.

Before choosing the demo core, audit native marks per core and pipe. msprof can occasionally drop an individual `MarkStamp` event on one physical core even when the neighboring cores have it. Pick a core whose native pipe marks are complete for the stage samples you want to show. For example, in one FA trace, `core0` was missing an early native `MTE2/qk0` or `MTE1/qk0` mark while `core1` and `core3` had complete `0..111` native marks for `MTE2/MTE1/CUBE/Fixpipe` on `qk` and `pv`.

Use an audit like this:

```bash
python3 - <<'PY'
import json, re, collections
trace = "prof_output/OPPROF_xxx/trace.json"
stage_names = {0: "qk", 1: "p", 2: "pv", 3: "gu"}
events = json.load(open(trace))["traceEvents"]
seen = collections.defaultdict(set)
for event in events:
    match = re.match(r"MarkStamp(\d+)$", str(event.get("name", "")))
    if not match:
        continue
    raw = int(match.group(1))
    stage = stage_names.get(raw // 1000)
    if stage is None:
        continue
    pid = str(event.get("pid", ""))
    core = pid.split(".")[0]
    tid = str(event.get("tid", ""))
    seen[(core, tid, stage)].add(raw % 1000)
for key in sorted(seen):
    ids = seen[key]
    missing = [idx for idx in range(0, min(max(ids), 20) + 1) if idx not in ids]
    print(key, "count", len(ids), "range", (min(ids), max(ids)), "missing<=20", missing)
PY
```

Not every missing-looking lane is a profiler bug. Some stages only execute on specific samples. For example, a final output `MTE3/gu` stamp may only exist for the tail sample if the kernel stores `O` once at the end.

## 6. Convert `trace.json` To A Readable SVG

Use the reference converter:

```bash
TRACE_JSON="$(ls -td prof_output/OPPROF_*/trace.json | head -n1)"
python3 scripts/trace_to_swimlane_svg.py "${TRACE_JSON}" \
  --stage-names qk,p,pv,gu \
  --stage-engines 'qk:MTE2,MTE1,CUBE,Fixpipe;p:VECTOR,MTE3;pv:MTE2,MTE1,CUBE,Fixpipe;gu:VECTOR,MTE3' \
  --engine-stamp-tids 'MTE2:MTE2;MTE1:MTE1;CUBE:CUBE;Fixpipe:Fixpipe;VECTOR:VECTOR;MTE3:MTE3' \
  --core core1 \
  --samples-per-phase 6 \
  --out-svg trace_swimlane.svg \
  --out-csv trace_stage_table.csv
```

For a different kernel, replace `--stage-names` with your stage enum order:

```bash
python3 scripts/trace_to_swimlane_svg.py trace.json \
  --stage-names load_a,matmul,epilogue,store_o \
  --stage-engines 'load_a:MTE2;matmul:MTE1,CUBE,Fixpipe;epilogue:VECTOR;store_o:MTE3' \
  --samples-per-phase 8
```

Converter behavior:

- Decodes `MarkStamp<ID>` with `stage = ID // stage_stride`, `sample_id = ID % stage_stride`.
- Uses `stage_stride = floor(4000 / len(stage_names))` unless `--stage-stride` is provided.
- Infers `logical_block` from the native stamp stream for each `(core pid, stamp tid, stage)`: each `sample_id` wrap from a larger value back to a smaller value starts the next logical block. Do not infer blocks by mixing all pipe stamps together, because independent pipes overlap and can retire stamps with different latency.
- Uses `--stage-engines` to prevent stamps from one stage from labeling unrelated engine lanes.
- Uses `--engine-stamp-tids` to keep per-pipe splits independent. Native data-pipe marks should split data lanes; scalar marks should not.
- Selects one physical core by `--core`; if omitted, chooses the busiest stamped core.
- Ignores scalar by default.
- Renders sampled panels for `head`, `steady`, `between logical blocks`, and `tail`.
- Hides dashed split guide lines by default because they reduce readability; use `--show-split-lines` only when checking stamp alignment.
- Hides lanes that have no visible activity in a sampled panel. Use `--keep-empty-lanes` only when you need identical lane positions across panels for comparison.
- Uses the selected sample group's finish time as the panel cutoff and keeps other pipe work that completes before that cutoff visible. This avoids confusing blanks where an overlapped producer, such as `qk6` or `qk7`, has already completed before the selected downstream stage drains.
- Keeps post-stamp event tails by default. If the profiler records a tiny active tail after a native pipe mark has retired, use `--post-stamp-tail-epsilon-us 0.01` to drop only the remainder after an in-event stamp. Start with `0.01 us`; tune from the observed tail histogram; avoid using it as a general minimum-duration filter. See [mark_stamp_examples.md](mark_stamp_examples.md) §Profiler Tail Fragment for details.
- Writes a top-down CSV table with `wall_us`, `total_engine_us`, `mte2_us`, `mte1_us`, `cube_us`, `fixpipe_us`, `vector_us`, and `mte3_us`. Rows sort by `pid`, `logical_block`, `sample_id`, then the configured `--stage-names` order, not alphabetically.

Use `--full-trace` only when debugging converter correlation.

## 7. Read The Stage Table First

Start with `trace_stage_table.csv`; the SVG explains overlap after the numbers identify the bottleneck.

| Question | CSV columns |
| --- | --- |
| Is input movement dominant? | Stage row, `mte2_us` |
| Is cube operand staging dominant? | Cube stage row, `mte1_us` |
| Is single-tile cube compute dominant? | Cube stage row, `cube_us` and `wall_us` |
| Is vector compute dominant? | Vector stage row, `vector_us` |
| Is output drain dominant? | Store/publish stage row, `mte3_us` or `fixpipe_us` |
| Is overlap poor? | Compare `wall_us` to per-engine columns, then inspect the sampled SVG gaps |

For the FA example, Q/K movement is `stage=qk, mte2_us`; single-tile QK compute is `stage=qk, cube_us`.
For another kernel, use your stage names and code-to-stage table instead of FA terminology.

## 8. Correlate SVG Blocks Back To Code

Every SVG bar has a tooltip with:

- `pid` and engine lane.
- stage name.
- logical block.
- sample ID.
- phase.
- start/end/duration.
- raw stamp ID.

Correlation procedure:

1. Decode `stamp_id`: `stage_index = stamp_id // stage_stride`, `sample_id = stamp_id % stage_stride`.
2. Look up `stage_index` in your stage table.
3. Use the engine lane to choose the pipe-specific code location: `MTE2`, `MTE1`, `CUBE`, `Fixpipe`, `VECTOR`, or `MTE3`.
4. Open the source region recorded in the stage model.
5. Check neighboring synchronization. Gaps before a block usually point to a producer/consumer wait; long blocks point to bandwidth, compute, bank conflict, or instruction mix issues.

Keep a small table in the profiling note:

| Stage | Engine | Source location | Meaning |
| --- | --- | --- | --- |
| `stage_name` | `MTE2` | `file.cpp:function` | Input load |
| `stage_name` | `CUBE` | `file.cpp:function` | Compute |
| `stage_name` | `MTE3` | `file.cpp:function` | Output store |

## 9. Optimization Loop

1. Profile no-stamp baseline for gross performance.
2. Add compute-pipe stamps and profile one-kernel run.
3. Generate sampled SVG and CSV.
4. Add data-pipe stamps only around the suspected bottleneck.
5. Compare `head`, `steady`, `between logical blocks`, and `tail`.
6. Optimize one variable at a time: tile shape, FIFO depth, preload count, double buffering, vector fusion, or sync placement.
7. Re-profile with the same case and same sample settings.
8. Remove or guard profiling stamps before final performance reporting.
