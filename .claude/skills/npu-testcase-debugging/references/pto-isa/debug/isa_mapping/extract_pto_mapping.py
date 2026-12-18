#!/usr/bin/env python3
"""Extract PTO-ISA mappings from A3 and A5 markdown files into a merged CSV."""

import csv
import re
import sys
from collections import OrderedDict
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
A3_MD = SCRIPT_DIR / "pto_isa_a3_mapping.md"
A5_MD = SCRIPT_DIR / "pto_isa_a5_mapping.md"
OUTPUT_CSV = SCRIPT_DIR / "pto_isa_mapping.csv"

SEPARATOR_RE = re.compile(r"^\|[\s\-:|]+\|$")
HEADER_KEYWORDS = {"PTO-ISA", "PTO-ISA ", "A3 ISA", "A5 ISA"}


def parse_md_tables(filepath: Path) -> list[tuple[str, str, str, str]]:
    """Parse all markdown tables and return (pto_isa, isa_instr, cce_intrinsic, pipe) rows.

    Skips header rows, separator rows, and the 'Verified via Dump Logs' section.
    """
    rows = []
    in_dump_log_section = False

    with open(filepath, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()

            if "Verified via Dump Logs" in stripped:
                in_dump_log_section = True
                continue
            if in_dump_log_section:
                continue

            if not stripped.startswith("|"):
                continue
            if SEPARATOR_RE.match(stripped):
                continue

            cells = [c.strip() for c in stripped.split("|")]
            cells = [c for c in cells if c != "" or cells.index(c) not in (0, len(cells) - 1)]
            cells = [c for c in cells if c]

            if len(cells) < 3:
                continue

            pto_isa = cells[0].strip()
            isa_instr = cells[1].strip()
            cce_intrinsic = cells[2].strip()
            pipe = cells[3].strip() if len(cells) > 3 else ""

            if any(kw in pto_isa for kw in HEADER_KEYWORDS):
                continue

            rows.append((pto_isa, isa_instr, cce_intrinsic, pipe))

    return rows


def build_mapping(rows: list[tuple[str, str, str, str]]) -> OrderedDict:
    """Build an ordered dict keyed by PTO-ISA -> (isa_instr, cce_intrinsic, pipe)."""
    mapping = OrderedDict()
    for pto_isa, isa_instr, cce, pipe in rows:
        mapping[pto_isa] = (isa_instr, cce, pipe)
    return mapping


def main():
    a3_rows = parse_md_tables(A3_MD)
    a5_rows = parse_md_tables(A5_MD)

    a3_map = build_mapping(a3_rows)
    a5_map = build_mapping(a5_rows)

    all_keys = list(a3_map.keys())
    for k in a5_map:
        if k not in a3_map:
            all_keys.append(k)

    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "PTO-ISA",
            "A3 ISA Instruction",
            "A3 CCE Intrinsic",
            "A5 ISA Instruction",
            "A5 CCE Intrinsic",
            "Pipe",
        ])

        for key in all_keys:
            a3_isa, a3_cce, a3_pipe = a3_map.get(key, ("", "", ""))
            a5_isa, a5_cce, a5_pipe = a5_map.get(key, ("", "", ""))
            pipe = a5_pipe or a3_pipe
            writer.writerow([key, a3_isa, a3_cce, a5_isa, a5_cce, pipe])

    total = len(all_keys)
    a3_only = sum(1 for k in all_keys if k in a3_map and k not in a5_map)
    a5_only = sum(1 for k in all_keys if k not in a3_map and k in a5_map)
    both = sum(1 for k in all_keys if k in a3_map and k in a5_map)

    print(f"Wrote {OUTPUT_CSV}")
    print(f"  Total rows:  {total}")
    print(f"  A3 & A5:     {both}")
    print(f"  A3 only:     {a3_only}")
    print(f"  A5 only:     {a5_only}")


if __name__ == "__main__":
    main()
