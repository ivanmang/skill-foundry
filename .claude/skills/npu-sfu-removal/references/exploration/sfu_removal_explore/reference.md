# SFU VBS → SIMT_VF reference

Companion to [SKILL.md](SKILL.md). Paths are relative to the `pto-isa` repo root unless noted.

Bundled English docs (prefer these when following the skill):

- Design: [tsort32_simt_sol_en.md](tsort32_simt_sol_en.md)
- Mapping: [TSort32_simtvf_rank_mapping_en.md](TSort32_simtvf_rank_mapping_en.md)
- Report a5: [tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md)
- Report a6: [tsort32_perf_compare_a6_en.md](tsort32_perf_compare_a6_en.md)

## A. Designing SIMT alternatives

### A.1 Start from the ISA contract

Read `include/pto/common/pto_instr.hpp` / docs for `TSort32`:

- Per-row 32-element blocks; stable descending; index rides with value.
- `dst` is 8 B pairs (float `[f32,u32]`; half `[f16,0,u32]`).
- 4-arg form exists for SFU padding via `tmp`; SIMT rank should handle tails with lane predicates and **not** require `tmp`.

Baseline SFU body: `include/pto/npu/a5/TSort32.hpp` (`vbitsort`).
Primary SIMT body: `include/pto/npu/a5/TSort32_simtvf_rank.hpp`.

Full algorithm walk-through: [tsort32_simt_sol_en.md](tsort32_simt_sol_en.md).  
Warp / lane mapping: [TSort32_simtvf_rank_mapping_en.md](TSort32_simtvf_rank_mapping_en.md).

### A.2 Algorithm choice matrix

| Design | Mechanism | When to use |
|--------|-----------|-------------|
| **Rank (recommended)** | Greater-count + tie fix + scatter | Default VBS replacement |
| SIMT bitonic | 15-stage `__shfl_xor` swaps | Control / appendix only (usually slower than rank) |
| SIMD_VF bitonic | `vselr` + cmp/sel in `__VEC_SCOPE__` | Control; often slower than SIMT rank |
| Radix / key-bitonic | hist / monotonic keys | Experiments; document separately |

Design notes for rank (must survive review):

1. **Independence**: 32 compares per element with no data dependency between compares.
2. **Stability without main-path `>=`**: sum-check then ballot; random float rarely ties.
3. **Dual kernel**: latency map (1 warp/block) vs throughput map (x2); scalar dispatch on `totalBlocks`.
4. **Icache**: cold paths (tail shuffle, tie fix) must not push hot small kernels past 2 KB.
5. **Regs vs warps**: scan `LAUNCH_BOUND`; document dtype/tail gating (float aligned may use more warps than half/tail).

Symbols in `TSort32_simtvf_rank.hpp`: `Sort32DivU32`, `Sort32Word`, `Sort32LoadRaw`,
`simt_sort32_kernel`, `simt_sort32x2_kernel`, `Sort32SimtLaunch`.

### A.3 Theory bounds to put in the report

**vbs** (dtype-independent repeats, 256 B / repeat, 16 cy/repeat peak):

\[
C_{\mathrm{vbs}} = 16 \cdot R \cdot \lceil C/32\rceil
\]

**simt rank** ideal (usually not binding):

\[
C_{\mathrm{st}} \approx C_{\mathrm{vthread}} + \lceil N_{\mathrm{elem}}(\mathrm{sizeof}(T)+12)/128\rceil
\]

State clearly when measured rvec is **instruction-throughput** limited
(\(\approx N_{\mathrm{insn}} / (4 \cdot \mathrm{IPC})\)).

See theory sections in [tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md) §2.2.
On a6, theory may be omitted if not calibrated ([tsort32_perf_compare_a6_en.md](tsort32_perf_compare_a6_en.md) §2.1).

---

## B. Testcase design

### B.1 Minimal coverage set

Reuse the 14-case matrix in `tests/npu/a5/src/st/testcase/tsort32/`:

- `gen_data.py` — golden via padded 32-blocks + stable argsort.
- `main.cpp` — `TSort32Test.case1` … `case14`.
- `tsort32_kernel.cpp` — `TSORT32_PERF_USE_SIMTVF` selects header.

When adding a case:

1. Pick \((R,C)\) and dtype that stress a new regime (e.g. `totalBlocks ≤ 16`, extreme tail, idx broadcast row).
2. Extend `gen_data.py` shapes + `main.cpp` TEST.
3. Update `gen_perf_doc.py` `CASES` / `CASE_ALIAS` if the report uses long names.
4. Confirm SFU and SIMT both PASS before measuring.

### B.2 Perf collection tools

| Tool | Role |
|------|------|
| `dv300_exp/run_tsort32.sh` | Single case, `-v` selects impl |
| `tests/npu/a5/src/st/testcase/tsort32/gen_perf_doc.py` | Sweep cases; print markdown table; optional `--json` |
| `tests/script/run_st.py -r sim -v a5 -t tsort32 -g TSort32Test.caseN` | Underlying ST driver |

`gen_perf_doc.py` `--impl` names: `sfu`/`vbs`, `simt`/`simtvf_rank`, `simdvf`, `simtvf_bitonic`, `radix`, …

---

## C. Parsing rvec from `core0_summary_log`

Example lines:

```
kernal total ticks : 7118
mte2_veccore0_su_busy_cycle                 | 1024
mte3_veccore0_su_busy_cycle                 | 827
rvec_veccore0_busy_cycle                    | 3691
rvec_veccore0_simd_busy_cycle               | 0
rvec_veccore0_simt_busy_cycle               | 3691
CCU.scalar_veccore0_su_busy_cycle           | 1036
rvec_veccore0_sfu_busy_cycle                | 0
```

Interpretation for the report:

| Impl | Expect |
|------|--------|
| `TSort32.hpp` | `rvec_sfu ≈ rvec`; simt 0 |
| `TSort32_simtvf_rank.hpp` | `rvec_simt ≈ rvec`; sfu 0 |

`gen_perf_doc.py` already maps these fields (`COUNTERS` dict). Prefer its printed table over hand copy.

For instruction-level real/IPC/bound: `count_simt_vf_cycles.py` in the same testcase dir, or skill `simt-vf-cycles`.

---

## D. Report skeleton (match English a5/a6 reports)

Follow the structure of [tsort32_perf_compare_a5_en.md](tsort32_perf_compare_a5_en.md)
(and [tsort32_perf_compare_a6_en.md](tsort32_perf_compare_a6_en.md) for a6):

```markdown
# TSORT32 … performance compare (<soc>)

## 1. PTO-ISA interface
(signatures, shapes, dst layout)

## 2. Solutions & instructions
| Solution | File | Mechanism | rvec engine |
| vbs | TSort32.hpp | vbitsort | sfu |
| simtvf | TSort32_simtvf_rank.hpp | rank | simt |
| … | … | … | … |

### 2.x Theory estimates
(equations; optional on uncalibrated soc)

### 2.y Test environment
- run: gen_perf_doc.py / run_st.py …
- cases: case1..14 shapes
- all PASSED

## 3. Performance tables
### 3.1 float
| case_name | theory | rvec | rvec(B/C) | mte2 | scalar | mte3 | kernel ticks |
### 3.2 half
(same)

## 4. Analysis
(ticks≈rvec gap; engines; bounds; failed experiments)

## 5. Summary
(DV300 keep/cut + next steps)
```

Match column order and bolding rules used in the English reports above.

---

## E. Pitfalls

1. Citing cycles after a FAILED or 0-test run (stale log).
2. Parallel jobs overwriting the shared camodel log directory.
3. Comparing before golden/semantics match (wrong-result “wins” are invalid).
4. Mixing VMS files (`TMrgSort*.hpp`) into a VBS/`TSort32` study.
5. Absolute machine paths in the skill or report — use repo-relative paths only.
