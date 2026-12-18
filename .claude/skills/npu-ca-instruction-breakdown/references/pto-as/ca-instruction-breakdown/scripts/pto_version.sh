#!/usr/bin/env bash
# pto_version.sh [venv] — emit a clean, single-source ptoas/ptodsl version + snapshot tag.
#
# Usage (eval form):
#   eval "$(pto_version.sh "$BASE_VENV")"
#     → sets PTOAS_V  (e.g. "0.1.8" or "vmi 0.1.8")
#       PTODSL_V (e.g. "bundled" when there is no separate ptodsl dist)
#       VERSION_TAG (e.g. "v0.1.8_ptodslbundled")
#
# Shared by daily_refresh.sh, trigger_run.sh and run_dashboard_refresh.sh so the
# tag format + ptodsl fallback can never drift out of sync again.
set -u
VENV="${1:-$HOME/.venv-ptoas312}"
PY="$VENV/bin/python3"

PTOAS_V="$("$PY" -c '
import importlib.metadata as m
for n in ("ptoas-vmi", "ptoas", "pto_as"):
    try:
        print(m.version(n)); break
    except Exception:
        pass
' 2>/dev/null)"
[ -z "$PTOAS_V" ] && PTOAS_V="unknown"

# A separate ptodsl dist (version 0.1.0 patch) is optional; otherwise ptodsl is
# bundled inside ptoas-vmi. Clean "bundled" label only — never a space-laden string.
PTODSL_V="$("$VENV/bin/pip" show ptodsl 2>/dev/null | awk '/^Version:/{print $2}')"
[ -z "$PTODSL_V" ] && PTODSL_V="bundled"

printf "PTOAS_V=%q PTODSL_V=%q VERSION_TAG=%q\n" "$PTOAS_V" "$PTODSL_V" "v${PTOAS_V}_ptodsl${PTODSL_V}"