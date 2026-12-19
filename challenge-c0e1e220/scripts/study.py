"""Inventory, run a declared plan, and check a case-specific result. See ../SKILL.md."""
import argparse
import csv
from collections import defaultdict
import json
import math
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import sys
import warnings
from audit import checked, clean, csvout, inventory, load, read, reconcile, save, sha

VERSION = "1.0.0"


def prepare(rows, job, cfg, out, alpha):
    kind=job["kind"]
    y=job["y"]
    predictors=job.get("x", [])
    if isinstance(predictors,str):
        predictors=[predictors]
    if len(set([y,*predictors]))!=1+len(predictors):
        raise ValueError("predictors and outcome must be distinct")
    if not {y,*predictors}.issubset(cfg):
        raise ValueError("declare all analysis measurements in numeric")
    cols=set(rows[0]) if rows else set()
    group=job.get("group")
    key=job.get("pair_id")
    independent=kind in ("groups","paired")
    if (group and group not in cols) or (independent and group not in cols) or (kind=="paired" and key not in cols):
        raise ValueError("check group / pair_id")
    if group==y or (kind=="paired" and key in (group,y)):
        raise ValueError("group, pair ID and outcome must be distinct")
    if not group and ("levels" in job or "bins" in job):
        raise ValueError("levels/bins require group")
    if kind in ("regression","association") and (not predictors or (kind=="association" and len(predictors)!=1)):
        raise ValueError("supply x, list the primary predictor first")
    if kind not in ("groups","paired","describe","association","regression"):
        raise ValueError("unknown design")
    if not independent and kind!="describe" and group:
        raise ValueError("for stratified analysis declare separate jobs with where")
    if not cols.issuperset(job.get("where",{})):
        raise KeyError("unknown filter column")
    bins=job.get("bins")
    if bins:
        cuts=bins["cuts"]
        if group not in cfg or len(bins["labels"])!=len(cuts)+1 or sorted(set(cuts))!=cuts:
            raise ValueError("use numeric group, sorted unique cuts and k+1 labels")
    def label(r):
        if not group:
            return "all"
        v=r[group]
        if v is None:
            return None
        if bins:
            i=int(np.searchsorted(cuts,v,side="left" if bins.get("right",True) else "right"))
            return str(bins["labels"][i])
        return str(v)
    def selected(r):
        return all(r[f] in (v if isinstance(v,list) else [v]) for f,v in job.get("where",{}).items())
    subset=[r for r in rows if selected(r)]
    observed=list(dict.fromkeys(label(r) for r in subset if label(r) is not None))
    requested=job.get("levels",bins["labels"] if bins else observed)
    levels=[str(float(g)) if not bins and group in cfg else str(g) for g in requested]
    if not levels or len(set(levels))!=len(levels) or len(levels)>25:
        raise ValueError("check level count (1..25), filters and grouping variable")
    if (independent and len(levels)<2) or (kind=="paired" and len(levels)!=2):
        raise ValueError("check number of groups and independent vs paired design")
    counts={g:dict(eligible=0,missing=0,used=0) for g in levels}
    paired=defaultdict(dict)
    pool={g:[] for g in levels}
    log={}
    reasons=defaultdict(int)
    for r in rows:
        i=r["_audit_row"]
        g=label(r)
        line=log[i]=dict(row=i,group=g,pair_id=r.get(key),included=0,reason="",iqr_flag=0)
        if not selected(r):
            line["reason"]="outside_filter"
        elif g is None:
            line["reason"]="missing_group"
        elif g not in levels:
            line["reason"]="outside_levels"
        else:
            counts[g]["eligible"]+=1
            miss=[f for f in [y,*predictors]+([key] if kind=="paired" else []) if r[f] is None]
            if miss:
                counts[g]["missing"]+=1
                line["reason"]="missing_or_invalid:"+"|".join(miss)
            elif kind=="paired":
                if g in paired[r[key]]:
                    raise ValueError("multiple valid observations for pair × condition; resolve before pairing")
                paired[r[key]][g]=r
            else:
                pool[g].append(r)
    if kind=="paired":
        for d in paired.values():
            if len(d)==2:
                for g in levels:
                    pool[g].append(d[g])
            else:
                for r in d.values():
                    log[r["_audit_row"]]["reason"]="unpaired"
    arrays=[]
    summary={}
    flags=set()
    for g in levels:
        rs=pool[g]
        counts[g]["used"]=len(rs)
        v=np.array([r[y] for r in rs],float)
        arrays.append(v)
        summary[g]=inf.describe(v,alpha)
        if rs:
            lo,hi=summary[g]["fences"]
            for r in rs:
                i=r["_audit_row"]
                log[i]["included"]=1
                if not lo<=r[y]<=hi:
                    flags.add(i)
                    log[i]["iqr_flag"]=1
        summary[g]["iqr_flag_n"]=sum(r["_audit_row"] in flags for r in rs)
    for row in log.values():
        if row["reason"]:
            reasons[row["reason"]]+=1
    csvout(out/"membership.csv",list(log.values()))
    used=[r for g in levels for r in pool[g]]
    if used:
        csvout(out/"sample.csv",used)
    total=sum(v["eligible"] for v in counts.values())
    flow=dict(retained=len(rows), eligible=total,used_rows=len(used),by_level=counts,
              excluded_from_retained=dict(reasons), flagged_n=len(flags),
              analysis_n=len(used)//2 if kind=="paired" else len(used))
    if len(rows)!=len(used)+sum(reasons.values()):
        raise AssertionError("membership does not balance")
    return levels,pool,arrays,predictors,summary,flow,flags


def examine(rows,job,cfg,out,opt,qa):
    allowed={"id","question","kind","method","group","levels","y","where","bins","x","pair_id",
             "justification","independence","threshold","sensitivity","plot","labels"}
    if set(job)-allowed:
        raise ValueError(f"unknown job keys: {set(job)-allowed}")
    kind=job["kind"]
    y=job["y"]
    a=opt["alpha"]
    levels,pool,xs,predictors,summary,flow,flags=prepare(rows,job,cfg,out,a)
    mode=job.get("method",{"groups":"welch","paired":"paired","association":"spearman",
                           "regression":"hc3","describe":"describe"}[kind])
    ans=dict(job=job,method_requested=mode,levels=levels,summary=summary,flow=flow,
             unit=cfg[y].get("unit"),status="ok",warnings=[],path="jobs/"+job["id"])
    notes=ans["warnings"]
    blocks=[]
    if any(f in qa["unknown_units"] for f in [y,*predictors]):
        ans["status"]="partial"
        notes.append("有字段未给出单位，仅按原始同尺度读数解释，需核实单位与可比性。")
    if not job.get("independence") and kind!="describe":
        notes.append("独立性未经设计资料确认，推断仅在分析单位独立时成立。")
    if qa["conflicting_keys"] and qa["policy"]=="keep":
        blocks.append("unresolved key conflicts")
    if qa["repeated_key_excess"] and qa["policy"]=="keep" and kind!="describe":
        blocks.append("unresolved duplicate business keys")
    if any(not len(x) for x in xs):
        blocks.append("one or more empty levels")
    if flags:
        notes.append(f"{len(flags)} 条组内 1.5 IQR 围栏外观测保留。围栏只用于筛查。")
    if flow["excluded_from_retained"]:
        notes.append("逐分析使用完整观测。核对 membership.csv，若缺失与结局相关则可能有选择偏倚。")
    for g,c in flow["by_level"].items():
        if c["eligible"] and c["used"]/c["eligible"]<1-opt["max_loss"]:
            blocks.append(f"excess missing or unmatched in {g}; review max_loss")
    if job.get("independence") is False and kind!="describe":
        blocks.append("dependence unresolved, use a repeated or clustered analysis")
    if kind in ("groups","paired") and len(levels)>10:
        blocks.append("more than 10 groups; verify endpoint and planned comparisons")
    if kind=="paired" and all(len(x) for x in xs):
        ans["paired_difference"]=inf.describe(xs[0]-xs[1],a)
    if blocks:
        ans.update(status="partial",blocked=blocks)
    def evaluate(groups,options):
        vs=[np.array([r[y] for r in groups[g]],float) for g in levels]
        if kind in ("paired","groups"):
            return inf.groups(vs,levels,mode,options,kind=="paired")
        M=np.array([[r[k] for k in predictors] for r in groups[levels[0]]],float)
        if kind=="association":
            return inf.association(M[:,0],vs[0],mode,options)
        return inf.regression(M,vs[0],predictors,mode,options)
    model=None
    if not blocks and kind!="describe":
        try:
            res=evaluate(pool,opt)
            model=res.pop("_model",None)
            notes.extend(res.pop("warnings"))
            ans.update(res)
            if model is not None:
                csvout(out/"influence.csv",[dict(row=r["_audit_row"],fit=f,residual=e,leverage=h,cooks_d=d)
                   for r,f,e,h,d in zip(pool[levels[0]],*model)])
            primary=ans["primary"]
            if primary["ci"] is None:
                notes.append("区间不可估或有效重抽样不足，请报告原因。")
                ans["status"]="partial"
            if primary["p"]<a and ans["sensitivity"]["p"]>=a or primary["p"]>=a and ans["sensitivity"]["p"]<a:
                notes.append("主分析与补充检验的未校正判断不同。两者目标或假设不同，不能择优替换。")
        except (ArithmeticError,ValueError,IndexError,np.linalg.LinAlgError) as e:
            ans.update(status="partial", blocked=[str(e)])
    if "primary" in ans and job.get("sensitivity",True):
        if kind=="groups":
            impact=[]
            for g in levels:
                mu=summary[g]["mean"]
                for row in pool[g]:
                    change=(mu-row[y])/(len(pool[g])-1)
                    impact.append(dict(group=g,row=row["_audit_row"],value=row[y],mean_without=mu+change,change=change))
            ans["max_mean_influence"]=max(impact,key=lambda v:abs(v["change"]))
            csvout(out/"leave_one_out.csv",impact)
        sets={"omit_IQR_flags":flags}
        if qa["same_value_excess"] and qa["policy"]=="keep" and kind!="paired":
            live={r["_audit_row"] for rs in pool.values() for r in rs}
            sets["one_per_equal_tuple"]={k for ids in qa["same_value_groups"]
                          for k in [ix for ix in ids if ix in live][1:]}
        for key,skip in sets.items():
            if not skip:
                continue
            if kind=="paired":
                skip={r["_audit_row"] for pair in zip(*pool.values()) if any(
                    v["_audit_row"] in skip for v in pair) for r in pair}
            sub={g:[r for r in rs if r["_audit_row"] not in skip] for g,rs in pool.items()}
            item=dict(omitted_rows=sorted(skip),n_by_group={g:len(rs) for g,rs in sub.items()})
            try:
                if min(map(len,sub.values()))<2:
                    raise ValueError("insufficient after omission")
                test=evaluate(sub,dict(opt,draws=min(1000,opt["draws"])))["primary"]
                item.update(primary=test,change=test["estimate"]-primary["estimate"],
                            raw_decision_changed=(test["p"]<a)!=(primary["p"]<a))
                if item["raw_decision_changed"]:
                    notes.append(f"{key} 时未校正判断发生变化，需报告敏感性。")
            except (ValueError,IndexError,ArithmeticError,np.linalg.LinAlgError) as e:
                item["unavailable"]=str(e)
            ans.setdefault("perturbations",{})[key]=item
    if job.get("plot",True) and all(len(v) for v in xs):
        try:
            from display import draw
            ans["figure"]=draw(job,levels,pool,xs,summary,predictors,model,cfg,opt,out)
        except Exception as e:
            notes.append(f"plot failed: {type(e).__name__}: {e}")
            ans["status"]="partial"
    return ans


def run(root, planfile, out):
    global inf,np
    if out.exists() and any(out.iterdir()):
        raise ValueError("use a new output directory to avoid stale evidence")
    out.mkdir(parents=True,exist_ok=True)
    plan=load(planfile)
    if set(plan)-{"source","dictionary","numeric","key","deduplicate","duplicate_fields","missing","dates",
                   "allowed","jobs","case_id","database","alpha","seed","draws","max_loss","source_refs"}:
        raise ValueError("unknown plan key(s), see references/plan.md")
    case=load(root/"case.json") if (root/"case.json").is_file() else {}
    cid=case.get("case_id",plan.get("case_id"))
    if cid is None or ("case_id" in plan and plan["case_id"]!=cid):
        raise ValueError("missing or inconsistent case_id")
    opt=dict(alpha=plan.get("alpha",.05),seed=plan.get("seed",20261),
             draws=plan.get("draws",2000),max_loss=plan.get("max_loss",.5))
    if not (0<opt["alpha"]<1 and 0<=opt["max_loss"]<=1 and 200<=opt["draws"]<=50000):
        raise ValueError("invalid alpha, max_loss or draws")
    a=dict(case_id=cid,status="partial",version=VERSION,options=opt, jobs={},issues=[],
           environment=dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version),
           database={"status":"not_requested"},source_refs=plan.get("source_refs",[]))
    save(out/"analysis.json",a)
    code=out/"code"
    code.mkdir()
    save(out/"plan.json",plan)
    for f in ("study.py","audit.py","inference.py","display.py","contract.py","compose.py","recheck.py"):
        shutil.copy2(Path(__file__).with_name(f),code/f)
    (out/"replay.txt").write_text("python code/study.py run plan.json ../replay --input /input\n"
        "Replace /input with the original input root. Use a fresh destination.\n",encoding="utf8")
    source=plan["source"]
    try:
        refs=[source["file"]]+plan.get("source_refs",[])
        if case:
            refs+=["case.json"]
        for name in dict.fromkeys(refs):
            p=checked(root,name)
            if not p.is_relative_to(root):
                raise ValueError("source outside input")
            target=out/"raw"/p.relative_to(root)
            target.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(p,target)
        cols,raw,src=read(root,source)
        if not raw:
            raise ValueError("no source rows")
        a["source"]=src
        if "sql" in src:
            (out/"source.sql").write_text(src["sql"],encoding="utf8")
        csvout(out/"raw_records.csv",raw,cols)
        rows,qa,cfg=clean(cols,raw,plan,out)
        a["quality"]=qa
        if not rows:
            raise ValueError("no retained observations")
        if not plan.get("dictionary"):
            a["issues"].append("dictionary not documented")
        if any(f["changes"].get("unmapped_unit") for f in qa["fields"].values()):
            a["issues"].append("unmapped units require review")
        if qa["conflicting_keys"]:
            a["issues"].append("conflicting business keys require review")
        if "database" in plan:
            db=plan["database"]
            try:
                path=checked(root,db["file"])
                copied=out/"raw"/path.relative_to(root)
                copied.parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(path,copied)
                a["database"]=reconcile(root,db,raw,cfg,out)
                if a["database"]["status"]!="matched":
                    a["issues"].append("source vs SQL mismatch; identify authoritative source")
            except Exception as e:
                a["database"]=dict(status="missing" if isinstance(e,FileNotFoundError) else "query_failed",
                                   error=str(e),requested=db)
                a["issues"].append("database reconciliation unavailable")
        save(out/"analysis.json",a)
        import numpy as np
        import scipy
        import inference as inf
        import importlib.metadata as md
        a["environment"].update(numpy=np.__version__,scipy=scipy.__version__)
        try:
            a["environment"]["matplotlib"]=md.version("matplotlib")
        except md.PackageNotFoundError:
            pass
        a["descriptive"]={k:inf.describe([r[k] for r in rows if r[k] is not None],opt["alpha"]) for k in cfg}
        flagged=[]
        for k,z in a["descriptive"].items():
            if not z["n"]:
                continue
            lo,hi=z["fences"]
            hits=[dict(row=r["_audit_row"],field=k,value=r[k],lower=lo,upper=hi)
                  for r in rows if r[k] is not None and not lo<=r[k]<=hi]
            z["iqr_flag_n"]=len(hits)
            flagged.extend(hits)
        csvout(out/"global_flags.csv",flagged,["row","field","value","lower","upper"])
        a["units"]={k:v.get("unit") for k,v in cfg.items()}
        table=[]
        for f,z in a["descriptive"].items():
            table.append(dict(variable=f,unit=a["units"][f],missing=len(rows)-z["n"],
                        **{k:z.get(k) for k in "n mean sd se min q1 median q3 max iqr skewness".split()}))
        if table:
            csvout(out/"descriptive.csv",table)
        for job in plan["jobs"]:
            name=job["id"]
            if not re.fullmatch("[a-zA-Z0-9_-]{1,60}",name) or name in a["jobs"]:
                raise ValueError(f"invalid/duplicate job id {name}")
            folder=out/"jobs"/name
            folder.mkdir(parents=True)
            with warnings.catch_warnings(record=True) as notes:
                warnings.simplefilter("once")
                try:
                    z=examine(rows,job,cfg,folder,opt,qa)
                    save(folder/"statistics.json",z)
                except Exception as e:
                    z=dict(job=job,status="failed",error=f"{type(e).__name__}: {e}")
            if notes:
                z["runtime_warnings"]=sorted({str(w.message) for w in notes})[:15]
            if any("Glyph" in w and "missing" in w for w in z.get("runtime_warnings",[])):
                z["status"]="partial"
                z.setdefault("warnings",[]).append("图中文字缺字，请配置 labels 和可用字体后重新渲染。")
            if z["status"]!="ok":
                a["issues"].append(f"{name}: {z['status']}")
            a["jobs"][name]=z
            save(out/"analysis.json",a)
        if not a["jobs"]:
            a["issues"].append("no planned analysis")
        family=[z for z in a["jobs"].values() if z["job"]["kind"]!="describe"]
        pvals=[z.get("primary",{}).get("p",1.) for z in family]
        for z,p in zip(family,inf.holm(pvals)):
            if "primary" in z:
                z["primary"].update(p_holm=p,reject_holm=p<opt["alpha"],family_n=len(family))
        for key,z in a["jobs"].items():
            save(out/"jobs"/key/"statistics.json",z)
        from display import report
        report(a,out)
        a["status"]="ok" if not a["issues"] else "partial"
    except Exception as e:
        a["issues"].append(type(e).__name__+": "+str(e))
        if "source" not in a:
            a["status"]="missing" if isinstance(e,FileNotFoundError) else "failed"
    save(out/"analysis.json",a)
    (out/"run.log").write_text("\n".join([f"{k} = {a[k]}" for k in
       ("version","case_id","environment","options","status","issues")]+[
       f"{k} {v['status']} {v.get('blocked', v.get('error',''))}" for k,v in a["jobs"].items()])+"\n",encoding="utf-8")
    save(out/"hashes.json",{p.relative_to(out).as_posix():sha(p) for p in sorted(out.rglob("*"))
                          if p.is_file() and "__pycache__" not in p.parts})
    print((out/"run.log").read_text(encoding="utf-8"))
    return int(a["status"]!="ok")*2


def main():
    p=argparse.ArgumentParser(description=__doc__)
    cmd=p.add_subparsers(dest="cmd",required=True)
    for name in ("inspect","run","check"):
        q=cmd.add_parser(name)
        q.add_argument("--input",type=Path,default=Path("/input"))
        if name=="run":
            q.add_argument("plan",type=Path)
        if name!="inspect":
            q.add_argument("out",type=Path)
        if name=="check":
            q.add_argument("--evidence",type=Path,help="directory containing analysis.json")
    ns=p.parse_args()
    root=ns.input.resolve()
    if ns.cmd=="inspect":
        inventory(root)
    elif ns.cmd=="run":
        return run(root,ns.plan,ns.out.resolve())
    else:
        from contract import verify
        return verify(root,ns.out,ns.evidence)


if __name__=="__main__":
    sys.exit(main())
