#!/usr/bin/env python3
"""
Auto-update skill docs after a regression run.

Updates:
  1. vmi-performance-final-report.md — copy the latest regression report here (the "live" report)
  2. SKILL.md — update the reference docs section to point to the latest report + date
  3. INDEX.md — update the VMI Performance Analysis row with latest stats
  4. regression-skill.md — update the "latest report" pointer + last-run date

Usage: python3 update_skills.py <report.md> <results_dir>
"""
import sys, os, re, shutil
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1] / "vmi-performance-analysis"
PTO_AS_DIR = Path(__file__).resolve().parents[1]

def extract_stats(report_path):
    """Extract key stats from the report for updating INDEX/SKILL."""
    txt = Path(report_path).read_text()
    stats = {"date": datetime.now().strftime("%Y-%m-%d")}
    # cases
    m = re.search(r'\*\*(\d+) cases\*\*', txt)
    if m: stats["cases"] = m.group(1)
    # kernels
    m = re.search(r'(\d+) kernels', txt)
    if m: stats["kernels"] = m.group(1)
    # memory-bound %
    m = re.search(r'\*\*(\d+)%.*memory-bound', txt)
    if m: stats["mem_pct"] = m.group(1)
    # bound distribution
    for bound in ["MEM-L", "LNEXP", "CMP", "MEM-S", "SLIDE"]:
        m = re.search(rf'\*\*{bound}\*\*\s*\|\s*(\d+)', txt)
        if m: stats[f"n_{bound}"] = m.group(1)
    return stats

def update_final_report(report_path):
    """Copy the latest regression report to the canonical 'live' report location."""
    dest = SKILL_DIR / "vmi-performance-final-report.md"
    shutil.copy2(report_path, dest)
    return dest

def update_skill_md(stats):
    """Update SKILL.md's reference section + regression pointer."""
    path = SKILL_DIR / "SKILL.md"
    txt = path.read_text()
    # Update the regression pointer block at the top
    old_block = re.search(r'> \*\*Regular regression\*\*:.*?vmi-performance-final-report\.md\)\.', txt, re.DOTALL)
    if old_block:
        new_block = (f"> **Regular regression** ({stats['date']}): {stats.get('cases','?')} cases, "
                     f"{stats.get('kernels','?')} kernels, {stats.get('mem_pct','?')}% memory-bound. "
                     f"Run `./run_regression.sh [--grid]` from `shape-sweep/`. "
                     f"Latest report: [`vmi-performance-final-report.md`](vmi-performance-final-report.md).")
        txt = txt[:old_block.start()] + new_block + txt[old_block.end():]
    # Update the 0727 reference to point to the latest report instead
    txt = txt.replace(
        "| [performance_analysis_0727.md](performance_analysis_0727.md) | Example batch analysis output (35 kernels, 2026-07-28) |",
        f"| [vmi-performance-final-report.md](vmi-performance-final-report.md) | **Latest regression report** ({stats['date']}): {stats.get('cases','?')} cases, {stats.get('kernels','?')} kernels, shape variation + bound classification |"
    )
    # Update the worked-example reference
    txt = txt.replace(
        "See [performance_analysis_0727.md](performance_analysis_0727.md) for a complete",
        f"See [vmi-performance-final-report.md](vmi-performance-final-report.md) for a complete"
    )
    path.write_text(txt)
    return path

def update_index_md(stats):
    """Update INDEX.md's VMI Performance Analysis row."""
    path = PTO_AS_DIR / "INDEX.md"
    if not path.exists(): return None
    txt = path.read_text()
    old_row = re.search(r'\| \[VMI Performance Analysis\][^\n]*', txt)
    if old_row:
        new_row = (f"| [VMI Performance Analysis](vmi-performance-analysis/SKILL.md) | "
                   f"**DSL vs CCE performance** | Regression: {stats.get('cases','?')} cases, "
                   f"{stats.get('kernels','?')} kernels, {stats.get('mem_pct','?')}% memory-bound "
                   f"({stats['date']}); shape variation + bound classification + IPC/EPC. "
                   f"See [`regression-skill.md`](vmi-performance-analysis/regression-skill.md) for the 2-host workflow |")
        txt = txt[:old_row.start()] + new_row + txt[old_row.end():]
        path.write_text(txt)
    return path

def update_regression_skill(stats):
    """Update regression-skill.md's latest-report pointer."""
    path = SKILL_DIR / "regression-skill.md"
    txt = path.read_text()
    # Update the output section
    old = re.search(r'```\nresults/.*?```', txt, re.DOTALL)
    if old:
        new = (f"```\nresults/\n  regression-report-<timestamp>.md   # latest ({stats['date']})\n"
               f"  regression-report-<prev>.md          # previous (for diff)\n"
               f"vmi-performance-final-report.md       # canonical 'live' report (auto-copied)\n```")
        txt = txt[:old.start()] + new + txt[old.end():]
    path.write_text(txt)
    return path

def main():
    if len(sys.argv) < 2:
        print("usage: update_skills.py <report.md>")
        sys.exit(1)
    report = sys.argv[1]
    if not os.path.exists(report):
        print(f"ERROR: report not found: {report}")
        sys.exit(1)
    
    stats = extract_stats(report)
    print(f"Stats: {stats}")
    
    updates = []
    # 1. Copy report to canonical location
    dest = update_final_report(report)
    updates.append(f"  ✓ {dest.name} (copied from {os.path.basename(report)})")
    
    # 2. Update SKILL.md
    p = update_skill_md(stats)
    if p: updates.append(f"  ✓ {p.name} (regression pointer + reference docs updated)")
    
    # 3. Update INDEX.md
    p = update_index_md(stats)
    if p: updates.append(f"  ✓ {p.name} (VMI row updated with latest stats)")
    
    # 4. Update regression-skill.md
    p = update_regression_skill(stats)
    if p: updates.append(f"  ✓ {p.name} (latest-report pointer updated)")
    
    print(f"\nSkills updated ({stats['date']}):")
    for u in updates: print(u)
    print(f"\nLatest report: {dest}")
    print(f"Stats: {stats.get('cases','?')} cases, {stats.get('kernels','?')} kernels, {stats.get('mem_pct','?')}% memory-bound")

if __name__ == "__main__":
    main()
