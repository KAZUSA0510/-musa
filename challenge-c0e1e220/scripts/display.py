"""Figures and narrative share the same numeric objects as the analysis ledger."""
import math


def draw(job,levels,pool,xs,summary,predictors,model,cfg,opt,out):
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from scipy.stats import probplot
    fonts={f.name for f in font_manager.fontManager.ttflist}
    cjk=[f for f in ["Noto Sans CJK SC","Microsoft YaHei","SimHei","WenQuanYi Zen Hei"] if f in fonts][:1]
    plt.rcParams.update({"font.family":["DejaVu Sans"]+cjk,"axes.spines.top":False,
        "axes.spines.right":False,"axes.edgecolor":"#91a3ae","text.color":"#163045",
        "axes.labelcolor":"#163045","xtick.color":"#415870","ytick.color":"#415870",
        "axes.titleweight":"bold","axes.titlelocation":"left","axes.titlepad":14,"font.size":10})
    colors=["#126D77","#4F68B1","#CB622B","#8C4887","#519640"]
    aliases=job.get("labels",{})
    def label(s):
        return aliases.get(s,s)
    def axis_name(f):
        unit=cfg[f].get("unit") or "?"
        return f"{label(f)} [{label(unit)}]"
    ylabel=axis_name(job["y"])
    fig,(ax,bx)=plt.subplots(1,2,figsize=(max(10.8,len(xs)*1.35+4),4.9),layout="constrained",
                             gridspec_kw={"width_ratios":[1.32,1]})
    for axis in (ax,bx):
        axis.grid(axis="y",color="#e0e8ec",linewidth=.7)
        axis.set_axisbelow(True)
    level=f"{(1-opt['alpha'])*100:g}%"
    rng=np.random.default_rng(opt["seed"])
    kind=job["kind"]
    if kind in ("regression","association"):
        x=np.array([r[predictors[0]] for r in pool[levels[0]]])
        y=xs[0]
        ax.scatter(x,y,s=19,alpha=.58,color=colors[0],linewidth=0)
        ax.set(xlabel=axis_name(predictors[0]),ylabel=ylabel,title=f"Observed pairs   ·   n = {len(x)}")
        if model is not None:
            fit,res,h,d=model
            idx=d>4/len(d)
            bx.scatter(fit,res,s=17,c=np.where(idx,colors[2],colors[1]),alpha=.68,linewidth=0)
            bx.axhline(0,ls="--",color="#617381")
            bx.set(xlabel="Fitted "+ylabel,ylabel="Residual "+ylabel,title="Residuals   ·   orange if Cook's D > 4/n")
        else:
            from scipy.stats import rankdata
            bx.scatter(rankdata(x),rankdata(y),s=19,alpha=.58,color=colors[1],linewidth=0)
            bx.set(title="Monotonicity check",xlabel="Predictor midrank",ylabel="Outcome midrank")
    elif kind=="describe" and len(xs)==1:
        ax.hist(xs[0],bins="auto",color=colors[0],edgecolor="white")
        ax.set(xlabel=ylabel,ylabel="Count",title=f"Distribution   ·   n = {len(xs[0])}")
        (q,v)=probplot(xs[0],fit=False)
        bx.scatter(q,v,s=14,color=colors[1])
        bx.set(title="Normal Q–Q",xlabel="Theoretical quantile",ylabel=ylabel)
    else:
        if kind=="paired":
            ax.plot([0,1],np.array(xs),lw=.7,color="#406477",alpha=.27)
        else:
            ax.boxplot(xs,positions=range(len(xs)),widths=.48,showfliers=False,
                       medianprops={"color":"#102638","linewidth":2})
        for i,(g,x) in enumerate(zip(levels,xs)):
            color=colors[i%len(colors)]
            xx=np.full(len(x),i) if kind=="paired" else i+rng.uniform(-.17,.17,len(x))
            ax.scatter(xx,x,s=13,alpha=.5,color=color,linewidth=0)
            z=summary[g]
            interval=z["mean_ci_t"]
            bx.errorbar(i,z["mean"],yerr=None if not interval else interval[1]-z["mean"],
                        marker="o",color=color,capsize=5,elinewidth=2.5,markersize=7)
        for axis in (ax,bx):
            axis.set_xticks(range(len(xs)))
            axis.set_xticklabels([f"{label(g)}\n(n={len(x)})" for g,x in zip(levels,xs)],
                                   rotation=25 if max(map(len,levels))>12 or len(xs)>4 else 0)
            axis.set_ylabel(ylabel)
            axis.set_xlim(-.55,len(xs)-.45)
        ax.set_title("Paired observations" if kind=="paired" else "Data and median   ·   1.5 IQR whiskers")
        bx.set_title(f"Group means   ·   marginal {level} t intervals")
        if kind=="paired":
            bx.set_xlabel("See paired difference interval for inference")
    fig.savefig(out/"figure.png",dpi=175,facecolor="white",bbox_inches="tight")
    plt.close(fig)
    return "figure.png"


def fmt(x):
    if x is None:
        return "无法估计"
    if isinstance(x,(list,tuple)):
        return "["+", ".join(fmt(v) for v in x)+"]"
    if isinstance(x,str):
        return x
    return f"{x:.6g}"


def ptext(p):
    return "< 1e-300（数值下溢）" if p==0 else fmt(p)


def meaning(z,units):
    p=z["primary"]
    scale=z["unit"] or "单位待确认"
    job=z["job"]
    y=job["y"]
    e=p["estimate"]
    way="正" if e>0 else "负"
    if p["effect"]=="mean difference":
        left,right=z["levels"]
        if not e:
            return f"两组 {y} 的样本均值相同。"
        return f"{left} 的 {y} 平均比 {right} {'高' if e>0 else '低'} {fmt(abs(e))} {scale}。"
    if p["effect"]=="Cliff delta":
        left,right=z["levels"]
        return f"各组随机抽取一条，{left} 的 {y} 高于 {right} 的经验概率减去反向概率为 {fmt(e)}，相等记零。"
    if p["effect"].startswith("sample eta2"):
        return f"在这些样本中，组间平方和占 {y} 总平方和的 {100*e:.2f}%。该比例描述原始观测的离散程度分解。"
    if p["method"]=="Kruskal-Wallis":
        return "比较各组秩分布，校正后的秩效应接近零时可能出现负估计。"
    if job["kind"]=="association":
        k="线性" if p["method"]=="Pearson" else "单调"
        return f"样本中 {job['x']} 与 {y} 的{k}关联方向为{way}。" if e else f"样本{k}相关系数为零。"
    if "term" in p:
        t=p["term"]
        return f"在观测范围内，固定其他模型项，{t} 每增加 1 {units[t]}，预测平均 {y} 改变 {fmt(e)} {scale}。"
    return ""


def report(a,out):
    opt=a["options"]
    level=f"{100*(1-opt['alpha']):g}%"
    qa=a["quality"]
    db=a["database"]
    lines=[f"# {a['case_id']} · 统计复核", "",
        f"原始表 {a['source']['file']} 共 {qa['raw_n']} 行，按 {qa['policy']} 规则排除 {qa['excluded_n']} 行，"
        f"保留 {qa['kept_n']} 行。原始相同行超额 {qa['raw_duplicate_excess']}，选定字段相同超额 {qa['same_value_excess']}，"
        f"主键冲突 {len(qa['conflicting_keys'])} 组。数据库核对状态为 {db['status']}。详见 quality.json 与 changes.csv。",
        "",f"双侧检验采用 α = {opt['alpha']}。预设主问题整体按 Holm 校正，每项内的所有两两比较另成一族。"
        f"下列 {level} 区间为单项区间，不能用来判定校正后的显著性。均值区间估计总体均值，不能据此预测单个观测。",""]
    if a["issues"]:
        lines+=["**未解决事项**  "+" / ".join(a["issues"]),""]
    for name,z in a["jobs"].items():
        job=z["job"]
        lines+=[f"## {name} · {job.get('question',job['y'])}",""]
        if "flow" not in z:
            lines+=[str(z.get("error")),""]
            continue
        n=z["flow"]["analysis_n"]
        u=z["unit"] or "单位待核实"
        f=z["flow"]
        lines += [f"结局为 {job['y']}（{u}）。候选 {f['eligible']} 行，纳入 {f['used_rows']} 行，"
                  f"有效分析单位 {n}。{job.get('justification','请结合任务确认目标与方法。')}","",
                  "|组别|有效 n|缺失或无效|均值 ± 样本 SD|均值区间|中位数 [Q1, Q3]|标记数|Shapiro p|",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for g,s in z["summary"].items():
            vals=[g,s["n"],f["by_level"][g]["missing"],f"{fmt(s.get('mean'))} ± {fmt(s.get('sd'))}",
                  fmt(s.get("mean_ci_t")),f"{fmt(s.get('median'))} {fmt([s.get('q1'),s.get('q3')])}",
                  s["iqr_flag_n"],fmt(s.get("normality",{}).get("p"))]
            lines.append("|"+"|".join(str(x).replace("|",r"\|") for x in vals)+"|")
        lines.append("")
        if "blocked" in z:
            lines+=["暂停推断。"+" / ".join(z["blocked"]),""]
        if "primary" in z:
            p=z["primary"]
            df=p.get("df")
            diag=z["diagnostics"]
            if "levene_median" in diag:
                lines+=[f"Levene（中位数中心）的 p 为 {fmt(diag['levene_median'].get('p'))}。",""]
            if "difference" in diag:
                lines+=[f"配对差值 Shapiro p 为 {fmt(diag['difference']['normality'].get('p'))}。",""]
            if "r_squared" in z:
                lines+=[f"R² = {fmt(z['r_squared'])}，调整 R² = {fmt(z['adjusted_r_squared'])}。"
                        f"Cook 距离超过 4/n 的记录数为 {diag['cooks_n']}。",""]
            direction=(" − ".join(z["levels"]) if len(z["levels"])==2 else
                       ("组间总体差异" if job["kind"]=="groups" else str(job.get("x"))))
            effect_units=u if p["effect"]=="mean difference" else ""
            if "term" in p:
                direction=p["term"]+"（其余预测变量固定）"
                effect_units=f"{u}/({a['units'][p['term']]})"
            names={"conditional slope":"回归斜率","linear correlation":"线性相关系数",
                   "rank correlation":"秩相关系数","sample eta2 (unweighted observations)":"样本 η²",
                   "mean difference":"均值差","Cliff delta":"Cliff δ","eta2_H (H-k+1)/(N-k)":"秩效应 η²H"}
            lines+=[f"**{meaning(z,a['units'])}**","",
                    f"{p['method']}，{direction} 的{names.get(p['effect'],p['effect'])}为 {fmt(p['estimate'])}{(' '+effect_units) if effect_units else ''}，"
                    f"{level} CI {fmt(p['ci'])}。{p['statistic_name']} = {fmt(p['statistic'])}，"
                    f"自由度 {fmt(df) if df is not None else '不适用'}，原始 p {ptext(p['p'])}，"
                    f"Holm p {ptext(p['p_holm'])}。",""]
            if p["reject_holm"]:
                interp="在所述假设下，校正后有反对零假设的统计证据。"
            else:
                interp="校正后证据不足，不能据此认定相等或无效。"
            if p["method"] in ("Kruskal-Wallis","Mann-Whitney U"):
                interp+="秩检验反映分布或排序差异，形状不同时不能简化为中位数差。"
            if len(z["levels"])>2:
                interp+="总体检验不能定位具体组对。"
            threshold=job.get("threshold")
            if threshold is not None and p["ci"] is not None:
                lo,hi=p["ci"]
                relation="全高于" if lo>threshold else ("全低于" if hi<threshold else "覆盖")
                interp+=f"单项区间{relation}预设有向阈值 {threshold}。"
            else:
                interp+="缺少可比的实际意义阈值或区间，无法仅凭 p 判断应用价值。"
            lines+=[interp,""]
            for k,title in [("hedges_g","Hedges g"),("cohen_dz","配对 dz")]:
                if k in p:
                    limits=p[k+"_interval"]
                    lines+=[f"{title} = {fmt(p[k])}，{level} 重抽样区间 {fmt(limits['ci'])}，"
                            f"有效重抽 {limits['valid']}/{limits['draws']} 次。",""]
            if any("ci_bonferroni" in v for v in z.get("pairwise",[])):
                lines += [f"以下同时区间用 Bonferroni 控制本组全部两两比较的族错误率。Holm 逐步校正的判断可能与该区间的跨零情况不同。",""]
            for v in z.get("pairwise",[]):
                pair_unit=(" "+u) if v["effect"]=="mean difference" else ""
                simultaneous=f"，{level} 同时 CI {fmt(v['ci_bonferroni'])}" if "ci_bonferroni" in v else ""
                lines.append(f"- {v['left']} − {v['right']}，{v['method']}，{names.get(v['effect'],v['effect'])} {fmt(v['estimate'])}{pair_unit}，"
                             f"CI {fmt(v['ci'])}{simultaneous}，原始 p {ptext(v['p'])}，Holm p {ptext(v['p_holm'])}。")
            s=z["sensitivity"]
            lines+=["",f"补充分析采用 {s['method']}，原始 p {ptext(s['p'])}。"
                    "更改假设或估计目标时不以较小的 p 替代主检验。"]
            for key,t in z.get("perturbations",{}).items():
                lines.append(f"- {key} 省去 {len(t['omitted_rows'])} 行，重算效应 {fmt(t.get('primary',{}).get('estimate'))}，"
                    f"未校正 p {fmt(t.get('primary',{}).get('p'))}。")
            if z.get("max_mean_influence"):
                v=z["max_mean_influence"]
                lines.append(f"- 逐一暂去单行，组均值变化最大的观测来自 {v['group']} 组原始记录 {v['row']}。"
                    f"去掉该行后，该组均值改变 {fmt(v['change'])} {u}。此诊断不改变主样本。")
        lines+=[""]+["- "+note for note in z["warnings"]]
        if z.get("figure"):
            lines+=["",f"![{name}]({z['path']}/figure.png)"]
        lines+=["",f"[完整统计]({z['path']}/statistics.json) · [样本归属]({z['path']}/membership.csv)",""]
    lines+=["独立性、抽样代表性和混杂需回到研究设计核查。观察到的关系不能直接解释为干预的因果效果。"
            "区间的置信水平描述同一抽样与构造程序长期覆盖参数的比例。详见 plan.json 和 analysis.json。"]
    (out/"report.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
