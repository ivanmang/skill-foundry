---
name: sfu-vbs-removal-simt
description: >-
  Design SIMT_VF alternatives to SFU vbitsort (TSort32), build ST testcases,
  measure a5/a6 camodel rvec / kernel ticks, and write a performance comparison
  report in the style of tsort32_perf_compare_a5_en.md (bundled with this skill).
  Use when exploring DV300 VBS removal, TSort32_simtvf_rank vs TSort32.hpp, or
  regenerating tsort32 perf tables.
disable-model-invocation: true
---

# SFU VBS removal — SIMT design, measure, report

Replace SFU `vbitsort` (`TSort32`) with a SIMT_VF software path, measure it
against the SFU baseline, and publish a report like
[tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md).

| Role | Header (relative to `pto-isa/`) | Engine |
|------|---------------------------------|--------|
| SFU baseline | `include/pto/npu/a5/TSort32.hpp` | sfu (`vbitsort`) |
| Primary SIMT alternative | `include/pto/npu/a5/TSort32_simtvf_rank.hpp` | simt |
| Optional controls | `TSort32_simdvf.hpp`, `TSort32_simtvf_bitonic.hpp`, … | simd / simt |

Do **not** confuse with VMS (`TMrgSort.hpp` / `TMrgSort_simtvf.hpp` = `vmrgsort4`).

## Checklist

```
- [ ] 1. Design SIMT alternative(s) for TSort32
- [ ] 2. Design / extend ST testcases (shapes, dtypes, golden)
- [ ] 3. Run each impl on a5/a6 sim; collect rvec + ticks
- [ ] 4. Attribute gaps (theory vs measured)
- [ ] 5. Write / update tsort32_perf_compare_<soc>_en.md
```

---

## 1. Design SIMT alternatives

Goal: same PTO-ISA semantics as SFU `TSort32` (stable descending 32-elem blocks;
8 B value-index pairs; float/half; aligned + tail).

Primary design doc: [tsort32_simt_sol_en.md](tsort32_simt_sol_en.md).  
Thread↔data mapping: [TSort32_simtvf_rank_mapping_en.md](TSort32_simtvf_rank_mapping_en.md).

### Preferred algorithm: rank sort (production path)

```
rank_i = #{ j : v_j > v_i } + #{ j < i : v_j == v_i }
→ one 8 B scatter to dst[rank]
```

Why rank over bitonic for VBS replacement:

- Compares are independent → SIMT-friendly; no 15-stage swap chain.
- Full block: broadcast UB loads (`Sort32Word`); tail: `__shfl`, pad `−inf`.
- Ties: rare path via `sum(rank) != n(n-1)/2` then `__ballot` / `__popc`.

### Launch / mapping (must design, not only code)

| Condition | Kernel | Mapping |
|-----------|--------|---------|
| `totalBlocks ≤ 16` | `simt_sort32_kernel` | 1 warp / block, lane `i` → elem `i` |
| `totalBlocks > 16` | `simt_sort32x2_kernel` | half-warp / block; lane holds `l` & `l+16` |

Design constraints (detail in [tsort32_simt_sol_en.md](tsort32_simt_sol_en.md)):

1. Keep **two** `__simt_vf__` kernels — small vs x2; merging regresses small cases.
2. Respect **2 KB** SIMT icache peek window on small kernels.
3. Pick `LAUNCH_BOUND` / warp count by scan (regs vs latency hide); document the choice.
4. Half: avoid half↔u16 stack trips; load `raw` via 32-bit word + shift.
5. Compare core on A5 C: `FSETP + SEL + IADD` (~3 insn/elem) unless using a fuse/asm path.

Optional designs to keep as appendix controls: SIMT bitonic, SIMD_VF bitonic, radix.
More notes: [reference.md](reference.md).

---

## 2. Design testcases 

### Shape matrix (canonical 14)

| case | dtype | shape | Notes |
|------|-------|-------|-------|
| 1–6 | float | 16×128 … 2×8192 | cols % 32 == 0 |
| 7 | float | 2×8190 | **tail** (30 leftover) |
| 8–13 | half | same as 1–6 | |
| 14 | half | 2×8190 | **tail** |

Cover at least: small latency-bound, large throughput-bound, float vs half, aligned vs tail.
Golden: `np.argsort(-x, kind="stable")` per 32-block (`tests/.../tsort32/gen_data.py`).

Add new shapes in `main.cpp` + `gen_data.py`; keep gtest names `TSort32Test.caseN`.

### Run one impl (from `pto-isa/` after sourcing CANN env)

Wrapper:

```bash
bash dv300_exp/run_tsort32.sh -v 0 -c case1 -s a5 -r sim   # SFU vbitsort
bash dv300_exp/run_tsort32.sh -v 2 -c case1 -s a5 -r sim   # SIMT rank
```

Batch / table generator (preferred for reports):

```bash
python3 tests/npu/a5/src/st/testcase/tsort32/gen_perf_doc.py --impl sfu
python3 tests/npu/a5/src/st/testcase/tsort32/gen_perf_doc.py --impl simt
python3 tests/npu/a5/src/st/testcase/tsort32/gen_perf_doc.py --impl all --json out.json
```

`--impl` maps to `TSORT32_PERF_USE_SIMTVF` in `tsort32_kernel.cpp` (`sfu`→0, `simt`→2, …).
Each case must **PASS** before citing cycles. Run cases **one filter at a time** so
`core0_summary_log` is not stale from a previous filter.

---

## 3. Extract vector cycles (rvec)

Primary source: camodel `core0_summary_log` after each ST run
(under `tests/npu/<soc>/src/st/build/bin/camodel_log/`).

| Field in log | Report column |
|--------------|---------------|
| `rvec_veccore0_busy_cycle` | **rvec** (total vector busy) |
| `rvec_veccore0_sfu_busy_cycle` | rvec_sfu (expect >0 for vbitsort) |
| `rvec_veccore0_simt_busy_cycle` | rvec_simt (expect >0 for SIMT rank) |
| `rvec_veccore0_simd_busy_cycle` | rvec_simd (simd_vf / pad) |
| `mte2_veccore0_su_busy_cycle` | mte2 |
| `mte3_veccore0_su_busy_cycle` | mte3 |
| `CCU.scalar_veccore0_su_busy_cycle` | scalar |
| `kernal total ticks` | **kernel ticks** (spelling as in log) |

Sanity:

- vbs: rvec ≈ rvec_sfu (tail may add small simd for pad).
- simtvf: rvec ≈ rvec_simt; rvec_sfu == 0.
- If mte2/mte3/scalar diverge across impls, TLOAD/TSTORE paths differ — fix before comparing sort body.

Deeper SIMT VF instruction tables: project skill `simt-vf-cycles` on
`instr_log.dump` + `instr_popped_log.dump`.

---

## 4. Write the comparison report

Target style (English):

- a5: [tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md)
- a6: [tsort32_perf_compare_a6_en.md](tsort32_perf_compare_a6_en.md)

### Required sections

1. **PTO-ISA interface** — 3-arg / 4-arg `TSort32`, shapes, dst layout.
2. **Solutions & instructions** — table: vbs | simtvf | (optional simdvf); which engine.
3. **Theory** — closed-form rvec bounds per impl (vbs: \(16\cdot R\lceil C/32\rceil\); simt: launch + UB ideal; note measured is usually **instr-bound**). On a6, theory may be omitted if the soc is not calibrated (see a6 EN report).
4. **Test env** — soc, `run_st.py` / `gen_perf_doc.py`, case list, all PASSED.
5. **Perf tables** — float then half; columns at least:

```
| case_name | theory (vbs|…) | rvec (vbs|…) | rvec(B/C) | mte2 | scalar | mte3 | kernel ticks |
```

Order inside cells: **vbs | simdvf | simtvf** (or vbs | simtvf if only two).
Bold per-row minima for rvec and ticks independently.
`rvec(B/C) = rows·cols·sizeof(T) / rvec`.

6. **Analysis** — ticks gap ≈ rvec gap; engine placement; small vs large bound; failed experiments.
7. **Summary / DV300 guidance** — keep VBS vs retire + host SIMT; next hw/compiler asks.

Appendices for non-primary alts (bitonic, radix) are fine; keep the main table to the keep/cut candidates.

### Report hygiene

- Never mix counters from a FAILED run or a filter that ran 0 tests.
- Prefer private `CAMODEL_LOG_PATH` if parallel runs share the default log dir.
- Re-measure after semantic fixes; mark superseded numbers.

---

## Related docs (bundled — English primary)

| Topic | English |
|-------|---------|
| SIMT design | [tsort32_simt_sol_en.md](tsort32_simt_sol_en.md) |
| Thread↔data mapping | [TSort32_simtvf_rank_mapping_en.md](TSort32_simtvf_rank_mapping_en.md) |
| Perf report a5 | [tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md) |
| Perf report a6 | [tsort32_perf_compare_a6_en.md](tsort32_perf_compare_a6_en.md) |
| Skill workflow notes | [reference.md](reference.md) |
