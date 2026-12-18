#!/usr/bin/env bash
# install_pto_vmi_patch.sh — install the VMI-namespace monkey-patch into a venv's
# site-packages so EVERY python process using that venv auto-applies it. Covers
# the baseline venv AND snapshot runs that shadow a different ptoas via
# PTOAS_OVERRIDE_DIR (the patch patches whichever ptodsl is active).
#
# Mechanism: a `.pth` import hook (NOT sitecustomize.py, which the system Python
# at /usr/lib/python3.12/sitecustomize.py shadows). `.pth` import lines are
# processed by site.py for every site-packages dir, before sitecustomize.
#
# Idempotent + safe: safe_apply() swallows exceptions so unrelated processes
# (pip, etc.) are never broken by the patch.
#
# Usage:
#   install_pto_vmi_patch.sh [VENV]      # default: ~/.venv-ptoas312
set -euo pipefail

VENV="${1:-$HOME/.venv-ptoas312}"
SP="$(ls -d "$VENV"/lib/python*/site-packages 2>/dev/null | head -1)"
SRC_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PATCH_SRC="$SRC_DIR/pto_vmi_patch.py"

[[ -d "$SP" ]] || { echo "ERROR: no site-packages at $SP" >&2; exit 1; }
[[ -f "$PATCH_SRC" ]] || { echo "ERROR: patch source missing: $PATCH_SRC" >&2; exit 1; }

# 1. install the patch module
cp -f "$PATCH_SRC" "$SP/pto_vmi_patch.py"

# 2. write the .pth auto-import hook (removes any older sitecustomize.py we may
#    have written previously — it is shadowed by the system sitecustomize and
#    never runs; the .pth hook is the one that actually works).
printf 'import pto_vmi_patch; pto_vmi_patch.safe_apply()\n' > "$SP/pto_vmi_patch.pth"
if [[ -f "$SP/sitecustomize.py" ]] && grep -q "pto_vmi_patch" "$SP/sitecustomize.py"; then
  rm -f "$SP/sitecustomize.py"
fi

# 3. self-check: fresh interpreter (no explicit apply) must see the masked ops
"$VENV/bin/python3" - <<'PYEOF'
from ptodsl import pto
want = ["mask_and", "mask_or", "mask_xor", "mask_not", "constant_mask"]
missing = [m for m in want if not hasattr(pto.vmi, m)]
if missing:
    raise SystemExit(f"patch check FAILED: missing {missing}")
print("pto.vmi patch OK:", ", ".join(want))
PYEOF

echo "installed pto_vmi_patch into $VENV"