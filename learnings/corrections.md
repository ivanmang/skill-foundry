# Corrections Log

Append-only log of changes made to skills. Each entry: date, skill affected,
what changed, and why.

```markdown
## <date> — <skill-name>
- Context: <run-id or trigger>
- Wrong: <what the flow previously did>
- Correct: <what it should do now>
- Action: <precise edit applied>
- Promoted from: recent.md
```

## 2026-10-30 — skill-maintainer
- Promoted: LRN-20261030-001
- Action: Reference external skills by name or skill: URI and declare them in the plugin external manifest (skills.json); inline the few essential facts (e.g. arch alias mapping) instead of relative sibling links.

## 2026-10-30 — skill-maintainer
- Promoted: LRN-20261030-002
- Action: Keep category in YAML frontmatter (hub discovery depends on it) and run harness skills --refresh after adding or changing skills.

## 2026-10-30 — skill-maintainer
- Promoted: LRN-20261030-003
- Action: Auto-create the PR via the gitcode v5 API using GITCODE_TOKEN from env.sh (promote --pr); see references/mr-automation.md for the options

## 2026-11-05 — pto-isa
- Promoted: LRN-20261105-002, -003, -007, -008, -009, -011, -012, -016, -017
- Action: documented camodel_v100.json esl_top_thread_cnt override + ScheTop.cpp:126 crash (merge of -002/-003/-011/-012) and TMOVTest nz2nd_3 flaky (-017) in known-failures.md; setenv.bash sourcing (-007/-016) in env.md; baseline known-failure pin + git reconciliation (-008/-009) in workflow docs.

## 2026-11-05 — pto-isa
- Promoted: LRN-20261105-001, -004, -005, -006, -010, -013, -014, -015
- Action: parse_gtest (-001/-010) already in code + tested, marked promoted; CA-metrics facts (-004/-005/-006/-013/-014/-015) inlined as references/ca-metrics.md (clock 5 GHz, SIMT byte/lane widths, MTE3 ×128/5.5) and linked from SKILL.md.

## 2026-11-05 — pto-isa
- Promoted: LRN-20261105-019, -020 (merged into one env.md note); Rejected: LRN-20261105-018 (duplicate of existing rules + cann-matrix).
- Action: added ecs temp-file inode-exhaustion note (TMPDIR=~/tmp + df -i) to references/env.md; --all-suites/A6 skip already documented — no change.

## 2026-11-06 — pto-isa
- Promoted: LRN-20261106-001..005 (merged into one "Long runs & monitoring" section of suite-matrix.md).
- Action: documented completion detection (run.json + EXITCODE), 16h+ runtime expectation, log-growth liveness, and a6-skip-as-expected in references/suite-matrix.md.

## 2026-11-09 — pto-isa
- Promoted: 20 entries (merged) → new references/porting-and-compliance.md + cpu-st /tmp entry in known-failures.md.
- Rejected: 16 entries (duplicates of already-promoted trems/tgather/long-runs/ruff/multi-user/a6-skip knowledge).

## 2026-12-21 — pto-isa
- Context: cadence triage — wrong-skill routing intervention (2026-12-09)
- Wrong: the description's "ST" wording ("CPU simulator ST / NPU simulator ST") collided with ST-study / tilelang / SIMT-vs-SIMD intents, so the router selected pto-isa for "ST study ANALYSIS report SIMT SIMD" and "dot product" queries.
- Correct: pto-isa is only the regression runner/triage adapter; ST studies and SIMT-vs-SIMD performance analysis belong to skill:st-analysis (entry skill:skills-library-router).
- Action: narrowed the "Not for" clause in the description and added a "## When NOT to use" body section routing each excluded intent (st-analysis, skills-library-router, npu-pto-isa-reference, pto-vmi, formula-dot-product); refreshed hub/catalog.json.
- Promoted from: direct edit (cadence triage — no LRN)

## 2026-12-29 — pto-isa
- Promoted: LRN-20261228-141440-d194906a
- Action: generate TSEL integer inputs with np.random.randint over non-overlapping ranges like [0,64) and [64,128) instead of rand().astype(int); keep rand+astype for float dtypes

## 2026-12-29 — pto-isa
- Promoted: LRN-20261228-141440-8627b458
- Action: in split-store loops, do not keep a parallel scalar counter beside plt/POST_UPDATE — let CreatePredicate own the decrement and compute full pairs as validCol/(2*E) with an explicit tail

## 2026-12-29 — pto-isa
- Promoted: LRN-20261228-141440-605a122a
- Action: treat plt_b8/plt_b16/plt_b32 POST_UPDATE as always subtracting the full vector length — do not assume it decrements by active lanes only

## 2026-12-29 — pto-isa
- Promoted: LRN-20261228-141440-099b199f
- Action: verify LSB-first mask generation with numpy.unpackbits(..., bitorder='little'), not the default 'big'

## 2026-12-29 — pto-isa
- Promoted: LRN-20261228-141440-ab64444b
- Action: regenerate committed baselines if a middle TSEL case switches rand→randint — the shared numpy RNG state shifts later float values

## 2026-12-29 — pto-isa
- Promoted: LRN-20261228-162623-b11bfe19
- Action: when polling a remote regression, expect no output during the build phase (build_project buffers it) — keep waiting for the suite markers
