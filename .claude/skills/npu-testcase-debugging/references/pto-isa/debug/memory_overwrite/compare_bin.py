#!/usr/bin/env python3
"""Compare two binary files and report differences by index/offset."""

import sys


def compare_bin(file1: str, file2: str):
    with open(file1, "rb") as f1, open(file2, "rb") as f2:
        data1 = f1.read()
        data2 = f2.read()

    if len(data1) != len(data2):
        print(f"Size differs: {file1}={len(data1)} bytes, {file2}={len(data2)} bytes")

    diffs = []
    min_len = min(len(data1), len(data2))
    for i in range(min_len):
        if data1[i] != data2[i]:
            diffs.append((i, data1[i], data2[i]))

    if not diffs and len(data1) == len(data2):
        print("Files are identical.")
        return

    if not diffs:
        print(f"Content identical for first {min_len} bytes, but sizes differ.")
        return

    print(f"Found {len(diffs)} different bytes:")
    for offset, b1, b2 in diffs:
        print(f"  offset 0x{offset:08x} ({offset}): {file1}=0x{b1:02x}, {file2}=0x{b2:02x}")


def main():
    if len(sys.argv) < 3:
        print(f"Usage: {sys.argv[0]} <file1.bin> <file2.bin>")
        sys.exit(1)
    compare_bin(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    main()