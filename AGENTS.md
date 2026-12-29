# AGENTS.md

This is **skill-foundry** — a skill-ops platform. The harness (`./harness`) does
**only the skill-ops loop** (capture → promote → hub → discover). Everything else
— including the bundled regression workflow — is **knowledge in the skills**,
executed via thin scripts the skills reference. You (the agent) are the
conductor; the user is the only human gate. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
for the full roles & interaction model.

## Your workflow

1. **Find the skills, then read them** — they are your instruction set, under
   `.claude/skills/` (also reachable via `.agents/skills/`). They are
   self-contained knowledge: each one tells you *what to run* and *how to
   triage*, using real test commands and thin helper scripts
   (`python3 -m skill_foundry.workflow.*`, `skill_foundry.lib.*`).
   **Before loading anything, pick the skills for the task:**
   - `./harness skills --retrieve "<task>"` — ranked skills and their neighbors.
   - `./harness skills --compile "<task>"` — the same, ordered into a plan
     (prerequisites first). Use this for a multi-step workflow.
   Then **load each chosen skill via `./harness skills load <name>` (never a
   bare `read`)**. Do not load the whole library. Fall back to
   `./harness skills --search <intent>` only when retrieve returns nothing.
   **Before doing the work, tell the user the skill path you will follow, one
   line:** `path: st-analysis → tilelang-run → stage-model`.
   This records usage/misses for the coverage report (see `task-observe`).
2. **Use `./harness` ONLY for the skill-ops loop** — `capture-skill`,
   `promote-skill`, `teach`, `promote`, `skills`. Never route the regression
   workflow through the harness; run its scripts directly per the skills.
3. **Capture every reusable lesson** with `./harness teach` automatically when
   any of these happen:
   - the user corrects you (`"no / wrong / actually / don't / remember …"`)
   - a suite fails and the cause is reusable or repeats
   - review flags a gap (missing check, wrong threshold, un-triaged failure)
   - an external tool / command behaves unexpectedly **in a way that will
     recur across tasks**
   Gate every capture on *"would a future agent hit this again?"* — log only
   knowledge that outlives the current task. A one-off fix (a specific slide
   deck, a specific chart, a one-time file, a cosmetic tweak to a throwaway
   artifact) is noise, not a learning: either skip it, or log it as
   `./harness teach --noise "…"` so it is pre-rejected and never enters the
   promote queue. Reply with the `LRN-…` id you logged.
   For a **brand-new skill** (not a lesson about an existing one), author
   `hub/inbox/<name>/SKILL.md` directly with the **full** frontmatter —
   `name`, `description`, `category`, `origin`, `owner`, `maturity` are all
   required to pass the promote gate — then `./harness promote-skill <name> --pr`.
   (`./harness capture-skill <name>` is the interactive alternative; it emits a
   minimal frontmatter, so add the discovery fields yourself.)
4. **Promote captured lessons** with `./harness promote --pr` (learnings) or
   `./harness promote-skill <name> --pr` (new skills). Publication is **strict
   and controlled**: the gates always run — learnings: add-only · no-secrets ·
   size; new skills: spec (incl. `category`/`origin`/`owner`) · no-secrets —
   then an LLM judge (`SKILL_REVIEWER`) must APPROVE before anything is written —
   in a non-interactive session you need `SKILL_REVIEWER` set, or it fails
   closed. Review cannot be skipped and the gates cannot be bypassed. The only
   publish path is `--pr`, which opens a PR a human merges; **never
   self-merge**.
5. **Never remove or change an existing check** — the harness only adds.

## Capture vs promote

- Capture is **automatic and continuous** — log lessons as they surface;
  nothing changes until promoted.
- Publication is **gated + LLM-reviewed, then human-merged** — `--pr` opens an
  PR; a human merges it after CI is green (no auto-merge, no direct push).
- Draft from a run's failures with
  `python3 -m skill_foundry.lib.session_digest --run <run.json> --apply`.
- `learnings/recent.md` (plus `promoted.md` / `corrections.md`) is a **ledger,
  not an editor** — only `./harness promote` writes into skills. Reset it with
  `./harness learnings clear` (blank when 0 pending; refuses if pending remain).
  The shared pre-push hook (`make hooks`) blocks any push with `pending` entries;
  to reject an entry there's no first-class command yet — edit its `status:` to
  `rejected`.
  ⚠️ `learnings/recent.md` holds **uncommitted** captured lessons — a
  `git reset --hard` / `git checkout --` / rebase **silently discards** them.
  Before destructive git ops, `./harness learnings status` and promote/reject
  pending entries first.

## Key commands

```bash
# THE PRODUCT — the skill-ops loop (the only harness verbs)
./harness capture-skill <name>           # draft a NEW skill
./harness promote-skill <name> --pr      # publish a draft (open a PR)
./harness import <src> --scan --draft --pr  # integrate external skills/libraries (chained; see skill-import)
./harness teach "wrong -> correct -> action"
./harness promote --pr                   # publish learnings (open a PR)
./harness learnings [status | clear | rotate]  # ledger: counts / reset / archive
./harness skills [--search q] [--category c] [--origin o] [--entry] [--check]  # discover skills (map: docs/SKILLS_INDEX.md)

# BUNDLED WORKFLOW — run these thin scripts directly (per the skills)
python3 -m skill_foundry.workflow.run --all-suites --report --open --review
python3 -m skill_foundry.workflow.status   # readiness
python3 -m skill_foundry.lib.cann          # CANN/arch detection
```

## Layout

- `.claude/skills/` — the knowledge (read them first; they are the workflow)
- `docs/SKILLS_INDEX.md` — auto-generated entry points + category map (route tasks here)
- `config/externals.json` — declared external skills (cannbot-skills / ttk / …)
- `skill_foundry/workflow/` — thin, runnable regression scripts the skills call
- `skill_foundry/lib/` — thin stable helpers (parse/diff/perf/targets)
- `skill_foundry/cli/` — the harness: the skill-ops loop + shell
- `hub/` — skill drafts; `learnings/` — captured lessons
- `reports/baseline/<target>.json` — pinned baseline (regression = diff vs it)
- `.githooks/` — pre-push gate; enable `make hooks`, run `make push-check`

## Rules

- Exit codes: `0` clean · `1` ran-with-failures · `2` usage.
- npu-sim needs BOTH compile headers AND the simulator; p99 +15% flags a perf
  regression even if average is stable.
- The baseline is the ground truth — refresh it only deliberately.

(Canonical text of the six rules + automation boundary: [docs/RULES.md](docs/RULES.md).)
## tilelangGym target (SoftLib/ST)

- Skills: `tilelanggym-st-explore`, `tilelanggym-softlib-simt`, `tilelanggym-st-report`,
  `tilelanggym-semantics-gate`, `tilelanggym-vmi-gmap`, `tilelanggym-block-scale`,
  `tilelanggym-column-scale`.
- **USE (gate):** set `TILELANGGYM_PACK` to a closed pack (fixture under
  `demo/fixtures/tilelanggym-pack-ok` for smoke), then
  `python3 -m skill_foundry.workflow.run --target tilelangGym --suite sv567-1xg-clean`
  (and `sv567-nx1-outer`). Validates Motif ladder, Done-bar, TRACE, PRC, PR9, RESULT schema.
- **IMPROVE:** teach Motif/Done-bar/PRC misses via `./harness teach` → promote into the
  tilelanggym-* skills; do not paste dig el/cyc into Motif seeds.
- Full multi-hour opencode clean regress stays **out of band** (`opencode-full` suite
  `enabled:false`).
