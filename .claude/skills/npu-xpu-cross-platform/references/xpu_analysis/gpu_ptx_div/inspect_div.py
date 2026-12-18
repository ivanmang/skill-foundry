#!/usr/bin/env python3
import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "div_modes.cu"
RESULTS = ROOT / "results"


def run(cmd, *, cwd=ROOT, capture=False):
    print("+", " ".join(str(part) for part in cmd))
    if capture:
        return subprocess.check_output(cmd, cwd=cwd, text=True, stderr=subprocess.STDOUT)
    subprocess.check_call(cmd, cwd=cwd)
    return ""


def require_tool(name):
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"required tool not found: {name}")
    return path


def disassemble(cubin, sass):
    nvdisasm = shutil.which("nvdisasm")
    cuobjdump = shutil.which("cuobjdump")
    if nvdisasm:
        text = run([nvdisasm, "--print-line-info", str(cubin)], capture=True)
    elif cuobjdump:
        text = run([cuobjdump, "--dump-sass", str(cubin)], capture=True)
    else:
        raise SystemExit("required tool not found: nvdisasm or cuobjdump")
    sass.write_text(text)


def compile_mode(arch, mode):
    require_tool("nvcc")
    RESULTS.mkdir(parents=True, exist_ok=True)

    ptx = RESULTS / f"div_{mode}_{arch}.ptx"
    cubin = RESULTS / f"div_{mode}_{arch}.cubin"
    sass = RESULTS / f"div_{mode}_{arch}.sass"

    common = ["nvcc", "-std=c++17", "-O3", f"-arch={arch}", "-lineinfo", str(SRC)]
    if mode == "fast":
        flags = ["--use_fast_math"]
    elif mode == "ieee":
        flags = ["-prec-div=true", "-prec-sqrt=true", "-ftz=false", "-fmad=true"]
    else:
        raise ValueError(mode)

    run(common + flags + ["-ptx", "-o", str(ptx)])
    run(common + flags + ["-cubin", "-o", str(cubin)])
    disassemble(cubin, sass)
    return ptx, sass


def extract_kernel_blocks(text):
    blocks = {}
    current = None
    for line in text.splitlines():
        match = re.search(r"Function\s*:\s*([A-Za-z0-9_.$]+)", line)
        if not match:
            match = re.search(r"\.text\.([A-Za-z0-9_.$]+)", line)
        if match:
            current = match.group(1)
            blocks.setdefault(current, []).append(line)
            continue
        if current:
            blocks[current].append(line)
    return blocks


def interesting_lines(lines):
    pattern = re.compile(r"\b(MUFU|RCP|DIV|FMUL|FFMA|FADD|RRO|FSETP)\b", re.IGNORECASE)
    return [line.strip() for line in lines if pattern.search(line)]


def summarize(arch, artifacts):
    summary = RESULTS / f"summary_{arch}.txt"
    with summary.open("w") as out:
        for mode, (ptx, sass) in artifacts.items():
            out.write(f"# {mode} mode\n\n")
            ptx_text = ptx.read_text(errors="replace")
            sass_text = sass.read_text(errors="replace")

            out.write("## PTX division/reciprocal lines\n")
            for line in ptx_text.splitlines():
                if re.search(r"\b(div|rcp|mul\.rn|fma)\b", line, re.IGNORECASE):
                    out.write(line.strip() + "\n")
            out.write("\n## SASS interesting lines by kernel\n")

            blocks = extract_kernel_blocks(sass_text)
            for name in sorted(blocks):
                hits = interesting_lines(blocks[name])
                if not hits:
                    continue
                out.write(f"\n### {name}\n")
                for line in hits:
                    out.write(line + "\n")
            out.write("\n")
    print(f"wrote {summary}")


def run_ulp(arch):
    exe_fast = RESULTS / f"div_fast_{arch}"
    exe_ieee = RESULTS / f"div_ieee_{arch}"
    ulp = RESULTS / f"ulp_{arch}.txt"
    common = ["nvcc", "-std=c++17", "-O3", f"-arch={arch}", "-DBUILD_HOST_MAIN", str(SRC)]

    run(common + ["--use_fast_math", "-o", str(exe_fast)])
    run(common + ["-prec-div=true", "-prec-sqrt=true", "-ftz=false", "-fmad=true", "-o", str(exe_ieee)])

    with ulp.open("w") as out:
        out.write("# fast executable\n")
        out.write(run([str(exe_fast)], capture=True))
        out.write("\n# ieee executable\n")
        out.write(run([str(exe_ieee)], capture=True))
    print(f"wrote {ulp}")


def main():
    parser = argparse.ArgumentParser(description="Compile and inspect CUDA FP32 division PTX/SASS.")
    parser.add_argument("--arch", default="sm_90", help="CUDA SASS target, e.g. sm_80, sm_89, sm_90, sm_121")
    parser.add_argument("--run-ulp", action="store_true", help="also build and run host ULP checks")
    args = parser.parse_args()

    artifacts = {
        "fast": compile_mode(args.arch, "fast"),
        "ieee": compile_mode(args.arch, "ieee"),
    }
    summarize(args.arch, artifacts)
    if args.run_ulp:
        run_ulp(args.arch)


if __name__ == "__main__":
    main()