# Results

Generated PTX, SASS, summaries, and optional ULP outputs are written here by `../inspect_div.py`.

Captured GB10 / `sm_121` files currently include:

- `disasm_report_sm_121.md`: compile switches, SASS excerpts, and IEEE divide algorithm notes.
- `summary_sm_121.txt`: PTX and SASS lines matching division, reciprocal, multiply, and FMA instructions.
- `ulp_sm_121.txt`: ULP comparison for the fast, IEEE, explicit reciprocal, and refined kernels.
- `div_fast_sm_121.ptx` / `div_fast_sm_121.sass`: generated fast-math compiler output.
- `div_ieee_sm_121.ptx` / `div_ieee_sm_121.sass`: generated IEEE-compatible compiler output.