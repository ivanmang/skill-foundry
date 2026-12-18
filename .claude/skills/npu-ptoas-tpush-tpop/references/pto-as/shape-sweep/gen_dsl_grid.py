#!/usr/bin/env python3
"""
Generate DSL grid cases for ALL kernels following the holistic shape rules:
  cols: {VL/2, VL, 2VL, 4VL}  (R1 sub-vector, R2 full, R3 multi-vector x2)
  rows: {8, 16}
= 8 cases per kernel per dtype.

DSL handles cols>VL natively (VMI tiles internally — verified), so no kernel
edits needed: just template-substitute ROWS/COLS into each kernel's case1 .py.

Usage:
    python3 gen_dsl_grid.py [--dry-run]   # lists what it would generate
    python3 gen_dsl_grid.py               # writes grid cases into dsl/*/
"""
import os, re, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from theory_predict import VF_LEN, DTYPE_VLKEY

DSL_ROOT = Path(os.environ.get("DSL_ROOT", str(Path.home() / "pto-vmi" / "dsl")))
VL = VF_LEN  # use the canonical VL mapping from theory_predict

def detect_dtype(case_py_text):
    """Detect the load-lane dtype from a case file to determine VL."""
    for dt in ("float","half","bf16","uint32","uint8","int16","int8","int32"):
        if dt in case_py_text: return dt
    return "float"

def gen_grid_cases(kernel_dir):
    """Generate grid cases for one kernel from its first case .py template.
    Full 8-shape grid (cols {VL/2,VL,2VL,4VL} x rows {8,16}) for vload-based
    kernels (VMI tiles cols>VL). For raw-vlds kernels, cols>VL would fail →
    only generate cols {VL/2,VL} x rows {8,16} (4 shapes, rules 1,2,4)."""
    case_files = sorted([f for f in kernel_dir.glob("*.py")
                         if not f.name.startswith("_") and "sweep" not in f.name.lower()
                         and "grid" not in f.name.lower()])
    if not case_files: return []
    tpl = case_files[0].read_text()
    dt = detect_dtype(tpl)
    vl = VL.get(dt, 64)
    # cols>VL only works if the DSL case uses vload(size=COLS) (VMI tiles)
    supports_col_gt_vl = bool(re.search(r"vmi\.vload\(.*size=", tpl))
    cols_grid = [vl//2, vl, 2*vl, 4*vl] if supports_col_gt_vl else [vl//2, vl]
    rows_grid = [8, 16]
    generated = []
    for r in rows_grid:
        for c in cols_grid:
            # substitute ROWS/COLS/N constants
            text = tpl
            text = re.sub(r"^ROWS\s*=\s*\d+", f"ROWS = {r}", text, flags=re.M)
            text = re.sub(r"^COLS\s*=\s*\d+", f"COLS = {c}", text, flags=re.M)
            text = re.sub(r"^N\s*=\s*.*", f"N = ROWS * COLS", text, flags=re.M)
            # unique jit name per grid case
            orig = re.search(r'name="([^"]+)"', text)
            if orig:
                old = orig.group(1)
                new = f"{old}_grid_R{r}_C{c}"
                text = text.replace(old, new)
            fname = f"{kernel_dir.name}_grid_R{r}_C{c}.py"
            out = kernel_dir / fname
            if "--dry-run" not in sys.argv:
                out.write_text(text)
            generated.append((kernel_dir.name, r, c, dt, vl, fname))
    return generated

if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    kernels = sorted([d for d in DSL_ROOT.iterdir() if d.is_dir() and not d.name.startswith(".")])
    total = 0
    by_dt = {}
    for kd in kernels:
        cases = gen_grid_cases(kd)
        for k,r,c,dt,vl,fname in cases:
            total += 1
            by_dt.setdefault(dt, 0)
            by_dt[dt] += 1
    print(f"{'DRY RUN: ' if dry else ''}Generated {total} grid cases across {len(kernels)} kernels")
    for dt, cnt in sorted(by_dt.items()):
        print(f"  {dt} (VL={VL.get(dt,64)}): {cnt} cases ({cnt//8} kernels × 8 shapes)")
    if not dry:
        print("Grid cases written into dsl/*/  (ready for sweep)")
