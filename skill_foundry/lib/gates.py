"""Promotion gates — mechanical checks run before a skill/learning is published.

Enforced invariants (make every promotion safe):
  - **add-only**: a promotion only *adds* to the shared corpus; it never removes
    or modifies an existing check. Two exceptions: (1) retirement — replacing
    `maturity` with `deprecated` and no other removed line; (2) the frontmatter
    `description`, `category`, and `relations` fields, which are discovery
    metadata (hub index, --category install filters, SkillDAG edges) rather
    than checks or knowledge bodies.
  - **no secrets**: token / private-key patterns are rejected.
  - **size cap**: diffs stay small and reviewable. `origin: library` vendor
    snapshots are exempt from the line count only when they are verified
    verbatim: a manifest-backed fingerprint must match the vendored
    `references/` files (see `library_origin_violations`); equally, any
    `references/` file byte-identical to a registered import source is
    exempt (see `_vendor_verified`).
  - **Agent Skills spec**: promote-skill validates the new SKILL.md.
  - **SkillsBench style contract** (docs/SKILLSBENCH_PLAN.md Phase 1): a new or
    edited skill must be compact (body ≤ 400 lines, 250 soft), carry an
    applicability boundary ("when NOT to use"), declare a fallback when it
    fronts a pipeline (entry/stages), and be procedure-first. Exemptions:
    reviewed `config/style_exemptions.json`, and `origin: library` snapshots
    for the line count only (fingerprint-verified separately).

`--ci` runs the same checks against `git diff <base>...HEAD` for the CI/PR
gate, restricted to the shared-source-of-truth paths (.claude/skills + learnings).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from skill_foundry.paths import ROOT
from skill_foundry.lib import validate_skills
from skill_foundry.lib import audit

SECRET_PATTERNS = [
    re.compile(r"glpat-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"(?:sk|rk)-[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
]

MAX_DIFF_LINES = 500
# Higher cap for progressive-disclosure restructures (content moved within a
# skill directory, e.g. SKILL.md body → references/). Normal promotions keep
# the 500-line cap; only diffs that qualify as a restructure use this.
RESTRUCTURE_MAX_DIFF_LINES = 2000

# Retiring a skill is the one edit that may replace a line: `maturity: ready`
# (or draft) becomes `maturity: deprecated`. Every other removal stays blocked.
_MATURITY_LINE = re.compile(r"^maturity:\s*['\"]?([A-Za-z0-9_-]+)['\"]?\s*$")


def unified_diff(old: str, new: str) -> list[str]:
    return list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm=""))


def _maturity_value(body: str) -> str | None:
    match = _MATURITY_LINE.match(body.strip())
    return match.group(1).lower() if match else None


def _is_retirement(removed: list[str], added: list[str]) -> bool:
    """True when the diff only retires a skill (maturity → deprecated)."""
    if not removed or not any(_maturity_value(body) == "deprecated" for body in added):
        return False
    for body in removed:
        value = _maturity_value(body)
        if value is None or value == "deprecated":
            return False
    return True


def _discovery_field_lines(text: str) -> set[int]:
    """1-based line numbers of frontmatter `description`/`category`/`relations`.

    All three are discovery metadata (hub index, --category install filters,
    SkillDAG edges), not a check or knowledge body, so rewriting them
    (including block-scalar continuation lines) is exempt from add-only.
    Precedent: description (023ec66), category re-homes (PR #35/#36);
    `relations` follows the same rule so families can be rewired. Only the
    frontmatter between the first two `---` fences is considered, so body
    prose can never be mistaken for a field.
    """
    result: set[int] = set()
    in_frontmatter = False
    in_field = False
    for idx, line in enumerate(text.splitlines(), start=1):
        if line.strip() == "---":
            if not in_frontmatter:
                in_frontmatter = True
            else:
                break
            continue
        if not in_frontmatter:
            continue
        if in_field:
            if line[:1] in (" ", "\t") or not line.strip():
                result.add(idx)
                continue
            in_field = False
        if line.startswith(("description:", "category:", "relations:")):
            result.add(idx)
            in_field = True
    return result


def _diff_touches_body(old: str, new: str) -> bool:
    """True when an old→new edit changes content below the frontmatter.

    The Phase 1 style contract checks *body* structure (boundary,
    procedure-first, pipeline fallback, size). A frontmatter-only edit — e.g.
    a `relations` rewiring, which is discovery metadata, not a check or body —
    must not force body remediation. Compare only the post-frontmatter text.
    """
    _, old_body = audit.split_frontmatter(old)
    _, new_body = audit.split_frontmatter(new)
    return old_body != new_body


def _removed_lines(old: str, new: str) -> tuple[list[str], list[str], list[int]]:
    """(removed_bodies, added_bodies, removed_line_numbers) for old→new.

    Uses SequenceMatcher so each removed line carries its 1-based line number
    in `old`, letting callers exempt discovery-field lines precisely.
    """
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    removed: list[str] = []
    added: list[str] = []
    removed_nos: list[int] = []
    sm = difflib.SequenceMatcher(None, old_lines, new_lines)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            for k in range(i1, i2):
                body = old_lines[k].strip()
                if body:
                    removed.append(body)
                    removed_nos.append(k + 1)
        if tag in ("replace", "insert"):
            added.extend(new_lines[j1:j2])
    return removed, added, removed_nos


def _diff_bodies(diff_text: str) -> tuple[list[str], list[str]]:
    removed: list[str] = []
    added: list[str] = []
    for line in diff_text.splitlines():
        if (
            line.startswith("+++")
            or line.startswith("---")
            or line.startswith("@@")
            or line.startswith("diff ")
        ):
            continue
        if line.startswith("+"):
            added.append(line[1:].strip())
        elif line.startswith("-"):
            body = line[1:].strip()
            if body:
                removed.append(body)
    return removed, added


def add_only_violations(diff_text: str) -> list[str]:
    """Removed lines in a unified diff, except a maturity retirement."""
    removed, added = _diff_bodies(diff_text)
    if _is_retirement(removed, added):
        return []
    return [f"removed/modified line: {body[:80]}" for body in removed]


def check_add_only(old: str, new: str) -> list[str]:
    """Removed lines old→new, exempting discovery fields and retirement."""
    removed, added, removed_nos = _removed_lines(old, new)
    exempt = _discovery_field_lines(old)
    kept = [body for body, n in zip(removed, removed_nos) if n not in exempt]
    if _is_retirement(kept, added):
        return []
    return [f"removed/modified line: {body[:80]}" for body in kept]


def check_secrets(text: str) -> list[str]:
    violations = []
    for pat in SECRET_PATTERNS:
        m = pat.search(text)
        if m:
            violations.append(f"possible secret: {m.group(0)[:24]}…")
    return violations


def added_line_count(diff_text: str) -> int:
    return sum(
        1
        for line in diff_text.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def check_size_text(diff_text: str, max_lines: int = MAX_DIFF_LINES) -> list[str]:
    added = added_line_count(diff_text)
    if added > max_lines:
        return [f"diff adds {added} lines (max {max_lines})"]
    return []


def check_size(old: str, new: str, max_lines: int = MAX_DIFF_LINES) -> list[str]:
    return check_size_text("\n".join(unified_diff(old, new)), max_lines)


def _skill_origin_from_tree(name: str) -> str:
    """`origin` frontmatter of .claude/skills/<name>/SKILL.md in the worktree."""
    sm = ROOT / ".claude" / "skills" / name / "SKILL.md"
    try:
        text = sm.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    fm, err = validate_skills.parse_frontmatter(text)
    if err or not isinstance(fm, dict):
        return ""
    return str(fm.get("origin") or "")


def _fingerprint_files(root: Path, rel_paths: list[str]) -> str:
    """Stable hash over (relative path, content).

    Must mirror `skill_foundry.lib.importer.fingerprint_files` — the hash that
    vendor `references/` snapshots carry in their `metadata.fingerprint` and in
    the import manifest. Duplicated here (not imported) to keep this module
    free of the importer import cycle and testable via `ROOT` monkeypatching.
    """
    h = hashlib.sha256()
    for rel in sorted(rel_paths):
        h.update(rel.encode())
        h.update(b"\0")
        try:
            content = (root / rel).read_bytes()
        except OSError:
            content = b""
        h.update(hashlib.sha256(content).digest())
    return h.hexdigest()


_FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)^---\s*$", re.MULTILINE | re.DOTALL)


def _library_meta(folder: Path) -> tuple[str, str]:
    """(source, fingerprint) from a SKILL.md `metadata:` block; ('', '') absent."""
    try:
        text = (folder / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", ""
    m = _FRONT_MATTER_RE.search(text)
    if not m:
        return "", ""
    source = fingerprint = ""
    in_meta = False
    for raw in m.group(1).splitlines():
        if not in_meta:
            if raw.strip() == "metadata:":
                in_meta = True
            continue
        if raw[:1] not in (" ", "\t"):
            break
        s = raw.strip()
        if s.startswith("source:"):
            source = s[len("source:") :].strip()
        elif s.startswith("fingerprint:"):
            fingerprint = s[len("fingerprint:") :].strip()
    return source, fingerprint


def library_origin_violations() -> list[str]:
    """Every `origin: library` skill must be a fingerprint-verified snapshot.

    The size-cap exemption trusts that a library skill's `references/` are a
    verbatim, fingerprint-tracked vendor copy. Enforce it here instead of taking
    it on faith: the skill must have a manifest candidate
    (`hub/imports/<metadata.source>/manifest.json`) whose fingerprint matches
    both the SKILL.md `metadata.fingerprint` and a fresh hash of the vendored
    `references/` files. A hand-written skill that merely tags itself
    `origin: library` has no such candidate and is caught.
    """
    skills_dir = ROOT / ".claude" / "skills"
    if not skills_dir.is_dir():
        return []
    violations: list[str] = []
    for d in sorted(skills_dir.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        if _skill_origin_from_tree(d.name) != "library":
            continue
        name = d.name
        source, fingerprint = _library_meta(d)
        if not source:
            violations.append(
                f"{name}: origin 'library' but SKILL.md has no metadata.source"
            )
            continue
        man = None
        man_path = ROOT / "hub" / "imports" / source / "manifest.json"
        try:
            man = json.loads(man_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            man = None
        cand = None
        if isinstance(man, dict) and isinstance(man.get("candidates"), list):
            for c in man["candidates"]:
                if isinstance(c, dict) and c.get("name") == name:
                    cand = c
                    break
        if cand is None:
            violations.append(
                f"{name}: no manifest candidate in hub/imports/{source}/manifest.json"
            )
            continue
        want = str(cand.get("fingerprint") or "")
        if not fingerprint or fingerprint != want:
            violations.append(
                f"{name}: metadata.fingerprint "
                f"{fingerprint[:12] or '<missing>'}… != manifest {want[:12]}…"
            )
        actual = _fingerprint_files(
            d / "references", [str(f) for f in (cand.get("files") or [])]
        )
        if actual != want:
            violations.append(
                f"{name}: references/ hash {actual[:12]}… != manifest fingerprint "
                f"{want[:12]}…"
            )
    return violations


def _local_source_roots() -> list[Path]:
    """Filesystem roots of registered import sources (never network)."""
    try:
        from skill_foundry.lib import importer

        out: list[Path] = []
        for entry in (importer.load_registry().get("sources") or {}).values():
            loc = (entry or {}).get("location") or ""
            if not loc or loc.startswith(("http://", "https://", "git@", "ssh://")):
                continue  # a git source would clone at gate time
            p = Path(os.path.expanduser(os.path.expandvars(loc)))
            if p.is_dir():
                out.append(p.resolve())
        return out
    except Exception:
        return []


def _vendor_snapshot_records() -> dict[str, dict]:
    """Committed vendor-snapshot records: hub/imports/*/extends.json.

    {repo-relative path: {"sha256": ..., "source_path": ...}} — the
    CI-verifiable provenance for files vendored into native skills (extend
    merges). Generated at vendor time; a drifted file no longer matches its
    sha256 and stops being exempt.
    """
    records: dict[str, dict] = {}
    imports_dir = ROOT / "hub" / "imports"
    if not imports_dir.is_dir():
        return records
    for p in imports_dir.glob("*/extends.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in data.get("files", []):
            if isinstance(entry, dict) and entry.get("path") and entry.get("sha256"):
                records[entry["path"]] = entry
    return records


def _vendor_verified(path: str, roots: list[Path] | None = None) -> bool:
    """True when an added `references/` file is a verbatim vendor snapshot.

    Two verification anchors, same rationale as the `origin: library` size-cap
    waiver (fingerprint-tracked copies, not hand-review prose):
      (a) byte-identical to a file of a registered local import source — the
          dev-machine check (extend merges vendor from ~/npu_skills);
      (b) a committed hub/imports/<source>/extends.json record whose sha256
          matches — the CI check, where the source tree is absent.
    """
    if "references/" not in path:
        return False
    try:
        blob = (ROOT / path).read_bytes()
    except OSError:
        return False
    if roots is None:
        roots = _local_source_roots()
    rel = path.split("references/", 1)[1]
    if any((r / rel).is_file() and (r / rel).read_bytes() == blob for r in roots):
        return True
    rec = _vendor_snapshot_records().get(path)
    if rec is None:
        return False
    return hashlib.sha256(blob).hexdigest() == rec["sha256"]


def scoped_added_line_count(diff_text: str) -> int:
    """Added lines, excluding verbatim vendor snapshots.

    Exempt: files under an `origin: library` skill, and any `references/`
    file byte-identical to a registered import source (`_vendor_verified`) —
    both are fingerprint-trackable copies, not hand-reviewed prose. Normal
    promotions keep the full size cap.
    """
    count = 0
    current_file = ""
    origins: dict[str, str] = {}
    verified: dict[str, bool] = {}

    def origin_of(name: str) -> str:
        if name not in origins:
            origins[name] = _skill_origin_from_tree(name)
        return origins[name]

    def is_exempt(path: str) -> bool:
        if path not in verified:
            name = path[len(".claude/skills/") :].split("/", 1)[0]
            verified[path] = bool(name) and (
                origin_of(name) == "library" or _vendor_verified(path)
            )
        return verified[path]

    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            body = line[4:]
            current_file = body[2:] if body.startswith("b/") else ""
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        if current_file.startswith(".claude/skills/") and is_exempt(current_file):
            continue
        count += 1
    return count


def check_skill_spec(folder: Path) -> list[str]:
    """Spec + metadata + SkillsBench style contract for one skill folder.

    Used by both promote paths (native drafts and library imports), so the
    style gate runs wherever a skill enters the corpus.
    """
    return (
        validate_skills.validate_skill(folder)
        + validate_skills.check_skill_metadata(folder)
        + audit.style_violations(folder)[0]
    )


def gate(
    old: str,
    new: str,
    skill_folder: Path | None = None,
    max_lines: int = MAX_DIFF_LINES,
) -> list[str]:
    """Run all gates on an old→new transformation. Returns [] when clean."""
    v = check_add_only(old, new) + check_secrets(new) + check_size(old, new, max_lines)
    if skill_folder is not None:
        v += check_skill_spec(skill_folder)
    return v


def _git(*args: str) -> str:
    """Run git in the repo root and return stdout ('' on failure)."""
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def _blob_is_text(rev_path: str) -> bool | None:
    """Text-ness of `git show <rev>:<path>`: True/False, None when absent.

    Binary references (PNG charts, decks, PDFs) carry no text lines for the
    add-only gate to compare — and `_git`'s strict UTF-8 decode would crash
    on them. Absent (None) is not binary: one-sided files are legitimate
    (a newly added reference has no base side).
    """
    probe = subprocess.run(
        ["git", "-C", str(ROOT), "cat-file", "-e", rev_path],
        capture_output=True,
    )
    if probe.returncode != 0:
        return None
    blob = subprocess.run(
        ["git", "-C", str(ROOT), "show", rev_path], capture_output=True
    )
    if blob.returncode != 0:
        return None
    try:
        blob.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _skill_dir_of(path: str) -> str | None:
    """Return the skill directory for a .claude/skills/<name>/... path, or None."""
    parts = path.split("/")
    if len(parts) >= 3 and parts[0] == ".claude" and parts[1] == "skills":
        return "/".join(parts[:3])
    return None


def _moved_bodies(removed: list[str], other_files_new: list[str]) -> set[str]:
    """Bodies that appear in any other file under the same skill (a move)."""
    present: set[str] = set()
    for content in other_files_new:
        for line in content.splitlines():
            body = line.strip()
            if body:
                present.add(body)
    return {b for b in removed if b in present}


def _ci_add_only_violations(base: str) -> list[str]:
    """Add-only across base...HEAD, per file, with discovery fields exempt.

    Resolving the frontmatter `description` line range needs the *old* file
    content, so each changed file's old/new blobs are compared directly instead
    of scanning one flat diff (which only carries removed line bodies).

    Move exemption: a line removed from a skill's SKILL.md is not a violation
    if the same stripped body appears in another file under the same skill
    directory (content moved into references/, not deleted).
    """
    merge_base = _git("merge-base", base, "HEAD").strip() or base
    files = _git(
        "diff", "--name-only", f"{base}...HEAD", "--", ".claude/skills", "learnings"
    ).split()
    # Group new content of other files by skill directory for the move check.
    by_skill: dict[str, list[str]] = {}
    for path in files:
        skill = _skill_dir_of(path)
        if not skill:
            continue
        if _blob_is_text(f"HEAD:{path}") is False:
            continue  # binary references can't carry a moved line
        new_content = _git("show", f"HEAD:{path}")
        by_skill.setdefault(skill, []).append(new_content)

    violations: list[str] = []
    for path in files:
        # Binary content on either side has no text lines to gate; skipping
        # keeps _git's strict UTF-8 decode from crashing on PNGs/decks.
        if (
            _blob_is_text(f"{merge_base}:{path}") is False
            or _blob_is_text(f"HEAD:{path}") is False
        ):
            continue
        old = _git("show", f"{merge_base}:{path}")
        new = _git("show", f"HEAD:{path}")
        if not old and not new:
            continue
        skill = _skill_dir_of(path)
        is_skill_md = path.endswith("/SKILL.md")
        if skill and is_skill_md:
            removed, added, removed_nos = _removed_lines(old, new)
            exempt = _discovery_field_lines(old)
            kept = [body for body, n in zip(removed, removed_nos) if n not in exempt]
            # Other files in the same skill (exclude this SKILL.md itself).
            others = []
            for other in files:
                if other == path or _skill_dir_of(other) != skill:
                    continue
                if _blob_is_text(f"HEAD:{other}") is False:
                    continue  # binary references can't carry a moved line
                others.append(_git("show", f"HEAD:{other}"))
            moved = _moved_bodies(kept, others)
            kept = [b for b in kept if b not in moved]
            if _is_retirement(kept, added):
                continue
            violations += [f"removed/modified line: {body[:80]}" for body in kept]
        else:
            violations += check_add_only(old, new)
    return violations


def _is_restructure_diff(diff_text: str) -> bool:
    """True if the diff moves content within a skill (not a pure addition).

    A restructure is detected when at least one skill directory both loses
    lines from a file and gains lines in another file under the same skill.
    This is the progressive-disclosure case (body → references/).
    """
    removed_by_skill: dict[str, set[str]] = {}
    added_by_skill: dict[str, set[str]] = {}
    current_file = ""
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            body = line[4:]
            current_file = body[2:] if body.startswith("b/") else ""
            continue
        if not current_file.startswith(".claude/skills/"):
            continue
        skill = current_file[len(".claude/skills/") :].split("/", 1)[0]
        if not skill:
            continue
        if line.startswith("+") and not line.startswith("+++"):
            body = line[1:].strip()
            if body:
                added_by_skill.setdefault(skill, set()).add(body)
        elif line.startswith("-") and not line.startswith("---"):
            body = line[1:].strip()
            if body:
                removed_by_skill.setdefault(skill, set()).add(body)
    for skill, removed in removed_by_skill.items():
        added = added_by_skill.get(skill, set())
        if removed and added and (removed & added):
            return True
    return False


def ci_check(base: str = "origin/main") -> list[str]:
    """Gate the current branch's diff vs <base> (for the CI/PR gate).

    If <base> can't be resolved (no fetch), the diff is empty, so add-only,
    secrets, and size see nothing. The spec checks still run on the working tree.
    """
    violations: list[str] = []
    diff = _git("diff", f"{base}...HEAD", "--", ".claude/skills", "learnings")
    # Same mechanical gates as promote: add-only (description + retirement
    # excepted), secrets, size.
    violations += _ci_add_only_violations(base)
    violations += check_secrets(diff)
    # The size-cap waiver for `origin: library` skills is only legitimate when
    # their vendor snapshot is fingerprint-verified; enforce that before waiving.
    violations += library_origin_violations()
    size_added = scoped_added_line_count(diff)
    size_cap = (
        RESTRUCTURE_MAX_DIFF_LINES if _is_restructure_diff(diff) else MAX_DIFF_LINES
    )
    if size_added > size_cap:
        violations.append(f"diff adds {size_added} lines (max {size_cap})")
    skills_dir = ROOT / ".claude" / "skills"
    if skills_dir.is_dir():
        for d in sorted(skills_dir.iterdir()):
            if d.is_dir() and not d.name.startswith("."):
                violations += validate_skills.validate_skill(
                    d
                ) + validate_skills.check_skill_metadata(d)
        known = {
            d.name
            for d in skills_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        }
        for d in sorted(skills_dir.iterdir()):
            if d.is_dir() and not d.name.startswith("."):
                violations += validate_skills.check_relations(d, known)
        # Phase 1 style contract (docs/SKILLSBENCH_PLAN.md): gate only the
        # SKILL.md files whose *body* this branch adds or edits. A
        # frontmatter-only edit (e.g. a `relations` rewiring — discovery
        # metadata, not a body) does not force body remediation. Untouched
        # legacy skills are Phase 3 debt, not CI failures.
        merge_base = _git("merge-base", base, "HEAD").strip() or base
        touched: set[str] = set()
        for p in _git(
            "diff", "--name-only", f"{base}...HEAD", "--", ".claude/skills"
        ).split():
            if not (p.startswith(".claude/skills/") and p.endswith("/SKILL.md")):
                continue
            name = p[len(".claude/skills/") :].split("/", 1)[0]
            if _diff_touches_body(
                _git("show", f"{merge_base}:{p}"), _git("show", f"HEAD:{p}")
            ):
                touched.add(name)
        for name in sorted(touched):
            folder = skills_dir / name
            if not folder.is_dir():
                continue
            style_errors, style_warnings = audit.style_violations(folder)
            for w in style_warnings:
                print(f"⚠ style (advisory): {w}", file=sys.stderr)
            violations += style_errors
    return violations


def _dedupe(v: list[str]) -> list[str]:
    return list(dict.fromkeys(v))


def _fix_hint(violation: str) -> str:
    if "frontmatter '" in violation and "is required" in violation:
        m = re.search(r"frontmatter '(\w+)' is required", violation)
        return f"add `{m.group(1) if m else '…'}: <value>` to the SKILL.md frontmatter"
    if "origin '" in violation and "invalid" in violation:
        return f"set `origin` to one of {sorted(validate_skills.KNOWN_ORIGINS)}"
    if "maturity '" in violation and "invalid" in violation:
        return f"set `maturity` to one of {sorted(validate_skills.KNOWN_MATURITY)}"
    if "possible secret" in violation:
        return "remove the credential/token from the content"
    if "style: body" in violation and "hard cap" in violation:
        return "move detail into references/ and keep the SKILL.md body compact"
    if "no applicability boundary" in violation:
        return (
            "add a 'When NOT to use' section or a 'not for …' clause in the description"
        )
    if "without a lightweight fallback" in violation:
        return "declare the degraded path when a required tool/gate is unavailable"
    if "not procedure-first" in violation:
        return (
            "put ordered steps before long prose; move appendix material to references/"
        )
    if "removed/modified line" in violation:
        return "promotion is add-only — restore the line and append instead"
    if "diff adds" in violation:
        return "split into smaller, reviewable diffs"
    if "does not match parent directory" in violation:
        return "make the `name` field match the folder name"
    if "no metadata.source" in violation:
        return "add metadata: {source: <import-source>, fingerprint: <hash>} or set origin: native"
    if "no manifest candidate" in violation:
        return "re-run ./harness import <source> --sync to regenerate the manifest"
    if "metadata.fingerprint" in violation or "references/ hash" in violation:
        return "refresh the vendor snapshot: ./harness import <source> --sync"
    if "invalid" in violation and "name" in violation:
        return "rename to [a-z0-9-], no leading/trailing/consecutive hyphens"
    if "description" in violation:
        return "set a description (≤1024 chars) stating what + when"
    return ""


def violations_json(violations: list[str]) -> list[dict]:
    return [{"violation": v, "fix": _fix_hint(v)} for v in _dedupe(violations)]


def render(violations: list[str]) -> None:
    for item in violations_json(violations):
        print(f"  ✗ {item['violation']}", file=sys.stderr)
        if item["fix"]:
            print(f"    ↳ fix: {item['fix']}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Promotion gates (add-only · secrets · size · spec)."
    )
    ap.add_argument(
        "--ci", action="store_true", help="Check current branch vs a base ref (for CI)."
    )
    ap.add_argument("--base", default="origin/main", help="Base ref for --ci.")
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = ap.parse_args(argv)

    if args.ci:
        v = ci_check(args.base)
    else:
        data = sys.stdin.read()
        if "--- GATE-SPLIT ---" in data:
            old, _, new = data.partition("\n--- GATE-SPLIT ---\n")
        else:
            old, new = "", data
        v = gate(old, new)

    if v:
        if args.json:
            print(json.dumps({"status": "blocked", "violations": violations_json(v)}))
        else:
            for item in violations_json(v):
                print(f"✗ {item['violation']}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"status": "ok"}))
    else:
        print("gates: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
