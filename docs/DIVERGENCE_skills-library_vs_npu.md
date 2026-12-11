# Skills-library ↔ npu-* divergence report

**Scope:** the 11 `npu-*` skills in `.claude/skills/` vs. the trusted source at `~/skills-library`.
**Method:** per-skill diff of `SKILL.md` bodies and vendored `references/`/`scripts/` against the skills-library originals.
**Conclusion:** the `npu-*` skills are a **simplifying rewrite**, not a faithful absorption — with lost content, changed rules, and at least one direct contradiction of the trusted source.

---

## 0. Provenance — where npu-* came from

The `npu-*` skills have a **two-part origin** (visible in `skill-foundry` git history).

### Origin 1 — `~/npu_skills` (A5/A6 case-writing)

Commit `814de49 "skills: add 6 npu-case-writing skills (from npu_skills dissection)"` added:

> `npu-a5-exu-model`, `npu-a6-migration`, `npu-dist-modes`, `npu-loop-patterns`, `npu-perf-method`, `npu-reduce-recipes`

These six were **hand-authored by "dissecting"** a local knowledge repo at `/home/ivanmang/npu_skills`:

- Git remote: `git@gitcode.com:ChanKaLok/npu_skills.git` ("NPU Skills Knowledge Base").
- Evidence in the bodies themselves — e.g. `npu-reduce-recipes/SKILL.md`:
  > "Source: npu_skills reduce-patterns + a6-notes §3 … dissection of npu_skills case-writing (2026-11-04)."

This is the A5/A6 (NPU 3101/9201) uarch material — the "novel, no skills-library counterpart" class (§D).

### Origin 2 — `~/skills-library` (dav-3510 uarch measurement)

Commit `fe4caf1 "feat: import skills-library uarch measurement methodology"` added:

> `npu-cce-run`, `npu-i-cache-stall`, `npu-op-burst`, `npu-single-opcode-rate`, `npu-stage-model` (+ `tilelanggym-dot-product`)

These five's `references/` and `scripts/` are **vendored skills-library files**, but their `SKILL.md` bodies are **native rewrites**:

| npu-* skill | vendored from skills-library |
|---|---|
| `npu-cce-run/references/simt-vf.md` | `cce/examples/simt-vf.md` |
| `npu-op-burst/references/op-bursts.md` + `scripts/{lds,f2f,ffma,sts}/*.asc` | `cce/techniques/op-bursts.md` + `cce/examples/*/` |
| `npu-single-opcode-rate/references/{instr-ipc.md,reading-trace.md}` + `scripts/{op-busy-cycles.py,instr-ipc-plot.py}` | `visualization/` + `tools/` |
| `npu-stage-model/references/schedule-patterns.md` | `tilelang/techniques/schedule-patterns.md` |

(`tilelanggym-dot-product`, also imported from skills-library in this commit, was later deleted by `7c00d55`.)

### What `origin: native` means

All 11 skills carry `origin: native` / `owner: skill-foundry`. That is accurate only in the narrow sense that **the `SKILL.md` bodies were re-authored in this repo**. It is *not* "no external origin": the bodies are a **rewrite of two external sources**, and the `references/` are verbatim vendor copies.

**Key implication:** the skills-library half was introduced by a commit titled *"import skills-library uarch measurement methodology"* — but only the `references/` survived as faithful copies; the bodies drifted. That is exactly why the divergence lives in the bodies (chart-thread rule, warm-VF[1] vs equal-pieces, dropped constants) while the vendored `references/` stay close to the source.

---

## Summary verdict

Four failure classes:

1. **Lost content** — measured constants and whole shelves dropped (FMNMX/FDIV/FMUL playbooks; `roof-model.md`; the SIMD registry; the JS renderer; the log-keeping/decode recipes).
2. **Changed rules** — the chart-thread rule, the "registry-first, cite don't re-run" discipline, and SIMD-note semantics were rewritten differently.
3. **Direct contradiction** — the `npu-*` I-cache fix ("same body twice, use VF[1]") is a method the trusted source **explicitly refuses**; the source's fix ("split into equal pieces") was dropped.
4. **Unverifiable novelty** — `npu-a5-exu-model`, `npu-a6-migration`, `npu-dist-modes`, `npu-loop-patterns`, `npu-reduce-recipes`, `npu-perf-method` have no skills-library counterpart (they are A5/A6 uarch; skills-library is dav-3510 SIMT/SIMD). Not provably wrong — but not backed by the trusted source.

---

## A. Cross-cutting divergences (systematic — appear in ≥2 skills)

These look like an intentional rewrite policy, not local typos.

| # | Issue | Trusted source says | npu-* says |
|---|---|---|---|
| A1 | **Chart-thread rule** | "best thread from `Analysis.baseline.md` — one value for every opcode/Schedule" (single-opcode-rate.md, stage-model.md, single-opcode-burst.md) | "usually **256**… independent of the kernel's **working best cell**" (all three) |
| A2 | **I-stream fix** | "split the repeated body into **equal pieces**… publish any one piece with no gap" — and **"Refuse: preferring VF[1], the shorter window, or a cold-versus-warm pair"** (i-cache-stall.md, single-opcode-burst.md step 5) | "**Fix G — same body twice, use VF[1]**… the **headline methodology**" (i-cache-stall, op-burst, single-opcode-rate) |
| A3 | **SIMD registry** | "cite, do not re-run: `op-bursts.md` (SIMT) **or `simd-op-bursts.md` (SIMD)**" | only `skill:npu-op-burst` — SIMD registry never mentioned |
| A4 | **Chart toolchain** | `tools/instr-ipc/render.js` — **node** + `npm install` (cce/run/ascend.md "Charts need node") | `instr-ipc-plot.py` — **matplotlib** |

A2 is the worst: the trusted source's explicit "Refuse" list names exactly what `npu-i-cache-stall` promotes as its headline method.

---

## B. Per-skill findings

### npu-cce-run (145 lines) vs `cce/run/ascend.md` (161 lines)

Dropped by the rewrite:
- **"Keep the logs"** — the 3-file copy (`core0.veccore0.instr_popped_log.dump` / `instr_log.dump` / `instr.bin` → `logs/`) and the I-cache `logs-vf0/`, `logs-vf1/` convention.
- **The decode method** — `tools/instr-ipc/trace.py` (`vf_spans`/`veccore_rows`, `vf = completion − start + 1`). Replaced by "`decode.py` — case-local, **not bundled**".
- **"Reference record loop"** — the concrete `record_one.sh` (env block, `bisheng -DSIMT_THREADS`, `npusim record`, `grep PASS`, keep-3-dumps) + the ~60-line `launcher.py` ctypes contract.
- **`--pipes RVEC` / `--omit`** chart semantics.

Net: the reproducible recipe became prose. The source's "run a copy, never the shelf" discipline was also dropped.

### npu-single-opcode-rate (106) vs `single-opcode-rate.md` (123) + `visualization/`

- A1 chart-thread: "256, independent of working best cell" (diverges).
- "Registry first — cite, do not re-run" opening rule dropped.
- `visualization/tables.md` (96 lines: the fixed-table column contracts referenced everywhere) — **not present** in any npu-* skill.
- *Kept:* the busy-union pairing and `op-busy-cycles.py`/`instr-ipc-plot.py` are vendored (good).

### npu-op-burst (171) vs `single-opcode-burst.md` (110) + `op-bursts.md`

- **Lost 3 opcode playbooks.** `references/op-bursts.md` covers only **LDS / F2F / FFMA / STS**; the source registry has 7 rows. Dropped constants:
  - `FMNMX` fp32 abs — **19.07** el/cyc (18.12 / 18.66 / 15.79)
  - `FDIV` fp32 reciprocal — **27.63** el/cyc (17.96 / 24.82 / 11.18)
  - `FMUL` fp32 register-scale — **41.37** el/cyc (33.85 / 40.35 / 22.41)
- A1 chart-thread + A2 step-5 I-stream fix (warm 2nd VF vs equal pieces).
- "Text illustration (required)" section (one-thread-owns + diagram examples) dropped.

### npu-stage-model (190) vs `stage-model.md` (148) + `roof-model.md` (45) + `schedule-patterns.md`

- **Single `<case>-theoretical.md`** vs source's **two files** (`simt-uarch/<case>-theoretical-simt.md` + `simd-uarch/<case>-theoretical-simd.md`).
- **SIMD estimation math dropped entirely** — the source's `ceil(issues / popped per cycle) + latency − 1`, overlap-vs-serial bounds, full-VL-no-sweep rule.
- **"Required (always)" for Base/Op-matched/Serial** vs source's "**Neither is a required deliverable and neither is a gate** — each is one try, kept when the window shortens".
- Dropped concrete bandwidth-floor numbers (source: "16 B between lanes replays the banks, ~29 B/cyc at 256t; packed fp16 pair @4 B lifts it — loads-only 79.92 B/cyc").
- Dropped the optional **Pair-cast** schedule and the "case/theory ratio per opcode = weak-spot map" rule.
- **`roof-model.md` (45 lines) has no npu-* equivalent** — `npu-perf-method` (34 lines) is a roofline summary, not the source file.

### npu-i-cache-stall (120) vs `i-cache-stall.md` (76)

**Headline contradiction** (already flagged as A2):

| | Fix for the 0-IPC hole |
|---|---|
| **source** | split into **equal pieces**, one VF each, until no gap; **ask the user which cut**; "any one piece is the measurement". **Refuse**: "preferring `VF[1]`, the shorter window, or a cold-versus-warm pair" |
| **npu** | "**Fix G — same body twice; use VF[1]**" is the "**headline methodology**"; equal-pieces demoted to a secondary "other option" |

The source also refuses "summing piece windows into the capacity number" and "publishing a piece that still contains the gap" — neither appears in the npu version.

---

## C. Missing content (trusted source → no npu-* home)

The inventory backing the Phase 1 re-vendor calls.

| skills-library unit | status in corpus |
|---|---|
| `analyze/st-analysis/` (procedure, spine, claims, comparison, other-mode, terms) | **absent** |
| `tilelang/formulas/{block-scale,column-scale,group-scale-broadcast,dot-product}/` | **absent** (4 formulas) |
| `tilelang/run/{ascend.md,build.md}` | **absent** |
| `cce/formulas/dot-product/` (the spelling `npu-cce-run` points to) | **absent — dangling reference** |
| `techniques/schedules/{INDEX,ADDING,warp-reduce-max,simd-broadcast,simd-packed-fp16-load,simd-vmula}` | **absent** |
| `tilelang/techniques/roof-model.md` | **absent** (only a 34-line summary in `npu-perf-method`) |
| `cce/techniques/simd-op-bursts.md` + `cce/examples/simd/` | **absent** |
| `cce/examples/{fdiv,fmul,fmnmx}/` | **absent** (matches the 3 dropped opcodes) |
| `tools/{ratio-chart.py,op-act-by-pc.py,instr-ipc/(render.js,trace.py,export_data.py)}` | **absent** (JS renderer + trace.py decode) |
| `visualization/{instr-ipc.md,ratio-chart.md,tables.md}` | partially present (instr-ipc.md re-written); tables.md + ratio-chart.md absent |

---

## D. Novel npu-* content (no source — needs separate validation)

`npu-a5-exu-model`, `npu-a6-migration`, `npu-dist-modes`, `npu-loop-patterns`, `npu-reduce-recipes`, `npu-perf-method`.

These are A5/A6 (NPU 3101/9201) uarch material skills-library does not cover (it is dav-3510 SIMT/SIMD). They are **unverifiable against the trusted source** — a separate review path, not a skills-library import.

---

## E. What this implies for Phase 1

1. **Contradictions (A2, + the "required vs first-tries" rule in stage-model)** are *corrections the source demands* on `npu-i-cache-stall`, `npu-op-burst`, `npu-single-opcode-rate`, `npu-stage-model` — teach, not skip.
2. **Lost constants** (FMNMX 19.07 / FDIV 27.63 / FMUL 41.37; bandwidth-floor 29 / 79.92 B/cyc; F2F/FFMA sensitivity cells) should be restored into `npu-op-burst`/`npu-stage-model`.
3. **Lost shelves** (§C) → re-vendor: `st-analysis`, 4 formulas, `tilelang-run`, `roof-model`, `simd-op-bursts`, schedules, `tables.md`.
4. **Novel A5/A6 skills** (§D) → leave in place, flag for a different review.