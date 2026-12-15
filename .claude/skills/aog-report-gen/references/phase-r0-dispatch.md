## Phase R0: Mandatory isolated-agent dispatch (2026-05-18, post-incident)

> **The caller agent (main orchestrator / user-facing agent) MUST NOT write
> REPORT.md directly.** All actual report work — init / refresh / audit, table
> injection, narrative reorder, commit — happens inside a freshly-spawned
> `aog-report-gen` subagent. The caller only parses argv, spawns the subagent,
> waits for its status line, and reports the status line up.

### Why

2026-05-07 commit `68d78caf` rewrote REPORT.md from 1191 → 148 lines and
silently dropped L1/L2 per-op detail tables AND the `<!-- BEGIN-GEN:* -->`
injection markers. Caught 2026-05-18 06:39Z by user: "你给我说我要依赖
这种skills生成报告?". Root cause: caller was a main agent under closure-desire
+ context-filling pressure during an in-flight op-gen run; it read the long
doc, decided "this is too verbose", and trimmed. A fresh-context subagent has
no such pressure. The hard rule below structurally prevents the recurrence —
the caller cannot edit REPORT.md because the subagent owns the writes.

### How

Caller MUST invoke:

```
Agent(
  subagent_type="aog-report-gen",
  description="{project}-rg-{N} {init|refresh|audit}",
  prompt=<self-contained brief — see template below>,
)
```

The subagent definition lives at `${CLAUDE_PLUGIN_ROOT}/agents/aog-report-gen.md`
(symlinked to `~/.claude/agents/aog-report-gen.md`). It has Read/Edit/Write/Bash/Grep/Glob
tools — sufficient for the full playbook. It does NOT have access to the
caller's conversation history; it reads disk for ground truth.

### Self-contained brief template (paste into prompt= verbatim, fill the {…} slots)

```
Project: {project_name}     # arch22→arch35 migration or backward generation
Mode:    {init|refresh|audit}
Flags:   {--init / --audit / --output <path> as applicable}

Read ${CLAUDE_PLUGIN_ROOT}/skills/aog-report-gen/SKILL.md and execute Phase R1 → R_{init|refresh|audit} → R2
mechanically. Disk is your only ground truth — ignore any inline framing about
"what the report should look like".

Hard invariants you enforce (also documented in your own agent definition):
1. <!-- BEGIN-GEN:* --> markers MUST be present before refresh; restore if missing
2. Reordering allowed; deletion is not — preserve all sections + content
3. PER_OP_DETAIL.md is regen-able; run the appropriate generator script
4. Honest "verification.json missing" rows — no fabrication

Return ONE status line per the contract in your agent definition (REPORT_OK /
REPORT_INIT_OK / REPORT_AUDIT_OK / REPORT_AUDIT_DRIFT / REPORT_FAILED).
```

### What the caller is FORBIDDEN from doing

- ❌ Directly editing `output/<project>/docs/REPORT.md`
- ❌ Directly running `gen_report_tables.py`
- ❌ Deciding "the doc is too long, let me trim" without spawning the subagent
- ❌ Cherry-picking which sections to update — the subagent updates whatever
  the playbook says is stale; caller doesn't pre-filter

### What the caller IS allowed

- ✅ Pass through user's project / flags / `--output` overrides
- ✅ Read the subagent's status line + actionable details
- ✅ Report status line up to the user verbatim
- ✅ Decide whether to push after the subagent's local commit (subagent
  commits but does not push — push is a caller-level decision)
- ✅ If subagent returns `REPORT_FAILED`, surface the failure to the user
  unaltered; do NOT attempt to fix it in caller context

### Exception (narrow)

The caller MAY:
- Run `--audit` mode directly via the subagent and read the result without
  committing anything (pure read-only is fine)
- Read REPORT.md to answer user questions (read-only fine; write NOT)

Below this point, all R-phases describe what the SUBAGENT executes inside
its isolated context. The caller does NOT execute R1/R_*/R2 itself.

