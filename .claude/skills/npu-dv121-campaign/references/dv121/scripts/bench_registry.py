#!/usr/bin/env python3
"""DV121 benchmark container: registry capture + daily baseline + regression diff.

This is the single tool behind the C2 regression skill. It turns the *massive*
pto-vmi benchmark corpus (~370 cce/dsl/vmi kernels) from scattered README tables
and raw per-case logs into a machine-readable registry, snapshots it into dated
immutable baselines ("baseline what we have everyday"), and diffs a fresh run
against the latest baseline to catch regressions.

Data source (per-case log dir, produced by pto-vmi/scripts/run_cce_part1.sh etc.):
    <log_root>/<suite>/<Kernel>.<case>/
        status        -> "PASS" | "FAIL (exit=1)" | ...
        vf_ticks.txt  -> integer VF tick count (perf metric; may be absent)

Subcommands
-----------
capture  Scan configured log roots -> registry.json + baselines/<today>.json
regress  Diff a fresh run (or current logs) vs latest baseline -> report + exit code
show     Print registry summary (per-suite totals + failing cases)

The "Known Good Baseline (date)" pattern this systematizes comes from
seg_topics/pypto_stack_overview_qwen_study/regression_skill.md.

Usage:
    python3 bench_registry.py capture
    python3 bench_registry.py capture --logs /tmp/fresh_run_logs --no-baseline
    python3 bench_registry.py regress
    python3 bench_registry.py regress --baseline baselines/2026-07-28.json
    python3 bench_registry.py regress --run runs/2026-07-29.json
    python3 bench_registry.py show
    python3 bench_registry.py show --markdown

Exit codes (regress): 0 = clean / only fixes & improvements; 1 = regressions present;
2 = no baseline to compare against. (capture/show): 0 always.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

# --- paths -----------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent          # .../dv121/scripts
DV121_DIR = SCRIPT_DIR.parent                          # .../dv121
BENCH_DIR = DV121_DIR / "bench"
REGISTRY_PATH = BENCH_DIR / "registry.json"
BASELINES_DIR = BENCH_DIR / "baselines"
RUNS_DIR = BENCH_DIR / "runs"
CONFIG_PATH = BENCH_DIR / "config.json"

REGISTRY_VERSION = 1
DEFAULT_CONFIG = {
    "version": 1,
    # Primary corpus is pto-isa: it has a working local harness
    # (tests/script/run_st.py builds with bisheng + runs the A5 camodel sim).
    # pto-vmi cannot compile locally (missing pto/pto-inst.hpp headers) and is
    # kept only as historical baseline data (baselines/*_ptovmi.json).
    "log_root": os.environ.get("PTO_ISA_LOGS", str(Path.home() / "pto-isa" / "logs")),
    "suite_glob": "run_*_logs",
    "perf_tolerance_pct": 5,   # vf_ticks change beyond this % counts as a perf delta
    "perf_abs_ticks": 2,       # ignore changes <= this many ticks (noise floor on tiny kernels)
    "provenance_repo": os.environ.get("PTO_ISA_DIR", str(Path.home() / "pto-isa")),
}


def _corpus_name(repo: str) -> str:
    """Stable corpus tag from the provenance repo path (pto-isa -> 'ptoisa')."""
    base = os.path.basename(repo.rstrip("/"))
    return "".join(ch for ch in base if ch.isalnum()).lower()


# --- config ----------------------------------------------------------------
def load_config() -> dict:
    if CONFIG_PATH.is_file():
        with open(CONFIG_PATH) as f:
            cfg = json.load(f)
        # merge defaults so new keys are always present
        merged = {**DEFAULT_CONFIG, **cfg}
        return merged
    return dict(DEFAULT_CONFIG)


def ensure_dirs() -> None:
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    BASELINES_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.is_file():
        with open(CONFIG_PATH, "w") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)
            f.write("\n")


# --- registry build --------------------------------------------------------
def _git_sha(repo: str) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", repo, "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL, text=True, timeout=10,
        )
        return out.strip()
    except Exception:
        return "unknown"


def _read_case(case_dir: Path) -> dict:
    status = "UNKNOWN"
    status_file = case_dir / "status"
    if status_file.is_file():
        status = status_file.read_text().strip() or "UNKNOWN"

    vf_ticks = None
    ticks_file = case_dir / "vf_ticks.txt"
    if ticks_file.is_file():
        raw = ticks_file.read_text().strip()
        try:
            vf_ticks = int(raw)
        except ValueError:
            vf_ticks = None  # non-numeric / "N/A"

    return {"status": status, "vf_ticks": vf_ticks}


def _classify(status: str) -> str:
    """Map raw status text to a bucket: pass | fail | unknown."""
    s = status.strip().upper()
    if s.startswith("PASS"):
        return "pass"
    if s.startswith("FAIL"):
        return "fail"
    return "unknown"


def build_registry(log_root: str, suite_glob: str, provenance_repo: str) -> dict:
    """Scan <log_root>/<suite_glob>/ and return a registry dict."""
    root = Path(log_root)
    suites: dict[str, dict] = {}
    grand = {"pass": 0, "fail": 0, "unknown": 0, "total": 0}

    if not root.is_dir():
        print(f"error: log root not found: {root}", file=sys.stderr)
        sys.exit(1)

    for suite_dir in sorted(root.glob(suite_glob)):
        if not suite_dir.is_dir():
            continue
        cases: dict[str, dict] = {}
        suite_totals = {"pass": 0, "fail": 0, "unknown": 0, "total": 0}
        for case_dir in sorted(p for p in suite_dir.iterdir() if p.is_dir()):
            rec = _read_case(case_dir)
            cases[case_dir.name] = rec
            bucket = _classify(rec["status"])
            suite_totals[bucket] += 1
            suite_totals["total"] += 1
            grand[bucket] += 1
            grand["total"] += 1
        suites[suite_dir.name] = {"totals": suite_totals, "cases": cases}

    return {
        "version": REGISTRY_VERSION,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "provenance": {
            "repo": provenance_repo,
            "sha": _git_sha(provenance_repo),
            "log_root": str(root),
            "suite_glob": suite_glob,
        },
        "totals": grand,
        "suites": suites,
    }


# --- capture ---------------------------------------------------------------
def cmd_capture(args: argparse.Namespace) -> int:
    cfg = load_config()
    log_root = args.logs or cfg["log_root"]
    registry = build_registry(log_root, cfg["suite_glob"], cfg["provenance_repo"])

    ensure_dirs()
    with open(REGISTRY_PATH, "w") as f:
        json.dump(registry, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"[capture] wrote {REGISTRY_PATH}")
    print(f"          totals: {registry['totals']}")

    if not args.no_baseline:
        today = dt.date.today().isoformat()
        corpus = _corpus_name(cfg["provenance_repo"])
        baseline_path = BASELINES_DIR / f"{today}_{corpus}.json"
        snap = dict(registry)
        snap["baseline_date"] = today
        snap["kind"] = "baseline"
        snap["corpus"] = corpus
        with open(baseline_path, "w") as f:
            json.dump(snap, f, indent=2, sort_keys=True)
            f.write("\n")
        print(f"[capture] wrote baseline {baseline_path}")
    return 0


# --- helpers for regress ---------------------------------------------------
def _flat(registry: dict) -> dict[str, dict]:
    """Flatten registry -> { "<suite>/<case>": {status,vf_ticks,bucket} }."""
    out: dict[str, dict] = {}
    for suite_name, suite in registry.get("suites", {}).items():
        for case_name, rec in suite.get("cases", {}).items():
            key = f"{suite_name}/{case_name}"
            out[key] = {
                "status": rec["status"],
                "vf_ticks": rec.get("vf_ticks"),
                "bucket": _classify(rec["status"]),
            }
    return out


def _perf_delta(old, new, tol_pct: float, abs_ticks: int):
    """Return (kind, detail) where kind in {regression, improvement, noise, none}."""
    if old is None or new is None:
        return ("none", None)
    diff = new - old
    if abs(diff) <= abs_ticks:
        return ("none", None)
    pct = (diff / old * 100.0) if old else 0.0
    if abs(pct) <= tol_pct:
        return ("none", None)
    if diff > 0:
        return ("regression", {"old": old, "new": new, "delta": diff, "pct": round(pct, 1)})
    return ("improvement", {"old": old, "new": new, "delta": diff, "pct": round(pct, 1)})


def _latest_baseline(corpus: str) -> Path | None:
    """Latest baseline for a given corpus tag (filename suffix _<corpus>.json).

    Baseline files are named <ISO-date>_<corpus>.json so lexical sort of the
    date prefix is chronological, and different corpora (ptoisa vs ptovmi)
    never collide or cross-compare."""
    if not BASELINES_DIR.is_dir():
        return None
    files = sorted(BASELINES_DIR.glob(f"*_{corpus}.json"))
    return files[-1] if files else None


def _load_json(path: Path) -> dict:
    with open(path) as f:
        return json.load(f)


# --- regress ---------------------------------------------------------------
def cmd_regress(args: argparse.Namespace) -> int:
    cfg = load_config()
    current_corpus = _corpus_name(cfg["provenance_repo"])

    # --- baseline side ---
    if args.baseline:
        baseline_path = Path(args.baseline)
        if not baseline_path.is_file():
            print(f"error: baseline file not found: {baseline_path}", file=sys.stderr)
            return 2
        baseline = _load_json(baseline_path)
        b_corpus = baseline.get("corpus") or _corpus_name(
            baseline.get("provenance", {}).get("repo", ""))
        if b_corpus != current_corpus:
            print(f"error: baseline corpus '{b_corpus}' != current corpus "
                  f"'{current_corpus}'. Cross-corpus regression is meaningless "
                  f"(different test sets). Use --baseline from the {current_corpus} "
                  f"corpus, or run `capture` to start a {current_corpus} baseline.",
                  file=sys.stderr)
            return 2
    else:
        baseline_path = _latest_baseline(current_corpus)
        if not baseline_path:
            print(f"error: no {current_corpus} baseline found. The first `capture` "
                  f"for this corpus is the seed baseline; run `capture` then re-run "
                  f"`regress` after the next run.", file=sys.stderr)
            return 2
        baseline = _load_json(baseline_path)
    b_flat = _flat(baseline)

    # --- current side ---
    if args.run:
        current_path = Path(args.run)
        if not current_path.is_file():
            print(f"error: run file not found: {current_path}", file=sys.stderr)
            return 2
        current = _load_json(current_path)
    else:
        # build a fresh registry from current logs on the fly
        current = build_registry(cfg["log_root"], cfg["suite_glob"], cfg["provenance_repo"])
    c_flat = _flat(current)

    tol_pct = cfg["perf_tolerance_pct"]
    abs_ticks = cfg["perf_abs_ticks"]

    regressions, fixes, new_cases, removed = [], [], [], []
    perf_reg, perf_imp = [], []

    for key, cur in sorted(c_flat.items()):
        old = b_flat.get(key)
        if old is None:
            new_cases.append(key)
            continue
        # correctness transitions
        if old["bucket"] == "pass" and cur["bucket"] != "pass":
            regressions.append({"case": key, "old": old["status"], "new": cur["status"]})
        elif old["bucket"] != "pass" and cur["bucket"] == "pass":
            fixes.append({"case": key, "old": old["status"], "new": cur["status"]})
        # perf deltas (only meaningful when both pass and have ticks)
        kind, detail = _perf_delta(old["vf_ticks"], cur["vf_ticks"], tol_pct, abs_ticks)
        if kind == "regression":
            perf_reg.append({"case": key, **detail})
        elif kind == "improvement":
            perf_imp.append({"case": key, **detail})

    for key in sorted(set(b_flat) - set(c_flat)):
        removed.append(key)

    report = {
        "compared_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "baseline": str(baseline_path),
        "baseline_date": baseline.get("baseline_date", baseline_path.stem),
        "baseline_sha": baseline.get("provenance", {}).get("sha"),
        "current_sha": current.get("provenance", {}).get("sha"),
        "baseline_totals": baseline.get("totals"),
        "current_totals": current.get("totals"),
        "summary": {
            "correctness_regressions": len(regressions),
            "correctness_fixes": len(fixes),
            "new_cases": len(new_cases),
            "removed_cases": len(removed),
            "perf_regressions": len(perf_reg),
            "perf_improvements": len(perf_imp),
        },
        "regressions": regressions,
        "fixes": fixes,
        "new_cases": new_cases,
        "removed_cases": removed,
        "perf_regressions": perf_reg,
        "perf_improvements": perf_imp,
    }

    out_path = None
    if args.out:
        out_path = Path(args.out)
        with open(out_path, "w") as f:
            json.dump(report, f, indent=2, sort_keys=True)
            f.write("\n")

    _print_regress_report(report, markdown=args.markdown, out_path=out_path)

    # nonzero exit if any correctness or perf regression
    return 1 if (regressions or perf_reg) else 0


def _print_regress_report(r: dict, markdown: bool, out_path) -> None:
    s = r["summary"]
    if markdown:
        print(f"## Regression report — baseline {r['baseline_date']} ({r['baseline_sha']}) → current ({r['current_sha']})\n")
        print("| Category | Count |")
        print("| --- | --- |")
        print(f"| Correctness regressions (PASS→FAIL) | {s['correctness_regressions']} |")
        print(f"| Correctness fixes (FAIL→PASS) | {s['correctness_fixes']} |")
        print(f"| Perf regressions (slower > {DEFAULT_CONFIG['perf_tolerance_pct']}%) | {s['perf_regressions']} |")
        print(f"| Perf improvements (faster) | {s['perf_improvements']} |")
        print(f"| New cases | {s['new_cases']} |")
        print(f"| Removed cases | {s['removed_cases']} |")
    else:
        print(f"=== Regression report ===")
        print(f"  baseline : {r['baseline_date']} (sha {r['baseline_sha']})")
        print(f"  current  : sha {r['current_sha']}")
        print(f"  totals   : baseline {r['baseline_totals']}  ->  current {r['current_totals']}")
        print(f"  correctness regressions (PASS->FAIL): {s['correctness_regressions']}")
        print(f"  correctness fixes     (FAIL->PASS): {s['correctness_fixes']}")
        print(f"  perf regressions  (slower beyond tol): {s['perf_regressions']}")
        print(f"  perf improvements (faster beyond tol): {s['perf_improvements']}")
        print(f"  new cases     : {s['new_cases']}")
        print(f"  removed cases : {s['removed_cases']}")

    def _block(title, items, fmt):
        if not items:
            return
        print(f"\n--- {title} ({len(items)}) ---")
        for it in items:
            print("  " + fmt(it))

    _block("Correctness REGRESSIONS", r["regressions"],
           lambda it: f"{it['case']}: {it['old']} -> {it['new']}")
    _block("Correctness fixes", r["fixes"],
           lambda it: f"{it['case']}: {it['old']} -> {it['new']}")
    _block("Perf REGRESSIONS", r["perf_regressions"],
           lambda it: f"{it['case']}: {it['old']} -> {it['new']} ticks ({it['pct']}% slower)")
    _block("Perf improvements", r["perf_improvements"],
           lambda it: f"{it['case']}: {it['old']} -> {it['new']} ticks ({it['pct']}% faster)")
    _block("New cases", r["new_cases"], lambda it: str(it))
    _block("Removed cases", r["removed_cases"], lambda it: str(it))

    if out_path:
        print(f"\n[regress] full report written to {out_path}")
    print("\n[regress] result: " +
          ("REGRESSIONS FOUND (exit 1)" if (r["regressions"] or r["perf_regressions"])
           else "clean (exit 0)"))


# --- show ------------------------------------------------------------------
def cmd_show(args: argparse.Namespace) -> int:
    if not REGISTRY_PATH.is_file():
        print("error: no registry yet. Run `capture` first.", file=sys.stderr)
        return 1
    reg = _load_json(REGISTRY_PATH)
    if args.markdown:
        print(f"## Benchmark registry — {reg['provenance']['sha']} "
              f"({reg['generated_at']})\n")
        print("| Suite | Pass | Fail | Unknown | Total |")
        print("| --- | --- | --- | --- | --- |")
    else:
        print(f"=== Benchmark registry ===")
        print(f"  generated: {reg['generated_at']}")
        print(f"  repo sha : {reg['provenance']['sha']}")
        print(f"  log root : {reg['provenance']['log_root']}")
        print(f"  totals   : {reg['totals']}\n")

    for suite_name, suite in sorted(reg["suites"].items()):
        t = suite["totals"]
        if args.markdown:
            print(f"| {suite_name} | {t['pass']} | {t['fail']} | {t['unknown']} | {t['total']} |")
        else:
            print(f"  {suite_name:32s} pass={t['pass']:3d} fail={t['fail']:3d} "
                  f"unknown={t['unknown']:3d} total={t['total']:3d}")

    # list failing cases
    fails = []
    for suite_name, suite in reg["suites"].items():
        for case_name, rec in suite["cases"].items():
            if _classify(rec["status"]) != "pass":
                fails.append((suite_name, case_name, rec["status"]))
    if fails:
        print(f"\n--- Failing / non-pass cases ({len(fails)}) ---" if not args.markdown
              else f"\n### Non-pass cases ({len(fails)})\n")
        for suite_name, case_name, status in fails:
            print(f"  {suite_name}/{case_name}: {status}")
    return 0


# --- main ------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(
        prog="bench_registry.py",
        description="DV121 benchmark container: capture / baseline / regression.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cap = sub.add_parser("capture", help="scan logs -> registry.json + dated baseline")
    p_cap.add_argument("--logs", help="override log root (default: config.log_root)")
    p_cap.add_argument("--no-baseline", action="store_true",
                       help="do not write a dated baseline snapshot")
    p_cap.set_defaults(func=cmd_capture)

    p_reg = sub.add_parser("regress", help="diff current logs vs latest baseline")
    p_reg.add_argument("--baseline", help="specific baseline json (default: latest in baselines/)")
    p_reg.add_argument("--run", help="specific run registry json (default: build from live logs)")
    p_reg.add_argument("--out", help="write full report json to this path")
    p_reg.add_argument("--markdown", action="store_true", help="markdown summary")
    p_reg.set_defaults(func=cmd_regress)

    p_show = sub.add_parser("show", help="print registry summary")
    p_show.add_argument("--markdown", action="store_true")
    p_show.set_defaults(func=cmd_show)

    args = ap.parse_args()
    ensure_dirs()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
