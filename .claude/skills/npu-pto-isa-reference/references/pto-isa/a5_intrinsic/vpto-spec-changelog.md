# VPTO Spec — Changelog & Open Discussion

> Tracks all changes from the original `vpto-spec.md` (2026-03-21) to the current
> draft, and highlights open design questions that need team discussion.
>
> Updated: 2026-03-23

---

## Changelog

### v1.1 (2026-03-23) — Math Definitions & Intrinsic Alignment

**Source:** Cross-referencing `vpto-spec.md` against `a5_intrinsic_ir.md` (the
CCE builtin intrinsics reference derived from `__clang_cce_vector_intrinsics.h`).

#### Fixes

| ID | Area | Change | Rationale |
|---|---|---|---|
| C1 | Load | Separated `pto.vgatherb` (VGATHERB, block-gather at 32B granularity) from new `pto.vgather2` (VGATHER2, element-level gather). | These are different ISA instructions with different semantics. VGATHERB gathers 32B-aligned blocks; VGATHER2 gathers individual elements by per-lane index. The original spec only had VGATHERB. |
| C2 | Reduction | `pto.vcmax` and `pto.vcmin` now return two results: `%result` (max/min value) and `%index` (argmax/argmin lane index). | The intrinsic `vcmax`/`vcmin` always returns both value and index. The original VPTO spec only returned the value, losing the index information. |
| C3 | Reduction | Removed `u8`/`s8` from `pto.vreduce_group` accepted types. Now only `u16, s16, u32, s32, f16, f32`. | The VPTO op description claimed u8/s8 support, but the ISA inventory (`VCGADD`/`VCGMAX`/`VCGMIN`) only lists u16+ types. The intrinsic doc confirms: no i8/u8 for group reduction. |
| C4 | Reduction | Added "output width remark" to `pto.vcadd` and `pto.vreduce_group`. | The ISA accumulator widens for narrow inputs: u16/s16 → u32/s32 result. u32/s32/f16/f32 → same-width result. This was implicit in the original spec's vague "ISA reduction width" comment; now explicit with a per-type table. |
| C5 | Store | Added `pto.vscatterb` (VSCATTERB, element scatter) and `pto.vsstb` (VSSTB, block-strided store). Added to store inventory. | Present in the intrinsic layer (`vscatter`, `vsstb`) but missing from the original VPTO spec entirely. VSSTB is the store counterpart of VSLDB. |
| C6 | Load/Store | Added `pto.vlds_dual` (DINTLV dual-destination load) and `pto.vsts_dual` (INTLV dual-source interleaving store). | Original spec said "Any dual-destination distribution is outside this A5 profile." But DINTLV is one of the most common load patterns in real kernels (AoS↔SoA). The intrinsic layer supports it natively. |
| C7 | Types | Added zeroing predication description and predicate bit-allocation table to `!pto.mask` section. | Original spec had no predication mode description. A5 hardware uses zeroing by default (`dst[i] = mask[i] ? op(...) : 0`). MERGING is software-emulated. This is important for correct lowering. |

#### Additions

| Area | Change |
|---|---|
| All instruction sections | Added `math:` field with formal per-lane semantics using `∀i ∈ [0, N)` notation. |
| `pto.vlds` | Added math for all 15 DIST modes (NORM, BRC_B8/B16/B32, US_B8/B16, DS_B8/B16, UNPK_B8/B16/B32, SPLT4CHN_B8, SPLT2CHN_B8/B16). |
| `pto.vsts` | Added math for NORM_B8/B16/B32, PK_B16/B32, MRG4CHN_B8, MRG2CHN_B8/B16. |
| `pto.vplds` | Added math for NORM, US, DS predicate distributions. |
| `pto.vgatherb` | Added explicit block-level math and note that it differs from VGATHER2. |
| `pto.vsldb` / `pto.vsstb` | Added block-stride math with `blk_stride = offset[31:16]`, `rep_stride = offset[15:0]`. |
| `pto.vcvt` | Added math with ROUND_MODE (R/A/F/C/Z), SAT_MODE, PART_MODE (EVEN/ODD) descriptions. |
| `pto.vsqueeze` | Added compress/expand math for squeeze (VSQZ) and unsqueeze (VUSQZ). |
| `pto.vbitsort` | Added per-iteration sort math with tie-breaking rule. |
| `pto.vhistogram` | Added per-bin count math for distribution (DHISTv2) and cumulative (CHISTv2). |

---

## Open Discussion Items

### D1: Should `pto.vthread_fetch` / `pto.vparam_buffer` / `pto.vloop` be user-visible?

**Current state in VPTO spec:** These three ops are explicitly modeled with full
SSA contracts:

- `pto.vthread_fetch` covers `VFI` / `VF` / `VF_SIMT` / `VFI_RU` / `VF_RU`
- `pto.vparam_buffer` covers `PUSH_PB` / `RELEASE_PBID`
- `pto.vloop` covers `VLOOPv2`

**How CCE/AscendC actually works:**

At the CCE intrinsic level, none of these are user-visible. The user writes
vector code inside a `vf_scope` region (or equivalent kernel body), and:

1. **Parameters are auto-captured** — the user does not manually push parameters
   into a parameter buffer. The compiler identifies which shared registers are
   live at the VF boundary and generates `PUSH_PB` instructions automatically
   during bisheng lowering.

2. **VF/VFI instructions are compiler-generated** — the user does not explicitly
   launch vector threads. The ccec/bisheng compiler emits `VFI`/`VF` as part of
   lowering the `vf_scope` region. The user just writes the vector body.

3. **VLOOPv2 is compiler-generated** — hardware loops are not user-controlled.
   The compiler's loop analysis decides when to use `VLOOPv2` vs software loops
   based on trip count, nesting, and constraint satisfaction (no SJUMP/SJUMPI/SEND
   inside the body, no post-update of bound register, etc.).

**Question:** If the user never touches these, should they be in the VPTO spec
at all? Or should the spec only describe them as compiler-internal lowering
targets?

**Options:**

| Option | Description | Pro | Con |
|---|---|---|---|
| A: Keep as-is | Full SSA contract for VF/PB/VLOOP | Complete ISA coverage; useful for compiler writers | Misleads users into thinking they need to use these |
| B: Move to appendix | Document them but mark as "compiler-internal, not user-facing" | Clear separation of user-visible vs internal ops | Still in the spec, might cause confusion |
| C: Remove entirely | Only document the user-visible subset | Clean user-facing spec | Loses information for compiler developers |
| D: Two-tier spec | Split into "User-Facing VPTO" and "Full ISA VPTO" sections | Best of both worlds | More complex document structure |

**Recommendation:** Option B or D. The information is valuable for compiler
developers working on bisheng lowering, but kernel writers should not have to
think about `PUSH_PB` or `VFI`. A clear "compiler-internal" label would
prevent confusion.

### D2: What replaces VF/PB/VLOOP at the user level?

If we hide the raw VF/PB/VLOOP ops, we need to define what users see instead.
In the CCE model:

```
// User writes:
vf_scope {
    // vector body — vld, vadd, vst, etc.
}

// Compiler generates:
PUSH_PB <shared_regs>     // auto-captured
VFI <target>, <body_len>  // generated
  // vector body
VLOOPv2 <count>, <len>    // if loop is eligible
```

**Question:** Should VPTO define a `pto.vf_scope` region op that abstracts
over VF + PB + VLOOP, with the compiler free to lower it however it wants?
Or should we keep the current approach where these are explicit low-level ops?

### D3: `pto.vaddr_gen` (VAG) — User-visible or compiler-internal?

Similar question to D1. In the CCE model, the user configures address registers
via MicroAPI calls (e.g., setting loop strides). The `VAG` instruction is
generated by the compiler. But `VAG` is closer to the user-visible boundary
than `VFI`/`PUSH_PB` because the user does think about address progression
patterns.

**Current assessment:** Likely should stay user-visible, but needs discussion.

### D4: `pto.vspr_store` (SPRSTI/SPRSTS/SPRCLR) — User-visible?

SPR store/clear operates on the `AR` (address register) special register. In
the CCE model, users don't directly store/clear the AR — the compiler manages
it. But there may be advanced use cases where users need explicit AR control.

**Current assessment:** Borderline. Probably compiler-internal for most users.

### D5: `pto.vmove_ub` (MOV_UB_TO_UB) — User-visible?

UB-to-UB block move is a DMA-like operation within the vector tile buffer. It's
not a typical compute instruction. Some kernel patterns use it for data
reorganization, but it's more of a compiler optimization target than a
user-facing primitive.

**Current assessment:** Probably compiler-internal.

### D6: Vector arithmetic — When will VPTO cover compute ops?

The VPTO spec currently says "Vector Arithmetic Inventory: No additional A5
VecCore instructions are listed in this category." This means all compute
operations (vadd, vmul, vcmp, vsel, vexp, etc.) have no VPTO IR representation.

The intrinsic layer (`a5_intrinsic_ir.md`) documents 50+ arithmetic, bitwise,
unary, transcendental, compare, select, and fused operations.

**Question:** Is the VPTO spec intentionally deferred on arithmetic, or is this
a gap that should be filled? If arithmetic ops will be added, should they follow
the same detailed format (covered ISA mnemonics, syntax, math, semantics) or
a more compact table format given the volume?

### D7: Sync ops — Are these user-visible or runtime-managed?

`pto.vset_flag` / `pto.vwait_flag` / `pto.vget_buf` / `pto.vrls_buf` are
scalar-side synchronization primitives. In many programming models, sync is
handled by the runtime or compiler pipeline scheduling, not by the user.

**Question:** Should these be user-visible, or should the user use a
higher-level synchronization model (barriers, events, etc.) with the compiler
lowering to flag ops?

---

## Summary of User-Visibility Assessment

| Op | ISA | User-Visible? | Notes |
|---|---|---|---|
| `pto.vset_flag` | SET_CROSS_CORE_V etc. | Discuss (D7) | Sync — may be runtime-managed |
| `pto.vwait_flag` | WAIT_FLAG_DEV_V etc. | Discuss (D7) | Sync — may be runtime-managed |
| `pto.vget_buf` | GET_BUF_V etc. | Discuss (D7) | Buffer resource — may be runtime-managed |
| `pto.vrls_buf` | RLS_BUF_V etc. | Discuss (D7) | Buffer resource — may be runtime-managed |
| `pto.vthread_fetch` | VFI/VF/VF_SIMT etc. | **No** (D1) | Compiler-generated from vf_scope |
| `pto.vparam_buffer` | PUSH_PB/RELEASE_PBID | **No** (D1) | Compiler auto-captures params |
| `pto.vloop` | VLOOPv2 | **No** (D1) | Compiler decides hw loop eligibility |
| `pto.vaddr_gen` | VAG | Probably yes (D3) | User thinks about address patterns |
| `pto.vspr_store` | SPRSTI/SPRSTS/SPRCLR | Probably no (D4) | Compiler manages AR |
| `pto.vmove_ub` | MOV_UB_TO_UB | Probably no (D5) | Compiler optimization target |
| `pto.vlds` / stores | VLD/VST etc. | **Yes** | Core user-facing memory ops |
| `pto.vcadd` etc. | VCADD etc. | **Yes** | Core user-facing reduction ops |
| `pto.vcvt` | VCVT* | **Yes** | Core user-facing conversion ops |
| `pto.vbitsort` | VBS32 | **Yes** | User-facing sort primitive |
| `pto.vmrgsort4` | VMS4v2 | **Yes** | User-facing merge-sort primitive |
| `pto.vhistogram` | DHISTv2/CHISTv2 | **Yes** | User-facing histogram primitive |

---

*Document Version: 1.0*
*Updated: 2026-03-23*
