---
name: aog-report-gen
description: >
  Generate or refresh a project-level REPORT.md for an output/{project}/ directory
  (cross-generation migration or backward-generation project). Wraps
  src/scripts/gen_report_tables.py
  (table injection via <!-- BEGIN-GEN:* --> markers) and the canonical 9-section
  structure defined in OUTPUT_PROJECT_LAYOUT.md §4. It is restricted to
  arch22→arch35 migration and backward-generation projects under `output/`.
  Use when an AscendC kernel project needs its report initialized, refreshed, or audited.
  Usage:
    /aog-report-gen {project_name}              # refresh tables in existing REPORT.md
    /aog-report-gen {project_name} --init       # create REPORT.md from template if absent
    /aog-report-gen {project_name} --audit      # dry-run: check sections + freshness, no edits
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
relations:
  composes_with: [aog-knowledge-maintain]
entry: true
---

# aog-report-gen

Generate or refresh a project-level REPORT.md. Open one phase at a time.

## Phases

| Phase | Open |
|---|---|
| R0. Isolated-agent dispatch | `references/phase-r0-dispatch.md` |
| R1. Mode dispatch (init / refresh / audit) | `references/phase-r1-modes.md` |
| R2. Verify and commit | `references/phase-r2-verify.md` |

When to use, the report-vs-log rule, language, table completeness, and the layout contract: `references/rules.md`.

## Order

Dispatch an isolated agent, then init or refresh or audit, then verify.
The full original text is in `references/original-workflow.md`.
