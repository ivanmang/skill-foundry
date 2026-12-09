#!/usr/bin/env python3
"""Auto-generate a skill-routing report for one task (any task, any repo).

Joins three sources, then renders `docs/skill-routing-<label>.md`:

  1. `.cache/metrics.jsonl`  → which skills were loaded / searched / missed,
                               with `trigger` + `reason` (why they were chosen);
  2. the task outcome       → a tilelangGym bench spine (`--st <id>`), or any
                               result file discovered under `--cwd`;
  3. the outcome join        → FAIL → missing/wrong-skill signal.

Usage:
  ./harness routing-report --st sv8                       # tilelangGym bench
  ./harness routing-report --cwd ~/pto-isa --session <id> # generic task
  ./harness routing-report --session <id>                 # skills-only (no outcome)
  ./harness routing-report --st sv8 --stdout              # print, no write
  ./harness routing-report --st sv8 --notes notes/sv8.md  # override the notes file
  ./harness routing-report --st sv8 --json                # machine-readable

`--notes` defaults to `docs/skill-routing-<label>.notes.md` when it exists; the
maintained section is appended verbatim and survives regeneration.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path

from skill_foundry.paths import ROOT  # noqa: E402
from skill_foundry.lib import loader, metrics, outcomes  # noqa: E402


def _session_filter(args_session: str | None) -> str | None:
    if args_session:
        return args_session
    sid = os.environ.get("PI_SESSION_ID") or ""
    if sid:
        return sid
    sf = os.environ.get("PI_SESSION_FILE") or ""
    if sf:
        return Path(sf).stem
    return None


def _resolve_repo(repo: str | None) -> Path:
    if repo:
        return Path(repo).expanduser().resolve()
    env = os.environ.get("TILELANGGYM_REPO") or ""
    if env:
        return Path(env).expanduser().resolve()
    for cand in (ROOT.parent / "tilelangGym", Path.home() / "tilelangGym"):
        if (cand / "benches").is_dir():
            return cand.resolve()
    return (ROOT.parent / "tilelangGym").resolve()


def _scope_events(session: str | None) -> list[dict]:
    out: list[dict] = []
    for e in metrics.events():
        if e.get("event") not in ("skill.load", "skill.search"):
            continue
        if session and e.get("session") != session:
            continue
        out.append(e)
    return out


def _task_matches(task_val: object, st: str | None) -> bool:
    """True if a recorded `task` tag matches a bench id (`sv8`, `tilelangGym/sv8`,…)."""
    if not task_val or not st:
        return False
    t = str(task_val).strip()
    return t == st or t.endswith("/" + st)


def _select_events(
    session: str | None, st: str | None, cwd: str | None, task: str | None
) -> list[dict]:
    """Resolve the skill-event scope: --task → --st tag → session (default).

    When `--st` has no task-tagged events (legacy telemetry), it falls back to
    the session scope so a bench report never silently goes empty.
    """
    skill_events = ("skill.load", "skill.search")
    if task:
        base = [
            e
            for e in metrics.events()
            if e.get("event") in skill_events
            and str(e.get("task") or "").strip() == task
        ]
    elif st:
        base = [
            e
            for e in metrics.events()
            if e.get("event") in skill_events and _task_matches(e.get("task"), st)
        ]
        if not base:
            base = _scope_events(session)
    else:
        base = _scope_events(session)
    if cwd:
        base = [e for e in base if str(e.get("cwd") or "") == cwd]
    return base


def _used(events: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for e in events:
        if e.get("event") != "skill.load":
            continue
        sk = str(e.get("skill") or "").strip()
        if not sk:
            continue
        if sk not in seen:
            seen[sk] = {
                "skill": sk,
                "found": e.get("found") is not False,
                "trigger": str(e.get("trigger") or "").strip(),
                "reason": str(e.get("reason") or "").strip(),
            }
    return [v for v in seen.values() if v["found"]]


def _searched(events: list[dict]) -> list[dict]:
    out: list[dict] = []
    for e in events:
        if e.get("event") != "skill.search":
            continue
        q = str(e.get("query") or "").strip()
        if not q:
            continue
        out.append(
            {
                "query": q,
                "hits": e.get("hits"),
                "reason": str(e.get("reason") or "").strip(),
            }
        )
    return out


def _missed(events: list[dict]) -> list[dict]:
    out: list[dict] = []
    for e in events:
        if e.get("event") == "skill.load" and e.get("found") is False:
            out.append({"kind": "load", "name": str(e.get("skill") or "").strip()})
        elif e.get("event") == "skill.search" and e.get("hits") == 0:
            out.append({"kind": "search", "name": str(e.get("query") or "").strip()})
    return [m for m in out if m["name"]]


def _composed(loaded: list[dict]) -> list[str]:
    """Extract `Composes:` names from the loaded skills' SKILL.md bodies."""
    names: list[str] = []
    for u in loaded:
        found = loader.skill_body(u["skill"])
        if not found:
            continue
        body, _refs = found
        # capture the whole Composes paragraph (continuation lines included)
        m = re.search(r"\bComposes?[:*]\s*(.*?)(?=\n\s*\n|\Z)", body, re.S)
        if not m:
            continue
        for tok in re.findall(r"[\w][\w-]*", m.group(1)):
            tok = tok.strip()
            if tok and ("-" in tok or "_" in tok):
                names.append(tok)
    return sorted(set(names))


def _read_summary(repo: Path, st: str) -> list[dict]:
    p = repo / "benches" / st / "report" / "SUMMARY.tsv"
    if not p.is_file():
        return []
    rows: list[dict] = []
    with p.open("r", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if r:
                rows.append(r)
    return rows


def _read_trail(repo: Path, st: str) -> list[str]:
    p = repo / "benches" / st / "report" / "arms.yaml"
    if not p.is_file():
        return []
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(p.read_text(encoding="utf-8", errors="replace"))
        trail = data.get("trail") if isinstance(data, dict) else []
        if not isinstance(trail, list):
            return []
        return [
            str(t.get("id", "")) for t in trail if isinstance(t, dict) and t.get("id")
        ]
    except Exception:
        return []


def _read_gap_count(repo: Path, st: str) -> int:
    p = repo / "benches" / st / "report" / "gaps.md"
    if not p.is_file():
        return 0
    text = p.read_text(encoding="utf-8", errors="replace")
    return sum(1 for line in text.splitlines() if re.match(r"^\s*-\s+\*\*", line))


def _arms_table(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    for r in rows:
        out.append(
            {
                "arm": r.get("arm") or "",
                "el_cyc": (r.get("el_cyc") or "").strip(),
                "VF": (r.get("VF") or "").strip(),
                "status": (r.get("status") or "").strip().upper(),
            }
        )
    return out


def _status(rows: list[dict]) -> str:
    st = [(r.get("status") or "").strip().upper() for r in rows]
    st = [s for s in st if s]
    if not st:
        return "UNKNOWN"
    if all(s == "PASS" for s in st):
        return "PASS"
    if any(s == "PASS" for s in st):
        return "PARTIAL"
    return "FAIL"


def _signal(status: str, loaded: list[dict], missed: list[dict]) -> str:
    if status == "FAIL":
        if loaded:
            return "wrong_skill / not_followed"
        return "missing_skill"
    if status == "PARTIAL":
        return "partial — review"
    return ""


def _spine_outcome(repo: Path, st: str) -> dict:
    """tilelangGym bench outcome (rich per-arm view)."""
    summary = _read_summary(repo, st)
    if not summary:
        return {
            "kind": "none",
            "status": "unknown",
            "note": f"no `report/SUMMARY.tsv` for `benches/{st}` — run the st_report harness first",
        }
    arms = _arms_table(summary)
    status = _status(summary)
    return {
        "kind": "spine",
        "status": status,
        "arms": arms,
        "trail": _read_trail(repo, st),
        "open_gaps": _read_gap_count(repo, st),
        "summary_path": str(repo / "benches" / st / "report" / "SUMMARY.tsv"),
    }


def _simple_outcome(oc: dict | None) -> dict:
    """Generic outcome from a result file (single task/status/kpi view)."""
    if not oc:
        return {
            "kind": "none",
            "status": "unknown",
            "arms": [],
            "trail": [],
            "open_gaps": 0,
        }
    return {
        "kind": "simple",
        "status": (oc.get("status") or "UNKNOWN").upper(),
        "task": oc.get("task") or "",
        "kpi": oc.get("kpi"),
        "arms": [],
        "trail": [],
        "open_gaps": 0,
    }


def build(
    session: str | None,
    st: str | None = None,
    cwd: str | None = None,
    repo: Path | None = None,
    task: str | None = None,
) -> dict:
    """Build the routing report for one task (generic; ST spine is one outcome kind)."""
    if cwd:
        cwd = str(Path(cwd).expanduser().resolve())
    events = _select_events(session, st, cwd, task)
    all_events = metrics.events()
    loaded = _used(events)
    searched = _searched(events)
    missed = _missed(events)

    # global (all-session) gap candidates
    global_gaps: list[str] = []
    seen_gap: set[str] = set()
    for e in all_events:
        if e.get("event") == "skill.search" and e.get("hits") == 0:
            q = str(e.get("query") or "").strip()
            if q and q not in seen_gap:
                global_gaps.append(q)
                seen_gap.add(q)
        elif e.get("event") == "skill.load" and e.get("found") is False:
            sk = str(e.get("skill") or "").strip()
            if sk and sk not in seen_gap:
                global_gaps.append(sk)
                seen_gap.add(sk)

    # Task outcome: tilelangGym spine (--st) → generic result discovery (--cwd)
    # → no outcome.
    if st:
        r = repo or _resolve_repo(None)
        outcome = _spine_outcome(r, st)
        task_label = f"tilelangGym/benches/{st}"
    elif cwd:
        outcome = _simple_outcome(outcomes.find_outcome(cwd))
        task_label = cwd
    else:
        outcome = _simple_outcome(None)
        task_label = f"session {session}" if session else "task"

    status = outcome["status"]
    composed = _composed(loaded)
    composed = [c for c in composed if c not in {u["skill"] for u in loaded}]

    return {
        "task": task_label,
        "st": st,
        "task_tag": task,
        "session": session,
        "cwd": cwd,
        "at_a_glance": {
            "loaded": len(loaded),
            "searched": len(searched),
            "missed": len(missed),
            "composed": len(composed),
            "status": status,
            "signal": _signal(status, loaded, missed),
        },
        "skills_used": loaded,
        "composed": composed,
        "skills_searched": searched,
        "missed": missed,
        "global_gaps": global_gaps,
        "st_outcome": outcome,
        "trace": [e for e in events],
    }


def _md(s: str) -> str:
    return s.replace("|", "\\|")


def _mm(s: str) -> str:
    """Sanitize a string for a mermaid node/edge label."""
    return (
        s.replace('"', "'")
        .replace("|", "/")
        .replace("{", "(")
        .replace("}", ")")
        .replace("[", "(")
        .replace("]", ")")
        .replace("\n", " ")
    )


def _node_id(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", s) or "N"


def _mermaid(d: dict) -> str:
    """Auto-generate a routing flowchart from the telemetry (no hand-editing)."""
    g = d["at_a_glance"]
    used = d["skills_used"]
    lines = [
        "flowchart TD",
        f'    TASK["Task: {_mm(d.get("task") or d.get("st") or "task")}"] --> ROUTE{{"route by intent"}}',
    ]
    for u in used:
        nid = _node_id(u["skill"])
        trig = u["trigger"] or "loaded"
        lines.append(f'    ROUTE -->|"{_mm(trig)}"| {nid}["LOAD {_mm(u["skill"])}"]')
    if d["composed"]:
        comp = _mm(", ".join(d["composed"]))
        lines.append(f'    COMP["composed: {comp}"]')
        for u in used:
            lines.append(f"    {_node_id(u['skill'])} --> COMP")
    if d["missed"]:
        miss = _mm(", ".join(m["name"] for m in d["missed"]))
        lines.append(f'    MISS["missed / gap: {miss}"]')
        lines.append("    ROUTE -.->|0 hits / not found| MISS")

    status = g["status"]
    tail = (" — " + g["signal"]) if g["signal"] else ""
    if used:
        sink = _node_id(used[0]["skill"])
    else:
        sink = "ROUTE"
    lines.append(f'    {sink} --> OUT{{"{_mm(status)}"}}')
    lines.append(f'    OUT -->|{_mm(status)}| RES["{_mm(status + tail)}"]')
    return "\n".join(lines)


def _catalog_published() -> dict[str, dict[str, str]]:
    """Return {name: {description, category}} for published skills (for the diff)."""
    from skill_foundry.cli import skills as skills_cli

    out: dict[str, dict[str, str]] = {}
    for s in skills_cli.collect():
        if s.get("status") == "published":
            out[str(s["name"])] = {
                "description": (s.get("description") or "").strip(),
                "category": (s.get("category") or "").strip(),
            }
    return out


def _available_not_loaded(
    loaded: list[dict], composed: list[str]
) -> list[tuple[str, str]]:
    """Relevant same-family alternatives the agent did not load (no invented 'why').

    Scope to the loaded skills' family prefix (e.g. `tilelanggym-*`) so the table
    shows the *nearby* routing choices, not the whole 130-skill catalog.
    """
    used = {u["skill"] for u in loaded} | set(composed)
    catalog = _catalog_published()
    prefixes = {u["skill"].split("-")[0] for u in loaded if "-" in u["skill"]}
    cats = {catalog.get(u["skill"], {}).get("category") for u in loaded}
    out: list[tuple[str, str]] = []
    for name in sorted(catalog):
        if name in used:
            continue
        info = catalog[name]
        if prefixes and name.split("-")[0] in prefixes:
            out.append((name, info["description"]))
        elif not prefixes and info.get("category") in cats:
            out.append((name, info["description"]))
    return out


def _headline(arms: list[dict]) -> str:
    """Compute a factual headline from the arms table (best arm + SoftLib/SIMD ratio)."""
    by_name = {}
    best = None
    for a in arms:
        if not a.get("arm"):
            continue
        by_name[a["arm"]] = a
        try:
            v = float(a["el_cyc"]) if a.get("el_cyc") else None
        except ValueError:
            v = None
        if v is not None and (best is None or v > best[0]):
            best = (v, a)

    def pick(sub: str) -> dict | None:
        for name, a in by_name.items():
            if sub in name:
                return a
        return None

    soft = pick("softlib") or pick("simt_hand")
    simd = pick("simd") or pick("dsl")
    parts: list[str] = []
    if best:
        parts.append(f"best = `{best[1]['arm']}` **{best[1]['el_cyc']}** el/cyc")
    if soft and simd:
        try:
            soft_el, simd_el = float(soft["el_cyc"]), float(simd["el_cyc"])
            if simd_el:
                parts.append(f"SoftLib ÷ SIMD ≈ **{soft_el / simd_el:.2f}×**")
        except (ValueError, TypeError):
            pass
    return " · ".join(parts)


def render_markdown(d: dict, notes: str | None = None) -> str:
    task = d["task"]
    g = d["at_a_glance"]
    lines = [
        f"# Skill routing — `{task}`",
        "",
        f"> **TL;DR** — {g['loaded']} skill(s) loaded, {g['searched']} search(es), "
        f"{g['missed']} miss(es). Outcome **{g['status']}**"
        + (f" · signal **{g['signal']}**" if g["signal"] else " · no signal"),
        "",
        "---",
        "",
        "## How to read",
        "",
        "| Term | Meaning |",
        "|---|---|",
        "| **loaded** | the agent read the skill's `SKILL.md` and acted on it |",
        '| **composed** | named by another skill\'s "Composes" list, but not loaded directly |',
        "| **trigger** | how a skill was chosen: `user-typed` · `agent-proactive` · `searched-then-loaded` · `composed-by-skill` |",
        "| **reason** | the `--why` routing line recorded with each load |",
        "| **miss / gap** | a search with 0 hits, or a load with `found:false` |",
        "| **outcome** | task PASS/FAIL joined to the skills used (FAIL → wrong/missing-skill signal) |",
        "",
        "## At a glance",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Task | `{_md(task)}` |",
        f"| Session | `{d['session'] or '—'}` |",
        f"| Skills loaded | {g['loaded']} |",
        f"| Skills composed (not loaded) | {g['composed']} |",
        f"| Searches | {g['searched']} |",
        f"| Misses | {g['missed']} |",
        f"| Outcome | {g['status']} |",
        f"| Signal | {g['signal'] or '—'} |",
        "",
    ]

    lines += [
        "## Routing flowchart",
        "",
        "```mermaid",
        _mermaid(d),
        "```",
        "",
        "## Skills used",
        "",
    ]
    if d["skills_used"]:
        lines += ["| skill | trigger | reason |", "|---|---|---|"]
        for u in d["skills_used"]:
            lines.append(
                f"| `{_md(u['skill'])}` | {u['trigger'] or '—'} | {_md(u['reason']) or '—'} |"
            )
    else:
        lines += ["_(no loaded skills recorded for this session)_"]
    lines.append("")

    if d["composed"]:
        lines += ["### Composed (not loaded)", ""]
        lines.append("`" + "` · `".join(d["composed"]) + "`")
        lines.append("")

    available = _available_not_loaded(d["skills_used"], d["composed"])
    if available:
        lines += ["### Available but not loaded", ""]
        lines.append(
            "_Every other published skill, with its description — the routing table "
            "the agent could have picked from. Why one was rejected is agent "
            "judgment; add it to the `--notes` file._"
        )
        lines.append("")
        lines += ["| skill | description |", "|---|---|"]
        for name, desc in available:
            first = desc.split(". ")[0][:110]
            lines.append(f"| `{_md(name)}` | {_md(first)} |")
        lines.append("")

    lines += ["## Skills searched", ""]
    if d["skills_searched"]:
        lines += ["| query | hits | reason |", "|---|---|---|"]
        for s in d["skills_searched"]:
            lines.append(
                f"| `{_md(s['query'])}` | {s['hits'] if s['hits'] is not None else '—'} | {_md(s['reason']) or '—'} |"
            )
    else:
        lines += ["_(no searches recorded — skills were matched directly)_"]
    lines.append("")

    lines += ["## Skills missed", ""]
    if d["missed"]:
        for m in d["missed"]:
            kind = "load miss" if m["kind"] == "load" else "0-hit search"
            lines.append(f"- `{_md(m['name'])}` — {kind}")
    else:
        lines += ["_(none — nothing asked for but not found)_"]
    lines.append("")

    if d["global_gaps"]:
        lines += ["### Global gap candidates (all sessions)", ""]
        for q in d["global_gaps"]:
            lines.append(f"- `{_md(q)}`")
        lines.append("")

    lines += ["## Outcome", ""]
    occ = d["st_outcome"]
    if occ.get("kind") == "spine":
        lines += ["| arm | el/cyc | VF | status |", "|---|---:|---:|---|"]
        for a in occ["arms"]:
            lines.append(
                f"| `{_md(a['arm'])}` | {a['el_cyc'] or '—'} | {a['VF'] or '—'} | {a['status'] or '—'} |"
            )
        headline = _headline(occ["arms"])
        if headline:
            lines.append("")
            lines.append(f"**Headline:** {headline}")
        if occ["trail"]:
            lines.append("")
            lines.append(
                "Trail quarantined: " + ", ".join(f"`{_md(t)}`" for t in occ["trail"])
            )
        if occ["open_gaps"]:
            lines.append("")
            lines.append(f"Open gaps: **{occ['open_gaps']}**")
    elif occ.get("kind") == "simple":
        kpi = f" · kpi `{occ['kpi']}`" if occ.get("kpi") else ""
        lines.append(
            f"- **{occ.get('status')}** · task `{occ.get('task') or '—'}`{kpi}"
        )
    else:
        note = occ.get("note") or (
            "no result file found — run from the task cwd, or pass `--cwd` / `--st`"
        )
        lines.append(f"_({note})_")
    lines.append("")

    if g["signal"]:
        lines += ["## Skill ↔ task outcome", ""]
        lines.append(
            f"| outcome | signal |\n|---|---|\n| **{g['status']}** | **{g['signal']}** |"
        )
        lines.append("")

    lines += ["## Raw trace", ""]
    if d["trace"]:
        lines.append("```json")
        for e in d["trace"]:
            lines.append(json.dumps(e, ensure_ascii=False))
        lines.append("```")
    else:
        lines += ["_(no scoped skill events)_"]
    lines.append("")

    # Human-maintained narrative (--notes) is appended before the boilerplate
    # so it survives regeneration and isn't mistaken for an auto-generated fact.
    if notes:
        lines += [
            "## Maintained notes (human-added)",
            "",
            "> _This section is appended verbatim from the `--notes` file. It is the_",
            "> _only part of this report that does **not** regenerate from telemetry —_",
            "> _edit the notes file, not this generated block._",
            "",
            notes.strip(),
            "",
        ]

    regen_cmd = "./harness routing-report"
    if d.get("st"):
        regen_cmd += f" --st {d['st']}"
    if d.get("task_tag"):
        regen_cmd += f" --task {d['task_tag']}"
    if d.get("cwd"):
        regen_cmd += f" --cwd {d['cwd']}"
    elif d.get("session") and not d.get("task_tag"):
        regen_cmd += f" --session {d['session']}"

    lines += [
        "## Regenerate",
        "",
        "```bash",
        regen_cmd,
        "cd <skill-foundry> && python3 -m skill_foundry.workflow.coverage --write",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Auto-generate a skill-routing report for one task "
        "(tilelangGym ST bench, or any cwd with a result file)."
    )
    ap.add_argument(
        "--st",
        default=None,
        help="Optional tilelangGym bench id — attaches the bench spine (arms/el_cyc).",
    )
    ap.add_argument(
        "--cwd",
        default=None,
        help="Generic task directory — scopes skill events and discovers a result file.",
    )
    ap.add_argument(
        "--task",
        default=None,
        help="Scope skill events to a task id tag (e.g. tilelangGym/sv8).",
    )
    ap.add_argument(
        "--repo", default=None, help="tilelangGym repo root (default: auto)."
    )
    ap.add_argument(
        "--session",
        default=None,
        help="Scope to a session id (default: $PI_SESSION_ID).",
    )
    ap.add_argument(
        "--out",
        default=None,
        help="Write markdown to this file (default: docs/skill-routing-<label>.md).",
    )
    ap.add_argument("--stdout", action="store_true", help="Print markdown, no write.")
    ap.add_argument(
        "--notes",
        default=None,
        help="Append a maintained human section from this file "
        "(default: docs/skill-routing-<label>.notes.md if present).",
    )
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = ap.parse_args(argv)

    session = _session_filter(args.session)
    repo = _resolve_repo(args.repo) if args.st else None
    data = build(session, st=args.st, cwd=args.cwd, repo=repo, task=args.task)

    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    slug = (
        args.st
        or args.task
        or (Path(args.cwd).name if args.cwd else (session or "task"))
    )
    slug = re.sub(r"[^A-Za-z0-9_-]", "-", str(slug)).strip("-") or "task"

    notes: str | None = None
    notes_path: Path | None = None
    if args.notes:
        notes_path = Path(args.notes).expanduser()
    else:
        default_notes = ROOT / "docs" / f"skill-routing-{slug}.notes.md"
        if default_notes.is_file():
            notes_path = default_notes
    if notes_path is not None:
        if notes_path.is_file():
            notes = notes_path.read_text(encoding="utf-8", errors="replace").strip()
        elif args.notes:
            print(f"warning: --notes file not found: {notes_path}", file=sys.stderr)

    md = render_markdown(data, notes)
    if args.stdout:
        print(md)
        return 0

    out = (
        Path(args.out).expanduser()
        if args.out
        else (ROOT / "docs" / f"skill-routing-{slug}.md")
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"✓ wrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
