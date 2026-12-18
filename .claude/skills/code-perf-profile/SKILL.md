---
name: code-perf-profile
description: Initialize a performance-optimization workspace and extract profiling metrics for an AscendC operator. Use when starting a new optimization session or refreshing profiling data.
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
source: split from code-performance-advisor (Phase 3)
---

# Code Performance Profile

Initialize the workspace and extract profiling metrics before analysis.

## When NOT to use

- Do not use for generating optimization suggestions (use `code-perf-analyze`).
- Do not use for producing the final report or capturing rules (use `code-perf-report`).
- Do not use if the workspace is already initialized and profiling data is current.

## Procedure

1. Bootstrap the rule index once (if not already done):
   ```bash
   cd .claude/skills/code-performance-advisor
   bash bootstrap.sh
   ```
2. Initialize or refresh the workspace for the operator:
   ```bash
   python3 scripts/analysis_engine/init_workspace.py --op <op_name>
   # add --overwrite when re-profiling or code changed
   ```
3. Confirm the expected layout exists:
   ```
   workspace/inputs/{op}/
   ├── code/op_host/ + op_kernel/
   └── profiling/op_summary.csv
   ```
4. Hand off to `code-perf-analyze` with the operator name.

## Fallback

If `init_workspace.py` fails or the CSV is missing, stop and ask for a valid profiling CSV path before continuing.

## References

- Original workflow and scripts live in `code-performance-advisor`.
- See `subskills/Init_workspace.md` in the parent skill for details.
