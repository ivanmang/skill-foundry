---
marp: true
theme: default
paginate: true
backgroundColor: #0a1420
color: #E7EFF5
style: |
  section { font-family: 'Segoe UI', system-ui, sans-serif; }
  h1, h2 { color: #2dd4bf; }
  strong { color: #c4b5fd; }
  em { color: #fbbf24; font-style: normal; }
  table { font-size: 0.75em; }
  .small { font-size: 0.7em; color: #8CA6B9; }
  .kpi { font-size: 2.0em; font-weight: 700; color: #2dd4bf; }
  code { color: #7dd3fc; }
---

<!-- _class: lead -->
# skill-foundry
## How we structure skills · how users track them · the SkillPyramid work & plan

*2026-12-21*

---

# What skill-foundry is

A **skill-ops platform**: one loop that keeps shared agent skills honest.

```
CAPTURE  →  CURATE  →  HUB  →  CONSUME
teach /      gate +    catalog   search /
capture      reviewer   + MCP     retrieve
```

- **162 skills** · 16 categories · 6 domains
- every change lands through a gated, LLM-reviewed, **human-merged PR**
- knowledge is *captured* continuously, *published* deliberately

---

# Where skills come from — 3 origins

Every skill carries an `origin`, so provenance is explicit and enforced:

| origin | count | meaning |
|---|---|---|
| `cannbot` | 103 | authored by CANNBot (Huawei), canonical in this repo |
| `library` | 36 | vendored snapshot from an import source (fingerprint-verified) |
| `native` | 23 | hand-written in skill-foundry (abstract parents, harness) |

.small*`origin: library` skills must match their manifest fingerprint, or the
`library_origin_violations` gate rejects them as a false vendor claim.*

---

# What we imported — 2 vendored knowledge libraries

`./harness import` pulls external knowledge libraries in as **vendor snapshots**:

| source | scope | skills |
|---|---|---|
| `skills-library` (`~/skills-library`) | TileLang + hand-written CCE: formulas, run recipes, measurement, trace tooling | 12 |
| `npu-skills` (`~/npu_skills`) | A5/A6 PTO-stack: PTO-ISA/AS/PyPTO, arch, sim-log/PMU, profiling, debugging | 24 |

.small*Flow: `--add` register → `--scan` relevance → `--draft` → annotate → `--validate`
→ `--pr` (gated + `SKILL_REVIEWER` + human merge) → `--sync` re-fingerprints for drift.*

---

# What's referenced but not vendored — externals

`config/externals.json` declares skills that live **elsewhere** and are never
copied in (the corpus links to them by name only):

| source | example skills |
|---|---|
| `cannbot-skills` (gitcode, `npx skills add`) | `ascendc-*` design/tiling/perf/debug, `ops-*` spec/paradigms |
| `cannbot` / `cannbot-knowledge` / `cannbot-dsl` | sister repos |
| `ttk` (ops-test-kit) | `$TTK/.claude/skills/` |
| `local` | an agent's own `~/.pi/skills/` etc. |

.small*So the corpus is a mix: 103 canonical + 36 vendored + 23 native here, plus a
declared set of external skills resolved at install time.*

---

# Where skills live — the hub layout

| path | what it is |
|---|---|
| `.claude/skills/` | the published corpus (162) — mirrored as `~/.agents/skills/` symlinks |
| `hub/inbox/` | drafts awaiting promotion |
| `hub/imports/<src>/manifest.json` | import record (fingerprints · verdicts · actions) |
| `hub/catalog.json` | the discovery catalog (what search/retrieve read) |
| `config/imports*.json` | import source registry + per-source mappings |
| `config/externals.json` | declared-but-never-vendored external skills |
| `learnings/` | captured lessons (recent · promoted · corrections) |

---

# How users import their skills — 3 paths

| you have | command (chainable) | lands in |
|---|---|---|
| one new skill | `capture-skill <name>` → annotate → `promote-skill <name> --pr` | `hub/inbox/` → `.claude/skills/` |
| a folder of `SKILL.md`s | `import --add <n> --type agent-skills --path <dir>` → `--scan --draft --validate --pr` | vendored snapshot (`origin: library`) |
| a knowledge library (no SKILL.md) | `--type knowledge-library` + edit the mapping manifest | vendored snapshot |
| a local user skills dir | `--type local-dir` → reference (pointer, not copied) | pointer stub |

Every path ends in a **gated PR** a human merges. A one-off correction:
`./harness teach "wrong → correct → action"` → `./harness promote --pr`.

---

# How we structure skills — layer 1: the taxonomy

A static **tree** every skill lives in (for filing + discovery):

```
skill-foundry                        (1 root)
├─ NPU knowledge                      6 domains
├─ AscendC operator development
├─ Skill-foundry platform
├─ TileLang · skills-library
├─ Triton
└─ Documentation
     6 domains · 16 categories · 162 skills
```

- **category** = the subject (e.g. `doc-quality`, `perf-analysis`)
- **domain** = a named cluster of categories for the graph/navigation
- **entry** flag = "workflow starting point" (24 entry skills)

---

# How we structure skills — layer 2: the relation graph (SkillDAG)

On top of the taxonomy, skills are linked by **5 typed edges**:

| edge | meaning | count |
|---|---|---|
| `composes_with` | "this workflow uses these" | 147 |
| `similar_to` | "these are alternatives — pick one" | 61 |
| `depends_on` | "stage B runs after prerequisite A" | 31 |
| `specializes` | "child refines an abstract parent" | **16** |
| `conflicts_with` | "mutually exclusive" | 0 |

Typed edges power **retrieval**, **graph layout**, and **routing** — they're the
machine-readable "how skills relate", distinct from the filing taxonomy.

---

# How we structure skills — two shape archetypes

The pyramid concept conflates two shapes. We model both deliberately:

**1. Sibling-specialization family** *(has a parent)*
abstract parent owns the shared procedure → N siblings differ in one dimension.
Anchored by `specializes`, discovered by `similar_to`.

**2. Sequential pipeline** *(no parent)*
stages ordered by `depends_on`, an orchestrator `entry` at the front.

.small*This is the key design decision: only build a "parent" when a real shared
procedure exists — don't invent abstractions.*

---

# The SkillPyramid instances — 8 families

`specializes` edges went **2 → 16**, anchored by **8 real parents**:

| parent | specializations |
|---|---|
| `run-on-ascend` | cce-run, tilelang-run |
| `general-markdown-quality-checker` | 5 doc-QA checkers |
| `doc-gen` *(new)* | ascendc-doc-gen, aclnn-doc-gen |
| `dsl-lowering` · `dsl-baseline-generation` · `ascend-call-generation` | `-cv` / `-easyasc` variants |
| `ops-direct-invoke` | `-flash`, `-maintain` |
| `npu-a5-architecture` | `npu-a5-exu-model` |

Each parent carries a **concrete shared procedure** (not a generic loop), so it
passes the "would a frontier model already know this?" gate.

---

# Why this makes agents better — SkillDAG = a navigable map

Typed edges turn a flat pile into a graph the agent can **plan through**:

| agent problem | edge | example |
|---|---|---|
| which skill to load? | retrieve + expand | "run on Ascend" → `run-on-ascend` → `cce-run`/`tilelang-run` |
| in what order? | `depends_on` | `compile` orders `tilelang-run` **before** `st-analysis` |
| which of several similar? | `similar_to` | the 4 formula skills surface as *pick-one* |
| what to read first? | `specializes` | abstract procedure first, then the backend delta |

Before: **guess by keyword**. After: **follow the graph** — fewer wrong loads,
correct ordering, no redundant re-reading.

---

# Why it keeps improving — SkillPyramid + the feedback loop

**SkillPyramid** keeps the knowledge DRY and progressive:
- the shared run loop lives in `run-on-ascend` **once** — not duplicated across
  the two backends (and drifting)
- thin `SKILL.md` → detail in `references/` → each load is small and targeted
- honest "not for X" boundaries the router can use

**The loop** self-corrects the graph over time:

```
retrieve (graph-guided) → work → "wrong skill" / zero-hit search
   → cadence triage → narrow a boundary / rewire an edge → human merges
```

Each correction makes the *next* routing decision better.

---

# Two gates had to change to allow this

Wiring families exposed two gate bugs — fixed, not bypassed:

1. **Add-only gate** now treats `relations` as *discovery metadata*
   (same as `description`/`category`) — families can be rewired.
2. **Style gate** now fires only when a skill's **body** changes —
   frontmatter-only edges stop forcing style remediation.

Documented the underlying tension: *SkillPyramid's thin parent* vs
*SkillsBench's "reject anything a frontier model already knows"*.

---

# Before → after (the wiring)

| metric | start | end |
|---|---|---|
| `specializes` edges | 2 | **16** |
| abstract parents | 2 | **8** |
| `similar_to` | 14 | **61** |
| `composes_with` | 116 | **147** |
| zero-outgoing-edge skills | 80 | **50** |
| fully-isolated | —* | **11** |

<div class="kpi">8 families · 16 specializes · 162 skills</div>

.small*\*fully-isolated wasn't measured at the start; "80" was the zero-outgoing count.*

---

# How users track skills — the observability loop

Skill usage is **instrumented at the harness** and rolled up into reports:

```
metrics.jsonl (every load / search / intervention)
        │
        ├─ docs/SKILL_HEALTH.md   (scoreboard, auto-generated)
        ├─ ./harness session-report  (which skills a session used / missed)
        ├─ ./harness routing-report  (did the router pick right?)
        └─ ./harness cadence         (monthly: triage + drifts)
```

Goal: a maintainer can answer **"is this skill actually used, and does it work?"**

---

# Tracking — at use time

Every skill interaction is logged with **why**:

```bash
./harness skills --retrieve "<task>"     # ranked skills + their neighbors
./harness skills --compile "<task>"      # the same, ordered into a plan
./harness skills --search <intent> --why "…"
./harness skills load <name> --why "…"   # (task-observe policy)
```

- each **load** / **search** → `.cache/metrics.jsonl`
- **zero-hit searches** surface *missing descriptions* (→ "extend the description")
- `--compile` gives an agent the *prerequisite-ordered* skill path

---

# Tracking — how a correction becomes a fix

When a human says "wrong skill / don't do that", it's **attributed and triaged**:

| signal | telemetry | becomes |
|---|---|---|
| human says "wrong skill" | `intervention` · attribution `wrong_skill` | narrow the skill's boundary |
| task FAILs with this skill routed | `skill.outcome` FAIL join | fix content or re-route |
| search returns nothing | zero-hit `skill.search` | extend a description / capture a missing skill |

The **cadence** turns raw events into a ranked triage list, one row → one action.

---

# Tracking — health & relevance over time

```bash
./harness metrics            # loads / searches / captures / promotes + judge calibration
./harness cadence            # scoreboard + triage + paired-eval drift check
./harness cadence --eval     # re-run paired evals to catch skill decay
./harness session-report     # per-prompt: skills used vs. skills missed
```

- **Interventions** and **zero-hit searches** are the top triage signals.
- **Paired eval** (with-skill vs without-skill) measures whether a skill still
  earns its keep.
- The scoreboard is a *signal, not a gate* — it flags style debt to slim later.

---

# How users *see* the structure — the graph

Three views over the same relation graph:

- **Domains** — all 162 skills in the category grid
- **Structured** — pyramid families + pipelines + skills (3 bands)
- **Pyramid** — the taxonomy as a widening tree (HTML, readable)

**Retrieval** answers "what do I load for this task?"; **the graph** answers
"what shape is the corpus?".

---

# The honest verdict

**Does skill-foundry match the SkillPyramid structure?**

- **As a pattern — yes.** 8 genuine families wired with `specializes`, visible
  and retrievable.
- **As a corpus shape — no.** ~2/3 of skills are flat leaves or pipeline
  stages; there is no single apex.

That's **healthy**: a skill library is mostly concrete recipes; you build a
pyramid apex only where a real abstraction already exists.

---

# Future plan — verify the specific mechanisms first

Specific + direct before general: run each check, fix what fails.

| # | mechanism | check | known |
|---|---|---|---|
| 1 | baseline | `selfcheck` + `cadence` | ✅ green |
| 2 | capture → promote | `capture-skill` → `promote-skill --pr` → survives `--sync` | 🟡 |
| 3 | teach → promote | `teach` → `promote --pr` → not lost | ❌ `recent.md` clobber |
| 4 | import → drift | `import --sync` detects a source change | ❓ |
| 5 | retrieval | the 4 zero-hit searches return the right skill | ❌ |
| 6 | MCP serves | `skills_list` / `skills_load` respond | ❓ |
| 7 | install path | `~/.agents/skills/` visible to an agent | ❓ |
| 8 | gates hold | re-run add-only + style after #102 | 🟡 |
| 9 | graph | 3 views render + match the data | 🟡 |

*#3, #5, #6, #7 are the most likely to reveal real problems.*

---

# Phase 2 — general questions, only after green

Once the mechanisms pass, ask the broader ones:

- Does graph-guided routing beat keyword routing?
  *(needs verified retrieval + one real task)*
- Is the corpus shape right? Where should the next **genuine** families come from?
- What to slim first? *(the scoreboard's worst offenders)*

.small*Don't generalize until the concrete parts are trusted — otherwise you're
measuring bugs, not value.*

---

# Phase 3 — adoption, once the machine is trusted

1. **Pilot** — 3–5 people, 1–2 real workflows; make install end-to-end for a teammate.
2. **Learn** — weekly review; every complaint → triage → PR fix.
3. **Harden** — fix what their feedback names; slim the worst offenders.
4. **Scale** — open to the team; make the cadence a ritual.

**North star:** make the team's pain go down — measured by *their* outcomes,
not edge counts. *(current: built, adoption ≈ 0)*

---

# Phase 3 (cont.) — how we iterate + measure

2-week cycles: ship → observe → triage → decide. End each with *"easier, or in
the way?"* — validate the premise first (iteration 0), then kill frictions,
close the loop on complaints, slim where it hurts, then scale.

Tracked every cycle:
- **adoption** · **routing quality** (`wrong_skill` + zero-hits ↓)
- **skill quality** ("too verbose" ↓) · **loop latency** (complaint → fix)

**One rule:** iteration 0 decides everything — if it's not *easier*, stop and
ask why; don't build a tool nobody wants.

---

<!-- _class: lead -->
# Thank you

**Structured** 8-family pyramid on a typed relation graph
**Tracked** loads · searches · interventions · outcomes → triage
**Correct** gates that let the loop evolve without corrupting it