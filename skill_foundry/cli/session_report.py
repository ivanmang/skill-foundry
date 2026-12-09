#!/usr/bin/env python3
"""Per-prompt human-readable report for a pi session.

Marries the two sources the observability layer already keeps:

  1. the pi session transcript  → prompts + the agent's `thinking` blocks, and
     bare skill touches (raw `read` of a SKILL.md / `skills load` shell calls);
  2. .cache/metrics.jsonl        → the instrumented `skill.load` / `skill.search`
     events (found/missed + 0-hit search gaps), now carrying `reason`.

Each user message starts a *prompt window*; every skill event whose timestamp
falls inside that window is attributed to that prompt. Produces one section per
prompt: thinking process, skills used, skills missed.

Usage:
  ./harness session-report                     # current session ($PI_SESSION_FILE)
  ./harness session-report --session X.jsonl
  ./harness session-report --prompt 2          # single prompt (1-indexed)
  ./harness session-report --json              # machine-readable
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path

from skill_foundry.lib import metrics  # noqa: E402

# a SKILL.md lives at .../skills/<name>/SKILL.md in every agent user dir
_SKILL_PATH_RE = re.compile(r"/skills/([^/\s]+)/SKILL\.md")
_SKILL_LOAD_RE = re.compile(r"skills\s+load\s+([\w-]+)")
_SKILL_SEARCH_RE = re.compile(r"skills\s+--search\s+[\"']([^\"']+)[\"']")

MAX_THINKING_CHARS = 1400


def _text(content) -> str:
    """Flatten a message `content` (str or block list) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                txt = block.get("text") or block.get("thinking") or ""
                if isinstance(txt, str):
                    parts.append(txt)
        return "\n".join(parts)
    return ""


def _epoch_s(ts) -> float | None:
    """Transcript timestamps are epoch ms; keep the float seconds."""
    if ts is None:
        return None
    try:
        return float(ts) / 1000.0
    except (TypeError, ValueError):
        return None


def _iso_epoch_s(ts: str) -> float | None:
    """metrics.jsonl `ts` is `%Y-%m-%dT%H:%M:%S%z` (e.g. 2026-11-26T16:41:36+0800)."""
    if not ts:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(ts, fmt).timestamp()
        except ValueError:
            continue
    return None


def _messages(session_path: Path) -> list[dict]:
    out: list[dict] = []
    with session_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("type") != "message":
                continue
            msg = rec.get("message") or {}
            if msg.get("role"):
                out.append(msg)
    return out


def _skill_kind_of_call(call: dict) -> dict | None:
    """Classify a tool call that references a skill → {skill|query, kind}."""
    name = call.get("name")
    args = call.get("args") or call.get("arguments") or {}
    if name == "read":
        m = _SKILL_PATH_RE.search(args.get("path") or "")
        if m:
            return {"skill": m.group(1), "kind": "read"}
    elif name == "bash":
        cmd = args.get("command") or ""
        m = _SKILL_LOAD_RE.search(cmd)
        if m:
            return {"skill": m.group(1), "kind": "load"}
        m = _SKILL_SEARCH_RE.search(cmd)
        if m:
            return {"query": m.group(1), "kind": "search"}
    return None


def _assign(items: list[dict], prompts: list[dict], key: str, ts_fn) -> None:
    """Bucket items into prompt windows by timestamp (each `prompts[i]["ts"]`)."""
    bounds = [p["ts"] for p in prompts]
    for item in items:
        ts = ts_fn(item)
        if ts is None:
            continue
        idx = len(bounds) - 1
        for i in range(len(bounds)):
            if ts < bounds[i]:
                idx = i - 1
                break
        if idx >= 0:
            prompts[idx][key].append(item)


def _uniq(xs: list) -> list:
    out: list = []
    for x in xs:
        if x and x not in out:
            out.append(x)
    return out


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "skill"


def _tokens(query: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", query.lower()) if w}


def _stem(word: str) -> str:
    return word[:5] if len(word) >= 5 else word


def _queries_same_family(a: str, b: str) -> bool:
    """Two gap queries are the same intent if they share a stemmed word token."""
    ta = {_stem(w) for w in _tokens(a)}
    tb = {_stem(w) for w in _tokens(b)}
    return bool(ta & tb)


def _conclude_misses(records: list[dict]) -> list[dict]:
    """Turn raw gap/load-miss records into one actionable 'skill to add' per row.

    Dedupes + groups related search queries (by shared stemmed token), keeps load
    misses as concrete names, and emits a `capture-skill` command + description
    template for each — so the user can see exactly what to add.
    """
    if not records:
        return []

    load_groups: dict[str, dict] = {}
    search_groups: list[dict] = []
    for r in records:
        if r["signal"] == "load":
            name = (r.get("name") or "").strip()
            g = load_groups.setdefault(
                name,
                {"signal": "load", "name": name, "prompts": [], "reasons": []},
            )
            g["prompts"].append(r["prompt"])
            if r.get("reason"):
                g["reasons"].append(r["reason"])
        else:
            q = (r.get("query") or "").strip()
            for g in search_groups:
                if _queries_same_family(q, g["queries"][0]):
                    g["queries"].append(q)
                    g["prompts"].append(r["prompt"])
                    if r.get("reason"):
                        g["reasons"].append(r["reason"])
                    break
            else:
                search_groups.append(
                    {
                        "signal": "search",
                        "queries": [q],
                        "prompts": [r["prompt"]],
                        "reasons": [r["reason"]] if r.get("reason") else [],
                    }
                )

    out: list[dict] = []
    for g in load_groups.values():
        name = g["name"]
        out.append(
            {
                "label": name,
                "suggested_name": name,
                "signal": "load",
                "detail": f"asked to load `{name}` but it does not exist",
                "prompts": sorted(set(g["prompts"])),
                "reasons": _uniq(g["reasons"]),
                "command": f'./harness capture-skill {name} --description "…"',
            }
        )
    for g in search_groups:
        queries = _uniq(g["queries"])
        label = sorted(queries, key=len, reverse=True)[0]  # most descriptive
        name = _slugify(label)
        safe = label.replace('"', "").replace("`", "").replace("$", "")
        out.append(
            {
                "label": label,
                "suggested_name": name,
                "signal": "search",
                "detail": "no skill's name / description / keywords matched",
                "queries": queries,
                "prompts": sorted(set(g["prompts"])),
                "reasons": _uniq(g["reasons"]),
                "command": (
                    f"./harness capture-skill {name} --description "
                    f'"How to {safe}: recipe, when to use it, write-vs-refuse spelling."'
                ),
            }
        )
    return out


def build(session_path: Path | None) -> dict:
    if session_path is None:
        return {"error": "no session file (--session / $PI_SESSION_FILE)"}
    if not session_path.exists():
        return {"error": f"session file not found: {session_path}"}

    msgs = _messages(session_path)

    prompts: list[dict] = []
    thinking: list[dict] = []
    calls: list[dict] = []
    for m in msgs:
        role = m.get("role")
        ts = _epoch_s(m.get("timestamp"))
        if role == "user":
            text = _text(m.get("content")).strip()
            if text:
                prompts.append(
                    {
                        "text": text,
                        "ts": ts,
                        "thinking": [],
                        "touches": [],
                        "events": [],
                    }
                )
        elif role == "assistant":
            content = m.get("content")
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "thinking":
                        thinking.append({"text": block.get("thinking") or "", "ts": ts})
                    elif block.get("type") == "toolCall":
                        calls.append(
                            {
                                "name": block.get("name"),
                                "args": block.get("arguments") or {},
                                "ts": ts,
                            }
                        )

    _assign(thinking, prompts, "thinking", lambda x: x.get("ts"))
    _assign(calls, prompts, "touches", lambda x: x.get("ts"))

    # Instrumented skill events (metrics.jsonl) — authoritative found/missed.
    ev_items: list[dict] = []
    for e in metrics.events():
        if e.get("event") not in ("skill.load", "skill.search"):
            continue
        ev_items.append(
            {
                "event": e.get("event"),
                "skill": e.get("skill"),
                "query": e.get("query"),
                "found": e.get("found"),
                "hits": e.get("hits"),
                "reason": e.get("reason"),
                "ts": _iso_epoch_s(str(e.get("ts") or "")),
            }
        )
    _assign(ev_items, prompts, "events", lambda x: x.get("ts"))

    # Resolve per-prompt rollups + session-level miss records.
    miss_records: list[dict] = []
    for idx, p in enumerate(prompts, 1):
        used: dict[str, str] = {}  # skill -> kind (first seen wins)
        for t in p["touches"]:
            k = _skill_kind_of_call(t)
            if k and k.get("skill") and k["skill"] not in used:
                used[k["skill"]] = k["kind"]
        missed: list[str] = []
        for e in p["events"]:
            if e["event"] == "skill.load":
                if e.get("skill"):
                    if e.get("found") is False:
                        missed.append(f"`{e['skill']}` — load miss (not found)")
                        miss_records.append(
                            {
                                "signal": "load",
                                "name": e["skill"],
                                "reason": e.get("reason"),
                                "prompt": idx,
                            }
                        )
                    else:
                        used.setdefault(e["skill"], "load")
            elif e["event"] == "skill.search":
                if e.get("hits") == 0 and e.get("query"):
                    reason = e.get("reason")
                    tail = f' — "{reason}"' if reason else ""
                    missed.append(f"`{e['query']}` — 0-hit search (gap){tail}")
                    miss_records.append(
                        {
                            "signal": "search",
                            "query": e["query"],
                            "reason": reason,
                            "prompt": idx,
                        }
                    )
        # drop the raw lists we no longer need on the wire
        for key in ("touches", "events"):
            p.pop(key, None)
        p["used"] = [{"skill": s, "kind": k} for s, k in used.items()]
        p["missed"] = missed

    return {
        "session": str(session_path),
        "prompts": prompts,
        "missed_total": len(miss_records),
        "missed_conclusion": _conclude_misses(miss_records),
    }


def _render_conclusion(data: dict) -> list[str]:
    """Render the session-wide 'what to add' conclusion from missed skills."""
    concl = data.get("missed_conclusion") or []
    lines = ["---", "", "## Skills missed — conclusion", ""]
    if concl:
        lines.append(
            f"_Actionable gaps: **{len(concl)}** distinct missing skill(s) to add. "
            "Run each `capture-skill`, edit the description, then re-search to confirm it resolves._"
        )
        lines.append("")
        for n, c in enumerate(concl, 1):
            lines.append(f"### {n}. `{c['suggested_name']}`")
            lines.append("")
            sig = "load miss" if c["signal"] == "load" else "0-hit search (gap)"
            lines.append(f"- **Signal:** {sig} — {c['detail']}")
            if c["signal"] == "search":
                others = [q for q in c.get("queries", []) if q != c["label"]]
                if others:
                    lines.append(
                        "- **Also searched:** " + ", ".join(f"`{q}`" for q in others)
                    )
            if c.get("reasons"):
                lines.append(
                    "- **Agent intent:** " + "; ".join(f'"{r}"' for r in c["reasons"])
                )
            lines.append(
                f"- **Appears in prompt(s):** {', '.join(str(p) for p in c['prompts'])}"
            )
            lines.append(f"- **Add it:** `{c['command']}`")
            lines.append("")
    else:
        lines.append("_(no missing skills this session — nothing to add)_")
        lines.append("")
    return lines


def render_markdown(data: dict, only_prompt: int | None = None) -> str:
    if "error" in data:
        return f"# Session report\n\n{data['error']}\n"

    prompts = data["prompts"]
    lines = [
        "# Session report",
        "",
        f"_`{data['session']}` — {len(prompts)} prompt(s), skill usage from "
        f"`.cache/metrics.jsonl` + transcript tool calls._",
        "",
    ]

    selected = (
        [prompts[only_prompt - 1]]
        if only_prompt and 0 < only_prompt <= len(prompts)
        else prompts
    )
    for i, p in enumerate(selected, start=(only_prompt or 1)):
        first = p["text"].strip().splitlines()[0]
        head = first if len(first) <= 72 else first[:72] + "…"
        lines += [f"## Prompt {i} — {head}", ""]

        quoted = "  \n".join("> " + ln for ln in p["text"].strip().splitlines())
        lines += ["**Prompt**", "", quoted, ""]

        blocks = p["thinking"]
        if blocks:
            total = sum(len(b["text"]) for b in blocks)
            lines.append(f"**Thinking** ({len(blocks)} block(s) · ~{total:,} chars)")
            lines.append("")
            for n, b in enumerate(blocks, 1):
                txt = b["text"].strip()
                if len(txt) > MAX_THINKING_CHARS:
                    txt = (
                        txt[:MAX_THINKING_CHARS]
                        + f" … (+{len(b['text']) - MAX_THINKING_CHARS:,} chars)"
                    )
                lines += [
                    f"<details><summary>block {n}</summary>",
                    "",
                    txt,
                    "",
                    "</details>",
                    "",
                ]
        else:
            lines += ["**Thinking** — _(none recorded)_", ""]

        used = p["used"]
        lines.append("**Skills used**")
        if used:
            for u in used:
                lines.append(f"- `{u['skill']}` _(via {u['kind']})_")
        else:
            lines.append("- _(none)_")
        lines.append("")

        missed = p["missed"]
        lines.append("**Skills missed**")
        if missed:
            for m in missed:
                lines.append(f"- {m}")
        else:
            lines.append("- _(none)_")
        lines.append("")

    # Session-wide conclusion (skipped when a single prompt is requested).
    if not only_prompt:
        lines += _render_conclusion(data)

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Per-prompt report: thinking process, skills used, skills missed."
    )
    ap.add_argument(
        "--session",
        default=os.environ.get("PI_SESSION_FILE"),
        help="pi session .jsonl (default $PI_SESSION_FILE).",
    )
    ap.add_argument(
        "--prompt", type=int, default=None, help="Show one prompt (1-indexed)."
    )
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    session = Path(args.session).expanduser() if args.session else None
    data = build(session)

    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    print(render_markdown(data, args.prompt))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
