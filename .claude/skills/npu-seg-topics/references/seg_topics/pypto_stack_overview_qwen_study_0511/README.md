# PyPTO Qwen3 Regression — A5 (Ascend 950)

> Last regression: **2026-05-11** · Source: `pto-b10` (`happybot@192.168.0.106`)
> Model: `qwen3_32b_decode` (decode-only path)
> Target: **A5** backend

## Contents

- `report/memory_after_AllocateMemoryAddr.txt` — Memory allocation report (17 incore functions)
- `orchestration/qwen3_decode.cpp` — Orchestration wrapper

## Key Numbers

- **17 incore functions** (0–16), pure-AIC / pure-AIV split
- **30 compiler passes** (00_frontend → 29_after_Simplify)

## Source

All files pulled from `~/pypto/qwen3_a5/` on pto-b10 after a full rebuild (May 11, 2026).
