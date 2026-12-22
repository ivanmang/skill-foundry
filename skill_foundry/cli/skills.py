#!/usr/bin/env python3
"""List/search skills, refresh the catalog and skills index.

Sources:
  - published: .claude/skills/*/SKILL.md   (live skills)
  - drafts:    hub/inbox/*/SKILL.md     (pending promotion)

Usage:
  ./harness skills                      # list all
  ./harness skills --inbox              # drafts only
  ./harness skills --search <q>         # filter by name/description/category substring
  ./harness skills --category <c>       # filter by exact category
  ./harness skills --entry              # entry points only
  ./harness skills load <name>         # print a skill's SKILL.md (+ references)
  ./harness skills --refresh            # rewrite hub/catalog.json + docs/SKILLS_INDEX.md
  ./harness skills --check              # exit 1 if catalog/index are stale (no writes)
  ./harness skills --related <name>     # typed SkillDAG neighbors
  ./harness skills --related <name> --type depends_on
  ./harness skills --retrieve <query>   # ranked skills for a task
  ./harness skills --compile <query>    # retrieve + order into a DAG
  ./harness skills --json
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from collections import Counter

from skill_foundry import verbs as verb_registry  # noqa: E402
from skill_foundry.paths import ROOT as HARNESS  # noqa: E402
from skill_foundry.lib import loader  # noqa: E402
from skill_foundry.lib import metrics  # noqa: E402
from skill_foundry.lib import (
    validate_skills,
)  # noqa: E402 — reuse its frontmatter parser

LIVE = HARNESS / ".claude" / "skills"
INBOX = HARNESS / "hub" / "inbox"
CATALOG = HARNESS / "hub" / "catalog.json"
INDEX = HARNESS / "docs" / "SKILLS_INDEX.md"
README = HARNESS / "README.md"
CLI_DOC = HARNESS / "docs" / "CLI.md"

_SKILL_COUNT_RE = re.compile(r"<!-- SKILL_COUNT -->\d+<!-- /SKILL_COUNT -->")

_TRUTHY = {"true", "yes", "1", "on"}


def _is_true(value: str) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def collect() -> list[dict]:
    out: list[dict] = []
    for base, status in ((LIVE, "published"), (INBOX, "draft")):
        if not base.exists():
            continue
        for d in sorted(base.iterdir()):
            sm = d / "SKILL.md"
            if not d.is_dir() or not sm.exists():
                continue
            fm, _err = validate_skills.parse_frontmatter(
                sm.read_text(encoding="utf-8", errors="replace")
            )
            out.append(
                {
                    "name": fm.get("name") or d.name,
                    "description": (fm.get("description") or "").strip(),
                    "category": (fm.get("category") or "").strip(),
                    "license": (fm.get("license") or "").strip(),
                    "entry": _is_true(fm.get("entry") or ""),
                    "stages": [
                        s.strip()
                        for s in (fm.get("stages") or "").split(",")
                        if s.strip()
                    ],
                    "keywords": [
                        k.strip()
                        for k in (fm.get("keywords") or "").split(",")
                        if k.strip()
                    ],
                    "origin": (fm.get("origin") or "").strip(),
                    "owner": (fm.get("owner") or "").strip(),
                    "maturity": (fm.get("maturity") or "ready").strip(),
                    "status": status,
                    "path": str(d.relative_to(HARNESS)),
                    "relations": _parse_relations(fm.get("relations")),
                }
            )
    return out


def _catalog_payload(skills: list[dict]) -> dict:
    return {
        "version": 1,
        "generated": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "skills": [
            {
                k: s[k]
                for k in (
                    "name",
                    "description",
                    "category",
                    "license",
                    "entry",
                    "stages",
                    "keywords",
                    "origin",
                    "owner",
                    "maturity",
                    "status",
                )
            }
            for s in skills
        ],
    }


def _first_sentence(desc: str, limit: int = 160) -> str:
    if len(desc) <= limit:
        return desc
    for sep in (". ", "。 "):
        idx = desc.find(sep)
        if 0 < idx < limit:
            return desc[:idx] + sep[0]
    # No sentence boundary inside the limit: cut at a word boundary.
    cut = desc[:limit]
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut).rstrip() + "…"


def _build_index(skills: list[dict]) -> str:
    published = [s for s in skills if s["status"] == "published" and is_discoverable(s)]
    retired = [
        s for s in skills if s["status"] == "published" and not is_discoverable(s)
    ]
    entries = [s for s in published if s["entry"]]
    by_cat: dict[str, list[dict]] = {}
    for s in published:
        by_cat.setdefault(s["category"] or "<none>", []).append(s)

    lines = [
        "# Skills Index",
        "",
        f"_Auto-generated by `./harness skills --refresh` · {len(published)} skills · {len(entries)} entry points_",
        "",
        "> Regenerate with `./harness skills --refresh`. To route a task: pick the "
        "entry point that matches the request, then follow its stages.",
        "",
        "> **Adding a skill?** See [CREATING_SKILLS.md](CREATING_SKILLS.md).",
        "",
        "## Entry points (start here)",
        "",
    ]
    if not entries:
        lines.append("_(none)_")
    else:
        for s in entries:
            cat = s["category"] or "<none>"
            owner = s.get("owner") or ""
            lines.append(
                f"### {s['name']}  ·  `{cat}`" + (f"  ·  {owner}" if owner else "")
            )
            lines.append(f"- {_first_sentence(s['description'])}")
            if s["stages"]:
                lines.append(f"- stages: {', '.join(s['stages'])}")
            lines.append("")

    lines += ["## Skills by category", ""]
    for cat in sorted(by_cat):
        lines.append(f"### {cat} ({len(by_cat[cat])})")
        lines.append("")
        for s in by_cat[cat]:
            mark = "◎ " if s["entry"] else "  "
            tag = f" · {s.get('owner')}" if s.get("owner") else ""
            if s.get("maturity") and s["maturity"] not in ("ready", ""):
                tag += f" · {s['maturity']}"
            lines.append(
                f"{mark}`{s['name']}`{tag} — {_first_sentence(s['description'], 120)}"
            )
        lines.append("")

    if retired:
        lines += [
            "## Retired",
            "",
            "Hidden from default search, install, and entry points. "
            "Load by name, or list them with `--maturity deprecated`.",
            "",
        ]
        for s in retired:
            lines.append(f"- `{s['name']}`")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _skill_filter(
    s: dict,
    q: str,
    category: str | None,
    entry_only: bool,
    origin: str | None = None,
    maturity: str | None = None,
    owner: str | None = None,
) -> bool:
    if category and s["category"] != category:
        return False
    if origin and s.get("origin") != origin:
        return False
    if owner and s.get("owner") != owner:
        return False
    if maturity and s.get("maturity") != maturity:
        return False
    if entry_only and not s["entry"]:
        return False
    if q:
        hay = " ".join(
            [
                s["name"].lower(),
                s["description"].lower(),
                (s["category"] or "").lower(),
                " ".join(s.get("keywords") or []).lower(),
            ]
        )
        if q.lower() in hay:
            return True
        # Token fallback: every query token must appear, so "dot product"
        # matches "dot-product" and natural-language queries aren't a
        # literal-substring accident.
        qt = set(re.findall(r"[a-z0-9]+", q.lower()))
        ht = set(re.findall(r"[a-z0-9]+", hay))
        if not qt.issubset(ht):
            return False
    return True


def is_discoverable(skill: dict) -> bool:
    """Deprecated skills stay in the repo but leave the default catalog."""
    return skill.get("maturity") != "deprecated"


def _published_count(skills: list[dict]) -> int:
    return sum(1 for s in skills if s["status"] == "published" and is_discoverable(s))


def _sync_readme_count(skills: list[dict]) -> None:
    """Rewrite the generated skill count in README.md (drift-proof)."""
    if not README.exists():
        return
    text = README.read_text(encoding="utf-8", errors="replace")
    new = f"<!-- SKILL_COUNT -->{_published_count(skills)}<!-- /SKILL_COUNT -->"
    text, _n = _SKILL_COUNT_RE.subn(new, text)
    README.write_text(text, encoding="utf-8")


def _readme_count_stale(skills: list[dict]) -> bool:
    if not README.exists():
        return False
    text = README.read_text(encoding="utf-8", errors="replace")
    expected = f"<!-- SKILL_COUNT -->{_published_count(skills)}<!-- /SKILL_COUNT -->"
    matches = list(_SKILL_COUNT_RE.finditer(text))
    if not matches:
        # markers gone → the count is no longer maintained (silent drift)
        return True
    return any(m.group(0) != expected for m in matches)


def _sync_cli_doc() -> None:
    CLI_DOC.write_text(verb_registry.cli_markdown(), encoding="utf-8")


def _cli_doc_stale() -> bool:
    if not CLI_DOC.exists():
        return True
    return (
        CLI_DOC.read_text(encoding="utf-8", errors="replace")
        != verb_registry.cli_markdown()
    )


def refresh() -> None:
    skills = collect()
    CATALOG.write_text(
        json.dumps(_catalog_payload(skills), indent=2) + "\n", encoding="utf-8"
    )
    INDEX.write_text(_build_index(skills), encoding="utf-8")
    _sync_readme_count(skills)
    _sync_cli_doc()
    print(
        f"✓ refreshed — {len(skills)} skill(s) → {CATALOG.relative_to(HARNESS)} + "
        f"{INDEX.relative_to(HARNESS)} (+ README count + CLI reference)"
    )


def check() -> int:
    skills = collect()
    fresh_skills = _catalog_payload(skills)["skills"]
    index_text = _build_index(skills)
    stale = []
    # Compare only the skills array (the 'generated' timestamp drifts by design).
    try:
        disk = json.loads(CATALOG.read_text(encoding="utf-8"))
        if disk.get("skills") != fresh_skills:
            stale.append(str(CATALOG.relative_to(HARNESS)))
    except (OSError, ValueError):
        stale.append(str(CATALOG.relative_to(HARNESS)))
    if not INDEX.exists() or INDEX.read_text(encoding="utf-8") != index_text:
        stale.append(str(INDEX.relative_to(HARNESS)))
    if _readme_count_stale(skills):
        stale.append(str(README.relative_to(HARNESS)))
    if _cli_doc_stale():
        stale.append(str(CLI_DOC.relative_to(HARNESS)))
    if stale:
        print(
            "✗ stale index (run ./harness skills --refresh): " + ", ".join(stale),
            file=sys.stderr,
        )
        return 1
    print("✓ catalog + skills index + README count + CLI reference up to date")
    return 0


def mine() -> int:
    """Show what each detected agent's user dir exposes vs the hub catalog."""
    from skill_foundry.lib import install_skills

    all_skills = collect()
    hub = {s["name"]: s for s in all_skills if s["status"] == "published"}
    owned = {n for n, s in hub.items() if (s.get("origin") or "") == "native"}

    print(f"agent visibility — hub has {len(hub)} skills ({len(owned)} owned / native)")
    print()
    visible: set[str] = set()
    for label, parent, hint in install_skills.AGENTS:
        names = install_skills.agent_skill_names(parent)
        visible |= set(names)
        harness = sorted(set(names) & set(hub))
        missing_owned = sorted(owned - set(names))
        d = parent / "skills"
        where = str(d) if d.exists() else f"{d} (not present)"
        print(f"  {label:<14} {where}")
        line = f"      sees {len(harness)}/{len(hub)} harness skills"
        if missing_owned:
            line += f"  — missing owned: {', '.join(missing_owned)}"
        print(line)
        if not harness and d.exists():
            print("      (no harness skills visible)")
    print()
    local_only = sorted(visible - set(hub))
    if local_only:
        print(
            f"  local-only skills (visible but not in the hub): {', '.join(local_only)}"
        )
        print(
            "      these live in an agent's user dir, not in this repo — declare them in"
        )
        print("      config/externals.json if other skills reference them by name.")
        print()
    print("  install the owned skills:   ./harness skills --install --scope core")
    print("  install everything:         ./harness skills --install")
    return 0


def _page_skill_md(s: dict) -> None:
    from skill_foundry.paths import ROOT

    p = ROOT / s["path"] / "SKILL.md"
    if not p.exists():
        print("  (no SKILL.md)")
        return
    print("\n" + "─" * 76)
    print(p.read_text(encoding="utf-8", errors="replace").rstrip())
    print("─" * 76 + "\n")


def _skill_detail(s: dict) -> bool:
    """Show one skill's details + an action menu. Return False to quit the browser."""
    from skill_foundry.lib import ui

    print()
    print(f"  {s['name']}  ·  {s.get('category') or '<none>'}")
    meta = f"status: {s['status']}   origin: {s.get('origin') or '?'}   owner: {s.get('owner') or '?'}   maturity: {s.get('maturity') or 'ready'}"
    print(f"  {meta}")
    if s.get("entry"):
        print("  ★ entry point")
    print(f"  path: {s.get('path')}")
    print()
    print(f"  {s.get('description', '').strip()}")
    print()

    actions = [("📄 view SKILL.md", "view")]
    if s["status"] == "published":
        actions.append(("📦 install this skill", "install"))
    else:
        actions.append(("💾 propose promote (preview)", "propose"))
    actions.extend([("⟋ back", "back"), ("❌ quit", "quit")])

    while True:
        act = ui.select_menu("Action (↑/↓ · Enter · q = back)", actions)
        if act in (None, "back"):
            return True
        if act == "quit":
            return False
        if act == "view":
            _page_skill_md(s)
        elif act == "install":
            from skill_foundry.lib import install_skills

            install_skills.main(["--name", s["name"]])
            print()
        elif act == "propose":
            from skill_foundry.cli import promote_skill

            promote_skill.main([s["name"], "--propose"])
            print()


def _browse_interactive(skills: list[dict]) -> int:
    """Arrow-key browser: ↑/↓ to pick a skill, Enter for details + actions."""
    from skill_foundry.lib import ui

    published = [s for s in skills if s["status"] == "published"]
    drafts = [s for s in skills if s["status"] == "draft"]
    order = published + drafts
    if not order:
        print("no skills to browse")
        return 0

    title = ui.c(
        f"Browse skills ({len(published)} published · {len(drafts)} draft) — ↑/↓ select · Enter detail · q quit",
        ui.BOLD,
    )
    while True:
        labels = []
        for s in order:
            mark = "✓ " if s["status"] == "published" else "◷ draft "
            cat = s.get("category") or "<none>"
            owner = s.get("owner") or ""
            labels.append(
                (
                    f"{mark}{s['name']:<28} {cat:<15} {_first_sentence(s['description'], 44)} · {owner}",
                    s["name"],
                )
            )
        name = ui.select_menu(title, labels)
        if not name:
            return 0
        matches = [x for x in order if x["name"] == name]
        if not matches:
            continue
        s = matches[0]
        if not _skill_detail(s):
            return 0


def load_skill(
    name: str,
    why: str | None = None,
    trigger: str | None = None,
    task: str | None = None,
) -> int:
    """`skills load <name>` — print a SKILL.md (+ references) and record the load.

    `--why` is required (the routing reasoning); `--trigger` classifies how the
    skill was chosen (see metrics.TRIGGERS); `--task` is an optional task id tag.
    """
    if not (why or "").strip():
        print(
            'error: skills load requires --why "<routing reason>"',
            file=sys.stderr,
        )
        return 2
    found = loader.skill_body(name)
    if found is None:
        metrics.skill_load(
            name, via="cli", found=False, reason=why, trigger=trigger, task=task
        )
        print(f"skill '{name}' not found", file=sys.stderr)
        return 1
    body, refs = found
    metrics.skill_load(
        name, via="cli", found=True, reason=why, trigger=trigger, task=task
    )
    print(loader.render_loaded(body, refs))
    return 0


def _parse_relations(value: object) -> dict[str, list[str]]:
    """Normalize a relations frontmatter value into {type: [targets]}."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, list[str]] = {}
    for kind, raw in value.items():
        if kind not in validate_skills.RELATION_TYPES:
            continue
        targets = validate_skills._relation_targets(raw)
        if targets:
            out[kind] = targets
    return out


def related(name: str, kind: str | None = None) -> int:
    """Print typed neighbors of a skill. Exit 1 if the skill is unknown."""
    skills = collect()
    by_name = {s["name"]: s for s in skills}
    skill = by_name.get(name)
    if not skill:
        print(f"unknown skill: {name}", file=sys.stderr)
        return 1
    rels = skill.get("relations") or {}
    if kind:
        if kind not in validate_skills.RELATION_TYPES:
            print(
                f"unknown relation type: {kind} "
                f"(expected one of {', '.join(validate_skills.RELATION_TYPES)})",
                file=sys.stderr,
            )
            return 1
        rels = {kind: rels.get(kind, [])}
    if not any(rels.values()):
        print(f"{name}: no relations")
        return 0
    print(f"{name}")
    for k in validate_skills.RELATION_TYPES:
        targets = rels.get(k) or []
        if not targets:
            continue
        print(f"  {k}:")
        for t in targets:
            desc = (by_name.get(t) or {}).get("description") or ""
            first = desc.split(". ")[0][:100]
            print(f"    - {t}" + (f" — {first}" if first else ""))
    return 0


def _name_score(q_tokens: set[str], name_tokens: set[str]) -> int:
    """Name overlap, with a stem match so 'analyse' hits 'analysis'.

    A name token is covered if it is in the query or shares a 3-char stem
    with a query token. All name tokens covered counts as an exact match,
    so 'st analyse' covers 'st-analysis'.
    """

    def covered(n: str) -> bool:
        if n in q_tokens:
            return True
        if len(n) < 3:
            return False
        return any(
            len(q) >= 3 and (q.startswith(n[:4]) or n.startswith(q[:4]))
            for q in q_tokens
        )

    covered_n = [n for n in name_tokens if covered(n)]
    exact = 4 if name_tokens and len(covered_n) == len(name_tokens) else 0
    overlap = len(q_tokens & name_tokens)
    stem = len(covered_n) - overlap
    return exact + overlap * 2 + max(stem, 0) * 2


def retrieve(query: str, k: int = 5) -> int:
    """Rank skills for a task and expand from the best seed along typed edges.

    Ranking: exact name match > entry point > keyword overlap. Expansion is
    from the single best seed so unrelated top hits do not pollute the set.
    """
    skills = collect()
    by_name = {s["name"]: s for s in skills}
    q_tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
    scored = []
    for s in skills:
        name_tokens = set(re.findall(r"[a-z0-9]+", s["name"]))
        text_tokens = set(
            re.findall(
                r"[a-z0-9]+",
                (
                    s["name"]
                    + " "
                    + s.get("description", "")
                    + " "
                    + s.get("category", "")
                ).lower(),
            )
        )
        overlap = len(q_tokens & text_tokens)
        name_score = _name_score(q_tokens, name_tokens)
        if not overlap and not name_score:
            continue
        # Name tokens count more than description tokens so "lower a DSL"
        # prefers dsl-lowering over an entry point that merely mentions DSL.
        # Stem match so "analyse" hits "analysis".
        entry = 1 if s.get("entry") else 0
        scored.append((name_score + entry + overlap, name_score, entry, s["name"]))
    if not scored:
        print(f"no skills matched: {query}")
        return 0
    scored.sort(reverse=True)
    best = scored[0][3]
    # expand from the best seed only
    rels = by_name[best].get("relations") or {}
    print(f"query: {query}")
    print(f"best: {best}" + (" (entry)" if by_name[best].get("entry") else ""))
    desc = (by_name[best].get("description") or "").split(". ")[0][:100]
    if desc:
        print(f"  {desc}")
    if rels:
        print("  expand:")
        for kind in validate_skills.RELATION_TYPES:
            for t in rels.get(kind) or []:
                td = (by_name.get(t) or {}).get("description") or ""
                first = td.split(". ")[0][:80]
                print(f"    {kind} → {t}" + (f" — {first}" if first else ""))
    others = [name for _, _, _, name in scored[1:k] if name != best]
    if others:
        print("  also matched:")
        for name in others:
            mark = " (entry)" if by_name[name].get("entry") else ""
            print(f"    - {name}{mark}")
    return 0


def compile_plan(query: str, k: int = 6) -> int:
    """Retrieve skills for a task and order them into an executable DAG.

    depends_on edges set the order (prerequisites first). composes_with edges
    are listed as co-used. Cycles fall back to the seed order.
    """
    skills = collect()
    by_name = {s["name"]: s for s in skills}
    # reuse retrieve scoring by calling it is awkward; rank inline
    q_tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
    scored = []
    for s in skills:
        name_tokens = set(re.findall(r"[a-z0-9]+", s["name"]))
        text_tokens = set(
            re.findall(
                r"[a-z0-9]+",
                (
                    s["name"]
                    + " "
                    + s.get("description", "")
                    + " "
                    + s.get("category", "")
                ).lower(),
            )
        )
        overlap = len(q_tokens & text_tokens)
        name_score = _name_score(q_tokens, name_tokens)
        if not overlap and not name_score:
            continue
        entry = 1 if s.get("entry") else 0
        scored.append((name_score + entry + overlap, s["name"]))
    if not scored:
        print(f"no skills matched: {query}")
        return 0
    scored.sort(reverse=True)
    seed = scored[0][1]
    # gather the working set: seed + its typed neighbors
    working = [seed]
    rels = by_name[seed].get("relations") or {}
    for kind in ("depends_on", "composes_with", "specializes"):
        for t in rels.get(kind) or []:
            if t not in working:
                working.append(t)
    # topo order by depends_on within the working set
    deps: dict[str, set[str]] = {n: set() for n in working}
    for n in working:
        for t in (by_name.get(n) or {}).get("relations", {}).get("depends_on") or []:
            if t in deps:
                deps[n].add(t)
    ordered = []
    remaining = set(working)
    while remaining:
        ready = sorted(n for n in remaining if not (deps[n] & remaining))
        if not ready:
            ordered.extend(sorted(remaining))
            break
        ordered.append(ready[0])
        remaining.remove(ready[0])
    print(f"query: {query}")
    print(f"plan ({len(ordered)} steps):")
    for i, name in enumerate(ordered, 1):
        mark = " (entry)" if (by_name.get(name) or {}).get("entry") else ""
        print(f"  {i}. {name}{mark}")
    return 0


def main(argv: list[str] | None = None) -> int:

    ap = argparse.ArgumentParser(
        description="List/search skills, refresh catalog + index."
    )
    ap.add_argument(
        "--search", default=None, help="Filter by name/description/category substring."
    )
    ap.add_argument(
        "--why",
        default=None,
        help="Routing reasoning behind the search/load (required for load and non-JSON search; recorded in telemetry).",
    )
    ap.add_argument(
        "--trigger",
        choices=metrics.TRIGGERS,
        default=None,
        help="How a load was chosen (recorded in telemetry).",
    )
    ap.add_argument(
        "--task",
        default=None,
        help="Task id tag for the outcome join (e.g. tilelangGym/sv8).",
    )
    ap.add_argument("--category", default=None, help="Filter by exact category.")
    ap.add_argument(
        "--origin", default=None, help="Filter by exact origin (native|cannbot)."
    )
    ap.add_argument(
        "--owner", default=None, help="Filter by exact owner (skill-foundry|cannbot|…)."
    )
    ap.add_argument(
        "--maturity", default=None, help="Filter by maturity (ready|draft|deprecated)."
    )
    ap.add_argument(
        "--include-deprecated",
        action="store_true",
        help="Include maturity: deprecated skills in list/search (hidden by default).",
    )
    ap.add_argument(
        "--scope",
        choices=["core", "all"],
        default=None,
        help="Preset for --install/--uninstall ('core' = origin: native).",
    )
    ap.add_argument("--entry", action="store_true", help="Entry points only.")
    ap.add_argument(
        "--compile",
        default=None,
        metavar="QUERY",
        help="Retrieve skills and order them into an executable DAG.",
    )
    ap.add_argument(
        "--retrieve",
        default=None,
        metavar="QUERY",
        help="Rank skills for a task and expand from the best seed.",
    )
    ap.add_argument(
        "--related",
        default=None,
        metavar="NAME",
        help="Show typed SkillDAG neighbors of this skill.",
    )
    ap.add_argument(
        "--type",
        default=None,
        help="With --related: filter to one relation type "
        "(depends_on|specializes|composes_with|similar_to|conflicts_with).",
    )
    ap.add_argument(
        "--name",
        action="append",
        default=None,
        help="Only this skill, by folder name (repeatable; --install/--uninstall only).",
    )
    ap.add_argument("--inbox", action="store_true", help="Show drafts only.")
    ap.add_argument(
        "--refresh",
        action="store_true",
        help="Rewrite hub/catalog.json + docs/SKILLS_INDEX.md.",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="Fail if catalog/index are stale (no writes).",
    )
    ap.add_argument(
        "--install",
        action="store_true",
        help="Symlink skills into each detected agent's user dir.",
    )
    ap.add_argument(
        "--uninstall", action="store_true", help="Remove the harness skill symlinks."
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="With --install/--uninstall: show what would change (no writes).",
    )
    ap.add_argument(
        "--mine",
        action="store_true",
        help="Show what each detected agent can see vs the hub (discoverability check).",
    )
    ap.add_argument("--json", action="store_true")
    ap.add_argument(
        "sub",
        nargs="?",
        default=None,
        help="Subcommand: 'load <name>' prints a skill's SKILL.md (published → drafts).",
    )
    ap.add_argument(
        "skill_name", nargs="?", default=None, help="Skill name for 'load'."
    )
    args = ap.parse_args(argv)
    if args.compile:
        return compile_plan(args.compile)
    if args.retrieve:
        return retrieve(args.retrieve)
    if args.related:
        return related(args.related, args.type)

    if args.sub == "load":
        if not args.skill_name:
            print(
                'usage: ./harness skills load <name> --why "<reason>" [--trigger <t>] [--task <id>]',
                file=sys.stderr,
            )
            return 2
        return load_skill(args.skill_name, args.why, args.trigger, args.task)
    if args.sub is not None:
        print(f"unknown subcommand: {args.sub}", file=sys.stderr)
        return 2

    if args.install or args.uninstall:
        from skill_foundry.lib import install_skills

        argv = ["--uninstall"] if args.uninstall else []
        if args.dry_run:
            argv += ["--dry-run"]
        if args.scope:
            argv += ["--scope", args.scope]
        if args.origin:
            argv += ["--origin", args.origin]
        if args.owner:
            argv += ["--owner", args.owner]
        if args.maturity:
            argv += ["--maturity", args.maturity]
        if args.category:
            argv += ["--category", args.category]
        if args.entry:
            argv += ["--entry"]
        if args.name:
            for _name in args.name:
                argv += ["--name", _name]
        return install_skills.main(argv)

    if args.mine:
        return mine()

    if args.refresh:
        refresh()
        return 0
    if args.check:
        return check()

    skills = collect()
    skills = [
        s
        for s in skills
        if _skill_filter(
            s,
            args.search or "",
            args.category,
            args.entry,
            args.origin,
            args.maturity,
            args.owner,
        )
    ]
    if args.maturity != "deprecated" and not args.include_deprecated:
        skills = [s for s in skills if is_discoverable(s)]
    if args.inbox:
        skills = [s for s in skills if s["status"] == "draft"]

    # Agent-agnostic telemetry: record every skill search (hits==0 = a gap).
    # Covers both `./harness skills --search` (shell agents) and the MCP
    # `skills_list` tool (which routes through this same main()).
    if args.search:
        # Shell agents must attach routing reasoning; the MCP `--json` path stays
        # lenient so an MCP client without `why` never breaks the listing.
        if not args.json and not (args.why or "").strip():
            print(
                'error: skills --search requires --why "<intent behind the search>"',
                file=sys.stderr,
            )
            return 2
        metrics.skill_search(
            args.search, via="cli", hits=len(skills), reason=args.why, task=args.task
        )

    if args.json:
        print(json.dumps({"skills": skills}, indent=2))
        return 0

    published = [s for s in skills if s["status"] == "published"]
    drafts = [s for s in skills if s["status"] == "draft"]
    filtered = bool(
        args.search
        or args.category
        or args.origin
        or args.owner
        or args.maturity
        or args.entry
        or args.include_deprecated
    )
    if sys.stdin.isatty() and not args.json and not args.inbox and not filtered:
        return _browse_interactive(skills)
    if not filtered and not args.inbox:
        entries = [s for s in published if s["entry"]]
        print(f"{len(published)} published · {len(drafts)} draft(s)")
        if entries:
            print("\n  Entry points (start here):")
            for s in entries:
                owner = f"  [{s['owner']}]" if s.get("owner") else ""
                print(
                    f"    [✓] {s['name']:<28}{s['category']:<15}{_first_sentence(s['description'], 62)}{owner}"
                )
        by_cat = Counter(s["category"] or "<none>" for s in published)
        print("\n  Skills by category:")
        cats = sorted(by_cat.items(), key=lambda kv: (-kv[1], kv[0]))
        colw = max((len(c) for c, _ in cats), default=0) + 1
        row = []
        for cat, n in cats:
            row.append(f"{cat:<{colw}}({n})")
            if len(row) == 3:
                print("    " + "  ".join(row))
                row = []
        if row:
            print("    " + "  ".join(row))
        if drafts:
            print("\n  Drafts (hub/inbox — pending promotion):")
            for s in drafts:
                print(f"    [◷] {s['name']:<28}{s['category'] or '<none>'}")
                print(f"         → ./harness promote-skill {s['name']} --pr")
        print("\n  Navigate:")
        print(
            "    ./harness skills --category <c>  ·  --search <q>  ·  --owner <o>  ·  --origin <o>"
        )
        print("    ./harness skills --entry         ·  --mine         ·  --inbox")
        return 0

    print(f"{len(published)} published · {len(drafts)} draft(s)")
    if args.search and not skills:
        print(
            f'    (no exact match — try: ./harness skills --retrieve "{args.search}")'
        )
    for s in skills:
        mark = "✓" if s["status"] == "published" else "◷"
        desc = _first_sentence(s["description"], 80)
        extra = " [entry]" if s["entry"] else ""
        owner = f"  [{s['owner']}]" if s.get("owner") else ""
        print(f"  [{mark}] {s['name']:<24}{s['category']:<14}{desc}{extra}{owner}")
        if s["status"] == "draft":
            print(f"       draft → ./harness promote-skill {s['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
