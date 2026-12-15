#!/usr/bin/env python3
"""Paired (with/without) skill evaluation — SKILLSBENCH_PLAN.md Phase 4.

Measures whether a skill actually helps instead of assuming it: each task in
config/eval_tasks.json runs twice through the same model in an isolated agent
session — once with the routed SKILL.md embedded in the prompt ('with' arm),
once told the skill exists but is unavailable ('without' arm). A deterministic
verifier grades each arm's report; results land as `skill.eval` events in the
telemetry (.cache/metrics.jsonl) and surface in docs/SKILL_HEALTH.md.

Decision rule (plan Phase 4): keep a skill only if the with-arm wins on quality
(verifier) or ties on quality with clearly less effort. Both arms passing with
no effort gap = the model already covers it (pretraining-triage signal: the
skill is a candidate for fix-boundary or retire). With-arm failing where the
without-arm passes = the skill actively hurt.

Usage:
  python3 -m skill_foundry.workflow.eval_paired --plan            # tasks × arms
  python3 -m skill_foundry.workflow.eval_paired --run [id ...]    # execute arms
  python3 -m skill_foundry.workflow.eval_paired --report          # win/loss + advice
  python3 -m skill_foundry.workflow.eval_paired --decide <skill>=keep|fix|retire --reason "…"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from skill_foundry.paths import ROOT, SKILLS, CONFIG  # noqa: E402
from skill_foundry.lib import metrics  # noqa: E402

TASKS_FILE = CONFIG / "eval_tasks.json"
EVAL_AGENT = ROOT / "scripts" / "eval-agent.py"

WITHOUT_NOTE = (
    "NOTE: a skill named '{name}' exists for this task but is unavailable in "
    "this session — do not attempt to read it; proceed without it."
)
WITH_HEADER = "--- ROUTED SKILL (loaded for this task) ---"
WORKERS = 3

# 'clearly less effort' threshold for tie-breaking on wall-clock (seconds).
EFFORT_DELTA_S = 15.0


# ── task set ──


def load_tasks() -> list[dict]:
    data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    tasks = data.get("tasks") or []
    seen: set[str] = set()
    for t in tasks:
        if not all(t.get(k) for k in ("id", "skill", "prompt")):
            raise SystemExit(f"eval task missing id/skill/prompt: {t!r}")
        if t["id"] in seen:
            raise SystemExit(f"duplicate eval task id: {t['id']}")
        seen.add(t["id"])
    return tasks


def skill_body(name: str) -> str:
    sm = SKILLS / name / "SKILL.md"
    if not sm.is_file():
        raise SystemExit(f"eval task targets unknown skill: {name}")
    return sm.read_text(encoding="utf-8", errors="replace")


def arm_prompt(task: dict, arm: str) -> str:
    if arm == "with":
        return f"{task['prompt']}\n\n{WITH_HEADER}\n\n{skill_body(task['skill'])}"
    return f"{task['prompt']}\n\n{WITHOUT_NOTE.format(name=task['skill'])}"


# ── verifier ──


def verify(verifier: dict, output: str) -> bool:
    """Deterministic grading: every `must` regex + k-of-n `any_of` patterns."""
    for pattern in verifier.get("must") or []:
        if not re.search(pattern, output, re.IGNORECASE | re.DOTALL):
            return False
    any_of = verifier.get("any_of")
    if any_of:
        patterns = any_of.get("patterns") or []
        k = int(any_of.get("k", len(patterns)))
        hits = sum(
            1 for p in patterns if re.search(p, output, re.IGNORECASE | re.DOTALL)
        )
        if hits < k:
            return False
    return True


# ── arm execution ──


def _execute_payload(payload: str) -> dict:
    """Run scripts/eval-agent.py with the JSON payload; {} on failure.

    The outer timeout must cover the agent's own retry budget
    (EVAL_AGENT_ATTEMPTS x EVAL_AGENT_TIMEOUT) plus slack — killing it early
    records executor failures the agent would have survived.
    """
    per_attempt = int(os.environ.get("EVAL_AGENT_TIMEOUT", "240"))
    attempts = int(os.environ.get("EVAL_AGENT_ATTEMPTS", "2"))
    try:
        r = subprocess.run(
            [sys.executable, str(EVAL_AGENT)],
            input=payload,
            capture_output=True,
            text=True,
            timeout=per_attempt * attempts + 60,
        )
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    except (
        subprocess.TimeoutExpired,
        json.JSONDecodeError,
        IndexError,
        OSError,
    ) as exc:
        return {"ok": False, "error": f"executor: {exc}"}


def run_arm(task: dict, arm: str, run_id: str) -> dict:
    prompt = arm_prompt(task, arm)
    payload = json.dumps({"prompt": prompt}, ensure_ascii=False)
    result = _execute_payload(payload)
    success = bool(result.get("ok")) and verify(
        task.get("verifier") or {}, result.get("output") or ""
    )
    event_id = metrics.record(
        "skill.eval",
        skill=task["skill"],
        task=task["id"],
        arm=arm,
        success=success,
        executed=bool(result.get("ok")),
        wall_s=result.get("wall_s"),
        tool_calls=result.get("tool_calls"),
        tokens=result.get("tokens"),
        model=result.get("model") or "",
        run_id=run_id,
        output_head=(result.get("output") or result.get("error") or "")[:300],
    )
    return {
        "task": task["id"],
        "skill": task["skill"],
        "arm": arm,
        "executed": bool(result.get("ok")),
        "verified": success,
        "wall_s": result.get("wall_s"),
        "error": result.get("error"),
        "event_id": event_id,
        "output_head": (result.get("output") or result.get("error") or "")[:400],
    }


# ── aggregation ──


def eval_events(run_id: str | None = None) -> list[dict]:
    """All skill.eval events, optionally scoped to one run ('latest' supported)."""
    evs = [e for e in metrics.events() if e.get("event") == "skill.eval"]
    if run_id == "latest":
        seen = [e.get("run_id") for e in evs]
        if not seen:
            return []
        run_id = seen[-1]
    if run_id:
        evs = [e for e in evs if e.get("run_id") == run_id]
    return evs


def decision_events() -> dict[str, dict]:
    """Latest recorded decision per skill."""
    out: dict[str, dict] = {}
    for e in metrics.events():
        if e.get("event") == "skill.eval.decision":
            out[e["skill"]] = e
    return out


def summarize(tasks: list[dict], events: list[dict]) -> list[dict]:
    """Per-skill paired outcome across every recorded run."""
    by_task_arm: dict[tuple[str, str], list[dict]] = {}
    for e in events:
        by_task_arm.setdefault((str(e.get("task")), str(e.get("arm"))), []).append(e)
    rows = []
    for t in tasks:
        withs = by_task_arm.get((t["id"], "with")) or []
        withouts = by_task_arm.get((t["id"], "without")) or []
        w_pass = any(e.get("success") for e in withs)
        o_pass = any(e.get("success") for e in withouts)
        w_wall = [
            e["wall_s"] for e in withs if isinstance(e.get("wall_s"), (int, float))
        ]
        o_wall = [
            e["wall_s"] for e in withouts if isinstance(e.get("wall_s"), (int, float))
        ]
        w_eff = sum(w_wall) / len(w_wall) if w_wall else None
        o_eff = sum(o_wall) / len(o_wall) if o_wall else None
        if not withs or not withouts:
            outcome = "incomplete"
        elif w_pass and not o_pass:
            outcome = "with-wins"
        elif o_pass and not w_pass:
            outcome = "without-wins"
        elif w_pass and o_pass:
            if (
                w_eff is not None
                and o_eff is not None
                and (o_eff - w_eff) >= EFFORT_DELTA_S
            ):
                outcome = "with-wins (effort)"
            else:
                outcome = "tie"
        else:
            outcome = "both-fail"
        rows.append(
            {
                "skill": t["skill"],
                "task": t["id"],
                "with_pass": w_pass,
                "without_pass": o_pass,
                "with_wall": w_eff,
                "without_wall": o_eff,
                "with_runs": len(withs),
                "without_runs": len(withouts),
                "outcome": outcome,
            }
        )
    return rows


def recommend(rows: list[dict]) -> dict[str, str]:
    """Decision rule per skill over its task rows (weakest result rules)."""
    advice: dict[str, str] = {}
    by_skill: dict[str, list[dict]] = {}
    for r in rows:
        by_skill.setdefault(r["skill"], []).append(r)
    for skill, rs in by_skill.items():
        outcomes = {r["outcome"] for r in rs}
        if "without-wins" in outcomes:
            advice[skill] = "retire candidate — with-arm lost to the bare model"
        elif "with-wins" in outcomes or "with-wins (effort)" in outcomes:
            if "tie" in outcomes or "both-fail" in outcomes:
                advice[skill] = (
                    "keep — wins at least one task; tighten the boundary for the "
                    "tied/failed tasks"
                )
            else:
                advice[skill] = "keep — skill wins on quality or effort"
        elif "tie" in outcomes:
            advice[skill] = (
                "fix boundary — model already covers it; narrow the description "
                "to the cases only the skill adds"
            )
        elif "both-fail" in outcomes:
            advice[skill] = (
                "inconclusive — task too hard or verifier too strict; retry with a better task"
            )
        elif "incomplete" in outcomes:
            advice[skill] = "incomplete — run both arms"
        else:
            advice[skill] = "mixed — accumulate more runs before deciding"
    return advice


# ── CLI ──


def _print_row(r: dict) -> None:
    wall = (
        f"{r['with_wall']:.0f}s vs {r['without_wall']:.0f}s"
        if r["with_wall"] is not None and r["without_wall"] is not None
        else "—"
    )
    print(
        f"  {r['task']:30s} with={'✓' if r['with_pass'] else '✗'} "
        f"without={'✓' if r['without_pass'] else '✗'}  {r['outcome']:18s} [{wall}]"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Paired (with/without) skill evaluation.")
    ap.add_argument(
        "--plan", action="store_true", help="List tasks × arms (no execution)."
    )
    ap.add_argument(
        "--run",
        nargs="*",
        metavar="ID",
        help="Execute both arms (optionally only the named task ids).",
    )
    ap.add_argument(
        "--report",
        action="store_true",
        help="Aggregate recorded skill.eval events + advice.",
    )
    ap.add_argument(
        "--run-id",
        default=None,
        metavar="ID|latest",
        help="Scope --report to one run (default: all recorded events).",
    )
    ap.add_argument(
        "--decide", metavar="SKILL=keep|fix|retire", help="Record a decision."
    )
    ap.add_argument(
        "--reason", default="", help="Reason for --decide (required with it)."
    )
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = ap.parse_args(argv)

    tasks = load_tasks()

    if args.decide:
        try:
            skill, verdict = args.decide.split("=", 1)
        except ValueError:
            print("--decide expects SKILL=keep|fix|retire", file=sys.stderr)
            return 2
        if verdict not in ("keep", "fix", "retire"):
            print(f"invalid verdict '{verdict}' — keep|fix|retire", file=sys.stderr)
            return 2
        if not args.reason.strip():
            print("--reason is required with --decide", file=sys.stderr)
            return 2
        metrics.record(
            "skill.eval.decision",
            skill=skill,
            verdict=verdict,
            reason=args.reason.strip(),
        )
        print(f"✓ recorded decision: {skill} → {verdict}")
        return 0

    if args.plan:
        for t in tasks:
            print(f"{t['id']}  [{t['skill']}]  arms: with+without")
        print(f"{len(tasks)} tasks → {2 * len(tasks)} arms")
        return 0

    if args.run is not None:
        selected = [t for t in tasks if not args.run or t["id"] in args.run]
        run_id = time.strftime("%Y%m%d-%H%M%S")
        jobs = [(t, arm) for t in selected for arm in ("with", "without")]
        results: list[dict] = []
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = {
                pool.submit(run_arm, t, arm, run_id): (t["id"], arm) for t, arm in jobs
            }
            for fut in as_completed(futures):
                results.append(fut.result())
                r = fut.result()
                mark = "✓" if r["verified"] else ("·" if r["executed"] else "✗")
                print(
                    f"  {mark} [{r['arm']:7s}] {r['task']} ({r['wall_s'] or '?'}s)",
                    flush=True,
                )
        ok = sum(1 for r in results if r["executed"])
        print(
            f"run {run_id}: {ok}/{len(results)} arms executed; {len(results)} skill.eval events recorded"
        )
        return 0 if ok == len(results) else 1

    if args.report:
        events = eval_events(args.run_id)
        rows = summarize(tasks, events)
        advice = recommend(rows)
        decisions = decision_events()
        if args.json:
            print(
                json.dumps(
                    {"rows": rows, "advice": advice, "decisions": decisions},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if not rows:
            print(
                "no skill.eval events recorded yet — run: ./harness eval-paired --run"
            )
            return 0
        by_skill: dict[str, list[dict]] = {}
        for r in rows:
            by_skill.setdefault(r["skill"], []).append(r)
        for skill in sorted(by_skill):
            print(f"\n{skill}")
            for r in by_skill[skill]:
                _print_row(r)
            print(f"  → {advice.get(skill, '?')}")
            d = decisions.get(skill)
            if d:
                print(f"  decision: {d['verdict']} — {d['reason']}")
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
