# Ratio chart (SIMT / SIMD head-to-head)

The figure of `analyze/st-analysis/spine.md` §7 "Ratio figure": the SIMT/SIMD gap across the case set, one line per shape. The window counts come from the head-to-head table the study already wrote; this method draws them. Both windows of a pair are the same convention (the same VF marker on both modes), read the way `tilelang/run/ascend.md` defines VF.

Drawn with `tools/ratio-chart.py`. Copy `tools/` into the case work directory first — never run or edit it under the library (`tools/README.md`, "Run a copy, never the shelf"). The renderer needs `cairosvg` on the plotting python (no chart library, no node). The PNG is an SVG rasterized at 1.6×; the SVG is written next to it.

## Input

A small JSON file the study writes beside the note, one cell per measured pair:

```json
{
  "64x128": {
    "16": {
      "simt": {"vf": 2577, "run": "runs/simt-...-t1024"},
      "simd": {"vf": 917,   "run": "runs/simd-...-t64"}
    }
  }
}
```

- Top-level keys are the **shapes**, in the order lines are drawn (top to bottom in the legend).
- Second-level keys are the **sweep values** as strings — the axis of the chart, most often the group width `G`. They are plotted as ordinal slots, evenly spaced, not to scale; say the axis name in `--x-label`.
- Each cell holds the two VF counts and the run directories they were read from. The note's table stays the source of the numbers; this JSON is the figure's input, not a second record.

## Reading the chart

`ratio = simt VF / simd VF` per cell. Both windows are cycle counts on the same case, so the ratio needs no work model.

- **Above the 1.0 line** — SIMT took more cycles; SIMD finished first.
- **Below the 1.0 line** — SIMT finished first.
- **On the line** — parity.

The line at 1.0 is drawn dashed. The region above is tinted teal and captioned "SIMD better"; below is tinted orange and captioned "SIMT better". Each point carries its ratio as a printed label, and the SVG `<title>` of each point holds the two VF counts for hover.

## The command

```bash
python3 tools/ratio-chart.py ratio-grid.json plots/ratio-grid.png \
  --title "SIMT / SIMD cycle ratio across the group width" --x-label "G"
```

- `--title` is the figure heading. Figure numbers stay in the markdown caption, not in the PNG title.
- `--x-label` names the sweep axis (`G`, tile elements, …).
- `--out` may end `.png` (default), `.svg`, or both are written when the name ends `.png`: the SVG always lands beside the PNG with the same stem.

## What the figure is not

It is the gap between two kept schedules, not a rate: no el/cyc, no busy union, no issue mix. Those stay in the head-to-head table and the breakdown sections of `ANALYSIS.md`. One line per shape; a second schedule of the same shape is a second study cell, not a second line on this figure.
