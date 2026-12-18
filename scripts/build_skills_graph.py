#!/usr/bin/env python3
"""Regenerate site/skills-graph.html and site/skills-graph.json from the catalog.

Usage: python3 scripts/build_skills_graph.py
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from skill_foundry.lib.validate_skills import (  # noqa: E402
    RELATION_TYPES,
    _relation_targets,
    parse_frontmatter,
)

SKILLS = ROOT / ".claude" / "skills"
CATALOG = ROOT / "hub" / "catalog.json"
OUT_JSON = ROOT / "site" / "skills-graph.json"
OUT_HTML = ROOT / "site" / "skills-graph.html"
TEMPLATE = ROOT / "site" / "skills-graph.html"  # uses placeholder on first run


def main() -> None:
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    skills = {s["name"]: s for s in cat["skills"]}
    all_names = set(skills)
    skill_link = re.compile(r"skill:([a-z0-9-]+)")
    backtick = re.compile(r"`([a-z0-9-]+)`")

    edges = []
    for d in sorted(SKILLS.iterdir()):
        sm = d / "SKILL.md"
        if not sm.is_file():
            continue
        name = d.name
        text = sm.read_text(encoding="utf-8", errors="replace")
        info = skills.get(name, {})
        for s in info.get("stages") or []:
            if s in all_names and s != name:
                edges.append({"source": name, "target": s, "kind": "stage"})
        for s in skill_link.findall(text):
            if s in all_names and s != name:
                edges.append({"source": name, "target": s, "kind": "skill-link"})
        for s in backtick.findall(text):
            if s in all_names and s != name:
                edges.append({"source": name, "target": s, "kind": "mention"})
        fm, _err = parse_frontmatter(text)
        rel = fm.get("relations")
        if isinstance(rel, dict):
            for kind, value in rel.items():
                if kind not in RELATION_TYPES:
                    continue
                for target in _relation_targets(value):
                    if target in all_names and target != name:
                        edges.append({"source": name, "target": target, "kind": kind})

    seen = set()
    deduped = []
    for e in edges:
        key = (e["source"], e["target"], e["kind"])
        if key not in seen:
            seen.add(key)
            deduped.append(e)

    nodes = [
        {
            "id": name,
            "category": s.get("category", ""),
            "origin": s.get("origin", ""),
            "entry": bool(s.get("entry")),
            "maturity": s.get("maturity", ""),
            "owner": s.get("owner", ""),
            "description": (s.get("description") or "")[:200],
        }
        for name, s in sorted(skills.items())
    ]
    graph = {
        "nodes": nodes,
        "edges": deduped,
        "stats": {
            "nodes": len(nodes),
            "edges": len(deduped),
            "entry_points": sum(1 for n in nodes if n["entry"]),
            "by_kind": dict(Counter(e["kind"] for e in deduped)),
            "by_category": dict(Counter(n["category"] for n in nodes)),
            "by_origin": dict(Counter(n["origin"] for n in nodes)),
        },
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(graph, indent=2), encoding="utf-8")
    print(
        f"wrote {OUT_JSON} ({graph['stats']['nodes']} nodes, {graph['stats']['edges']} edges)"
    )
    print(
        "note: re-embed into site/skills-graph.html if the template placeholder is present"
    )


if __name__ == "__main__":
    main()
