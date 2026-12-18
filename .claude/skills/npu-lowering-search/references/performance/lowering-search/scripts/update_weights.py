#!/usr/bin/env python3
"""update_weights.py - step 8 of the search process: fold measurements back into the weights.

  append     add measured rows to weights.csv (dry run by default; --write appends)
  residuals  score a prediction file (lowering_rank.py --json) against measured rows
  bins       per-bin best / shortlist / expected regression of the fixed picks (convert_pack)

Measured rows use the weights.csv columns.  The smallest honest row is:
  arch,stack,family,kernel,case_id,context,strategy,U,metric,value,source,measured_on,date
provenance defaults to 'measured', valid to 'True'.

  update_weights.py append --rows new_rows.csv --write
  update_weights.py residuals --predictions pred.json --measured new_rows.csv --elements 16384
  update_weights.py bins --arch a6
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lowering_rank as LR  # noqa: E402

REQUIRED = ["arch", "family", "kernel", "case_id", "context", "strategy", "U", "metric", "value"]
GRID_ELEMENTS = 16384   # the merge-mode synthetic: 64 windows x 256 elements


# ----------------------------------------------------------------------------- append
def read_rows(path):
    text = Path(path).read_text()
    if path.endswith(".json"):
        return json.loads(text)
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def cmd_append(a):
    new = read_rows(a.rows)
    cur = LR.load_weights(a.weights) if Path(a.weights).exists() else []
    have = {(r["case_id"], r["metric"], r["strategy"], r["U"]) for r in cur}
    keep, problems = [], []
    for i, r in enumerate(new):
        miss = [k for k in REQUIRED if k not in r or r[k] in (None, "")]
        if miss:
            problems.append(f"row {i}: missing {miss}")
            continue
        try:
            float(r["value"])
        except (TypeError, ValueError):
            problems.append(f"row {i}: value '{r['value']}' is not a number")
            continue
        key = (r["case_id"], r["metric"], r["strategy"], r["U"])
        if key in have and not a.replace:
            problems.append(f"row {i}: {key} already in the table (use --replace)")
            continue
        have.add(key)
        full = {c: r.get(c, "") for c in LR.COLUMNS}
        full.setdefault("provenance", "measured")
        full["provenance"] = full["provenance"] or "measured"
        full["valid"] = str(r.get("valid", "True"))
        keep.append(full)
    for p in problems:
        print("skip  " + p)
    print(f"{len(keep)} row(s) to append, {len(problems)} skipped, table has {len(cur)} rows")
    if not a.write:
        print("dry run - nothing written (pass --write)")
        return 0 if not problems else 1
    with open(a.weights, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LR.COLUMNS, lineterminator="\n")
        w.writerows(keep)
    print(f"appended to {a.weights}")
    return 0 if not problems else 1


# ----------------------------------------------------------------------------- residuals
def _key(c):
    return (c["strategy"], int(c["U"]))


def score_predictions(pred, measured, elements=None, tol=None):
    """Compare predicted stage cost with measured, candidate by candidate, relative to the predicted best.

    Predictions are synthetic-stage cycles (per GRID_ELEMENTS).  `elements` rescales them to a real
    kernel of that many elements: pred_scaled = pred * elements / GRID_ELEMENTS.
    """
    tol = pred.get("tol", 0.33) if tol is None else tol
    scale = (elements / GRID_ELEMENTS) if elements else 1.0
    est = {_key(c): c for c in pred["candidates"] if c.get("estimate") is not None}
    short = set()
    for x in pred.get("shortlist", []):
        if isinstance(x, dict):
            short.add((x["strategy"], int(x["U"])))
        else:                                   # legacy "s3,u4"
            s, u = x.split(",")
            short.add((s, int(u.lstrip("u"))))
    mrows = [r for r in measured if str(r.get("valid", "True")) == "True"]
    m = {}
    for r in mrows:
        k = (r["strategy"], int(r["U"]) if r.get("U") else 1)
        m.setdefault(k, []).append(float(r["value"]))
    meas = {k: sum(v) / len(v) for k, v in m.items()}
    order = sorted(est, key=lambda k: est[k]["estimate"])
    common = [k for k in order if k in meas]
    if not common:
        return None, "no measured candidate matches a predicted one"
    ref = common[0]                                   # predicted best that was also measured
    best_m = min(meas[k] for k in common)
    lines = []
    for k in order:
        if k not in meas:
            continue
        p_abs, m_abs = est[k]["estimate"] * scale, meas[k]
        pd, md = p_abs - est[ref]["estimate"] * scale, m_abs - meas[ref]
        res = (m_abs - p_abs) / p_abs if p_abs else float("nan")
        inshort = k in short
        lines.append(dict(strategy=k[0], U=k[1], predicted=round(p_abs, 1), measured=round(m_abs, 1),
                          predicted_delta=round(pd, 1), measured_delta=round(md, 1), residual_pct=round(res * 100, 1),
                          sign_ok=(pd == 0 and md == 0) or (pd > 0) == (md > 0) or (abs(md) <= tol * m_abs and abs(pd) <= tol * est[ref]["estimate"] * scale),
                          in_shortlist=inshort))
    best_k = min(common, key=lambda k: meas[k])
    inv = sum(1 for i, x in enumerate(common) for y in common[i + 1:] if meas[x] > meas[y])
    pairs = len(common) * (len(common) - 1) // 2
    deltas = [abs(l["measured_delta"] - l["predicted_delta"]) for l in lines]
    summary = dict(
        n=len(common), predicted_best=f"{ref[0]}u{ref[1]}", measured_best=f"{best_k[0]}u{best_k[1]}",
        top1_hit=(best_k == ref), shortlist_hit=(best_k in short),
        regret_pct=round((meas[ref] / meas[best_k] - 1) * 100, 2),
        order_inversions=inv, pairs=pairs,
        sign_agreement=f"{sum(l['sign_ok'] for l in lines)}/{len(lines)}",
        median_abs_delta_error=round(sorted(deltas)[len(deltas) // 2], 1), max_abs_delta_error=round(max(deltas), 1),
        verdict=("accurate within tol" if (best_k in short and meas[ref] / meas[best_k] - 1 <= tol) else "MODEL MISS"),
    )
    return dict(lines=lines, summary=summary), None


def cmd_residuals(a):
    pred = json.loads(Path(a.predictions).read_text())
    rep, err = score_predictions(pred, read_rows(a.measured), elements=a.elements, tol=a.tol)
    if err:
        sys.exit(err)
    s = rep["summary"]
    print(f"{pred.get('family')} on {pred.get('arch')}: predicted vs measured"
          f"{' (predicted scaled to %d elements)' % a.elements if a.elements else ''}")
    print(f"{'candidate':<10}{'predicted':>10}{'measured':>10}{'pred delta':>12}{'meas delta':>12}{'residual':>10}  shortlist")
    for l in rep["lines"]:
        print(f"{l['strategy'] + 'u' + str(l['U']):<10}{l['predicted']:>10.1f}{l['measured']:>10.1f}{l['predicted_delta']:>12.1f}"
              f"{l['measured_delta']:>12.1f}{l['residual_pct']:>9.1f}%  {'yes' if l['in_shortlist'] else 'no'}")
    print(f"predicted best {s['predicted_best']} / measured best {s['measured_best']}: top-1 {'hit' if s['top1_hit'] else 'MISS'}, "
          f"shortlist {'hit' if s['shortlist_hit'] else 'MISS'}, regret of the predicted best {s['regret_pct']:+.2f}%, "
          f"order inversions {s['order_inversions']}/{s['pairs']}, delta sign agreement {s['sign_agreement']}")
    print(f"verdict: {s['verdict']} (tol {pred.get('tol', 0.33):.0%})")
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1))
    return 0 if s["verdict"] == "accurate within tol" else 1


# ----------------------------------------------------------------------------- bins
def cmd_bins(a):
    rows = LR.load_weights(a.weights)
    print(f"convert_pack on {a.arch} by workload bin (U<={a.u_max}; shares from the 240-kernel survey)")
    print(f"{'bin':<6}{'W':>3}{'share':>7}  {'best':<8}{'cycles':>7}  shortlist")
    for b in LR.BIN_ORDER:
        w = LR.BIN_OF_W[b]
        cands = LR.estimate_convert_pack(rows, a.arch, w, u_max=a.u_max)
        short = LR.shortlist(cands, tol=a.tol)
        best = short[0]
        print(f"{b:<6}{w:>3}{LR.BIN_SHARE[b]:>7.0%}  {best['strategy'] + 'u' + str(best['U']):<8}{best['estimate']:>7.0f}  "
              + ", ".join(f"{c['strategy']}u{c['U']}={c['estimate']:.0f}" for c in short))
    print("\nfixed picks - expected regression vs the per-cell optimum:")
    for s in LR.LEGAL[a.arch]:
        for u in (1, 2, 4):
            if u > a.u_max:
                continue
            r = LR.expected_regression((s, u), rows, a.arch, u_max=a.u_max, tol=a.tol)
            print(f"  {s}u{u}: E[regression] {r['expected_regression_pct']:+6.2f}%   E[cycle gap] {r['expected_cycle_gap']:+6.1f}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", default=str(LR.DEFAULT_WEIGHTS))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("append")
    p.add_argument("--rows", required=True)
    p.add_argument("--replace", action="store_true", help="allow re-adding a case that is already in the table")
    p.add_argument("--write", action="store_true")
    p.set_defaults(fn=cmd_append)
    p = sub.add_parser("residuals")
    p.add_argument("--predictions", required=True)
    p.add_argument("--measured", required=True)
    p.add_argument("--elements", type=int, help="elements of the real kernel the rows were measured on")
    p.add_argument("--tol", type=float)
    p.add_argument("--json")
    p.set_defaults(fn=cmd_residuals)
    p = sub.add_parser("bins")
    p.add_argument("--arch", required=True, choices=["a5", "a6"])
    p.add_argument("--u-max", type=int, default=4)
    p.add_argument("--tol", type=float, default=0.33)
    p.set_defaults(fn=cmd_bins)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
