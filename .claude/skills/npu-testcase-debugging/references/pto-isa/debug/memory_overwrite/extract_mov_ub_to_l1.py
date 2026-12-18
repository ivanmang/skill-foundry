#!/usr/bin/env python3
"""
Extract MOV_UB_TO_L1 instruction data from dump files and save to a single binary file.
Data from contiguous address ranges is concatenated sequentially without zero-padding gaps.
"""

import re
import sys
from pathlib import Path


def parse_address_data(line: str) -> list[tuple[int, int]]:
    results = []
    pattern = r"Address ([0-9a-fA-F]+)\s*=\s*\[([0-9a-fA-F]+)\]"
    for match in re.finditer(pattern, line):
        addr = int(match.group(1), 16)
        data = int(match.group(2), 16)
        results.append((addr, data))
    return results


def extract_mov_ub_to_l1_data(input_file: str, output_file: str = None):
    all_data: dict[int, int] = {}

    with open(input_file, "r") as f:
        in_mov_section = False
        for line in f:
            if "MOV_UB_TO_L1" in line:
                in_mov_section = True
                continue

            if in_mov_section:
                pairs = parse_address_data(line)
                if pairs:
                    for addr, data in pairs:
                        all_data[addr] = data
                elif line.strip() and not line.strip().startswith("Address"):
                    in_mov_section = False

    if not all_data:
        print("No MOV_UB_TO_L1 data found.")
        return

    sorted_data = sorted(all_data.items(), key=lambda x: x[0])

    contiguous_regions: list[list[tuple[int, int]]] = []
    current_region: list[tuple[int, int]] = []
    expected_addr = None

    for addr, data in sorted_data:
        if expected_addr is None:
            current_region = [(addr, data)]
            expected_addr = addr + 4
        elif addr == expected_addr:
            current_region.append((addr, data))
            expected_addr = addr + 4
        else:
            if current_region:
                contiguous_regions.append(current_region)
            current_region = [(addr, data)]
            expected_addr = addr + 4

    if current_region:
        contiguous_regions.append(current_region)

    if output_file is None:
        input_stem = Path(input_file).stem
        output_file = f"{input_stem}_mov_ub_to_l1.bin"

    with open(output_file, "wb") as f:
        for region in contiguous_regions:
            for addr, data in region:
                f.write(data.to_bytes(4, byteorder="little"))

    total_entries = len(all_data)
    min_addr = sorted_data[0][0]
    max_addr = sorted_data[-1][0]
    print(
        f"Created {output_file}: {total_entries * 4} bytes, "
        f"{total_entries} entries in {len(contiguous_regions)} contiguous regions, "
        f"address 0x{min_addr:08x} - 0x{max_addr:08x}"
    )


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <input_file> [output_file]")
        print("  input_file:  Path to the dump file containing MOV_UB_TO_L1 instructions")
        print("  output_file: Optional output binary file path (default: <input_stem>_mov_ub_to_l1.bin)")
        sys.exit(1)

    input_file = sys.argv[1]
    output_file = sys.argv[2] if len(sys.argv) > 2 else None

    extract_mov_ub_to_l1_data(input_file, output_file)


if __name__ == "__main__":
    main()