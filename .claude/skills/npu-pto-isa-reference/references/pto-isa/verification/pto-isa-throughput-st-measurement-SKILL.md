---
name: pto-isa-throughput-st-measurement
description: >-
  Throughput measurement using pto-isa self-tests (ST): design steady-state
  microbenchmarks (vadd_steady_fp32, vexp_steady_fp32), run A5 CA sim, read
  instr_log / popped_log, compute elements per cycle (E_op × ops/cycle), anchors
  and tick windows. Use when the user asks how to measure vector throughput on ST,
  RV_VADD/RV_VEXP issue rate, dual-issue vs vsts-bound behavior, or fp32/cycle.
---

# pto-isa: throughput measurement (ST design + sim verification)

**Repository path (this skill file):**

`PTOAS-vpto/.cursor/skills/pto-isa-throughput-st-measurement/SKILL.md`

**Canonical write-up (commands, indexed numbers, elements/cycle):**

`docs/a5-vadd-issue-rate-throughput-case.md`

Work is done in a **pto-isa** checkout (ST kernels, `run_st.py`); this repo documents **how** to measure and interpret results.

---

## When to apply

- You need **simulator-backed** throughput for a **vector opcode** (`RV_VADD`, `RV_VEXP`, …), not MLIR or PTOAS lowering alone.
- The user cares about **issue rate**, **dual-issue**, **elements per cycle**, or **what bounds** steady state (e.g. **`vsts` ~1/cycle** vs **2× VADD/cycle**).
- Work happens in **pto-isa** ST (**CCEC / intrinsics**), with logs under **`CAMODEL_LOG_PATH`**.

**Reference ST cases (pto-isa):** `vadd_steady_fp32/`, `vexp_steady_fp32/` — each has `README_THROUGHPUT.md` and an `analyze_retire_window.py` where applicable.

---

## 1. How to design the testcase

### 1.1 Isolate the opcode under study

- Put the opcode of interest in a **tight inner loop** with **fixed** addressing patterns so the trace is easy to grep (`RV_VADD Dtype: F32`, etc.).
- Avoid extra memory traffic that **masks** the opcode: e.g. **one** `vlds` pair at the start, then **only** `vadd` + `vsts` in the loop if the question is VADD vs store.

### 1.2 Break operand dependencies if the goal is peak VADD issue

- If every `vadd` depends on **fresh loads**, the trace mixes **VLD** and **VADD**. For **VADD-only** issue rate, keep **two vector regs** as **inputs** and reuse them:
  - Optional **long-latency chain** first (`exp(exp(vreg))`) so operands become ready together, then many **`vadd(dst, vreg0, vreg1)`** with the **same** `vreg0`/`vreg1`.
- For **VEXP** throughput with a **div** warmup, see **`vexp_steady_fp32`** (`vdiv` chain then **`vexp` + `vsts`**).

### 1.3 Make the steady region long enough

- Use a **tile with many repeats** (e.g. **128 rows × 64 cols** fp32 → **128** repeats of 64 lanes) so you can measure:
  - **Short window** (e.g. **8 ticks**): early **dual-issue** burst.
  - **Longer window** (e.g. **48** or **128** ticks): **sustained** average (often **store-limited** if each repeat does **`vsts`**).

### 1.4 Know the likely bound

- **One `vsts` per vector op** ⇒ **store port** often caps **sustained** throughput (~**1** `RV_VST`/cycle in logs) even if math ops **dual-issue** early.
- Separate questions: “**first N cycles**: max issue” vs “**long window**: effective throughput.”

### 1.5 Golden + host compare

- Define **golden** from **exact** kernel math (broadcast row-0, etc.).
- **Sim** may drop some GM rows; if semantics are **broadcast**, a **host fixup** (copy row 0 to all rows) before compare is OK — **do not** use those rows for throughput; use **vector logs**.

### 1.6 ST wiring (pto-isa)

- Add testcase under `tests/npu/a5/src/st/testcase/<name>/`: `*_kernel.cpp`, `main.cpp`, `gen_data.py`, `CMakeLists.txt` with `pto_vec_st(<name>)`, register in `testcase/CMakeLists.txt` **`ALL_TESTCASES`**.
- Run:

```bash
cd /path/to/pto-isa/tests/script
python3 run_st.py -r sim -v a5 -t <name> -g <GTEST_FILTER>
```

`CAMODEL_LOG_PATH` is set to `../<GTEST_FILTER>` from `build/bin/` (see `run_st.py`).

---

## 2. Which logs to open

| File (typical) | Content |
|----------------|---------|
| `core0.veccore0.instr_log.dump` | **Execute-stage** lines (`RVECEX`), **`RV_*`** mnemonics, **tick** in brackets `[NNNNNNNN]` |
| `core0.veccore0.instr_popped_log.dump` | Earlier stage; prefer for **issue-centric** counts; use **one** file consistently |

**Tick** = simulator cycle index for windowing.

---

## 3. How to verify throughput in the log

### 3.1 Grep patterns

```bash
grep 'RV_VEXP.*F32' core0.veccore0.instr_log.dump   # vadd_steady: last = warmup end
grep 'RV_VDIV.*F32' core0.veccore0.instr_log.dump  # vexp_steady: last before steady VEXP
grep 'RV_VADD.*F32' core0.veccore0.instr_log.dump  # steady VADD
grep 'RV_VEXP.*F32' core0.veccore0.instr_log.dump  # steady VEXP (vexp_steady)
grep 'RV_VST' core0.veccore0.instr_log.dump        # stores
```

### 3.2 Pick anchors

1. **Last** opcode of warmup (e.g. last **`RV_VEXP` F32** for **`vadd_steady_fp32`**, or last **`RV_VDIV` F32** for **`vexp_steady_fp32`**).
2. **First steady** opcode tick `T0` (e.g. first **`RV_VADD` F32** or first steady **`RV_VEXP` F32** after warmup).
3. **First `RV_VST`** at or after `T0` → see how many cycles vector-math-only activity runs before stores appear in the trace.

### 3.3 Windows (adjust to your question)

| Window | Typical use |
|--------|-------------|
| **`[T0, T0+8)`** | Early **burst**: ideal **2× VADD/cycle** ⇒ up to **16** `RV_VADD` **lines** in 8 cycles (if each line = one dynamic op). |
| **`[T0, T0+48)`** | Longer stretch: ideal dual-issue upper bound **96** lines; **lower** counts usually mean **VSTS** / coupling, not a bad build. |

Count **lines** with ticks in `[start, end)` (half-open). If **two** `RV_VADD` lines share a tick, that is consistent with **dual-issue**.

### 3.4 Optional scripts (pto-isa)

| Script | Case | Anchors | Counts |
|--------|------|---------|--------|
| `testcase/vadd_steady_fp32/analyze_retire_window.py` | `vadd_steady_fp32` | Last `RV_VEXP` (warmup), first steady `RV_VADD` `T0` | `RV_VADD` / `RV_VST` in `[T0, T0+early)` and `[T0, T0+window)` |
| `testcase/vexp_steady_fp32/analyze_retire_window.py` | `vexp_steady_fp32` | Last `RV_VDIV`, first steady `RV_VEXP` `T0` | `RV_VEXP` / `RV_VST` (default `--window 32`) |

Pass the **`CAMODEL_LOG_PATH`** directory (gtest output folder under `build/`).

### 3.5 Elements per cycle (fp32 vector ops)

1. **`E_op`** — Elements per **logical** PTO vector op:
   - From kernel: `E_op = REPEAT_BYTE / sizeof(T)` (often **64** fp32 when `REPEAT_BYTE == 256`).
   - From ISA / MLIR shape: e.g. `!pto.vreg<64xf32>` → **64** lanes.
2. **`N_logical_ops`** in window **`[T0, T1)`** — Must match how you count **lines**:
   - If **two** `RV_VEXP` / `RV_VADD` lines on the **same tick** are **one** logical **64-lane** op (two **slices**), use **`N_logical_ops = N_lines / 2`** for that opcode family (verify on a sample of ticks).
   - If each line is one full dynamic op (your trace + ISA doc), use **`N_lines`**.
   - For **issue rate**, prefer **`instr_popped_log.dump`** (or vendor issue view) and count **issues**, not retire duplicates.
3. **Report:**

   `fp32/cycle ≈ E_op × (N_logical_ops / (T1 - T0))`

   State whether **`N`** came from **retire** (`instr_log`) vs **popped/issue**.
4. **Equivalent averages** (same long-run fp32/cycle from the op under test):
   - **One** full **64-wide** op every **2** cycles → **32** fp32/cycle.
   - **Two** full **64-wide** ops every **4** cycles on **dual-issue** paths → **32** fp32/cycle.

**Pitfalls:** ISA tables list **latency** (e.g. `RV_VEXP` F32 **~16** cycles in `docs/isa/06-unary-vector-ops.md`) — that is **not** “16 elements.” **Sustained** retire-line density can differ from **issue** rate when stores (`vsts`) or pipeline overlap dominate.

---

## 4. What “good” looks like (example)

From a **vadd_steady_fp32** **128×64** run: **`[T0, T0+8)`** had **16** `RV_VADD` lines and **1** `RV_VST`; **`[T0, T0+48)`** had **60** `RV_VADD` lines vs **~96** ideal — consistent with **dual-issue VADD** early and **store-limited** sustained. **First `RV_VST`** several ticks after `T0`.

From a **`vexp_steady_fp32`** run: steady **`RV_VEXP` F32** often shows **two** lines per tick; combine to **logical ops** before **`E_op × …`**. An **issue-centric** steady summary for **64-wide** `vexp` is **~32** fp32/cycle when average issue is **one** logical `vexp` per **~2** cycles (equivalently **two** per **~4** cycles on dual-issue paths) — validate with **popped** / issue view, not raw retire lines alone.

---

## 5. Checklist before you trust numbers

- [ ] ST run **PASS** (golden correct).
- [ ] Same **dump file** and **opcode filter** (`F32` vs other dtypes).
- [ ] **Windows** defined on **ticks**, half-open `[lo, hi)`.
- [ ] Distinguish **line count** vs **distinct ticks** if dual-issue duplicates lines per cycle.
- [ ] For **elements/cycle**, set **`E_op`**, convert lines → **logical ops** if **two** `RV_*` lines = one **64-lane** op, and label **issue** vs **retire**.
- [ ] Interpretation ties to **microbenchmark design** (e.g. **`vsts` in loop** ⇒ expect sustained cap).

---

## 6. Related

- **Throughput doc (VADD + VEXP, elements/cycle):** `docs/a5-vadd-issue-rate-throughput-case.md`.
- **ISA latency tables** — `RV_VADD` F32: `docs/isa/07-binary-vector-ops.md`; **`RV_VEXP` F32**: `docs/isa/06-unary-vector-ops.md` (this repo).
- **Load/store throughput notes**: `docs/isa/03-vector-load-store.md`.

---

## 7. Legacy alias

The skill **`pto-isa-isa-throughput-verification`** forwards here; prefer **`pto-isa-throughput-st-measurement`** for new references.
