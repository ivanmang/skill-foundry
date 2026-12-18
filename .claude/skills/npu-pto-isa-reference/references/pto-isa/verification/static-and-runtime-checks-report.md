# Static and Runtime Checks Report — PyPTO + PTO-ISA

> Generated: 2026-05-13
> Scope: `~/pypto` (compiler), `~/pto-isa-ptoas-st` (ISA specs + tests)

---

## 1. Static Checks (Compile-Time / IR Verification)

### 1.1 C++ Property Verifiers (`include/pypto/ir/verifier/`)

The compiler contains a full IR verification framework built around the `PropertyVerifier` base class. Each verifier implements a specific structural or semantic check on the IR `Program`. Verifiers are registered and run automatically by `PassPipeline` at designated phases (before/after each pass).

| # | Verifier | What it checks |
|---|----------|---------------|
| 1 | `SSAPropertyVerifier` | SSA form correctness: single assignment, no name shadowing, yield presence/count, scope violations |
| 2 | `TypeCheckPropertyVerifier` | Type correctness: dtype/shape/kind mismatches, scalar conditions, loop ranges, bool conditions |
| 3 | `NoNestedCallPropertyVerifier` | No `Call` expressions inside call args, if/while conditions, for ranges, binary/unary expressions |
| 4 | `NormalizedStmtStructurePropertyVerifier` | Statement structure normalization |
| 5 | `NoRedundantBlocksPropertyVerifier` | No `SeqStmts` with single child or nested `SeqStmts` |
| 6 | `SplitIncoreOrchPropertyVerifier` | Split incore/orchestration invariants |
| 7 | `ClusterOutlinedPropertyVerifier` | Cluster outlining correctness |
| 8 | `HierarchyOutlinedPropertyVerifier` | Hierarchy outlining correctness |
| 9 | `HasMemRefsPropertyVerifier` | Memory references exist where required |
| 10 | `IncoreTileOpsPropertyVerifier` | Incore tile operation validity |
| 11 | `MixedKernelExpandedPropertyVerifier` | No mixed Cube+Vector tile ops in InCore; cross-core tpop bridge memory |
| 12 | `AllocatedMemoryAddrPropertyVerifier` | Non-DDR MemRefs have valid addresses; memory usage ≤ platform buffer limits |
| 13 | `TileOps2DPropertyVerifier` | All tile ops (except load/store/reshape) operate on ≤2D tiles |
| 14 | `BreakContinuePropertyVerifier` | break/continue only in sequential/while loops; illegal in parallel/unrolled loops |
| 15 | `InlineFunctionsEliminatedPropertyVerifier` | No `FunctionType::Inline` or `Call` to inline functions survives post-pass-01 |
| 16 | `TileMemoryInferredPropertyVerifier` | All `TileType` variables in InCore have `memory_space_` set |
| 17 | `UseAfterDefPropertyVerifier` | Every Var reference is dominated by a definition (param, loop var, iter_arg, assign) |
| 18 | `StructuredCtrlFlowPropertyVerifier` | No break/continue in InCore/AIC/AIV function bodies |
| 19 | `OutParamNotShadowedPropertyVerifier` | Out/InOut params not reassigned via tensor.create/tensor.full |
| 20 | `NoNestedInCorePropertyVerifier` | No `ScopeStmt(InCore)` nested inside another |
| 21 | `InOutUseValidPropertyVerifier` | RFC #1026: post-CFG-read restriction on InOut vars (no read after InOut call) |
| 22 | `PipelineLoopValidPropertyVerifier` | `ForKind::Pipeline` ⇔ `hasAttr("pipeline_stages")` bidirectional invariant |
| 23 | `PipelineResolvedPropertyVerifier` | No `ForKind::Pipeline` survives downstream of `CanonicalizeIOOrder` |
| 24 | `CallDirectionsResolvedPropertyVerifier` | Every non-builtin `Call` has populated `arg_directions` consistent with callee `param_directions` |
| 25 | `TileTypeCoherencePropertyVerifier` | TileType canonical encoding: implicit TileView stored as nullopt |
| 26 | `OrchestrationReferencesResolvedPropertyVerifier` | Orchestration `Call` targets exist in surrounding `Program` |
| 27 | `TensorViewCanonicalPropertyVerifier` | TensorView satisfies canonical form (RFC #1300): layout ∈ {ND, DN}, stride rules, symbolic stride support |

#### Verification Error Types (`verification_error.h`)

| Namespace | Error Codes | Category |
|-----------|------------|----------|
| `ssa::` | 1–7 | Multiple assignment, shadowing, missing yield, iter_args mismatch, scope violation, misplaced yield |
| `typecheck::` | 101–108 | Type kind mismatch, dtype/shape/size mismatch, invalid condition/range types |
| `nested_call::` | 201–206 | Call in args, if/while condition, for range, binary/unary expr |
| `break_continue::` | 301–306 | break/continue in parallel/unroll loops, outside any loop |
| `use_after_def::` | 401 | Use before definition |
| `out_param::` | 501 | Out/InOut param reassigned |

### 1.2 Diagnostic Check Registry (`diagnostic_check_registry.h`)

Advisory checks (non-fatal) registered with severity + phase:

| Check | Severity | Phase | Description |
|-------|----------|-------|-------------|
| `UnusedVariable` | Warning | Configurable | Detects unused variables |
| `UnusedControlFlowResult` | Warning | Configurable | Control flow result not consumed |
| `TileInnermostDimGranularity` | PerfHint | Configurable | Tile innermost dimension granularity (issue #1180) |

Bitset-based `DiagnosticCheckSet` allows selective enabling/disabling of checks.

### 1.3 Pass Manager Diagnostics (`python/pypto/ir/pass_manager.py`)

- **`PassManager`** wraps the C++ `PassPipeline`
- **`_format_warnings()`**: formats compiler diagnostics in gcc/clang-style with source context (filename, line, column)
- **`OptimizationStrategy`** enum controls which passes run
- Pass pipeline includes `VerificationInstrument` that runs all structural properties before/after every pass

### 1.4 IR Construction Utilities (`python/pypto/ir/utils.py`, `type.py`)

| Check | Location | What it validates |
|-------|----------|-------------------|
| `_normalize_expr()` | `utils.py` | Python int/float → IR Expr; raises `TypeError` on unsupported types |
| `resolve_cast_mode()` | `utils.py` | Validates cast mode string/int ∈ [0,6]; rejects booleans |
| `_normalize_shape()` | `utils.py` | Validates shape dims are int or Expr |
| `_tensor_type_init_wrapper()` | `type.py` | Validates TensorType construction (shape, dtype, memref) |
| `_tile_type_init_wrapper()` | `type.py` | Validates TileType construction + infers memory space from memref name prefix |
| `TensorView` / `TileView` metaclasses | `type.py` | Validates layout required when stride/valid_shape/pad provided |

### 1.5 Language-Level Validation (`python/pypto/language/typing/tensor.py`)

| Check | What it validates |
|-------|-------------------|
| `_validate_tensor_meta_call()` | Tensor() argument count, keyword validity, no duplicate args |
| `TensorMeta.__getitem__` | Subscript notation requires exactly 2, 3, or 4 elements |
| `Tensor.__init__` | Requires either (shape, dtype) for annotations or `expr` for runtime wrapping |
| `Tensor.unwrap()` | Raises `ValueError` if called on annotation-only Tensor |

### 1.6 ISA Documentation Consistency Checks (`pto-isa-ptoas-st/docs/tools/`)

| Script | Checks |
|--------|--------|
| `check_isa_consistency.py` | Header vs manifest alignment, manifest vs doc pages, EN/ZH standalone policy, SVG availability, IR Level 1/2 syntax sections, index synchronization |
| `check_virtual_manual_consistency.py` | Required manual chapters, heading presence, nav order (EN/ZH), language isolation, Appendix D matrix coverage, header-manifest alignment, matrix sync |

---

## 2. Runtime Checks (Execution-Time Validation)

### 2.1 Golden Data Generation (`python/pypto/runtime/golden_writer.py`)

- **`write_golden()`**: generates `golden.py` test harness scripts
- Handles `TensorSpec` materialization for inputs/outputs/inout
- Manages `data/in/` and `data/out/` directories
- Sets default numerical tolerances: **`rtol=1e-5`, `atol=1e-5`**
- Injects global constants and handles scalar/tensor edge cases

### 2.2 Device Execution & Validation (`python/pypto/runtime/device_runner.py`)

Core pipeline:
```
compile_and_assemble → execute_on_device → validate_golden
```

| Stage | What it does |
|-------|-------------|
| `compile_and_assemble` | Compiles IR to device binary; handles binary caching |
| `execute_on_device` | Runs via `ChipCallable`/`ChipWorker`; manages PTO-ISA submodule |
| `validate_golden` | Compares device output against golden reference using numpy.allclose with configurable tolerances |

- **PTO-ISA fallback URLs**: GitHub HTTPS → GitHub SSH → GitCode HTTPS
- Ensures PTO-ISA root exists; clones if missing

### 2.3 Test Runner (`pto-isa-ptoas-st/tests/run_cpu.py`)

- Orchestrates CMake/CTest build environment
- Validates cmake/ctest availability via `ensure_cmake_tools()`
- Runs subprocess commands with error capture and logging
- Supports verbose mode with pattern-based output filtering

### 2.4 Build Dependency Checker (`pto-isa-ptoas-st/scripts/check_build_dependencies.py`)

- Validates Ascend package versions against required constraints
- Supports operators: `>=`, `>`, `<=`, `<`, `==`
- Reads version from `version.info` files in Ascend install path
- Reports warnings (version mismatch) and errors (missing version files)

### 2.5 Runtime Worker Assertions (`python/pypto/runtime/`)

| File | Assertion |
|------|-----------|
| `worker.py:54` | `_SimplerWorker` must be available |
| `worker.py:350` | Token must be set before worker operations |
| `runner.py:362,708` | Swimlane directory must exist |
| `kernel_compiler.py:278` | `ccec` toolchain required for hardware platforms |
| `kernel_compiler.py:349` | `aarch64` toolchain required for hardware platforms |

### 2.6 A5 Simulator Test Suite (`run_st.py`)

- Command: `python3 run_st.py -r sim -v a5 -t <test>`
- Runs kernel tests on A5 CPU simulator
- Validates compiled kernels against expected outputs
- Supports regression testing across compiler versions

---

## 3. Summary Architecture

```
┌─────────────────────────────────────────────────────────┐
│                   STATIC CHECKS                         │
│                                                         │
│  ┌─────────────────┐  ┌──────────────────────────────┐  │
│  │ PropertyVerifiers│  │ DiagnosticCheckRegistry      │  │
│  │ (27 verifiers)  │  │ (3 advisory checks)           │  │
│  │ SSA, Type, CFG  │  │ Warning, PerfHint             │  │
│  │ Memory, Tile    │  │                               │  │
│  └────────┬────────┘  └──────────────┬───────────────┘  │
│           │                          │                   │
│  ┌────────▼──────────────────────────▼───────────────┐  │
│  │              PassPipeline + VerificationInstrument│  │
│  │  Runs all structural properties before/after pass │  │
│  └────────┬──────────────────────────────────────────┘  │
│           │                                              │
│  ┌────────▼────────┐  ┌──────────────────────────────┐  │
│  │ IR Construction │  │ ISA Doc Consistency Checks   │  │
│  │ Type validation │  │ header↔manifest↔docs↔SVG    │  │
│  │ Tensor/Tile API │  │ EN/ZH manual consistency     │  │
│  └─────────────────┘  └──────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│                   RUNTIME CHECKS                        │
│                                                         │
│  ┌──────────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │golden_writer │→ │device_runner │→ │validate_golden│  │
│  │(.pto → .py)  │  │(compile+exec)│  │(allclose rtol │  │
│  │              │  │              │  │ atol=1e-5)    │  │
│  └──────────────┘  └──────────────┘  └───────────────┘  │
│                                                         │
│  ┌──────────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │run_cpu.py    │  │check_build_  │  │A5 sim (run_st)│  │
│  │(CTest orchestr│  │dependencies  │  │regression     │  │
│  │              │  │(pkg versions)│  │tests           │  │
│  └──────────────┘  └──────────────┘  └───────────────┘  │
└─────────────────────────────────────────────────────────┘
```

---

## 4. Key File Locations

| Component | Path |
|-----------|------|
| Property Verifiers (C++) | `~/pypto/include/pypto/ir/verifier/verifier.h` |
| Verification Errors | `~/pypto/include/pypto/ir/verifier/verification_error.h` |
| Diagnostic Registry | `~/pypto/include/pypto/ir/verifier/diagnostic_check_registry.h` |
| Pass Manager (Python) | `~/pypto/python/pypto/ir/pass_manager.py` |
| IR Utils | `~/pypto/python/pypto/ir/utils.py` |
| Type Wrappers | `~/pypto/python/pypto/ir/type.py` |
| Tensor DSL | `~/pypto/python/pypto/language/typing/tensor.py` |
| Golden Writer | `~/pypto/python/pypto/runtime/golden_writer.py` |
| Device Runner | `~/pypto/python/pypto/runtime/device_runner.py` |
| Test Runner | `~/pto-isa-ptoas-st/tests/run_cpu.py` |
| Build Dep Checker | `~/pto-isa-ptoas-st/scripts/check_build_dependencies.py` |
| ISA Consistency | `~/pto-isa-ptoas-st/docs/tools/check_isa_consistency.py` |
| Virtual Manual Check | `~/pto-isa-ptoas-st/docs/tools/check_virtual_manual_consistency.py` |
