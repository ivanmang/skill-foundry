# Creating Skills — A Guide for New Users

This is the step-by-step guide for adding a **new** skill to skill-foundry.
It assumes you've cloned the repo and know the two loops at a high level. If
not, read [USER_JOURNEY.md](USER_JOURNEY.md) first.

**The one-sentence version:** every new skill goes
**author → propose → gate → `--pr` → refresh → selfcheck**, and the only
write to the shared corpus is a human-merged PR.

---

## Fast path — human-source-first (recommended)

**The one-sentence version:** a **human** supplies the procedure, the **agent**
formats it, and every new skill must cite its human source — the reviewer
rejects drafts that don't. The loop stays
**source → draft → gate → `--pr` → refresh → selfcheck**, and the only write to
the shared corpus is a human-merged PR.

> **Pretraining triage (ask this first):** *would a frontier model without this
> skill still produce this procedure?* If yes — it is **not a skill**: put it in
> code comments, a README, or a runbook instead. Skills are for domain SOPs
> underrepresented in pretraining (repo-specific commands, tool quirks,
> measured constants), not for things the model can derive on its own.

```text
You (human) — supply the procedure source, one of:
  · a command log / session transcript of the procedure actually working
  · a correction:  ./harness teach --attribution wrong_skill|missing_skill …
  · a written checklist or review note (runbook, PR, postmortem)
  If you can't point at one, it isn't a skill yet — capture it when it happens.

Agent (mechanical only — do not invent procedure content):
  1. ./harness skills --search <topic>              # dedupe — extend, don't fork
  2. hub/inbox/<name>/SKILL.md                        # structure the SOURCE into:
       ordered steps · when NOT to use · defaults · verifier-critical details
       frontmatter: name/description/category/origin/owner/maturity
                   + source: <cite the human artifact>   # REQUIRED (Phase 2)
  3. ./harness promote-skill <name> --propose         # gate dry-run, fix loop
  4. ./harness promote-skill <name> --pr              # gates + review + PR

You:
  - check the draft against your source: does it faithfully represent
    *your* procedure — not an embellished version of it?
  - review the PR diff and merge
```

The agent may skip `capture-skill` and author the file directly (it's just
Markdown) — `promote-skill` picks up any draft from `hub/inbox/`. What it may
**not** skip is the `source:` citation: a draft without one is rejected at
review (that is the Phase-2 gate — the model formats, the human authors). Use
`capture-skill` only when a human is typing interactively; it leaves the
frontmatter minimal. Sections §2–§6 below are the *reference* these steps rest
on — read them only when a draft needs correcting.

**What "done" means for the agent** (all machine-checkable):
- frontmatter complete — `name` matches the folder, `description` states what + when
- `category` / `origin` / `owner` / `maturity` set
- **`source` cites the human artifact** — LRN id, transcript pointer, command
  log, or checklist; `origin: library` vendor snapshots are exempt (their
  fingerprinted `metadata.source` is the provenance)
- **style contract** — body ≤ 250 lines (400 hard cap) · a "when NOT to use"
  boundary · a declared fallback when `entry`/`stages` fronts a pipeline ·
  ordered steps before long prose (§3)
- no dangling `skill:` refs · no secrets · no TODO/FIXME placeholders
- `promote-skill` gates pass (spec + style + no-secrets + review)
- after promotion: `validate_skills` clean + `selfcheck` green

---

## 0. Before you start — is this a *new* skill?

Decide which loop you're in. This decides the command.

| You want to… | Use | Command |
|---|---|---|
| Add a **new** skill (new domain/capability) | the *draft* path | `./harness capture-skill …` → `./harness promote-skill --pr` |
| Add knowledge to an **existing** skill (a gotcha, known failure, threshold) | the *learning* loop | `./harness teach …` → `./harness promote --pr` |
| Bring in a skill from **another repo** | vendor + index | copy/symlink its folder into `.claude/skills/` (e.g. `npx skills add`) → `./harness skills --refresh` |

This guide covers the first row (a new skill). The learning loop is
[USER_JOURNEY.md](USER_JOURNEY.md) §7. `config/externals.json` is *not* an
import path — it only declares external names so cross-skill references resolve.

> Before creating, check it doesn't already exist:
> `./harness skills --search <topic>`. Extend an existing skill instead of
> forking one.

### Importing from an external source

To bring in many skills at once — from a git repo, an agent skills directory, or
an independent knowledge library — use the harness's `import` verb instead of
hand-vendoring each folder. It discovers candidates, checks relevance (semantic
scope + corpus-aware dedupe), drafts the relevant ones, and publishes them
through the same gated, human-merged path:

```bash
./harness import --add <name> --type knowledge-library|agent-skills|local-dir --path <loc>
./harness import <name> --scan --draft --validate --pr   # the whole loop, chained (or run each flag alone)
./harness import <name> --sync                            # refresh after the source changes
```

Full guide: [Importing Skills](IMPORTING_SKILLS.md). The agent-facing procedure
lives in `.claude/skills/skill-import/SKILL.md` (route to it with
`skill:skill-import`).

---

## 1. What a skill actually is

A skill is a folder containing a `SKILL.md`, optionally with bundled files:

```text
my-skill/
├── SKILL.md          ← required: frontmatter + instructions
├── references/       ← optional: extra docs the skill reads
├── scripts/          ← optional: executable helpers
└── assets/           ← optional: templates, fixtures
```

Skills live canonically in `.claude/skills/`. (`.agents/skills/` symlinks to the
same place, so Pi and open-standard agents see them too.)

---

## 2. Draft the skill

```bash
./harness capture-skill my-skill \
  --description "What it does. Use when <trigger>."
```

- `--description` sets the routing text (what + when); if omitted, it's prompted for.
- `--body "…"` provides the instructions directly; if omitted, your `$EDITOR` opens for the body (in an interactive session).
- `--dry-run` prints the `SKILL.md` instead of writing.

This writes a **draft** into `hub/inbox/my-skill/SKILL.md` — nothing lands in
`.claude/skills/` yet. If you prefer to hand-write, you can create the folder in
`.claude/skills/` directly.

> **Heads-up:** `capture-skill` writes only a *minimal* frontmatter — `name`,
> `description`, `license`, and `metadata.status: draft`. Add `category`,
> `origin`, `owner`, `maturity`, and `source` yourself (below) before
> promoting, or the skill won't surface in category/owner discovery — or will be
> rejected at review for a missing source citation.

### The frontmatter

Fill every field. Use an existing native skill (e.g.
`.claude/skills/run-testcase/SKILL.md`) as a template.

```markdown
---
name: my-skill                 # MUST match the folder name (see rules below)
description: >
  <what the skill does>. Use when <trigger / routing condition>.
license: CANN Open Software License Agreement Version 2.0
compatibility: Requires python3 and git.
category: regression           # REQUIRED for hub discovery
origin: native                 # native | cannbot | local
maturity: ready                # ready | draft | deprecated
owner: skill-foundry           # or your team
source: LRN-20261209-171359-9e167119   # the human artifact (see below)
---

# My Skill
```

### Frontmatter rules (enforced by `validate_skills.py`)

| Field | Required? | Rule |
|---|---|---|
| `name` | ✅ | lowercase-hyphen, `[a-z0-9-]` only, ≤64 chars, **no leading / trailing / consecutive hyphens**, **must match the folder name** |
| `description` | ✅ | ≤1024 chars; state **what it does** *and* **when to use it** (this is how the model routes to it) |
| `license` | optional | name or bundled license file |
| `compatibility` | optional | ≤500 chars |
| `category` | ⚠️ required by hub | optional per spec, but **missing = a warning and the skill won't surface in category discovery** |
| `origin` / `owner` / `maturity` | recommended | drives `--origin/--owner/--maturity` filters + catalog |
| `source` | ✅ at promotion (Phase 2) | free text citing the **human artifact** this skill was derived from: an LRN id (`LRN-2026…`), a transcript/session pointer, a command log, or a checklist/review (`PR #42`). Not spec-validated on the corpus (legacy skills predate it); the **reviewer rejects new drafts without it**. `origin: library` vendor snapshots are exempt — their fingerprinted `metadata.source` is the provenance |
| `entry` | optional | `true` marks an entry-point skill (surfaced first in discovery) |
| `disable-model-invocation` | optional | `true` = only loadable via `/skill:name` |

---

## 3. Write the instructions body

Follow the house pattern — **portable first, accelerator second**, so the skill
works even outside this repo:

1. **`# <Title>`** — one line.
2. **`## Portable procedure`** — the real commands, env, and rules the skill
   teaches. Assume the reader has no skill-foundry checkout. Reference bundled
   files by relative path (`references/…`, `scripts/…`).
3. **`## Accelerator (optional — if skill-foundry is checked out)`** — the
   one-liner(s) that collapse the procedure (`python3 -m skill_foundry.…`).
4. **`## Gotchas`** — add-only bullets for tripwires and known failures.
   *(This is also the section `promote` appends to during the learning loop.)*
5. **`## Output`** — what the skill produces.

**Cross-references must resolve.** If you reference another skill, use a
`skill:<name>` URI, `../<name>/SKILL.md`, or `skills/<name>/` — and the name
must exist locally *or* be declared in `config/externals.json`. Unknown names
fail validation:

```markdown
See `skill:pto-isa` for the env and suite matrix.
```

### Style contract (enforced at promotion)

Every new or edited skill must pass the SkillsBench style contract
([SKILLSBENCH_PLAN.md](SKILLSBENCH_PLAN.md) Phase 1; measured in
[SKILL_HEALTH.md](SKILL_HEALTH.md)):

| Rule | Requirement | Gate |
|---|---|---|
| Compact | SKILL.md body ≤ **250** lines (soft) — **> 400 blocks promotion** | error > 400 · warning > 250 |
| Bounded | a "**when NOT to use**" statement — heading, a `Out of scope:`/`Not for …` line, or a `not for …` clause in the description | error when absent |
| Pipelines declare a fallback | `entry: true` or `stages:` ⇒ one line saying what to do when a required tool/gate is unavailable | error when absent |
| Procedure-first | ordered steps (`1.` …) come **before** any long prose / appendix wall | error when violated |

Push detail into `references/` and link it — that is the progressive-disclosure
pattern the corpus standardizes on. Two documented carve-outs:

- **`origin: library`** vendor snapshots are exempt from the line count only
  (their `references/` must stay fingerprint-verified — `--sync` refreshes them).
- **`config/style_exemptions.json`** (`{skill: reason}`) waives the contract for
  a legacy skill that must be edited before its Phase 3 slim lands — each entry
  needs a reason; the file is itself reviewable diff.

The same gate runs at `--propose`, `--apply`/`--pr`, in the import loop
(`import <src> --validate`), and in CI on every SKILL.md the branch adds or
edits — untouched legacy skills are not targeted until they are touched.

---

## 4. Propose and validate (no write yet)

```bash
./harness promote-skill --propose my-skill   # preview + gate dry-run (spec + style + secrets) — writes nothing
```

`--propose` shows which files will be copied (and that the draft gets removed),
and **dry-runs the same mechanical gates as `--apply`** — including the style
contract above — so problems surface before the reviewer runs. It exits `2`
with fix hints when a gate would block. The preview still doesn't show the full
diff — open `hub/inbox/my-skill/SKILL.md` to review the content.

You don't need a separate validation step for the draft: **`promote-skill`
re-runs the spec + no-secrets + review gates on the draft** (§5) before it
writes anything. Choose `--apply` for a local-only promote, or `--pr` to commit
+ open the PR.

After the skill is promoted (now in `.claude/skills/`), validate the *published*
corpus — this also checks cross-skill reference integrity, which needs the full
skill set present:

```bash
python3 -m skill_foundry.lib.validate_skills   # spec + reference integrity (published skills)
./harness selfcheck                            # + compile + index freshness + demo smoke
```

The spec checks are: `SKILL.md` present · valid frontmatter · `name` matches the
folder · name/description lengths + character rules · `category` present
(warning only) · every cross-skill reference resolves to a local skill or a
declared external (`config/externals.json`).

---

## 5. Publish — gated, LLM-reviewed, human-merged

```bash
./harness promote-skill --pr my-skill
```

`--pr` = copy into `.claude/skills/` + remove the draft + commit on a
`feat/skill-<name>-<date>` branch + push + **open a PR**. Before anything is
written, the harness runs the gates and the review:

| Gate | What it checks |
|---|---|
| spec | `validate_skill()` — valid frontmatter (name matches folder, description present, length caps) |
| style | SkillsBench contract — compact body, applicability boundary, pipeline fallback, procedure-first (§3) |
| no-secrets | token / private-key pattern scan |
| review — built-in judge | dangling cross-skill refs · secrets · TODO/FIXME placeholders · contradiction vs existing checks |
| review — LLM judge | `SKILL_REVIEWER` must reply `APPROVE`; without it you approve interactively, and non-interactive sessions **fail closed** |

(The add-only / size-cap gates belong to the *learning* loop, which edits an
existing skill line-by-line; copying a brand-new skill is already add-only.)

A **human merges the PR** after CI is green — that is the final, deliberate step.
For local-only iteration (no push), use `./harness promote-skill --apply`.

> **Recommended:** set `export GH_TOKEN=<token>` (GitHub), or run `gh auth login`,
> so `--pr` can auto-create the PR. Without it, the agent pushes the branch and
> prints a manual PR-new URL. (External gitcode-origin repos use `GITCODE_TOKEN`
> instead — see `.claude/skills/skill-maintainer/references/pr-automation.md`.)

---

## 6. Index, verify, and make it discoverable

```bash
./harness skills --refresh     # regenerate hub/catalog.json + docs/SKILLS_INDEX.md
./harness skills --check       # fail if catalog/index are stale (no writes)
./harness selfcheck            # compile + spec + reference integrity + index + demo
./harness skills --mine        # does each installed agent actually see it?
```

To make it always-on in your own agents (any directory, not just inside the
repo):

```bash
./harness skills --install --name my-skill   # symlink just this one into ~/.claude/skills/, ~/.pi/skills/, ~/.agents/skills/
# narrower filters: --name (repeatable) · --category <c> · --entry · --origin · --owner · --maturity
# then restart the agent, or /reload (Pi / Claude Code)
```

---

## End-to-end, copy-paste

```bash
# 0. dedupe
./harness skills --search my-topic

# 1–2. draft (from YOUR source — the citation is required at promotion)
./harness capture-skill my-skill --description "…" --source "LRN-… / transcript / command log" --body "…"

# 3. validate (loop here until clean)
python3 -m skill_foundry.lib.validate_skills

# 4. publish
./harness promote-skill --pr my-skill

# 5. index + verify + install
./harness skills --refresh && ./harness selfcheck
./harness skills --install --name my-skill
```

## Checklist (all boxes before you open the PR)

- [ ] `name` matches the folder, lowercase-hyphen, ≤64 chars
- [ ] `description` says **what + when** (≤1024 chars)
- [ ] `category` + `origin` + `owner` + `maturity` set
- [ ] **`source` cites the human artifact** (LRN id / transcript / command log / checklist) — or `origin: library`
- [ ] pretraining triage passed: a frontier model *without* the skill would **not** produce this procedure
- [ ] style contract: body ≤ 250 lines · "when NOT to use" boundary · fallback if `entry`/`stages` · steps before long prose
- [ ] portable procedure *before* the accelerator section
- [ ] bundled files referenced by relative path
- [ ] no dangling cross-skill references (or declared in `externals.json`)
- [ ] `validate_skills` passes; `selfcheck` green
- [ ] no secrets; diff is small and add-only

## Common mistakes

| Symptom | Fix |
|---|---|
| Validation: `name … does not match parent directory` | rename the folder or the `name` field to match |
| Validation: `name … invalid` | no `_`, no capital letters, no `--`, no leading/trailing `-` |
| Gate: `review: no human-source citation` | add frontmatter `source:` (or a body `Source:` line) citing the command log / correction / transcript / checklist |
| Review: the judge asks "would a model produce this anyway?" | pretraining triage — if yes, it's code comments / docs, not a skill (SKILLSBENCH_PLAN.md P2) |
| Warning: `category is missing` | add `category:` to frontmatter and re-`refresh` |
| Gate: `style: body … hard cap` | move detail into `references/`, keep the body a compact procedure |
| Gate: `style: no applicability boundary` | add a `## When NOT to use` section or a `not for …` clause in the description |
| Gate: `style: pipeline skill … without a lightweight fallback` | declare the degraded path when a required tool/gate is unavailable |
| Gate: `style: not procedure-first` | put ordered steps before long prose; push appendix material to `references/` |
| Legacy skill blocked while hot-fixing | add a reviewed `{skill: reason}` entry to `config/style_exemptions.json` (and a Phase 3 ticket) |
| `reference to unknown skill 'x'` | fix the link or declare `x` in `config/externals.json` |
| skill not showing up in the agent | `./harness skills --install --name my-skill`, then restart / `/reload` |
| `--pr` printed a PR-new URL instead of creating one | set `GH_TOKEN` (or `gh auth login`) — see `.claude/skills/skill-maintainer/references/pr-automation.md` |