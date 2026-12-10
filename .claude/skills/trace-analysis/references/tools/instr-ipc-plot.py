#!/usr/bin/env python3
# Draw Instr IPC, Instr IPC with focus panels, or Warp IPC.
#
# Implements visualization/instr-ipc.md. Numbers come from tools/instr-ipc/;
# the PNG is drawn by tools/instr-ipc/render.js (needs `npm install` once
# in that directory, for the `sharp` rasterizer, and `node` on PATH).
#
#   python3 instr-ipc-plot.py instr.bin out.png --mode instr [--pipes RVEC] [--omit IADD_I,LEA] [--focus LDS,FFMA] [--line] [--vf N] [--kind simt|simd] [--bin 20] [--title TEXT]
#
# --pipes is empty by default (every module). A SIMT/SIMD VF body passes
# --pipes RVEC and leaves every other module out of the rows and the IPC line.
# --omit hides named opcodes from the rows and the bars. Those issues stay
# in the dark IPC line.
#   python3 instr-ipc-plot.py instr.bin out.png --mode warp  [--warps N] [--line] [--vf N] [--bin 20] [--title TEXT]
#
# --focus is Instr only. Repeat it, or pass a comma/space list. One panel per
# name, in the order given.
#
# Warp IPC is SIMT + --pipes RVEC only. SIMD, and any other module, use
# Instr IPC over every issue in the window (no warp split). --mode warp
# refuses those cases.
# SIMT RVEC Instr IPC counts warp 0 only.
# The warp count is --warps when set, otherwise the most common issue count.
# A shorter opcode leaves the later warps empty and prints that assumption.
# One VF in the trace: --vf may be omitted (uses that VF). Several equal
# I-cache pieces: pass --vf N for any one piece.
# See tilelang/techniques/i-cache-stall.md.
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE / "instr-ipc"
sys.path.insert(0, str(PKG))

from export_data import build_payload  # noqa: E402
from trace import veccore_rows, vf_spans  # noqa: E402


def rvec_only(pipes: list[str]) -> bool:
    """True when every prefix is RVEC* — the only pipes Warp IPC can assign."""
    if not pipes:
        return False
    for name in pipes:
        stem = name[:-1] if name.endswith("*") else name
        if not stem.upper().startswith("RVEC"):
            return False
    return True


def main() -> int:
    p = argparse.ArgumentParser(description="Instr IPC / Warp IPC figures from one instr.bin.")
    p.add_argument("instr", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--mode", choices=("instr", "warp"), required=True)
    p.add_argument("--pipes", default="", help="module prefixes to keep, comma-separated (RVEC, SCALAR). Empty keeps every module")
    p.add_argument("--omit", default="", help="opcodes to hide from rows and bars; still counted in the IPC line")
    p.add_argument("--focus", action="append", default=[], help="Instr only: one panel per opcode. Repeat, or use commas: --focus LDS,FFMA")
    p.add_argument("--pipe-panel", action="append", default=[], help="Instr only: one panel aggregating a pipe prefix (RVECEX, RVEC*, MTE2, MTE*). Opcode rows stay.")
    p.add_argument("--line", action="store_true", help="draw the in-row IPC line (off by default)")
    p.add_argument("--vf", type=int, default=None, metavar="N", help="0-based VF index; required when the trace has several")
    p.add_argument("--kind", choices=("simt", "simd"), default="simt")
    p.add_argument("--bin", type=int, default=20, help="IPC bin width in ticks (default 20)")
    p.add_argument(
        "--origin",
        choices=("vf", "first"),
        default="vf",
        help="x-axis zero: VF marker (default) or first kept issue (use with --pipes RVEC to drop a front stall)",
    )
    p.add_argument("--title", default="", help="PNG title. Figure numbers stay in the markdown caption.")
    p.add_argument("--warps", type=int, default=None, metavar="N",
                   help="SIMT warp count. Default: the most common issue count")
    args = p.parse_args()
    if args.bin < 1:
        p.error("--bin must be a positive number of ticks")
    if args.vf is not None and args.vf < 0:
        p.error("--vf must be >= 0")
    if args.warps is not None and args.warps < 1:
        p.error("--warps must be >= 1")
    pipes = [part.strip() for part in args.pipes.split(",") if part.strip()]
    if args.mode == "warp" and (args.kind != "simt" or not rvec_only(pipes)):
        p.error(
            "--mode warp is SIMT RVEC only (--pipes RVEC). "
            "SIMD and other modules use --mode instr."
        )
    if (args.focus or args.pipe_panel) and args.mode != "instr":
        p.error("--focus and --pipe-panel are Instr IPC only")
    if not args.instr.is_file():
        p.error(f"not a file: {args.instr}")

    vf_op = "VF_SIMT" if args.kind == "simt" else "VF"
    spans = vf_spans(veccore_rows(args.instr), vf_op)
    if not spans:
        print(f"no {vf_op} windows in {args.instr}", file=sys.stderr)
        return 1
    if args.vf is None:
        if len(spans) != 1:
            print(
                f"{len(spans)} {vf_op} launches in {args.instr}; pass --vf N "
                f"(any one equal I-cache piece). See tilelang/techniques/i-cache-stall.md.",
                file=sys.stderr,
            )
            return 1
        vf = 0
    else:
        vf = args.vf

    rvec = rvec_only(pipes)
    if args.kind == "simd":
        subtitle = "SIMD"
    elif args.mode == "warp":
        subtitle = "all warps"
    elif rvec:
        subtitle = "Warp 0"
    else:
        subtitle = "all issues"
    title = args.title.strip() or ("Warp IPC" if args.mode == "warp" else "Instr IPC")
    scope = "warp" if args.mode == "warp" else "instr"
    min_issues = 32 if scope == "warp" else 4

    omit = {part.strip().upper() for part in args.omit.replace(",", " ").split() if part.strip()}
    data = build_payload(
        args.instr,
        vf=vf,
        bin_width=args.bin,
        scope=scope,
        vf_op=vf_op,
        title=title,
        subtitle=subtitle,
        min_issues=min_issues,
        pipes=pipes or None,
        omit=omit,
        rvec_warps=rvec and args.kind == "simt",
        n_warps=args.warps if args.kind == "simt" else None,
        pipe_panels=[part.strip() for part in args.pipe_panel if part.strip()],
        origin_first=args.origin == "first",
    )
    if args.mode == "warp":
        data["subtitle"] = f"All {data['nWarps']} warps"
    if not data["ops"]:
        print("no opcodes to draw for this pipe set and omit list", file=sys.stderr)
        return 1

    node = shutil.which("node")
    if not node:
        print("node is not on PATH; Instr IPC figures need node. See visualization/instr-ipc.md.", file=sys.stderr)
        return 1
    if not (PKG / "node_modules" / "sharp").exists():
        print(
            f"sharp is not installed. From {PKG} run: npm install",
            file=sys.stderr,
        )
        return 1

    with tempfile.TemporaryDirectory(prefix="instr-ipc-") as tmp:
        blob = Path(tmp) / "trace.json"
        blob.write_text(json.dumps(data))
        cmd = [
            node, str(PKG / "render.js"),
            "--json", str(blob),
            "--out", str(args.out),
            "--mode", args.mode,
        ]
        foci = []
        for chunk in args.focus:
            foci.extend(part.strip() for part in chunk.replace(",", " ").split() if part.strip())
        panels = [part.strip() for part in args.pipe_panel if part.strip() and part.strip() in data["ops"]]
        foci.extend(panels)
        if foci:
            cmd.extend(["--focus", ",".join(foci)])
        if args.line:
            cmd.append("--line")
        subprocess.run(cmd, check=True)

    for note in data.get("notes") or []:
        print(f"note: {note}")
    n_issues = sum(op["count"] for op in data["ops"].values())
    print(
        f"mode {args.mode}  VF[{vf}]  span {data['span']}  "
        f"rows {len(data['ops'])}  issues {n_issues}  "
        f"pipes {','.join(pipes) or 'all'}  omit {','.join(sorted(omit)) or '-'}  "
        f"focus {','.join(foci) or '-'}  "
        f"pk {data['overallPeak']:.2f}  -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode)
