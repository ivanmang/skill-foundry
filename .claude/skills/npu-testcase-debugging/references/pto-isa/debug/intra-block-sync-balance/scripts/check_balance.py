#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check Ascend A5 set_intra_block / wait_intra_block balance.

Event schema (JSON array or JSONL):
  {"core": "cube"|"vec0"|"vec1", "op": "set"|"wait", "id": <int>}

Optional helpers emit C2V/V2C wrapper expansions — see expand_* below.

Usage:
  python3 check_balance.py events.json
  python3 check_balance.py --stdin < events.jsonl
  python3 check_balance.py --demo
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple


Core = str  # "cube" | "vec0" | "vec1"
Op = str  # "set" | "wait"
Event = Dict[str, Any]


@dataclass
class BalanceResult:
    cube_set: int = 0
    cube_wait: int = 0
    vec0_set: int = 0
    vec0_wait: int = 0
    vec1_set: int = 0
    vec1_wait: int = 0
    cube_ctr: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    vec0_ctr: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    vec1_ctr: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    errors: List[str] = field(default_factory=list)

    def apply(self, core: Core, op: Op, sync_id: int) -> None:
        if sync_id < 0 or sync_id > 31:
            self.errors.append(f"id out of range: {sync_id}")
            return
        if core == "cube":
            if op == "set":
                self.cube_set += 1
                if sync_id < 16:
                    self.vec0_ctr[sync_id] += 1
                else:
                    self.vec1_ctr[sync_id - 16] += 1
            elif op == "wait":
                self.cube_wait += 1
                self.cube_ctr[sync_id] -= 1
            else:
                self.errors.append(f"bad op: {op}")
        elif core in ("vec0", "vec1"):
            if sync_id > 15:
                self.errors.append(f"{core} id must be 0..15, got {sync_id}")
                return
            if op == "set":
                if core == "vec0":
                    self.vec0_set += 1
                    self.cube_ctr[sync_id] += 1
                else:
                    self.vec1_set += 1
                    self.cube_ctr[sync_id + 16] += 1
            elif op == "wait":
                if core == "vec0":
                    self.vec0_wait += 1
                    self.vec0_ctr[sync_id] -= 1
                else:
                    self.vec1_wait += 1
                    self.vec1_ctr[sync_id] -= 1
            else:
                self.errors.append(f"bad op: {op}")
        else:
            self.errors.append(f"bad core: {core}")

    @staticmethod
    def _nz(d: Dict[int, int]) -> Dict[int, int]:
        return {k: v for k, v in sorted(d.items()) if v != 0}

    def residual(self) -> Dict[str, Dict[int, int]]:
        return {
            "cube": self._nz(self.cube_ctr),
            "vec0": self._nz(self.vec0_ctr),
            "vec1": self._nz(self.vec1_ctr),
        }

    def totals(self) -> Tuple[int, int]:
        s = self.cube_set + self.vec0_set + self.vec1_set
        w = self.cube_wait + self.vec0_wait + self.vec1_wait
        return s, w

    def balanced(self) -> bool:
        r = self.residual()
        s, w = self.totals()
        return (not r["cube"] and not r["vec0"] and not r["vec1"] and s == w and not self.errors)

    def hang_risk(self) -> str:
        r = self.residual()
        neg = any(v < 0 for d in r.values() for v in d.values())
        pos = any(v > 0 for d in r.values() for v in d.values())
        if neg:
            return "HIGH (negative residual => unmatched wait / potential hang)"
        if pos:
            return "LOW (positive residual => leftover free credits, usually no hang)"
        return "NONE"


def simulate(events: Iterable[Event]) -> BalanceResult:
    result = BalanceResult()
    for i, ev in enumerate(events):
        try:
            core = str(ev["core"]).lower()
            op = str(ev["op"]).lower()
            sync_id = int(ev["id"])
        except (KeyError, TypeError, ValueError) as exc:
            result.errors.append(f"event[{i}] invalid: {ev!r} ({exc})")
            continue
        result.apply(core, op, sync_id)
    return result


# --- Wrapper expanders (optional helpers for building event lists) ---

def expand_c2v_record(flag: int) -> List[Event]:
    return [{"core": "cube", "op": "set", "id": flag}, {"core": "cube", "op": "set", "id": flag + 16}]


def expand_c2v_wait(flag: int) -> List[Event]:
    return [{"core": "vec0", "op": "wait", "id": flag}, {"core": "vec1", "op": "wait", "id": flag}]


def expand_c2v_allocate(flag: int) -> List[Event]:
    return [
        {"core": "cube", "op": "wait", "id": flag + 1},
        {"core": "cube", "op": "wait", "id": flag + 1 + 16},
    ]


def expand_c2v_free(flag: int) -> List[Event]:
    return [{"core": "vec0", "op": "set", "id": flag + 1}, {"core": "vec1", "op": "set", "id": flag + 1}]


def expand_v2c_record(flag: int) -> List[Event]:
    return [{"core": "vec0", "op": "set", "id": flag}, {"core": "vec1", "op": "set", "id": flag}]


def expand_v2c_wait(flag: int) -> List[Event]:
    return [{"core": "cube", "op": "wait", "id": flag}, {"core": "cube", "op": "wait", "id": flag + 16}]


def expand_v2c_allocate(flag: int) -> List[Event]:
    return [{"core": "vec0", "op": "wait", "id": flag + 1}, {"core": "vec1", "op": "wait", "id": flag + 1}]


def expand_v2c_free(flag: int) -> List[Event]:
    return [
        {"core": "cube", "op": "set", "id": flag + 1},
        {"core": "cube", "op": "set", "id": flag + 1 + 16},
    ]


def load_events(path: Optional[str], use_stdin: bool) -> List[Event]:
    if use_stdin:
        text = sys.stdin.read()
    else:
        assert path is not None
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    text = text.strip()
    if not text:
        return []
    if text.startswith("["):
        data = json.loads(text)
        if not isinstance(data, list):
            raise SystemExit("JSON root must be an array of events")
        return data
    # JSONL
    events: List[Event] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"JSONL parse error at line {line_no}: {exc}") from exc
    return events


def format_report(result: BalanceResult) -> str:
    s, w = result.totals()
    ok = result.balanced()
    lines = [
        f"Verdict: {'BALANCED' if ok else 'UNBALANCED'}",
        "",
        "Per-core counts:",
        f"  Cube  set={result.cube_set} wait={result.cube_wait}",
        f"  Vec0  set={result.vec0_set} wait={result.vec0_wait}",
        f"  Vec1  set={result.vec1_set} wait={result.vec1_wait}",
        f"  Σ     set={s} wait={w}  Δ={s - w:+d}",
        "",
        f"Residual: {result.residual()}",
        f"Hang risk: {result.hang_risk()}",
    ]
    if result.errors:
        lines.append("Errors:")
        lines.extend(f"  - {e}" for e in result.errors)
    return "\n".join(lines)


def demo_events() -> List[Event]:
    """Tiny C2V demo: 1 record + 1 free pair, then drain allocate."""
    flag = 0
    ev: List[Event] = []
    ev += expand_c2v_free(flag)  # ctor-like
    ev += expand_c2v_record(flag)
    ev += expand_c2v_wait(flag)
    ev += expand_c2v_free(flag)
    ev += expand_c2v_allocate(flag)  # consume one free
    ev += expand_c2v_allocate(flag)  # drain ctor free
    return ev


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events_file", nargs="?", help="JSON array or JSONL of events")
    parser.add_argument("--stdin", action="store_true", help="Read events from stdin")
    parser.add_argument("--demo", action="store_true", help="Run built-in balanced demo")
    args = parser.parse_args()

    if args.demo:
        events = demo_events()
    elif args.stdin or args.events_file:
        events = load_events(args.events_file, args.stdin)
    else:
        parser.print_help()
        return 2

    result = simulate(events)
    print(format_report(result))
    return 0 if result.balanced() else 1


if __name__ == "__main__":
    sys.exit(main())
