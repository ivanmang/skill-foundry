#!/usr/bin/env python3
"""Render skill-usage health from the agent-agnostic telemetry (.cache/metrics.jsonl).

Answers the improvement question — "which skills did the AI use / search for and
miss, and how often a human had to intervene" — from events recorded at the two
shared boundaries (MCP tools + harness verbs), not from any agent transcript.

Usage:
  python3 -m skill_foundry.workflow.coverage            # markdown to stdout
  python3 -m skill_foundry.workflow.coverage --json     # {"health":…, "outcomes":…, "audit":…}
  python3 -m skill_foundry.workflow.coverage --write    # also write docs/SKILL_HEALTH.md
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from skill_foundry.paths import ROOT as HARNESS  # noqa: E402
from skill_foundry.lib import metrics  # noqa: E402
from skill_foundry.lib import audit  # noqa: E402
from skill_foundry.workflow import eval_paired  # noqa: E402

REPORT = HARNESS / "docs" / "SKILL_HEALTH.md"


def _render_evals(eval_data: dict | None) -> list[str]:
    """Paired (with/without) evaluation results (plan Phase 4)."""
    lines = [
        "## Skill evals (paired with/without)",
        "",
        "_[SKILLSBENCH_PLAN.md](SKILLSBENCH_PLAN.md) Phase 4 — each task runs twice "
        "through the same model (routed SKILL.md vs deny-listed), graded by a "
        "deterministic verifier; `skill.eval` events in the telemetry. Run: "
        "`./harness eval-paired --run` · decide: `./harness eval-paired --decide "
        "<skill>=keep|fix|retire --reason '…'`.**_",
        "",
    ]
    if not eval_data or not eval_data.get("rows"):
        return lines + [
            "_(no paired runs recorded yet — `./harness eval-paired --run`)_",
            "",
        ]

    lines += [
        "| skill | task | with | without | outcome | effort (with vs without) |",
        "|---|---|---|---|---|---|",
    ]
    for r in eval_data["rows"]:
        effort = (
            f"{r['with_wall']:.0f}s vs {r['without_wall']:.0f}s"
            if r["with_wall"] is not None and r["without_wall"] is not None
            else "—"
        )
        lines.append(
            f"| `{r['skill']}` | {r['task']} | {'✓' if r['with_pass'] else '✗'} | "
            f"{'✓' if r['without_pass'] else '✗'} | {r['outcome']} | {effort} |"
        )

    advice = eval_data.get("advice") or {}
    decisions = eval_data.get("decisions") or {}
    by_skill: dict[str, list[dict]] = {}
    for r in eval_data["rows"]:
        by_skill.setdefault(r["skill"], []).append(r)
    lines += [
        "",
        "### Decisions",
        "",
        "| skill | advice | recorded decision |",
        "|---|---|---|",
    ]
    for skill in sorted(by_skill):
        d = decisions.get(skill)
        lines.append(
            f"| `{skill}` | {advice.get(skill, '—')} | "
            f"{d['verdict'] + ' — ' + d['reason'] if d else '(pending)'} |"
        )
    lines.append("")
    return lines


def _render_audit(rows: list[dict]) -> list[str]:
    """SkillsBench style-contract scoreboard (docs/SKILLSBENCH_PLAN.md P0)."""
    s = audit.summarize(rows)
    live = s["live"]
    pct = lambda n: f"{100 * n / live:.0f}%" if live else "—"  # noqa: E731
    lines = [
        "## SkillsBench audit (style-contract scoreboard)",
        "",
        "_[SKILLSBENCH_PLAN.md](SKILLSBENCH_PLAN.md) Phase 0 — measurable targets "
        "for slim/split (Phase 3). Signals, not gates: Phase 1 turns the contract "
        "into promotion-time checks. Deprecated skills stay listed in the table "
        "but are excluded from the counts._",
        "",
        "| metric | live skills | count | share |",
        "|---|---|---|---|",
        f"| body > {audit.BODY_SOFT_LINES} lines (soft cap) | {live} | "
        f"{s['body_over_soft']} | {pct(s['body_over_soft'])} |",
        f"| body > {audit.BODY_HARD_LINES} lines (hard cap) | {live} | "
        f"{s['body_over_hard']} | {pct(s['body_over_hard'])} |",
        f"| no applicability boundary (when NOT to use) | {live} | "
        f"{s['no_boundary']} | {pct(s['no_boundary'])} |",
        f"| no fallback declared | {live} | {s['no_fallback']} | {pct(s['no_fallback'])} |",
        f"| not procedure-first | {live} | {s['not_proc_first']} | "
        f"{pct(s['not_proc_first'])} |",
        f"| no human-source citation (Phase 2) | {live} | {s['no_source']} | "
        f"{pct(s['no_source'])} |",
    ]

    def flag(row: dict, key: str) -> str:
        return "✓" if row[key] else "—"

    def table(sel: list[dict], title: str, key: str) -> None:
        nonlocal lines
        lines.extend(["", f"### {title}", ""])
        if not sel:
            lines.append("_(none)_")
            return
        lines += [
            "| skill | body lines | ref files | ref lines | boundary | fallback | proc-first | source |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in sel:
            lines.append(
                f"| `{r['name']}` | {r['body_lines']} | {r['ref_files']} | "
                f"{r['ref_lines']} | {flag(r, 'boundary')} | {flag(r, 'fallback')} | "
                f"{flag(r, 'proc_first')} | {flag(r, 'source')} |"
            )

    table(
        audit.top_offenders(rows, "body_lines"), "Worst 10 — body lines", "body_lines"
    )
    table(
        audit.top_offenders(rows, "ref_lines"),
        "Worst 10 — reference weight (bundle size)",
        "ref_lines",
    )

    # Full per-skill table — the Phase 3 target list.
    lines.extend(
        [
            "",
            "### Per-skill table",
            "",
            "_Sorted by body lines, descending._",
            "",
            "| skill | body | ref files | ref lines | boundary | fallback | proc-first | source | note |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for r in sorted(rows, key=lambda r: (-r["body_lines"], r["name"])):
        note = (
            "deprecated"
            if r["deprecated"]
            else (
                f"over hard cap ({audit.BODY_HARD_LINES})"
                if r["body_lines"] > audit.BODY_HARD_LINES
                else ""
            )
        )
        lines.append(
            f"| `{r['name']}` | {r['body_lines']} | {r['ref_files']} | {r['ref_lines']} | "
            f"{flag(r, 'boundary')} | {flag(r, 'fallback')} | {flag(r, 'proc_first')} | "
            f"{flag(r, 'source')} | {note} |"
        )
    lines.append("")
    return lines


def render_markdown(
    h: dict,
    outcomes: dict | None = None,
    audit_rows: list[dict] | None = None,
    eval_data: dict | None = None,
) -> str:
    lines = [
        "# Skill Health",
        "",
        "_Auto-generated from `.cache/metrics.jsonl` (operational telemetry — local, "
        "not committed). Regenerate with `python3 -m skill_foundry.workflow.coverage --write`._",
        "",
        "_Routing trace below is the machine-readable source for the skill routing "
        "flowchart. FAIL→missing/wrong-skill join: see "
        "[skill-outcome-join.md](skill-outcome-join.md)._",
        "",
    ]

    # ── skillsbench style-contract audit (corpus-static) ──
    if audit_rows is None:
        audit_rows = audit.audit_skills()
    lines += _render_audit(audit_rows)

    # ── paired (with/without) skill evals (Phase 4) ──
    if eval_data is None:
        eval_data = {}
        try:
            rows = eval_paired.summarize(
                eval_paired.load_tasks(), eval_paired.eval_events()
            )
            eval_data = {
                "rows": rows,
                "advice": eval_paired.recommend(rows),
                "decisions": eval_paired.decision_events(),
            }
        except SystemExit:
            pass  # no/invalid task set — the section renders empty
    lines += _render_evals(eval_data)

    # ── skills loaded (used) ──
    loads = h.get("skill_loads") or {}
    lines.append("## Skills loaded (used)")
    if loads:
        lines += ["", "| skill | loads |", "|---|---|"]
        for sk, n in sorted(loads.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"| `{sk}` | {n} |")
    else:
        lines += ["", "_(no loads recorded yet)_"]
    lines.append("")

    lm = h.get("skill_load_misses") or []
    if lm:
        lines.append("### Load misses (asked for a skill that does not exist)")
        lines.append("")
        for sk, n in Counter(lm).most_common():
            lines.append(f"- `{sk}` ×{n}")
        lines.append("")

    # ── load routing trace (why a skill was chosen) ──
    load_trace = h.get("load_trace") or []
    if load_trace:
        lines.append("### Routing trace (why each skill was loaded)")
        lines.append("")
        lines.append(
            "_`trigger` classifies how the skill was chosen (see `task-observe`); "
            "`reason` is the `--why` routing line. `—` = missing._"
        )
        lines.append("")
        lines += ["| ts | skill | trigger | reasoning | ok |", "|---|---|---|---|---|"]
        for t in load_trace:
            reason = (t.get("reason") or "").replace("|", "\\|")
            ok = "✓" if t.get("found") is not False else "miss"
            lines.append(
                f"| {t.get('ts', '')} | `{t.get('skill', '')}` | "
                f"{t.get('trigger') or '—'} | {reason or '—'} | {ok} |"
            )
        lines.append("")

        trig = h.get("load_triggers") or {}
        if trig:
            lines.append("### Load triggers")
            lines.append("")
            lines += ["| trigger | loads |", "|---|---|"]
            for k, n in sorted(trig.items(), key=lambda kv: -kv[1]):
                lines.append(f"| {k} | {n} |")
            lines.append("")

    # ── searches ──
    searches = h.get("skill_searches") or {}
    lines.append("## Skill searches")
    if searches:
        lines += ["", "| query | searches | zero-hit |", "|---|---|---|"]
        for q, s in sorted(searches.items(), key=lambda kv: -kv[1]["count"]):
            lines.append(f"| {q} | {s['count']} | {s['zero_hit']} |")
    else:
        lines += ["", "_(no searches recorded yet)_"]
    lines.append("")

    missing = h.get("missing_skill_queries") or []
    if missing:
        lines.append("## Missing skills (gap candidates → new skills)")
        lines.append("")
        for q in missing:
            lines.append(
                f'- `{q}` → `./harness capture-skill <name> --description "…"`'
            )
        lines.append("")

    # ── search reasoning (thinking trace) ──
    trace = h.get("search_trace") or []
    if trace:
        lines.append("## Search reasoning (thinking trace)")
        lines.append("")
        lines.append(
            "_Per-search record of the agent's reasoning (`--why` / MCP `why`). "
            "`—` = searched without an attached thought._"
        )
        lines.append("")
        lines += ["| ts | query | reasoning | hits |", "|---|---|---|---|"]
        for t in trace:
            reason = (t.get("reason") or "").replace("|", "\\|")
            hits = t.get("hits")
            hits_s = "—" if hits is None else str(hits)
            lines.append(
                f"| {t.get('ts', '')} | {t.get('query', '')} | {reason or '—'} | {hits_s} |"
            )
        lines.append("")

    # ── interventions ──
    inter = h.get("interventions") or {}
    by_att = inter.get("by_attribution") or {}
    lines.append("## Human interventions")
    lines += ["", f"total: {inter.get('total', 0)}"]
    if by_att:
        lines += ["", "| attribution | count |", "|---|---|"]
        for a, n in sorted(by_att.items(), key=lambda kv: -kv[1]):
            lines.append(f"| {a} | {n} |")
        by_skill = inter.get("by_skill") or {}
        if by_skill:
            lines += ["", "| skill | interventions |", "|---|---|"]
            for sk, n in sorted(by_skill.items(), key=lambda kv: (-kv[1], kv[0])):
                lines.append(f"| `{sk}` | {n} |")
    else:
        lines.append("")
        lines.append(
            "_(none yet — pass `--attribution` to `./harness teach`/`learn` or the MCP `teach` tool)_"
        )
    lines.append("")

    # ── daily trend ──
    by_day = (h.get("trend") or {}).get("by_day") or {}
    if by_day:
        lines.append("## Daily trend")
        lines += [
            "",
            "| day | loads | searches | interventions | captures | noise | promotes |",
            "|---|---|---|---|---|---|---|",
        ]
        for day in sorted(by_day):
            d = by_day[day]
            lines.append(
                f"| {day} | {d.get('loads', 0)} | {d.get('searches', 0)} | "
                f"{d.get('interventions', 0)} | {d.get('captures', 0)} | "
                f"{d.get('captures_noise', 0)} | {d.get('promotes', 0)} |"
            )
        lines.append("")

    # ── skill ↔ task outcome join ──
    if outcomes:
        rows = outcomes.get("rows") or []
        lines.append("## Skill ↔ task outcome")
        lines.append("")
        lines.append(
            "_Join of `skill.load`/`skill.search` (by `cwd`) to the nearest result "
            "file. FAIL → missing/wrong-skill candidate. See "
            "[skill-outcome-join.md](skill-outcome-join.md)._",
        )
        lines.append("")
        if rows:
            lines += [
                "| cwd | skills used | missed | task | outcome | kpi | signal |",
                "|---|---|---|---|---|---|---|",
            ]
            for r in rows:
                oc = r.get("outcome") or {}
                used = ", ".join(f"`{s}`" for s in r.get("loaded") or []) or "—"
                missed = ", ".join(f"`{s}`" for s in r.get("missed") or []) or "—"
                task = oc.get("task") or "—"
                status = oc.get("status") or "no result"
                kpi = oc.get("kpi") or "—"
                signal = r.get("signal") or ""
                lines.append(
                    f"| {r.get('cwd') or '—'} | {used} | {missed} | {task} | {status} | {kpi} | {signal} |"
                )
        else:
            lines += ["_(no outcome joins — record skill events with a cwd)_"]
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Render skill-usage health from agent-agnostic telemetry."
    )
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    ap.add_argument(
        "--write", action="store_true", help="Also write docs/SKILL_HEALTH.md."
    )
    args = ap.parse_args(argv)

    h = metrics.skill_health()
    o = metrics.skill_outcomes()
    rows = audit.audit_skills()
    eval_data = {}
    try:
        erows = eval_paired.summarize(
            eval_paired.load_tasks(), eval_paired.eval_events()
        )
        eval_data = {
            "rows": erows,
            "advice": eval_paired.recommend(erows),
            "decisions": eval_paired.decision_events(),
        }
    except SystemExit:
        pass
    if args.json:
        print(
            json.dumps(
                {
                    "health": h,
                    "outcomes": o,
                    "audit": {"summary": audit.summarize(rows), "skills": rows},
                    "evals": eval_data,
                },
                indent=2,
            )
        )
        return 0

    md = render_markdown(h, o, rows, eval_data)
    print(md)
    if args.write:
        REPORT.write_text(md, encoding="utf-8")
        print(f"✓ wrote {REPORT.relative_to(HARNESS)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
