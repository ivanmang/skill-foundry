#!/usr/bin/env python3
"""run_state.py — combined full-run state on ecs, consumed by /run/status.

Outputs one JSON: {locked, lock_info, snapshot:{phase,detail,progress,timestamp},
daily:{running,status,commit,done_kernels,mtime}}. Uses /proc/<pid> so a root-owned
pid can't be mistaken for dead (unlike kill -0 which EPERMs on other users' pids).
"""
import json
import os
import re
import subprocess

H = os.path.expanduser("~")
LOGS = os.path.join(H, "pto-vmi", "logs")


def _baseline_ptoas_version():
    """Installed ptoas-vmi version in the daily-refresh venv (single source of
    truth for what the baseline actually runs)."""
    try:
        r = subprocess.run(
            [os.path.join(H, ".venv-ptoas312", "bin", "python3"), "-c",
             "import importlib.metadata as m\n"
             "for n in ('ptoas-vmi','ptoas','pto_as'):\n"
             " try:\n  print(m.version(n)); break\n"
             " except Exception: pass"],
            capture_output=True, text=True, timeout=15)
        return (r.stdout or "").strip()
    except Exception:
        return ""

locked = False
lock_info = ""
lock_dir = os.path.join(LOGS, "full_run.lock")
if os.path.isdir(lock_dir):
    try:
        pid = open(os.path.join(lock_dir, "pid")).read().strip()
        if pid and os.path.exists("/proc/%s" % pid):
            locked = True
            lock_info = open(os.path.join(lock_dir, "info")).read().strip().replace("\n", " ")
    except Exception:
        pass

snapshot = {}
try:
    snapshot = json.load(open(os.path.join(LOGS, "sim_progress.json")))
except Exception:
    pass

daily = {}
try:
    running = subprocess.run(["pgrep", "-f", "daily_refresh[.]sh"],
                             capture_output=True).returncode == 0
    done = 0
    pk = os.path.join(LOGS, "per_kernel.tsv")
    if os.path.exists(pk):
        done = sum(1 for _ in open(pk))
    total = 0
    doc = os.path.join(H, "pto-vmi", "docs", "demo_kernels.md")
    if os.path.isfile(doc):
        names = set()
        for line in open(doc):
            # mirror run_dashboard_refresh.sh read_demo_kernels: only indented
            # lines starting with an uppercase letter are kernel entries.
            if re.match(r"^\s+[A-Z]", line):
                s = line.strip()
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9]+(Kernel|Cast|In|Nz)", s):
                    names.add(s)
        total = len(names)
    daily = {"running": running, "status": "", "commit": "",
             "done_kernels": done, "total_kernels": total, "mtime": 0}
    sf = os.path.join(LOGS, "daily_refresh_summary.json")
    if os.path.exists(sf) and os.path.getsize(sf) > 0:
        d = json.load(open(sf))
        daily["status"] = d.get("status", "")
        daily["commit"] = d.get("pto_vmi_commit", "")
        daily["mtime"] = int(os.path.getmtime(sf))
except Exception:
    pass

print(json.dumps({"locked": locked, "lock_info": lock_info,
                  "snapshot": snapshot, "daily": daily,
                  "baseline_ptoas": _baseline_ptoas_version()}))