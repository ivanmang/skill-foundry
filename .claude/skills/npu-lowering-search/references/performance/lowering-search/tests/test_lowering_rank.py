"""Tests for the lowering-search skill: the ranker must reproduce what was measured.

Run:  cd npu_skills/performance/lowering-search && python3 -m pytest tests -q
"""
import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ["LS_BOX"] = "published"       # the pinned shortlists below are the transcribed table's

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import lowering_rank as LR          # noqa: E402
import measure_variants as MV       # noqa: E402
import update_weights as UW         # noqa: E402

ROWS = LR.load_weights()
A6_SHORT = {   # merge_mode_pareto.csv, U=8 excluded by the register-budget policy
    0: ["s3u4", "s2u2", "s2u4", "s2u1"],      # 417, 418, 418, then a three-way tie at 420
    1: ["s3u4", "s3u2", "s0u4", "s2u4"],
    2: ["s0u4", "s3u2", "s3u4", "s2u2"],
    4: ["s3u1", "s0u4", "s0u2", "s3u2"],
    8: ["s0u4", "s3u2", "s3u1", "s0u2"],
}
A5_SHORT = {0: ["s2u1", "s2u2", "s2u4", "s1u1"], 1: ["s2u1", "s1u1", "s2u4", "s2u2"],
            2: ["s2u1", "s1u1"], 4: ["s2u1", "s1u1"], 8: ["s2u1", "s1u1"]}


def names(cands):
    return [f"{c['strategy']}u{c['U']}" for c in cands]


def short(arch, w, **kw):
    tol, max_k, min_k = kw.pop("tol", 0.33), kw.pop("max_k", 4), kw.pop("min_k", 2)
    cands = LR.estimate_convert_pack(ROWS, arch, w, **kw)
    return LR.shortlist(cands, tol=tol, max_k=max_k, min_k=min_k), cands


# ------------------------------------------------------------------ the measured merge grid
@pytest.mark.parametrize("w", [0, 1, 2, 4, 8])
def test_a6_shortlist_matches_the_measured_grid(w):
    picks, _ = short("a6", w)
    assert names(picks) == A6_SHORT[w]


@pytest.mark.parametrize("w", [0, 1, 2, 4, 8])
def test_a5_shortlist_matches_the_measured_grid(w):
    picks, _ = short("a5", w)
    assert names(picks) == A5_SHORT[w]


def test_shortlist_is_within_tol_of_the_best():
    picks, cands = short("a6", 2)
    best = min(c["estimate"] for c in cands)
    assert all(c["estimate"] <= best * 1.33 for c in picks)


def test_candidates_outside_tol_are_pruned():
    _, cands = short("a6", 0)
    by = {f"{c['strategy']}u{c['U']}": c for c in cands}
    assert not by["s0u2"].get("shortlist") and not by["s0u1"].get("shortlist")
    assert by["s3u1"]["estimate"] == 554 and by["s0u2"]["estimate"] == 590   # the band edge is between them


def test_a5_unrolling_is_pruned_once_work_is_in_flight():
    picks, _ = short("a5", 8)
    assert names(picks) == ["s2u1", "s1u1"]            # 645 / 678; every U>=2 cell is 1261 or worse


def test_a5_only_zeroing_strategies_are_legal():
    _, cands = short("a5", 2)
    assert {c["strategy"] for c in cands} == {"s1", "s2"}


def test_merge_at_u8_is_the_cliff_and_is_excluded_by_policy():
    _, cands = short("a6", 2, u_max=8)
    by = {f"{c['strategy']}u{c['U']}": c for c in cands}
    assert "policy" in by["s3u8"] and "policy" in by["s0u8"]
    assert "policy" not in by["s2u8"] and "policy" not in by["s1u8"]
    picks, _ = short("a6", 2, u_max=8, allow_cliff=True)
    assert "s3u8" not in names(picks)                  # 6032 cycles, 9.2x its U=4


def test_min_k_keeps_one_control_when_everything_else_is_far():
    picks, _ = short("a6", 8, tol=0.0, min_k=2)
    assert len(picks) == 2 and picks[1]["reason"] == "min_k control"


# ------------------------------------------------------------------ the DP
def test_dp_reproduces_four_of_five_measured_a6_optima():
    """Top-1 agreement with the measured grid at W = 0, 1, 2, 8.  The one miss (W=4) is instructive:
    the DP's pick u4s0 is 898 against the measured best u1s3 = 893, but the DP ranks the true
    optimum 13th of 16 - so the DP anchors out-of-grid cases, it does not pick candidates."""
    cands = [(u, s) for u in LR.U_AVAIL for s in ["s0", "s1", "s2", "s3"]]
    hits, ranks = 0, {}
    for w in (0, 1, 2, 4, 8):
        order = sorted(cands, key=lambda k: LR.dp_cost(LR.synthetic_profile(w), k[0], k[1]))
        meas = min(cands, key=lambda k: LR.measured_cell(ROWS, "a6", w, k[1], k[0]))
        hits += order[0] == meas
        ranks[w] = order.index(meas) + 1
        assert LR.measured_cell(ROWS, "a6", w, order[0][1], order[0][0]) <= LR.measured_cell(ROWS, "a6", w, meas[1], meas[0]) * 1.01
    assert hits == 4 and ranks == {0: 1, 1: 1, 2: 1, 4: 13, 8: 1}


def test_revised_model_penalises_the_u8_merge_cliff():
    w, prof = 2, LR.synthetic_profile(2)
    assert LR.dp_cost(prof, 8, "s3", model="revised") > LR.dp_cost(prof, 8, "s3", model="original")
    assert LR.dp_cost(prof, 8, "s2", model="revised") == LR.dp_cost(prof, 8, "s2", model="original")
    assert LR.dp_cost(prof, 4, "s3", model="revised") == LR.dp_cost(prof, 4, "s3", model="original")


# ------------------------------------------------------------------ estimation levels
def test_off_grid_w_is_interpolated_between_grid_points():
    for s in LR.LEGAL["a6"]:
        for u in (1, 2, 4):
            lo, mid, hi = (LR.measured_cell(ROWS, "a6", w, s, u) for w in (2, 4, 8))
            est = next(c for c in LR.estimate_convert_pack(ROWS, "a6", 5) if c["strategy"] == s and c["U"] == u)
            assert lo <= est["estimate"] <= hi and est["tag"] == "interp"


def test_baseline_pressure_switches_to_the_dp_anchored_model():
    plain = next(c for c in LR.estimate_convert_pack(ROWS, "a6", 2) if c["strategy"] == "s0" and c["U"] == 4)
    dense = next(c for c in LR.estimate_convert_pack(ROWS, "a6", 2, p0=20) if c["strategy"] == "s0" and c["U"] == 4)
    assert plain["tag"] == "measured" and dense["tag"] == "model" and dense["estimate"] >= plain["estimate"]


# ------------------------------------------------------------------ fixed pick
def test_a5_fixed_pick_s2u1_is_optimal_in_every_bin():
    rep = LR.expected_regression(("s2", 1), ROWS, "a5")
    assert rep["expected_regression_pct"] == 0.0


def test_a6_fixed_picks_are_close_to_the_deck_but_not_identical():
    """The deck says s3u2 +0.7% (+4 cycles).  Recomputed from the published cells and shares it is
    +1.07% (+7.2): the within-bin W distribution behind the deck's number is not published."""
    s32 = LR.expected_regression(("s3", 2), ROWS, "a6")
    s04 = LR.expected_regression(("s0", 4), ROWS, "a6")
    s22 = LR.expected_regression(("s2", 2), ROWS, "a6")
    assert s32["expected_regression_pct"] == 1.07 and s32["expected_cycle_gap"] == 7.2
    assert abs(s04["expected_regression_pct"] - 1.01) < 0.01      # statistically the same pick as s3u2
    assert 7.0 < s22["expected_regression_pct"] < 8.5               # deck: +7.3%


# ------------------------------------------------------------------ other families
def test_msd_residual_layout_shortlist_is_the_four_fused_variants():
    cands, _, _ = LR.estimate_measured(ROWS, "layout_residual", "a5", context="256x256", metric="vf_real")
    picks = LR.shortlist(cands)
    assert [c["strategy"] for c in picks] == ["intermediate", "opt", "intermediate_selr", "route2"]
    assert picks[-1]["estimate"] <= picks[0]["estimate"] * 1.33


def test_the_baseline_is_a_reference_and_is_never_shortlisted():
    cands, _, _ = LR.estimate_measured(ROWS, "layout_residual", "a5", context="256x256", metric="vf_real")
    picks = LR.shortlist(cands)
    assert not any(c["strategy"].startswith("baseline") for c in picks)
    assert next(c for c in cands if c["strategy"] == "baseline")["reason"] == "reference"


def test_broadcast_winner_by_context():
    def best(ctx):
        cands, _, _ = LR.estimate_measured(ROWS, "broadcast", "a6", context=ctx)
        return LR.shortlist(cands)[0]["strategy"]
    assert best("B16_real_256x256") == "e2b"
    assert best("B32_pertensor_128x128") == "brc"
    assert best("B8_micro") == "vselrv2"


def test_lsu_pressure_erases_the_broadcast_choice():
    cands, _, _ = LR.estimate_measured(ROWS, "broadcast", "a6", context="B16_overlay_vmul_8lsu")
    vals = sorted(c["estimate"] for c in cands)
    assert vals[-1] / vals[0] < 1.01 and len(LR.shortlist(cands)) == 3


def test_context_is_required_when_a_family_has_several():
    """A strategy must never be averaged across scenarios (B8 / B16 / B32 broadcasts)."""
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "lowering_rank.py"), "--family", "broadcast", "--arch", "a6"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "contexts for broadcast/a6" in r.stdout
    with pytest.raises(ValueError, match="pass --context"):
        LR.estimate_measured(ROWS, "broadcast", "a6")
    cands, ctxs, mets = LR.estimate_measured(ROWS, "broadcast", "a6", context="B16_micro")
    assert len(ctxs) == 10 and mets == ["kernel_ticks"] and [c["strategy"] for c in cands] == ["e2b", "vselr", "vselrv2"]


# ------------------------------------------------------------------ the table itself
def test_weights_table_schema_and_seeded_grid():
    with open(ROOT / "weights.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == LR.COLUMNS
    for r in rows:
        assert all(k in r for k in UW.REQUIRED[1:]) or r["family"] == ""
        float(r["value"])
        assert r["arch"] in ("a5", "a6") and r["provenance"] and r["source"] and r["measured_on"] and r["date"]
    grid = [r for r in rows if r["kernel"] in LR.SYNTH_KERNELS and "edgexpert" not in r["measured_on"]]
    assert sum(r["arch"] == "a6" for r in grid) == 80 and sum(r["arch"] == "a5" for r in grid) == 40
    assert all(r["strategy"] in ("s1", "s2") for r in grid if r["arch"] == "a5")


def test_bin_of_w_follows_the_published_zones():
    assert [LR.bin_of_w(w) for w in (-1, 0, 1, 2, 3, 4, 5, 6, 12, 40)] == \
        ["0", "0", "1", "2-3", "2-3", "4-5", "4-5", "6-12", "6-12", "6-12"]
    assert sum(LR.BIN_SHARE.values()) == pytest.approx(1.01)      # 28+3+21+19+30, as published


# ------------------------------------------------------------------ scoring predictions
def _pred(w=2, arch="a6"):
    cands = LR.estimate_convert_pack(ROWS, arch, w)
    picks = LR.shortlist(cands)
    return dict(family="convert_pack", arch=arch, tol=0.33, candidates=cands,
                shortlist=[dict(strategy=c["strategy"], U=c["U"]) for c in picks])


def _measured(vals):
    return [dict(arch="a6", family="convert_pack", kernel="k", case_id=f"c{i}", context="x", strategy=s, U=u,
                 metric="busy_cycles", value=v) for i, (s, u, v) in enumerate(vals)]


def test_residuals_verdict_hit_and_miss():
    hit = [r for r in _measured([("s0", 4, 650), ("s3", 2, 640), ("s2", 2, 700), ("s1", 4, 690)])]
    rep, err = UW.score_predictions(_pred(), hit)
    assert not err and rep["summary"]["verdict"] == "accurate within tol"
    assert rep["summary"]["shortlist_hit"] and not rep["summary"]["top1_hit"]
    miss = _measured([("s0", 4, 1000), ("s3", 2, 1010), ("s2", 2, 1300), ("s1", 4, 400)])   # s1u4 wins by far
    rep, err = UW.score_predictions(_pred(), miss)
    assert rep["summary"]["verdict"] == "MODEL MISS" and not rep["summary"]["shortlist_hit"]


def test_residuals_scale_predictions_to_the_real_kernel_size():
    rows = _measured([("s0", 4, 2 * 628), ("s3", 2, 2 * 640)])
    rep, _ = UW.score_predictions(_pred(), rows, elements=2 * UW.GRID_ELEMENTS)
    assert all(abs(l["residual_pct"]) < 3 for l in rep["lines"])


def test_append_is_a_dry_run_unless_write(tmp_path):
    table = tmp_path / "w.csv"
    table.write_text((ROOT / "weights.csv").read_text())
    rows = tmp_path / "r.csv"
    rows.write_text("arch,family,kernel,case_id,context,strategy,U,metric,value\n"
                    "a5,convert_pack,k,new_case,ctx,s2,1,busy_cycles,500\n")
    script = str(ROOT / "scripts" / "update_weights.py")
    before = table.read_text()
    subprocess.run([sys.executable, script, "--weights", str(table), "append", "--rows", str(rows)], check=True, capture_output=True)
    assert table.read_text() == before
    subprocess.run([sys.executable, script, "--weights", str(table), "append", "--rows", str(rows), "--write"],
                   check=True, capture_output=True)
    assert table.read_text().count("new_case") == 1
    again = subprocess.run([sys.executable, script, "--weights", str(table), "append", "--rows", str(rows), "--write"],
                           capture_output=True, text=True)
    assert again.returncode == 1 and "already in the table" in again.stdout and table.read_text().count("new_case") == 1


# ------------------------------------------------------------------ CLI
def test_cli_prints_the_shortlist_and_json(tmp_path):
    out = tmp_path / "p.json"
    script = str(ROOT / "scripts" / "lowering_rank.py")
    r = subprocess.run([sys.executable, script, "--family", "convert_pack", "--arch", "a6", "--w", "2",
                        "--current", "s2,1", "--json", str(out)], capture_output=True, text=True)
    assert r.returncode == 0 and "shortlist: s0u4, s3u2, s3u4, s2u2" in r.stdout
    assert "current in shortlist: NO" in r.stdout
    assert json.loads(out.read_text())["shortlist"][0] == dict(strategy="s0", U=4)


# ------------------------------------------------------------------ DAG features
def test_dag_features_chain_depth_and_queues():
    import dag_features as DF
    s0 = [dict(op="vcvt", dst=["a"], src=["x"]), dict(op="vcvt", dst=["d"], src=["a"]),
          dict(op="vcvt", dst=["d"], src=["a"], rmw=True), dict(op="vcvt", dst=["d"], src=["a"], rmw=True),
          dict(op="vsts", dst=[], src=["d"])]
    s2 = [dict(op="vcvt", dst=["a"], src=["x"]), dict(op="vcvt", dst=["p0"], src=["a"]), dict(op="vcvt", dst=["p1"], src=["a"]),
          dict(op="vor", dst=["e"], src=["p0", "p1"]), dict(op="vsts", dst=[], src=["e"])]
    f0, f2 = DF.features(s0, "a6"), DF.features(s2, "a6")
    assert f0["D"] == 5 and f0["accumulates"]            # x->a->d->d->d->store
    assert f2["D"] == 4 and not f2["accumulates"]        # the pair converts are independent
    assert f0["EXQ"] == 4 and f2["EXQ"] == 4 and f0["STORE"] == f2["STORE"] == 1
    slide = [dict(op="vintlv", dst=["c", "d"], src=["a", "b"]), dict(op="vcvt", dst=["e"], src=["c"]),
             dict(op="vcvt", dst=["f"], src=["d"]), dict(op="vsts", dst=[], src=["e"]), dict(op="vlds", dst=["g"], src=[])]
    a6, a5 = DF.features(slide, "a6"), DF.features(slide, "a5")
    assert a6["LNQ"] == 1 and a6["SLIDE"] == 0 and a5["SLIDE"] == 1 and a5["LNQ"] == 0
    assert a6["LOAD"] == 1 and a5["lb_a5"] == 1 + 1 and a6["lb_a6"] == 1   # A5: slide steals EXQ0; A6: LNQ runs beside


# ------------------------------------------------------------------ decisions over a kernel set
def _decisions(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("kernel,arch,decision,family,W,context,metric,current_strategy,current_U,elements,note\n"
                 "K1,a5,stage3_pack,convert_pack,4,,,s1,2,16384,\n"
                 "K2,a5,stage3_pack,convert_pack,2,,,s2,1,16384,\n"
                 "K3,a5,residual,layout_residual,,256x256,vf_real,opt,1,65536,\n"
                 "K4,a5,pack,convert_pack,2,,,dintlv16_vintlv_2xpk4,1,16384,a spelling the grid does not have\n")
    return p


def test_kernel_decisions_ranks_by_expected_gain(tmp_path):
    import kernel_decisions as KD
    res = {r["kernel"]: r for r in (KD.decide(ROWS, d) for d in csv.DictReader(open(_decisions(tmp_path))))}
    assert res["K1"]["expected_gain"] == pytest.approx(1 - 567 / 1116) and not res["K1"]["current_in_shortlist"]
    assert res["K2"]["expected_gain"] == 0.0 and res["K2"]["current_in_shortlist"]
    assert res["K3"]["expected_gain"] == pytest.approx(1 - 3184 / 3772)
    assert res["K4"]["expected_gain"] is None and not res["K4"]["current_measured"]     # current unmeasured


def test_kernel_decisions_cli(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "kernel_decisions.py"), "--decisions", str(_decisions(tmp_path))],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.count("\n") == 5                       # header + 4 rows
    assert r.stdout.index("K1") < r.stdout.index("K3") < r.stdout.index("K2")     # best gain first
    assert "current unmeasured" in r.stdout and "current OUTSIDE the band" in r.stdout


# ------------------------------------------------------------------ measurements from this box win
def test_this_box_rows_replace_transcribed_cells_and_are_never_averaged(monkeypatch):
    monkeypatch.setenv("LS_HOST", "box-b")
    monkeypatch.delenv("LS_BOX", raising=False)
    rows = [dict(family="convert_pack", arch="a5", kernel="vcvt_mode_workload", metric="busy_cycles", W="2",
                 strategy="s2", U="1", value="495", measured_on="Ascend950PR_9599 CA model (author box)"),
            dict(family="convert_pack", arch="a5", kernel="LsMergeSweepKernel", metric="vf_real", W="2",
                 strategy="s2", U="1", value="700", measured_on="Ascend950PR_9599 lib (box-B)",
                 source="measure_variants.py via cce/run_st.py")]
    assert LR.measured_cell(rows, "a5", 2, "s2", 1) == 700          # not (495 + 700) / 2
    monkeypatch.setenv("LS_BOX", "published")
    assert LR.measured_cell(rows, "a5", 2, "s2", 1) == 495
    monkeypatch.setenv("LS_HOST", "box-c")
    monkeypatch.delenv("LS_BOX", raising=False)
    assert LR.measured_cell(rows, "a5", 2, "s2", 1) == 495          # another box falls back to the transcribed cell


# ----------------------------------------------------------------------------- working layouts (layout_work)
# The search must cost EVERY working layout of the move graph. Moving only the inputs (in_*) or only
# the output (out_*) is an incomplete search: the intermediate layouts (mid_*) are candidates by right.
LW = "layout_work"


@pytest.fixture
def lrows(monkeypatch):
    """all rows, this box's measurements included (the other tests pin the transcribed table with
    LS_BOX=published, which hides every row measured on this host)."""
    monkeypatch.setenv("LS_BOX", "")
    return LR.load_weights()


def test_layout_work_kinds_and_keys():
    assert LR.kind_of("baseline_in_natural_vselr") == ("baseline", "in")
    assert LR.kind_of("baseline_mid_pair_dintlv_half") == ("baseline", "mid")
    assert LR.kind_of("in_fullPART") == ("in", "in")
    assert LR.kind_of("mid_half_vselr") == ("mid", "mid")
    assert LR.kind_of("out_eo_intlv_store") == ("out", "out")
    # the as-written prefix does not change the layout a row names
    assert LR.layout_key("baseline_in_eo_vintlv") == LR.layout_key("in_eo_vintlv") == "eo_vintlv"


def test_layout_work_intermediate_is_the_measured_best_on_msd_a5(lrows):
    cands, _, _ = LR.estimate_measured(lrows, LW, "a5", context="msd_pass2_residual_requant_256x256")
    best = min(cands, key=lambda c: c["estimate"])
    assert best["strategy"] == "mid_pair_dintlv_half" and best["estimate"] == 3184
    picks = LR.shortlist(cands)
    assert [c["strategy"] for c in picks] == ["mid_pair_dintlv_half", "in_fullPART", "mid_half_vselr", "mid_route2_hybrid"]
    assert all(not c["strategy"].startswith("baseline") for c in picks)       # the as-written rows are references


def test_layout_work_whole_panel_reproduces_what_was_applied(lrows):
    cands, _, _ = LR.estimate_measured(lrows, LW, "a5", context="msd_panel_256x256_total")
    assert {c["strategy"]: c["estimate"] for c in cands} == {
        "baseline_in_natural_vselr": 7514, "in_fullPART": 7759, "mid_pair_dintlv_half": 7176}


def test_layout_work_is_not_a_default(lrows):
    """Cells where moving only one end, or another intermediate, won: the choice is per problem."""
    by = {}
    for ctx in ("f32_to_fp8_isolated", "fp4_bf16_roundtrip_isolated", "fp8_to_f32_128x128", "bf16_to_fp4_isolated"):
        cands, _, _ = LR.estimate_measured(lrows, LW, "a5", context=ctx)
        by[ctx] = {c["strategy"]: c["estimate"] for c in cands}
    assert by["f32_to_fp8_isolated"]["in_eo_4part_vor"] == 699            # the 4-way vor tree: parity with the pair leaf
    assert by["fp4_bf16_roundtrip_isolated"]["in_fullPART"] == 595        # PART-held beats the intermediate G3 (1402)
    assert by["fp8_to_f32_128x128"]["in_scale_table_vintlvfree"] > by["fp8_to_f32_128x128"]["in_linear_unpk4_scale_relayout"]
    assert by["bf16_to_fp4_isolated"]["baseline_in_eo_vintlv"] == by["bf16_to_fp4_isolated"]["mid_pair_dintlv_half"] + 1


def test_layout_tally_classes_every_compared_problem_once(lrows):
    t = LR.layout_tally(lrows, "a5")
    assert t["contexts"] == len(LR.family_contexts(lrows, LW, "a5")) and 0 < t["compared"] <= t["contexts"]
    assert set(t["best"]) == set(LR.LAYOUT_KINDS)
    assert sum(t["best"].values()) + t["ties"] == t["compared"]                    # a problem either leads or ties
    assert t["best"]["mid"] + t["ties"] + t["one_side_unopposed"] + t["mid_lost"] == t["compared"]
    assert t["one_side_leads"] == t["one_side_unopposed"] + t["mid_lost"] == sum(
        v for k, v in t["best"].items() if k != "mid")
    assert t["best"]["mid"] < t["compared"] - t["ties"]            # NOT a default: it is not the best everywhere
    assert t["mid_lost"] >= 1 and t["one_side_unopposed"] >= 1     # and it has both lost and never been tried
    a6 = LR.layout_tally(lrows, "a6")
    assert a6["compared"] == a6["contexts"] == 2 and a6["best"]["mid"] == 2        # deck cells only, unverified here


def test_layout_tally_is_quoted_verbatim_in_the_docs(lrows):
    """The docs' "not a default" numbers come from weights.csv; when rows are added, update the three pages."""
    t = LR.layout_tally(lrows, "a5")
    root = Path(LR.__file__).resolve().parents[3]
    for doc in ("case-writing/intermediate-layouts.md", "performance/lowering-search/search-method.md",
                "case-writing/INDEX.md", "performance/lowering-search/candidates.md"):
        text = (root / doc).read_text()
        assert f"{t['best']['mid']} of {t['compared']}" in text, (doc, "the 'best found in N of M' count is stale")
        assert f"{t['one_side_unopposed']} of the {t['one_side_leads']}" in text, (doc, "the open-search count is stale")


def test_layout_tally_cli(capsys, lrows):
    rc = LR.main(["--family", LW, "--arch", "a5"])
    out = capsys.readouterr().out
    assert rc == 2 and "tally: " in out and "intermediate " in out
    assert "open searches, not defeats" in out and "intermediate built and slower than a one-end move" in out


def test_layout_work_unpk8_layout_on_the_dequantize_kernels(lrows):
    """2026-11-25: UNPK_B8 + PART_P0 / PART_P2 on the pushed fp8 / fp4 dequantize kernels (outputs bit-identical
    to a numpy reference). Four wins where the as-written loop has 8 special loads per 256 values, three
    losses where it has 5 or the 16-bit merge is cheaper from the linear layout."""
    def cell(ctx, strategy):
        cands, _, _ = LR.estimate_measured(lrows, LW, "a5", context=ctx)
        return {c["strategy"]: c["estimate"] for c in cands}[strategy]
    assert cell("fp8_to_f32_32x256", "mid_unpk8_eo_intlv_store") == 308 < cell("fp8_to_f32_32x256", "in_linear_unpk4_scale_relayout") == 388
    assert cell("fp8_to_f32_32x256", "mid_unpk8_eo_vintlv_norm") == 387          # the INTLV store beats vintlv + NORM
    assert cell("fp8_to_f32_128x128", "mid_unpk8_eo_intlv_store") == 542 < cell("fp8_to_f32_128x128", "in_linear_unpk4_scale_relayout") == 662
    assert cell("fp8_to_bf16_128x128", "mid_unpk8_eo_merge") == 600 < cell("fp8_to_bf16_128x128", "in_linear_unpk4_scale_relayout") == 668
    assert cell("fp4_to_bf16_128x128", "mid_unpk8_pair_intlv_store") == 328 < cell("fp4_to_bf16_128x128", "in_linear_unpk4_scale_relayout") == 410
    assert cell("fp8_to_f32_32768", "mid_unpk8_eo_intlv_store") == 916 > cell("fp8_to_f32_32768", "in_linear_unpk4_scale_relayout") == 795
    for ctx in ("fp8_to_bf16_16384", "fp8_to_f16_16384"):
        assert cell(ctx, "in_linear_unpk4_pk_store") == 510 < cell(ctx, "mid_unpk8_eo_merge") == 550


def test_the_wrong_16_bit_merge_is_not_a_candidate_any_more(lrows):
    """The pushed PART_EVEN(f0) | PART_ODD(f1) merge (563) wrote [x0 x64 x1 x65 ..] on an input the harness
    never read; its rows stay in the table as invalid evidence."""
    bad = [r for r in lrows if r["context"] in ("fp8_to_bf16_16384", "fp8_to_f16_16384")
           and r["strategy"] == "in_linear_unpk4_scale_relayout"]
    assert len(bad) == 2 and all(r["valid"] == "False" and "INVALID FORM" in r["note"] for r in bad)
    assert not [r for r in LR.valid(lrows) if r["context"] == "fp8_to_f32_8192"]           # renamed: 32768 elements


def test_measure_refuses_a_run_in_which_no_test_ran():
    """A gtest filter that matches nothing exits 0 and leaves the previous run's logs: never a PASS."""
    assert MV.parse_stdout("[  PASSED  ] 0 tests.\n[run_st] exit code: 0\n")["passed"] is False
    assert MV.parse_stdout("[  PASSED  ] 1 test.\n[run_st] exit code: 0\n")["passed"] is True
    assert MV.parse_stdout("[  FAILED  ] 1 test, listed below:\n[run_st] exit code: 1\n")["passed"] is None


def test_measure_flags_a_number_that_is_not_vector_work(tmp_path):
    """`vf_real_execute_time` is the wall-clock of the VF section, scalar prelude included. A block that reports
    many cycles per issued vector instruction (and has no LNEXP-class work) is not a vector-cost number:
    the 587-cycle control of the tail-axis kernel was 49 vector instructions behind a cold data-cache miss."""
    def block(real, n, slow=0):
        return (real, n, slow, real / n)
    assert MV.mix_verdict(dict(instrs=49, slow=0, blocks=[block(587, 49)]))[0] is False
    assert "NOT VECTOR WORK" in MV.mix_verdict(dict(instrs=49, slow=0, blocks=[block(587, 49)]))[1]
    assert MV.mix_verdict(dict(instrs=48, slow=0, blocks=[block(97, 48)]))[0] is True            # the applied form
    assert MV.mix_verdict(dict(instrs=4000, slow=2000, blocks=[block(2000, 4000, 2000)]))[0] is True  # LNEXP-class
    ok, note = MV.mix_verdict(dict(instrs=51, slow=0, blocks=[block(114, 51)]))
    assert ok and "tiny block" in note
    (tmp_path / "camodel_log").mkdir()
    log = tmp_path / "camodel_log" / "core0.veccore0.instr_log.dump"
    hdr = "[info] [00002155] (PC: 0x10d0d700) "
    lines = [f"{hdr}RVECEX   : (Binary: 0x1) (ID: {i:06d}) RV_VMAX Dtype: U32\n" for i in range(10)]
    lines.append(hdr + "RVECST   : (Binary: 0xc0000017) (ID: 000011) RV_SEND\n")
    lines.append("[info] [00002240] (PC: 0x10d0d418) PUSHQ    : (Binary: 0x15440000) (ID: 000097) VF  addr: 0x10d0d700,"
                 "instr_num: 0x2d,, vf_execute_time: 300, vf_real_execute_time: 300\n")
    lines += [f"{hdr}RVECEX   : (Binary: 0x2) (ID: {20 + i:06d}) RV_VEXP Dtype: F32\n" for i in range(20)]
    lines.append(hdr + "RVECST   : (Binary: 0xc0000017) (ID: 000050) RV_SEND\n")
    lines.append("[info] [00002600] (PC: 0x10d0d418) PUSHQ    : (Binary: 0x15440000) (ID: 000098) VF  addr: 0x10d0d800,"
                 "instr_num: 0x15,, vf_execute_time: 200, vf_real_execute_time: 200\n")
    log.write_text("".join(lines))
    mix = MV.instruction_mix(str(log))
    assert mix["instrs"] == 32 and mix["slow"] == 20 and [(b[0], b[1]) for b in mix["blocks"]] == [(300, 11), (200, 21)]
    assert MV.mix_verdict(mix)[0] is False            # 300 cycles for 11 instructions: the first block
    assert MV.instruction_mix(str(tmp_path / "missing")) is None
    rc = MV.main(["--mix", str(tmp_path)])
    assert rc == 2                                  # the first block of the synthetic log is not vector work
    with pytest.raises(SystemExit):
        MV.main(["--mix", str(tmp_path / "nowhere")])               # no log: refuses


# ----------------------------------------------------------------------------- per-architecture paths (arch-paths.md)
def test_arch_profiles_differ_where_the_layouts_depend_on_it():
    a5, a6 = LR.ARCH_PROFILES["a5"], LR.ARCH_PROFILES["a6"]
    assert not a5["lnq"] and a5["slide_cost"] == 4.0 and not a5["merge_convert"] and not a5["fma_sign_variants"]
    assert a6["lnq"] and a6["merge_convert"] and a6["fma_sign_variants"] and a6["slide_ops_per_vintlv"] == 2
    assert not a6["simulated_here"] and a5["simulated_here"]


def test_issue_bound_prices_the_same_layout_differently_per_arch():
    """SLIDE on EXQ0 with a merging-less convert on A5; LNQ + MODE_MERGING + fused ops on A6."""
    m = dict(LR.LAYOUT_OPMIX[("dequant_widen", "mid_unpk8_eo_merge")])        # vor = 2, add = 8
    assert LR.issue_bound(m, "a5")["comp"] == 14 and LR.issue_bound(m, "a6")["comp"] == 12
    v = dict(LR.LAYOUT_OPMIX[("dequant_widen", "mid_unpk8_eo_vintlv_norm")])  # 2 vintlv
    assert LR.issue_bound(v, "a5")["compute"] == 8            # 2 slide ops x 4 cycles of EXQ0
    assert abs(LR.issue_bound(v, "a6")["compute"] - 4.8) < 1e-9  # 4 VINTLVv2 on the LNQ, 1.2 each
    r = dict(LR.LAYOUT_OPMIX[("roundtrip_residual", "mid_pair_dintlv_half")])  # 4 x (mul, sub) pairs
    assert LR.issue_bound(r, "a5")["fma"] == 0 and LR.issue_bound(r, "a6")["fma"] == 4
    # both archs: special-mode loads are one per cycle, an INTLV store costs slots
    assert LR.issue_bound(LR.LAYOUT_OPMIX[("dequant_widen", "in_linear_unpk4_scale_relayout")], "a5")["ldu"] == 8
    assert LR.issue_bound(LR.LAYOUT_OPMIX[("dequant_widen", "mid_unpk8_eo_intlv_store")], "a5")["st"] == 6.4


def test_every_op_mix_belongs_to_a_template_candidate_and_is_legal_on_its_archs():
    names = {(a, c[0]) for a in LR.LAYOUT_ARCHETYPES for c in LR.LAYOUT_ARCHETYPES[a]["candidates"]}
    assert set(LR.LAYOUT_OPMIX) <= names, sorted(set(LR.LAYOUT_OPMIX) - names)
    rows = LR.model_rows()
    legal_rows = sum(1 for (a, st) in LR.LAYOUT_OPMIX for arch in ("a5", "a6")
                     if st in [c[0] for c in LR.arch_candidates(a, arch)])
    assert len(rows) == legal_rows == 2 * len(LR.LAYOUT_OPMIX) - 3   # three A6-only spellings have no A5 row
    assert all(r["provenance"] == "model" and r["metric"] == "issue_bound" and r["family"] == "layout_model" for r in rows)
    assert not [r for r in rows if r["arch"] == "a5" and r["strategy"] in ("mid_merge2pk", "in_intlv_demux_merge")]


def test_the_issue_bound_reproduces_the_measured_a5_orderings(lrows):
    """arch-paths.md §4: the A5 bound orders the layouts as they measured, with measured / bound in a narrow band."""
    chk = {(c["context"], c["strategy"]): c for c in LR.model_vs_measured(lrows)}
    assert len(chk) == len(LR.MODEL_CHECK_A5) == 18
    pairs = [("fp8_to_f32_32x256", "mid_unpk8_eo_intlv_store", "in_linear_unpk4_scale_relayout"),
             ("fp8_to_f32_32x256", "mid_unpk8_eo_intlv_store", "mid_unpk8_eo_vintlv_norm"),
             ("fp8_to_f32_128x128", "mid_unpk8_eo_intlv_store", "in_linear_unpk4_scale_relayout"),
             ("fp8_to_bf16_128x128", "mid_unpk8_eo_merge", "in_linear_unpk4_scale_relayout"),
             ("fp8_to_f32_32768", "in_linear_unpk4_scale_relayout", "mid_unpk8_eo_intlv_store"),   # 5 special loads: linear wins
             ("fp8_to_bf16_16384", "in_linear_unpk4_pk_store", "mid_unpk8_eo_merge"),
             ("fp8_to_f16_16384", "in_linear_unpk4_pk_store", "mid_unpk8_eo_merge"),
             ("fp4_to_bf16_128x128", "mid_unpk8_pair_intlv_store", "in_linear_unpk4_scale_relayout")]
    for ctx, win, lose in pairs:
        a, b = chk[(ctx, win)], chk[(ctx, lose)]
        assert (a["measured"] < b["measured"]) == (a["bound"] < b["bound"]), (ctx, win, lose)
    for (ctx, st), c in chk.items():
        if st == "baseline_in_natural_vintlv_tree":
            assert c["ratio"] < 1                       # the documented miss: slide ops cost < 4 cycles there
        else:
            assert 1.0 <= c["ratio"] <= 1.8, (ctx, st, c["ratio"])
    # the proposal flips the one comparison the intermediate lost on A5 (INTLV store assumed at 1 slot on A6)
    assert chk[("fp8_to_f32_32768", "mid_unpk8_eo_intlv_store")]["a6"] < chk[("fp8_to_f32_32768", "in_linear_unpk4_scale_relayout")]["a6"]


def test_vselrv2_is_an_a6_only_move_priced_on_the_lnq():
    """Block-local gather: one LNQ op each on A6, refused on A5 (A6-only instruction)."""
    m = dict(LR.LAYOUT_OPMIX[("dequant_widen", "in_blockbcast_vselrv2")])
    assert m["vselrv2"] == 4 and m["ldu"] == 4
    a6 = LR.issue_bound(m, "a6")
    assert a6["slide"] == 4 and abs(a6["compute"] - 4.8) < 1e-9 and a6["bound"] == 4.8
    with pytest.raises(ValueError):
        LR.issue_bound(m, "a5")
    assert LR.ARCH_PROFILES["a6"]["vselrv2"] and not LR.ARCH_PROFILES["a5"]["vselrv2"]
    assert "in_blockbcast_vselrv2" in [c[0] for c in LR.arch_candidates("dequant_widen", "a6")]
    assert "in_blockbcast_vselrv2" not in [c[0] for c in LR.arch_candidates("dequant_widen", "a5")]
    lin = LR.issue_bound(LR.LAYOUT_OPMIX[("dequant_widen", "in_linear_unpk4_scale_relayout")], "a6")
    assert lin["bound"] == 8 and a6["bound"] < lin["bound"]      # the special-load bound moves to the LNQ


def test_arch_aware_enumerate_and_model_check_cli(capsys, monkeypatch):
    monkeypatch.setenv("LS_BOX", "")                # the model check needs this box's measured rows
    rc = LR.main(["--family", "layout_work", "--arch", "a6", "--enumerate", "quant_narrow"])
    out = capsys.readouterr().out
    assert rc == 0 and "mid_merge2pk" in out and "model, issue bound per 256: a5  8.0 | a6  4.0" not in out
    assert "in_intlv_demux_merge" in out and "issue bound per 256" in out and "profile a6" in out
    rc = LR.main(["--family", "layout_work", "--arch", "a5", "--enumerate", "quant_narrow"])
    out = capsys.readouterr().out
    assert rc == 0 and "mid_merge2pk" not in out and "in_intlv_demux_merge" not in out   # A6-only spellings
    rc = LR.main(["--family", "layout_work", "--arch", "a5", "--model-check"])
    out = capsys.readouterr().out
    assert rc == 0 and "bound A5" in out and "ratio" in out and "fp8_to_f32_32768" in out


def test_layout_search_incomplete_flag():
    cands = [dict(strategy="baseline_in_natural_vintlv_tree", U=1), dict(strategy="in_fullPART", U=1)]
    sides = LR.search_sides(cands)
    assert sides == {"baseline": 0, "in": 2, "out": 0, "mid": 0}
    assert LR.search_sides(cands + [dict(strategy="mid_pair_dintlv_half", U=1)])["mid"] == 1
    assert LR.search_sides(cands + [dict(strategy="out_eo_intlv_store", U=1)])["out"] == 1


@pytest.mark.parametrize("archetype", sorted(LR.LAYOUT_ARCHETYPES))
def test_layout_templates_always_contain_intermediates(archetype):
    t = LR.layout_template(archetype)
    kinds = [c["kind"] for c in t]
    assert "in" in kinds and kinds.count("mid") >= 1 and (kinds.count("mid") >= 2 or "out" in kinds), kinds
    assert len({c["strategy"] for c in t}) == len(t)


def test_layout_templates_and_measured_cells_name_the_same_layouts(lrows):
    names = set()
    for a in LR.LAYOUT_ARCHETYPES:
        names |= {LR.layout_key(c["strategy"]) for c in LR.layout_template(a)}
    measured = {LR.layout_key(r["strategy"]) for r in LR.valid(lrows) if r["family"] == LW}
    assert measured <= names, sorted(measured - names)          # every measured layout is a template candidate
    # every template candidate has a measured cell, or at least a priced op mix (model row)
    modelled = {LR.layout_key(r["strategy"]) for r in LR.valid(lrows) if r["family"] == "layout_model"}
    assert names <= measured | modelled, sorted(names - measured - modelled)
    assert LR.layout_key("in_blockbcast_vselrv2") in names - measured   # A6-only proposal, not measured anywhere


def test_layout_enumerate_cli(capsys, tmp_path):
    rc = LR.main(["--family", LW, "--arch", "a6", "--enumerate", "roundtrip_residual", "--json", str(tmp_path / "e.json")])
    out = capsys.readouterr().out
    assert rc == 0
    assert "mid_pair_dintlv_half" in out and "incomplete search" in out
    assert "unmeasured" in out and "measured " not in out.replace("unmeasured", "")   # nothing measured on a6 here
    assert json.loads((tmp_path / "e.json").read_text())["archetype"] == "roundtrip_residual"
    rc = LR.main(["--family", LW, "--arch", "a5", "--context", "a_problem_nobody_measured"])
    out = capsys.readouterr().out
    assert rc == 2 and "no measured working layout" in out and "--enumerate" in out


def test_fourth_pass_2026_11_26_refinements_are_not_new_layouts(lrows):
    """2026-11-26: the correctness-fixed pto-vmi cases were taken to their floors. The three wins are refinements of
    spellings that were already measured (scale table in one pass; table through an INTLV store), so the rows of those
    layouts carry the new value and the tally is unchanged. The 16-bit rows of 2026-11-24 (563) measured a kernel with
    the wrong lane order and are no longer valid results."""
    def cell(ctx, strategy):
        cands, _, _ = LR.estimate_measured(lrows, LW, "a5", context=ctx)
        return {c["strategy"]: c["estimate"] for c in cands}[strategy]
    assert cell("fp4_to_f32_128x128", "in_linear_unpk4_scale_relayout") == 573
    assert cell("f32_to_fp4_128x128", "in_natural_halves_2xpk4") == 1523
    assert cell("f32_to_nvfp4_128x128", "in_natural_halves_2xpk4") == 1569
    fin = {(r["kernel"], r["case_id"]): int(r["value"]) for r in LR.load_weights()
           if r["family"] == "kernel_final" and r["valid"] == "True" and r["strategy"] == "final_state_2026-11-26"}
    for key, value in {("quantKernel", "quantKernel.QuantTest.case1_fp16_fp16_128_128.final_state_2026-11-26u1"): 671,
                       ("DequantMXFp4Kernel", "DequantMXFp4Kernel.DequantMXFp4Test.case1_fp4_fp32_128x128.final_state_2026-11-26u1"): 573,
                       ("QuantFP32toMXFp4Kernel", "QuantFP32toMXFp4Kernel.QuantFP32toMXFp4Test.case0_fp32_fp4_128_128.final_state_2026-11-26u1"): 1523,
                       ("QuantFP32toNVFp4Kernel", "QuantFP32toNVFp4Kernel.QuantFP32toNVFp4Test.case0_fp32_fp4_nv_128_128.final_state_2026-11-26u1"): 1569}.items():
        assert fin[key] == value
    assert not [r for r in LR.load_weights() if r["family"] == "kernel_final" and r["value"] == "563" and r["valid"] == "True"]
    t = LR.layout_tally(lrows, "a5")
    assert f"{t['best']['mid']} of {t['compared']}" == "17 of 25"          # refinements did not invent problems


def test_mode_merging_costs_the_extra_select(lrows):
    """2026-11-26, compiler headers (CANN 9.1 / 9.2) and an A5 probe: MODE_MERGING is native only for the 7-argument
    convert on A6. Every other op is written in the header as the op into a temporary + one select - on A5 and on
    A6. Exception: vdup with a scalar is ONE instruction on A5 (measured). The estimator must carry the instruction."""
    P = LR.ARCH_PROFILES
    assert P["a5"]["merge_extra_ops"] == 1 and P["a6"]["merge_extra_ops"] == 1
    assert P["a5"]["vdup_merge_extra_ops"] == 0 and P["a6"]["vdup_merge_extra_ops"] == 1      # A6: assumed, not run here
    m = LR._mix(add=2, mul=2, vor=1)
    assert LR.issue_bound(dict(m, vdup_merge=2), "a5")["comp"] == 5          # two merged vdups add nothing on A5
    assert LR.issue_bound(dict(m, merge=2), "a5")["comp"] == 7               # two merged arithmetic ops: + 2
    assert LR.issue_bound(dict(m, vdup_merge=2), "a6")["comp"] == 6          # A6: no vor (merging convert), vdups + 2

    # bf16 -> fp4, stage 3 of QuantBf16toMXFp4Kernel, per 256 elements: the four NaN spellings of the same layout
    def bound(strategy, arch):
        return LR.issue_bound(LR.LAYOUT_OPMIX[("quant_narrow", strategy)], arch)["bound"]
    assert bound("in_pair_nanmerge_vdup", "a5") == 3 and bound("in_pair_nanmerge_vsel", "a5") == 4
    assert bound("in_pair_nanmerge_vdup", "a6") == 4 and bound("in_pair_nanmerge_vsel", "a6") == 4
    assert bound("in_pair_nanlane", "a5") == 6 and bound("in_pair_nanlane", "a6") == 5    # the cce/a6 twin's spelling
    assert bound("in_pair_nonan", "a5") == 3 and bound("in_pair_nonan", "a6") == 2

    # measured on A5: the spellings are filed as convert_pack rows (they are not working layouts)
    def cell(ctx, strategy):
        hit = [int(r["value"]) for r in lrows if r["family"] == "convert_pack" and r["context"] == ctx and r["strategy"] == strategy]
        assert len(hit) == 1, (ctx, strategy, hit)
        return hit[0]
    for ctx, vdups, vsel, nonan, table, both in (("real_kernel_bf16_to_fp4_128x128", 649, 649, 542, 633, 533),
                                                  ("real_kernel_bf16_to_fp4_128x256", 1156, 1156, 944, 1137, 936)):
        assert cell(ctx, "nanmerge_vdup") == vdups == cell(ctx, "nanmerge_vsel") == vsel     # the vdups merge is one instruction on A5
        assert cell(ctx, "nonan") == nonan                                           # -16.5 % / -18.3 %: the price of the reference's 0x7
        assert cell(ctx, "intlv16_table") == table                                   # one INTLV_B16 store instead of vintlv + 2 stores
        assert cell(ctx, "intlv16_table_no_nan") == both                                 # APPLIED: both changes, measured together
        assert both < table and both < nonan                                             # cheaper than either change alone
    assert cell("real_kernel_fp32_to_fp8_ceil_128x128", "intlv32_table") == 1214

    # the rows of the refined layout carry the new value (a refinement is not a new layout: hazard 26)
    for ctx, value in (("bf16_to_fp4_128x128", 533), ("bf16_to_fp4_128x256", 936), ("f32_to_fp8_ceil_128x128", 1214)):
        cands, _, _ = LR.estimate_measured(lrows, LW, "a5", context=ctx)
        assert {c["strategy"]: c["estimate"] for c in cands}["mid_pair_dintlv_half"] == value
    fin = {(r["kernel"], r["case_id"]): int(r["value"]) for r in lrows
           if r["family"] == "kernel_final" and r["strategy"] == "final_state_2026-11-26"}
    assert fin[("QuantBf16toMXFp4Kernel", "QuantBf16toMXFp4Kernel.QuantBf16toMXFp4Test.case0_bf16_fp4_128_128.final_state_2026-11-26u1")] == 533
    assert fin[("QuantFP32toMXFp8CeilKernel", "QuantFP32toMXFp8CeilKernel.QuantFP32toMXFp8CeilTest.case0_fp32_fp8_ceil_128_128.final_state_2026-11-26u1")] == 1214

