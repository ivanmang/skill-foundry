#!/usr/bin/env python3
# --------------------------------------------------------------------------------
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# --------------------------------------------------------------------------------

"""Convert msprof op trace.json into a readable sampled pipeline swim-lane SVG.

Universal mark-stamp convention:

    mark_stamp<PIPE_X>(stage_enum * stage_stride + sample_id)

The mark-stamp ID is 12 bit (0..4095). Use stage_stride=floor(4000/stage_count)
unless the kernel already has a local convention. For a four-stage pipeline,
stage_stride is 1000, matching the FA example.

The default SVG renders one representative physical core and four sampled
panels: head, steady, between logical blocks, and tail. This avoids the dense
full-trace view that is hard for humans and agents to read.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import html
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


STAMP_RE = re.compile(r"^MarkStamp(\d+)$")
CORE_RE = re.compile(r"^(core\d+)\.")
DEFAULT_STAGE_NAMES = ("qk", "p", "pv", "gu")
ENGINE_ORDER = ("MTE2", "MTE1", "CUBE", "Fixpipe", "VECTOR", "MTE3")
DEFAULT_STAGE_ENGINES = {
    "qk": {"MTE2", "MTE1", "CUBE", "Fixpipe"},
    "p": {"VECTOR", "MTE3"},
    "pv": {"MTE2", "MTE1", "CUBE", "Fixpipe"},
    "gu": {"VECTOR", "MTE3"},
}
DEFAULT_ENGINE_STAMP_TIDS = {
    "MTE2": {"MTE2"},
    "MTE1": {"MTE1"},
    "CUBE": {"CUBE"},
    "Fixpipe": {"Fixpipe"},
    "VECTOR": {"VECTOR"},
    "MTE3": {"MTE3"},
}
DEFAULT_COLORS = ("#4C78A8", "#F58518", "#54A24B", "#B279A2", "#E45756", "#72B7B2", "#FF9DA6", "#9D755D")
UNKNOWN_COLOR = "#8A8F98"


@dataclass(frozen=True)
class Stamp:
    ts: float
    pid: str
    tid: str
    stage: str
    stage_index: int
    sample_id: int
    block: int
    raw_id: int


@dataclass(frozen=True)
class Span:
    start: float
    end: float
    pid: str
    engine: str
    name: str
    cname: str
    stage: str
    stage_index: int
    sample_id: int
    block: int
    logical_phase: str
    stamp_id: int

    @property
    def dur(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class SampleWindow:
    name: str
    title: str
    start: float
    end: float
    sample_keys: tuple[tuple[int, int], ...]
    sample_ids: tuple[int, ...] = tuple()


def parse_stage_names(raw: str) -> tuple[str, ...]:
    names = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not names:
        raise ValueError("--stage-names must contain at least one stage name")
    return names


def stage_colors(stage_names: tuple[str, ...]) -> dict[str, str]:
    colors = {stage: DEFAULT_COLORS[idx % len(DEFAULT_COLORS)] for idx, stage in enumerate(stage_names)}
    colors["unknown"] = UNKNOWN_COLOR
    return colors


def parse_stage_engines(raw: str | None, stage_names: tuple[str, ...]) -> dict[str, set[str]]:
    if not raw:
        if stage_names == DEFAULT_STAGE_NAMES:
            return {stage: set(engines) for stage, engines in DEFAULT_STAGE_ENGINES.items()}
        return {stage: set(ENGINE_ORDER) for stage in stage_names}

    result: dict[str, set[str]] = {}
    for item in raw.split(";"):
        if not item.strip():
            continue
        if ":" not in item:
            raise ValueError("--stage-engines entries must be stage:ENGINE,ENGINE")
        stage, engines = item.split(":", 1)
        result[stage.strip()] = {engine.strip() for engine in engines.split(",") if engine.strip()}
    for stage in stage_names:
        result.setdefault(stage, set(ENGINE_ORDER))
    return result


def parse_engine_stamp_tids(raw: str | None) -> dict[str, set[str]]:
    if not raw:
        return {engine: set(tids) for engine, tids in DEFAULT_ENGINE_STAMP_TIDS.items()}
    result: dict[str, set[str]] = {}
    for item in raw.split(";"):
        if not item.strip():
            continue
        if ":" not in item:
            raise ValueError("--engine-stamp-tids entries must be ENGINE:TID,TID")
        engine, tids = item.split(":", 1)
        result[engine.strip()] = {tid.strip() for tid in tids.split(",") if tid.strip()}
    return result


def load_trace(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        events = data.get("traceEvents", [])
    elif isinstance(data, list):
        events = data
    else:
        raise ValueError(f"Unsupported trace root in {path}")
    return [event for event in events if isinstance(event, dict)]


def decode_stamp(name: str, stage_names: tuple[str, ...], stage_stride: int) -> tuple[str, int, int, int] | None:
    match = STAMP_RE.match(name)
    if not match:
        return None
    raw_id = int(match.group(1))
    if raw_id < 0 or raw_id > 4095:
        return None
    stage_index = raw_id // stage_stride
    sample_id = raw_id % stage_stride
    if stage_index >= len(stage_names):
        return None
    return stage_names[stage_index], stage_index, sample_id, raw_id


def extract_stamps(events: Iterable[dict], stage_names: tuple[str, ...], stage_stride: int) -> list[Stamp]:
    per_pipe_stage_block: dict[tuple[str, str, int], int] = defaultdict(int)
    last_sample: dict[tuple[str, str, int], int] = {}
    stamps: list[Stamp] = []
    for event in sorted(events, key=lambda e: float(e.get("ts", 0.0))):
        decoded = decode_stamp(str(event.get("name", "")), stage_names, stage_stride)
        if decoded is None:
            continue
        stage, stage_index, sample_id, raw_id = decoded
        pid = str(event.get("pid", "unknown"))
        tid = str(event.get("tid", ""))
        key = (pid, tid, stage_index)
        prev_sample = last_sample.get(key)
        if prev_sample is not None and sample_id < prev_sample:
            per_pipe_stage_block[key] += 1
        last_sample[key] = sample_id
        stamps.append(
            Stamp(
                ts=float(event.get("ts", 0.0)),
                pid=pid,
                tid=tid,
                stage=stage,
                stage_index=stage_index,
                sample_id=sample_id,
                block=per_pipe_stage_block[key],
                raw_id=raw_id,
            )
        )
    return stamps


def build_stamp_index(stamps: list[Stamp]) -> dict[str, tuple[list[float], list[Stamp]]]:
    grouped: dict[str, list[Stamp]] = defaultdict(list)
    for stamp in stamps:
        grouped[stamp.pid].append(stamp)
    result: dict[str, tuple[list[float], list[Stamp]]] = {}
    for pid, items in grouped.items():
        ordered = sorted(items, key=lambda stamp: stamp.ts)
        result[pid] = ([stamp.ts for stamp in ordered], ordered)
    return result


def stamp_allowed(
    stamp: Stamp, engine: str, stage_engine_map: dict[str, set[str]], engine_stamp_tid_map: dict[str, set[str]]
) -> bool:
    if engine not in stage_engine_map.get(stamp.stage, set(ENGINE_ORDER)):
        return False
    if engine not in engine_stamp_tid_map:
        return False
    return stamp.tid in engine_stamp_tid_map[engine]


def next_stamp(
    index: dict[str, tuple[list[float], list[Stamp]]],
    pid: str,
    ts: float,
    max_gap: float,
    engine: str,
    stage_engine_map: dict[str, set[str]],
    engine_stamp_tid_map: dict[str, set[str]],
    require_native_tid: bool = True,
) -> Stamp | None:
    if pid not in index:
        return None
    times, stamps = index[pid]
    pos = bisect.bisect_left(times, ts)
    while pos < len(stamps):
        stamp = stamps[pos]
        if stamp.ts - ts > max_gap:
            return None
        if require_native_tid:
            ok = stamp_allowed(stamp, engine, stage_engine_map, engine_stamp_tid_map)
        else:
            ok = engine in stage_engine_map.get(stamp.stage, set(ENGINE_ORDER))
        if ok:
            return stamp
        pos += 1
    return None


def stamps_in_range(
    index: dict[str, tuple[list[float], list[Stamp]]],
    pid: str,
    start: float,
    end: float,
    engine: str,
    stage_engine_map: dict[str, set[str]],
    engine_stamp_tid_map: dict[str, set[str]],
) -> list[Stamp]:
    if pid not in index:
        return []
    times, stamps = index[pid]
    first = bisect.bisect_right(times, start)
    last = bisect.bisect_right(times, end)
    return [
        stamp for stamp in stamps[first:last] if stamp_allowed(stamp, engine, stage_engine_map, engine_stamp_tid_map)
    ]


def phase_for(sample_id: int, max_sample_id: int, head_samples: int, tail_samples: int) -> str:
    if sample_id < head_samples:
        return "head"
    if max_sample_id >= 0 and sample_id > max_sample_id - tail_samples:
        return "tail"
    return "steady"


def span_from_stamp(
    start: float,
    end: float,
    pid: str,
    engine: str,
    name: str,
    cname: str,
    stamp: Stamp | None,
    max_sample_by_stage_block: dict[tuple[str, int], int],
    head_samples: int,
    tail_samples: int,
) -> Span:
    if stamp is None:
        return Span(
            start=start,
            end=end,
            pid=pid,
            engine=engine,
            name=name,
            cname=cname,
            stage="unknown",
            stage_index=-1,
            sample_id=-1,
            block=-1,
            logical_phase="unknown",
            stamp_id=-1,
        )

    max_sample = max_sample_by_stage_block[(stamp.stage, stamp.block)]
    return Span(
        start=start,
        end=end,
        pid=pid,
        engine=engine,
        name=name,
        cname=cname,
        stage=stamp.stage,
        stage_index=stamp.stage_index,
        sample_id=stamp.sample_id,
        block=stamp.block,
        logical_phase=phase_for(stamp.sample_id, max_sample, head_samples=head_samples, tail_samples=tail_samples),
        stamp_id=stamp.raw_id,
    )


def extract_spans(
    events: list[dict],
    stamps: list[Stamp],
    include_scalar: bool,
    max_gap: float,
    post_stamp_tail_epsilon_us: float,
    head_samples: int,
    tail_samples: int,
    stage_engine_map: dict[str, set[str]],
    engine_stamp_tid_map: dict[str, set[str]],
) -> list[Span]:
    stamp_index = build_stamp_index(stamps)
    max_sample_by_stage_block: dict[tuple[str, int], int] = defaultdict(lambda: -1)
    for stamp in stamps:
        key = (stamp.stage, stamp.block)
        max_sample_by_stage_block[key] = max(max_sample_by_stage_block[key], stamp.sample_id)

    spans: list[Span] = []
    for event in events:
        if event.get("ph") != "X":
            continue
        pid = str(event.get("pid", "unknown"))
        engine = str(event.get("tid", event.get("name", "unknown")))
        name = str(event.get("name", engine))
        if not include_scalar and (engine == "SCALAR" or name.startswith("MarkStamp")):
            continue

        start = float(event.get("ts", 0.0))
        dur = float(event.get("dur", 0.0))
        if dur <= 0.0:
            continue
        end = start + dur
        cname = str(event.get("cname", ""))
        inner_stamps = stamps_in_range(stamp_index, pid, start, end, engine, stage_engine_map, engine_stamp_tid_map)
        split_by_stamp = bool(inner_stamps)
        cursor = start
        for stamp in inner_stamps:
            if stamp.ts > cursor:
                spans.append(
                    span_from_stamp(
                        cursor,
                        stamp.ts,
                        pid,
                        engine,
                        name,
                        cname,
                        stamp,
                        max_sample_by_stage_block,
                        head_samples,
                        tail_samples,
                    )
                )
            cursor = max(cursor, stamp.ts)

        if cursor < end:
            if split_by_stamp and end - cursor <= post_stamp_tail_epsilon_us:
                continue
            trailing_stamp = next_stamp(
                stamp_index,
                pid,
                end,
                max_gap,
                engine,
                stage_engine_map,
                engine_stamp_tid_map,
                require_native_tid=engine in engine_stamp_tid_map,
            )
            spans.append(
                span_from_stamp(
                    cursor,
                    end,
                    pid,
                    engine,
                    name,
                    cname,
                    trailing_stamp,
                    max_sample_by_stage_block,
                    head_samples,
                    tail_samples,
                )
            )
    return sorted(spans, key=lambda span: (span.start, span.pid, span.engine))


def choose_core_prefix(spans: list[Span]) -> str:
    counts: dict[str, int] = defaultdict(int)
    for span in spans:
        match = CORE_RE.match(span.pid)
        if match and span.stage != "unknown":
            counts[match.group(1)] += 1
    if not counts:
        for span in spans:
            match = CORE_RE.match(span.pid)
            if match:
                counts[match.group(1)] += 1
    if not counts:
        return ""
    return max(counts.items(), key=lambda item: item[1])[0]


def filter_core(spans: list[Span], core_prefix: str | None) -> tuple[list[Span], str]:
    selected = core_prefix or choose_core_prefix(spans)
    if not selected:
        return spans, "all"
    return [span for span in spans if span.pid.startswith(f"{selected}.")], selected


def sample_ids_for_block(spans: list[Span], block: int) -> list[int]:
    return sorted({span.sample_id for span in spans if span.block == block and span.sample_id >= 0})


def select_middle(values: list[int], count: int) -> list[int]:
    if count <= 0 or len(values) <= count:
        return values
    mid = len(values) // 2
    half = count // 2
    start = max(0, mid - half)
    end = min(len(values), start + count)
    start = max(0, end - count)
    return values[start:end]


def select_centered_values(values: list[int], center: int, count: int) -> list[int]:
    if count <= 0:
        return []
    ordered = sorted(values, key=lambda value: (abs(value - center), value))
    return sorted(ordered[:count])


def cluster_spans_by_gap(spans: list[Span], gap_us: float) -> list[list[Span]]:
    if not spans:
        return []
    ordered = sorted(spans, key=lambda span: span.start)
    clusters: list[list[Span]] = [[ordered[0]]]
    last_end = ordered[0].end
    for span in ordered[1:]:
        if span.start - last_end > gap_us:
            clusters.append([span])
        else:
            clusters[-1].append(span)
        last_end = max(last_end, span.end)
    return clusters


def choose_cluster(clusters: list[list[Span]], prefer: str) -> list[Span]:
    if not clusters:
        return []
    if prefer == "first":
        return clusters[0]
    if prefer == "last":
        return clusters[-1]
    mid_time = (clusters[0][0].start + clusters[-1][-1].end) / 2.0
    return min(clusters, key=lambda cluster: abs(((cluster[0].start + cluster[-1].end) / 2.0) - mid_time))


def window_for_sample_ids(
    spans: list[Span], name: str, title: str, sample_ids: list[int], pad_us: float, prefer: str, cluster_gap_us: float
) -> SampleWindow | None:
    id_set = set(sample_ids)
    selected = [span for span in spans if span.sample_id in id_set]
    cluster = choose_cluster(cluster_spans_by_gap(selected, cluster_gap_us), prefer)
    if not cluster:
        return None
    return SampleWindow(
        name=name,
        title=title,
        start=max(0.0, min(span.start for span in cluster) - pad_us),
        end=max(span.end for span in cluster) + pad_us,
        sample_keys=tuple(sorted({(span.block, span.sample_id) for span in cluster if span.sample_id >= 0})),
        sample_ids=tuple(sample_ids),
    )


def window_for_keys(
    spans: list[Span], name: str, title: str, keys: list[tuple[int, int]], pad_us: float
) -> SampleWindow | None:
    key_set = set(keys)
    selected = [span for span in spans if (span.block, span.sample_id) in key_set]
    if not selected:
        return None
    return SampleWindow(
        name=name,
        title=title,
        start=max(0.0, min(span.start for span in selected) - pad_us),
        end=max(span.end for span in selected) + pad_us,
        sample_keys=tuple(keys),
    )


def build_sample_windows(spans: list[Span], samples_per_phase: int, pad_us: float) -> list[SampleWindow]:
    known = [span for span in spans if span.stage != "unknown" and span.sample_id >= 0 and span.block >= 0]
    if not known:
        return [
            SampleWindow(
                "full",
                "Full trace: no decoded stage stamps",
                min(span.start for span in spans),
                max(span.end for span in spans),
                tuple(),
            )
        ]

    sample_ids = sorted({span.sample_id for span in known})
    max_sample = sample_ids[-1]
    mid_sample = sample_ids[len(sample_ids) // 2]
    cluster_gap_us = max(8.0, pad_us * 4.0)
    windows: list[SampleWindow] = []

    head_ids = sample_ids[:samples_per_phase]
    win = window_for_sample_ids(
        known,
        "head",
        f"Head / preload: first {len(head_ids)} sample IDs",
        head_ids,
        pad_us,
        prefer="first",
        cluster_gap_us=cluster_gap_us,
    )
    if win:
        windows.append(win)

    steady_ids = select_centered_values(sample_ids, mid_sample, samples_per_phase)
    win = window_for_sample_ids(
        known,
        "steady",
        f"Steady: {len(steady_ids)} middle sample IDs around {mid_sample}",
        steady_ids,
        pad_us,
        prefer="middle",
        cluster_gap_us=cluster_gap_us,
    )
    if win:
        windows.append(win)

    half = max(1, samples_per_phase // 2)
    boundary_ids = sample_ids[-half:] + sample_ids[:half]
    win = window_for_sample_ids(
        known,
        "between-logical-block",
        "Between logical blocks: high sample IDs draining while low IDs restart",
        boundary_ids,
        pad_us,
        prefer="middle",
        cluster_gap_us=cluster_gap_us,
    )
    if win:
        windows.append(win)

    tail_ids = sample_ids[-samples_per_phase:]
    win = window_for_sample_ids(
        known,
        "tail",
        f"Tail: last {len(tail_ids)} sample IDs up to {max_sample}",
        tail_ids,
        pad_us,
        prefer="last",
        cluster_gap_us=cluster_gap_us,
    )
    if win:
        windows.append(win)
    return windows


def write_stage_csv(spans: list[Span], path: Path, stage_names: tuple[str, ...]) -> None:
    stage_order = {stage: idx for idx, stage in enumerate(stage_names)}
    rows: dict[tuple[str, int, int, str], dict[str, float | int | str]] = {}
    for span in spans:
        if span.stage == "unknown":
            continue
        key = (span.pid, span.block, span.sample_id, span.stage)
        row = rows.setdefault(
            key,
            {
                "pid": span.pid,
                "logical_block": span.block,
                "sample_id": span.sample_id,
                "stage": span.stage,
                "start_us": span.start,
                "end_us": span.end,
                "total_engine_us": 0.0,
                "mte2_us": 0.0,
                "mte1_us": 0.0,
                "cube_us": 0.0,
                "fixpipe_us": 0.0,
                "vector_us": 0.0,
                "mte3_us": 0.0,
            },
        )
        row["start_us"] = min(float(row["start_us"]), span.start)
        row["end_us"] = max(float(row["end_us"]), span.end)
        row["total_engine_us"] = float(row["total_engine_us"]) + span.dur
        engine_key = f"{span.engine.lower()}_us"
        if engine_key in row:
            row[engine_key] = float(row[engine_key]) + span.dur

    fieldnames = [
        "pid",
        "logical_block",
        "sample_id",
        "stage",
        "start_us",
        "end_us",
        "wall_us",
        "total_engine_us",
        "mte2_us",
        "mte1_us",
        "cube_us",
        "fixpipe_us",
        "vector_us",
        "mte3_us",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in sorted(
            rows.values(),
            key=lambda r: (
                str(r["pid"]),
                int(r["logical_block"]),
                int(r["sample_id"]),
                stage_order.get(str(r["stage"]), len(stage_order)),
                str(r["stage"]),
            ),
        ):
            out = dict(row)
            out["wall_us"] = float(out["end_us"]) - float(out["start_us"])
            writer.writerow(out)


def lane_key(engine: str) -> tuple[int, str]:
    try:
        engine_idx = ENGINE_ORDER.index(engine)
    except ValueError:
        engine_idx = len(ENGINE_ORDER)
    return engine_idx, engine


def nice_num(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    fraction = value / (10**exponent)
    if fraction <= 1:
        nice_fraction = 1
    elif fraction <= 2:
        nice_fraction = 2
    elif fraction <= 5:
        nice_fraction = 5
    else:
        nice_fraction = 10
    return nice_fraction * (10**exponent)


def overlaps(span: Span, window: SampleWindow) -> bool:
    return span.end >= window.start and span.start <= window.end


def render_svg(
    spans: list[Span],
    path: Path,
    px_per_us: float,
    min_width: int,
    title: str,
    stage_color_map: dict[str, str],
    samples_per_phase: int,
    pad_us: float,
    sampled: bool,
    show_split_lines: bool,
    keep_empty_lanes: bool,
) -> None:
    if not spans:
        raise ValueError("No spans to render")

    if sampled:
        windows = build_sample_windows(spans, samples_per_phase=samples_per_phase, pad_us=pad_us)
    else:
        windows = [
            SampleWindow(
                "full", "Full selected-core trace", min(s.start for s in spans), max(s.end for s in spans), tuple()
            )
        ]

    global_lanes = sorted({(span.pid, span.engine) for span in spans}, key=lambda item: (item[0], lane_key(item[1])))

    left = 220
    top = 120
    lane_h = 26
    row_gap = 8
    panel_gap = 54
    usable_w = max(max(min_width - left - 40, int((window.end - window.start) * px_per_us)) for window in windows)
    width = left + usable_w + 40
    panel_infos = []
    for window in windows:
        panel_spans = [span for span in spans if overlaps(span, window)]
        if keep_empty_lanes:
            lanes = global_lanes
        else:
            lanes = sorted(
                {(span.pid, span.engine) for span in panel_spans}, key=lambda item: (item[0], lane_key(item[1]))
            )
        if not lanes:
            lanes = global_lanes[:1]
        panel_h = len(lanes) * (lane_h + row_gap) + 34
        panel_infos.append((window, panel_spans, lanes, panel_h))
    height = top + sum(info[3] for info in panel_infos) + max(0, len(panel_infos) - 1) * panel_gap + 62

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        "<style>",
        "text{font-family:Arial,Helvetica,sans-serif;font-size:12px;fill:#e5e7eb}",
        ".small{font-size:10px;fill:#cbd5e1}.lane{stroke:#334155;stroke-width:1}.tick{stroke:#263244;stroke-width:1}",
        ".bar{stroke:#1d2430;stroke-width:.5}.label{font-size:9px;fill:#ffffff;font-weight:700}",
        ".panel{font-size:14px;font-weight:700;fill:#f8fafc}.sample{font-size:10px;fill:#cbd5e1}",
        ".boundary{stroke:#94a3b8;stroke-width:1;stroke-dasharray:4 3}",
        "</style>",
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#0f172a" />',
        f'<text x="20" y="28" font-size="18" font-weight="700">{html.escape(title)}</text>',
        '<text x="20" y="52" class="small">Sampled panels show one representative physical core. Native pipe stamps split matching lanes.</text>',
        '<text x="20" y="68" class="small">Panel end uses the selected sample group finish time; other pipe work completed before that cutoff remains visible.</text>',
    ]

    panel_top = top
    for window, panel_spans, lanes, panel_h in panel_infos:
        lane_y = {lane: idx for idx, lane in enumerate(lanes)}
        scale = usable_w / max(window.end - window.start, 1e-9)

        def x_at(ts: float) -> float:
            clipped = min(max(ts, window.start), window.end)
            return left + (clipped - window.start) * scale

        lines.append(f'<text x="20" y="{panel_top - 18}" class="panel">{html.escape(window.title)}</text>')
        sample_text = ", ".join(f"b{block}:s{sample}" for block, sample in window.sample_keys[:18])
        if window.sample_ids:
            sample_text = "ids " + ",".join(str(sample_id) for sample_id in window.sample_ids)
        if len(window.sample_keys) > 18:
            sample_text += ", ..."
        lines.append(
            f'<text x="20" y="{panel_top - 2}" class="sample">samples: {html.escape(sample_text)}; window {window.end - window.start:.3f} us</text>'
        )

        tick_step = nice_num((window.end - window.start) / 8.0)
        tick = math.ceil(window.start / tick_step) * tick_step
        while tick <= window.end:
            x = x_at(tick)
            lines.append(
                f'<line class="tick" x1="{x:.1f}" x2="{x:.1f}" y1="{panel_top}" y2="{panel_top + panel_h - 24}" />'
            )
            lines.append(
                f'<text x="{x + 3:.1f}" y="{panel_top + panel_h - 8}" class="small">{tick - window.start:.1f} us</text>'
            )
            tick += tick_step

        if show_split_lines:
            sample_boundaries: dict[tuple[int, int], float] = {}
            for span in panel_spans:
                key = (span.block, span.sample_id)
                if (
                    span.stage != "unknown"
                    and span.sample_id >= 0
                    and (not window.sample_ids or span.sample_id in window.sample_ids)
                    and (not window.sample_keys or key in window.sample_keys)
                ):
                    sample_boundaries.setdefault(key, span.start)
            for _, ts in sorted(sample_boundaries.items(), key=lambda item: item[1]):
                x = x_at(ts)
                lines.append(
                    f'<line class="boundary" x1="{x:.1f}" x2="{x:.1f}" y1="{panel_top}" y2="{panel_top + panel_h - 28}" />'
                )

        for (pid, engine), idx in lane_y.items():
            y = panel_top + idx * (lane_h + row_gap)
            lines.append(f'<text x="18" y="{y + 17}" class="small">{html.escape(pid)} / {html.escape(engine)}</text>')
            lines.append(f'<line class="lane" x1="{left}" x2="{width - 30}" y1="{y + lane_h}" y2="{y + lane_h}" />')

        for span in panel_spans:
            if (span.pid, span.engine) not in lane_y:
                continue
            y = panel_top + lane_y[(span.pid, span.engine)] * (lane_h + row_gap) + 4
            x = x_at(span.start)
            w = max(1.0, (min(span.end, window.end) - max(span.start, window.start)) * scale)
            color = stage_color_map.get(span.stage, UNKNOWN_COLOR)
            opacity = "0.22" if span.stage == "unknown" else "0.86"
            label = span.stage if span.sample_id < 0 else f"{span.stage}{span.sample_id}"
            tooltip = (
                f"{span.pid} {span.engine} {span.name} stage={span.stage} block={span.block} "
                f"sample={span.sample_id} phase={span.logical_phase} start={span.start:.6f} "
                f"end={span.end:.6f} dur={span.dur:.6f}us stamp={span.stamp_id}"
            )
            lines.append(f"<g><title>{html.escape(tooltip)}</title>")
            lines.append(
                f'<rect class="bar" x="{x:.2f}" y="{y:.1f}" width="{w:.2f}" height="{lane_h - 8}" '
                f'rx="2" fill="{color}" opacity="{opacity}" />'
            )
            if w >= 8:
                lines.append(f'<text x="{x + 4:.1f}" y="{y + 14:.1f}" class="label">{html.escape(label)}</text>')
            lines.append("</g>")
        panel_top += panel_h + panel_gap

    legend_x = left
    legend_y = height - 14
    for idx, (stage, color) in enumerate(stage_color_map.items()):
        x = legend_x + idx * 98
        lines.append(f'<rect x="{x}" y="{legend_y - 10}" width="14" height="10" fill="{color}" opacity="0.86" />')
        lines.append(f'<text x="{x + 20}" y="{legend_y}" class="small">{html.escape(stage)}</text>')
    lines.append("</svg>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert msprof trace.json to a sampled A5 mixed-kernel swim-lane SVG")
    parser.add_argument("trace_json", type=Path)
    parser.add_argument("--out-svg", type=Path, default=Path("trace_swimlane.svg"))
    parser.add_argument("--out-csv", type=Path, default=Path("trace_stage_table.csv"))
    parser.add_argument(
        "--stage-names",
        default=",".join(DEFAULT_STAGE_NAMES),
        help="Comma-separated stage names in enum order, e.g. load,matmul,softmax,store",
    )
    parser.add_argument(
        "--stage-stride",
        type=int,
        default=None,
        help="Stamp stride. Default is floor(4000 / number_of_stages); four stages -> 1000.",
    )
    parser.add_argument(
        "--stage-engines",
        default=None,
        help=(
            "Semicolon-separated stage-to-engine map, e.g. "
            "'load:MTE2;matmul:MTE1,CUBE,Fixpipe;store:MTE3'. "
            "Default uses FA mapping for qk,p,pv,gu, otherwise all stages allow all engines."
        ),
    )
    parser.add_argument(
        "--engine-stamp-tids",
        default=None,
        help=(
            "Semicolon-separated engine-to-MarkStamp-tid map. Default: "
            "each lane uses native same-name stamp tids: MTE2:MTE2, MTE1:MTE1, CUBE:CUBE, "
            "Fixpipe:Fixpipe, VECTOR:VECTOR, MTE3:MTE3."
        ),
    )
    parser.add_argument(
        "--core", default=None, help="Physical core prefix to show, e.g. core0. Default: busiest stamped core."
    )
    parser.add_argument("--include-scalar", action="store_true")
    parser.add_argument(
        "--max-gap-us", type=float, default=50.0, help="Max gap from engine event end to next MarkStamp"
    )
    parser.add_argument(
        "--post-stamp-tail-epsilon-us",
        type=float,
        default=0.0,
        help=(
            "Drop only the small remainder of an engine event after an in-event native MarkStamp when the remainder is "
            "at or below this duration. Useful for hiding profiler retire-margin tails. Default keeps all fragments."
        ),
    )
    parser.add_argument(
        "--head-samples", type=int, default=1, help="Number of initial sample IDs classified as head in CSV."
    )
    parser.add_argument(
        "--tail-samples", type=int, default=1, help="Number of final sample IDs classified as tail in CSV."
    )
    parser.add_argument("--samples-per-phase", type=int, default=6, help="How many sample IDs to draw per phase panel.")
    parser.add_argument("--window-pad-us", type=float, default=2.0, help="Padding around sampled phase windows.")
    parser.add_argument(
        "--full-trace", action="store_true", help="Render the whole selected core instead of sampled panels."
    )
    parser.add_argument(
        "--show-split-lines",
        action="store_true",
        help="Draw dashed vertical guide lines at selected sample split points. Off by default for readability.",
    )
    parser.add_argument(
        "--keep-empty-lanes",
        action="store_true",
        help="Keep the same global lane list in every panel. By default, empty lanes are hidden per panel.",
    )
    parser.add_argument("--px-per-us", type=float, default=28.0)
    parser.add_argument("--min-width", type=int, default=1400)
    parser.add_argument("--title", default="Ascend A5 mixed-kernel msprof sampled swim lane")
    args = parser.parse_args()

    stage_names = parse_stage_names(args.stage_names)
    stage_stride = (4000 // len(stage_names)) if args.stage_stride is None else args.stage_stride
    if stage_stride <= 0 or stage_stride * len(stage_names) > 4096:
        raise SystemExit("Invalid stage stride: stage_stride * stage_count must fit in 12-bit MarkStamp IDs.")
    stage_engine_map = parse_stage_engines(args.stage_engines, stage_names)
    engine_stamp_tid_map = parse_engine_stamp_tids(args.engine_stamp_tids)

    events = load_trace(args.trace_json)
    stamps = extract_stamps(events, stage_names=stage_names, stage_stride=stage_stride)
    if not stamps:
        raise SystemExit("No MarkStamp<ID> events found. Rebuild with mark_stamp instrumentation.")
    spans = extract_spans(
        events,
        stamps,
        include_scalar=args.include_scalar,
        max_gap=args.max_gap_us,
        post_stamp_tail_epsilon_us=args.post_stamp_tail_epsilon_us,
        head_samples=args.head_samples,
        tail_samples=args.tail_samples,
        stage_engine_map=stage_engine_map,
        engine_stamp_tid_map=engine_stamp_tid_map,
    )
    spans, selected_core = filter_core(spans, args.core)
    if not spans:
        raise SystemExit(f"No spans found for selected core {selected_core}.")
    render_svg(
        spans,
        args.out_svg,
        px_per_us=args.px_per_us,
        min_width=args.min_width,
        title=f"{args.title} ({selected_core})",
        stage_color_map=stage_colors(stage_names),
        samples_per_phase=args.samples_per_phase,
        pad_us=args.window_pad_us,
        sampled=not args.full_trace,
        show_split_lines=args.show_split_lines,
        keep_empty_lanes=args.keep_empty_lanes,
    )
    write_stage_csv(spans, args.out_csv, stage_names)
    print(f"Wrote {args.out_svg}")
    print(f"Wrote {args.out_csv}")


if __name__ == "__main__":
    main()
