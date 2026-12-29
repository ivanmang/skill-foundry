#!/usr/bin/env python3
"""P3 — semantic diff, three-way view, and prose-edit reconciliation.

Powers the dual-editing model: IR is canonical, prose is a rendered view. An
edit to either side produces a three-way view (IR before/after + prose
before/after) with semantic changes separated from cosmetic ones. Editing prose
goes through `reconcile`: parse back to IR, apply what maps cleanly, surface the
rest as conflicts for the AI/human to resolve.

Usage:
  python3 -m skill_foundry.lib.diff_skill <before.ir.json> <after.ir.json>
  python3 -m skill_foundry.lib.diff_skill --reconcile <before.ir.json> <edited.md>
"""

from __future__ import annotations

import difflib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from skill_foundry.lib import parse_skill, render_skill

_SEMANTIC_TOP = (
    "trigger",
    "boundary",
    "contract",
    "procedure",
    "relations",
    "provenance",
)


@dataclass
class Change:
    path: str
    kind: str  # added | removed | changed
    before: object
    after: object

    @property
    def semantic(self) -> bool:
        return is_semantic(self.path)

    def line(self) -> str:
        tag = "SEMANTIC" if self.semantic else "cosmetic"
        return f"[{tag}] {self.kind:<7} {self.path}:\n    - {self.before!r}\n    + {self.after!r}"


def is_semantic(path: str) -> bool:
    if path == "identity.name" or path.startswith("identity.name."):
        return True
    return path.split(".")[0] in _SEMANTIC_TOP


def diff_dict(before: dict, after: dict, path: str = "") -> list[Change]:
    """Recursive structural diff of two IR objects (lists compared atomically)."""
    changes: list[Change] = []
    for k in sorted(set(before) | set(after)):
        p = f"{path}.{k}" if path else k
        if k not in before:
            changes.append(Change(p, "added", None, after[k]))
        elif k not in after:
            changes.append(Change(p, "removed", before[k], None))
        elif isinstance(before[k], dict) and isinstance(after[k], dict):
            changes += diff_dict(before[k], after[k], p)
        elif before[k] != after[k]:
            changes.append(Change(p, "changed", before[k], after[k]))
    return changes


def three_way(before_ir: dict, after_ir: dict) -> dict:
    """Three-way view: semantic + cosmetic IR deltas, plus the rendered prose diff."""
    changes = diff_dict(before_ir, after_ir)
    pb = render_skill.render_skill(before_ir)
    pa = render_skill.render_skill(after_ir)
    return {
        "semantic_changes": [c for c in changes if c.semantic],
        "cosmetic_changes": [c for c in changes if not c.semantic],
        "prose_diff": list(
            difflib.unified_diff(pb.splitlines(), pa.splitlines(), lineterm="")
        ),
    }


def _touches(path: str, fields: set[str]) -> bool:
    return any(path == f or path.startswith(f + ".") for f in fields)


def reconcile(ir_before: dict, prose_after: str) -> dict:
    """Reconcile a hand-edited prose view back into the IR.

    Parses the prose (best-effort), diffs the semantic fields against the
    previous IR, and splits the result into cleanly-applied changes vs conflicts
    (fields the parser could not recover and therefore need resolution).
    """
    parsed = parse_skill.parse_skill(prose_after)
    ir_after = parsed["ir"]
    changes = [c for c in diff_dict(ir_before, ir_after) if c.semantic]
    conflict_fields = {u["field"] for u in parsed["unrecovered"]}
    applied = [c for c in changes if not _touches(c.path, conflict_fields)]
    conflicted = [c for c in changes if _touches(c.path, conflict_fields)]
    return {
        "ir": ir_after,
        "completeness": parsed["completeness"],
        "applied_changes": applied,
        "conflicts": parsed["unrecovered"],
        "conflicted_changes": conflicted,
    }


# ── CLI ──────────────────────────────────────────────────────────────────────
def _print_three_way(res: dict) -> None:
    print("== semantic changes ==")
    if res["semantic_changes"]:
        for c in res["semantic_changes"]:
            print(c.line())
    else:
        print("(none)")
    print("\n== cosmetic changes ==")
    if res["cosmetic_changes"]:
        for c in res["cosmetic_changes"]:
            print(c.line())
    else:
        print("(none)")
    print("\n== prose diff ==")
    for ln in res["prose_diff"]:
        print(ln)


def _print_reconcile(res: dict) -> None:
    print(f"completeness: {res['completeness']}")
    print("\n== applied (clean) ==")
    if res["applied_changes"]:
        for c in res["applied_changes"]:
            print(c.line())
    else:
        print("(none)")
    print("\n== conflicts (need resolution) ==")
    if res["conflicts"]:
        for u in res["conflicts"]:
            print(f"  - {u['field']}: {u['reason']}")
    else:
        print("(none)")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--reconcile":
        if len(argv) < 3:
            print("usage: --reconcile <before.ir.json> <edited.md>")
            return 2
        ir = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        prose = Path(argv[2]).read_text(encoding="utf-8")
        _print_reconcile(reconcile(ir, prose))
    else:
        if len(argv) < 2:
            print(__doc__)
            return 2
        before = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
        after = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        _print_three_way(three_way(before, after))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
