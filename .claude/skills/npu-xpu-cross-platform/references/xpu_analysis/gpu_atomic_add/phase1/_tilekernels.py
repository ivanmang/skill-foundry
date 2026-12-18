"""Resolve TileKernels repo root for imports (tile_kernels package)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def resolve_tilekernels_root() -> Path:
    env = os.environ.get('TILEKERNELS_ROOT')
    if env:
        root = Path(env).expanduser().resolve()
    else:
        # Default: sibling of npu_skills checkout (e.g. ~/TileKernels).
        npu_skills_root = Path(__file__).resolve().parents[3]
        root = (npu_skills_root.parent / 'TileKernels').resolve()

    if not (root / 'tile_kernels').is_dir():
        raise RuntimeError(
            'TileKernels not found. Clone deepseek-ai/TileKernels and set:\n'
            '  export TILEKERNELS_ROOT=/path/to/TileKernels'
        )
    return root


def ensure_tilekernels_on_path() -> Path:
    root = resolve_tilekernels_root()
    root_s = str(root)
    if root_s not in sys.path:
        sys.path.insert(0, root_s)
    return root


def phase1_dir() -> Path:
    return Path(__file__).resolve().parent
