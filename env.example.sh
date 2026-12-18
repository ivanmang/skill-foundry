# Machine-local environment for the skill-foundry.
#
# Copy this to env.sh (gitignored) and edit for your machine, then:
#   source ./env.sh
#
# The regression workflow scripts need ASCEND_HOME_PATH only for npu-sim / npu /
# costmodel / comm suites; cpu-st and static suites run without it.

# CANN toolkit root (points at set_env.sh). Example:
#   export ASCEND_HOME_PATH="$HOME/Ascend/cann-9.0.0-alpha.1"
export ASCEND_HOME_PATH="${ASCEND_HOME_PATH:-}"

# Optional: pto-isa checkout used by the harness (default ~/pto-isa).
#   export PTO_ISA_REPO="$HOME/pto-isa"
export PTO_ISA_REPO="${PTO_ISA_REPO:-$HOME/pto-isa}"

# Per-target checkout env vars (each target declares its own repo_env in
# config/suites.json). Example for the pto-vmi target:
#   export PTO_VMI_REPO="$HOME/pto-vmi"

# Optional: GitHub personal access token — lets `./harness promote --pr`
# auto-create the pull request (`gh pr create` / GitHub REST).
# If unset, --pr still pushes the branch but only prints the PR-new URL.
#   export GH_TOKEN="<your token>"        # GitHub: Settings → Developer settings → PAT
# GitCode (legacy fallback): export GITCODE_TOKEN="<token>"   # gitcode: Settings → Access Tokens

# Per-role LLM judges for the import/promote gates — scripts/import-reviewer.py
# wraps `opencode run --model <id>`. A leading --model flag picks the judge;
# fallback: IMPORT_REVIEWER_MODEL env, then the wrapper default.
# Benchmarked picks (2026-12-18, real reviewer contract): GLM-5.4 for the
# promotion gate (correct + fastest flagship, runs once per PR),
# DeepSeek-V4-Pro for scan relevance (accuracy-first; DeepSeek-V4.1-Flash is
# the speed alternative at ~2x fewer seconds per call).
#   export IMPORT_REVIEWER="python3 /abs/path/to/skill-foundry/scripts/import-reviewer.py --model cannbot/DeepSeek-V4-Pro"
#   export SKILL_REVIEWER="python3 /abs/path/to/skill-foundry/scripts/import-reviewer.py --model cannbot/GLM-5.4 'Strict skill reviewer. Reply exactly one word: APPROVE, HOLD, or REJECT.'"
