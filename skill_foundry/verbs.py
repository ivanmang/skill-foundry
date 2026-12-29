"""Single source of truth for the ./harness CLI surface.

`dispatch.py` builds `./harness help` and per-verb `./harness help <verb>` from
this module; `docs/CLI.md` is generated from the same data (see
`skill_foundry.cli.skills` refresh / check). Keeping the registry here means the
help text, the README reference, and the generated docs can never drift.

Do NOT hand-edit `TEXT_USAGE` / `VERB_HELP` in dispatch.py — add or edit verbs
here instead.
"""

from __future__ import annotations

# (verb, one-line summary, flags hint) — rendered in ./harness help, in order.
PRODUCT_VERBS: list[tuple[str, str, str]] = [
    (
        "capture-skill",
        "Draft a NEW skill into hub/inbox/",
        "[--description, --body, --dry-run]",
    ),
    (
        "promote-skill",
        "Publish a draft into .claude/skills/",
        "[--propose | --apply | --pr]",
    ),
    (
        "teach",
        "Log a correction (a lesson)",
        '["wrong -> correct -> action" | wizard | --edit | --noise]',
    ),
    (
        "learn",
        "Log + promote in one step",
        '["wrong -> correct -> action" | --apply (default) | --propose | --pr | --noise]',
    ),
    (
        "capture-session",
        "Draft learnings from a pi session",
        "[--session X.jsonl | --apply]",
    ),
    ("promote", "Publish learnings into skills", "[--propose | --apply | --pr]"),
    (
        "skills",
        "List/search/load skills · install · refresh",
        "[load <name>] [--search, --why, --trigger, --task, --category, --origin, --owner, --maturity, "
        "--scope, --entry, --name, --inbox, --install, --uninstall, --dry-run, --mine, "
        "--refresh, --check, --json]",
    ),
    (
        "import",
        "Integrate external skills/libraries",
        "[--add, --list, --remove, --scan, --draft, --validate, --apply, --pr, --reject, --undo, --sync, --json]",
    ),
    ("learnings", "List captured learnings", "[status (default) | rotate]"),
    (
        "metrics",
        "Show product-loop telemetry",
        "[--calibrate EVENT_ID --outcome approve|reject | --pending]",
    ),
    (
        "session-report",
        "Per-prompt report: thinking, skills used, skills missed",
        "[--session X.jsonl] [--prompt N] [--json]",
    ),
    (
        "routing-report",
        "Auto-generate a skill-routing report for one task",
        "[--st <id> | --cwd <path>] [--task <id>] [--session <id>] [--notes <file>] [--out <file>] [--stdout] [--json]",
    ),
    (
        "eval-paired",
        "Paired (with/without) skill evaluation",
        "[--plan | --run [id …] | --report | --decide SKILL=keep|fix|retire --reason] [--json]",
    ),
    (
        "cadence",
        "Monthly skill-health cadence (scoreboard + triage + drift check)",
        "[--no-write | --eval | --json]",
    ),
]

# (verb, one-line summary) — shell verbs, rendered after the product verbs.
SHELL_VERBS_HELP: list[tuple[str, str]] = [
    ("menu", "Curated menu (bare ./harness default)"),
    (
        "selfcheck",
        "Compile + spec + reference integrity + index freshness + demo smoke",
    ),
]

# Detailed per-verb help (`./harness help <verb>`).
VERB_HELP: dict[str, str] = {
    "capture-skill": """\
./harness capture-skill <name> [--description "…"] [--body "…"] [--dry-run]
Draft a NEW skill into hub/inbox/<name>/SKILL.md (wizard / editor for the body).
Example: ./harness capture-skill code-review --description "Review PRs against house style"
""",
    "promote-skill": """\
./harness promote-skill [<name>] [--propose | --apply | --pr]
Publish a draft from hub/inbox/ into .claude/skills/ (gated + LLM-reviewed; a human merges the PR).
Example: ./harness promote-skill code-review --pr
""",
    "teach": """\
./harness teach — log a correction (append-only)
  "wrong -> correct -> action"  one-line shorthand
  (no args)                     interactive wizard
  --edit                        open $EDITOR with a template
  --noise                       one-off (not reusable) → status: rejected

Example: ./harness teach "vcvt mismatch -> known pattern, annotate -> promote to known-failures"
""",
    "learn": """\
./harness learn — log a correction and promote it in one step
  "wrong -> correct -> action"  shorthand (logged, then promoted)
  --apply                       apply locally (default, no commit/push)
  --propose                     stop after printing the reviewable diff
  --pr                          push a branch + open a PR (a human merges)
  --noise                       capture as one-off (rejected) and skip promotion

Example: ./harness learn "vcvt mismatch -> annotate as known -> add to known-failures" --pr
""",
    "capture-session": """\
./harness capture-session [--session X.jsonl | --apply]
Draft learnings from a pi session log into learnings/recent.md.
Example: ./harness capture-session --session ~/.pi/agent/sessions/foo.jsonl --apply
""",
    "promote": """\
./harness promote — publish pending learnings into skills (gated + LLM-reviewed)
  --propose  print a reviewable diff (no write)
  --apply    write the edits locally (no commit)
  --pr       branch + push + open a PR (a human merges)

Review and the mechanical gates are MANDATORY: there is no --no-review,
no --force, and no --direct. Publish only via --pr, which opens a PR.

Examples:
  ./harness promote --propose   # review the diff first
  ./harness promote --pr        # apply + push a branch + open a PR
""",
    "skills": """\
./harness skills [load <name>] [--search <q>] [--why <reason>] [--trigger <t>] [--task <id>] [--category <c>] [--origin <o>] [--scope core|all] [--entry] [--inbox] [--install | --uninstall] [--dry-run] [--mine] [--refresh] [--check] [--json]
List/search skills (published .claude/skills/ + drafts hub/inbox/).
  load <name> print a skill's SKILL.md (+ references); published first, then hub/inbox drafts
  --search    filter by name/description/category substring
  --why       routing reasoning (REQUIRED for load and non-JSON search; recorded in telemetry)
  --trigger   how a load was chosen: user-typed | agent-proactive | searched-then-loaded | composed-by-skill
  --task      task id tag (e.g. tilelangGym/sv8) recorded for the outcome join
  --category  filter by exact category
  --origin    filter by exact origin (native | cannbot)
  --owner     filter by exact owner (skill-foundry | cannbot)
  --maturity  filter by maturity (ready | draft | deprecated)
  --include-deprecated
              list/search skills that maturity: deprecated hides by default
  --name      only this skill (repeatable; --install/--uninstall)
  --scope     preset: 'core' = the owned (origin: native) skills
  --entry     entry points only
  --refresh   rewrite hub/catalog.json + docs/SKILLS_INDEX.md + README count + docs/CLI.md
  --check     fail if catalog/index/README count/CLI.md are stale (no writes)
  --install   symlink skills into each detected agent's user dir (respects filters)
  --uninstall remove the harness skill symlinks (respects filters)
  --dry-run   with --install/--uninstall: show what would change (no writes)
  --mine      show what each detected agent can see vs the hub
Examples: ./harness skills --search review --why "review intent"      ./harness skills --install --scope core      ./harness skills --mine      ./harness skills load pto-isa --why "routing reason"
""",
    "import": """\
./harness import [<source>] [--add | --list | --remove | --scan | --draft | --validate | --apply | --pr | --reject | --undo | --sync] [--json]
Integrate external skills/libraries into the harness (discover → relevance → draft → promote).
Flags chain in order — `--scan --draft --validate --pr` runs the whole loop in one go
(a single flag still works alone; `--sync` / `--reject` stay standalone).

  --add <name> --type <t> --path <loc> | --git <url> [--origin <o>] [--owner <o>] [--mode vendor|reference|passthrough]
                      register an external source (writes config/imports.json)
  --list              list registered sources
  --remove <name>     deregister a source (registry entry only; never removes skills)
  <source> --scan     relevance check per candidate (deterministic + IMPORT_REVIEWER)
  <source> --draft    convert RELEVANT candidates into hub/inbox/<name>/ (+ references/)
                      (reuses the last --scan verdicts; add --rescan to re-judge)
  <source> --validate run the spec gate (validate_skills --strict) over the drafts
  <source> --apply    promote drafts locally (gates + SKILL_REVIEWER; no commit/PR)
  <source> --pr       promote drafts + commit + push + open a PR (a human merges)
  <source> --reject <name> [--undo]
                      mark candidate(s) rejected so --draft/--sync skip them (--undo restores)
  <source> --sync     re-fingerprint the source and refresh drifted snapshots, then re-scan

Examples:
  ./harness import --list
  ./harness import --add skills-library --type knowledge-library --path ~/skills-library
  ./harness import skills-library --scan
""",
    "learnings": """\
./harness learnings [status | clear | rotate]
Manage the learnings ledger (learnings/recent.md).
  status  print pending/promoted/rejected counts (default)
  clear   reset recent.md to a blank ledger, no archive (refuses if pending remain)
  rotate  archive recent.md and start a fresh one (refuses if pending remain)

Example: ./harness learnings status
""",
    "metrics": """\
./harness metrics [--calibrate EVENT_ID --outcome approve|reject] [--pending]
Show product-loop telemetry; calibrate a reviewer judge event after the fact.
  --pending  list uncalibrated judge events

Example: ./harness metrics --calibrate c7839ad8f58b --outcome approve
""",
    "session-report": """\
./harness session-report [--session X.jsonl] [--prompt N] [--json]
Per-prompt human-readable report for a pi session: thinking process, skills
used, skills missed. Defaults to the current session ($PI_SESSION_FILE).

Example: ./harness session-report
Example: ./harness session-report --session ~/.pi/agent/sessions/foo.jsonl --prompt 2
""",
    "eval-paired": """\
./harness eval-paired [--plan | --run [id …] | --report | --decide SKILL=keep|fix|retire --reason '…'] [--json]
Paired (with/without) skill evaluation (SKILLSBENCH_PLAN.md Phase 4): run each task in
config/eval_tasks.json twice through the same model — with the routed SKILL.md and
without it — grade both reports with a deterministic verifier, record skill.eval
events, and recommend keep / fix-boundary / retire per skill.
Examples:
  ./harness eval-paired --plan
  ./harness eval-paired --run            # all tasks × both arms
  ./harness eval-paired --report
  ./harness eval-paired --decide git-version-management=fix --reason 'tie: model covers it'
""",
    "routing-report": """\
./harness routing-report [--st <id> | --cwd <path>] [--task <id>] [--repo <path>] [--session <id>] [--notes <file>] [--out <file>] [--stdout] [--json]
Auto-generate a skill-routing report for one task (any repo): joins
.cache/metrics.jsonl (skills loaded/searched/missed + why) with a task outcome.
--st <id> attaches a tilelangGym bench spine; --cwd <path> scopes skill events
and discovers a result file; --task <id> scopes skill events by the recorded
task tag; --notes appends a maintained human section.

Example: ./harness routing-report --st sv8
Example: ./harness routing-report --cwd ~/pto-isa --session <id>
Example: ./harness routing-report --st sp6 --task tilelangGym/sp6
""",
    "selfcheck": """\
./harness selfcheck — compile + skill-spec + reference integrity + index freshness + demo smoke.
Example: ./harness selfcheck
""",
    "cadence": """\
./harness cadence [--no-write | --eval | --json]
Monthly skill-health cadence (SKILLSBENCH_PLAN.md Phase 5): regenerate the scoreboard,
snapshot-diff it against the last run, triage telemetry into actions (zero-hit searches
→ description fixes · wrong-skill interventions → boundary fixes · FAIL joins → content
fixes), and check paired-eval coverage for the top-loaded skills. --eval also runs the
paired re-evaluation.
Example: ./harness cadence --eval
""",
}

# The bundled regression workflow — thin scripts, run directly (not harness verbs).
BUNDLED_WORKFLOW: list[tuple[str, str, str]] = [
    ("run", "run suites", "[--suite X | --all-suites] [--report|--open|--review] …"),
    ("report", "run.json → report.md/.html", "[--open] [--known]"),
    ("review", "diff a run vs the pinned baseline", "[--run reports/<id>/run.json]"),
    ("status", "one-glance readiness dashboard", "[--target X] [--json]"),
    ("diagnose", "check this machine + print the exact fix", "[--strict]"),
    ("onboarding", "guided first-run setup", ""),
    ("demo", "interactive sandboxed walkthrough (no hardware)", "[--straight]"),
    ("guide", "interactive tour of the real flow", ""),
    ("history", "list recent runs", ""),
    ("clean", "clean run dirs", "[--dry-run] [--keep N]"),
    ("validate", "validate config", ""),
    ("cann", "which CANN supports which arch", "[--scan] [--json]"),
    ("baseline.sh", "re-pin reports/baseline/<target>.json", "[--force] <target>"),
]


def usage_text() -> str:
    """Render the `./harness help` body from the registry above."""
    lines = [
        "usage: ./harness <command> [args]",
        "",
        "THE PRODUCT — the skill-ops loop (capture → promote → hub → discover):",
    ]
    for name, summary, flags in PRODUCT_VERBS:
        lines.append(f"  {name:<15} {summary:<38} {flags}".rstrip())
    lines += [
        "",
        "SHELL:",
    ]
    for name, summary in SHELL_VERBS_HELP:
        lines.append(f"  {name:<15} {summary}")
    lines += [
        "",
        "  help           Show this help — or: ./harness help <verb>",
        "  version        Show the harness version                [--short]",
        "",
        "The bundled regression workflow (run → report → review, capability detection,",
        "baseline, readiness) is NOT part of the harness. It lives as directly-runnable",
        "thin scripts that the skills reference as knowledge:",
        "",
        "  python3 -m skill_foundry.workflow.run [--all-suites | --suite X …]",
        "  python3 -m skill_foundry.workflow.report · .workflow.review · .workflow.status",
        "  python3 -m skill_foundry.lib.cann   (CANN/arch detection)",
        "",
        "See .claude/skills/ for the full, self-contained workflow knowledge.",
        "",
        "Examples:",
        "  ./harness capture-skill code-review",
        '  ./harness teach "vcvt mismatch -> annotate as known -> add to known-failures"',
        "  ./harness promote --pr            # publish learnings (open a PR, human merges)",
        "  ./harness skills --search review  # discover skills",
    ]
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    """Escape pipe characters so they don't break a Markdown table cell."""
    return text.replace("|", "\\|")


def cli_markdown() -> str:
    """Render docs/CLI.md from the registry (single source for the README ref)."""
    lines = [
        "# CLI Reference",
        "",
        "_Auto-generated from `skill_foundry/verbs.py` — edit that file, then run "
        "`./harness skills --refresh` (or `./harness selfcheck` to detect staleness)._",
        "",
        "## `./harness` — the skill-ops loop (capture → promote → hub → discover)",
        "",
        "| Verb | Purpose | Flags |",
        "|---|---|---|",
    ]
    for name, summary, flags in PRODUCT_VERBS:
        lines.append(f"| `{name}` | {_cell(summary)} | {_cell(flags)} |")
    for name, summary in SHELL_VERBS_HELP:
        lines.append(f"| `{name}` | {_cell(summary)} | |")
    lines += [
        "| `help` | Show this help — or `./harness help <verb>` | |",
        "| `version` | Show the harness version | `--short` |",
        "",
        "## Bundled regression workflow — run directly (the skills reference these)",
        "",
        "| Command | Purpose | Flags |",
        "|---|---|---|",
    ]
    for name, summary, flags in BUNDLED_WORKFLOW:
        if name == "baseline.sh":
            cmd = "`bash skill_foundry/workflow/baseline.sh`"
        elif name == "cann":
            cmd = f"`python3 -m skill_foundry.lib.{name}`"
        else:
            cmd = f"`python3 -m skill_foundry.workflow.{name}`"
        lines.append(f"| {cmd} | {_cell(summary)} | {_cell(flags)} |")
    lines += [
        "",
        "Run `./harness help <verb>` for a verb's detailed examples.",
    ]
    return "\n".join(lines) + "\n"
