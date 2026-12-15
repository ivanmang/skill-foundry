#!/usr/bin/env python3
"""harness-mcp — expose the skill-ops loop to any MCP-capable agent.

Tools:
  skills_list     list/search skills (published + drafts)
  skills_load     return a skill's SKILL.md (+ note where references live)
  capture_skill   draft a NEW skill into hub/inbox/
  teach           log a correction (a lesson about an existing skill)
  promote         direct | pr | propose | apply (learnings or a named skill draft)

First-class tools: each calls the `skill_foundry` library **in-process** (via the
shared dispatcher) — no shelling out to `./harness`. Behavior is identical to the
CLI because it's the same code path.

Dependency:
  pip install fastmcp          # or: uv pip install fastmcp

Run (local / stdio):
  python3 mcp/server.py                          # stdio (attach to an agent directly)
  fastmcp run mcp/server.py                     # FastMCP CLI (stdio)

Run (hosted on b10, HTTP):
  fastmcp run mcp/server.py --transport http --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parent.parent

try:
    from fastmcp import FastMCP
except ImportError:  # pragma: no cover
    print("fastmcp is required — install it: pip install fastmcp", file=sys.stderr)
    raise SystemExit(1)

sys.path.insert(
    0, str(HARNESS)
)  # in case the server is launched from a cwd other than the repo
from skill_foundry import dispatch  # noqa: E402
from skill_foundry.lib import loader  # noqa: E402
from skill_foundry.lib import metrics  # noqa: E402

mcp = FastMCP("harness-mcp")


def _run(*argv: str) -> str:
    """Dispatch a verb in-process and return its combined stdout+stderr."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            dispatch.dispatch(argv[0], list(argv[1:]))
    except Exception as exc:  # pragma: no cover - defensive
        print(f"error: {exc}", file=buf)
    return buf.getvalue().rstrip()


@mcp.tool()
def skills_list(
    search: str = "", inbox: bool = False, why: str = "", task: str = ""
) -> str:
    """List/search skills. Set inbox=true for pending drafts only.

    why: optional one-line reasoning behind the search (recorded in telemetry).
    task: optional task id tag (recorded in telemetry).
    """
    args = ["skills", "--json"]
    if inbox:
        args.append("--inbox")
    if search:
        args += ["--search", search]
    if why:
        args += ["--why", why]
    if task:
        args += ["--task", task]
    return _run(*args)


@mcp.tool()
def skills_retrieve(query: str, why: str = "", task: str = "") -> str:
    """Rank skills for a task. Call this before skills_load.

    Returns the best skill and its typed-edge neighbors (depends_on,
    composes_with, similar_to). Load the best one, then its neighbors
    as the task needs them. Do not load the whole library.
    """
    args = ["skills", "--retrieve", query]
    if why:
        args += ["--why", why]
    if task:
        args += ["--task", task]
    return _run(*args)


@mcp.tool()
def skills_compile(query: str, why: str = "", task: str = "") -> str:
    """Retrieve skills for a task and order them into an executable plan.

    depends_on edges set the order (prerequisites first). Load skills in
    the order returned. Call this when the task is a multi-step workflow.
    """
    args = ["skills", "--compile", query]
    if why:
        args += ["--why", why]
    if task:
        args += ["--task", task]
    return _run(*args)


@mcp.tool()
def skills_load(name: str, why: str = "", trigger: str = "", task: str = "") -> str:
    """Return a skill's SKILL.md (published first, then inbox drafts).

    why: one-line reasoning behind the load (recorded in telemetry).
    trigger: how the skill was chosen — user-typed | agent-proactive |
    searched-then-loaded | composed-by-skill.
    task: optional task id tag (recorded in telemetry).
    """
    found = loader.skill_body(name)
    if found is None:
        metrics.skill_load(
            name,
            via="mcp",
            found=False,
            reason=why or None,
            trigger=trigger or None,
            task=task or None,
        )
        return f"skill '{name}' not found"
    body, refs = found
    metrics.skill_load(
        name,
        via="mcp",
        found=True,
        reason=why or None,
        trigger=trigger or None,
        task=task or None,
    )
    return loader.render_loaded(body, refs)


@mcp.tool()
def capture_skill(name: str, description: str, body: str = "") -> str:
    """Draft a NEW skill into hub/inbox/<name>/SKILL.md (promote it later)."""
    return _run("capture-skill", name, "--description", description, "--body", body)


@mcp.tool()
def teach(wrong: str, correct: str, action: str, attribution: str = "") -> str:
    """Log a correction (a lesson about an existing skill) as a pending LRN entry.

    attribution (optional): why this needed a human — missing_skill | wrong_skill |
    not_followed | env_changed | new_knowledge. Records an intervention event.
    """
    args = ["teach", "--wrong", wrong, "--correct", correct, "--action", action]
    if attribution:
        args += ["--attribution", attribution]
    return _run(*args)


@mcp.tool()
def promote(mode: str = "pr", skill_name: str = "") -> str:
    """Promote pending learnings (or a named skill draft) into skills.

    mode: 'pr' (default — branch + push + auto-create the PR; a human merges) |
          'propose' (diff, no write) | 'apply' (write locally).
    Give skill_name to promote that hub/inbox/ draft; otherwise promotes learnings.
    Review is mandatory: gates + built-in judge + LLM judge (SKILL_REVIEWER) run first,
    and nothing is applied unless it APPROVEs.
    """
    if mode not in ("propose", "apply", "pr"):
        return "error: mode must be propose | apply | pr"
    args = [f"--{mode}"]
    if skill_name:
        return _run("promote-skill", skill_name, *args)
    return _run("promote", *args)


if __name__ == "__main__":
    mcp.run()
