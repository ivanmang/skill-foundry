## Phase R1: Dispatch on mode

```
if --audit:    go to Phase R_audit  (dry-run, read-only)
if --init:     go to Phase R_init   (create REPORT.md from template)
otherwise:     go to Phase R_refresh (re-inject tables)
```

## Phase R_init — create REPORT.md skeleton

1. Verify `output/<project>/docs/REPORT.md` does NOT already exist. If it does, abort — use refresh instead.
2. Inspect `output/<project>/src/kernels/`; both named and numbered operator
   directories use the same migration/backward project template.
3. Write skeleton per OUTPUT_PROJECT_LAYOUT §4, with:
   - §1 顶部 populated with project name + the canonical ratio-convention block
   - §2-4 as `<!-- BEGIN-GEN:* -->` / `<!-- END-GEN:* -->` marker pairs (script fills on refresh)
   - §3, §5, §6, §7 (手动编译调试记录), §8, §9 as prose stubs with TODO placeholders — human fills
4. Do NOT run the script yet — wait for user to fill narrative stubs, then `/aog-report-gen <project>` to inject tables.

## Phase R_refresh — inject tables

1. Run `python3 src/scripts/gen_report_tables.py output/<project> --output output/<project>/docs/REPORT.md`.
2. Script reads every `output/<project>/src/kernels/*/verification.json`, generates §核心成果 / §确定性 / §性能 tables, injects between existing marker pairs. Missing verification.json → row with `—` dashes.
3. Report what changed: stdout of the script, plus a diff summary (new rows / changed rows / dropped rows).
4. Cross-check: if a kernel verification.json has `status=PARTIAL` or `pass < total`, print a warning so the narrator doesn't silently accept a regression.

## Phase R_audit — dry-run freshness check

1. Parse existing REPORT.md. Enumerate present `<!-- BEGIN-GEN:* -->` sections.
2. Enumerate all `output/<project>/src/kernels/*/verification.json`.
3. For each kernel, check if its row is present + current (compare `verification.json` fields vs current table row). Flag mismatches.
4. Check all 9 canonical sections are present (by heading). **Missing a REQUIRED section (1, 2, 3, 4, 6, 7, 9) is a HARD DRIFT contributor** — not advisory. (§7 手动编译调试记录 is REQUIRED as of 2026-06-22 owner direction — a report with clean final numbers but no manual compile/debug record is DRIFT.) (Caught 2026-06-20: an audit returned `mismatches=0` while §4 确定性验证 was entirely missing despite verification.json carrying determinism data — the verdict must reflect that as DRIFT.)
5. Check cross-links are alive: REPRODUCE.md, README.md (or ../README.md), KB_USAGE_LOG.md, KB_COLD_START_RETROSPECTIVE.md.
6. **Report ≠ Log lint (FIRST-CLASS DRIFT driver, not advisory)** — run `python3 src/scripts/report_not_log_lint.py output/<project>/docs/REPORT.md`. Its `report_not_log_violations=N` mechanizes the "Report ≠ Log" cardinal rule for hand-authored narrative (previously documented-only / LLM-attention-reliant — the exact gap that let the §一-SIMD-as-a-log edit through). **N>0 → DRIFT even if rows + sections all match.** Report the offending line numbers + check codes (C1 log-event-phrase / C2 narrative-where-table-belongs in §1-2). The lint is conservative (skips `>` blockquote pointers + table-cell pass-markers like `✅ 达标` + `归档:` archive-link lines, excludes the intro 1-句范围) and dual-fixture-tested for no-false-positive — see `src/scripts/orchestrator/tests/test_report_not_log_lint.py`.
6a. **Jargon lint (FIRST-CLASS DRIFT driver)** — run `python3 src/scripts/report_jargon_lint.py output/<project>/docs/REPORT.md`. Its `report_jargon_violations=N` flags internal-harness jargon in the FRONT (核心数据) prose (owner's TOP concern, "cannbot 套壳/骗人"): cannbot / 商用 / PARTIAL_PERSIST / OL-/DEBT- IDs / competitor_mare / pass_a-pass_b / blackbox / lane-health / ratio-gate / bare commit-SHAs / task-IDs / P0-tags. **N>0 → DRIFT.** Conservative: PROSE only (skips tables / `>` blockquotes / headings / code fences), strips backtick code spans (legit `verification.json` etc. survive), excludes intro; jargon in §implementation/§history is allowed. Dual-fixture-tested — see `test_report_quality_lints.py`.
6b. **Archive-link lint (FIRST-CLASS DRIFT driver)** — run `python3 src/scripts/report_archive_link_lint.py output/<project>/docs/REPORT.md`. Its `report_archive_link_violations=N` flags any front core-results table NOT followed by a `归档:` markdown link to its kernel dir / verification.json (owner: "每个表格到 archive 的文件要有链接，早期报告有、我最近的漏了"). **N>0 → DRIFT.** Conservative: only checks core-results tables (header + separator + ≥2 data rows; tiny key=value tables skipped); a link anywhere in the contiguous post-table block satisfies it. Dual-fixture-tested — see `test_report_quality_lints.py`.
6c. **Concision advisory (ADVISORY only — NOT a DRIFT driver)** — run `python3 src/scripts/report_concision_advisory.py output/<project>/docs/REPORT.md`. Its `report_concision_advisories=N` nudges over-long front prose/blockquote blocks toward "data→table, prose→short 关键读法" (owner: "正式报告行文但不会太啰嗦"). Always exits 0 — surface as a non-blocking note, NEVER count toward DRIFT.
7. **0 `<!-- BEGIN-GEN:* -->` markers on a marker-style project → HARD WARNING** — a future `--refresh` would be a silent no-op (the script injects nothing). (Hand-authored single-project reports legitimately have no markers; flag only when project_class implies marker-based refresh.)
8. Print audit report. **DRIFT (exit 2) if ANY of: row mismatch / missing required section / `report_not_log_violations>0` / `report_jargon_violations>0` / `report_archive_link_violations>0` / silent-no-op markers.** (Concision advisories do NOT contribute to DRIFT.) Exit 0 only if all green.

