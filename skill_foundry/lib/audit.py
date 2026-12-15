#!/usr/bin/env python3
"""SkillsBench audit — score the published corpus against the style contract.

Two consumers over the same detectors and thresholds:
  * the Phase 0 scoreboard — `skill_foundry.workflow.coverage` renders it into
    docs/SKILL_HEALTH.md (signals, not gates);
  * the Phase 1 promotion gate — `audit.style_violations()` is wired into
    `gates.check_skill_spec` (both promote paths) and `gates.ci_check`
    (diff-touched SKILL.md files), so new/edited skills must obey it.

Per-skill metrics over the published corpus (.claude/skills):
  body_lines  SKILL.md lines below the frontmatter        (compactness)
  ref_files   files under references/                     (progressive disclosure)
  ref_lines   total lines under references/               (bundle weight)
  boundary    a "when NOT to use / out of scope" statement exists
  fallback    a fallback / degraded-path declaration exists
  proc_first  ordered steps (1.) precede the first long prose run
  source      a human-source citation exists (frontmatter `source:` or a body
              `Source:` line) — the Phase 2 authoring provenance; `origin: library`
              snapshots count as sourced (fingerprinted machine provenance)

Detection is deliberately conservative — heading- or line-anchored, so prose
that merely sounds like a boundary ("this case is out of scope for the kernel")
does not count.

Usage:
  python3 -m skill_foundry.lib.audit          # JSON rows + summary to stdout
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from skill_foundry.paths import SKILLS, CONFIG  # noqa: E402
from skill_foundry.lib import validate_skills  # noqa: E402

# Style-contract thresholds (docs/SKILLSBENCH_PLAN.md Phase 1 — the promotion
# gate and this audit share them by construction).
BODY_SOFT_LINES = 250
BODY_HARD_LINES = 400

# A "long prose" run burying a procedure: >= this many consecutive
# non-list / non-heading / non-code / non-table paragraph blocks.
LONG_PROSE_PARAS = 5

# Applicability boundary ("when NOT to use") — three anchored layers:
#   1. a dedicated heading,
#   2. a line (optionally a list item) that opens a scope exclusion,
#   3. a negative-scope phrase inside the frontmatter description.
BOUNDARY_HEADING_RE = re.compile(
    r"(?im)^#{1,6}\s*(?:when\s+(?:not|never)\s+to\s+use|"
    r"do(?:es)?\s+not\s+use|don['’]t\s+use|not\s+for|out\s+of\s+scope|"
    r"anti[- ]?scope)\b"
)
BOUNDARY_LINE_RE = re.compile(
    r"(?im)^(?:[-*+]\s*)?(?:out\s+of\s+scope|not\s+for)\b[:\s]"
)
BOUNDARY_DESC_RE = re.compile(
    r"(?i)\b(?:not\s+for|do(?:es)?\s+not\s+use|when\s+not\s+to\s+use|"
    r"out\s+of\s+scope)\b"
)

# Lightweight fallback / degraded path declaration (bilingual corpus).
FALLBACK_RE = re.compile(r"(?i)\b(?:fallbacks?|falls?\s+back|degraded)\b|兜底|降级")

ORDERED_RE = re.compile(r"^\s{0,3}\d+[.)]\s")
LIST_RE = re.compile(r"^\s{0,3}[-*+]\s")

# A body-level human-source marker: 'Source:' / 'Human source:' at line start,
# with a non-empty value. A bare 'source:' with nothing after the colon does
# NOT count, and fenced code blocks are excluded (an example frontmatter
# snippet inside ``` fences is documentation, not a citation).
_SOURCE_LINE_RE = re.compile(r"(?im)^(?:human\s+)?source\s*[:：]\s*\S")


def _unfenced(body: str) -> str:
    """Body text with fenced code regions blanked out (line-per-line)."""
    out: list[str] = []
    fence = False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            out.append("")
            continue
        out.append("" if fence else line)
    return "\n".join(out)


def has_human_source(text: str) -> bool:
    """True when a full SKILL.md text cites its human source (Phase 2).

    Accepted forms: a frontmatter `source:` field with a value, or a line-start
    `Source:` / `Human source:` marker **outside code fences** in the body.
    Free-text value — it should point at the artifact (LRN id, transcript,
    command log, review). Empty markers and fenced examples do not count.
    """
    fm, _err = validate_skills.parse_frontmatter(text)
    if (fm.get("source") or "").strip():
        return True
    _fm_text, body = split_frontmatter(text)
    return bool(_SOURCE_LINE_RE.search(_unfenced(body)))


def split_frontmatter(text: str) -> tuple[str, str]:
    """Return (frontmatter text, body). Body is everything below the fences."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return "", text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "".join(lines[1:i]), "".join(lines[i + 1 :])
    return "", text


def blocks(body: str) -> list[str]:
    """Split a markdown body into blocks on blank lines, outside code fences."""
    out: list[str] = []
    cur: list[str] = []
    fence = False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            cur.append(line)
            continue
        if not fence and not line.strip():
            if cur:
                out.append("\n".join(cur))
                cur = []
            continue
        cur.append(line)
    if cur:
        out.append("\n".join(cur))
    return out


def _classify(block: str) -> str:
    first = block.splitlines()[0]
    if first.startswith("#"):
        return "heading"
    if first.lstrip().startswith("```") or first.startswith("    "):
        return "code"
    if first.startswith("|"):
        return "table"
    if ORDERED_RE.match(first):
        return "ordered"
    if LIST_RE.match(first):
        return "list"
    return "prose"


def proc_first(body: str) -> bool:
    """True when ordered steps precede the first long-prose run.

    A skill with no ordered steps scores False (nothing procedure-first to
    find — reference-style skills land here by design). A skill whose steps
    come before any run of >= LONG_PROSE_PARAS consecutive prose paragraphs
    scores True: nothing buries the procedure.
    """
    kinds = [_classify(b) for b in blocks(body)]
    first_ordered = next((i for i, k in enumerate(kinds) if k == "ordered"), None)
    if first_ordered is None:
        return False
    run = 0
    for i, kind in enumerate(kinds):
        if kind == "prose":
            run += 1
            if run >= LONG_PROSE_PARAS:
                return first_ordered < i - LONG_PROSE_PARAS + 1
        else:
            run = 0
    return True


def has_boundary(body: str, description: str) -> bool:
    """True when the skill states its own negative scope (when NOT to use)."""
    if BOUNDARY_HEADING_RE.search(body) or BOUNDARY_LINE_RE.search(body):
        return True
    return bool(BOUNDARY_DESC_RE.search(description or ""))


def has_fallback(body: str) -> bool:
    return bool(FALLBACK_RE.search(body))


def reference_weight(skill_dir: Path) -> tuple[int, int]:
    """Return (file count, total line count) under references/."""
    refs = skill_dir / "references"
    if not refs.is_dir():
        return 0, 0
    files = 0
    lines = 0
    for p in sorted(refs.rglob("*")):
        if not p.is_file():
            continue
        files += 1
        try:
            with p.open(encoding="utf-8", errors="replace") as fh:
                lines += sum(1 for _ in fh)
        except OSError:
            continue
    return files, lines


def audit_skill(skill_dir: Path) -> dict | None:
    """Audit one skill folder; None when it has no SKILL.md."""
    sm = skill_dir / "SKILL.md"
    if not sm.is_file():
        return None
    text = sm.read_text(encoding="utf-8", errors="replace")
    fm, _err = validate_skills.parse_frontmatter(text)
    _fence, body = split_frontmatter(text)
    ref_files, ref_lines = reference_weight(skill_dir)
    maturity = (fm.get("maturity") or "ready").strip().lower()
    origin = (fm.get("origin") or "").strip().lower()
    return {
        "name": fm.get("name") or skill_dir.name,
        "maturity": maturity,
        "deprecated": maturity == "deprecated",
        "body_lines": len(body.splitlines()),
        "ref_files": ref_files,
        "ref_lines": ref_lines,
        "boundary": has_boundary(body, fm.get("description") or ""),
        "fallback": has_fallback(body),
        "proc_first": proc_first(body),
        "source": origin == "library" or has_human_source(text),
    }


def audit_skills(root: Path | None = None) -> list[dict]:
    """Audit every skill folder under root (default: the published corpus)."""
    base = Path(root) if root else SKILLS
    rows: list[dict] = []
    if not base.is_dir():
        return rows
    for d in sorted(base.iterdir()):
        if not d.is_dir():
            continue
        row = audit_skill(d)
        if row is not None:
            rows.append(row)
    return rows


def summarize(rows: list[dict]) -> dict:
    """Counts over live (non-deprecated) skills — the corpus agents route to."""
    live = [r for r in rows if not r["deprecated"]]

    def count(key: str, value: bool = False) -> int:
        return sum(1 for r in live if r[key] is value)

    return {
        "skills": len(rows),
        "live": len(live),
        "deprecated": len(rows) - len(live),
        "body_over_soft": sum(1 for r in live if r["body_lines"] > BODY_SOFT_LINES),
        "body_over_hard": sum(1 for r in live if r["body_lines"] > BODY_HARD_LINES),
        "no_boundary": count("boundary", False),
        "no_fallback": count("fallback", False),
        "not_proc_first": count("proc_first", False),
        "no_source": count("source", False),
    }


def top_offenders(rows: list[dict], key: str, n: int = 10) -> list[dict]:
    """Top-n live skills by a numeric metric, descending."""
    live = [r for r in rows if not r["deprecated"]]
    return sorted(live, key=lambda r: (-r[key], r["name"]))[:n]


# Reviewed waivers from the Phase 1 style gate: {skill name: reason}.
# Loaded from config/style_exemptions.json — the escape hatch when a legacy
# skill must be edited before its Phase 3 slim/split lands.
STYLE_EXEMPTIONS_FILE = CONFIG / "style_exemptions.json"

_TRUTHY = {"true", "yes", "1", "on"}


def load_style_exemptions(path: Path | None = None) -> dict[str, str]:
    """Return {skill name: reason} from the reviewed exemption list."""
    p = Path(path) if path else STYLE_EXEMPTIONS_FILE
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if not str(k).startswith("_")}


def style_violations(
    folder: Path, exemptions: dict[str, str] | None = None
) -> tuple[list[str], list[str]]:
    """Phase 1 style contract — (errors, warnings) for one skill folder.

    Errors block promotion (both promote paths run this via
    `gates.check_skill_spec`; CI runs it on diff-touched SKILL.md files);
    warnings are advisory and never block.

    Contract (docs/SKILLSBENCH_PLAN.md Phase 1):
      1. body ≤ BODY_HARD_LINES, else error; > BODY_SOFT_LINES, else warning.
         `origin: library` verbatim vendor snapshots are exempt from the line
         count (their references/ are fingerprint-verified separately by
         `gates.library_origin_violations`).
      2. an applicability boundary ("when NOT to use") must exist.
      3. pipeline skills (frontmatter `entry` or `stages`) must declare a
         lightweight fallback.
      4. procedure-first: ordered steps must precede the first long prose run.

    `exemptions` ({name: reason}, default: the reviewed config list) skips
    every style check for a skill — the documented valve for legacy debt that
    must be edited before its Phase 3 slim lands.
    """
    sm = folder / "SKILL.md"
    if not sm.is_file():
        return [], []
    text = sm.read_text(encoding="utf-8", errors="replace")
    fm, err = validate_skills.parse_frontmatter(text)
    if err or not isinstance(fm, dict):
        return [], []  # spec gates report the broken frontmatter; style can't judge
    _fm, body = split_frontmatter(text)
    name = (fm.get("name") or folder.name).strip()
    if exemptions is None:
        exemptions = load_style_exemptions()
    if name in exemptions:
        return [], []

    errors: list[str] = []
    warnings: list[str] = []

    n = len(body.splitlines())
    if (fm.get("origin") or "").strip().lower() != "library":
        if n > BODY_HARD_LINES:
            errors.append(
                f"{name}: style: body {n} lines > {BODY_HARD_LINES}-line hard cap "
                "— move detail into references/"
            )
        elif n > BODY_SOFT_LINES:
            warnings.append(
                f"{name}: style: body {n} lines > {BODY_SOFT_LINES}-line soft cap"
            )

    if not has_boundary(body, fm.get("description") or ""):
        errors.append(
            f"{name}: style: no applicability boundary — add a 'When NOT to use' "
            "line (description or body)"
        )

    entry = (fm.get("entry") or "").strip().lower() in _TRUTHY
    stages = [s for s in (fm.get("stages") or "").split(",") if s.strip()]
    if (entry or stages) and not has_fallback(body):
        errors.append(
            f"{name}: style: pipeline skill (entry/stages) without a lightweight "
            "fallback — declare what to do when a required tool/gate is unavailable"
        )

    if not proc_first(body):
        errors.append(
            f"{name}: style: not procedure-first — ordered steps must precede "
            "long prose / appendix material"
        )

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SkillsBench audit of the skill corpus.")
    ap.add_argument(
        "--root", default=None, help="Skills dir (default: published corpus)."
    )
    args = ap.parse_args(argv)

    rows = audit_skills(Path(args.root) if args.root else None)
    print(json.dumps({"summary": summarize(rows), "skills": rows}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
