#!/usr/bin/python3
# coding=utf-8
# --------------------------------------------------------------------------------
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# This program is free software, you can redistribute it and/or modify it under the
# terms and conditions of CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance
# with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER
# EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY,
# OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# --------------------------------------------------------------------------------

"""
CANN profiling utility for PTO torch_jit kernels.

Profiling methods that work with ctypes-loaded JIT kernels:
  - profile_with_torch_npu(): Use torch_npu.profiler (recommended)
  - parse_prof_dir(): Parse existing PROF_* directories (from msprof CLI
    on ACL-based binaries or from torch_npu.profiler output)
  - torch.npu.Event timing: Always available for benchmarking

Methods that do NOT work with ctypes-loaded JIT kernels (removed):
  - msprof --application-only --start/--stop (requires aclInit context)
  - msprof <app> wrapping (requires aclInit/GE initialization)
  - msprof op (requires dedicated binary executable)

Usage:
    from jit_profile import (
        profile_with_torch_npu,
        parse_prof_dir,
        query_kernel_time,
        compute_utilization,
        list_kernels,
        print_kernel_summary,
        compare_kernels,
        cleanup_prof_dir,
    )

    # Profile with torch_npu.profiler (recommended for JIT kernels)
    prof_dir = profile_with_torch_npu(
        lambda: flash(q, k, v),
        output_dir="./my_prof_data",
    )

    # Parse and analyze
    result = parse_prof_dir(prof_dir)
    kernel_data = query_kernel_time(result, "runTFA")
    util = compute_utilization(result, "runTFA")
"""

import csv
import glob
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Union

try:
    import pandas as pd

    HAS_PANDAS = True
except ImportError:
    HAS_PANDAS = False

try:
    import numpy as np

    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False


@dataclass
class ProfResult:
    """Parsed msprof profiling result."""

    prof_dir: str
    op_summary: Optional[object] = None
    op_statistic: Optional[object] = None
    task_time: Optional[object] = None
    api_statistic: Optional[object] = None


def _find_prof_dir(output_dir: str) -> Optional[str]:
    """Find the PROF_ directory inside an msprof output directory."""
    candidates = glob.glob(os.path.join(output_dir, "PROF_*"))
    if not candidates:
        candidates = glob.glob(os.path.join(output_dir, "*", "PROF_*"))
    if not candidates:
        return None
    candidates.sort(key=os.path.getmtime, reverse=True)
    return candidates[0]


def _find_csv(prof_dir: str, prefix: str) -> Optional[str]:
    """Find a CSV file by prefix in the mindstudio_profiler_output directory."""
    search_dir = os.path.join(prof_dir, "mindstudio_profiler_output")
    if not os.path.isdir(search_dir):
        return None
    matches = glob.glob(os.path.join(search_dir, f"{prefix}_*.csv"))
    if not matches:
        return None
    matches.sort(key=os.path.getmtime, reverse=True)
    return matches[0]


def _read_csv_to_records(csv_path: str) -> List[Dict[str, str]]:
    """Read a CSV file into a list of dicts (raw strings)."""
    records = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            records.append(dict(row))
    return records


def _records_to_dataframe(records: List[Dict[str, str]]):
    """Convert records to DataFrame if pandas available, else return list of dicts."""
    if HAS_PANDAS:
        return pd.DataFrame(records)
    return records


def _to_float(val) -> float:
    """Safely convert a value to float."""
    try:
        return float(str(val).strip().replace(",", "").replace("\t", ""))
    except (ValueError, TypeError):
        return 0.0


def parse_prof_dir(prof_dir: str) -> ProfResult:
    """
    Parse an msprof PROF_* directory and return structured results.

    Works with PROF data from:
    - torch_npu.profiler output (export_only_prof_dir/*/PROF_*)
    - msprof CLI output on ACL-based binaries (PROF_*/mindstudio_profiler_output/)

    Args:
        prof_dir: Path to the PROF_* directory (or parent containing it).

    Returns:
        ProfResult with DataFrames (if pandas available) or list-of-dicts.
    """
    real_dir = prof_dir
    if not os.path.isdir(os.path.join(real_dir, "mindstudio_profiler_output")):
        found = _find_prof_dir(prof_dir)
        if found:
            real_dir = found

    result = ProfResult(prof_dir=real_dir)

    for attr, prefix in [
        ("op_summary", "op_summary"),
        ("op_statistic", "op_statistic"),
        ("task_time", "task_time"),
        ("api_statistic", "api_statistic"),
    ]:
        csv_path = _find_csv(real_dir, prefix)
        if csv_path and os.path.isfile(csv_path):
            records = _read_csv_to_records(csv_path)
            setattr(result, attr, _records_to_dataframe(records))

    return result


def query_kernel_time(
    prof_result: ProfResult,
    kernel_name: str,
    op_type: Optional[str] = None,
) -> Union[object, List[Dict[str, str]]]:
    """
    Query op_summary for rows matching a kernel name pattern.

    Args:
        prof_result: Parsed profiling result.
        kernel_name: Substring or regex pattern to match Op Name.
        op_type: Optional OP Type filter.

    Returns:
        Filtered DataFrame or list of dicts with matching rows.
    """
    if prof_result.op_summary is None:
        return [] if not HAS_PANDAS else pd.DataFrame()

    if HAS_PANDAS and isinstance(prof_result.op_summary, pd.DataFrame):
        df = prof_result.op_summary
        df.columns = df.columns.str.strip()
        mask = df["Op Name"].str.contains(kernel_name, regex=True, na=False)
        if op_type:
            mask &= df["OP Type"].str.contains(op_type, regex=True, na=False)
        return df[mask]
    else:
        records = prof_result.op_summary
        results = []
        for row in records:
            name = row.get("Op Name", "")
            if kernel_name in name:
                if op_type and op_type not in row.get("OP Type", ""):
                    continue
                results.append(row)
        return results


def compute_utilization(
    prof_result: ProfResult,
    kernel_name: str,
) -> Dict[str, float]:
    """
    Compute utilization metrics for a kernel from op_summary.

    Args:
        prof_result: Parsed profiling result.
        kernel_name: Substring to match the kernel Op Name.

    Returns:
        Dict with keys: aicore_time_us, aiv_time_us, cube_utilization_pct,
        aic_mac_ratio, aiv_vec_ratio, total_cycles, block_num.
    """
    rows = query_kernel_time(prof_result, kernel_name)
    if HAS_PANDAS and isinstance(rows, pd.DataFrame):
        if rows.empty:
            return {}
        row = rows.iloc[0]
        return {
            "aicore_time_us": _to_float(row.get("aicore_time(us)", 0)),
            "aiv_time_us": _to_float(row.get("aiv_time(us)", 0)),
            "cube_utilization_pct": _to_float(row.get("cube_utilization(%)", 0)),
            "aic_mac_ratio": _to_float(row.get("aic_mac_ratio", 0)),
            "aic_mac_time_us": _to_float(row.get("aic_mac_time(us)", 0)),
            "aiv_vec_ratio": _to_float(row.get("aiv_vec_ratio", 0)),
            "total_cycles": _to_float(row.get("aic_total_cycles", 0))
            + _to_float(row.get("aiv_total_cycles", 0)),
            "block_num": _to_float(row.get("Block Num", 0)),
            "task_duration_us": _to_float(row.get("Task Duration(us)", 0)),
        }
    elif isinstance(rows, list) and rows:
        row = rows[0]
        return {
            "aicore_time_us": _to_float(row.get("aicore_time(us)", 0)),
            "aiv_time_us": _to_float(row.get("aiv_time(us)", 0)),
            "cube_utilization_pct": _to_float(row.get("cube_utilization(%)", 0)),
            "aic_mac_ratio": _to_float(row.get("aic_mac_ratio", 0)),
            "aic_mac_time_us": _to_float(row.get("aic_mac_time(us)", 0)),
            "aiv_vec_ratio": _to_float(row.get("aiv_vec_ratio", 0)),
            "total_cycles": _to_float(row.get("aic_total_cycles", 0))
            + _to_float(row.get("aiv_total_cycles", 0)),
            "block_num": _to_float(row.get("Block Num", 0)),
            "task_duration_us": _to_float(row.get("Task Duration(us)", 0)),
        }
    return {}


def list_kernels(prof_result: ProfResult) -> Union[object, List[Dict[str, str]]]:
    """
    List all unique kernels from op_statistic with timing statistics.

    Returns:
        DataFrame or list of dicts with columns: OP Type, Core Type, Count,
        Total Time(us), Min Time(us), Avg Time(us), Max Time(us), Ratio(%).
    """
    if prof_result.op_statistic is None:
        return [] if not HAS_PANDAS else pd.DataFrame()
    return prof_result.op_statistic


def profile_with_torch_npu(
    func: Callable,
    output_dir: str = "./prof_data",
    warmup: int = 3,
    repeat: int = 10,
    aic_metrics: str = "PipeUtilization",
    profiler_level: str = "Level1",
) -> str:
    """
    Profile a Python function using torch_npu.profiler.

    This is the **recommended** way to profile JIT-compiled PTO kernels.
    It integrates with torch_npu's profiling infrastructure and works with
    ctypes-loaded .so kernels, unlike msprof CLI wrapping which requires
    aclInit context.

    Profiling data is written as raw PROF_* files. To get processed CSVs,
    run ``msprof --export`` on the output directory, or use parse_prof_dir()
    if mindstudio_profiler_output CSVs already exist.

    Args:
        func: Python callable to profile (should launch NPU kernels).
        output_dir: Directory for profiling output (unused by torch_npu.profiler
            but kept for API compatibility).
        warmup: Number of warmup iterations (not profiled).
        repeat: Number of profiled iterations.
        aic_metrics: AI Core metrics. One of: "PipeUtilization",
            "ArithmeticUtilization", "Memory", "MemoryL0", "MemoryUB",
            "L2Cache", "ResourceConflictRatio".
        profiler_level: Detail level. One of: "Level0", "Level1", "Level2".

    Returns:
        Path to the PROF_* directory containing profiling results.
    """
    import torch
    import torch_npu
    from torch_npu.profiler import (
        profile as npu_profile,
        ProfilerActivity,
        experimental_config,
        ProfilerLevel,
        AiCMetrics,
    )

    aic_metrics_map = {
        "PipeUtilization": AiCMetrics.PipeUtilization,
        "ArithmeticUtilization": AiCMetrics.ArithmeticUtilization,
        "Memory": AiCMetrics.Memory,
        "MemoryL0": AiCMetrics.MemoryL0,
        "MemoryUB": AiCMetrics.MemoryUB,
        "L2Cache": AiCMetrics.L2Cache,
        "ResourceConflictRatio": AiCMetrics.ResourceConflictRatio,
    }
    level_map = {
        "Level0": ProfilerLevel.Level0,
        "Level1": ProfilerLevel.Level1,
        "Level2": ProfilerLevel.Level2,
    }

    exp_config = experimental_config._ExperimentalConfig(
        profiler_level=level_map.get(profiler_level, ProfilerLevel.Level1),
        aic_metrics=aic_metrics_map.get(aic_metrics, AiCMetrics.PipeUtilization),
        export_type=["text"],
    )

    # Warmup
    for _ in range(warmup):
        func()
    torch.npu.synchronize()

    # Profiling
    with npu_profile(
        activities=[ProfilerActivity.CPU, ProfilerActivity.NPU],
        record_shapes=True,
        with_stack=True,
        experimental_config=exp_config,
    ):
        for _ in range(repeat):
            func()
        torch.npu.synchronize()

    # Find the output PROF directory
    # torch_npu.profiler writes to: ./export_only_prof_dir/<host>_<pid>_<ts>_ascend_pt/PROF_*/
    for search_dir in [output_dir, "."]:
        candidates = sorted(glob.glob(os.path.join(search_dir, "export_only_prof_dir", "*", "PROF_*")))
        if candidates:
            return candidates[-1]
        candidates = sorted(glob.glob(os.path.join(search_dir, "PROF_*")))
        if candidates:
            return candidates[-1]

    raise FileNotFoundError(
        f"No PROF_* directory found after profiling. "
        f"Searched: {output_dir} and current directory. "
        f"torch_npu.profiler may have written output elsewhere."
    )


def profile_via_env_wrap(
    script_cmd: Union[str, List[str]],
    output_dir: str = "./prof_data",
    extra_args: Optional[List[str]] = None,
) -> str:
    """
    Profile a Python script by wrapping it with msprof.

    This works with ctypes-loaded JIT kernels. The correct msprof syntax is:

        msprof --output=<dir> --application="python3 script.py"

    The ``--application`` flag takes the full command as a single string.
    Using ``-- python3 script.py`` (separate arguments after ``--``) does NOT work
    with ctypes-loaded JIT kernels due to aclInit context issues.

    Args:
        script_cmd: Command as a single string (e.g., "python3 script.py")
            or a list (e.g., ["python3", "script.py"]). If a list, it will
            be joined into a single string for the ``--application`` flag.
        output_dir: Directory for msprof output.
        extra_args: Additional msprof CLI arguments.

    Returns:
        Path to the PROF_* directory containing profiling results.
    """
    if isinstance(script_cmd, list):
        app_cmd = " ".join(script_cmd)
    else:
        app_cmd = script_cmd

    cmd = ["msprof", f"--output={output_dir}"]
    if extra_args:
        cmd.extend(extra_args)
    cmd.extend(["--application", app_cmd])

    subprocess.run(cmd, check=True)

    prof_dir = _find_prof_dir(output_dir)
    if prof_dir is None:
        raise FileNotFoundError(
            f"No PROF_* directory found in {output_dir}. "
            f"msprof may have failed. Check that the script executed correctly."
        )
    return prof_dir


def cleanup_prof_dir(prof_dir: str) -> None:
    """
    Remove a profiling output directory tree.

    For torch_npu.profiler, this removes the entire export_only_prof_dir.

    Args:
        prof_dir: Path to the PROF_* directory or its parent.
    """
    # If prof_dir is inside an export_only_prof_dir tree, remove the parent
    parts = prof_dir.split(os.sep)
    for i, part in enumerate(parts):
        if part == "export_only_prof_dir":
            parent = os.sep.join(parts[: i + 2])
            if os.path.isdir(parent):
                shutil.rmtree(parent, ignore_errors=True)
                return
    if os.path.isdir(prof_dir):
        shutil.rmtree(prof_dir, ignore_errors=True)


def print_kernel_summary(prof_result: ProfResult, kernel_pattern: str = "") -> None:
    """
    Print a human-readable summary of profiling results.

    Args:
        prof_result: Parsed profiling result.
        kernel_pattern: If provided, filter to kernels matching this pattern.
    """
    print("=" * 70)
    print("msprof Kernel Profiling Summary")
    print("=" * 70)

    if kernel_pattern:
        print(f"\nFiltered by kernel pattern: '{kernel_pattern}'")
        rows = query_kernel_time(prof_result, kernel_pattern)
        if HAS_PANDAS and isinstance(rows, pd.DataFrame):
            cols = [
                "Op Name", "OP Type", "Task Type", "Task Duration(us)",
                "aicore_time(us)", "aiv_time(us)", "Block Num",
                "cube_utilization(%)",
            ]
            available_cols = [c for c in cols if c in rows.columns]
            print(rows[available_cols].to_string(index=False))
        elif isinstance(rows, list):
            for row in rows:
                name = row.get("Op Name", "?")
                dur = row.get("Task Duration(us)", "?")
                aic = row.get("aicore_time(us)", "?")
                aiv = row.get("aiv_time(us)", "?")
                cube = row.get("cube_utilization(%)", "?")
                print(f"  {name}: dur={dur}us aic={aic}us aiv={aiv}us cube={cube}%")

    if prof_result.op_statistic is not None:
        print("\n" + "-" * 70)
        print("Op Statistics (aggregated by type):")
        print("-" * 70)
        if HAS_PANDAS and isinstance(prof_result.op_statistic, pd.DataFrame):
            print(prof_result.op_statistic.to_string(index=False))
        elif isinstance(prof_result.op_statistic, list):
            for row in prof_result.op_statistic:
                op_type = row.get("OP Type", "?")
                count = row.get("Count", "?")
                total = row.get("Total Time(us)", "?")
                avg = row.get("Avg Time(us)", "?")
                ratio = row.get("Ratio(%)", "?")
                print(f"  {op_type}: count={count} total={total}us avg={avg}us ratio={ratio}%")

    print("=" * 70)


def compare_kernels(
    prof_result: ProfResult,
    kernel_names: List[str],
) -> None:
    """
    Compare utilization metrics across multiple kernels.

    Args:
        prof_result: Parsed profiling result.
        kernel_names: List of kernel name substrings to compare.
    """
    print("\nKernel Comparison:")
    print("-" * 80)
    print(f"{'Kernel':<35} {'AICore(us)':>12} {'AIV(us)':>10} {'Cube%':>8} {'MAC%':>8}")
    print("-" * 80)
    for name in kernel_names:
        util = compute_utilization(prof_result, name)
        if util:
            print(
                f"{name:<35} {util['aicore_time_us']:>12.1f} "
                f"{util['aiv_time_us']:>10.1f} "
                f"{util['cube_utilization_pct']:>8.1f} "
                f"{util.get('aic_mac_ratio', 0):>8.2f}"
            )
        else:
            print(f"{name:<35} {'N/A':>12} {'N/A':>10} {'N/A':>8} {'N/A':>8}")
    print("-" * 80)