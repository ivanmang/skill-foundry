#!/usr/bin/env python3
"""Paired-eval arm executor — one opencode agent run, isolated from the repo.

Reads a JSON payload on stdin:
  {"prompt": "<full task message (skill block already embedded for 'with')>"}

Prints one JSON result on stdout:
  {"ok": bool, "output": "<assistant final text>", "wall_s": float,
   "tool_calls": int, "tokens": int|null, "model": "..."}

The opencode subprocess runs in a fresh EMPTY temp dir, so neither arm can
read the skill-foundry repo (the 'without' deny-list is real, not advisory).
Model is fixed per run via EVAL_AGENT_MODEL (default cannbot/DeepSeek-V4-Pro,
the same judge the harness already uses) so both arms share it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time

MODEL = os.environ.get("EVAL_AGENT_MODEL", "cannbot/DeepSeek-V4-Pro")
TIMEOUT = int(os.environ.get("EVAL_AGENT_TIMEOUT", "240"))
MAX_ATTEMPTS = int(os.environ.get("EVAL_AGENT_ATTEMPTS", "2"))


def _run_agent(message: str) -> dict:
    """One opencode run in an isolated cwd. Returns partial event stats."""
    started = time.time()
    tool_calls = 0
    tokens = None
    text_parts: list[str] = []
    with tempfile.TemporaryDirectory(prefix="eval-arm-") as td:
        r = subprocess.run(
            ["opencode", "run", "--format", "json", "--model", MODEL, message],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            cwd=td,
        )
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "").strip()[:300] or "opencode run failed")
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype = ev.get("type")
        if etype == "text":
            part = ev.get("part") or {}
            if part.get("type") == "text" and part.get("text"):
                text_parts.append(part["text"])
        elif etype in ("tool", "tool_call"):
            tool_calls += 1
        elif etype == "usage" or (etype == "step-start" and "usage" in str(ev)[:200]):
            # opencode usage events (shape varies by version) — keep the count
            part = ev.get("part") or {}
            if isinstance(part, dict):
                for key in ("input", "prompt", "total"):
                    if isinstance(part.get(key), int) and (tokens is None or part[key] > tokens):
                        tokens = part[key]
    return {
        "output": "\n".join(text_parts).strip(),
        "wall_s": round(time.time() - started, 1),
        "tool_calls": tool_calls,
        "tokens": tokens,
    }


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except json.JSONDecodeError:
        print(json.dumps({"ok": False, "error": "bad payload"}))
        return 2
    message = (payload.get("prompt") or "").strip()
    if not message:
        print(json.dumps({"ok": False, "error": "empty prompt"}))
        return 2

    last_error = ""
    for attempt in range(MAX_ATTEMPTS):
        if attempt:
            time.sleep(1)
        try:
            result = _run_agent(message)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            last_error = str(exc)
            continue
        if result["output"]:
            result["ok"] = True
            result["model"] = MODEL
            print(json.dumps(result, ensure_ascii=False))
            return 0
    print(
        json.dumps({"ok": False, "error": last_error or "no output", "model": MODEL})
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
