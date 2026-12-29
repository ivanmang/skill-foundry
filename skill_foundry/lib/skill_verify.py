#!/usr/bin/env python3
"""P1 — verify a Skill IR against invariants V1–V8.

Per-skill static checks (V1, V3, V4, V5, V6) run on a single IR. Corpus-level
checks (V2 cycles, V8 dedupe) run over a dict of {name: ir}. V7 is an
authoring-time check on an edit (before/after), exposed as
`verify_semantic_change`.

Aligns with the existing gates:
  - V3  ~ validate_skills.py reference-integrity check
  - V6  ~ reviewer.py Phase-2 human-source provenance check

Usage:
  python3 -m skill_foundry.lib.skill_verify <skill-ir.json> [--root <skill-dir>] [--tools a,b,c]
  python3 -m skill_foundry.lib.skill_verify --corpus <dir> [--root <dir>]
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

_SEVERITY = {"error": 0, "warning": 1, "info": 2}
_SEMANTIC_FIELDS = (
    "trigger",
    "boundary",
    "contract",
    "procedure",
    "relations",
    "provenance",
)
_RISKY_KINDS = {
    "run",
    "write",
    "tool",
}  # side-effecting actions that need an escape (V5)
_KNOWN_TOOLS = {"read", "write", "bash", "tool", "call", "run"}
_LRN_RE = re.compile(r"^LRN-\d{8}-\d+", re.IGNORECASE)
_SOURCE_PREFIXES = (
    "imported",
    "skills-library",
    "cannbot",
    "transcript",
    "session",
    "log",
    "work/",
    "reports/",
)


@dataclass
class Finding:
    rule: str
    severity: str  # error | warning | info
    path: str
    message: str
    skill: str = ""

    def sort_key(self):
        return (_SEVERITY[self.severity], self.skill, self.rule, self.path)

    def line(self) -> str:
        return f"[{self.rule}] {self.severity:<7} {self.skill or '(?)'} :: {self.path} — {self.message}"


def _norm_tokens(items) -> set[str]:
    return {
        re.sub(r"[^a-z0-9]+", " ", str(x)).strip().lower()
        for x in items
        if str(x).strip()
    }


# ── per-skill checks ─────────────────────────────────────────────────────────
def _v1(ir: dict) -> list[Finding]:
    """trigger ∩ boundary = ∅ — no intent both claimed and excluded."""
    name = ir.get("identity", {}).get("name", "")
    t, b = ir.get("trigger", {}), ir.get("boundary", {})
    pos = _norm_tokens(t.get("intents", [])) | _norm_tokens(t.get("task_features", []))
    neg = _norm_tokens(t.get("exclusions", [])) | _norm_tokens(b.get("not_for", []))
    return [
        Finding("V1", "error", "trigger", f"'{tok}' is both claimed and excluded", name)
        for tok in sorted(pos & neg)
    ]


def _v3(
    ir: dict, root: Path | None, skills: set[str] | None, externals: set[str]
) -> list[Finding]:
    """every ref resolves — file refs exist, skill: targets are known."""
    name = ir.get("identity", {}).get("name", "")
    out: list[Finding] = []
    for i, step in enumerate(ir.get("procedure", [])):
        action = step.get("action", {})
        kind, ref = action.get("kind"), action.get("ref", "")
        if (
            kind in ("run", "read", "write")
            and root is not None
            and ref
            and not (root / ref).exists()
        ):
            out.append(
                Finding(
                    "V3",
                    "error",
                    f"procedure[{i}].action.ref",
                    f"dangling file ref: {ref}",
                    name,
                )
            )
    for key in ("references", "scripts", "assets"):
        for ref in ir.get("knowledge", {}).get(key, []):
            if root is not None and ref and not (root / ref).exists():
                out.append(
                    Finding(
                        "V3",
                        "error",
                        f"knowledge.{key}",
                        f"dangling file ref: {ref}",
                        name,
                    )
                )
    if skills is not None:
        for key in ("similar_to", "specializes", "composes_with", "depends_on"):
            for tgt in ir.get("relations", {}).get(key, []):
                if tgt not in skills and tgt not in externals:
                    out.append(
                        Finding(
                            "V3",
                            "error",
                            f"relations.{key}",
                            f"dangling skill ref: {tgt}",
                            name,
                        )
                    )
    return out


def _v4(ir: dict, known_tools: set[str]) -> list[Finding]:
    """contract.preconditions non-contradictory; tools are known."""
    name = ir.get("identity", {}).get("name", "")
    out: list[Finding] = []
    pre = {p.lower() for p in ir.get("contract", {}).get("preconditions", [])}
    if "a5-only" in pre and "a6-only" in pre:
        out.append(
            Finding(
                "V4",
                "error",
                "contract.preconditions",
                "contradictory: A5-only and A6-only",
                name,
            )
        )
    for t in ir.get("contract", {}).get("tools", []):
        if t not in known_tools:
            out.append(
                Finding("V4", "warning", "contract.tools", f"unknown tool: {t}", name)
            )
    return out


def _v5(ir: dict) -> list[Finding]:
    """side-effecting steps need an on_error fallback or be terminal."""
    name = ir.get("identity", {}).get("name", "")
    out = []
    for i, step in enumerate(ir.get("procedure", [])):
        if (
            step.get("action", {}).get("kind") in _RISKY_KINDS
            and not step.get("on_error")
            and not step.get("terminal")
        ):
            out.append(
                Finding(
                    "V5",
                    "warning",
                    f"procedure[{i}]",
                    f"step '{step.get('step')}' has no on_error fallback and is not terminal",
                    name,
                )
            )
    return out


def _v6(ir: dict) -> list[Finding]:
    """provenance.source is a valid human-source citation."""
    name = ir.get("identity", {}).get("name", "")
    src = (ir.get("provenance", {}).get("source") or "").strip()
    if not src:
        return [
            Finding(
                "V6",
                "error",
                "provenance.source",
                "missing human-source citation",
                name,
            )
        ]
    looks_valid = (
        bool(_LRN_RE.match(src))
        or "/" in src
        or ".md" in src
        or src.lower().startswith(_SOURCE_PREFIXES)
    )
    if not looks_valid:
        return [
            Finding(
                "V6",
                "warning",
                "provenance.source",
                f"'{src}' does not look like a citation",
                name,
            )
        ]
    return []


def verify_skill(
    ir: dict,
    *,
    root: Path | None = None,
    known_tools: set[str] | None = None,
    available_skills: set[str] | None = None,
    externals: set[str] | None = None,
) -> list[Finding]:
    """Run all per-skill checks (V1, V3, V4, V5, V6)."""
    known_tools = known_tools if known_tools is not None else _KNOWN_TOOLS
    externals = externals or set()
    findings = (
        _v1(ir)
        + _v3(ir, root, available_skills, externals)
        + _v4(ir, known_tools)
        + _v5(ir)
        + _v6(ir)
    )
    return sorted(findings, key=Finding.sort_key)


# ── authoring-time check ─────────────────────────────────────────────────────
def verify_semantic_change(
    before: dict, after: dict, reviewed: bool = False
) -> list[Finding]:
    """V7 — a semantic field changed in an edit; flag when not reviewed."""
    name = after.get("identity", {}).get("name", "")
    changed = [f for f in _SEMANTIC_FIELDS if before.get(f) != after.get(f)]
    if not changed:
        return []
    if reviewed:
        return []
    return [
        Finding("V7", "error", f, f"semantic field '{f}' changed without review", name)
        for f in changed
    ]


# ── corpus-level checks ──────────────────────────────────────────────────────
def _v2_cycles(skills: dict[str, dict]) -> list[Finding]:
    """relations.specializes must be acyclic."""
    adj: dict[str, set[str]] = {}
    for name, ir in skills.items():
        adj[name] = set(ir.get("relations", {}).get("specializes", []))
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in adj}
    stack: list[str] = []
    out: list[Finding] = []

    def dfs(n: str) -> None:
        color[n] = GRAY
        stack.append(n)
        for m in adj[n]:
            if m not in color:
                color[m] = WHITE
            if color[m] == GRAY:
                cyc = stack[stack.index(m) :] + [m]
                out.append(
                    Finding(
                        "V2",
                        "error",
                        "relations.specializes",
                        "inheritance cycle: " + " → ".join(cyc),
                        n,
                    )
                )
            elif color[m] == WHITE:
                dfs(m)
        stack.pop()
        color[n] = BLACK

    for n in list(adj):
        if color[n] == WHITE:
            dfs(n)
    return out


def _v8_dedupe(skills: dict[str, dict], threshold: float = 0.8) -> list[Finding]:
    """two skills routing near-identically (Jaccard ≥ threshold) but not linked."""
    names = list(skills)
    out: list[Finding] = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            sa = _norm_tokens(
                skills[a].get("trigger", {}).get("intents", [])
            ) | _norm_tokens(skills[a].get("trigger", {}).get("task_features", []))
            sb = _norm_tokens(
                skills[b].get("trigger", {}).get("intents", [])
            ) | _norm_tokens(skills[b].get("trigger", {}).get("task_features", []))
            if not sa or not sb:
                continue
            union = sa | sb
            jac = len(sa & sb) / len(union) if union else 0.0
            if jac >= threshold:
                a_sim = set(skills[a].get("relations", {}).get("similar_to", []))
                b_sim = set(skills[b].get("relations", {}).get("similar_to", []))
                if b not in a_sim and a not in b_sim:
                    out.append(
                        Finding(
                            "V8",
                            "warning",
                            "trigger",
                            f"'{a}' and '{b}' route near-identically (Jaccard {jac:.2f})",
                            a,
                        )
                    )
    return out


def verify_corpus(
    skills: dict[str, dict],
    *,
    root: Path | None = None,
    known_tools: set[str] | None = None,
) -> list[Finding]:
    """Run V2/V8 corpus checks plus per-skill checks over every skill."""
    names = set(skills)
    out = _v2_cycles(skills) + _v8_dedupe(skills)
    for name, ir in skills.items():
        out += verify_skill(
            ir, root=root, known_tools=known_tools, available_skills=names
        )
    return sorted(out, key=Finding.sort_key)


# ── CLI ──────────────────────────────────────────────────────────────────────
def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--corpus":
        d = Path(argv[1])
        skills = {
            p.stem.split(".skill-ir")[0]: _load_json(p)
            for p in sorted(d.glob("*.json"))
        }
        findings = verify_corpus(skills)
    else:
        findings = verify_skill(_load_json(Path(argv[0])))
    if not findings:
        print("verify: OK")
        return 0
    for f in findings:
        print(f.line())
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    print(f"verify: {len(findings)} findings ({errors} error, {warnings} warning)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
