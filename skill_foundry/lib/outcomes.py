"""Discover + parse task-outcome files for the skill ↔ task outcome join.

The outcome contract is small on purpose so new result readers can be added
without touching the join in `metrics.skill_outcomes`:

    {
        "task": str,                          # task / bench / suite id
        "status": "PASS|FAIL|PARTIAL|UNKNOWN",
        "kpi": str | None,                    # best el_cyc / pass-fraction / None
        "path": str,                          # source file (absolute)
    }

Supported today (see docs/skill-outcome-join.md):

  - tilelangGym st_report spine  `benches/<id>/report/SUMMARY.tsv`
  - tilelangGym bench            `benches/<id>/RESULT.tsv`
  - extract-logs normalized      `<suite>.results.json` / `result.json` / `run.json`
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

# Result files we can read, in discovery priority order.
_PRIORITY = ("SUMMARY.tsv", "RESULT.tsv", "RUN.json", "RESULTS.json", "result.json")


def _empty(why: str) -> dict[str, Any]:
    return {"task": "", "status": "UNKNOWN", "kpi": None, "path": "", "why": why}


def _task_for(path: Path) -> str:
    """Derive a task id from a result file path."""
    p = path.resolve()
    if p.name == "SUMMARY.tsv" and p.parent.name == "report":
        return p.parent.parent.name  # .../benches/<id>/report/SUMMARY.tsv → <id>
    if p.suffix in (".tsv", ".json"):
        cand = p.parent.name
        if cand and cand not in (".", "report", "results"):
            return cand
    return p.stem.replace(".results", "")


def _status(statuses: list[str]) -> str:
    """Fold per-row status values into one of PASS|FAIL|PARTIAL|UNKNOWN."""
    st = [s for s in (x.strip().upper() for x in statuses) if s]
    bad = {"FAIL", "FAILED", "ERROR", "COMPILE_FAIL", "FAIL_OR_BLOCKED"}
    good = {"PASS", "PASSED", "OK"}
    n_fail = sum(1 for s in st if s in bad or s.startswith("FAIL"))
    n_pass = sum(1 for s in st if s in good)
    if not st:
        return "UNKNOWN"
    if n_fail and n_pass:
        return "PARTIAL"
    if n_fail:
        return "FAIL"
    if n_pass:
        return "PASS"
    return "UNKNOWN"


def _max_kpi(rows: list[dict[str, str]], cols: tuple[str, ...]) -> str | None:
    best: float | None = None
    for r in rows:
        for c in cols:
            raw = (r.get(c) or "").strip()
            if not raw or raw.lower() in ("na", "n/a", "none", "-", "—"):
                continue
            try:
                v = float(raw)
            except ValueError:
                continue
            if best is None or v > best:
                best = v
    return f"{best:g}" if best is not None else None


def _parse_tsv(path: Path) -> dict[str, Any]:
    rows: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for r in reader:
            if r:
                rows.append(r)
    if not rows:
        return _empty("empty tsv")

    # st_report SUMMARY.tsv has an explicit `status` column.
    if any("status" in r for r in rows):
        status = _status([r.get("status") or "" for r in rows])
        kpi = _max_kpi(rows, ("el_cyc",))
        return {
            "task": _task_for(path),
            "status": status,
            "kpi": kpi,
            "path": str(path),
        }

    # tilelangGym RESULT.tsv: `compile` + `gold` PASS/FAIL, `el_per_cyc` kpi.
    if any("compile" in r for r in rows) and any("gold" in r for r in rows):
        statuses: list[str] = []
        for r in rows:
            comp = (r.get("compile") or "").strip().upper()
            gold = (r.get("gold") or "").strip().upper()
            if (
                not comp
                or not gold
                or comp in ("NA", "N/A", "FAIL", "FAIL_OR_BLOCKED")
                or gold in ("NA", "N/A", "FAIL")
            ):
                statuses.append("FAIL")
            else:
                statuses.append("PASS")
        status = _status(statuses)
        kpi = _max_kpi(rows, ("el_per_cyc", "el_cyc"))
        return {
            "task": _task_for(path),
            "status": status,
            "kpi": kpi,
            "path": str(path),
        }

    return _empty("unrecognized tsv columns")


def _parse_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return _empty("unparseable json")
    if not isinstance(data, dict):
        return _empty("json is not a mapping")

    # run.json (accelerator) may embed a `results` object.
    if isinstance(data.get("results"), dict):
        data = data["results"]

    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    status = (summary.get("status") or "").strip().upper() if summary else ""
    if not status:
        cases = data.get("cases") if isinstance(data.get("cases"), list) else []
        status = _status(
            [(c.get("status") or "") if isinstance(c, dict) else "" for c in cases]
        )

    if status in ("UNKNOWN", ""):
        return _empty("no status in json")

    kpi: str | None = None
    if summary:
        total = summary.get("total")
        passed = summary.get("passed")
        if (
            isinstance(total, (int, float))
            and isinstance(passed, (int, float))
            and total
        ):
            kpi = f"{passed}/{total} pass"
    task = data.get("suite") or data.get("task") or _task_for(path)
    return {"task": str(task), "status": status, "kpi": kpi, "path": str(path)}


def parse(path: Path) -> dict[str, Any]:
    """Parse one result file into the outcome contract."""
    if path.suffix == ".tsv":
        return _parse_tsv(path)
    if path.suffix == ".json":
        return _parse_json(path)
    return _empty(f"unsupported suffix {path.suffix}")


def _candidates(root: Path, max_depth: int = 4) -> list[Path]:
    """Discovery order: explicit well-known locations first, then a shallow walk."""
    found: dict[str, Path] = {}

    def add(p: Path) -> None:
        if p.is_file():
            found[str(p.resolve())] = p

    # Well-known direct locations (priority).
    add(root / "report" / "SUMMARY.tsv")
    add(root / "RESULT.tsv")
    add(root / "SUMMARY.tsv")
    for name in ("run.json", "RESULTS.json", "result.json"):
        add(root / name)

    # Shallow walk covers .../benches/<id>/{RESULT.tsv, report/SUMMARY.tsv} when
    # root is the repo/workspace dir.
    stack = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        if depth > max_depth:
            continue
        try:
            for child in d.iterdir():
                if child.is_symlink() and not child.exists():
                    continue
                if child.is_dir():
                    stack.append((child, depth + 1))
                elif child.name in (
                    "SUMMARY.tsv",
                    "RESULT.tsv",
                    "run.json",
                    "RESULTS.json",
                    "result.json",
                ):
                    add(child)
        except OSError:
            continue

    # Return in priority order, de-duped, shallowest first.
    def _key(p: Path) -> tuple[int, int]:
        name = p.name
        prio = _PRIORITY.index(name) if name in _PRIORITY else len(_PRIORITY)
        return (prio, len(p.resolve().parts))

    uniq: dict[str, Path] = {str(p.resolve()): p for p in found.values()}
    return sorted(uniq.values(), key=_key)


def find_outcome(cwd: str | Path, max_depth: int = 4) -> dict[str, Any] | None:
    """Return the first parseable, known-status outcome under `cwd`, else None.

    UNKNOWN / unparseable results are skipped (they are not "no result", but they
    also don't produce a signal) — only a real PASS/FAIL/PARTIAL is returned.
    """
    root = Path(cwd).expanduser().resolve()
    if not root.is_dir():
        return None
    for cand in _candidates(root, max_depth=max_depth):
        oc = parse(cand)
        if (oc.get("status") or "").upper() in ("PASS", "FAIL", "PARTIAL"):
            return oc
    return None
