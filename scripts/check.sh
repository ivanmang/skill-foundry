#!/usr/bin/env bash
# Lightweight push gate — fast enough for a pre-push hook.
#   skill spec + reference integrity · catalog/index freshness · unit tests
# The full smoke (demo + tilelangGym gates) lives in `make check` / selfcheck.sh.
set -euo pipefail

HARNESS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HARNESS"

echo "== skill spec + reference integrity =="
python3 -m skill_foundry.lib.validate_skills --strict

echo "== promotion gates (add-only · secrets · size · spec) =="
python3 -m skill_foundry.lib.gates --ci

echo "== skill trigger gate =="
python3 -m skill_foundry.lib.trigger_gate

echo "== catalog + skills index fresh =="
./harness skills --check

echo "== unit tests =="
# Isolate product-loop telemetry so tests never touch the real .cache/metrics.jsonl.
export SKILL_FOUNDRY_METRICS="${SKILL_FOUNDRY_METRICS:-$(mktemp -d)/metrics.jsonl}"
if [ -d tests ]; then
  python3 -m unittest discover -s tests -q
else
  echo "(no tests/ dir — skipping)"
fi

echo "push gate: OK"