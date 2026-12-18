#!/usr/bin/env python3
"""DV121 GENERATE workflow driver — runs the full operator-generation pipeline.

Implements spec §5.4 (GENERATE Workflow) as a native pi-subagent chain:
  B1 golden → D1-D4 kernel → B3 CV-sync check → A6 perf → compare-vs-baseline

Each step's output flows to the next via {previous} (injected by pi-subagents),
with real child sessions and forked context. The parent model orchestrates.

Usage:
  python3 generate.py --operator SFA \\
      --context "shape [1,32,seq=2048], dtype fp16, SoC a5, tiling 128x128" \\
      --json

  # Or as a deterministic sequence (wrapper-orchestrated, reliable skill loading):
  python3 generate.py --operator SFA --context "..." --mode sequence --json

Reference: e1-standardized-workflow-pi-agent.md §5.4, §4.6.4.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

# dispatch.py lives in scripts/ alongside this driver
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dispatch import (dispatch_chain, dispatch_sequence, ChainStep, ChainResult,
                      SKILLS_DIR)

CHAIN_FILE = Path(__file__).resolve().parent.parent / "chains" / "generate-operator.json"

# Operator-specific context preamble (spec §5.4 Step 2: confirm operator type/shape/tiling)
OPERATOR_CONTEXT = {
    "SFA":       "Operator: SFA (Sage Flash Attention). Generate a runnable kernel and stage map. Performance gate: similar to or better than Ascend C ops.",
    "LowBitFA":  "Operator: Low-bit Flash Attention. Quantization/dequantization placement and precision check required. Performance gate: similar to or better than Ascend C ops (including quant overhead).",
    "InferenceFA":"Operator: Inference Flash Attention. Profiling and correctness evidence required. Performance gate: similar to or better than Ascend C ops.",
    "MLA":       "Operator: MLA (Multi-head Latent Attention). Correctness and performance evidence required. Performance gate: similar to or better than Ascend C ops.",
}


def run(operator: str, context: str, mode: str = "native",
        complexity: str = "reasoning", json_out: bool = False) -> ChainResult:
    """Run the GENERATE workflow for the given operator."""
    op_ctx = OPERATOR_CONTEXT.get(operator, f"Operator: {operator}.")
    full_context = f"{op_ctx}\nOperator spec / shape / tiling: {context}"

    steps = [ChainStep.from_dict(s) for s in json.loads(CHAIN_FILE.read_text())["steps"]]

    if mode == "native":
        return dispatch_chain(steps, task_context=full_context, complexity=complexity)
    elif mode == "sequence":
        # deterministic fallback: threads {previous} manually, loads skills via --skill
        # prepend context to step 1's task (sequence mode doesn't have a parent orchestrator)
        steps[0].task = full_context + "\n\n" + steps[0].task
        return dispatch_sequence(steps, task_context="")
    else:
        raise ValueError(f"unknown mode {mode!r}; use 'native' or 'sequence'")


def _cli() -> int:
    ap = argparse.ArgumentParser(description="DV121 GENERATE workflow driver (spec §5.4)")
    ap.add_argument("--operator", required=True, choices=list(OPERATOR_CONTEXT),
                    help="operator type")
    ap.add_argument("--context", required=True,
                    help="operator spec: shape, dtype, SoC, tiling")
    ap.add_argument("--mode", default="native", choices=["native", "sequence"],
                    help="native = pi-subagent chain (hand-offs); sequence = deterministic fallback")
    ap.add_argument("--complexity", default="reasoning", choices=["fast","balanced","reasoning","heavy"])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    res = run(args.operator, args.context, mode=args.mode,
              complexity=args.complexity, json_out=args.json)

    if args.json:
        print(json.dumps(res.to_dict(), indent=2, default=str))
    else:
        print(res.final_text)
        print(f"[generate] operator={args.operator} mode={res.mode} "
              f"steps={len(res.steps)} elapsed={res.total_elapsed_s:.1f}s "
              f"tokens={res.total_tokens} ok={res.ok}", file=sys.stderr)
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(_cli())
