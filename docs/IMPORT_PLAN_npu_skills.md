# npu_skills → skill-foundry: category inventory & full-import plan

> Goal: **skill-foundry eventually contains every skill (and all reachable knowledge) that
> lives in `~/npu_skills`.** This doc inventories both sides, states the current coverage,
> and gives the concrete import plan using skill-foundry's own `skill-import` machinery.
>
> Companion docs: `DIVERGENCE_skills-library_vs_npu.md` (provenance & drift of the first,
> hand-made npu_skills absorption), `IMPORTING_SKILLS.md`, `CREATING_SKILLS.md`.

> **STATUS (2026-12-18): COMPLETE — phases 0–4 done, steady state live.**
> 24 skills imported in 5 batches (PRs #85/#87/#88/#89 + exploration), 17 upstream
> sources extend-vendored into the 7 original skills (#90), all R1 style waivers
> retired, weekly `--sync` cron installed. npu_skills is now a pure upstream.

---

## 1. npu_skills — category inventory

**What it is**: a reference knowledge base (git: `ChanKaLok/npu_skills`), **not** a skill
platform. One umbrella skill (`npu-debug`, root `SKILL.md` with `applyTo` routing globs)
+ **11 nested sub-skills** + ~353 markdown docs / 69 MB across **23 topic directories**,
each with a per-domain `INDEX.md`. No lifecycle, no validation, no harness — agents read
it; nothing tracks or updates it.

| # | Category | Docs | Contains | Sub-skills inside |
|---|----------|------|----------|--------------------|
| 1 | `case-writing/` | 23 | Kernel/test-case authoring: 60+ instruction families (FU/throughput/latency), 21 VLD + 15 VST distribution modes, reduce / intlv-dintlv / strided-unaligned / compare-select / broadcast / predicate / index-gen / sort / convert patterns, POST_UPDATE + fusion tradeoffs, VF kernel + fusion guides, intermediate-layouts search, kernel-writing-rules, A6 case-writing notes, vloop steady-state, squeeze patterns | — |
| 2 | `architecture/` | 15 | A5 AI Core (AIC/AIV, CUBE/FIXP/MTE1-3, L0A/L0B/L0C/L1/UB/DDR), vector pipeline (IFU→IDU→OOO→ISU→EXU), ISA reference (log mnemonics, dist modes) | — |
| 3 | `performance/` | 34 | Log analysis (200+ PMU counters), cycle prediction (predictor.py, ~4% mean error), pipeline reconstruction, VF latency extraction, FA pipeline / softmax-fusion / TADD-sweep case studies | `lowering-search`, `fa4_theory_performance` |
| 4 | `pto-isa/` | 71 | Documented instructions (TLOAD/TASSIGN/TFILLPAD/TQUANT), A5 architecture & memory model (NZ format, tile slicing), A5 intrinsic IR, VPTO IR, testing patterns, debug (board_only, intra-block sync), real-world journeys, verification, torch_jit (Python-callable kernels + msprof) | `intra-block-sync-balance` |
| 5 | `pto-as/` | 33 | TPUSH/TPOP ring-buffer ISA design (+ next-gen BMU, ST variant), cluster-ID/CVID mapping, pass-analysis, shape-sweep, e2e incore regression, testcase generator | `ca-instruction-breakdown`, `vmi-performance-analysis` |
| 6 | `xpu_analysis/` | 33 | Cross-platform compiler comparison: XLA GPU, TPU, Habana, Hexagon, TileLang, CuTeDSL, AscendNPU-IR | `gpu_atomic_add`, `gpu_ptx_div` |
| 7 | `dv121/` | 20 | A6 / DavidV121 (NPU 9201) campaign: a1–a6 perf, b1–b4 golden/timing/CV-sync/SO-hook, c1–c3 coverage/regression/VMI-vector, d business-ops, e1 standardized pi-agent workflow, e2 dead-loop, e3 audit | `dv121` (dir skill) |
| 8 | `attention-cases/` | 23 | ops-transformer case corpus (attention/FFN/MoE/GMM, unified `cases.yaml`) | — |
| 9 | `debugging/` | 13 | Testcase debugger, UB/predicate debugging, SSBUF cross-core, FA4 conditional rescaling, A2A3 mask-controlled ops | — |
| 10 | `seg_topics/` | 15 | FA4 computation flow, A5 TPipe local-FIFO reuse, TPUSH-FIXP features | — |
| 11 | `pypto/` | 12 | PyPTO→PTOAS E2E pipeline, ExpandMixedKernel AIV coloring, PA4 paged-attention | — |
| 12 | `tile_programming_model_analysis/` | 10 | Generic tile programming model: frontend IR → hardware lowering | — |
| 13 | `exploration/` | 10 | Live research: vselrv2-broadcast, SFU-removal exploration (newest commits) | `vselrv2-broadcast`, `sfu_removal_explore` |
| 14 | `ffn-moe-cases/` | 9 | FFN/MoE/GMM op docs (case rows merged upstream into attention-cases) | — |
| 15 | `workflows/` | 6 | Author → Runner → Debugger → Comparator + orchestrator lifecycle | — |
| 16 | `benchmarks/` | 6 | A2A3 EPC reference (183 cases / 22 instructions), A5 EPC reference, long-context & MLPerf catalog, bulk collection scripts | — |
| 17 | `profiling/` | 5 | Mixed-kernel profiling: mark_stamp, msprof op, trace.json → swim-lane SVG + stage CSV | — |
| 18 | `measurement/` | 5 | A5/A2A3 instruction throughput (elements-per-cycle), throughput sweeps, camodel ISA verification | — |
| 19 | `ascendc/` | 3 | AscendC API layer overview, micro_api intrinsics | — |
| 20 | `simt/` | 1 | SIMT inline-asm | `simt-inline-asm` |
| 21 | `isa_assert_analysis/` | 1 | ISA assert analysis | — |
| 22 | `v200/` | 0 | Artifacts only (sample_case / sample_kernel / scripts) | — |
| 23 | root | 2 | Umbrella `npu-debug` SKILL.md (routing guide + knowledge map), README | `npu-debug` (umbrella) |

**The 12 skill units** (what "all skills in npu_skills" means literally):
`npu-debug` (umbrella), `lowering-search`, `fa4_theory_performance`, `intra-block-sync-balance`,
`ca-instruction-breakdown`, `vmi-performance-analysis`, `gpu_atomic_add`, `gpu_ptx_div`,
`dv121`, `vselrv2-broadcast`, `sfu_removal_explore`, `simt-inline-asm`.

---

## 2. skill-foundry — category inventory

**What it is**: a skill-ops platform (`capture → promote → hub → discover`) built on the
open Agent Skills spec. Gated, LLM-reviewed, human-merged promotion; `./harness` CLI;
MCP server; machine-checked spec conformance; pinned regression baselines.
**136 skills / 16 categories / 3 origins** (cannbot 103 · skill-foundry-native 21 ·
skills-library 12) + 5 retired (131 active). Category reorg **R1 executed
2026-12-18**: the four `npu-*` categories below are the dedicated home for the
npu_skills import. *Post-merge note (main PRs #24–#81): the Phase-3 campaign split
many cannbot skills into thin entries (+11 skills) and re-homed the skills-library
imports under the new `tilelang` category (PRs #35/#36); numbers below reflect the
merged tree.*

| Category | # | Representative skills | Origins |
|----------|---|----------------------|---------|
| `ascendc-dev` | 42 | `ascendc-build-system`, `ascendc-op-debug`, `dsl-lowering`, `cake-code-review`, `aog-*`, Phase-3 thin-entry splits (`cake-evo-*`, `code-perf-*`, …) | cannbot (48 on main pre-R1; 42 after the npu move-out) |
| `npu-uarch` | 2 | `npu-a5-exu-model`, `npu-a6-migration` — *understand HW/ISA* (+5 planned: a5-architecture, pto-isa-reference, ptoas-tpush-tpop, pypto-pipeline, ascendc-micro-api) | native |
| `npu-kernel` | 3 | `npu-dist-modes`, `npu-loop-patterns`, `npu-reduce-recipes` — *write/debug kernels* (+5 planned: vf-patterns, testcase-debugging, torch-jit, vselrv2-broadcast, sfu-removal) | native |
| `npu-perf` | 1 | `npu-perf-method` — *measure & analyze* (+9 planned: sim-log-analysis, mixed-kernel-profiling, fa-case-studies, lowering-search, epc-measurement, benchmark-references, ca-instruction-breakdown, vmi-performance, simt-inline-asm) | native |
| `npu-studies` | 0 | *case corpora & campaigns* (+5 planned: xpu-cross-platform, ops-transformer-cases, dv121-campaign, seg-topics, tile-model) | native |
| `triton` | 17 | `triton-agent-loop`, `triton-npu-optimize`, `triton-npu-analyze-ir` | cannbot |
| `ops-dev` | 12 | `ops-direct-invoke`, `ops-registry-invoke`, `ops-incremental`, `pypto-op-orchestrator` | cannbot |
| `regression` | 9 | `run-testcase`, `extract-logs`, `generate-report`, `review-inconsistencies`, `full-analysis-pipeline`, `skill-maintainer`, `pto-isa`, `pto-vmi`, `task-observe` | native |
| `perf-optimize` | 9 | `ops-perf-*` (5-stage orchestrator), `ascendc-performance-review` | cannbot |
| `repo-ops` | 9 | `git-version-management`, `repo-knowledge`, `skill-import` | cannbot + native |
| `doc-quality` | 6 | `markdown-*` checkers, `api-doc-qc-aclnn` | cannbot |
| `tilelang` | 12 | the skills-library corpus, re-homed on main (PRs #35/#36): `skills-library-router`, `formula-*` (4), `cce-run`, `tilelang-run`, `cce-opcode-burst`, `single-opcode-rate`, `stage-model`, `trace-analysis`, `st-analysis` | skills-library |
| `perf-analysis` | 3 | `tool-perf-analysis/-practice/-report` | cannbot |
| `workflow` | 3 | `workflow-dispatch`, `workflow-orchestrator`, `workflow-rollback-advice` | cannbot |
| `doc-gen` | 2 | `aclnn-doc-gen`, `ascendc-doc-gen` | cannbot |
| `knowledge` | 1 | `ascendc-api-retrieval` | cannbot |
| *(retired)* | 5 | `npu-cce-run`, `npu-i-cache-stall`, `npu-op-burst`, `npu-single-opcode-rate`, `npu-stage-model` — replaced by skills-library imports, still installed in `~/.pi/skills`/`~/.agents/skills` | (native) |

Registered import sources today (`config/imports.json`): **skills-library only** —
npu_skills is **not** registered. The 6 native `npu-*` skills came from a one-time
hand-"dissection" (commit `814de49`, 2026-11-04), which is exactly what the import
machinery exists to replace.

---

## 3. Current coverage (gap analysis)

- **Absorbed (direct lineage, 6 skills)**: slices of `case-writing` (dist-modes, loop
  rules, reduce, instruction families), `architecture` (EXU/EXQ issue model),
  `dv121` (A6 deltas), `performance` (prediction → `npu-perf-method`). These six cite
  ~12 npu_skills docs between them — **none of the 11 npu_skills sub-skills is promoted
  1:1**.
- **Operationally consumed (2 skills)**: `pto-vmi` refreshes CA metrics via
  `npu_skills/pto-as/ca-instruction-breakdown/`; `pto-isa` borrows its analysis script.
- **Thematic overlap, different source**: workflows ↔ regression chain; measurement/simt ↔
  skills-library `technique`/`run`; ascendc ↔ 41-skill cannbot catalog; xpu ↔ triton
  (different angle: optimizing-on-Ascend vs cross-platform compiler analysis).
- **Missing entirely (no skill-foundry home)**: `pto-isa` core knowledge (instructions,
  architecture, intrinsics, VPTO, journeys, torch_jit — ~71 docs), `pto-as` TPUSH/TPOP
  design, `pypto`, `debugging` (13), `profiling` (5), `benchmarks` (6),
  `attention-cases` + `ffn-moe-cases` (32), `seg_topics` (15), `tile-model` (10),
  `exploration` (10), `ascendc` micro_api, `isa_assert_analysis`, plus the uncovered
  majority of `case-writing` and `performance`.

**Net**: roughly half of npu_skills (by topic) and the majority of its docs are
unreachable from skill-foundry today.

---

## 4. Target skill map (what "all skills" becomes)

Principles: task-shaped skills, deep reference docs vendored into `references/`
(**not** doc-per-skill); reuse existing skills via **extend**; measured constants and
tables must survive verbatim; keep bodies as thin routers.

| npu_skills unit | Action | Target skill-foundry skill | Category |
|---|---|---|---|
| case-writing: load/store dist modes | extend (covered) | `npu-dist-modes` | npu-kernel |
| case-writing: vloop / predicates / POST_UPDATE / anti-patterns | extend (covered) | `npu-loop-patterns` | npu-kernel |
| case-writing: reduce-patterns + a6-notes | extend (covered) | `npu-reduce-recipes` | npu-kernel |
| case-writing: instruction-families + kernel-writing-rules | extend (covered) | `npu-a5-exu-model` | npu-uarch |
| case-writing: sort, index-gen, compare-select, strided/unaligned, intlv, broadcast, convert, intermediate-layouts, vf-fusion, vf-kernel, nd-to-nz, squeeze | **new** | `npu-vf-patterns` (one umbrella skill, per-pattern references) | npu-kernel |
| architecture (a5-core, vector pipeline, ISA reference) | **new** | `npu-a5-architecture` | npu-uarch |
| performance: prediction + predictor.py | extend (covered) | `npu-perf-method` | npu-perf |
| performance: log-analysis, pipeline-reconstruction, vf-latency | **new** | `npu-sim-log-analysis` | npu-perf |
| performance: `lowering-search` sub-skill | **new** | `npu-lowering-search` | npu-perf |
| performance: case studies + `fa4_theory_performance` | **new** | `npu-fa-case-studies` | npu-perf |
| profiling (mark_stamp, trace→swimlane, scripts) | **new** | `npu-mixed-kernel-profiling` | npu-perf |
| measurement (A5/A2A3 EPC, sweeps, camodel verification) | **new** | `npu-epc-measurement` | npu-perf |
| benchmarks (A2A3 183-case EPC reference, A5 EPC, long-context) | **new** (data asset in references/) | `npu-benchmark-references` | npu-perf |
| debugging (testcase-debugger, UB/predicate, SSBUF, FA4, A2A3 mask) + pto-isa board_only + intra-block-sync-balance | **new** (one skill, journeys in references/) | `npu-testcase-debugging` | npu-kernel |
| pto-isa: instructions, architecture/NZ, A5 intrinsic IR, VPTO, testing, verification, isa_assert | **new** | `npu-pto-isa-reference` | npu-uarch |
| pto-isa: journeys | **new** | fold into `npu-testcase-debugging` (lessons) or own skill | npu-kernel (fold) / npu-studies (own) |
| pto-isa: torch_jit | **new** | `npu-torch-jit` | npu-kernel |
| pto-as: TPUSH/TPOP design (+BMU, ST), cluster-ID mapping, pass-analysis, shape-sweep, incore regression, generate_testcase.py | **new** | `npu-ptoas-tpush-tpop` | npu-uarch |
| pto-as: `ca-instruction-breakdown` sub-skill | **new** (formalize what pto-vmi already consumes) | `npu-ca-instruction-breakdown` | npu-perf |
| pto-as: `vmi-performance-analysis` sub-skill | **new** | `npu-vmi-performance` | npu-perf |
| pypto (E2E pipeline, ExpandMixedKernel, PA4) | **new** | `npu-pypto-pipeline` | npu-uarch |
| ascendc micro_api intrinsics | **new** | `npu-ascendc-micro-api` | npu-uarch |
| xpu_analysis (XLA/TPU/Habana/Hexagon/TileLang/CuTeDSL/AscendNPU-IR + 2 sub-skills) | **new** | `npu-xpu-cross-platform` | npu-studies |
| workflows (author/runner/debugger/comparator) | extend | `pto-isa` + regression chain (vendor as references) | regression |
| attention-cases + ffn-moe-cases (cases.yaml corpus + op docs) | **new** | `npu-ops-transformer-cases` | npu-studies |
| dv121 campaign remainder (golden/timing/coverage/e1 workflow/audit) | **new** or reference-mode | `npu-dv121-campaign` | npu-studies |
| seg_topics (FA4 flow, TPipe FIFO, TPUSH-FIXP) | **new** (or fold into tpush-tpop) | `npu-seg-topics` | npu-studies |
| tile_programming_model_analysis | **new** | `npu-tile-model` | npu-studies |
| simt: simt-inline-asm | **new** (or extend `cce-run` via teach) | `npu-simt-inline-asm` | npu-perf |
| exploration (vselrv2, sfu_removal, ai_for_ai codesign) | **new** — promoted in the final batch once research settled | `npu-vselrv2-broadcast`, `npu-sfu-removal` | npu-kernel |
| v200 artifacts | skip — covered by local external `v200-v926` | — | — |
| root umbrella `npu-debug` | **reject as a skill** — skill-foundry has its own discovery (hub + SKILLS_INDEX); harvest its routing text for manifest descriptions only | — | — |

**Target end state: ~20 new skills + ~8 extends** — every npu_skills topic has a
skill-foundry home; every one of the ~353 docs lands in some skill's `references/`
(or is explicitly `--reject`ed with a recorded reason).

---

## 5. Procedure (use skill-import, not hand-dissection)

The 2026-11-04 dissection produced drift (see `DIVERGENCE_skills-library_vs_npu.md`:
lost constants, changed rules, one direct contradiction). This time use the machinery —
vendor mode keeps fidelity, fingerprints enable drift sync.

```bash
# 0. register (knowledge-library; origin library is already a KNOWN_ORIGINS value)
./harness import --add npu-skills --type knowledge-library --path ~/npu_skills \
    --origin library --owner ivanmang

# 1. write the mapping manifest — harness writes a stub at config/imports/npu-skills.json;
#    edit its skills[] to the target map in §4 (name, category, entry_file, description, include[])
#    e.g.  {"name": "npu-vf-patterns", "category": "npu-kernel",
#           "entry_file": "case-writing/INDEX.md",
#           "include": ["case-writing/"], "description": "..."}

# 2. relevance scan (set IMPORT_REVIEWER; expect 'extend' for the 8 covered units,
#    'relevant' for the new ones, 'hold' for exploration)
./harness import npu-skills --scan

# 3. draft (vendor snapshots into hub/inbox/npu-skills/)
./harness import npu-skills --draft

# 4. annotate every draft to pass the style contract:
#    - "## When NOT to use" section (or `not for …` clause)
#    - procedure-first body (numbered steps before prose)
#    - thin router body; content stays in references/

# 5. validate + publish (gated + SKILL_REVIEWER; PR per batch; human merges)
./harness import npu-skills --validate
./harness import npu-skills --pr          # small themed batches, not one mega-PR

# 6. discover + install
./harness skills --refresh && ./harness selfcheck
./harness skills --install --origin library

# 7. steady state — npu_skills is live (3 newest commits added exploration content)
./harness import npu-skills --sync        # repeat on a cadence; acts on drift
```

**Extend verdicts** (the 6 existing `npu-*` skills, `pto-vmi`, `pto-isa`, regression
chain): merge into them via `./harness teach` + promote — do **not** fork second copies.
Their bodies stay native, but vendor their npu_skills sources into their `references/`
so `--sync` can track the upstream docs they were derived from.

**Manifest drafted (R2 step 1, 2026-12-18): `config/imports/npu-skills.json`** — 22
skills · 572 vendored files, validated with the importer's own resolver (all
`entry_file`s exist, no double-includes, **zero orphan docs**). Coverage ledger:

- **Manifest** (572 files) — the 22 new skills of §4, categories per the R1 taxonomy.
- **Extends — vendor into existing skills via `./harness teach` + promote, not the
  manifest** (19 files):
  - `npu-a5-exu-model` ← case-writing/instruction-families.md, kernel-writing-rules.md
  - `npu-dist-modes` ← case-writing/load-dist-modes.md, store-dist-modes.md
  - `npu-loop-patterns` ← case-writing/vloop-steady-state-patterns.md, predicate-patterns.md, post-update-and-fusion-tradeoffs.md
  - `npu-reduce-recipes` ← case-writing/reduce-patterns.md, a6-case-writing-notes.md
  - `npu-perf-method` ← performance/prediction.md, predictor.py
  - `pto-isa` + regression chain ← workflows/ (6 files)
- **Skipped by decision**: root umbrella `SKILL.md` + `README.md` (routing text only),
  `cannbot-vs-npu-skills-comparison.md` (provenance meta), `seg_topics_all.tar.gz`
  (archive of the study dumps), `v200/` (empty artifacts; local `v200-v926` covers),
  `v200/` covers handled by the local external — and `exploration/` was later promoted
  (final batch: `npu-vselrv2-broadcast`, `npu-sfu-removal`). Skips still standing:
  qwen-study compiler dumps under `seg_topics/` (~720 regenerable passes_dump/ptoas/
  pto-kernel files).
- **Size note**: `npu-ca-instruction-breakdown` vendors its full ~30 MB explorer
  bundle set — it is the operational data the `pto-vmi` CA refresh runs against.

## 6. Phases

| Phase | Scope | Exit criterion | Status |
|---|---|---|---|
| 0 — decisions | §7 open questions resolved; manifest skeleton written | manifest reviewed | ✅ done 2026-12-18 |
| 1 — register + scan | source registered; verdict list reviewed | scan verdicts agreed | ✅ done — 24 candidates, all resolved |
| 2 — draft + annotate | drafts in `hub/inbox/npu-skills/`, style contract green | `--validate` passes | ✅ done — 0 issues |
| 3 — publish | themed batches: uarch #85 → kernel #87 → perf #88 → studies #89 → exploration | all §4 rows promoted | ✅ done — 24 skills |
| 4 — reconcile | extends + style fixes (#90); waivers retired; installed copies refreshed | selfcheck + SKILLS_INDEX green | ✅ done |
| 5 — steady state | weekly `--sync` cron (Mon 09:00, log `reports/sync-npu-skills.log`); exploration promoted | sync reports no un-actioned drift | ✅ live |

**Retrospective — three gate/importer bugs the import surfaced and fixed:**
binary references crashed the add-only gate (`_blob_is_text`); binary "purposes" carried
NUL bytes into judge payloads (`_first_heading` + judge NUL-strip); the vendor-snapshot
size exemption needed a CI-verifiable anchor (`hub/imports/npu-skills/extends.json`).

## 7. Open decisions

1. **Category policy** — **RESOLVED (R1 executed 2026-12-18)**: four dedicated
   categories — `npu-uarch` (HW/ISA reference), `npu-kernel` (write/debug kernels),
   `npu-perf` (measure & analyze), `npu-studies` (case corpora & campaigns). The 6
   active `npu-*` skills moved there (the 5 retired keep their original categories —
   hidden skills with zero discovery effect, so their cosmetic move was reverted);
   `ascendc-dev` is cannbot-only again (42, after main's Phase-3 growth). The import
   manifest (§5) must set these categories; cannbot/skills-library skills stay
   untouched (upstream-owned).
2. **Granularity of `npu-vf-patterns`** — one umbrella skill with per-pattern references
   (recommended, mirrors npu_skills' own INDEX), or 3–4 split skills (patterns / layouts / fusion)?
3. **Data assets** — EPC reference tables (183 cases) and `cases.yaml` are data, not
   prose: vendor as `references/` data files of `npu-benchmark-references` /
   `npu-ops-transformer-cases`, or keep them in npu_skills and import those skills in
   `reference` mode (pointer stubs)?
4. **Umbrella `npu-debug`** — confirm reject-as-skill; its Quick Routing Guide becomes
   manifest description material.
5. **npu_skills end-of-life** — after phase 5, does npu_skills become read-only upstream
   (skill-foundry syncs from it), or is it archived with skill-foundry as the new SoT?
6. **dv121 / seg_topics / exploration** — import now as reference-mode stubs, or hold
   until the campaigns settle?

## 8. Success criteria

- [x] Every npu_skills topic directory has a promoted skill-foundry home — 24 imported
      skills cover all 23 topic dirs; the only recorded rejections are the root umbrella
      (`npu-debug`, routing text), `README.md`, and the comparison doc (provenance meta).
- [x] All 11 npu_skills sub-skills exist in skill-foundry: lowering-search,
      fa4_theory_performance (in `npu-fa-case-studies`), intra-block-sync-balance (in
      `npu-testcase-debugging`), ca-instruction-breakdown, vmi-performance-analysis,
      gpu_atomic_add + gpu_ptx_div (in `npu-xpu-cross-platform`), dv121, simt-inline-asm,
      vselrv2-broadcast (`npu-vselrv2-broadcast`), sfu_removal_explore (`npu-sfu-removal`);
      the umbrella is rejected-by-decision.
- [x] No npu_skills doc is orphaned — every reachable doc is inside a skill's
      `references/` or covered by a manifest `include` (the §5 coverage ledger;
      regenerated binary-safe: no `.pi-subagents`, no qwen-study dumps).
- [x] `./harness import npu-skills --sync` reports no un-actioned drift — 24 candidates
      unchanged, 0 changed/added/removed; weekly cron installed.
- [x] `./harness selfcheck` + `skills --check` green; SKILLS_INDEX regenerated (160
      skills); installed copies refreshed (30 npu-* incl. the exploration pair); the
      retired five removed from `~/.pi/skills` / `~/.agents/skills`.
- [x] Measured constants survive verbatim — A2A3 EPC 183-case table, VLD NORM=9 /
      VGATHER2=28 cycles (spot-checked in `npu-epc-measurement`/`npu-benchmark-references`
      references), predictor anchors, FA softmax-fusion numbers all byte-verified
      (sha256 records in `hub/imports/npu-skills/extends.json`).
