"""Pair issue → completion on veccore0 and assign a warp id.

No machine path is built in. The CANN decoder (``cannsim``) is found from:

1. ``CANN_PYTHON`` — the site-packages directory that contains ``cannsim/``
2. ``ASCEND_TOOLKIT_HOME`` or ``ASCEND_HOME`` + ``python/site-packages``
3. an import that already succeeds (``PYTHONPATH``)
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path


def _cann_site_packages() -> Path:
    explicit = os.environ.get("CANN_PYTHON")
    if explicit:
        path = Path(explicit).expanduser()
        if (path / "cannsim").is_dir():
            return path
        raise SystemExit(f"CANN_PYTHON={explicit} does not contain cannsim/")

    for key in ("ASCEND_TOOLKIT_HOME", "ASCEND_HOME"):
        root = os.environ.get(key)
        if not root:
            continue
        path = Path(root).expanduser() / "python" / "site-packages"
        if (path / "cannsim").is_dir():
            return path

    try:
        import cannsim  # noqa: F401
        return Path(cannsim.__file__).resolve().parents[1]
    except ImportError:
        pass

    raise SystemExit(
        "Cannot find the CANN instr decoder (cannsim).\n"
        "Set CANN_PYTHON to the python/site-packages directory that contains cannsim/,\n"
        "or set ASCEND_TOOLKIT_HOME / ASCEND_HOME to the toolkit root."
    )


_site = _cann_site_packages()
if str(_site) not in sys.path:
    sys.path.insert(0, str(_site))
from cannsim.core.public.instr_decoder import decode_instr_logs_from_file  # noqa: E402

MN = re.compile(r"\(ID:\s*(\d+)\)\s+([A-Z0-9_]+)")
PIPE = re.compile(r"\)\s+([A-Z0-9]+)\s+:")


def _fields(dec):
    m = MN.search(dec or "")
    p = PIPE.search(dec or "")
    ident = int(m.group(1)) if m else None
    op = m.group(2) if m else None
    pipe = p.group(1) if p else None
    return ident, op, pipe


def _pipe_kept(pipe: str | None, pipes: list[str] | None) -> bool:
    """Empty ``pipes`` keeps every module. A prefix matches ``RVEC`` → ``RVECEX``."""
    if not pipes:
        return True
    if not pipe:
        return False
    for want in pipes:
        stem = want[:-1] if want.endswith("*") else want
        if pipe == stem or pipe.startswith(stem):
            return True
    return False


def vf_spans(rows, vf_op: str):
    """Paired spans first. A completion-only marker is the fallback."""
    issues, dones = {}, {}
    for r in rows:
        _, op, _ = _fields(r.dec)
        if op != vf_op:
            continue
        key = r.pc
        if r.is_popped == 1 and key not in issues:
            issues[key] = r.time
        elif r.is_popped == 0 and key in issues and key not in dones:
            dones[key] = r.time
    paired = sorted((issues[k], dones[k]) for k in issues if k in dones)
    if paired:
        return paired
    # Fallback: a completion-only VF marker (a PUSHQ-pipe instruction named
    # VF that never appears in the popped log). The trace ends its RVEC body
    # before the marker's completion, and the popped log starts at the first
    # body issue. The window is that body: first pop to last RVEC completion,
    # bounded above by the marker tick. One marker = one window.
    if vf_op == "VF":
        done = None
        for r in rows:
            _, op, _ = _fields(r.dec)
            if op == "VF" and r.is_popped == 0 and done is None:
                done = r.time
        pops = [r.time for r in rows if r.is_popped == 1]
        rvec_done = []
        for r in rows:
            if r.is_popped != 0:
                continue
            p = PIPE.search(r.dec or "")
            if p and p.group(1).startswith("RVEC"):
                rvec_done.append(r.time)
        if done is not None and pops:
            end = max([t for t in rvec_done if t <= done] + [pops[0]])
            return [(pops[0], end)]
    return []


def veccore_rows(bin_path: Path):
    return [r for r in decode_instr_logs_from_file(bin_path) if r.core == 0 and r.sub == 1]


def _short_op(op: str) -> str:
    return op.removeprefix("SIMT_").removeprefix("RV_")


def guess_n_warps(lengths: list[int], override: int | None) -> tuple[int, list[str]]:
    """Warp count is what most instructions fire, not the gcd with a short one.

    A counter that fires fewer times than that count ran on the first warps
    only. ``override`` is ``--warps`` and skips the guess.
    """
    notes: list[str] = []
    if override is not None:
        if override < 1:
            raise SystemExit("--warps must be >= 1")
        return override, notes
    if not lengths:
        return 1, notes
    freq = Counter(lengths)
    top = max(freq.values())
    tied = sorted(c for c, n in freq.items() if n == top)
    n_warps = tied[-1]
    if len(tied) > 1:
        notes.append(
            f"issue counts {tied} are equally common; assuming {n_warps} warps. "
            "Pass --warps N if the launch is a different warp count."
        )
    return n_warps, notes


def pipe_ivals(bin_path: Path, vf: int, vf_op: str, prefixes: list[str]):
    """Intervals of every issue whose module matches ``prefixes``, inside one VF.

    Unlike ``load_ivals``, this does not drop other modules. A panel for
    ``MTE*`` can sit on a chart whose opcode rows were kept with ``--pipes RVEC``.
    Prefix rules are ``_pipe_kept`` (``RVECEX``, ``RVEC*``, ``MTE2``, ``MTE*``).
    """
    rows = veccore_rows(bin_path)
    spans = vf_spans(rows, vf_op)
    if not spans or vf < 0 or vf >= len(spans):
        return []
    iss0, done0 = spans[vf]
    issues, dones, pipes_of = {}, {}, {}
    for r in rows:
        ident, op, pipe = _fields(r.dec)
        if op is None or op == vf_op:
            continue
        key = (r.pc, ident, op)
        if r.is_popped == 1 and key not in issues:
            issues[key] = r.time
            pipes_of[key] = pipe
        elif r.is_popped == 0:
            dones[key] = r.time
    out = []
    for key, start in issues.items():
        if key not in dones or not _pipe_kept(pipes_of.get(key), prefixes):
            continue
        end = dones[key]
        if end < iss0 or start > done0:
            continue
        lo = max(start, iss0) - iss0
        hi = min(end, done0) - iss0
        if hi >= lo:
            out.append((lo, hi))
    return out


def load_ivals(
    bin_path: Path,
    vf: int = 0,
    vf_op: str = "VF_SIMT",
    pipes: list[str] | None = None,
    n_warps: int | None = None,
):
    """Return ``(span, events, once, n_warps, notes)``.

    ``events`` is ``[(lo, hi, op, warp)]`` relative to the VF start.
    ``once`` is PCs that fire a single time in the window (no warp id; still
    drawn on the warp-0 Instr IPC line). ``span`` ends at the last included
    completion (``max(hi) + 1``).

    ``pipes`` is None or empty to keep every module. Pass prefixes (``RVEC``,
    ``SCALAR``) only when the job named those modules.

    SIMT (``VF_SIMT``): for each program counter, sort issues by time. The
    warp of issue k is ``k % n_warps``. ``n_warps`` is ``--warps`` when set,
    otherwise the most common issue count. A shorter count leaves the later
    warps empty. A counter that fires once stays in ``once``.

    SIMD (``VF``): every kept issue is warp 0. Warp IPC is not defined.
    """
    rows = veccore_rows(bin_path)
    spans = vf_spans(rows, vf_op)
    if not spans:
        raise SystemExit(f"no {vf_op} windows found")
    if vf < 0 or vf >= len(spans):
        raise SystemExit(f"--vf {vf} out of range: trace has {len(spans)} {vf_op} launch(es)")
    iss0, done0 = spans[vf]
    issues, dones, kept = {}, {}, set()
    for r in rows:
        ident, op, pipe = _fields(r.dec)
        if op is None or op == vf_op:
            continue
        key = (r.pc, ident, op)
        if r.is_popped == 1 and key not in issues:
            issues[key] = r.time
            if _pipe_kept(pipe, pipes):
                kept.add(key)
        elif r.is_popped == 0:
            dones[key] = r.time

    per_pc = defaultdict(list)
    for key, start in issues.items():
        if key not in dones or key not in kept:
            continue
        end = dones[key]
        if end < iss0 or start > done0:
            continue
        lo = max(start, iss0) - iss0
        hi = min(end, done0) - iss0
        if hi < lo:
            continue
        per_pc[key[0]].append((lo, hi, key[2], start))

    if vf_op != "VF_SIMT":
        events = []
        for seq in per_pc.values():
            for lo, hi, op, _ in seq:
                events.append((lo, hi, op, 0))
        events.sort(key=lambda e: e[0])
        span = max([hi for _, hi, _, _ in events] + [0]) + 1
        return span, events, [], 1, []

    multi = []
    once = []
    for seq in per_pc.values():
        seq.sort(key=lambda x: (x[0], x[3]))
        if len(seq) == 1:
            once.append(seq[0])
        else:
            multi.append(seq)
    if not multi:
        span = max([hi for _, hi, _, _ in once] + [0]) + 1
        return span, [], once, 1, []

    n_set, notes = guess_n_warps([len(seq) for seq in multi], n_warps)
    short: dict[tuple[str, int], int] = {}
    for seq in multi:
        if len(seq) % n_set == 0:
            continue
        op = _short_op(seq[0][2])
        short[(op, len(seq))] = short.get((op, len(seq)), 0) + 1
    for (op, fired), n_pc in sorted(short.items()):
        missing = n_set - (fired % n_set)
        many = f" ({n_pc} program counters)" if n_pc > 1 else ""
        if n_warps is not None:
            notes.append(
                f"{op} fired {fired} times{many}. Using {n_set} warps, "
                f"so the last {missing} warps did not run it."
            )
        else:
            notes.append(
                f"{op} fired {fired} times{many}; the rest fired {n_set}. "
                f"Assuming {n_set} warps, so the last {missing} warps did not run it. "
                "Pass --warps N to set the warp count."
            )

    events = []
    for seq in multi:
        for k, (lo, hi, op, _) in enumerate(seq):
            events.append((lo, hi, op, k % n_set))
    events.sort(key=lambda e: e[0])
    span = max(
        [hi for _, hi, _, _ in events] + [hi for lo, hi, _, _ in once] + [0]
    ) + 1
    return span, events, once, n_set, notes


def active_overlap(start, end, bin_lo, bin_hi):
    """Ticks of inclusive ``[start, end]`` that lie in half-open ``[bin_lo, bin_hi)``."""
    left = max(start, bin_lo)
    right = min(end + 1, bin_hi)
    return max(0, right - left)


def active_bin_ipc(ivals, span, bin_width=20):
    """Issues per cycle in each bin. Only the start tick counts.

    ``ivals`` are inclusive ``(start, end)`` pairs. The end tick is ignored:
    an instruction that stays busy for many cycles still counts as one issue,
    in the bin that contains its start. Two issues in the same bin both count.
    The value is ``issues in the bin / ticks in the bin``.
    """
    n = max((span + bin_width - 1) // bin_width, 1)
    xs, ys = [], []
    for i in range(n):
        lo = i * bin_width
        hi = min(span, (i + 1) * bin_width)
        width = hi - lo
        if width <= 0:
            continue
        issued = sum(1 for a, _b in ivals if lo <= a < hi)
        xs.append(lo + width / 2)
        ys.append(issued / width)
    return xs, ys


def overall_running_ipc(events, once, span, bin_width=20):
    ivals = [(e[0], e[1]) for e in list(events) + list(once)]
    return active_bin_ipc(ivals, span, bin_width)


def union_segments(ivals, gap=1):
    if not ivals:
        return []
    segs = []
    a, b = sorted(ivals)[0]
    for lo, hi in sorted(ivals)[1:]:
        if lo <= b + gap:
            b = max(b, hi)
        else:
            segs.append((a, b))
            a, b = lo, hi
    segs.append((a, b))
    return segs
