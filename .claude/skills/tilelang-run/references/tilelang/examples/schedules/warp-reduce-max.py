"""Runnable body for techniques/schedules/warp-reduce-max.md.

One warp owns a whole group (group width <= 32, lane t on element t). The
group's scale is the warp's own reduction of the absolute values, kept in
registers -- no store of per-thread maxes to shared memory, no barrier, no
reload. Groups round-robin across warps: group = warp_id + k * n_warps.

Shape and launch are arguments (ADDING.md): any R, C, G (1..32) with
G dividing C, and any thread count that is a multiple of 32 with
(R * C / G) a multiple of threads / 32. Compile and launch with
tilelang/run/ascend.md.

The math here is group-scale normalization -- Out = X / max(absmax(group), eps)
-- only as the check case the schedule file's Background cites. The schedule
itself is the ownership + register-held reduction; feed it any math whose
scale is one warp's reduction of a lane-contiguous group.
"""

from __future__ import annotations

WARP = 32


def build_warp_reduce_max(R: int, C: int, G: int, threads: int, eps: float = 1e-6):
    """The warp-reduce-max schedule for one scale per G-wide group."""
    if not 1 <= G <= WARP:
        raise ValueError(f"group width must be 1..{WARP}, got {G}")
    if C % G != 0:
        raise ValueError(f"C={C} must be a multiple of the group width G={G}")
    if threads % WARP != 0:
        raise ValueError(f"threads must be a multiple of {WARP}, got {threads}")
    n_groups = (R * C) // G
    n_warps = threads // WARP
    if n_groups % n_warps != 0:
        raise ValueError(
            f"groups ({n_groups}) must be a multiple of warps ({n_warps}); "
            "adjust threads or pad the tile"
        )
    groups_per_warp = n_groups // n_warps

    import tilelang.ascend.language as T

    @T.prim_func
    def main(
        X: T.Tensor((R, C), "float16"),
        Out: T.Tensor((R, C), "float16"),
    ):
        with T.Kernel(1):
            x_ub = T.alloc_shared((R * C,), "float16")
            out_ub = T.alloc_shared((R * C,), "float16")
            T.copy(X, x_ub)
            with T.SimtVF(threads=threads):
                tid = T.get_thread_binding()
                warp_id = tid // WARP
                lane = tid % WARP
                v = T.alloc_var("float32", init=0.0)
                for k in list(range(groups_per_warp)):
                    g = warp_id + k * n_warps          # round-robin, not blocked
                    v = T.float32(0.0)
                    if lane < G:                       # predicated when G < 32
                        p = g * G + lane
                        v = T.Cast("float32", x_ub[p])
                    m = T.warp_reduce_max(T.max(v, -v))  # one collective, every lane
                    if lane < G:
                        inv = T.float32(1.0) / T.max(m, T.float32(eps))
                        out_ub[g * G + lane] = T.Cast("float16", v * inv)
            T.copy(out_ub, Out)

    return main


def reference(X, G: int, eps: float = 1e-6):
    """fp32 golden: each group divided by max(absmax(group), eps)."""
    import numpy as np

    R, C = X.shape
    x32 = np.ascontiguousarray(X).astype(np.float32)
    out = np.empty_like(x32)
    for i in range(R):
        for g in range(C // G):
            chunk = x32[i, g * G : (g + 1) * G]
            scale = max(float(np.max(np.abs(chunk))), eps)
            out[i, g * G : (g + 1) * G] = chunk / np.float32(scale)
    return out


if __name__ == "__main__":
    import sys

    import numpy as np

    R, C, G, threads = (int(v) for v in sys.argv[1:5])
    rng = np.random.RandomState(8)
    x = rng.uniform(-3, 3, (R, C)).astype(np.float16)
    golden = reference(x, G).astype(np.float16)
    build_warp_reduce_max(R, C, G, threads)  # construct; launch per tilelang/run/ascend.md
    print(f"built warp-reduce-max R={R} C={C} G={G} threads={threads}")
