#!/usr/bin/env python3
"""P2 — render a Skill IR object to a human-readable `SKILL.md` (deterministic).

The inverse of the parser (P0). Given the canonical IR, produce the prose text
view that runtime agents consume. Deterministic: the same IR always yields the
same `SKILL.md` byte-for-byte.

Usage:
  python3 -m skill_foundry.lib.render_skill <skill-ir.json> [out.md]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

DESCRIPTION_MAX = 1024  # Agent Skills spec
WRAP = 78  # description block-scalar wrap width

_ACTION_VERBS = {
    "call": "Call",
    "run": "Run",
    "read": "Read",
    "write": "Write",
    "tool": "Use tool",
}


# ── small deterministic YAML helpers (no external dependency) ────────────────
def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def _description(ir: dict) -> str:
    t = ir["trigger"]
    title = ir["identity"].get("title") or ir["identity"]["name"]
    intents = [x for x in t["intents"] if x.lower() != title.lower()] or t["intents"]
    intents = ", ".join(intents) or title
    features = ", ".join(t["task_features"])
    not_for = ", ".join(ir["boundary"].get("not_for", []))
    parts = [f"{title}: {intents}."]
    if features:
        parts.append(f"Use when the task involves {features}.")
    if not_for:
        parts.append(f"Not for {not_for}.")
    desc = " ".join(parts)
    return (
        desc[: DESCRIPTION_MAX - 1].rstrip() + "…"
        if len(desc) >= DESCRIPTION_MAX
        else desc
    )


def _human_action(action: dict) -> str:
    return f"{_ACTION_VERBS.get(action['kind'], action['kind'])} `{action['ref']}`"


def _step_line(step: dict) -> str:
    s = f"**{step['step']}** — {_human_action(step['action'])}"
    if step.get("on_error"):
        s += f" (on error → `{step['on_error']['fallback']}`)"
    if step.get("terminal"):
        s += " *(terminal)*"
    return s


def _frontmatter(ir: dict) -> str:
    ident, prov, rel = ir["identity"], ir.get("provenance", {}), ir.get("relations", {})
    lines = ["---", f"name: {ident['name']}", "description: >"]
    lines += [f"  {c}" for c in _wrap(_description(ir), WRAP)]
    if ident.get("category"):
        lines.append(f"category: {ident['category']}")
    if prov.get("license"):
        lines.append(f"license: {prov['license']}")
    rel_lines: list[str] = []
    for key in ("similar_to", "specializes", "composes_with", "depends_on"):
        items = rel.get(key, [])
        if items:
            rel_lines.append(f"  {key}: [{', '.join(items)}]")
    if rel_lines:
        lines.append("relations:")
        lines += rel_lines
    for key in ("maturity", "origin", "owner"):
        if prov.get(key):
            lines.append(f"{key}: {prov[key]}")
    if prov.get("completeness"):
        lines.append(f"completeness: {prov['completeness']}")
    if prov.get("fingerprint"):
        lines.append("metadata:")
        lines.append(f"  fingerprint: {prov['fingerprint']}")
    lines.append("---")
    return "\n".join(lines)


def _body(ir: dict) -> str:
    ident, t, b, c = ir["identity"], ir["trigger"], ir["boundary"], ir["contract"]
    out = [f"# {ident['title']}", "", _description(ir), ""]

    out.append("## When to use")
    if t["intents"]:
        out.append("### Intents")
        out += [f"- {x}" for x in t["intents"]]
        out.append("")
    if t["task_features"]:
        out.append("### Task features")
        out += [f"- {x}" for x in t["task_features"]]
        out.append("")

    if b.get("not_for"):
        out.append("## When NOT to use")
        out += [f"- {x}" for x in b["not_for"]]
        out.append("")

    if t.get("exclusions"):
        out.append("## Routing exclusions")
        out += [f"- {x}" for x in t["exclusions"]]
        out.append("")

    m = t.get("match") or {}
    if m:
        out.append("## Matcher")
        out.append(f"- tier: {' → '.join(m.get('tier_order', []))}")
        kw = m.get("keyword") or {}
        out.append(f"- keyword: {kw.get('mode', 'normalized')}")
        emb = m.get("embedding") or {}
        out.append(
            f"- embedding: model={emb.get('model', '')} threshold={emb.get('threshold', 0.72)}"
        )
        jd = m.get("judge") or {}
        out.append(f"- judge: fallback={jd.get('fallback', 'lexical')}")
        out.append("")

    out.append("## Procedure")
    out += [f"{i}. {_step_line(s)}" for i, s in enumerate(ir["procedure"], 1)]
    out.append("")

    out.append("## Contract")
    out.append("| Inputs | Outputs | Preconditions | Tools |")
    out.append("|---|---|---|---|")
    out.append(
        f"| {', '.join(c['inputs'])} | {', '.join(c['outputs'])} | "
        f"{', '.join(c['preconditions']) or '—'} | {', '.join(c['tools'])} |"
    )
    out.append("")

    k = ir.get("knowledge", {})
    if k:
        out.append("## Files")
        for key, label in (
            ("references", "References"),
            ("scripts", "Scripts"),
            ("assets", "Assets"),
        ):
            items = k.get(key, [])
            if items:
                out.append(f"### {label}")
                out += [f"- {x}" for x in items]
        out.append("")

    prov = ir.get("provenance", {})
    if prov.get("source"):
        out.append("## Source")
        out.append(prov["source"])
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_skill(ir: dict) -> str:
    """Render a Skill IR dict to SKILL.md text (deterministic)."""
    return _frontmatter(ir) + "\n\n" + _body(ir)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    ir = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    text = render_skill(ir)
    if len(argv) > 1:
        Path(argv[1]).write_text(text, encoding="utf-8")
        print(f"wrote {argv[1]}")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
