#!/usr/bin/env python3
"""Monthly skill-health cadence — SKILLSBENCH_PLAN.md Phase 5.

One command for the ~1 h/month loop:

  1. regenerate the style-contract scoreboard (docs/SKILL_HEALTH.md),
  2. diff it against the last cadence snapshot (.cache/cadence_last.json),
  3. turn raw telemetry into an actionable triage list
     (0-hit searches → description fixes · wrong-skill interventions →
     boundary fixes · FAIL joins → content fixes),
  4. check paired-eval coverage for the top-loaded skills (drift check),
  5. optionally run the paired re-evaluation (--eval).

Usage:
  python3 -m skill_foundry.workflow.cadence            # report (regenerates SKILL_HEALTH)
  python3 -m skill_foundry.workflow.cadence --no-write  # report only, no regeneration
  python3 -m skill_foundry.workflow.cadence --eval     # + paired re-run (eval-paired --run)
"""

from __future__ import annotations

import argparse
import io
import json
import time
from contextlib import redirect_stdout

from skill_foundry.paths import ROOT, SKILLS  # noqa: E402
from skill_foundry.lib import audit, metrics  # noqa: E402
from skill_foundry.workflow import coverage, eval_paired  # noqa: E402

SNAPSHOT = ROOT / ".cache" / "cadence_last.json"
TOP_N = 5


# ── triage ──


def triage(health: dict, outcomes: dict | None = None) -> list[dict]:
    """Telemetry → actionable items, each {kind, target, evidence, action}."""
    items: list[dict] = []

    for query in health.get("missing_skill_queries") or []:
        items.append(
            {
                "kind": "description",
                "target": "(search)",
                "evidence": f'zero-hit search: "{query[:60]}"',
                "action": (
                    "no skill matched — extend an existing description with these "
                    "keywords, or capture the missing skill "
                    "(./harness skills --search <topic> first)"
                ),
            }
        )

    by_skill = (health.get("interventions") or {}).get("by_skill") or {}
    for skill, n in sorted(by_skill.items(), key=lambda kv: -kv[1]):
        items.append(
            {
                "kind": "boundary",
                "target": skill,
                "evidence": f"{n} human intervention(s) (wrong-skill routing)",
                "action": (
                    "narrow the description / add a 'When NOT to use' line so the "
                    "router stops selecting it for this intent"
                ),
            }
        )

    rows = (outcomes or {}).get("rows") or []
    for r in rows:
        oc = r.get("outcome") or {}
        if (oc.get("status") or "").upper().startswith("FAIL"):
            items.append(
                {
                    "kind": "content",
                    "target": ", ".join(r.get("loaded") or []) or "(unknown)",
                    "evidence": f"FAIL join in {r.get('cwd')}",
                    "action": "task failed with these skills routed — fix content or re-route",
                }
            )

    return items


# ── top-loaded × eval coverage ──


def top_loaded(health: dict, n: int = TOP_N) -> list[tuple[str, int]]:
    loads = health.get("skill_loads") or {}
    return sorted(loads.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def eval_coverage(skills: list[str]) -> list[dict]:
    """Per-skill paired-eval status: in task set? decision recorded? corpus skill?"""
    try:
        tasks = eval_paired.load_tasks()
    except SystemExit:
        tasks = []
    task_skills = {t["skill"] for t in tasks}
    decisions = eval_paired.decision_events()
    rows = []
    for skill in skills:
        in_corpus = (SKILLS / skill / "SKILL.md").is_file()
        d = decisions.get(skill)
        if not in_corpus:
            status = "outside the published corpus (hub/external) — no eval task"
        elif skill in task_skills:
            status = (
                f"in eval task set — decision: {d['verdict'] if d else '(none yet)'}"
            )
        else:
            status = "corpus skill without an eval task — author one in config/eval_tasks.json"
        rows.append({"skill": skill, "status": status})
    return rows


# ── scoreboard snapshot diff ──


def _load_snapshot() -> dict | None:
    try:
        return json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _store_snapshot(summary: dict) -> None:
    try:
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(
            json.dumps(
                {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "summary": summary},
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def snapshot_diff(current: dict, previous: dict | None) -> list[str]:
    if not previous:
        return ["(first cadence run — this snapshot becomes the baseline)"]
    lines = []
    for key in sorted(set(current) | set(previous.get("summary", {}))):
        now, was = current.get(key), (previous.get("summary") or {}).get(key)
        if now != was:
            lines.append(f"{key}: {was} → {now}")
    return lines or ["(no change since last cadence)"]


# ── report ──


def render_report(
    summary: dict,
    diff: list[str],
    triage_items: list[dict],
    coverage_rows: list[dict],
    top: list[tuple[str, int]],
    wrote: bool,
) -> str:
    lines = [
        f"# Skill-foundry cadence — {time.strftime('%Y-%m-%d')}",
        "",
        f"1. scoreboard: {'regenerated → docs/SKILL_HEALTH.md' if wrote else 'NOT regenerated (--no-write)'}",
        "",
        "| metric | now |",
        "|---|---|",
    ]
    for key in (
        "live",
        "body_over_soft",
        "body_over_hard",
        "no_boundary",
        "no_fallback",
        "not_proc_first",
        "no_source",
    ):
        if key in summary:
            lines.append(f"| {key} | {summary[key]} |")
    lines += ["", "vs last cadence:", ""]
    lines += [f"  - {d}" for d in diff]

    lines += ["", "2. triage (telemetry → actions)", ""]
    if triage_items:
        for it in triage_items:
            lines.append(
                f"  [{it['kind']:11s}] {it['target']}: {it['evidence']}\n"
                f"               ↳ {it['action']}"
            )
    else:
        lines.append(
            "  (nothing to triage — no zero-hit searches, interventions, or FAIL joins)"
        )

    lines += [
        "",
        f"3. top-{TOP_N} loaded skills × paired-eval coverage",
        "",
    ]
    for skill, n in top:
        row = next((r for r in coverage_rows if r["skill"] == skill), {"status": "?"})
        lines.append(f"  {skill} ({n} loads) — {row['status']}")

    lines += [
        "",
        "4. paired re-evaluation (drift check)",
        "",
        "  run:  ./harness cadence --eval     (same model both arms; compare via",
        "        ./harness eval-paired --report --run-id latest)",
        "",
        "5. self-audit: bash scripts/check.sh (tests · spec · gates · freshness)",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Monthly skill-health cadence (plan Phase 5)."
    )
    ap.add_argument(
        "--no-write", action="store_true", help="Do not regenerate SKILL_HEALTH.md."
    )
    ap.add_argument(
        "--eval", action="store_true", help="Also run the paired re-evaluation."
    )
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = ap.parse_args(argv)

    health = metrics.skill_health()
    outcomes = metrics.skill_outcomes()

    wrote = False
    if not args.no_write:
        # Regenerate SKILL_HEALTH.md — the side effect is the point;
        # coverage's own stdout report would pollute this output (esp. --json).
        with redirect_stdout(io.StringIO()):
            coverage.main(["--write"])
        wrote = True

    summary = audit.summarize(audit.audit_skills())
    previous = _load_snapshot()
    diff = snapshot_diff(summary, previous)
    _store_snapshot(summary)

    items = triage(health, outcomes)
    top = top_loaded(health)
    cov = eval_coverage([s for s, _ in top])

    if args.json:
        print(
            json.dumps(
                {
                    "summary": summary,
                    "diff": diff,
                    "triage": items,
                    "top_loaded": top,
                    "eval_coverage": cov,
                    "skill_health_regenerated": wrote,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(render_report(summary, diff, items, cov, top, wrote))

    if args.eval:
        print("\n== paired re-evaluation ==")
        return eval_paired.main(["--run"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
