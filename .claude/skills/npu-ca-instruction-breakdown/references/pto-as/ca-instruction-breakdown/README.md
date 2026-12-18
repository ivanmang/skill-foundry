# CA Instruction Breakdown — CCE vs VMI

Instruction-level analysis of matched CCE↔VMI kernel pairs from the Ascend CA
simulator (`instr_log.dump`). Full instruction list with EX/SU/predicate,
dual-issue, long-latency stalls, and IPC/EX-IPC. See [`SKILL.md`](SKILL.md) for
the complete spec; [`HOW_TO_RUN.md`](HOW_TO_RUN.md) for run instructions.

## Current configuration

| Component | Version | Path |
|---|---|---|
| CANN | 9.0.0-beta.1 | `/usr/local/CANN/cann-9.0.0-beta.1` |
| A5 simulator | Ascend950PR_9599 | `…/tools/simulator/Ascend950PR_9599/` |
| ptoas | 0.59 (cp312) | `~/.venv-ptoas312/bin/ptoas` |
| ptodsl | 0.1.0 | (in the ptoas venv) |
| Python | 3.12 | `/usr/bin/python3.12` |
| bisheng (CCE compiler) | (in CANN) | `CANN/tools/bisheng_compiler/` |
| pto-vmi | latest | `~/pto-vmi` |
| numpy | 1.26.4 (system) | `/usr/lib/python3/dist-packages` |
| ml_dtypes | 0.6.0 | `~/.venv-ptoas312` + `~/.local` |

**30 selected kernels** (case0 only), 30 matched pairs (1 excluded for semantic
divergence). All matched pairs verified PASS on both CCE and VMI.

## Quick start (30-kernel dashboard re-run)

```bash
# Sync scripts to 144
rsync -az scripts/ ecs:~/npu_skills/pto-as/ca-instruction-breakdown/scripts/

# Launch CCE + VMI runs (detached on 144)
ssh ecs "nohup bash ~/run_30k_cce.sh > /tmp/run_30k_cce.log 2>&1 &"
ssh ecs "nohup bash ~/run_30k_vmi.sh > /tmp/run_30k_vmi.log 2>&1 &"

# Poll for completion
ssh ecs "grep SUMMARY /tmp/run_30k_cce.log /tmp/run_30k_vmi.log"

# Extract + report + rebuild dashboard
ssh ecs "cd ~/pto-vmi && \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/ca_instr_analysis.py \
    --log-root logs/run_cce_30k --json docs/cce_ca_instr_analysis_30k.json && \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/ca_instr_analysis.py \
    --log-root logs/run_vmi_30k --json docs/vmi_ca_instr_analysis_30k.json && \
  CCE_CA_JSON=docs/cce_ca_instr_analysis_30k.json \
  VMI_CA_JSON=docs/vmi_ca_instr_analysis_30k.json \
  CCE_VMI_REPORT_JSON=docs/cce_vmi_ca_report_30k.json \
  CCE_VMI_REPORT_MD=docs/cce_vmi_ca_report_30k.md \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/cce_vmi_ca_report.py && \
  cd ~/vmi-dashboard && python3 scripts/build_data.py"
```

## Just re-generate the report (sims already done, logs present)

```bash
PTO_VMI_REPO=~/pto-vmi python3 scripts/ca_instr_analysis.py \
  --log-root ~/pto-vmi/logs/run_cce_30k \
  --json ~/pto-vmi/docs/cce_ca_instr_analysis_30k.json
PTO_VMI_REPO=~/pto-vmi python3 scripts/ca_instr_analysis.py \
  --log-root ~/pto-vmi/logs/run_vmi_30k \
  --json ~/pto-vmi/docs/vmi_ca_instr_analysis_30k.json
CCE_CA_JSON=docs/cce_ca_instr_analysis_30k.json \
VMI_CA_JSON=docs/vmi_ca_instr_analysis_30k.json \
CCE_VMI_REPORT_JSON=docs/cce_vmi_ca_report_30k.json \
python3 scripts/cce_vmi_ca_report.py
```

## Files

- `scripts/` — extractor, report generator, runners, env setup, case generators. All use `PTO_VMI_REPO` (default `~/pto-vmi`); do not modify pto-vmi.
- `SKILL.md` — full skill definition, workflow, metric definitions, findings.
- `HOW_TO_RUN.md` — detailed run instructions + environment setup.

## Key outputs

| File | What |
|---|---|
| `cce_vmi_ca_report_30k.md` | 8-section report: EX/SU/pred + IPC + dual + stalls, CCE vs VMI |
| `cce_vmi_ca_report_30k.json` | machine-readable rows + matched_count + excluded (with correctness status) |

## Dashboard

Live at `http://pto-b10.ddns.net:8888/` — 30 kernels, 30 matched pairs, correctness-verified.
Only version: `v0.59_ptodsl0.1.0` (CANN 9.0.0-beta.1, ptoas 0.59, Python 3.12).

## Prerequisites (144)

- CANN 9.0.0-beta.1 camodel sim (Ascend950PR_9599 = A5)
- ptoas v0.59 venv (`~/.venv-ptoas312`, Python 3.12) — for VMI
- bisheng compiler (CANN tools/) — for CCE
- `ml_dtypes` package (for bf16/fp8 gen_data.py scripts)
- `pto-vmi` checkout with `cce/` + `dsl/`
