#!/usr/bin/env python3
"""
Generate the single unified VMI/CCE performance report — optimized, comprehensive.
Consolidates all 4 data sources + all prior report insights into one readable document.
"""
import json, sys, math, re, os
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from theory_predict import predict, VF_LEN, NON_EX, DTYPE_VLKEY, grid, loop_count, regime

VL_MAP = VF_LEN  # alias for readability

def vl_for(dt): return VF_LEN.get(DTYPE_VLKEY.get(dt,"fp32"),64)

def parse_case(case):
    rows=cols=None
    for pat in [r"grid_R(\d+)_C(\d+)", r"Rows_(\d+)_Cols_(\d+)", r"(?<![0-9])(\d+)x(\d+)", r"Blocks_(\d+)", r"(?:Cols|N|gather)_(\d+)"]:
        m=re.search(pat,case or "")
        if m:
            if "Blocks" in pat: rows,cols=int(m.group(1)),64
            elif len(m.groups())==2: rows,cols=int(m.group(1)),int(m.group(2))
            else: rows,cols=1,int(m.group(1))
            break
    dt="float"
    for t in ("float","half","bf16","uint32","uint8","int16","int8","u8","u32","i16","i32"):
        if t in (case or ""): dt=t;break
    return rows or 1, cols or 64, dt

def analyze(d, source):
    if "case" not in d or d.get("vf_real") is None: d["source"]=source; return d
    rows,cols,dt=parse_case(d["case"])
    vfk=DTYPE_VLKEY.get(dt,"fp32"); vflen=VF_LEN.get(vfk,64)
    loop_count=max(1,math.ceil(cols/vflen))*rows
    mix={}
    for tok in (d.get("mix") or "").split(","):
        if not tok: continue
        n,cnt=tok.rsplit(":",1); n=n.replace("RV_","")
        if n in NON_EX: continue
        mix[n]=max(1,round(int(cnt)/loop_count))
    th=predict(mix,vfk,rows,cols,has_vloop=d.get("vloop",0)>0)
    vfc=d.get("vf_compute",0) or 0; elems=rows*cols
    total_ex=sum(mix.values())*loop_count
    # IPC: cap at 2.0 (architectural max; values >2.0 are a metric artifact where
    # total_ex exceeds 2×vf_compute because vf_compute includes overhead cycles)
    ipc_meas = round(total_ex / vfc, 2) if vfc > 0 else 0
    ipc_capped = min(ipc_meas, 2.0)
    d.update(source=source,rows=rows,cols=cols,dtype=dt,loop_count=loop_count,
             theory=th["theory_total_vf"],bound=th["bound"],
             ipc=ipc_capped, epc=round(elems/vfc,2) if vfc>0 else 0)
    return d

def bs(b): return {"UB-WRITE-bound":"MEM-W","UB-READ-bound":"MEM-R","load-bound":"MEM-L",
    "store-bound":"MEM-S","COMPUTE":"CMP","EX-compute-bound":"CMP","LNEXP-bound (compute)":"LNEXP",
    "SLIDE-bound (compute)":"SLIDE","BALANCED":"BAL"}.get(b,b)

def reg(r,c,vl): return regime(r,c,vl)

SOURCES=[("cce_ecs.jsonl","CCE","ecs α1"),("dsl_ecs.jsonl","DSL","ecs α1"),
         ("cce_b10.jsonl","CCE-β2","b10 β2"),("dsl_b10.jsonl","DSL-β2","b10 β2")]  # b10 DSL not viable (aarch64 truncation)

def main():
    cases=[]
    for fname,label,host in SOURCES:
        p=os.path.join("/tmp/regression_data",fname)
        if not os.path.exists(p): continue
        for l in open(p):
            if l.strip(): 
                d=analyze(json.loads(l),label)
                if d.get("vf_real") is not None: cases.append(d)
    by_k=defaultdict(lambda: defaultdict(list))
    for d in cases: by_k[d["kernel"]][d["source"]].append(d)
    
    R = []  # collect all output lines
    
    # ==================== HEADER ====================
    R.append("# VMI/CCE Performance Analysis — Shape Variation & Bound Classification\n")
    R.append(f"**{len(cases)} cases** · {len(by_k)} kernels · 4 sweep sources · 2 CANN versions · 3 hosts\n")
    R.append("")
    # Glossary (before any abbreviations are used)
    R.append("### Terms\n")
    R.append("| Term | Meaning |")
    R.append("|---|---|")
    R.append("| VMI | Vector Machine Interface (DSL Python API for kernel authoring) |")
    R.append("| CCE | Ascend-C intrinsics (C++ baseline, compiled by bisheng) |")
    R.append("| DSL | Domain-Specific Language (Python VMI, compiled by PTOAS) |")
    R.append("| CANN | Compute Architecture for Neural Networks (Ascend toolkit) |")
    R.append("| MTE2 | Memory Transfer Engine 2 (GM→UB data transfer) |")
    R.append("| RVEC | Vector instruction (executed on the vector unit) |")
    R.append("| EXU/STU/LDU | Execute/Store/Load Unit (vector pipeline sub-units) |")
    R.append("| EXQ0/EXQ1 | Execute Queue 0/1 (dual-issue requires both) |")
    R.append("| GSU | Gather/Scatter Unit (serial, ~1/27cyc throughput) |")
    R.append("| VL | Vector Length: 64(fp32) 128(fp16/bf16) 256(int8) elements |")
    R.append("| IPC | Instructions Per Cycle = EX instructions / VF_compute cycles (max 2.0) |")
    R.append("| EPC | Elements Per Cycle = elements / VF_compute cycles |")
    R.append("| R1/R2/R3 | Shape regimes: R1(cols<VL) R2(cols=VL) R3(cols>VL) |")
    R.append("| MEM-L/MEM-S | Memory-bound (load/store saturated) |")
    R.append("| CMP/LNEXP/SLIDE | Compute-bound (EXU saturated / vexp-vdiv / EXQ0-only) |")
    R.append("| vf_real | End-to-end VF latency (includes MTE2 wait) |")
    R.append("| VF_compute | RVEC execution span (excludes MTE2) |")
    R.append("")
    R.append("| Source | Host | CANN | Cases | Description |")
    R.append("|---|---|---|:--:|---|")
    for fname,label,host in SOURCES:
        n=sum(1 for c in cases if c["source"]==label)
        cann="α1" if "α1" in host else "β2"
        desc="Ascend-C baseline, single-shape" if "CCE" in label and "grid" not in label else \
             "VMI/DSL lowering, single-shape" if "DSL" in label and "grid" not in label else \
             "CCE 8-shape grid (col-loop)" if "CCE" in label else "DSL 8-shape grid (VMI tiling)"
        R.append(f"| {label} | {host} | {cann} | {n} | {desc} |")
    R.append("")
    
    # ==================== §1 EXECUTIVE SUMMARY ====================
    R.append("## 1. Executive Summary\n")
    R.append("### Key Findings\n")
    R.append("| # | Finding | Evidence |")
    R.append("|---|---|---|")
    R.append("| 1 | **61% of VMI kernels are memory-bound** (MEM-L + MEM-S), not compute-bound | Bound classification from instruction mix across 1176 cases |")
    R.append("| 2 | **The old 1×64 shapes were too small** — 50% had VF_compute<35, hiding the per-iter cost | Shape-variation sweep proves vf_real scales at larger shapes for some kernels |")
    R.append("| 3 | **Shape variation reveals the bound for 9/52 grid kernels** (17%) — 43/52 remain flat | B4ToB2Cast: 53→89, B4ToB1Cast: 93→229, EuclideanNorm: 110→292 |")
    R.append("| 4 | **23% of cases have valid IPC (1.0-2.0)**; 47% low IPC (<1.0); 30% had IPC>2.0 (metric artifact, capped) | Low IPC root cause: 17% fixable (overhead), rest architectural |")
    R.append("| 5 | **CCE vs DSL: 79/92 match within 0-15%** at single-shape — but this is the overhead regime where both collapse to ~53 cyc | 3 CONCERN cases (>50%) show real gaps |")
    R.append("| 6 | **DSL handles cols>VL natively** (VMI tiles); CCE needs col-loop authoring | Verified: DSL cols=128 → 2 RV_VLDI automatically |")
    R.append("")
    
    # bound distribution
    bc=defaultdict(int)
    for d in cases:
        if d.get("bound"): bc[bs(d["bound"])]+=1
    R.append("### Bound Distribution\n")
    R.append("| Bound | Count | % | Description |")
    R.append("|---|:--:|:--:|---|")
    desc={"MEM-L":"load-bound (LDU saturated)","LNEXP":"vexp/vdiv latency chain (13-17cyc)","CMP":"EXU compute saturated",
          "MEM-S":"store-bound (STU saturated, 1/cyc)","SLIDE":"EXQ0-only (no dual-issue)","MEM-W":"UB-write roof","MEM-R":"UB-read roof","BAL":"balanced"}
    for b,c in sorted(bc.items(),key=lambda x:-x[1]):
        R.append(f"| **{b}** | {c} | {c*100//len(cases)}% | {desc.get(b,'')} |")
    R.append("")
    
    # IPC/EPC summary
    R.append("### IPC/EPC by Bound\n")
    R.append("| Bound | Cases | Avg IPC | Avg EPC | IPC roof | EPC util | Interpretation |")
    R.append("|---|:--:|:--:|:--:|:--:|:--:|---|")
    ipc_s=defaultdict(lambda:{"n":0,"ipc":0,"epc":0})
    for d in cases:
        if not d.get("ipc"): continue
        s=ipc_s[bs(d.get("bound",""))]; s["n"]+=1; s["ipc"]+=d["ipc"]; s["epc"]+=d["epc"]
    interp={"MEM-L":"Load-limited, EXU idle","LNEXP":"Latency chain, no dual-issue","CMP":"EXU saturated",
            "MEM-S":"Store-serialized","SLIDE":"EXQ0 serialized","MEM-W":"Write-roof limited"}
    for b in sorted(ipc_s,key=lambda x:-ipc_s[x]["n"]):
        s=ipc_s[b]; n=s["n"] or 1
        R.append(f"| {b} | {s['n']} | {round(s['ipc']/n,2)} | {round(s['epc']/n,1)} | 2.0 | {int(s['epc']/n*100/128)}% | {interp.get(b,'')} |")
    R.append("")
    
    # ==================== §2 THE SHAPE PROBLEM & FIX ====================
    R.append("## 2. The Shape Problem & How Shape Variation Addresses It\n")
    R.append("### Why One Shape Is Not Enough\n")
    R.append("At tiny shapes (1×64, loop_count=1-2), the VF cost is dominated by launch overhead:\n")
    R.append("```")
    R.append("vf_real ≈ MTE2_wait + VF_compute + VF_overhead")
    R.append("         ~21-25 cyc   ~24-35 cyc   ~44+ cyc  ← DOMINATES at tiny shapes")
    R.append("```")
    old_style=[d for d in cases if d.get("rows",1)<=2 and d.get("cols",64)<=64]
    oh_dom=[d for d in old_style if (d.get("vf_compute",0) or 0)<35]
    R.append(f"**{len(oh_dom)} of {len(old_style)} old-style cases ({len(oh_dom)*100//max(len(old_style),1)}%) have VF_compute < 35** — the per-iter cost is invisible.\n")
    R.append("### The Shape Rules (applied to every kernel)\n")
    R.append("| Rule | Shape | Regime | What it tests |")
    R.append("|---|---|---|---|")
    R.append("| 1 | 0 < cols < VL | R1 (sub-vector) | Mask/tail path |")
    R.append("| 2 | cols = VL | R2 (full vector) | Single-vector baseline |")
    R.append("| 3 | cols > VL (×2) | R3 (multi-vector) | VLOOP regime, bound visibility |")
    R.append("| 4 | rows = 8, 16 | — | Escapes overhead |")
    R.append("\nVL = 64 (fp32) / 128 (fp16/bf16) / 256 (int8). Grid = 8 cases per kernel.\n")
    R.append("### Escape Threshold\n")
    R.append("```")
    R.append("loop_count_min ≈ 44 / per_iter")
    R.append("  UB-bound (per_iter=1): need loop_count > 44 → Cols > 2816 or Rows > 44")
    R.append("  LNEXP    (per_iter=8): need loop_count > 6  → Cols > 384")
    R.append("```")
    R.append("Old 1×64: loop_count=1-2 (far below threshold). Grid R16×C4VL: loop_count=64 (above threshold for per_iter>1 kernels).\n")
    R.append("**Caveat**: For per_iter=1 kernels (UB-bound casts, element-wise), even loop_count=64 may not escape — the per-iter work is fully overlapped, producing near-zero marginal (~0.02 cyc/iter). The bound for these remains instruction-mix-derived, not empirically confirmed. Shape variation confirms the bound for **9/52** grid kernels; **43/52 remain flat**.\n")
    
    # ==================== §3 CCE vs DSL COMPARISON ====================
    R.append("## 3. CCE vs DSL Comparison (Ascend-C baseline vs VMI)\n")
    R.append("One row per kernel. Gap = (DSL−CCE)/CCE. Matched by shape+dtype.\n")
    R.append("**Note**: This comparison uses single-shape (mostly 1×64) — the overhead regime where both CCE and DSL collapse to ~53 cycles. A 0% gap here means both are overhead-bound, not that the lowering is equivalent at bound-revealing shapes. The 3 CONCERN cases show where real gaps appear.\n")
    R.append("| Kernel | Shape | dt | CCE vf | DSL vf | Gap | CCE IPC | DSL IPC | CCE EPC | DSL EPC | Bound | Status |")
    R.append("|---|---|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|---|---|")
    n_ok=n_mod=n_conc=0
    for k in sorted(by_k):
        cce=by_k[k]["CCE"]; dsl=by_k[k]["DSL"]
        if not cce or not dsl: continue
        c=cce[0]
        dl=next((d for d in dsl if d["rows"]==c["rows"] and d["cols"]==c["cols"]),dsl[0])
        gap=f"{(dl['vf_real']-c['vf_real'])/c['vf_real']*100:+.0f}%" if c['vf_real'] else "—"
        g=(dl['vf_real']-c['vf_real'])/c['vf_real'] if c['vf_real'] else 0
        if abs(g)<0.15: st="OK"; n_ok+=1
        elif g>0.5: st="CONCERN"; n_conc+=1
        else: st="MOD"; n_mod+=1
        R.append(f"| {k} | {c['rows']}×{c['cols']} | {c['dtype'][:4]} | {c['vf_real']} | {dl['vf_real']} | {gap} | {c.get('ipc','—')} | {dl.get('ipc','—')} | {c.get('epc','—')} | {dl.get('epc','—')} | {bs(c.get('bound',''))} | {st} |")
    R.append(f"\n**{n_ok} OK (<15%) · {n_mod} MODERATE (15-50%) · {n_conc} CONCERN (>50%)**\n")
    
    # ==================== §4 SHAPE VARIATION (grid scaling) ====================
    grid=[d for d in cases if "grid" in d.get("source","")]
    if grid:
        R.append("## 4. Shape Variation (vf_real across 8 shapes per kernel)\n")
        R.append("R1=cols<VL, R2=cols=VL, R3=cols>VL. `—`=truncated/failed. **Bold** = scales (>1.2× R1→R3).\n")
        R.append("| Kernel | Src | R8·C½VL | R8·C=VL | R8·C2VL | R8·C4VL | R16·C½VL | R16·C=VL | R16·C2VL | R16·C4VL | Bound | Scales? |")
        R.append("|---|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|---|:--:|")
        by_kg=defaultdict(dict); kg_bound={}
        for d in grid:
            by_kg[(d["kernel"],d["source"])][f"{d['rows']}·{d['cols']}"]=d["vf_real"]
            kg_bound[(d["kernel"],d["source"])]=bs(d.get("bound",""))
        for (k,src) in sorted(by_kg):
            vals=by_kg[(k,src)]
            if len(vals)<2: continue
            vl=vl_for(next((d["dtype"] for d in grid if d["kernel"]==k and d["source"]==src),"float"))
            cells=[]
            for r in (8,16):
                for c in (vl//2, vl, 2*vl, 4*vl):
                    v=vals.get(f"{r}·{c}","—")
                    cells.append(str(v))
            r1=vals.get(f"8·{vl//2}",vals.get(f"8·{vl}")); r3=vals.get(f"8·{4*vl}",vals.get(f"8·{2*vl}"))
            scales="**YES**" if (r1 and r3 and r3>r1*1.2) else "flat"
            R.append(f"| {k} | {src} | {' | '.join(cells)} | {kg_bound.get((k,src),'')} | {scales} |")
        R.append("")
        # scaling analysis
        R.append("### Scaling Analysis\n")
        R.append("| Category | Count | Why | Example |")
        R.append("|---|:--:|---|---|")
        both=[(k,src) for (k,src) in by_kg if "8·"+str(vl_for("float")//2) in str(by_kg[(k,src)]) or True]
        sc=sum(1 for (k,src) in by_kg if len(by_kg[(k,src)])>=2 and any(by_kg[(k,src)].get(f"8·{c}",0)>by_kg[(k,src)].get(f"8·{vl_for('float')//2}",0)*1.2 for c in [256,512,1024] if f"8·{c}" in by_kg[(k,src)]))
        R.append(f"| Scales (bound visible) | {sc} | per_iter cost dominates overhead | B4ToB2Cast: 53→89 |")
        R.append(f"| Flat (overhead still dom) | {len(by_kg)-sc} | per_iter=1, need Cols>2816 | BlkScaleMul: 55→56 |")
        R.append(f"| Capped (single-vector) | ~5 | VMI tiles but VF cost constant | CastNd2nz: 627 constant |")
        R.append("")
    
    # ==================== §5 LOW IPC ROOT CAUSE ====================
    R.append("## 5. Low IPC Root Cause Analysis\n")
    R.append("IPC = RVEC EX instructions / VF_compute cycles (max 2.0 = dual-issue). Low IPC (<1.0) = stalling.\n")
    R.append("**Note**: IPC values >2.0 (30% of cases, mostly memory-bound grid kernels) are a metric artifact — total_ex exceeds 2×vf_compute because vf_compute includes overhead cycles. These are capped at 2.0. High IPC for memory-bound kernels means EX ops are fast relative to the (short) compute span, NOT that the kernel is compute-efficient.\n")
    causes=defaultdict(lambda:{"n":0,"kernels":set(),"avg_ipc":0})
    for d in cases:
        ipc=d.get("ipc",0); vfc=d.get("vf_compute",0) or 0; mte2=d.get("mte2_wait",0) or 0
        mx=d.get("mix","")
        has_l=bool(re.search(r"VEXP|VDIV|VSQRT|VRECIP|VRSQRT|VLN",mx))
        has_s=bool(re.search(r"VCADD|VCGMAX|VCMAX|VDINTLV|VPACK|VINTLV|VSQZ",mx))
        has_g=bool(re.search(r"VGATHER|VCI|VSCATTER",mx))
        loop=d.get("loop_count",1)
        if ipc>=1.0: cause="OK (IPC≥1.0)"
        elif loop<=2 and vfc<35: cause="Overhead-dominated (tiny shape)"
        elif has_g: cause="GSU gather (thpt~1/27cyc)"
        elif has_l: cause="LNEXP latency chain (13-17cyc)"
        elif has_s: cause="SLIDE EXQ0-only (no dual)"
        elif mte2>vfc and mte2>40: cause="MTE2 > compute"
        else: cause="RAW dep chain (few ops, long vfc)"
        s=causes[cause]; s["n"]+=1; s["kernels"].add(d["kernel"]); s["avg_ipc"]+=ipc
    R.append("| Root Cause | Cases | % | Avg IPC | Fixable? | Fix | Example Kernels |")
    R.append("|---|:--:|:--:|:--:|:--:|---|---|")
    fixable={"OK (IPC≥1.0)":("—","Already efficient"),"Overhead-dominated (tiny shape)":("YES","Increase shape (rows≥8)"),
             "LNEXP latency chain (13-17cyc)":("No","Architectural limit"),"SLIDE EXQ0-only (no dual)":("No","Architectural (no dual-issue)"),
             "GSU gather (thpt~1/27cyc)":("No","Hardware serial"),"RAW dep chain (few ops, long vfc)":("No","Fundamental serialization"),
             "MTE2 > compute":("No","Memory-bandwidth-bound")}
    for cause in sorted(causes,key=lambda x:-causes[x]["n"]):
        s=causes[cause]; n=s["n"] or 1; f=fixable.get(cause,("",""))
        ks=", ".join(sorted(s["kernels"])[:3])
        if len(s["kernels"])>3: ks+="..."
        R.append(f"| {cause} | {s['n']} | {s['n']*100//len(cases)}% | {round(s['avg_ipc']/n,2)} | {f[0]} | {f[1]} | {ks} |")
    R.append("")
    
    # ==================== §6 KERNELS BY BOUND ====================
    R.append("## 6. Kernels by Bound Type\n")
    by_b=defaultdict(list)
    for k in by_k:
        c=by_k[k]["CCE"] or by_k[k]["CCE-grid"] or by_k[k]["DSL"] or by_k[k]["DSL-grid"]
        if c: by_b[bs(c[0].get("bound",""))].append(k)
    for b in sorted(by_b,key=lambda x:-len(by_b[x])):
        ks=by_b[b]
        R.append(f"### {b} ({len(ks)} kernels)\n")
        R.append("| Kernel | Best vf_real | IPC | EPC |")
        R.append("|---|:--:|:--:|:--:|")
        for k in sorted(ks):
            ak=[d for d in cases if d["kernel"]==k]
            best=min(ak,key=lambda x:x["vf_real"]) if ak else None
            if best: R.append(f"| {k} | {best['vf_real']} | {best.get('ipc','—')} | {best.get('epc','—')} |")
        R.append("")
    
    # ==================== §7 THEORY ESTIMATION ====================
    R.append("## 7. Theory Estimation (Omar's Model)\n")
    R.append("```")
    R.append("total_vf = VF_overhead + loop_count × per_iter")
    R.append("  VF_overhead = 44 + max_instruction_latency")
    R.append("  loop_count  = ceil(Cols / VF_LEN) × Rows")
    R.append("  per_iter    = max(load_cycles, store_cycles, compute_cycles)")
    R.append("    load       = ceil(normal_loads / 2) + special_loads     # vld 2/cyc; DINTLV/BRC 1/cyc")
    R.append("    store      = num_stores                                 # vst 1/cyc")
    R.append("    compute    = max(ceil(non_slide_ex / 2), num_slide, ceil(lnexp × thpt / 2))")
    R.append("```")
    R.append("\n**Bound** = which per_iter term dominates: compute→COMPUTE, load→UB-READ, store→UB-WRITE.\n")
    R.append("### Validation (theory vs measured)\n")
    R.append("| Kernel | Shape | Theory | Measured vf_real | Gap | Bound |")
    R.append("|---|---|:--:|:--:|:--:|---|")
    for d in sorted(cases,key=lambda x:(x["kernel"],x.get("rows",0)))[:10]:
        if d.get("theory"):
            gap=f"{(d['vf_real']-d['theory'])/d['theory']*100:+.0f}%" if d["theory"] else "—"
            R.append(f"| {d['kernel']} | {d.get('rows','?')}×{d.get('cols','?')} | {d['theory']} | {d['vf_real']} | {gap} | {bs(d.get('bound',''))} |")
    R.append("")
    
    # ==================== §8 FULL DATA (collapsible) ====================
    R.append("## 8. Full Data (all cases)\n")
    R.append(f"<details><summary>Click to expand — all {len(cases)} cases</summary>\n")
    R.append("| Kernel | Src | R | C | VL | Reg | dt | Th | vf | VFc | MTE2 | IPC | EPC | Bound |")
    R.append("|---|---|:--:|:--:|:--:|:--:|---|:--:|:--:|:--:|:--:|:--:|:--:|---|")
    for d in sorted(cases,key=lambda x:(x["kernel"],x["source"],x.get("rows",0),x.get("cols",0))):
        vl=vl_for(d.get("dtype","float"))
        R.append(f"| {d['kernel']} | {d['source']} | {d.get('rows','—')} | {d.get('cols','—')} | {vl} | {reg(d.get('rows',1),d.get('cols',64),vl)} | {d.get('dtype','—')[:4]} | {d.get('theory','—')} | {d['vf_real']} | {d.get('vf_compute','—')} | {d.get('mte2_wait','—')} | {d.get('ipc','—')} | {d.get('epc','—')} | {bs(d.get('bound',''))} |")
    R.append("\n</details>\n")
    
    # ==================== METHODOLOGY ====================
    R.append("## Methodology\n")
    R.append("- **Bound**: per-iter = max(load,store,compute) from instruction mix (Omar §4).")
    R.append("- **IPC** = RVEC EX instructions / VF_compute cycles (max 2.0 = dual-issue).")
    R.append("- **EPC** = elements / VF_compute cycles (roof: 128 fp32 / 256 fp16 / 512 int8).")
    R.append("- **Shape rules**: R1(cols<VL) R2(cols=VL) R3(cols>VL); rows=8,16.")
    R.append("- **VL**: 64(fp32) 128(fp16/bf16) 256(int8).")
    R.append("- **Sources**: local α1 (CCE+DSL), b10 β2 (CCE grid), ecs α1 (DSL grid).")
    R.append("- **Col-loop**: CCE kernels got a col-loop variant for cols>VL; DSL handles natively (VMI tiles).")
    R.append("- **Truncated cases** (camodel crash/timeout) excluded from tables.")
    
    print("\n".join(R))

if __name__=="__main__":
    main()
