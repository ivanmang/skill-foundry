#!/usr/bin/env python3
"""Promote a skill draft from hub/inbox/ into .claude/skills/ (+ PR).

Usage:
  ./harness promote-skill                 # list drafts and pick one (TTY)
  ./harness promote-skill <name> --propose   # show what would be copied + gate dry-run
  ./harness promote-skill <name> --apply     # copy + remove draft (no commit)
  ./harness promote-skill <name> --pr        # copy + commit + push + create PR
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import subprocess
import sys

from skill_foundry.paths import ROOT as HARNESS  # noqa: E402
from skill_foundry.cli import promote as PR  # noqa: E402 — reuse remote_web_url / create_mr
from skill_foundry.lib import browser as _browser  # noqa: E402
from skill_foundry.lib import audit, gates  # noqa: E402
from skill_foundry.lib import metrics, reviewer  # noqa: E402

INBOX = HARNESS / "hub" / "inbox"
LIVE = HARNESS / ".claude" / "skills"


def drafts() -> list[str]:
    if not INBOX.exists():
        return []
    return sorted(
        d.name for d in INBOX.iterdir() if d.is_dir() and (d / "SKILL.md").exists()
    )


def _style_warnings(folder) -> None:
    """Print the soft-cap style advisories (never block) for a draft."""
    _errors, warnings = audit.style_violations(folder)
    for w in warnings:
        print(f"⚠ style (advisory): {w}", file=sys.stderr)


def _mechanical_gates(src) -> list[str]:
    """Spec + secrets + style-contract violations for a draft folder."""
    body = (src / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    return list(
        dict.fromkeys(gates.check_skill_spec(src) + gates.check_secrets(body))
    )


def _blocked(name: str, violations: list[str], json_out: bool, propose: bool) -> int:
    verb = "would be blocked" if propose else "blocked"
    if json_out:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "name": name,
                    "violations": gates.violations_json(violations),
                }
            )
        )
    else:
        print(f"✗ promotion {verb} by gates (fix the violation):", file=sys.stderr)
        gates.render(violations)
    return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Promote a skill draft into .claude/skills/."
    )
    ap.add_argument("name", nargs="?", help="Draft name (default: pick interactively).")
    ap.add_argument(
        "--propose", action="store_true", help="Show what would be copied (no write)."
    )
    ap.add_argument(
        "--apply",
        action="store_true",
        help="Copy into .claude/skills/ and remove the draft.",
    )
    ap.add_argument(
        "--pr",
        action="store_true",
        help="--apply + commit + push + open a PR (human merges).",
    )
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = ap.parse_args(argv)

    names = drafts()
    if not names:
        print("No skill drafts in hub/inbox/ — run: ./harness capture-skill <name>")
        return 0

    name = args.name
    if not name:
        if not sys.stdin.isatty():
            print("drafts: " + ", ".join(names), file=sys.stderr)
            print("pass a draft name", file=sys.stderr)
            return 2
        for i, n in enumerate(names, 1):
            print(f"  {i}) {n}")
        sel = input("Pick a draft (name or number): ").strip()
        name = (
            names[int(sel) - 1]
            if sel.isdigit() and 1 <= int(sel) <= len(names)
            else sel
        )
    if name not in names:
        print(f"draft '{name}' not found. Drafts: {names}", file=sys.stderr)
        return 2

    src = INBOX / name
    dst = LIVE / name
    if dst.exists():
        print(f"error: {dst} already exists — remove it first", file=sys.stderr)
        return 1

    if args.propose:
        files = [str(p.relative_to(src)) for p in sorted(src.rglob("*")) if p.is_file()]
        sm = src / "SKILL.md"
        body = sm.read_text(encoding="utf-8") if sm.exists() else ""
        # Dry-run the same mechanical gates as --apply (spec + secrets +
        # SkillsBench style contract) so problems surface before review.
        _style_warnings(src)
        violations = _mechanical_gates(src)
        if violations:
            return _blocked(name, violations, args.json, propose=True)
        if args.json:
            print(
                json.dumps(
                    {
                        "status": "proposed",
                        "name": name,
                        "dest": str(dst.relative_to(HARNESS)),
                        "files": files,
                        "removes_draft": True,
                        "skill_md": body,
                    }
                )
            )
        else:
            print(f"### promote {name} → .claude/skills/{name}")
            for f in files:
                print(f"  + {f}")
            print(f"  - {src.relative_to(HARNESS)} (draft removed)")
            if sm.exists():
                print(f"\n--- SKILL.md ---\n{body}")
        return 0

    if not (args.apply or args.pr):
        print("choose --propose / --apply / --pr", file=sys.stderr)
        return 2

    if args.pr and not any(
        os.environ.get(k)
        for k in ("GITCODE_TOKEN", "GITLAB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")
    ):
        print(
            "\n"
            "⚠️  No PR token is set — the PR will NOT be auto-created.\n"
            "    `--pr` will push the branch and print a manual PR-new URL instead.\n"
            "    To enable auto PR creation, add to env.sh (gitignored) and re-source:\n"
            "      GitHub:  export GH_TOKEN=<github token>          # (or run `gh auth login`)\n"
            "      External gitcode-origin repos: export GITCODE_TOKEN=<gitcode token>\n",
            file=sys.stderr,
        )

    # ── gates: spec conformance + secrets + style contract — always enforced ──
    _style_warnings(src)
    violations = _mechanical_gates(src)
    if violations:
        return _blocked(name, violations, args.json, propose=False)

    # ── review (mandatory): builtin judge + optional LLM + interactive fallback ──
    body = (src / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    payload = f"# promote skill: {name}\n\n{reviewer.review_criteria()}\n{body}"
    if not reviewer.approve(
        payload, added_text=body, context={"name": name}, new_skill=True
    ):
        if args.json:
            print(
                json.dumps(
                    {
                        "status": "rejected",
                        "name": name,
                        "reason": "review did not APPROVE",
                    }
                )
            )
        else:
            print("✗ review did not APPROVE — nothing applied.")
        return 1

    shutil.copytree(src, dst)
    metrics.record("promote_skill", name=name)
    shutil.rmtree(src)
    if not args.json:
        print(f"✓ promoted {name} → {dst}")

    mr_url = None
    branch = None
    if args.pr:
        branch = f"feat/skill-{name}-{_dt.datetime.now():%Y%m%d}"
        subprocess.run(
            [
                "git",
                "-C",
                str(HARNESS),
                "add",
                "-A",
                str(LIVE.relative_to(HARNESS)),
                str(INBOX.relative_to(HARNESS)),
            ],
            check=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(HARNESS),
                "-c",
                "user.name=skill-foundry",
                "-c",
                "user.email=harness@example.com",
                "checkout",
                "-b",
                branch,
            ],
            check=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(HARNESS),
                "-c",
                "user.name=skill-foundry",
                "-c",
                "user.email=harness@example.com",
                "commit",
                "-m",
                f"feat: promote skill {name}",
            ],
            check=True,
        )
        if not args.json:
            print(f"Committed on branch '{branch}'.")
        pushed = subprocess.run(
            ["git", "-C", str(HARNESS), "push", "-u", "origin", branch]
        )
        if pushed.returncode == 0:
            web = PR.remote_web_url(HARNESS)
            if web:
                url, created = PR.create_mr(
                    web, branch, "main", f"feat: promote skill {name}"
                )
                mr_url = url
                if not args.json:
                    print(
                        f"\n{'✓ Opened pull request (human merges)' if created else 'Pushed branch. Open the PR'}:\n  {url}"
                    )
                try:
                    _browser.open_browser(url)
                except Exception:
                    pass
        else:
            if not args.json:
                print(
                    f"\nPush failed (exit {pushed.returncode}) — push manually: git -C {HARNESS} push -u origin {branch}",
                    file=sys.stderr,
                )
    elif not args.json:
        print(
            "  (--apply: copied locally, not committed. Use --pr to commit + open the PR.)"
        )

    if args.json:
        result = {
            "status": "promoted",
            "name": name,
            "dest": str(dst.relative_to(HARNESS)),
        }
        if args.pr:
            result["branch"] = branch
            result["mr_url"] = mr_url
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
