#!/usr/bin/env bash
# =============================================================================
# daily_refresh.sh — daily midnight dashboard refresh on ecs (144).
#
# Runs the full demo_kernels.md suite (auto-detected) on the A5 camodel sim,
# rebuilds dashboard data + explorer bundles + theory + wIPC, syncs to
# gitcode + b10. Designed for cron (set up via the daily-dashboard-refresh skill).
#
# The runner (run_dashboard_refresh.sh) auto-reads docs/demo_kernels.md at
# runtime, so new kernels added to that doc are automatically included.
#
# Usage:
#   bash daily_refresh.sh                    # manual run (foreground)
#   # cron (midnight daily):
#   # 0 0 * * * /home/ivanmang/npu_skills/pto-as/ca-instruction-breakdown/scripts/daily_refresh.sh >> /home/ivanmang/pto-vmi/logs/daily_refresh_cron.log 2>&1
# =============================================================================
set -uo pipefail
export LC_ALL=C

REPO="${PTO_VMI_REPO:-$HOME/pto-vmi}"
DASH="${VMI_DASH:-$HOME/vmi-dashboard}"
SKILL="${NPU_SKILLS:-$HOME/npu_skills/pto-as/ca-instruction-breakdown}"
RUNNER="$HOME/run_dashboard_refresh.sh"
SUMMARY="$REPO/logs/daily_refresh_summary.json"
LOG="$REPO/logs/daily_refresh.log"

mkdir -p "$REPO/logs" "$(dirname "$LOG")"
: > "$LOG"
rm -f "$SUMMARY"   # clear the previous run's summary so /daily/status reports the current run only
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "=== daily_refresh.sh START ==="

# ---- single full-run lock: only one full-kernel run at a time on this host ----
LOCK_DIR="$HOME/pto-vmi/logs/full_run.lock"
if [[ -d "$LOCK_DIR" ]]; then
  LOCK_PID=$(cat "$LOCK_DIR/pid" 2>/dev/null || echo "")
  if [[ -n "$LOCK_PID" ]] && kill -0 "$LOCK_PID" 2>/dev/null; then
    log "ABORT: another full run is already in progress — $(cat "$LOCK_DIR/info" 2>/dev/null | tr '\n' ' ')"
    echo '{"status":"failed","error":"another full run already in progress"}' > "$SUMMARY" 2>/dev/null
    exit 2
  fi
  rm -rf "$LOCK_DIR"   # stale lock from a dead process
fi
mkdir -p "$LOCK_DIR"
echo "$$" > "$LOCK_DIR/pid"
_BVER="$("$HOME/.venv-ptoas312/bin/python3" -c 'import importlib.metadata as m;print(m.version("ptoas-vmi"))' 2>/dev/null || echo '?')"
printf 'type=daily_refresh version=%s started=%s\n' "$_BVER" "$(date -Iseconds)" > "$LOCK_DIR/info"
trap 'rm -rf "$LOCK_DIR"' EXIT

# 1. Sync pto-vmi from gitcode (ecs has ~/.ssh/id_rsa_gitcode for direct fetch)
log "--- Step 0: sync pto-vmi from gitcode ---"
cd "$REPO"
if timeout 30 git fetch origin main 2>>"$LOG"; then
  # fast-forward only — never reset --hard (protects in-progress local work on ecs)
  if git merge --ff-only origin/main 2>>"$LOG"; then
    log "pto-vmi synced: $(git rev-parse --short HEAD)"
  else
    log "WARN: ecs HEAD diverged from gitcode main (local commits?) — using HEAD: $(git rev-parse --short HEAD)"
  fi
else
  log "ERROR: cannot fetch pto-vmi from gitcode (~/.ssh/id_rsa_gitcode missing?) — using HEAD: $(git rev-parse --short HEAD)"
fi

# 2. Sync vmi-dashboard from gitcode (so build_data.py is current)
log "--- Step 1: sync vmi-dashboard from gitcode ---"
cd "$DASH"
timeout 30 git fetch origin main 2>>"$LOG"
timeout 30 git reset --hard origin/main 2>>"$LOG" || log "WARN: vmi-dashboard sync failed"
log "vmi-dashboard: $(git rev-parse --short HEAD)"

# 3. Sync runner + npu_skills scripts (scp from local if available, else skip)
log "--- Step 2: sync runner + scripts ---"
# (the runner is already on ecs; this is a no-op if no local scp source)
# Sync npu_skills scripts from gitcode if accessible
cd "$HOME/npu_skills" 2>/dev/null && timeout 30 git pull --ff-only origin master 2>>"$LOG" || true

# Self-heal the runtime VMI-namespace patch (pto.vmi.mask_and/constant_mask +
# vload/vstore repeat_stride) so it survives a venv reinstall / fresh host. The
# .pth hook patches whichever ptodsl is active, for every ptoas version.
bash "$HOME/npu_skills/pto-as/ca-instruction-breakdown/scripts/install_pto_vmi_patch.sh" "$HOME/.venv-ptoas312" 2>>"$LOG" \
  || log "WARN: pto_vmi_patch install failed"

# 4. Run the full demo-kernel sim + dashboard rebuild (auto-reads demo_kernels.md)
log "--- Step 3: run $(grep -cP '^\s+[A-Z]' "$REPO/docs/demo_kernels.md" 2>/dev/null || echo '?') kernels ---"
CANN_ROOT=/usr/local/CANN/cann-9.1.0 PTO_VENV=$HOME/.venv-ptoas312 \
JOBS=3 PER_CASE_TIMEOUT=1200 \
  bash "$RUNNER" >>"$LOG" 2>&1

if [[ ! -f "$REPO/logs/run_dashboard_refresh.DONE" ]]; then
  log "ERROR: runner did not complete — see $REPO/logs/run_dashboard_refresh.log"
  echo '{"status":"failed","timestamp":"'$(date -Iseconds)'"}' > "$SUMMARY"
  exit 1
fi

# 5. Read the runner's summary
log "--- Step 4: read results ---"
RUN_SUMMARY="$REPO/logs/run_dashboard_refresh_summary.json"
if [[ -f "$RUN_SUMMARY" ]]; then
  log "$(cat "$RUN_SUMMARY")"
fi

# 5b. Freeze a version snapshot for the current baseline, so the header
#     "pto-as version" selector + the Compare tab include the version the
#     refresh just produced. (Previously the daily refresh only wrote main
#     data, so an adopted baseline never appeared in versions.json.)
log "--- Step 4b: baseline version snapshot ---"
BASE_VENV="$HOME/.venv-ptoas312"
# shared version probe (single source of truth for the tag format)
eval "$(bash "$HOME/npu_skills/pto-as/ca-instruction-breakdown/scripts/pto_version.sh" "$BASE_VENV")"
_ptoas_v="$PTOAS_V"
_ptodsl_v="$PTODSL_V"
_snap_tag="$VERSION_TAG"
_cann_v="$(basename "/usr/local/CANN/cann-9.1.0" | sed 's/^cann-//' || true)"
_py_v="$("$BASE_VENV/bin/python3" -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null || true)"
_SNAP_DIR="$DASH/data/versions/$_snap_tag"
mkdir -p "$_SNAP_DIR"
cp "$DASH/data/cce_vmi_ca_report.json" "$_SNAP_DIR/cce_vmi_ca_report_real.json" 2>/dev/null || true
cp "$DASH/data/cce_vmi_ca_report.md"  "$_SNAP_DIR/cce_vmi_ca_report_real.md"  2>/dev/null || true
cp "$DASH/data/cce_ca_instr_analysis.json" "$_SNAP_DIR/cce_ca_instr_analysis_30k.json" 2>/dev/null || true
cp "$DASH/data/vmi_ca_instr_analysis.json" "$_SNAP_DIR/vmi_ca_instr_analysis_30k.json" 2>/dev/null || true
python3 - "$DASH/data/versions" "$_snap_tag" "$_ptoas_v" "$_ptodsl_v" "$_cann_v" "$_py_v" <<'SNAPEOF' >>"$LOG" 2>&1
import json, os, sys, datetime
vdir, tag, ptoas, ptodsl, cann, py = sys.argv[1:7]
ip = os.path.join(vdir, "versions.json")
try: idx = json.load(open(ip))
except: idx = {"versions": [], "current": None}
idx["versions"] = [v for v in idx["versions"] if v.get("tag") != tag]
idx["versions"].append({"tag": tag, "ptoas": "vmi " + ptoas, "ptodsl": ptodsl,
    "date": datetime.datetime.now().strftime("%Y-%m-%d"),
    "timestamp": int(datetime.datetime.now().timestamp()),
    "cann": cann, "python": py, "kernels": 50,
    "note": "daily baseline — CANN " + cann + ", ptoas-vmi v" + ptoas})
idx["versions"].sort(key=lambda v: v.get("timestamp", 0), reverse=True)
idx["current"] = tag
json.dump(idx, open(ip, "w"), indent=2)
SNAPEOF
log "baseline snapshot $_snap_tag written (ptoas=$_ptoas_v ptodsl=$_ptodsl_v)"

# 6. Rebuild explorer bundles + theory + wIPC locally (needs ptoas for MLIR emit)
#    We do this on ecs (it has ptoas-vmi 0.1.6 + CANN 9.1.0).
log "--- Step 5: rebuild explorer + theory + wIPC ---"
export CANN_ROOT=/usr/local/CANN/cann-9.1.0 PTO_VENV=$HOME/.venv-ptoas312
source "$SKILL/scripts/vmi_sim_env.sh" >/dev/null 2>&1
export PTO_VMI_REPO="$REPO"
cd "$REPO"
ln -sf cce_vmi_ca_report_30k.json docs/cce_vmi_ca_report_real.json 2>/dev/null
ln -sf cce_ca_instr_analysis_30k.json docs/cce_ca_instr_analysis_real.json 2>/dev/null
declare -i GRAPH_OK=1
PTO_VENV=$HOME/.venv-ptoas312 bash "$SKILL/explorer/scripts/run_explorer_build.sh" >>"$LOG" 2>&1 \
  || { log "WARN: explorer build had failures"; GRAPH_OK=0; }
"$PTO_VENV/bin/python3" "$SKILL/explorer/scripts/compute_wipc.py" --cce-log-root "$REPO/logs/run_cce_30k" --output "$DASH/web/wipc_all.json" >>"$LOG" 2>&1 \
  || { log "WARN: wIPC failed"; GRAPH_OK=0; }
"$PTO_VENV/bin/python3" "$SKILL/explorer/scripts/theory_estimator.py" >>"$LOG" 2>&1 \
  || { log "WARN: theory failed"; GRAPH_OK=0; }
cp "$REPO/docs/theory_estimates_all.json" "$DASH/web/theory_vs_actual.json" 2>/dev/null
# cost-model dependency DAG (parses __VEC_SCOPE__ + dsl pto.vmi.* → critical_path.json)
( cd "$DASH" && PTO_VMI_REPO="$REPO" python3 scripts/critical_path.py ) >>"$LOG" 2>&1 \
  || { log "WARN: critical path failed"; GRAPH_OK=0; }

# Copy fresh bundles to dashboard — PRESERVE the tilelang explorer bundles
# (Kernel.Kernel.simd/simt.json, built by the tilelang pipeline and committed
# to vmi-dashboard). Only the CCE/VMI bundles + manifest are refreshed; the
# tilelang entries are merged back into the manifest afterwards.
mkdir -p "$DASH/web/explorer"
rm -f "$DASH/web/explorer/"*.case*.json "$DASH/web/explorer/manifest.json"
cp "$SKILL/explorer/bundles/"*.json "$DASH/web/explorer/" 2>/dev/null
cp "$SKILL/explorer/scripts/corr_map.json" "$DASH/web/explorer/" 2>/dev/null
cp "$SKILL/explorer/scripts/opcode_info.json" "$DASH/web/explorer/" 2>/dev/null
python3 - "$DASH/web/explorer" <<'PYEOF'
import json, sys, os, glob
explorer = sys.argv[1]
mf_path = os.path.join(explorer, "manifest.json")
mf = json.load(open(mf_path)) if os.path.isfile(mf_path) else {"bundles": []}
existing = {(b.get("kernel"), b.get("case_id", "")) for b in mf["bundles"]}
for f in sorted(glob.glob(os.path.join(explorer, "*.*.simd.json")) + glob.glob(os.path.join(explorer, "*.*.simt.json"))):
    base = os.path.basename(f)
    kernel = base.split(".")[0]
    kind = base.split(".")[-2]
    try:
        b = json.load(open(f))
    except Exception:
        continue
    key = (kernel, f"{kernel}.{kind}")
    if key not in existing and "kernel" in b:
        mf["bundles"].append({"kernel": kernel, "case_id": f"{kernel}.{kind}",
                              "file": base, "stats": b.get("stats", {}), "tags": b.get("tags", {})})
json.dump(mf, open(mf_path, "w"), indent=1)
print(f"manifest: {len(mf['bundles'])} bundles (incl. tilelang)", file=sys.stderr)
PYEOF
log "explorer bundles: $(ls "$DASH/web/explorer/"*.json 2>/dev/null | grep -v manifest | grep -v corr_map | grep -v opcode_info | grep -v coverage_taxonomy | wc -l)"

# 7. Commit + push to gitcode
log "--- Step 6: commit + push to gitcode ---"
cd "$DASH"
git add -A
git commit -q -m "data: daily refresh — $(date '+%Y-%m-%d') pto-vmi $(cd "$REPO" && git rev-parse --short HEAD)

Auto-generated by daily_refresh.sh (cron). Runs the full demo_kernels.md suite
on ecs with the current baseline ptoas-vmi + Ascend950PR_9599." 2>>"$LOG"
timeout 60 git push origin main >>"$LOG" 2>&1 && PUSH_OK=1 || { PUSH_OK=0; log "WARN: git push failed"; }
log "vmi-dashboard pushed: $(git rev-parse --short HEAD)"

# 8. Sync b10 (git pull)
log "--- Step 7: sync b10 ---"
timeout 40 ssh b10 "cd ~/vmi-dashboard && git pull --ff-only origin main 2>&1" >>"$LOG" 2>&1 && SYNC_OK=1 || { SYNC_OK=0; log "WARN: b10 sync failed"; }
log "b10 synced"

# 9. Write summary
log "--- Step 8: write summary ---"
STATUS="success"
{ [[ "${PUSH_OK:-0}" == "1" ]] && [[ "${SYNC_OK:-0}" == "1" ]] && [[ "${GRAPH_OK:-1}" == "1" ]]; } || STATUS="degraded"
log "graph refresh (explorer/bundles/theory/wIPC/critical-path): ${GRAPH_OK:-?}"
python3 - "$SUMMARY" "$(cd "$REPO" && git rev-parse --short HEAD)" "$STATUS" "${GRAPH_OK:-1}" << 'PYEOF' >>"$LOG" 2>&1
import json, sys, datetime
out, commit, status, graph_ok = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
d = {"status": status, "pto_vmi_commit": commit,
     "graph_ok": bool(int(graph_ok)),
     "timestamp": datetime.datetime.now().isoformat(),
     "dashboard_url": "http://pto-b10.ddns.net:8888/"}
json.dump(d, open(out, "w"), indent=2)
print(json.dumps(d))
PYEOF

# 10. Re-embed the FINAL daily_status into data.js and re-push.
#     build_data.py ran inside the runner BEFORE this summary existed (the
#     summary is cleared at start + written only here), so data.js got
#     daily_status="unknown". Rebuild now that the summary is on disk.
log "--- Step 9: re-build data.js after summary (daily_status fix) ---"
( cd "$DASH" && PTO_VMI_REPO="$REPO" PTOAS_BIN="$PTO_VENV/bin/ptoas" CANN_ROOT="$CANN_ROOT" \
  python3 scripts/build_data.py ) >>"$LOG" 2>&1 \
  || log "WARN: post-summary build_data.py failed"
cd "$DASH"
if git add web/data.js 2>/dev/null && git commit -q -m "data: refresh daily_status ($STATUS)" 2>>"$LOG"; then
  timeout 60 git push origin main >>"$LOG" 2>&1 && log "re-pushed daily_status ($STATUS)" || log "WARN: daily_status re-push failed"
  timeout 40 ssh b10 "cd ~/vmi-dashboard && git pull --ff-only origin main 2>&1" >>"$LOG" 2>&1 || log "WARN: b10 daily_status re-sync failed"
fi

log "=== daily_refresh.sh DONE ==="
cat "$SUMMARY" 2>/dev/null | tee -a "$LOG"
