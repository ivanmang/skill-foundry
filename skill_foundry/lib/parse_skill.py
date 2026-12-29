#!/usr/bin/env python3
"""P0 — parse a fixed-section `SKILL.md` back into the Skill IR.

The inverse of `render_skill`, but **not** lossless. Prose cannot represent every
semantic field: `trigger.task_features`, `trigger.exclusions`, and `trigger.match`
are not recoverable from the fixed sections. Those are returned as `unrecovered`
reconciliation items for the AI/human to fill in, and the result is marked
`completeness: partial`. This is the "reviewed reconciliation" half of the
dual-view contract — deterministic generation, best-effort recovery.

Usage:
  python3 -m skill_foundry.lib.parse_skill <SKILL.md> [--json]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:
    import yaml as _yaml
except ImportError:  # pragma: no cover
    _yaml = None

DEFAULT_MATCH = {
    "tier_order": ["keyword", "embedding", "judge"],
    "keyword": {"mode": "normalized"},
    "embedding": {"model": "text-embedding-3", "threshold": 0.72},
    "judge": {"fallback": "lexical"},
}

_VERB_TO_KIND = {
    "Call": "call",
    "Run": "run",
    "Read": "read",
    "Write": "write",
    "Use tool": "tool",
}
_RELATION_KEYS = ("similar_to", "specializes", "composes_with", "depends_on")


# ── text splitting ───────────────────────────────────────────────────────────
def _split_frontmatter(text: str) -> tuple[dict, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    fm_text = "\n".join(lines[1:end])
    body = "\n".join(lines[end + 1 :])
    fm: dict = {}
    if _yaml:
        try:
            fm = _yaml.safe_load(fm_text) or {}
        except Exception:
            fm = {}
    return fm, body


def _split_sections(body: str) -> tuple[str, dict[str, str], str]:
    """Return (title, {lowercased_section_name: body}, intro)."""
    title, sections, intro = "", {}, []
    current = None
    buf: list[str] = []
    for line in body.splitlines():
        s = line.rstrip()
        if s.startswith("# ") and title == "" and current is None:
            title = s[2:].strip()
            continue
        if s.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current = s[3:].strip().lower()
            buf = []
            continue
        if current is not None:
            buf.append(s)
        elif title != "":
            intro.append(s)
    if current is not None:
        sections[current] = "\n".join(buf).strip()
    return title, sections, "\n".join(intro).strip()


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return s[:64] or "unnamed-skill"


# ── section extractors ───────────────────────────────────────────────────────
def _bullets(body: str) -> list[str]:
    return [
        ln[2:].strip()
        for ln in body.splitlines()
        if ln.startswith("- ") and len(ln) > 2
    ]


def _parse_procedure(body: str) -> list[dict]:
    steps = []
    for line in body.splitlines():
        line = line.strip()
        m = re.match(r"^(\d+)\.\s+\*\*([^*]+)\*\*\s*—\s*(.+)$", line)
        if not m:
            continue
        step_id, rest = m.group(2).strip(), m.group(3).strip()
        am = re.match(r"^(Call|Run|Read|Write|Use tool)\s+`([^`]+)`(.*)$", rest)
        if not am:
            steps.append({"step": step_id, "action": {"kind": "tool", "ref": rest}})
            continue
        step = {
            "step": step_id,
            "action": {"kind": _VERB_TO_KIND[am.group(1)], "ref": am.group(2)},
        }
        suffix = am.group(3)
        if "terminal" in suffix:
            step["terminal"] = True
        om = re.search(r"on error\s*(?:→|->)\s*`([^`]+)`", suffix)
        if om:
            step["on_error"] = {"fallback": om.group(1)}
        steps.append(step)
    return steps


def _split_list(cell: str) -> list[str]:
    cell = cell.strip()
    if not cell or cell in ("—", "-"):
        return []
    return [x.strip() for x in cell.split(",") if x.strip()]


def _parse_contract(body: str) -> dict:
    cells: list[str] = []
    for line in body.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        if "Inputs" in s:
            continue
        if set(s.replace("|", "").replace("-", "").replace(" ", "")) == set():
            continue  # separator row
        cells = [c.strip() for c in s.strip("|").split("|")]
        break
    cells += [""] * (4 - len(cells))
    return {
        "inputs": _split_list(cells[0]),
        "outputs": _split_list(cells[1]),
        "preconditions": _split_list(cells[2]),
        "tools": _split_list(cells[3]),
    }


def _parse_files(body: str) -> dict:
    out: dict[str, list[str]] = {"references": [], "scripts": [], "assets": []}
    cur = None
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("### "):
            h = s[4:].strip().lower()
            cur = {
                "references": "references",
                "scripts": "scripts",
                "assets": "assets",
            }.get(h)
            continue
        if cur and s.startswith("- "):
            out[cur].append(s[2:].strip())
    return out


def _parse_when_to_use(body: str) -> tuple[list[str], list[str], bool]:
    """Return (intents, task_features, structured).

    structured=True when the section uses `### Intents` / `### Task features`
    sub-headers (the renderer's form). A flat list (legacy) yields all items as
    intents and structured=False, so the caller can flag the loss.
    """
    intents, features = [], []
    cur, structured = None, False
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("### "):
            h = s[4:].strip().lower()
            structured = True
            cur = (
                "features"
                if h == "task features"
                else ("intents" if h == "intents" else None)
            )
            continue
        if s.startswith("- ") and len(s) > 2:
            item = s[2:].strip()
            if cur == "features":
                features.append(item)
            else:
                intents.append(item)
    return intents, features, structured


def _parse_matcher(body: str) -> dict:
    tier_order: list[str] = []
    keyword_mode = "normalized"
    model = ""
    threshold = 0.72
    judge_fallback = "lexical"
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("- tier:"):
            tier_order = [
                x.strip() for x in s[len("- tier:") :].split("→") if x.strip()
            ]
        elif s.startswith("- keyword:"):
            keyword_mode = s[len("- keyword:") :].strip()
        elif s.startswith("- embedding:"):
            rest = s[len("- embedding:") :].strip()
            for tok in rest.split():
                if tok.startswith("model="):
                    model = tok[len("model=") :]
                elif tok.startswith("threshold="):
                    try:
                        threshold = float(tok[len("threshold=") :])
                    except ValueError:
                        pass
        elif s.startswith("- judge:"):
            rest = s[len("- judge:") :].strip()
            if rest.startswith("fallback="):
                judge_fallback = rest[len("fallback=") :]
    return {
        "tier_order": tier_order,
        "keyword": {"mode": keyword_mode},
        "embedding": {"model": model, "threshold": threshold},
        "judge": {"fallback": judge_fallback},
    }


# ── the parser ───────────────────────────────────────────────────────────────
def parse_skill(text: str) -> dict:
    """Parse SKILL.md into a best-effort Skill IR.

    Returns:
        {"ir": {...}, "unrecovered": [...], "completeness": "full|partial|prose-only"}
    """
    fm, body = _split_frontmatter(text)
    title, sections, _intro = _split_sections(body)
    unrecovered: list[dict] = []

    # identity
    name = str(fm.get("name") or "").strip()
    identity: dict = {"name": name or _slug(title), "title": title or name}
    if fm.get("category"):
        identity["category"] = fm["category"]

    # trigger
    intents, task_features, structured = _parse_when_to_use(
        sections.get("when to use", "")
    )
    if "when to use" in sections and not structured:
        unrecovered.append(
            {
                "field": "trigger.task_features",
                "reason": "flat 'When to use' list loses the intent-vs-feature split",
                "source": "## When to use",
            }
        )
        task_features = []

    if "routing exclusions" in sections:
        exclusions = _bullets(sections["routing exclusions"])
    else:
        exclusions = []
        unrecovered.append(
            {
                "field": "trigger.exclusions",
                "reason": "no '## Routing exclusions' section — defaulted",
                "source": "(default)",
            }
        )

    if "matcher" in sections:
        match = _parse_matcher(sections["matcher"])
    else:
        match = DEFAULT_MATCH
        unrecovered.append(
            {
                "field": "trigger.match",
                "reason": "no '## Matcher' section — defaulted",
                "source": "(default)",
            }
        )

    trigger = {
        "intents": intents,
        "task_features": task_features,
        "exclusions": exclusions,
        "match": match,
    }

    # boundary
    boundary = {"not_for": _bullets(sections.get("when not to use", ""))}

    # contract / procedure / knowledge
    contract = _parse_contract(sections.get("contract", ""))
    procedure = _parse_procedure(sections.get("procedure", ""))
    knowledge = {k: v for k, v in _parse_files(sections.get("files", "")).items() if v}

    # relations
    rel = fm.get("relations") or {}
    relations = {k: rel[k] for k in _RELATION_KEYS if rel.get(k)}

    # provenance
    meta = fm.get("metadata") or {}
    prov: dict = {}
    for key in ("maturity", "license", "origin", "owner", "completeness"):
        if fm.get(key):
            prov[key] = fm[key]
    prov["source"] = sections.get("source", "").strip() or str(meta.get("source", ""))
    if meta.get("fingerprint"):
        prov["fingerprint"] = meta["fingerprint"]

    ir: dict = {
        "identity": identity,
        "trigger": trigger,
        "boundary": boundary,
        "contract": contract,
        "procedure": procedure,
        "relations": relations,
        "provenance": prov,
    }
    if knowledge:
        ir["knowledge"] = knowledge

    if not any(sections.values()):
        completeness = "prose-only"
    elif unrecovered:
        completeness = "partial"
    else:
        completeness = "full"

    return {"ir": ir, "unrecovered": unrecovered, "completeness": completeness}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    text = Path(argv[0]).read_text(encoding="utf-8")
    result = parse_skill(text)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
