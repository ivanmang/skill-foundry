#!/usr/bin/env python3
"""DV121 Pi Agent dispatch wrapper.

Wraps `pi --print` (headless, no server) with three dispatch modes:

  1. SINGLE    — dispatch()                         — stateless one-shot (fast parallel sweeps)
  2. SESSION   — dispatch(continue_session=True)    — long collaborative sessions (multi-turn memory)
  3. CHAIN     — dispatch_chain()                   — native subagent hand-offs (pi-subagents)
                dispatch_sequence()                 — deterministic wrapper-orchestrated fallback

All modes parse pi's JSONL event stream (NOT a single JSON object), extract
text + token usage from the final assistant `message_end`, and enforce
dispatcher-side guardrails (iteration cap + E2 dead-loop detection) since pi
has no native --max-iterations or doom_loop.

== Session mode (long collaborative sessions) ==
pi persists sessions to ~/.pi/agent/sessions/. Pass `session_id` +
`continue_session=True` to resume a prior session — the model retains full
context across separate `pi --print` invocations (verified: a secret stored in
one process is recalled in the next via --continue --session <id>). Use this
for iterative refinement (generate → fix → optimize) so you don't re-upload
context every turn.

== Chain mode (subagent hand-offs) ==
pi-subagents (registered in ~/.pi/agent/settings.json `packages: [npm:pi-subagents]`)
provides a native `subagent` tool with 8 builtin agents (scout, planner, worker,
reviewer, context-builder, researcher, delegate, oracle) and chain/parallel/fork
modes — all working in headless `--print` (verified). `dispatch_chain()` invokes
a sequential chain where each step's output flows to the next via `{previous}`,
with real child sessions and forked context. `dispatch_sequence()` is a
deterministic fallback that runs each step as a separate `dispatch()` call,
threading `{previous}` manually and loading skills via `--skill <path>`.

Reference: skills/npu_skills/dv121/e1-standardized-workflow-pi-agent.md §4.6.4.

Usage:
  # Single (stateless)
  python3 dispatch.py --task "analyze MoE kernel IPC" --skill ../b1-golden.md
  python3 dispatch.py --task "say OK" --complexity fast --json

  # Session (multi-turn)
  python3 dispatch.py --task "remember tiling=X" --save-session --json
  python3 dispatch.py --task "what tiling did we pick?" --session-id <id> --continue --json

  # Chain (native subagent hand-offs)
  python3 dispatch.py --chain-file chains/generate-sfa.json --complexity reasoning --json
  # Sequence (deterministic fallback)
  python3 dispatch.py --sequence-file chains/generate-sfa.json --json

Exit code: 0 on success, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

# Authoritative model mapping (e1-standardized-workflow-pi-agent.md §4.6.3).
MODELS = {
    "fast":      "qwen3.6-plus",     # routing, static analysis, log scanning
    "balanced":  "qwen3.7-max",      # calculation, iterative analysis
    "reasoning": "glm-5.2",          # deep reasoning, code generation
    "heavy":     "deepseek-v4-pro",  # longest context, .so analysis
}

# Skill id -> complexity tier. Derived from §4.6.3 (the authoritative table).
SKILL_COMPLEXITY = {
    "A6": "balanced", "B1": "fast", "B3": "fast", "C1": "fast", "E3": "fast",
    "A1": "balanced", "A3": "balanced",
    "D1_D4": "reasoning",
    "A2": "heavy",
}

DEFAULT_MAX_ITERATIONS = 8        # dispatcher-enforced (pi has no native cap)
DEFAULT_DEADLOOP_THRESHOLD = 3    # same tool+args repeated N times -> dead-loop
DEFAULT_PROVIDER = "cannbot"
DEFAULT_TOOLS = "bash,read"
SKILLS_DIR = Path(__file__).resolve().parent.parent  # dv121/ directory


# --------------------------------------------------------------------------- #
# Result dataclasses
# --------------------------------------------------------------------------- #
@dataclass
class ToolCall:
    tool: str = ""
    args: Any = None
    result: Any = None
    error: bool = False


@dataclass
class DispatchResult:
    ok: bool
    text: str = ""
    usage: dict = field(default_factory=dict)
    stop_reason: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    elapsed_s: float = 0.0
    dead_loop: bool = False
    dead_loop_signature: str | None = None
    iteration_cap_hit: bool = False
    raw_events: int = 0
    session_id: str | None = None        # captured from the `session` event
    subagent_results: list[str] = field(default_factory=list)  # subagent tool outputs
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ChainStep:
    """One step in a multi-step workflow."""
    agent: str = "worker"           # builtin: scout/planner/worker/reviewer/...
    task: str = ""                  # may contain {previous} / {task} / {chain_dir}
    skill: str | None = None        # skill name (discoverable) or path
    complexity: str | None = None   # model tier override for this step
    reads: list[str] | None = None  # files the step should read

    @classmethod
    def from_dict(cls, d: dict) -> "ChainStep":
        return cls(agent=d.get("agent", "worker"), task=d.get("task", ""),
                   skill=d.get("skill"), complexity=d.get("complexity"),
                   reads=d.get("reads"))


@dataclass
class ChainResult:
    ok: bool
    steps: list[DispatchResult] = field(default_factory=list)
    final_text: str = ""             # last step's output (the chain's deliverable)
    total_elapsed_s: float = 0.0
    total_tokens: int = 0
    mode: str = ""                   # "native" or "sequence"
    error: str | None = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "mode": self.mode, "final_text": self.final_text,
                "total_elapsed_s": self.total_elapsed_s, "total_tokens": self.total_tokens,
                "error": self.error,
                "steps": [s.to_dict() if isinstance(s, DispatchResult) else s for s in self.steps]}


# --------------------------------------------------------------------------- #
# Core: run `pi --print` and stream-parse the JSONL event stream
# --------------------------------------------------------------------------- #
def _build_cmd(task: str, provider: str, model: str, tools: str | None,
               skill_file: str | None, session_id: str | None,
               continue_session: bool, no_session: bool,
               extra_args: list[str] | None = None) -> list[str]:
    cmd = ["pi", "--print", "--provider", provider, "--model", model,
           "--mode", "json"]
    if tools:                            # None/empty = load ALL tools (needed for
        cmd += ["--tools", tools]        # the subagent extension; an explicit
                                        # allowlist breaks subagent execution)
    if continue_session and session_id:
        cmd += ["--continue", "--session", session_id]   # resume (saves to same session)
    elif no_session:
        cmd.append("--no-session")                       # ephemeral
    # if neither: fresh session, saved (for --save-session mode)
    if skill_file:
        cmd += ["--skill", skill_file]
    if extra_args:
        cmd += extra_args
    cmd.append(task)
    return cmd


def dispatch(task: str, *, skill_file: str | None = None,
             complexity: str = "fast", provider: str = DEFAULT_PROVIDER,
             tools: str = DEFAULT_TOOLS,
             max_iterations: int = DEFAULT_MAX_ITERATIONS,
             deadloop_threshold: int = DEFAULT_DEADLOOP_THRESHOLD,
             timeout: int = 3600, extra_args: list[str] | None = None,
             session_id: str | None = None,
             continue_session: bool = False,
             save_session: bool = False,
             on_event=None) -> DispatchResult:
    """Run one task via `pi --print`, streaming and parsing the JSONL event stream.

    Session modes:
      - save_session=True           : fresh session, SAVED (returns session_id)
      - continue_session + session_id: resume a prior session (multi-turn memory)
      - neither (default)            : --no-session (ephemeral, stateless)
    """
    if complexity not in MODELS:
        raise ValueError(f"unknown complexity {complexity!r}; choose from {list(MODELS)}")
    model = MODELS[complexity]
    no_session = not (save_session or continue_session)
    cmd = _build_cmd(task, provider, model, tools, skill_file,
                     session_id, continue_session, no_session, extra_args=extra_args)

    res = DispatchResult(ok=False, model=model)
    t0 = time.monotonic()

    text_parts: list[str] = []
    last_assistant_usage: dict = {}
    last_stop_reason: str | None = None
    tool_calls: list[ToolCall] = []
    subagent_results: list[str] = []
    last_sig: tuple | None = None
    sig_run = 0
    pending_tool: str | None = None  # track tool name for result capture

    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, bufsize=1)
    except FileNotFoundError:
        res.error = "pi binary not found on PATH"
        res.elapsed_s = time.monotonic() - t0
        return res

    try:
        assert proc.stdout is not None
        for line in proc.stdout:                     # stream JSONL line-by-line
            line = line.rstrip("\n")
            if not line:
                continue
            res.raw_events += 1
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if on_event:
                on_event(ev)
            et = ev.get("type")

            if et == "session":                      # capture session id (first event)
                if not res.session_id:
                    res.session_id = ev.get("id")

            elif et == "tool_execution_start":        # E2 dead-loop + iteration cap
                tn = ev.get("toolName", "")
                pending_tool = tn
                args = ev.get("args")
                sig = (tn, json.dumps(args, sort_keys=True, default=str))
                sig_run = sig_run + 1 if sig == last_sig else 1
                last_sig = sig
                if sig_run >= deadloop_threshold:
                    res.dead_loop = True
                    res.dead_loop_signature = f"same tool+args repeated {sig_run}x: {tn}"
                    proc.kill(); break
                if len(tool_calls) >= max_iterations:
                    res.iteration_cap_hit = True
                    proc.kill(); break

            elif et == "tool_execution_end":
                tn = ev.get("toolName", "")
                tc = ToolCall(tool=tn, args=None, result=ev.get("result"),
                              error=bool(ev.get("isError", False)))
                tool_calls.append(tc)
                if tn == "subagent":                 # capture subagent hand-off output
                    r = ev.get("result")
                    subagent_results.append(
                        r if isinstance(r, str) else json.dumps(r, default=str))
                pending_tool = None

            elif et == "message_update":
                ame = ev.get("assistantMessageEvent") or {}
                if ame.get("type") == "text_delta":
                    text_parts.append(ame.get("delta", ""))

            elif et == "message_end":
                msg = ev.get("message") or {}
                if msg.get("role") == "assistant":   # final assistant msg = authoritative
                    u = msg.get("usage")
                    if u:
                        last_assistant_usage = u
                    if msg.get("stopReason"):
                        last_stop_reason = msg.get("stopReason")

        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        res.error = f"pi process timed out after {timeout}s"
    finally:
        res.elapsed_s = time.monotonic() - t0

    res.text = "".join(text_parts).strip()
    res.usage = last_assistant_usage
    res.stop_reason = last_stop_reason
    res.tool_calls = tool_calls
    res.subagent_results = subagent_results

    if res.dead_loop:
        res.error = res.dead_loop_signature
    elif res.iteration_cap_hit:
        res.error = f"iteration cap reached ({max_iterations} tool calls)"
    res.ok = (not res.dead_loop and not res.iteration_cap_hit
              and res.error is None and bool(res.text))
    return res


# --------------------------------------------------------------------------- #
# Chain mode: native subagent hand-offs (pi-subagents)
# --------------------------------------------------------------------------- #
def _inline_skill(skill: str | None) -> str:
    """Read a skill file (by path or name) and return an inline preamble, or ''."""
    if not skill:
        return ""
    p = Path(skill)
    if not p.is_absolute():
        # try relative to skills dir
        cand = SKILLS_DIR / skill
        if cand.exists():
            p = cand
    if p.exists():
        return f"<skill: {p.name}>\n{p.read_text(encoding='utf-8')}\n</skill>\n\n"
    return ""  # not found; assume it's a discoverable name passed via subagent `skill`


def dispatch_chain(steps: list[ChainStep], *, task_context: str = "",
                   complexity: str = "reasoning", provider: str = DEFAULT_PROVIDER,
                   tools: str | None = None,   # None = ALL tools (subagent ext needs this)
                   max_iterations: int = 16, timeout: int = 3600,
                   context_mode: str = "fresh") -> ChainResult:
    """Run a sequential subagent chain via pi's native `subagent` tool.

    Each step's output flows to the next via `{previous}` (injected by pi-subagents).
    Real child sessions, forked context, intercom — all native. Skills are inlined
    into each step's task for reliable loading (avoids discovery dependencies).

    The parent model (set by `complexity`, default reasoning) orchestrates: it calls
    `subagent({chain: [...], context: context_mode})` and synthesizes the result.
    """
    if not steps:
        return ChainResult(ok=False, mode="native", error="no steps")
    model = MODELS[complexity]

    # Build the chain argument object for the subagent tool
    chain_steps = []
    for i, st in enumerate(steps):
        step_model = MODELS[st.complexity] if st.complexity in MODELS else None
        task_body = _inline_skill(st.skill) + st.task
        sd: dict = {"agent": st.agent, "task": task_body,
                    "label": f"step-{i+1}-{st.agent}"}
        if step_model:
            sd["model"] = f"{provider}/{step_model}"
        if st.skill:
            sd["skill"] = st.skill  # also pass as discoverable name (best-effort)
        chain_steps.append(sd)

    subagent_args = {"chain": chain_steps, "context": context_mode}
    if task_context:
        subagent_args["chain"] = chain_steps  # context goes in the parent task

    # Parent task: instruct the model to call subagent with EXACT args
    args_json = json.dumps(subagent_args, ensure_ascii=False, indent=2)
    parent_task = (
        "You are a DV121 workflow orchestrator. Execute the subagent workflow below "
        "by calling the `subagent` tool with EXACTLY this JSON argument object. "
        "Do NOT modify, rename, or omit any field. Do NOT add commentary before the call.\n\n"
        f"```json\n{args_json}\n```\n\n"
    )
    if task_context:
        parent_task += f"Workflow context:\n{task_context}\n\n"
    parent_task += (
        "After the `subagent` tool returns, reply with EXACTLY one line "
        "`CHAIN-COMPLETE` followed by a concise summary of the final step's result."
    )

    res = dispatch(parent_task, complexity=complexity, provider=provider, tools=tools,
                   max_iterations=max_iterations, timeout=timeout,
                   skill_file=None)  # parent needs no skill; children have inlined skills

    cres = ChainResult(ok=res.ok, mode="native", final_text=res.text,
                       total_elapsed_s=res.elapsed_s, steps=[res],
                       error=res.error)
    # total tokens from the parent call (children's tokens are inside the subagent result)
    cres.total_tokens = res.usage.get("totalTokens", 0)
    return cres


# --------------------------------------------------------------------------- #
# Sequence mode: deterministic wrapper-orchestrated fallback
# --------------------------------------------------------------------------- #
def dispatch_sequence(steps: list[ChainStep], *, task_context: str = "",
                      provider: str = DEFAULT_PROVIDER, tools: str = DEFAULT_TOOLS,
                      max_iterations: int = DEFAULT_MAX_ITERATIONS,
                      timeout: int = 3600) -> ChainResult:
    """Run steps sequentially as separate dispatch() calls, threading {previous}.

    Deterministic: each step is a standalone `pi --print` with `--skill <path>`.
    {previous} in a step's task is replaced with the prior step's text output.
    Use this when you want reliable skill loading via --skill and don't need
    forked-context/intercom (the native chain benefits).
    """
    if not steps:
        return ChainResult(ok=False, mode="sequence", error="no steps")
    t0 = time.monotonic()
    results: list[DispatchResult] = []
    prev_text = task_context

    for i, st in enumerate(steps):
        task = st.task
        if "{previous}" in task:
            task = task.replace("{previous}", prev_text or "(no prior output)")
        skill_path = st.skill
        if skill_path and not Path(skill_path).is_absolute():
            cand = SKILLS_DIR / skill_path
            if cand.exists():
                skill_path = str(cand)
        complexity = st.complexity or "fast"
        res = dispatch(task, skill_file=skill_path, complexity=complexity,
                       provider=provider, tools=tools,
                       max_iterations=max_iterations, timeout=timeout)
        results.append(res)
        if not res.ok:
            return ChainResult(ok=False, mode="sequence", steps=results,
                               final_text=prev_text, error=f"step {i+1} failed: {res.error}",
                               total_elapsed_s=time.monotonic() - t0)
        prev_text = res.text

    return ChainResult(ok=True, mode="sequence", steps=results, final_text=prev_text,
                       total_elapsed_s=time.monotonic() - t0,
                       total_tokens=sum(r.usage.get("totalTokens", 0) for r in results))


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _load_steps(path: str) -> list[ChainStep]:
    """Load chain steps from a JSON file (array of step dicts, or {steps:[...]})."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    step_list = d["steps"] if isinstance(d, dict) and "steps" in d else d
    return [ChainStep.from_dict(s) for s in step_list]


def _print_result(res, as_json: bool):
    if as_json:
        print(json.dumps(res.to_dict(), indent=2, default=str))
    else:
        if isinstance(res, DispatchResult):
            if res.text:
                print(res.text)
            if res.session_id:
                print(f"[session] {res.session_id}", file=sys.stderr)
            if res.usage:
                print(f"[usage] input={res.usage.get('input')} output={res.usage.get('output')} "
                      f"total={res.usage.get('totalTokens')}", file=sys.stderr)
            if res.error:
                print(f"[error] {res.error}", file=sys.stderr)
            print(f"[meta] model={res.model} elapsed={res.elapsed_s:.2f}s "
                  f"tools={len(res.tool_calls)} ok={res.ok}", file=sys.stderr)
        elif isinstance(res, ChainResult):
            print(res.final_text)
            print(f"[chain] mode={res.mode} steps={len(res.steps)} "
                  f"elapsed={res.total_elapsed_s:.2f}s tokens={res.total_tokens} "
                  f"ok={res.ok}", file=sys.stderr)
            if res.error:
                print(f"[error] {res.error}", file=sys.stderr)


def _cli() -> int:
    ap = argparse.ArgumentParser(description="DV121 pi --print dispatch wrapper")
    ap.add_argument("--task", help="task prompt (single mode)")
    ap.add_argument("--skill", help="skill file to load via pi --skill (single mode)")
    ap.add_argument("--complexity", default="fast", choices=list(MODELS),
                    help="model tier (default: fast)")
    ap.add_argument("--provider", default=DEFAULT_PROVIDER)
    ap.add_argument("--tools", default=DEFAULT_TOOLS)
    ap.add_argument("--max-iterations", type=int, default=DEFAULT_MAX_ITERATIONS)
    ap.add_argument("--deadloop-threshold", type=int, default=DEFAULT_DEADLOOP_THRESHOLD)
    ap.add_argument("--timeout", type=int, default=3600)
    # session flags
    ap.add_argument("--save-session", action="store_true",
                    help="save this session (returns session_id for later --continue)")
    ap.add_argument("--session-id", help="resume a prior session")
    ap.add_argument("--continue", dest="continue_session", action="store_true",
                    help="continue the session given by --session-id")
    # chain/sequence flags
    ap.add_argument("--chain-file", help="run a native subagent chain from a JSON file")
    ap.add_argument("--sequence-file", help="run a deterministic sequence from a JSON file")
    ap.add_argument("--context", default="", help="workflow context (chain/sequence)")
    ap.add_argument("--json", action="store_true", help="emit result as JSON")
    args = ap.parse_args()

    if args.chain_file:
        steps = _load_steps(args.chain_file)
        res = dispatch_chain(steps, task_context=args.context, complexity=args.complexity,
                             provider=args.provider,
                             # tools=None (default): subagent extension needs ALL tools;
                             # an explicit allowlist breaks subagent execution.
                             max_iterations=args.max_iterations, timeout=args.timeout)
    elif args.sequence_file:
        steps = _load_steps(args.sequence_file)
        res = dispatch_sequence(steps, task_context=args.context, provider=args.provider,
                                tools=args.tools, max_iterations=args.max_iterations,
                                timeout=args.timeout)
    else:
        if not args.task:
            ap.error("--task is required in single mode (or use --chain-file/--sequence-file)")
        res = dispatch(args.task, skill_file=args.skill, complexity=args.complexity,
                       provider=args.provider, tools=args.tools,
                       max_iterations=args.max_iterations,
                       deadloop_threshold=args.deadloop_threshold, timeout=args.timeout,
                       session_id=args.session_id, continue_session=args.continue_session,
                       save_session=args.save_session)

    _print_result(res, args.json)
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(_cli())
