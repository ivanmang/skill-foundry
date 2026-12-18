#!/usr/bin/env bash
# version_delete_ecs.sh <tag> — remove a version snapshot dir + versions.json
# entry on ecs (the snapshot source of truth). Companion to /version/delete,
# which only edited b10's local copies and left ecs's versions.json stale (so a
# later snapshot run resurrected the deleted entry).
#
# Also removes the matching whl from ~/whl_incoming/processed/ IF no remaining
# version still references the same ptoas x.y.z (so you can't orphan a whl that
# another snapshot still needs for adopt/promote).
set -uo pipefail
TAG="${1:-}"
[[ -z "$TAG" ]] && { echo "usage: version_delete_ecs.sh <tag>"; exit 1; }

rm -rf "$HOME/vmi-dashboard/data/versions/$TAG" 2>/dev/null || true

python3 - "$TAG" <<'PYEOF'
import glob, json, os, re, sys
tag = sys.argv[1]
ip = os.path.expanduser("~/vmi-dashboard/data/versions/versions.json")
try:
    idx = json.load(open(ip))
except Exception:
    idx = {"versions": [], "current": None}
before = len(idx.get("versions", []))
removed = [v for v in idx.get("versions", []) if v.get("tag") == tag]
idx["versions"] = [v for v in idx.get("versions", []) if v.get("tag") != tag]
if idx.get("current") == tag:
    idx["current"] = idx["versions"][0]["tag"] if idx["versions"] else None
did_remove = len(idx["versions"]) < before
if did_remove:
    json.dump(idx, open(ip, "w"), indent=2)

# clean the whl only if no remaining version needs it
whl_removed = []
if removed:
    ver = re.search(r"\d+\.\d+\.\d+", removed[0].get("ptoas", "") or "")
    if ver:
        v = ver.group(0)
        still_needed = any(re.search(r"\d+\.\d+\.\d+", (r.get("ptoas", "") or "")) and
                           re.search(r"\d+\.\d+\.\d+", r.get("ptoas", "")).group(0) == v
                           for r in idx.get("versions", []))
        if not still_needed:
            for w in glob.glob(os.path.expanduser(f"~/whl_incoming/processed/*{v}*.whl")):
                try:
                    os.remove(w)
                    whl_removed.append(os.path.basename(w))
                except OSError:
                    pass
print(json.dumps({"removed": did_remove, "whl_removed": whl_removed}))
PYEOF