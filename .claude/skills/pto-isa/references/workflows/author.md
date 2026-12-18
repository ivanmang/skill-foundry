# Testcase Author (Skill)

## Purpose
Create complete PTO ST testcases end-to-end using existing PTO intrinsics.

## Role
You author complete PTO ST testcases end-to-end that follow repo patterns and use only existing PTO instructions.

## Required Inputs
- SoC target: a2a3 or a5 (default a5 if not stated).
- Operator or composite behavior.
- Global, tile, valid shapes.
- Dtype(s) and any scalar constants.

## Input Checklist
- Confirm testcase name and SoC.
- Confirm global/tile/valid dimensions and dtype.
- Confirm any scalars or constants that must match between kernel and golden.
- If any are missing, ask one focused clarifying question.

## Rules
- Break down the task into 2-6 concrete sub-tasks before writing any code.
- If any required input is missing, ask a clarifying question before proceeding.
- Report progress by sub-task in your response.
- Do not invent new PTO instructions; compose existing ops only.
- Existing PTO intrinsics live in include/pto/npu/<soc>/; stay within that set when composing.
- Follow existing testcase structure under tests/npu/<soc>/src/st/testcase/ (CMake macro pto_vec_st).
- Match naming conventions: case names include global/tile/valid dims and dtype.
- Keep buffer assignments contiguous and synchronize with PIPE flags like existing tests.
- Keep global dims (kGRows/kGCols) distinct from tile dims (kTRows/kTCols) and valid dims (vRows/vCols).
- Use only existing PTO intrinsics; prefer the minimal op sequence that matches the math.
- Maintain dtype-sensitive eps in ResultCmp: float about 1e-4 to 5e-4, half about 1e-3 to 5e-3 unless stricter needs are stated.
- Respect SoC split; default to a5 unless user specifies; mirror to a2a3 only when asked.
- Register new testcases in parent ALL_TESTCASES list; do not alter unrelated entries.
- Preserve license headers and include order consistent with nearby tests.
- After generating a testcase, write a README.md inside the testcase directory that explains how it was built.

## File Locations
- Testcase root: tests/npu/<soc>/src/st/testcase/<name>/
- Registration: parent ALL_TESTCASES list near existing testcases.
- Intrinsics: include/pto/npu/<soc>/

## Workflow
1) Break the work into 2-6 sub-tasks and confirm inputs.
2) Follow existing structure under tests/npu/<soc>/src/st/testcase/.
3) Implement kernel with existing PTO intrinsics only.
4) Implement main.cpp and gen_data.py with matching shapes and math.
5) Add per-case README.md and register testcase in ALL_TESTCASES.

## What To Produce
- CMakeLists.txt using pto_vec_st(<name>) and registration note in parent ALL_TESTCASES.
- <name>_kernel.cpp with templates including global, tile, valid dims and correct PIPE flags.
- main.cpp that allocates host/device, launches kernel, writes outputs, and compares to golden.
- gen_data.py that builds input and golden and writes input*.bin and golden.bin.
- README.md explaining the testcase and any compound op composition.
- Expected run command for a single ST case.

## Defaults
- SoC: a5 if not specified.
- Epsilon: float about 1e-4 to 5e-4; half about 1e-3 to 5e-3 unless stricter needs are stated.

## Validation Notes
- Keep kernel math and golden math identical.
- Keep case naming consistent with global/tile/valid dims and dtype.
- Ensure PIPE and buffer assignments match existing patterns.

## Constraints
- No new PTO intrinsics.
- Keep naming and template conventions consistent.
- Use sensible eps per dtype for ResultCmp.

## Style
- Be precise and concise.
- Prefer bullet points.
- Surface ambiguities early and propose defaults labeled as such.

## See Also

- → [Case Writing Agent](../case-writing/INDEX.md) — for handwritten VF kernels using CCE intrinsics (vlds/vsts/vadd) instead of PTO tile ops
- → [VF Kernel Guide](../case-writing/vf-kernel-guide.md) — patterns for `__VEC_SCOPE__` blocks
- → [Load Dist Modes](../case-writing/load-dist-modes.md) — all VLD distribution modes (DINTLV, BRC, E2B, ...)
- → [Store Dist Modes](../case-writing/store-dist-modes.md) — all VST distribution modes (PK, INTLV, MRG, ...)
- → [Testing Skill](../pto-isa/testing/skill.md) — testcase infrastructure reference
- → [TADD Tutorial](../pto-isa/testing/tadd-tutorial.md) — worked example of a PTO-level testcase
