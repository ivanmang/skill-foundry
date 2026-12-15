## Phase R2: Verify + commit

After refresh or init:
1. `git diff output/<project>/docs/REPORT.md` — sanity-check the edit.
2. **Report ≠ Log gate (BLOCKING, write-time)** — run `python3 src/scripts/report_not_log_lint.py output/<project>/docs/REPORT.md`. If `report_not_log_violations>0`, do **NOT** commit — fix the flagged front-section log narrative first (move the how-we-got-here / event-phrases to a later 历史/调查 section; keep §1-2 comparison-data-only). This catches a Report≠Log regression at write-time, not only at the next audit. (The original incident was an inline hand-edit that never ran the skill — so ALSO apply this lint manually after any inline REPORT.md edit, per the "Report ≠ Log" cardinal rule's EDIT-TRIGGER.)
2a. **Jargon gate (BLOCKING, write-time)** — run `python3 src/scripts/report_jargon_lint.py output/<project>/docs/REPORT.md`. If `report_jargon_violations>0`, do **NOT** commit — rewrite the flagged front prose into plain customer-facing language (move cannbot / OL-/DEBT- / PARTIAL_PERSIST / commit-SHA / task-ID jargon out of §1-2 into §implementation/§history, or drop it). Owner's TOP report-quality concern.
2b. **Archive-link gate (BLOCKING, write-time)** — run `python3 src/scripts/report_archive_link_lint.py output/<project>/docs/REPORT.md`. If `report_archive_link_violations>0`, do **NOT** commit — add a `归档:` markdown link under each flagged core-results table pointing at its kernel dir (and `verification.json` when present), e.g. `归档: [<op>](src/kernels/<op>/) · [verification.json](src/kernels/<op>/verification.json)`. (Path is relative to the REPORT.md location.)
2c. **Concision advisory (NON-BLOCKING, write-time)** — run `python3 src/scripts/report_concision_advisory.py output/<project>/docs/REPORT.md`. Surface its `report_concision_advisories=N` nudges, but it NEVER blocks the commit (advisory only — a writing nudge, not a gate).
3. If refresh: `git add` + commit with message `aog-report-gen: refresh <project>/docs/REPORT.md from verification.json`.
4. If init: do NOT auto-commit (human needs to fill narrative stubs first).

## Migration/backward project status

The core-results table covers the full in-scope migration or backward cohort.
`precision.status` alone determines the status column: PASS and
PASS_WITHIN_TOLERANCE map to DONE, PARTIAL/PARTIAL_PASS map to PARTIAL, FAIL maps
to FAIL, and a missing `verification.json` remains explicit. Performance stays in
its own comparison column and never changes the precision status.

All projects use the standard `core_results`, `determinism`, and `performance`
injection markers. Large cohorts may be grouped by operator category while still
listing every in-scope row.

## Limitations (honest)

- Script-generated tables only cover 3 sections (§核心成果 / §确定性 / §性能). Other sections are human-written; this skill does not auto-generate them.
- Skill does not validate narrative content for correctness — it only checks section presence and cross-link aliveness.
- No anti-drift between REPORT.md narrative claims and verification.json numbers (hard problem; detect only if numbers quoted verbatim in narrative).
- Init template is static; if OUTPUT_PROJECT_LAYOUT §4 evolves, this skill must be updated (tied by convention, not by import).

## References

- `${CLAUDE_PLUGIN_ROOT}/kb/shared/OUTPUT_PROJECT_LAYOUT.md` — canonical directory + REPORT structure
- `src/scripts/gen_report_tables.py` — the table-injection engine
- Cross-generation and backward-generation reports produced by this plugin are the only examples in scope.
