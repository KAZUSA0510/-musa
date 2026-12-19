"""Independent cross-checks using saved samples, standard statistics and alternate library calls."""
import csv
import math
from pathlib import Path
import statistics
import sys
from audit import load


def crosscheck(root):
    from scipy import stats
    import numpy as np
    a=load(root/"analysis.json")
    alpha=a["options"]["alpha"]
    errors=[]
    checks=[]
    def same(key,value,ref):
        checks.append(key)
        if not math.isclose(value,ref,rel_tol=2e-8,abs_tol=1e-11 if not key.endswith("/p") else 1e-290):
            errors.append(f"{key}: {value} != {ref}")
    with (root/"clean.csv").open(encoding="utf-8",newline="") as f:
        clean={r["_audit_row"]:r for r in csv.DictReader(f)}
    for name,z in a["jobs"].items():
        if "flow" not in z or not z["flow"]["used_rows"]:
            continue
        d=root/"jobs"/name
        with (d/"membership.csv").open(encoding="utf8",newline="") as f:
            tags={r["row"]:r for r in csv.DictReader(f)}
        with (d/"sample.csv").open(encoding="utf8",newline="") as f:
            rows=list(csv.DictReader(f))
        y=z["job"]["y"]
        by={k:[] for k in z["levels"]}
        for r in rows:
            key=r["_audit_row"]
            if clean[key]!=r or tags[key]["included"]!="1":
                errors.append(name+" record mismatch "+key)
            by[tags[key]["group"]].append(float(r[y]))
        for k,vs in by.items():
            if not vs:
                continue
            s=z["summary"][k]
            same(f"{name}/{k}/n",s["n"],len(vs))
            same(f"{name}/{k}/mean",s["mean"],statistics.mean(vs))
            same(f"{name}/{k}/median",s["median"],statistics.median(vs))
            if len(vs)>1:
                same(f"{name}/{k}/sd",s["sd"],statistics.stdev(vs))
        def pair(label,p,x,y):
            if p["method"]=="Mann-Whitney U":
                u=stats.mannwhitneyu(x,y,alternative="two-sided",method=p["computation"])
                same(label+"/delta",p["estimate"],2*u.statistic/(len(x)*len(y))-1)
                same(label+"/p",p["p"],u.pvalue)
                return
            t=(stats.ttest_rel(x,y) if p["method"]=="paired t" else
               stats.ttest_ind(x,y,equal_var=p["method"]=="Student t"))
            same(label+"/estimate",p["estimate"],statistics.mean(x)-statistics.mean(y))
            same(label+"/t",p["statistic"],t.statistic)
            same(label+"/p",p["p"],t.pvalue)
            if hasattr(t,"confidence_interval"):
                l,h=t.confidence_interval(confidence_level=1-alpha)
                same(label+"/lo",p["ci"][0],l)
                same(label+"/hi",p["ci"][1],h)
                same(label+"/df",p["df"],t.df)
        if "primary" not in z:
            continue
        p=z["primary"]
        kind=z["job"]["kind"]
        if kind in ("groups","paired"):
            if len(by)==2:
                pair(name,p,*by.values())
            else:
                if p["method"]=="Kruskal-Wallis":
                    same(name+"/H",p["statistic"],stats.kruskal(*by.values()).statistic)
                else:
                    allvals=sum(by.values(),[])
                    avg=statistics.mean(allvals)
                    tot=sum((v-avg)**2 for v in allvals)
                    explained=sum(len(v)*(statistics.mean(v)-avg)**2 for v in by.values())
                    same(name+"/eta2",p["estimate"],explained/tot)
                    if p["method"]=="Welch ANOVA":
                        try:
                            ref=stats.f_oneway(*by.values(),equal_var=False)
                        except TypeError:
                            ref=None
                        if ref:
                            same(name+"/F",p["statistic"],ref.statistic)
                            same(name+"/p",p["p"],ref.pvalue)
                    else:
                        same(name+"/F",p["statistic"],explained/(len(by)-1)*(len(allvals)-len(by))/(tot-explained))
                for u in z["pairwise"]:
                    pair(name+"/"+u["left"]+"-"+u["right"],u,by[u["left"]],by[u["right"]])
        elif kind in ("association","regression"):
            names=z["job"]["x"]
            names=[names] if isinstance(names,str) else names
            X=np.array([[float(r[k]) for k in names] for r in rows])
            Y=np.array([float(r[y]) for r in rows])
            if kind=="association":
                x=X[:,0]
                if p["method"]=="Spearman":
                    x,Y=stats.rankdata(x),stats.rankdata(Y)
                same(name+"/correlation",p["estimate"],np.corrcoef(x,Y)[0,1])
            else:
                A=np.column_stack((np.ones(len(Y)),X))
                b=np.linalg.lstsq(A,Y,rcond=None)[0]
                for key,val in enumerate(b):
                    same(name+"/beta"+str(key),z["coefficients"][key]["estimate"],val)
                same(name+"/R2",z["r_squared"],1-np.var(Y-A@b)/np.var(Y))
    print("Sample-level scalar comparisons:",len(checks),"mismatches:",len(errors))
    for s in errors:
        print("ERROR",s)
    return errors


if __name__=="__main__":
    sys.exit(2 if crosscheck(Path(sys.argv[1])) else 0)
