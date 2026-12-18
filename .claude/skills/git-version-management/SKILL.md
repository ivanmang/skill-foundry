---
name: git-version-management
disable-model-invocation: true
description: Use when managing git for operator workspaces — initialization, per-stage commits, worktree parallel isolation, and audit tracing. Scoped to the pipeline's git -C discipline, per-stage file-pattern adds, and workspace isolation checks; not for general git questions the model can answer directly (paired-eval tie, 2026-12-14).
category: repo-ops
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
entry: true
relations:
  composes_with: [cake-evo]
---

# Git version management

Manage git for operator workspaces: init, per-stage commits, and worktree isolation.
Open one module at a time.

## Modules

| Module | When | Open |
|---|---|---|
| 1. Init | New workspace | `references/module-1-init.md` |
| 2. Commit | After each stage | `references/module-2-commit.md` |
| 3. Worktree | cake-evo parallel variants | `references/module-3-worktree.md` |

Execution rules: `references/rules.md`.

## Order

Init once. Commit after every stage. Worktree only for cake-evo.
Always use `git -C` so commits land in the operator repo, not the cake repo.
The full original text is in `references/original-workflow.md`.
