# Intra-block Sync Balance — Reference

## ID mapping (A5 mix-mode)

```
Vec0 set(id 0..15) ──► Cube wait/counter(id)
Vec1 set(id 0..15) ──► Cube wait/counter(id+16)

Cube set(id 0..15)  ──► Vec0 wait/counter(id)
Cube set(id 16..31) ──► Vec1 wait/counter(id-16)
```

Semaphore: 4-bit (0–15). Overflow/underflow beyond that is undefined / hang territory.

## Common wrapper expansions (`TSync_Custom` / `TMPipe`)

`FlagID` below is the pipe/sync base (even IDs typical: 0,2,4,6). Free channel uses `FlagID+1`.

### C2V (Cube → Vec), e.g. Acc→UB / QK / PV

| API | Who runs | Expands to |
|-----|----------|------------|
| `record()` | Cube | `set(FlagID)`, `set(FlagID+16)` |
| `wait()` | each Vec | `wait(FlagID)` |
| `allocate()` | Cube | `wait(FlagID+1)`, `wait(FlagID+1+16)` |
| `free()` | each Vec | `set(FlagID+1)` |

Pipes: often producer `PIPE_FIX`, consumer wait `PIPE_V` (UB) or `PIPE_MTE2` (GM). Pipe does **not** change ID mapping.

### V2C (Vec → Cube), e.g. UB→L1 / P softmax→PV

| API | Who runs | Expands to |
|-----|----------|------------|
| `record()` | each Vec | `set(FlagID)` |
| `wait()` | Cube | `wait(FlagID)`, `wait(FlagID+16)` |
| `allocate()` | each Vec | `wait(FlagID+1)` |
| `free()` | Cube | `set(FlagID+1)`, `set(FlagID+1+16)` |

### `TPUSH` / `TPOP` / `TFREE` (TMPipe)

- `TPUSH`: if `isAllocate` → `prod.allocate()`; if `isRecord` → `prod.record()`
- `TPOP`: if `isWait` → `cons.wait()`; if `pop` requests free and `isFree` → `cons.free()` (GM often frees here; **VEC/MAT FIFO** often `pop` returns false → free via `TFREE`)
- `TFREE`: if `isFree` → `cons.free()`

### Lifecycle credits

| Site | Typical effect |
|------|----------------|
| `TMPipe` ctor `cons.free()` | One free credit per consumer side (Vec for C2V, Cube for V2C) |
| Kernel pending drain `prod.allocate()` | Consume leftover frees after sparse notify |
| `TMPipe` dtor `prod.allocate()` | Drain remaining ctor / pending credits |

## Channel balance check

For C2V flag `F`:

- ready: `cube_set[F] == vec0_wait[F]` and `cube_set[F+16] == vec1_wait[F]`
- free: `vec0_set[F+1] == cube_wait[F+1]` and `vec1_set[F+1] == cube_wait[F+1+16]`

For V2C flag `F`:

- ready: `vec0_set[F] == cube_wait[F]` and `vec1_set[F] == cube_wait[F+16]`
- free: `cube_set[F+1] == vec0_wait[F+1]` and `cube_set[F+1+16] == vec1_wait[F+1]`

## FA kernel flag layout (example)

| Flag | Name | Direction |
|------|------|-----------|
| 0 / 1 | `BUF0_QK_READY` | C2V |
| 2 / 3 | `BUF1_SM_READY` | V2C |
| 4 / 5 | `UPDATE_READY` | C2V |
| 6 / 7 | `UB_BUF_READY` | C2V (allocate/free only in some paths) |

## Example residual (before drain)

`ubBufSync.free()` every tile, `allocate()` only when `tile_id >= 2`:

- residual Cube `{7: +2, 23: +2}` → leftover free credits
- fix: Cube `allocate()` × `min(num_tiles, 2)` at kernel end
