#!/usr/bin/env python3
"""
Check memory overwrite issues for MOV_UB_TO_L1 (and other DMA) instructions
in simulator dump files. Detects addresses written multiple times, reports
overwrite patterns, timing, and cross-references with read logs to determine
if overwritten data was consumed before being overwritten.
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


def parse_wr_log(wr_log_file: str, target_instr: str = None) -> dict:
    """Parse a write log dump file.

    Args:
        wr_log_file: Path to wr_log.dump file.
        target_instr: Optional instruction name filter (e.g. 'MOV_UB_TO_L1').
            If None, all instructions are parsed.

    Returns:
        Dict mapping address -> list of (instr_num, instr_id, instr_name, data).
    """
    all_writes: dict[int, list[tuple[int, int, str, int]]] = {}
    instr_num = 0
    instr_id = None
    instr_name = None

    with open(wr_log_file, "r") as f:
        in_section = False
        for line in f:
            m = re.search(
                r"\[info\]\s*\[\d+\]\s+(\w+),\s*pc:\s*0x[0-9a-fA-F]+,\s*id:\s*(\d+)",
                line,
            )
            if m:
                instr_name = m.group(1)
                instr_id = int(m.group(2))
                instr_num += 1
                in_section = target_instr is None or instr_name == target_instr
                continue

            if in_section:
                pairs = parse_address_data(line)
                if pairs:
                    for addr, data in pairs:
                        if addr not in all_writes:
                            all_writes[addr] = []
                        all_writes[addr].append(
                            (instr_num, instr_id, instr_name, data)
                        )
                elif line.strip() and not line.strip().startswith("Address"):
                    in_section = False

    return all_writes, instr_num


def parse_rd_log(rd_log_file: str) -> dict:
    """Parse a read log dump file.

    Returns:
        Dict mapping address -> list of (instr_num, instr_id, instr_name, data).
    """
    all_reads: dict[int, list[tuple[int, int, str, int]]] = {}
    instr_num = 0

    with open(rd_log_file, "r") as f:
        in_section = False
        instr_name = None
        instr_id = None
        for line in f:
            m = re.search(
                r"\[info\]\s*\[\d+\]\s+(\w+),\s*pc:\s*0x[0-9a-fA-F]+,\s*id:\s*(\d+)",
                line,
            )
            if m:
                instr_name = m.group(1)
                instr_id = int(m.group(2))
                instr_num += 1
                in_section = True
                continue

            if in_section:
                pairs = parse_address_data(line)
                if pairs:
                    for addr, data in pairs:
                        if addr not in all_reads:
                            all_reads[addr] = []
                        all_reads[addr].append(
                            (instr_num, instr_id, instr_name, data)
                        )
                elif line.strip() and not line.strip().startswith("Address"):
                    in_section = False

    return all_reads


def find_overwrites(all_writes: dict) -> dict:
    """Find addresses that are written multiple times.

    Returns dict mapping addr -> list of write records, only for addresses
    with >1 writes.
    """
    return {addr: writes for addr, writes in all_writes.items() if len(writes) > 1}


def find_data_changes(overwrites: dict) -> dict:
    """Find overwrites where the data value actually changed."""
    return {
        addr: writes
        for addr, writes in overwrites.items()
        if len(set(d for _, _, _, d in writes)) > 1
    }


def check_consumed_before_overwrite(
    overwrites: dict, all_reads: dict
) -> dict:
    """For each overwritten address, check if data was read between first and
    second write.

    Returns dict with:
        - 'consumed': addresses where first-write data was read before overwrite
        - 'not_consumed': addresses where first-write data was NOT read before overwrite
        - 'no_read_log': addresses with no read log at all
    """
    consumed = {}
    not_consumed = {}
    no_read_log = {}

    for addr, writes in overwrites.items():
        first_write_instr = writes[0][0]
        second_write_instr = writes[1][0]

        if addr not in all_reads:
            no_read_log[addr] = writes
            continue

        reads = all_reads[addr]
        reads_between = [
            r for r in reads if first_write_instr < r[0] < second_write_instr
        ]

        if reads_between:
            consumed[addr] = writes
        else:
            not_consumed[addr] = writes

    return {"consumed": consumed, "not_consumed": not_consumed, "no_read_log": no_read_log}


def report_overwrites(
    all_writes: dict,
    overwrites: dict,
    data_changes: dict,
    total_instr: int,
    rd_log_file: str = None,
):
    """Print a comprehensive overwrite analysis report."""
    print("=" * 60)
    print("MEMORY OVERWRITE ANALYSIS REPORT")
    print("=" * 60)
    print()
    print(f"Total instructions parsed: {total_instr}")
    print(f"Total unique addresses written: {len(all_writes)}")
    print(
        f"Addresses with multiple writes (potential overwrite): {len(overwrites)}"
    )
    print(f"Addresses overwritten with DIFFERENT data: {len(data_changes)}")
    print()

    if not overwrites:
        print("No overwrite issues detected.")
        return

    # Instruction IDs involved in overwrites
    first_ids = set(w[0][1] for w in overwrites.values())
    second_ids = set(w[1][1] for w in overwrites.values())
    first_names = set(w[0][2] for w in overwrites.values())
    second_names = set(w[1][2] for w in overwrites.values())

    print(f"First-write instruction IDs: {sorted(first_ids)}")
    print(f"First-write instruction names: {sorted(first_names)}")
    print(f"Overwrite instruction IDs: {sorted(second_ids)}")
    print(f"Overwrite instruction names: {sorted(second_names)}")
    print()

    # Timing
    first_instr_range = (
        min(w[0][0] for w in overwrites.values()),
        max(w[0][0] for w in overwrites.values()),
    )
    second_instr_range = (
        min(w[1][0] for w in overwrites.values()),
        max(w[1][0] for w in overwrites.values()),
    )
    print(f"First-write instr range: #{first_instr_range[0]} - #{first_instr_range[1]}")
    print(f"Overwrite instr range: #{second_instr_range[0]} - #{second_instr_range[1]}")
    print()

    # Check if all overwrites are zero
    all_zero = all(w[1][3] == 0 for w in overwrites.values())
    print(f"All second writes are zero: {all_zero}")
    print()

    # Overwritten address range
    ow_addrs = sorted(overwrites.keys())
    print(f"Overwritten address range: 0x{ow_addrs[0]:08x} - 0x{ow_addrs[-1]:08x}")
    print(
        f"Overwritten region size: {(ow_addrs[-1] - ow_addrs[0] + 4)} bytes "
        f"= {(ow_addrs[-1] - ow_addrs[0] + 4) / 1024:.1f} KiB"
    )
    print()

    # Per-region analysis
    sorted_data = sorted(all_writes.items())
    regions = []
    cur = [(sorted_data[0][0], sorted_data[0][1])]
    exp = sorted_data[0][0] + 4
    for addr, writes in sorted_data[1:]:
        if addr == exp:
            cur.append((addr, writes))
            exp = addr + 4
        else:
            regions.append(cur)
            cur = [(addr, writes)]
            exp = addr + 4
    regions.append(cur)

    print("=== Contiguous regions ===")
    for r in regions:
        start = r[0][0]
        end = r[-1][0]
        n = len(r)
        n_ow = sum(1 for _, w in r if len(w) > 1)
        ow_start = ow_end = None
        for addr, w in r:
            if len(w) > 1:
                if ow_start is None:
                    ow_start = addr
                ow_end = addr
        print(f"  0x{start:08x} - 0x{end:08x}: {n} entries, {n_ow} overwritten")
        if n_ow > 0:
            ow_offset = ow_start - start
            ow_len = ow_end - ow_start + 4
            region_len = end - start + 4
            print(
                f"    overwrite sub-range: 0x{ow_start:08x} - 0x{ow_end:08x} "
                f"(offset +{ow_offset}B, region={region_len}B, ow={ow_len}B)"
            )
    print()

    # Sample overwrite details
    print("=== Overwrite sample (first 20) ===")
    sorted_overwrites = sorted(overwrites.items(), key=lambda x: x[0])
    for i, (addr, writes) in enumerate(sorted_overwrites[:20]):
        first = writes[0]
        second = writes[1]
        print(
            f"  0x{addr:08x}: #{first[0]} id={first[1]} {first[2]}=0x{first[3]:08x} "
            f"-> #{second[0]} id={second[1]} {second[2]}=0x{second[3]:08x}"
        )
    if len(sorted_overwrites) > 20:
        print(f"  ... and {len(sorted_overwrites) - 20} more")
    print()

    # Cross-reference with read log
    if rd_log_file and Path(rd_log_file).exists():
        print("=== Cross-reference with read log ===")
        all_reads = parse_rd_log(rd_log_file)
        result = check_consumed_before_overwrite(overwrites, all_reads)
        print(f"  Addresses CONSUMED before overwrite: {len(result['consumed'])}")
        print(f"  Addresses NOT consumed before overwrite: {len(result['not_consumed'])}")
        print(f"  Addresses with no read log: {len(result['no_read_log'])}")
        print()

        if result["not_consumed"]:
            print("  ** BUG: Data overwritten before being consumed! **")
            print("  Not-consumed addresses (first 20):")
            for i, (addr, writes) in enumerate(
                sorted(result["not_consumed"].items())[:20]
            ):
                print(
                    f"    0x{addr:08x}: first=#{writes[0][0]}, "
                    f"overwrite=#{writes[1][0]}, data=0x{writes[0][3]:08x}->0x{writes[1][3]:08x}"
                )
        elif result["consumed"]:
            print("  All overwritten data was consumed before overwrite (likely intentional)")
        print()
    else:
        if rd_log_file:
            print(f"Read log not found: {rd_log_file}")
        print("Tip: Provide --rd_log to check if overwritten data was consumed")
        print()


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <wr_log_file> [--instr INSTR_NAME] [--rd_log RD_LOG_FILE]")
        print("  wr_log_file:    Path to the write log dump (e.g. core0.cubecore0.l1.wr_log.dump)")
        print("  --instr:        Target instruction name (default: MOV_UB_TO_L1)")
        print("  --rd_log:       Path to corresponding read log for cross-reference")
        sys.exit(1)

    wr_log_file = sys.argv[1]
    target_instr = "MOV_UB_TO_L1"
    rd_log_file = None

    i = 2
    while i < len(sys.argv):
        if sys.argv[i] == "--instr" and i + 1 < len(sys.argv):
            target_instr = sys.argv[i + 1]
            i += 2
        elif sys.argv[i] == "--rd_log" and i + 1 < len(sys.argv):
            rd_log_file = sys.argv[i + 1]
            i += 2
        else:
            i += 1

    all_writes, total_instr = parse_wr_log(wr_log_file, target_instr)
    overwrites = find_overwrites(all_writes)
    data_changes = find_data_changes(overwrites)

    report_overwrites(all_writes, overwrites, data_changes, total_instr, rd_log_file)


if __name__ == "__main__":
    main()