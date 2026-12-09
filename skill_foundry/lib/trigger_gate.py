"""Check that the right skill fires, and that another skill does not fire harder.

For every discoverable skill (anything not ``maturity: deprecated``):

- Its own name, read as words (``extract-logs`` → "extract logs"), must rank
  that skill strictly first. A tie or a different winner is a coexistence miss:
  two skills are claiming the same trigger.
- Each phrase in the optional ``triggers:`` frontmatter (split on ``|``) must
  do the same.
- Each phrase in the optional ``non_triggers:`` frontmatter must not rank
  that skill first.

Deprecated skills are not candidates, so they cannot fire.

Ranking prefers how much of the query the skill's name covers, then how much
of the name the query covers, then keywords, then the description. A description
cannot outrank a skill whose name is the query.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from skill_foundry.paths import ROOT
from skill_foundry.lib import validate_skills

_STOP = frozenset(
    {
        "a",
        "an",
        "the",
        "to",
        "of",
        "and",
        "or",
        "for",
        "when",
        "use",
        "on",
        "in",
        "with",
        "by",
        "from",
        "as",
        "at",
        "is",
        "be",
        "it",
    }
)


def tokens(text: str) -> list[str]:
    return [
        t
        for t in re.findall(r"[a-z0-9]+", (text or "").lower())
        if t not in _STOP and len(t) > 1
    ]


def phrases(value: str) -> list[str]:
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def load_skills(root: Path | None = None) -> list[dict]:
    root = root or (ROOT / ".claude" / "skills")
    skills: list[dict] = []
    if not root.is_dir():
        return skills
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if folder.name.startswith("."):
            continue
        sm = folder / "SKILL.md"
        if not sm.exists():
            continue
        fm, err = validate_skills.parse_frontmatter(
            sm.read_text(encoding="utf-8", errors="replace")
        )
        if err:
            continue
        skills.append(
            {
                "name": (fm.get("name") or folder.name).strip(),
                "description": (fm.get("description") or "").strip(),
                "keywords": phrases((fm.get("keywords") or "").replace(",", "|")),
                "triggers": phrases(fm.get("triggers") or ""),
                "non_triggers": phrases(fm.get("non_triggers") or ""),
                "maturity": (fm.get("maturity") or "ready").strip(),
            }
        )
    return skills


def _score(skill: dict, query: list[str]) -> tuple[float, float, float, float]:
    if not query:
        return (0.0, 0.0, 0.0, 0.0)
    q = set(query)
    name = set(tokens(skill["name"].replace("-", " ")))
    name_precision = len(q & name) / len(q)
    name_recall = len(q & name) / len(name) if name else 0.0
    keywords = set(tokens(" ".join(skill.get("keywords") or [])))
    keyword_precision = len(q & keywords) / len(q)
    description = set(tokens(skill.get("description") or ""))
    description_precision = len(q & description) / len(q)
    return (name_precision, name_recall, keyword_precision, description_precision)


def winners(skills: list[dict], query: str) -> list[str]:
    """Names tied for the best rank on ``query``. Empty when the query has no tokens."""
    q = tokens(query)
    if not q:
        return []
    best: tuple[float, float, float, float] | None = None
    names: list[str] = []
    for skill in skills:
        score = _score(skill, q)
        if best is None or score > best:
            best = score
            names = [skill["name"]]
        elif score == best:
            names.append(skill["name"])
    return names


def discoverable(skills: list[dict]) -> list[dict]:
    return [s for s in skills if s.get("maturity") != "deprecated"]


def check(skills: list[dict]) -> list[str]:
    """Return firing violations. Empty means every discoverable skill fires alone."""
    active = discoverable(skills)
    violations: list[str] = []
    for skill in active:
        name = skill["name"]
        probes = [name.replace("-", " "), *(skill.get("triggers") or [])]
        for probe in probes:
            got = winners(active, probe)
            if got != [name]:
                shown = ", ".join(got) if got else "(no match)"
                violations.append(f"{name}: trigger {probe!r} selected {shown}")
        for probe in skill.get("non_triggers") or []:
            got = winners(active, probe)
            if got == [name]:
                violations.append(f"{name}: non-trigger {probe!r} selected it")
    return violations


def main(argv: list[str] | None = None) -> int:
    del argv  # the gate takes no arguments
    skills = load_skills()
    violations = check(skills)
    active = len(discoverable(skills))
    if violations:
        print(
            f"trigger gate: {len(violations)} miss(es) across {active} discoverable skill(s)",
            file=sys.stderr,
        )
        for item in violations:
            print(f"  ✗ {item}", file=sys.stderr)
        return 1
    print(f"trigger gate: OK — {active} discoverable skill(s) fire on their own name")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
