# Ascend C Conditional Rescaling Debugging Skill

## Purpose

This skill helps debug FlashAttention-4 conditional rescaling optimization when kernel and golden data implementations diverge.

## When to Use

Use this skill when:
- ✅ FlashAttention kernel output differs from golden reference
- ✅ Conditional rescaling produces inconsistent results
- ✅ Multi-vector core coordination issues
- ✅ Cross-core synchronization mismatches

## Quick Start

### 1. Load the Skill
```
The skill will be automatically loaded when you encounter FlashAttention debugging tasks.
```

### 2. Identify the Problem
Read [conditional-rescaling-quick-ref.md](conditional-rescaling-quick-ref.md) for:
- Common symptoms
- Decision granularity table
- AND vs ANY logic truth table
- Quick diagnostic commands

### 3. Follow the Workflow
Read [conditional-rescaling-debug.md](conditional-rescaling-debug.md) sections:
1. Root Cause Analysis Framework
2. Solution Implementation Checklist
3. Code Examples
4. Common Pitfalls

### 4. Reference the Session Log
Read [session-log-2026-04-02.md](session-log-2026-04-02.md) for:
- Detailed debugging process
- Implementation challenges
- Validation steps

## Key Files

| File | Purpose | When to Read |
|------|---------|--------------|
| [conditional-rescaling-quick-ref.md](conditional-rescaling-quick-ref.md) | Fast lookup, tables, commands | First - to identify issue |
| [conditional-rescaling-debug.md](conditional-rescaling-debug.md) | Comprehensive guide, examples | When implementing fix |
| [simulation-skip-rescale-debug.md](simulation-skip-rescale-debug.md) | A5 simulation-first debug workflow | When debugging mixed skip/rescale behavior |
| [session-log-2026-04-02.md](session-log-2026-04-02.md) | Real debugging session | For detailed reference |

## Most Common Issue

**Problem:** Kernel-golden divergence in global_max update

**Symptoms:**
- Different global_max values between kernel and golden
- Unexpected skip behavior
- Numerical divergence in exp_max

**Quick Fix:**
1. Check decision granularity (vec-core=64, warp=128)
2. Verify AND logic for warp skip
3. Update golden to match kernel granularity

See [conditional-rescaling-quick-ref.md](conditional-rescaling-quick-ref.md) for immediate solution.

## Contributing

To extend this skill:
1. Add new debugging patterns to `conditional-rescaling-debug.md`
2. Update truth tables in `conditional-rescaling-quick-ref.md`
3. Add new session logs as `session-log-YYYYMMDD.md`

---

**Last updated:** April 2, 2026