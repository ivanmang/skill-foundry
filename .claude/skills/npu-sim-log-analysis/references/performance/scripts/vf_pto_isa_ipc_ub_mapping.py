#!/usr/bin/env python3
"""Build VF -> PTO-ISA mapping table with IPC and VEC-only UB metrics.

This script parses:
- instr_log.dump (VF PUSHQ windows)
- rvec.EXU.dump (EXU events)
- ub.dump (UB grants; VEC-only for VF UB stats)

Output is a CSV table keyed by VF signature (addr + instr_num).
"""

from __future__ import annotations

import argparse
import csv
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


VF_PAT = re.compile(
    r"\[info\]\s+\[(\d+)\].*PUSHQ\s+:.*VF\s+addr:\s*(0x[0-9a-fA-F]+),"
    r"instr_num:\s*(0x[0-9a-fA-F]+),,\s*vf_execute_time:\s*(\d+),\s*vf_real_execute_time:\s*(\d+)"
)
EXU_PAT = re.compile(
    r"\[info\]\s+\[PERF\]\s+\[(\d+)\]\s+EXU\s+instr_name\s+([^\s]+).*?PC\s+([0-9a-fA-F]+).*?"
    r"vloop_pc\s+([0-9a-fA-F]+).*?exu_id:(\d+)"
)
UB_PAT = re.compile(
    r"\[info\]\s+\[(\d+)\]\s+\[UB_GRANT_STATS\]\s+(RD|WR)\s+([^\s]+)\s+[^\\s]+\s+req_id\s+\d+\s*,\s*"
    r"uop_size\s+(\d+)\s*,\s*uop_cnt\s+(\d+)\s*,\s*total\s+(\d+)"
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate VF-PTO-ISA-IPC-UB mapping CSV.")
    p.add_argument("--instr-log", required=True, help="Path to coreX.veccoreY.instr_log.dump")
    p.add_argument("--exu-log", required=True, help="Path to coreX.veccoreY.rvec.EXU.dump")
    p.add_argument("--ub-log", required=True, help="Path to coreX.veccoreY.ub.dump")
    p.add_argument(
        "--map-csv",
        default="",
        help="Optional manual mapping CSV: vf_addr,instr_num,pto_isa_stage,map_confidence",
    )
    p.add_argument("--out-csv", required=True, help="Output CSV path")
    return p.parse_args()


def require_file(path: str) -> Path:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {p}")
    return p


def guess_stage(exu_names: Counter[str]) -> tuple[str, str]:
    names = set(exu_names.keys())

    def has(prefix: str) -> bool:
        return any(n.startswith(prefix) for n in names)

    # Direct mapping from PTO-ISA implementation primitives in include/pto/npu/a5:
    # - TRELU -> vrelu -> RV_VRELU
    # - TROWEXPANDMUL -> vmul (+broadcast path often shows RV_VDUP)
    # - TCOLSUM -> vadd reduce chain
    # - THISTOGRAM -> RV_CHISTv2
    # - TCVT -> vcvt family (RV_VCVT_*)
    # - TNOT/TXORS -> vnot/vxor
    # - TCMPS -> vcmp/vcmps
    # - TSEL/TSELS -> vsel
    # - TSHLS -> vshli
    # - TOR -> vor
    if has("RV_VRELU"):
        return "TRELU (TUnaryOp::vrelu)", "high"
    if has("RV_VMUL") and has("RV_VDUP"):
        return "TROWEXPANDMUL (TRowExpandMul::vmul + broadcast)", "high"
    if has("RV_VMUL"):
        return "TMUL/TROWEXPANDMUL (vmul path)", "medium"
    if has("RV_CHISTv2"):
        return "THISTOGRAM (THistogram::chistv2)", "high"
    if has("RV_VCVT_"):
        return "TCVT (TCvt::vcvt)", "high"
    if has("RV_VNOT") or has("RV_VXOR"):
        return "TNOT/TXORS (TUnaryOp::vnot + TXorS::vxor)", "high"
    if has("RV_VSEL"):
        return "TSEL/TSELS (TSel/TSels::vsel)", "high"
    if has("RV_VCMP") or has("RV_VCMPS"):
        return "TCMP/TCMPS (TCmp/TCmps::vcmp*)", "medium"
    if has("RV_VSHLI"):
        return "TSHLS (TShlS::vshli)", "high"
    if has("RV_VOR"):
        return "TOR (TOr::vor)", "high"
    if has("RV_VADD"):
        return "TCOLSUM/reduce (TColSum::vadd)", "medium"
    if has("RV_VCI"):
        return "TCI (Tci index generation)", "medium"
    return "unknown", "low"


def load_manual_map(path: str) -> dict[tuple[str, str], tuple[str, str]]:
    if not path:
        return {}
    p = require_file(path)
    out: dict[tuple[str, str], tuple[str, str]] = {}
    with p.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            key = (row["vf_addr"].strip().lower(), row["instr_num"].strip().lower())
            out[key] = (row.get("pto_isa_stage", "").strip(), row.get("map_confidence", "high").strip() or "high")
    return out


def main() -> int:
    args = parse_args()
    instr_log = require_file(args.instr_log)
    exu_log = require_file(args.exu_log)
    ub_log = require_file(args.ub_log)
    manual_map = load_manual_map(args.map_csv)

    vfs: list[dict[str, Any]] = []
    with instr_log.open(errors="ignore") as f:
        for line in f:
            m = VF_PAT.search(line)
            if not m:
                continue
            end_c = int(m.group(1))
            addr = m.group(2).lower()
            instr_num = hex(int(m.group(3), 16))
            real = int(m.group(5))
            vfs.append(
                {
                    "start": end_c - real + 1,
                    "end": end_c,
                    "addr": addr,
                    "instr_num": instr_num,
                    "real": real,
                    "exu_cnt": 0,
                    "exu_active": set(),
                    "exu_id": Counter(),
                    "exu_names": Counter(),
                    "vloop_pc": Counter(),
                    "ub_bytes": 0,
                    "ub_rd": 0,
                    "ub_wr": 0,
                    "ub_active": set(),
                }
            )

    vfs.sort(key=lambda x: x["start"])
    starts = [v["start"] for v in vfs]

    def locate(cycle: int) -> dict[str, Any] | None:
        i = bisect_right(starts, cycle) - 1
        if i < 0:
            return None
        v = vfs[i]
        return v if cycle <= v["end"] else None

    with exu_log.open(errors="ignore") as f:
        for line in f:
            m = EXU_PAT.search(line)
            if not m:
                continue
            cycle = int(m.group(1))
            v = locate(cycle)
            if v is None:
                continue
            v["exu_cnt"] += 1
            v["exu_active"].add(cycle)
            v["exu_names"][m.group(2)] += 1
            v["vloop_pc"]["0x" + m.group(4).lower()] += 1
            v["exu_id"][int(m.group(5))] += 1

    with ub_log.open(errors="ignore") as f:
        for line in f:
            m = UB_PAT.search(line)
            if not m:
                continue
            cycle = int(m.group(1))
            rw = m.group(2)
            src = m.group(3)
            total = int(m.group(6))
            # Mandatory VF UB rule: only VEC_* grants belong to VF UB utilization.
            if not src.startswith("VEC_"):
                continue
            v = locate(cycle)
            if v is None:
                continue
            v["ub_bytes"] += total
            if rw == "RD":
                v["ub_rd"] += total
            else:
                v["ub_wr"] += total
            v["ub_active"].add(cycle)

    grouped: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {
            "count": 0,
            "real_sum": 0,
            "exu_sum": 0,
            "exu_active_sum": 0,
            "ub_bytes_sum": 0,
            "ub_active_sum": 0,
            "ub_rd_sum": 0,
            "ub_wr_sum": 0,
            "exu_names": Counter(),
            "vloop_pc": Counter(),
            "exu_id": Counter(),
        }
    )
    for v in vfs:
        k = (v["addr"], v["instr_num"])
        g = grouped[k]
        g["count"] += 1
        g["real_sum"] += v["real"]
        g["exu_sum"] += v["exu_cnt"]
        g["exu_active_sum"] += len(v["exu_active"])
        g["ub_bytes_sum"] += v["ub_bytes"]
        g["ub_active_sum"] += len(v["ub_active"])
        g["ub_rd_sum"] += v["ub_rd"]
        g["ub_wr_sum"] += v["ub_wr"]
        g["exu_names"].update(v["exu_names"])
        g["vloop_pc"].update(v["vloop_pc"])
        g["exu_id"].update(v["exu_id"])

    out_path = Path(args.out_csv)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "vf_addr",
                "instr_num",
                "count",
                "vf_real_cycles_sum",
                "pto_isa_stage",
                "map_confidence",
                "ipc",
                "exu_active_ratio",
                "exu_top_instr",
                "exu0_pct",
                "exu1_pct",
                "top_vloop_pc",
                "ub_active_ratio_vec_only",
                "ub_bytes_vec_only",
                "ub_bytes_per_cycle_vec_only",
                "ub_rd_pct_vec_only",
                "ub_wr_pct_vec_only",
            ]
        )
        for (addr, instr_num), g in sorted(grouped.items(), key=lambda kv: kv[1]["real_sum"], reverse=True):
            key = (addr, instr_num)
            stage, conf = manual_map.get(key, guess_stage(g["exu_names"]))
            real = g["real_sum"]
            exu_total = g["exu_id"].get(0, 0) + g["exu_id"].get(1, 0)
            ub_total = g["ub_bytes_sum"]
            writer.writerow(
                [
                    addr,
                    instr_num,
                    g["count"],
                    real,
                    stage,
                    conf,
                    f"{(g['exu_sum'] / real) if real else 0.0:.6f}",
                    f"{(g['exu_active_sum'] / real) if real else 0.0:.6f}",
                    "|".join(f"{n}:{c}" for n, c in g["exu_names"].most_common(4)),
                    f"{(g['exu_id'].get(0, 0) / exu_total) if exu_total else 0.0:.6f}",
                    f"{(g['exu_id'].get(1, 0) / exu_total) if exu_total else 0.0:.6f}",
                    "|".join(f"{n}:{c}" for n, c in g["vloop_pc"].most_common(3)),
                    f"{(g['ub_active_sum'] / real) if real else 0.0:.6f}",
                    ub_total,
                    f"{(ub_total / real) if real else 0.0:.6f}",
                    f"{(g['ub_rd_sum'] / ub_total) if ub_total else 0.0:.6f}",
                    f"{(g['ub_wr_sum'] / ub_total) if ub_total else 0.0:.6f}",
                ]
            )

    print(f"Wrote: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

