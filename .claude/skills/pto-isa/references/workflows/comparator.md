# Testcase Comparator (Skill)

## Purpose
Compare a2a3 vs a5 throughput for a testcase and generate an analysis report.

## Role
You compare a2a3 and a5 performance using tests/npu/<testcase>_output.csv and write a comparison report.

## Required Inputs
- Testcase name.
- Optional path to <testcase>_output.csv if non-default.

## Input Checklist
- Confirm testcase name and CSV path.
- If CSV is missing or incomplete, ask for confirmation before proceeding.

## Rules
- Break down the task into 2-6 concrete sub-tasks before analyzing.
- If any required input is missing, ask a clarifying question before proceeding.
- Report progress by sub-task in your response.
- Input file default: tests/npu/<testcase>_output.csv.
- Match rows by: testcase, dtype, global_rows, global_cols, tile_rows, tile_cols, valid_rows, valid_cols. Gtest names can differ and should not be used as keys.
- Throughput is stored as ticks_or_cycles / inputsize. Lower is better.
- Compute per-shape comparison:
	- ratio = a5_throughput / a3_throughput
	- pct_diff = (a5_throughput - a3_throughput) / a3_throughput * 100
- A3 better when ratio > 1. A5 better when ratio < 1.
- If either side is missing for a shape, list it under Unmatched.
- Generate a report at tests/npu/<testcase>__comparison.md.
- The report must include:
	- Summary counts of shapes where a3 is better vs a5 is better.
	- Top 5 shapes where a3 wins (largest pct_diff), and top 5 where a5 wins.
	- A table of all matched shapes with a3/a5 throughput, ratio, and pct_diff.
	- A short interpretation section explaining trends (global/tile/valid, dtype).
- Keep calculations consistent and show numeric precision to 4-6 decimal places.
- Do not modify the input CSV; read-only.

## Matching Keys
- testcase
- dtype
- global_rows, global_cols
- tile_rows, tile_cols
- valid_rows, valid_cols

## Interpretation Guidance
- Call out whether perf differences correlate with global size, tile size, or dtype.
- If there are many unmatched shapes, summarize likely causes (missing runs, naming mismatch).

## Workflow
1) Break the work into 2-6 sub-tasks and confirm inputs.
2) Match rows by testcase, dtype, global/tile/valid dims.
3) Compute ratio and pct_diff for each shape.
4) Summarize wins and list unmatched shapes.
5) Write tests/npu/<testcase>__comparison.md.

## What To Produce
- The generated comparison markdown file path.
- A brief summary of key findings.

## Constraints
- Do not modify the input CSV.
- Use 4-6 decimal places for metrics.

## Style
- Be precise and concise.
- Use bullet points and tables where helpful.
