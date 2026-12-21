---
name: ops-direct-invoke-flash
description: Use when building a new Ascend C or Ascend950 Reg API kernel from a CPU function, math formula, code snippet, or text description.
argument-hint: <源文件或描述>
disable-model-invocation: true
effort: high
allowed-tools: Read, Edit, Write, Bash, Glob, Grep, Agent, TaskCreate, TaskUpdate, TaskList, TaskGet, SendMessage
hooks:
  PreToolUse:
    - matcher: "Bash"
      hooks:
        - type: command
          command: "${CLAUDE_SKILL_DIR}/hooks/pre-build-check.sh"
          # 仅在真正触发编译的 make/cmake 命令上运行；避免 `mkdir build`、`rm -rf build` 等误触发。
          if: "Bash(*make*)"
          timeout: 10
          statusMessage: "Checking for host-only helpers in kernel code..."
  PostToolUse:
    - matcher: "Write|Edit"
      hooks:
        - type: command
          command: "${CLAUDE_SKILL_DIR}/hooks/post-edit-reminder.sh"
          if: "Edit(*.asc)|Write(*.asc)"
          timeout: 5
          statusMessage: "Verifying kernel code conventions..."
category: ops-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
entry: true
relations:
  specializes: [ops-direct-invoke]
---

# Ascend C kernel from scratch

Build an Ascend C or Ascend950 Reg API kernel from a CPU function, formula, snippet, or description.
Open one stage at a time. Do not load them all.

**Source:** `$ARGUMENTS`. If empty, stop and ask.

## Stages

| Stage | Open |
|---|---|
| 0. Prepare | `references/stage-0-prepare.md` |
| 1. State tracking | `references/stage-1-state.md` |
| 2. Compilable skeleton | `references/stage-2-skeleton.md` |
| 3. Definition doc | `references/stage-3-define.md` |
| 4. Design doc | `references/stage-4-design.md` |
| 5. Test suite | `references/stage-5-tests.md` |
| 6. Kernel implementation | `references/stage-6-kernel.md` |
| 7. Verify + test gates | `references/stage-7-verify.md` |
| 8. Closing docs | `references/stage-8-docs.md` |

When to use, complexity tiers, the simple-path shortcut: `references/overview.md`.
Rollback, agent usage, troubleshooting: `references/rollback-and-usage.md`.

## Order

Prepare, track state, skeleton, define, design, tests, kernel, verify, docs.
The full original text is in `references/original-workflow.md`.
