# Development Journeys Index

Case studies documenting real development experiences, including problems encountered, iteration process, and lessons learned.

## Available Journeys

| Journey | Topic | Key Lessons |
|---------|-------|-------------|
| [TFILLPAD Custom PadValue](tfillpad-custom-padvalue.md) | Adding custom float padding | Bit encoding, prompt iteration, hidden bugs |
| [CPU Sim TASSIGN Aliasing](cpusim-tassign-aliasing.md) | Memory aliasing in simulator | Pointer design, thread isolation, multi-core |
| [TPUSH/TPOP Design](tpush_tpop_design.md) | Cross-core Cube↔Vector communication | Split axis placement, 1:2 layout, platform differences |

## Why Journeys?

Journeys capture:
- **Real problems** encountered during development
- **Iteration process** showing how solutions evolved
- **Bugs discovered** and how they were found
- **Lessons learned** to avoid repeating mistakes

## How to Use

1. Read when facing similar problems
2. Learn from iteration patterns
3. Understand the "why" behind design decisions
4. Avoid known pitfalls

## Journey Template

When documenting a new journey:

```markdown
# [Feature]: A Development Journey

## Problem Statement
What needed to be solved?

## Development Timeline
### Iteration 1: ...
### Iteration 2: ...
...

## Bugs Found
What issues were discovered?

## Final Solution
What was implemented?

## Lessons Learned
What should future developers know?
```

## Cross-References

- → [Instructions](../instructions/INDEX.md)
- → [Testing](../testing/INDEX.md)
- → [Architecture](../architecture/INDEX.md)
