---
name: intra-block-sync-balance
description: >-
  Checks Ascend A5 mix-mode set_intra_block / wait_intra_block balance across
  Cube, Vec0, and Vec1 using 4-bit semaphore counters and dual-vec ID mapping.
  Use when the user asks to count, audit, or verify set_intra_block/wait_intra_block
  balance, intra-block sync pairing, leftover free credits, TMPipe/TSync_Custom
  allocate/record/wait/free pairing, or cross-core hang risks in FA / PTO kernels.
---

# Intra-block Sync Balance (A5)

Check whether `set_intra_block` / `wait_intra_block` are balanced in given kernel code.

## When to use

- User asks to count / audit / verify `set_intra_block` / `wait_intra_block`
- Suspect cross-core hang, leftover free credits, or TMPipe/TSync mismatch
- After editing FA / mix-mode C↔V sync (TPUSH/TPOP/TFREE, `allocate`/`record`/`wait`/`free`)

## Hardware rules (must apply)

Mix-mode block = **1 Cube + 2 Vec**. Each sync ID is a **4-bit counter** (0–15).

| Producer `set_intra_block(id)` | Increments peer counter |
|-------------------------------|-------------------------|
| Cube set `id` (0–15) | Vec0 counter[`id`] |
| Cube set `id` (16–31) | Vec1 counter[`id-16`] |
| Vec0 set `id` (0–15) | Cube counter[`id`] |
| Vec1 set `id` (0–15) | Cube counter[`id+16`] |

`wait_intra_block(id)` decrements **own** counter[`id`] (stalls if 0).

**Balanced** ⇔ all Cube/Vec0/Vec1 counters return to 0 (start at 0), and total sets == total waits across the block.

See also: `../isa_mapping/pto_isa_sync.md`. Wrapper expansion tables: [reference.md](reference.md).

## Workflow

Copy and track:

```
Progress:
- [ ] 1. Scope: files, FIFO_MODE / macros, case params (S1, TILE_S1, preload, …)
- [ ] 2. Inventory sync sites (direct + wrappers)
- [ ] 3. Expand wrappers → (core, op, id) events with loop multiplicity
- [ ] 4. Simulate counters (script or equivalent)
- [ ] 5. Report per-core counts, per-flag Δ, residual, hang risk
```

### 1. Scope

Identify:
- Target kernel / helpers (`compute_*`, `runTFA`, …)
- Compile gates: `__DAV_CUBE__` / `__DAV_VEC__`, `FIFO_MODE`, `USE_*_PATH`
- Runtime params that change iteration counts (e.g. `num_tiles = S1/TILE_S1`)

### 2. Inventory sync sites

Search for:
- Direct: `set_intra_block`, `wait_intra_block`
- Wrappers: `TSync_Custom::{allocate,record,wait,free}`, `TMPipe`/`TPipe` `prod.allocate/record`, `cons.wait/free`, `TPUSH`/`TPOP`/`TFREE`
- Lifecycle: pipe **ctor** `cons.free()`, **dtor** `prod.allocate()`, kernel-tail **pending** drains

Attribute each call to **Cube**, **Vec0**, or **Vec1** (Vec code usually runs on both subblocks).

### 3. Expand to events

Convert each call into one or more events `(core, op, id)` using [reference.md](reference.md).

Account for:
- Loop / tile / sub_tile multiplicity
- Conditional sync (`should_wait_consumption`, `should_notify_consumption`, `tile_id >= N`)
- Dual-ID Cube patterns: often `id` **and** `id+16`

### 4. Simulate

Prefer the script:

```bash
python3 scripts/check_balance.py events.json
# or pipe JSON lines:
python3 scripts/check_balance.py --stdin < events.jsonl
```

Event JSON schema (array or JSONL):

```json
{"core": "cube"|"vec0"|"vec1", "op": "set"|"wait", "id": 0}
```

Or build events in a small Python driver that mirrors the kernel schedule, then call `check_balance.simulate(events)`.

### 5. Report format

```markdown
## Verdict: BALANCED | UNBALANCED

### Per-core instruction counts
| Core | set | wait |
|------|----:|-----:|
| Cube |  |  |
| Vec0 |  |  |
| Vec1 |  |  |
| Σ    |  |  |

### Channel check (set_target − wait)
| Flag / channel | ready Δ | free Δ | OK? |
|----------------|--------:|-------:|-----|

### Residual counters (nonzero = imbalance)
- Cube: {...}
- Vec0: {...}
- Vec1: {...}

### Hang risk
- Residual **> 0** (extra SETs): leftover credits, usually no hang
- Residual **< 0** or unmatched WAITs: **hang / deadlock risk**
```

## Decision guide

| Finding | Meaning | Typical fix |
|---------|---------|-------------|
| Extra Vec `free` vs Cube `allocate` | Leftover free credits | Drain `allocate()` at kernel end, or skip last N frees |
| Extra Cube `record` vs Vec `wait` | Consumer never waited | Missing `TPOP`/`wait`, or gated incorrectly |
| Ctor `free` without dtor/pending `allocate` | Startup credit not drained | Match TMPipe dtor / pending drain pattern |
| Only one of `id` / `id+16` on Cube | Dual-vec asymmetry bug | Cube must set/wait **both** for C2V combine |

## Do not

- Treat raw source `set` count == `wait` count as balanced (ignore Cube↔Vec ID mapping)
- Count Vec code once (must count **Vec0 + Vec1**)
- Ignore ctor / dtor / pending drains
- Confuse `set_flag`/`wait_flag` (intra-core events) with `set_intra_block`/`wait_intra_block`
