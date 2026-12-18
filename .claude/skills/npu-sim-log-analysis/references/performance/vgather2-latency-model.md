# VGATHER2 Latency Model (A5 vs A6) — Bank-Conflict Mathematical Predictor

> **Purpose**: Given a VGATHER2 index pattern, predict the SIMD latency in cycles.
> Derived step-by-step from the CA simulator source (the rvec GSU unit and the UB model)
> and verified against the A5 VALU LSU-stage sheet and the A5/A6 ISA references.
>
> **Golden rule (AGENTS.md)**: theoretical counting is NOT accurate — verify against
> `rvec_pv.dump` / `ub.rd_log.dump`. This model gives the *first-order prediction*; the
> CA model is the ground truth and may add arb/xbar stalls not captured here.

---

## 0. The Pipeline at a Glance

A `VGATHER2.type Vd, [Sn], Vn, Pg` flows through the **GSU (Gather/Scatter Unit)**,
which is a *serial* load unit distinct from the LSU (VLD/VST) and from the EXU VALU
pipeline. The GSU has its own front-end, a **coalesce engine** that resolves UB bank
conflicts, and a UB-access back-end:

```
INTF → VX → IB → [coalesce: split uops → group beats] → I2 → UB(read_latency) → RDB → WB(exu_wb_latency) → Vd valid
```

The latency has a **fixed** part (front-end + UB read + writeback) and a **variable**
part that depends entirely on the **index pattern** through the bank-conflict count.

---

## 1. Stage 1 — Address Generation & Uop Split

### 1.1 How many addresses?

`VGATHER2.type` computes `addr[k] = Sn + sizeof(type) * index[k]` for each gather point.
The GSU `input_parallelism = 128` (both A5 and A6, `GSU.input_parallelism`), so the
address vector is always **128 entries** (padded with `INV_ADDR` if fewer valid):

| `.type` | #indices in Vn | #valid data points | #valid addresses (V) | elem_size |
|---------|---------------|--------------------|-----------------------|-----------|
| `.b8`   | VL/2 = 128    | 128 (zero-ext to b16) | 128                | 1 B       |
| `.b16`  | VL/2 = 128    | 128                | 128                   | 2 B       |
| `.b32`  | VL/4 = 64     | 64                 | 64 (+ 64 padding)     | 4 B       |

(VL = 256, `LANE_PARA_BIT = 256`.)

### 1.2 The split into uops

The GSU `parallelism = 64` (`GSU.paralleism`), so the 128-entry address vector is split
into **`split_num = input_parallelism / parallelism = 2`** uops of 64 addresses each
(the GSU index-split routine, `gsu_idx_split_t::gen_split_uop`):

```
U = split_num = 128 / 64 = 2   (always, for the default config)
```

| `.type` | U (uops emitted) | uop 0 | uop 1 |
|---------|-----------------|-------|-------|
| `.b8`   | 2               | addr[0..63]   | addr[64..127]  |
| `.b16`  | 2               | addr[0..63]   | addr[64..127]  |
| `.b32`  | 2               | addr[0..63] (64 valid) | addr[64..127] (all `INV_ADDR` → no-op) |

> **`VGATHER2_BC.b16`** is a special case: indices are 32-bit, data is b16 zero-extended
> to 32-bit. It emits **1 uop of 64** with `elem_idx = j`, so **U = 1** for `VGATHER2_BC`.

**Effective uop count** (the ones that actually do work):

```
U_eff = 2   for VGATHER2.b8 / VGATHER2.b16
U_eff = 1   for VGATHER2.b32 (2nd uop is all-padding)
U_eff = 1   for VGATHER2_BC.b16 / VGATHER2_BC.b32
```

---

## 2. Stage 2 — The Coalesce Engine (Bank-Conflict Grouping)

This is the heart of the variable latency. Each 64-address uop enters the **coalesce
bitmap** (the GSU coalesce engine, `gsu_coals_t`). The coalesce groups the 64 addresses
into **beats** (UB requests), where each beat contains **at most one access per bank**.
Addresses that hit the *same bank but a different row* **conflict** and must wait for a
later beat.

### 2.1 The bank model (A5 vs A6 — CRITICAL difference)

The bank geometry is read from `GSU.ub_access_para = [bank_addr_lsb, bank_addr_msb,
bank_id_lsb, bank_id_msb, align_addr_lsb, align_addr_msb]` (a GSU config key):

```
bank_size  = 1 << (bank_addr_msb + 1)        // bytes per bank "column"
#banks     = 1 << (bank_id_msb - bank_id_lsb + 1)   // number of bank groups
row_size   = 1 << align_addr_lsb             // bytes per row (bank-group cycle)
```

| Parameter              | A6 (DavidV121)        | A5 (DavidV100)        |
|------------------------|-----------------------|-----------------------|
| `ub_access_para`       | `[0, 3, 4, 6, 7, 18]` | `[0, 2, 3, 6, 7, 17]` |
| bank_addr bits         | `[0:3]` → **16 B**    | `[0:2]` → **8 B**     |
| bank_id bits           | `[4:6]` → **8 banks** | `[3:6]` → **16 banks**|
| align (row) bits       | `[7:18]` → 128 B rows | `[7:17]` → 128 B rows |
| `limit_bank_num`       | 32 (never binds)      | 32 (never binds)      |
| **bank × column**      | **8 × 16 B = 128 B**  | **16 × 8 B = 128 B**  |

**Both have 128 B rows** (the bank-group address space cycles every 128 B), but:
- **A6**: 8 banks of 16 B each → **fewer banks, wider** → *more* conflicts per pattern
- **A5**: 16 banks of 8 B each → **more banks, narrower** → *fewer* conflicts per pattern

### 2.2 Bank-id and row of a gather address

For a gather address `a = Sn + sizeof(type) * idx`:

```
bank_id(a) = (a >> bank_id_lsb) & ((1 << (bank_id_msb - bank_id_lsb + 1)) - 1)
row(a)     = (a >> align_addr_lsb) & ((1 << (align_addr_msb - align_addr_lsb + 1)) - 1)
col(a)     = (a >> bank_addr_lsb) & ((1 << (bank_addr_msb - bank_addr_lsb + 1)) - 1)   // within-bank column
```

**For `.b16`** (elem_size = 2, `a = Sn + 2*idx`):

| | A6 (bank_id bits[4:6], 8 banks, 16 B) | A5 (bank_id bits[3:6], 16 banks, 8 B) |
|---|---|---|
| `bank_id` | `((Sn + 2*idx) >> 4) & 0x7` = `((Sn>>4) + (idx>>3)) & 0x7` | `((Sn + 2*idx) >> 3) & 0xF` = `((Sn>>3) + (idx>>2)) & 0xF` |
| `row`     | `((Sn + 2*idx) >> 7) & 0xFFF` = `((Sn>>7) + (idx>>6)) & 0xFFF` | `((Sn + 2*idx) >> 7) & 0x7FF` = `((Sn>>7) + (idx>>6)) & 0x7FF` |
| `col`     | `(2*idx >> 4) & 0xF` = `(idx >> 3) & 0xF` (16 B, 8 b16 elements/col) | `(2*idx >> 3) & 0x7` = `(idx >> 2) & 0x7` (8 B, 4 b16 elements/col) |

**For `.b32`** (elem_size = 4, `a = Sn + 4*idx`):

| | A6 | A5 |
|---|---|---|
| `bank_id` | `((Sn + 4*idx) >> 4) & 0x7` = `((Sn>>4) + (idx>>2)) & 0x7` | `((Sn + 4*idx) >> 3) & 0xF` = `((Sn>>3) + (idx>>1)) & 0xF` |
| `row`     | `((Sn + 4*idx) >> 7) & 0xFFF` = `((Sn>>7) + (idx>>5)) & 0xFFF` | `((Sn + 4*idx) >> 7) & 0x7FF` = `((Sn>>7) + (idx>>5)) & 0x7FF` |

### 2.3 The conflict rule (coalescing algorithm)

From the coalesce engine's grouping pass (`gsu_coals_t::coaleasing`), for the 64
addresses in one uop's bitmap, processed left-to-right in **one pass = one beat**:

- An address is **granted** into the current beat if its `bank_id` has **not yet been
  used** in this beat (and `bank_num_cnt < limit_bank_num`, which never binds).
- Two addresses to the **same `bank_id` AND same `row`** → **coalesce** (free: they merge
  into one beat, different columns `col` within the same bank row).
- Two addresses to the **same `bank_id` but different `row`** → **CONFLICT**: the second
  stays in the bitmap for the **next beat** (only the first is granted this pass).
- Different `bank_id` → **never conflict** (served in parallel in the same beat).

> **Key**: a conflict is `(same bank_id) ∧ (different row)`. Same-bank-same-row is FREE
> (coalesced). The number of beats is driven by how many *distinct rows* pile up per bank.

### 2.4 The beat-count formula

For one uop with address set `A` (|A| ≤ 64 valid addresses), define for each bank `b`:

```
R_b(A) = |{ row(a) : a ∈ A, bank_id(a) = b }|   // number of distinct rows hitting bank b
```

Each beat drains **one row per bank** (all banks proceed in parallel). So the number of
beats for that uop is:

```
B(A) = max_{b} R_b(A)          // the busiest bank's distinct-row count
```

> **Why max, not sum?** Each beat grants one row from *every* conflicting bank
> simultaneously. A bank with `R_b` distinct rows needs `R_b` beats; all banks drain in
> parallel, so the total is the max across banks. (The grouping pass grants the
> first-seen row per bank each pass; conflicted addresses survive to the next pass.)

### 2.5 Total beats across all uops

The coalesce bitmap holds **64 slots = one uop** (`bitmap_cur` sized `parallelism=64`).
Uops flow sequentially: uop 0's 64 addresses drain over `B_0` beats, then uop 1's over
`B_1` beats. There is ~1 beat of overlap (uop 1 starts filling `bitmap_cur` as uop 0's
last addresses clear, via the bitmap step routine). So:

```
B_total = Σ_{u=0}^{U_eff-1} B(A_u)           (conservative, no overlap)
B_total ≈ Σ B(A_u) - (U_eff - 1)             (with 1-beat overlap per uop boundary)
```

For the common case where all uops have the same conflict structure (`B_0 = B_1 = B`):

```
B_total ≈ U_eff * B - (U_eff - 1)
```

---

## 3. Stage 3 — UB Access & Writeback (the fixed + variable cycles)

### 3.1 Beat issue rate

Each coalesce beat becomes one `ub_req` pushed through `gsu_i2_stg_que` (depth =
`pipe_stage_latency[I2]` = 1) → the `ub_gsu_` port (depth 1) → UB. Beats **issue at 1 per
cycle** (the i2 queue frees as soon as the beat is sent to UB; the coalesce produces the
next beat next cycle). The UB grants GSU reads at 1/cycle — for GSU there is **no
cross-cycle bank-busy tracking** (the per-cycle bank-occupied set, `gsu_bk_id`, is reset
every cycle in the UB arbiter; the coalesce has *already* serialized conflicting banks
into separate beats, so the UB sees at most one access per bank per beat = one cycle).
The xbar timestamp check (`gsu_uop_xbar_cfg_check`) does not block when beats are 1 cycle
apart (distinct xbar timestamps).

### 3.2 Per-beat data-return latency

Once a beat is granted, its data is ready `read_latency` cycles later (the UB read-done
path: `done_time = time + read_latency[GSU]`), then `exu_wb_latency` cycles to write the
vreg (the GSU writeback path: `vld_time = time + latency + exu_wb_latency`):

| Constant            | A6  | A5  | Source (config key) |
|---------------------|-----|-----|---------------------|
| `read_latency[GSU]` | **7** | **6** | `UB.read_latency` (GSU_R entry) |
| `exu_wb_latency`    | **3** | **4** | `UB.exu_wb_latency` |

### 3.3 Front-end (before the first beat issues)

The fixed front-end before the coalesce starts producing beats:

```
T_front = INTF + VX + IB = 1 + 5 + 1 = 7 cycles   (A6: pipe_stage_latency[0:2])
T_front = INTF + VX + I0 = 1 + 5 + 1 = 7 cycles   (A5: pipe_stage_latency[0:2])
```

(Both `GSU.pipe_stage_latency` begin `[1, 5, 1, ...]`; A5 labels the 3rd stage `I0`,
A6 labels it `IB` — same value.)

---

## 4. The Complete Latency Equation

Assembling the three stages. Beats issue at 1/cycle starting at `T_front`; the **last**
beat (beat `B_total - 1`) issues at `T_front + (B_total - 1)`; its data arrives
`read_latency` later; the vreg is valid `exu_wb_latency` after that:

```
┌─────────────────────────────────────────────────────────────────────┐
│                                                                     │
│  Latency_VGATHER2 = T_front + (B_total - 1) + read_latency          │
│                       + exu_wb_latency                              │
│                                                                     │
│  where:                                                             │
│    T_front       = 7                  (both A5 & A6)                │
│    read_latency  = 7 (A6) / 6 (A5)                                  │
│    exu_wb_latency= 3 (A6) / 4 (A5)                                  │
│    B_total       = Σ_u B(A_u) - (U_eff - 1)   (with overlap)        │
│    B(A_u)        = max_b |{ row(a) : a ∈ A_u, bank_id(a)=b }|      │
│    U_eff         = 2 (b8/b16) / 1 (b32 / VGATHER2_BC)              │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

### 4.1 Minimum latency (best case: zero conflicts, B_total = 1)

All 64 addresses per uop hit **distinct banks** (or same-bank-same-row → coalesced), so
`B(A_u) = 1` for every uop, `B_total = 1`:

```
Latency_min = 7 + 0 + read_latency + exu_wb_latency
            = 7 + 7 + 3 = 17 cycles   (A6, b32 — U_eff=1)
            = 7 + 6 + 4 = 17 cycles   (A5, b32 — U_eff=1)
```

For b16 (U_eff=2, both uops B=1): `B_total = 2*1 - 1 = 1` (overlap) → still ~17-18 cyc,
or `B_total = 2` (no overlap) → ~18-19 cyc. The two uops' single beats pipeline.

### 4.2 Worst case (every address conflicts)

All 64 addresses in a uop hit the **same bank, 64 distinct rows**: `B(A_u) = 64`.
For b16 (U_eff=2): `B_total ≈ 2*64 - 1 = 127`.

```
Latency_worst ≈ 7 + (127 - 1) + read_latency + exu_wb_latency
             = 7 + 126 + 7 + 3 = 143 cycles   (A6)
             = 7 + 126 + 6 + 4 = 143 cycles   (A5)
```

(Identical worst case — A6's fewer banks make this easier to hit, see §5.)

### 4.3 Throughput for back-to-back gathers

Back-to-back `VGATHER2` instructions overlap their front-ends. Steady-state throughput is
dominated by the variable part:

```
Throughput ≈ 1 / (B_total + read_latency + exu_wb_latency - overlap)   gathers/cycle
```

Empirical cross-check: the PTO-AS VMI performance report measures **"GSU gather thpt
~1/27 cyc"** on A5 for random-ish index patterns. With A5 read_lat=6, wb=4:
`27 ≈ 7 + (B_total-1) + 6 + 4` → `B_total ≈ 12`. For 128 b16 addresses over 16 banks ≈
8 addr/bank, random rows → `B ≈ 8` per uop, `B_total ≈ 2*8-1 = 15` → `7+14+6+4 = 31`
first-order; pipeline overlap of the 2nd instruction's front-end brings the effective
per-instruction throughput down toward ~27. ✓ consistent.

---

## 5. A5 vs A6 — Why A6 Gather Is Slower for Conflict-Heavy Patterns

The **minimum latency is identical** (17 cyc) because A6's higher read_latency (7 vs 6)
is exactly offset by A5's higher exu_wb_latency (4 vs 3). The divergence is entirely in
**`B_total`**:

| Pattern (b16, 128 indices) | A6 (8 banks) B_total | A5 (16 banks) B_total | A6 latency | A5 latency |
|----------------------------|----------------------|-----------------------|------------|------------|
| Contiguous (idx = 0..127)  | 1 (1 row/bank)       | 1 (1 row/bank)        | ~17        | ~17        |
| Stride-8 elem (idx=0,8,16,..) | 15 (8 rows/bank/uop) | 15 (8 rows/bank/uop) | ~31        | ~31        |
| Stride-64 elem = 128 B = row (idx=0,64,..) | 127 (same bank, 64 rows/uop) | 127 (same bank, 64 rows/uop) | ~143 | ~143 |
| Random within 1 KB (8 rows) | ~9 (≈5 rows/bank/uop) | ~5 (≈3 rows/bank/uop) | ~25        | ~21        |
| Random within 4 KB (32 rows)| ~13 (≈7 rows/bank/uop)| ~7 (≈4 rows/bank/uop) | ~29        | ~23        |
| All-same-bank, 64 rows/uop | 127                  | 127                   | ~143       | ~143       |

> **Random estimate**: per uop, 64 addresses over N banks = `64/N` addr/bank. Distinct
> rows per bank ≈ `R · (1 − (1−1/R)^(64/N))` where R = #rows spanned (coupon-collector
> approximation). `B ≈` that max, `B_total ≈ 2·B − 1`.

**A6 has half the banks (8 vs 16)**, so the same random index pattern puts **twice as
many addresses per bank** (64/8=8 vs 64/16=4), piling up **more distinct rows per bank**
and raising `B_total`. This is the architectural cost of A6's wider 16 B banks
(8×16=128 B) vs A5's narrower 8 B banks (16×8=128 B): same total UB bandwidth per row,
but coarser bank granularity → worse gather conflict tolerance for irregular patterns.
(For *regular* strides the two archs often tie, because same-bank-same-row coalesces free
— the divergence is specifically in **irregular/random** access.)

### 5.1 The bank-id sensitivity (b16)

Because A6's bank_id starts at bit 4 (16 B) and A5's at bit 3 (8 B), the **stride that
causes a bank conflict differs**:

- **A6 b16**: conflict when `(idx >> 3) mod 8` repeats (same bank) **and** `idx >> 6`
  differs (different 128 B row). So strides that are multiples of 64 elements
  (128 B) hit the same bank+same row → **free** (coalesced). Strides of 8 elements
  (16 B) cycle through all 8 banks → no conflict until row changes at 64 elements.
- **A5 b16**: conflict when `(idx >> 2) mod 16` repeats **and** `idx >> 6` differs.
  Strides of 4 elements (8 B) cycle through all 16 banks. A5 tolerates strides up to
  64 elements (256 B = 16 banks × 8 B × 2) without bank reuse, vs A6's 16 elements
  (8 banks × 16 B × ... = 128 B).

> **Porting note**: an A5 gather kernel that was conflict-free may develop bank conflicts
> on A6 purely due to the coarser bank granularity. **Always re-check gather patterns
> against A6's 8-bank/16 B layout when porting.**

---

## 6. Worked Examples (b16, A6)

### Example A — Contiguous: `idx = {0,1,2,...,127}`, Sn aligned

uop 0: addr[0..63] = Sn + 2*{0..63} = Sn .. Sn+126 (126 B span, < 128 B = 1 row).
All 64 addresses: same row, spread across banks. `R_b = 1` for all b → `B_0 = 1`.
uop 1: addr[64..127] = Sn+128 .. Sn+254 → **next 128 B row**, but still 1 row/bank.
`B_1 = 1`. `B_total = 1+1-1 = 1`.

```
Latency = 7 + (1-1) + 7 + 3 = 17 cycles
```

### Example B — Stride 8: `idx = {0, 8, 16, ..., 127*8}` (every 8th element, 128 indices)

`a = Sn + 2*8*k = Sn + 16*k`. bank_id = `((Sn+16k)>>4) & 0x7` = `(Sn>>4 + k) & 0x7` →
**cycles through all 8 banks** (k=0..7 → banks 0..7, k=8..15 → banks 0..7 again).
row = `(Sn + 16k) >> 7`. For k=0..7: row = Sn>>7 (all same 128 B row, since 16*7=112 < 128).
For k=8..15: row = (Sn>>7)+1. So per uop (64 addresses = k=0..63): 64/8 = 8 rows per bank.
`R_b = 8` → `B_0 = 8`. `B_total = 2*8 - 1 = 15`.

```
Latency = 7 + (15-1) + 7 + 3 = 31 cycles
```

### Example C — Random within 2 KB (Sn..Sn+2048), 128 b16 indices

2 KB / 128 B = 16 rows. Per uop 64 addresses over 8 banks (A6) = 8 addr/bank. Expected
distinct rows per bank ≈ `16·(1−(15/16)^8) ≈ 16·0.41 ≈ 6.5` → `R_b ≈ 7`, `B_0 ≈ 7`.
`B_total ≈ 2·7 − 1 = 13`.

```
Latency ≈ 7 + (13-1) + 7 + 3 = 29 cycles   (A6)
```

(A5 same pattern: 64/16 = 4 addr/bank, distinct ≈ `16·(1−(15/16)^4) ≈ 3.3` → `B ≈ 4`,
`B_total ≈ 7` → `Latency ≈ 7+6+6+4 = 23 cycles`. A6 pays ~6 extra cycles from the coarser
banks.)

### Example D — Power-of-2 stride causing all-same-bank: `idx = {0, 64, 128, ...}` (stride 64 elements = 128 B)

`a = Sn + 2*64*k = Sn + 128*k`. bank_id = `(Sn+128k >> 4) & 0x7` = `(Sn>>4 + 8k) & 0x7`
= `(Sn>>4) & 0x7` → **same bank for all k!** row = `(Sn + 128k) >> 7` = `Sn>>7 + k` →
**different row each**. So all 64 addresses (uop 0) hit the same bank, 64 distinct rows.
`R_b = 64` → `B_0 = 64`. `B_total = 2*64 - 1 = 127`.

```
Latency = 7 + (127-1) + 7 + 3 = 143 cycles   ← pathological, avoid stride = row_size/elem_size
```

---

## 7. Predictor Recipe (step-by-step, given an index array)

Given `idx[0..V-1]` and base `Sn`, dtype `.type`:

1. **Compute U_eff**: `U_eff = 2` for b8/b16, `1` for b32/VGATHER2_BC.
2. **For each uop u = 0..U_eff-1**, take its 64 addresses `A_u = { Sn + es*idx[k] : k in uop u }`
   (skip `INV_ADDR` padding).
3. **For each address, compute** `bank_id(a)` and `row(a)` using §2.2 for your arch
   (A6: bank bits[4:6]/8 banks; A5: bank bits[3:6]/16 banks).
4. **For each bank b**, count `R_b = |distinct rows hitting bank b|`.
5. **`B(A_u) = max_b R_b`**. Sum: `B_total = Σ_u B(A_u) - (U_eff - 1)`.
6. **Latency = `7 + (B_total - 1) + read_latency + exu_wb_latency`**
   = `7 + B_total - 1 + 7 + 3` (A6) = **`B_total + 16`** (A6)
   = `7 + B_total - 1 + 6 + 4` (A5) = **`B_total + 16`** (A5)

> **Simplified closed form (both archs, same coincidence):**
> ```
> Latency_VGATHER2 ≈ B_total + 16   cycles
> ```
> (A6: 7-1+7+3 = 16; A5: 7-1+6+4 = 16.) The *entire* A5-vs-A6 difference is in `B_total`,
> i.e. in the bank-conflict structure, NOT in the fixed pipeline.

---

## 8. Assumptions, Caveats & Verification

- **No external contention**: this assumes the GSU/UB is not contending with LSU/SFU/MTE
  ports. The real UB arbiter may stall GSU behind LSU (the GSU grant path gives LSU
  priority unless `priority_gsu_over_stu`). Add arb stalls from `rvec.isu.STALL.dump`
  for real cases.
- **xbar conflict**: the GSU xbar check can add 1-cycle gaps if two beats' xbar
  timestamps collide. With 1/cyc issue this is rare; check `ub.rd_log.dump` for
  `[CFLT_BLOCKED]` / `[ARB_BLOCKED]` markers.
- **`coaleas_en = 0`** on both A5/A6: this flag (`GSU.coaleas_en`) only changes the
  push-backpressure condition (`can_push` uses `coalesce_que.empty()` vs
  `bitmap_pro`-empty), **not** the grouping algorithm — the coalesce pass always runs and
  always serializes same-bank-different-row addresses.
- **Predicate false** indices (`Pg` mask = 0) do **not** participate in address coalescing
  and do not generate UB accesses (ISA §8.10.4.5) — exclude them from `A_u`.
- **`limit_bank_num = 32`** (`GSU.bank_num`) caps banks-per-beat but never binds (8/16
  banks < 32).
- **VGATHERB / VSLDB** (block-stride) use a different address-gen path
  (`gen_block_stride_idx`) — 32 B blocks, elem_size forced to 4. The bank-conflict math
  still applies but the address set is block-stride, not arbitrary.
- **Ground truth**: always verify against `rvec_pv.dump` (instr trace), `ub.rd_log.dump`
  (UB addresses/banks), `rvec.isu.STALL.dump` (stall reasons). The CA model's
  `get_vec_pipe_rd_latency` is the authoritative per-req latency.

### Where to find the logic in the CA model

All constants and algorithms above are read directly from the CA simulator. To
cross-check or extend, look in these areas of the model (no exact paths — search by the
named symbols below):

| What | Search for (symbol / config key) | Where it lives |
|------|----------------------------------|----------------|
| Uop split (128→2×64) | `gsu_idx_split_t`, `gen_split_uop` | the rvec GSU unit |
| Coalesce bank grouping | `gsu_coals_t`, `coaleasing()` | the rvec GSU unit |
| GSU pipeline stages | `gsu_stage_t`, `GSU.pipe_stage_latency` | the rvec GSU unit |
| UB read-done latency | `vec_pipe_rd_done`, `get_vec_pipe_rd_latency` | the UB model |
| GSU UB grant / priority | `simd_gsu_proc` | the UB model |
| Per-bank conflict check | `ub_bank_cflt`, `gsu_bk_id` | the UB model |
| xbar conflict | `gsu_uop_xbar_cfg_check` | the UB model |
| Bank geometry config | `GSU.ub_access_para`, `GSU.paralleism`, `GSU.bank_num` | the A6 / A5 cloud config (`[GSU]` section) |
| Read/writeback latencies | `UB.read_latency` (GSU_R entry), `UB.exu_wb_latency` | the cloud config (`[UB]` section) |
| A5 LSU-stage pipeline | sheet `ref_LSU` (rows for `VGATHER2`) | the A5 VALU spec spreadsheet |
| ISA semantics | §8.10 VGATHER2, §8.11 VGATHER2_BC | the A5/A6 V310 ISA reference |
