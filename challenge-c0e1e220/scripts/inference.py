"""Two-sided inference for continuous endpoints. Returned estimates are never rounded."""
from itertools import combinations
import numpy as np
from scipy import stats as st
from scipy.special import gammaln


def holm(ps):
    p = np.array(ps, float)
    if not np.all(np.isfinite(p) & (p>=0) & (p<=1)):
        raise ValueError("invalid p in family")
    ix = np.argsort(p)
    out = np.empty(len(ix))
    out[ix] = np.minimum(1, np.maximum.accumulate(p[ix] * np.arange(len(ix), 0, -1)))
    return out.tolist()


def ci(est, se, df, alpha):
    tail = st.t.isf(alpha/2, df)*se
    return [est-tail, est+tail]


def normal(x):
    if not 3 <= len(x) <= 5000 or np.ptp(x)==0:
        return dict(method="Shapiro-Wilk", reason="constant or n outside 3..5000")
    w,p = st.shapiro(x)
    return dict(method="Shapiro-Wilk", W=w, p=p)


def describe(x, alpha=.05):
    x = np.asarray(x, float)
    n = x.size
    if n == 0:
        return {"n":0}
    lo,q1,med,q3,hi = np.quantile(x, [0,.25,.5,.75,1])
    mean = x.mean()
    s = x.std(ddof=1) if n>1 else None
    sem = s/np.sqrt(n) if n>1 else None
    skew = st.skew(x,bias=False) if n>=3 and np.ptp(x) else None
    return dict(n=n, mean=mean, sd=s, se=sem, median=med, min=lo, q1=q1, q3=q3, max=hi,
                iqr=q3-q1, mad_unscaled=np.median(abs(x-med)), skewness=skew,
                mean_ci_t=ci(mean,sem,n-1,alpha) if n>1 and s>0 else None,
                fences=[q1-1.5*(q3-q1), q3+1.5*(q3-q1)], normality=normal(x))


def boot(xs, func, opt, joint=False):
    """Resample entire rows for joint arrays, within each stratum otherwise."""
    B, seed, alpha = opt["draws"], opt["seed"], opt["alpha"]
    rng = np.random.default_rng(seed)
    stats = []
    batch = max(1, min(128, 300000//sum(len(x) for x in xs)))
    for start in range(0,B,batch):
        size = min(batch,B-start)
        if joint:
            idx = rng.integers(len(xs[0]),size=(size,len(xs[0])))
            samples = [x[idx] for x in xs]
        else:
            samples = [rng.choice(x,size=(size,len(x))) for x in xs]
        with np.errstate(all="ignore"):
            stats.append(func(*samples))
    a = np.concatenate(stats)
    a = a[np.isfinite(a)]
    return dict(method="percentile bootstrap", resampling="rows" if joint else "within group",
                draws=B, seed=seed, valid=len(a), level=1-alpha,
                ci=np.quantile(a, [alpha/2, 1-alpha/2]).tolist() if len(a)>=.9*B else None)


def mean_pair(x,y,alpha=.05,paired=False,equal=False):
    a,b=len(x),len(y)
    diff=x.mean()-y.mean()
    if paired:
        diff=(x-y).mean()
        df=a-1
        sd=(x-y).std(ddof=1)
        se=sd/np.sqrt(a)
    else:
        vx,vy=x.var(ddof=1),y.var(ddof=1)
        sd=np.sqrt(((a-1)*vx+(b-1)*vy)/(a+b-2))
        r,s=vx/a,vy/b
        se=sd*np.sqrt(1/a+1/b) if equal else np.sqrt(r+s)
        df=a+b-2 if equal else (r+s)**2/(r*r/(a-1)+s*s/(b-1))
    if se<=0 or not np.isfinite(se):
        raise ValueError("zero or invalid standard error")
    t=diff/se
    ans=dict(method="paired t" if paired else ("Student t" if equal else "Welch t"),
             statistic=t, statistic_name="t", df=df, p=2*st.t.sf(abs(t),df),
             effect="mean difference", estimate=diff, se=se, ci=ci(diff,se,df,alpha))
    if paired:
        ans.update(cohen_dz=diff/sd)
    else:
        d=diff/sd
        nu=a+b-2
        J=np.exp(gammaln(nu/2)-.5*np.log(nu/2)-gammaln((nu-1)/2))
        ans.update(cohen_d=d, hedges_g=J*d, pooled_sd=sd)
    return ans


def standardized(x,y,paired=False):
    if paired:
        return (x-y).mean(axis=-1)/(x-y).std(axis=-1,ddof=1)
    a,b=x.shape[-1],y.shape[-1]
    nu=a+b-2
    sd=np.sqrt(((a-1)*x.var(axis=-1,ddof=1)+(b-1)*y.var(axis=-1,ddof=1))/nu)
    J=np.exp(gammaln(nu/2)-.5*np.log(nu/2)-gammaln((nu-1)/2))
    return J*(x.mean(axis=-1)-y.mean(axis=-1))/sd


def delta(x,y):
    """Cliff's delta using midranks, vectorized over bootstrap draws."""
    n=x.shape[-1]
    ranks=st.rankdata(np.concatenate([x,y],axis=-1),axis=-1)
    return 2*(ranks[...,:n].sum(axis=-1)-n*(n+1)/2)/(n*y.shape[-1])-1


def rank_pair(x,y,opt):
    ties=len(np.unique(np.r_[x,y]))<len(x)+len(y)
    method="exact" if min(len(x),len(y))<=8 and not ties else "asymptotic"
    u,p=st.mannwhitneyu(x,y,alternative="two-sided",method=method)
    interval=boot([x,y],delta,opt)
    return dict(method="Mann-Whitney U", computation=method, ties=ties, statistic=u,
                statistic_name="U", df=None, p=p, effect="Cliff delta", estimate=delta(x,y),
                ci=interval["ci"], bootstrap=interval, median_difference=np.median(x)-np.median(y))


def eta(*xs):
    ns=np.array([x.shape[-1] for x in xs])
    means=np.stack([x.mean(axis=-1) for x in xs],axis=-1)
    grand=(means*ns).sum(axis=-1)/ns.sum()
    between=(((means-grand[...,None])**2)*ns).sum(axis=-1)
    within=sum(x.var(axis=-1)*x.shape[-1] for x in xs)
    return between/(between+within)


def rank_eta(*xs):
    """(H-k+1)/(N-k) with the Kruskal-Wallis tie correction built into rank variance."""
    ns=np.array([x.shape[-1] for x in xs])
    ranked=st.rankdata(np.concatenate(xs,axis=-1),axis=-1)
    e=eta(*np.split(ranked,ns.cumsum()[:-1],axis=-1))
    return ((ns.sum()-1)*e-len(xs)+1)/(ns.sum()-len(xs))


def omnibus(xs,method,opt):
    n=np.array([len(x) for x in xs])
    N=n.sum()
    k=len(xs)
    if method=="rank":
        h,p=st.kruskal(*xs)
        interval=boot(xs,rank_eta,opt)
        return dict(method="Kruskal-Wallis", statistic=h, statistic_name="H", df=k-1, p=p,
                    effect="eta2_H (H-k+1)/(N-k)", estimate=(h-k+1)/(N-k), epsilon2_R=h/(N-1),
                    ci=interval["ci"], bootstrap=interval)
    m=np.array([x.mean() for x in xs])
    v=np.array([x.var(ddof=1) for x in xs])
    if method=="classic":
        f,p=st.f_oneway(*xs)
        df2=N-k
    else:
        weights=n/v
        W=weights.sum()
        b=(((1-weights/W)**2)/(n-1)).sum()/(k*k-1)
        f=(weights*(m-weights@m/W)**2).sum()/((k-1)*(1+2*(k-2)*b))
        df2=1/(3*b)
        p=st.f.sf(f,k-1,df2)
    interval=boot(xs,eta,opt)
    ssb=n@(m-n@m/N)**2
    ssw=(n-1)@v
    mse=ssw/(N-k)
    return dict(method="one-way ANOVA" if method=="classic" else "Welch ANOVA",
                statistic=f, statistic_name="F", df=[k-1,df2], p=p,
                effect="sample eta2 (unweighted observations)", estimate=eta(*xs),
                ci=interval["ci"], bootstrap=interval, SS_between=ssb, SS_within=ssw,
                descriptive_omega2=(ssb-(k-1)*mse)/(ssb+ssw+mse))


def groups(xs,labels,method,opt,paired=False):
    a=opt["alpha"]
    notes=[]
    diag={"normality":{k:normal(x) for k,x in zip(labels,xs)}}
    if min(map(len,xs))<2:
        raise ValueError("group with fewer than two observations")
    if paired:
        if method not in ("welch","paired") or len(xs)!=2:
            raise ValueError("paired design requires two matching groups and paired t")
        d=xs[0]-xs[1]
        diag["difference"]=describe(d,a)
        if np.ptp(d)==0:
            raise ValueError("zero variance of paired differences")
        if normal(d).get("p",1)<a or len(d)<8:
            notes.append("差值分布或小样本使 t 近似存疑。检查配对图与符号检验，后者针对非零差值方向。")
        nz=d[d!=0]
        sens=st.binomtest(int((nz>0).sum()),len(nz))
        primary=mean_pair(*xs,a,paired=True)
        primary["cohen_dz_interval"]=boot(xs,lambda x,y: standardized(x,y,True),opt,joint=True)
        return dict(diagnostics=diag, primary=primary, warnings=notes,
                    sensitivity=dict(method="exact sign", p=sens.pvalue, positive=int((d>0).sum()),
                                     nonzero=len(nz),median_difference=np.median(d)))
    if method not in ("welch","classic","rank"):
        raise ValueError("use welch, classic or rank")
    if any(np.ptp(x)==0 for x in xs):
        raise ValueError("constant group, inspect raw data and resolution before inference")
    centered=[abs(x-np.median(x)) for x in xs]
    if any(np.ptp(x)>0 for x in centered):
        w,p=st.levene(*xs,center="median")
        diag["levene_median"]=dict(statistic=w,df=[len(xs)-1,sum(map(len,xs))-len(xs)],p=p)
        if p<a:
            notes.append("中位数中心的 Levene 检验提示异方差。等方差推断需谨慎，秩差也可能来自离散程度差异。")
    else:
        diag["levene_median"]=dict(reason="absolute residuals have no within-group variation")
        notes.append("绝对残差无组内变异，无法检验方差齐性。")
    small=min(map(len,xs))<10
    if small:
        notes.append("小样本下诊断功效有限，t 近似、渐近秩检验与百分位区间均需谨慎。")
    if any(normal(x).get("p",1)<a for x in xs):
        notes.append("至少一组 Shapiro–Wilk 提示偏离正态。检查尾部与影响点，保留预定目标并对照稳健分析。")
    if method=="rank" and min(map(len,xs))<5:
        notes.append("极小组的秩渐近 p 不可靠，优先精确检验或可交换条件下置换。")
    def pair(x,y):
        if method=="rank":
            return rank_pair(x,y,opt)
        result=mean_pair(x,y,a,equal=method=="classic")
        result["hedges_g_interval"]=boot([x,y],standardized,opt)
        return result
    if len(xs)==2:
        primary=pair(*xs)
        alt=mean_pair(*xs,a) if method=="rank" else rank_pair(*xs,opt)
        return dict(primary=primary, diagnostics=diag, sensitivity=alt, warnings=notes)
    primary=omnibus(xs,method,opt)
    alt=omnibus(xs,"rank" if method=="welch" else "welch",opt)
    pairs=[]
    for i,j in combinations(range(len(xs)),2):
        z=pair(xs[i],xs[j])
        pairs.append(dict(left=labels[i],right=labels[j],n=[len(xs[i]),len(xs[j])],**z))
    for z,p in zip(pairs,holm([z["p"] for z in pairs])):
        z["p_holm"]=p
        z["reject_holm"]=p<a
        if method!="rank":
            z["ci_bonferroni"]=ci(z["estimate"],z["se"],z["df"],a/len(pairs))
    return dict(primary=primary,diagnostics=diag, pairwise=pairs, pair_family="all unordered pairs of this endpoint",
                sensitivity=alt,warnings=notes)


def rho(x,y):
    a,b=st.rankdata(x,axis=-1),st.rankdata(y,axis=-1)
    a=a-a.mean(axis=-1,keepdims=True)
    b=b-b.mean(axis=-1,keepdims=True)
    return (a*b).sum(axis=-1)/np.sqrt((a*a).sum(axis=-1)*(b*b).sum(axis=-1))


def association(x,y,method,opt):
    n=len(x)
    if n<4 or not np.ptp(x) or not np.ptp(y):
        raise ValueError("correlation requires n >= 4 and two nonconstant variables")
    if method not in ("spearman","pearson"):
        raise ValueError("association method must be pearson or spearman")
    a=opt["alpha"]
    r,p=st.pearsonr(x,y)
    if abs(r)>=1:
        rci=None
    else:
        rci=np.tanh(np.arctanh(r)+np.array([-1,1])*st.norm.isf(a/2)/np.sqrt(n-3)).tolist()
    pearson=dict(method="Pearson",statistic=r,statistic_name="r",df=n-2,p=p,
                 effect="linear correlation",estimate=r, ci=rci, ci_method="Fisher z")
    rs,ps=st.spearmanr(x,y)
    boot_ci=boot([x,y],rho,opt,joint=True)
    spearman=dict(method="Spearman",statistic=rs,statistic_name="rho",df=None,p=ps,
                  effect="rank correlation",estimate=rs,ci=boot_ci["ci"],bootstrap=boot_ci,
                  p_method="asymptotic, midranks")
    notes=["检查散点图的非线性、离群和分层混杂。相关需要独立观测，线性相关的区间依赖二元正态近似。"]
    if n<500:
        rng=np.random.default_rng(opt["seed"])
        xx,yy=st.rankdata(x),st.rankdata(y)
        xx-=xx.mean()
        yy-=yy.mean()
        h=0
        for i in range(0,opt["draws"],128):
            draws=min(opt["draws"]-i,128)
            z=np.array([rng.permutation(yy) for _ in range(draws)])
            h+=int((abs(z@xx)>=abs(xx@yy)-1e-10).sum())
        spearman.update(p_asymptotic=ps,p=(1+h)/(1+opt["draws"]),
                        p_method="two-sided random permutation |rho|, +1",draws=opt["draws"])
        notes.append("置换检验要求零假设下可交换，最小 p 为 1/(B+1)。另存渐近 p。")
    first,second=(pearson,spearman) if method=="pearson" else (spearman,pearson)
    return dict(primary=first, sensitivity=second, diagnostics={"x":normal(x),"y":normal(y)}, warnings=notes)


def regression(X,y,names,method,opt):
    if method not in ("hc3","ols"):
        raise ValueError("use hc3 or ols")
    A=np.column_stack((np.ones(len(y)),X))
    n,k=A.shape
    df=n-k
    if df<2 or np.linalg.matrix_rank(A)<k or np.ptp(y)==0:
        raise ValueError("insufficient df, singular design, or constant outcome")
    inv=np.linalg.pinv(A)
    b=inv@y
    residual=y-A@b
    h=(A*inv.T).sum(axis=1)
    mse=residual@residual/df
    if np.max(h)>1-1e-9 or mse<=np.finfo(float).eps*np.var(y):
        raise ValueError("unit leverage or near-perfect fit")
    se0=np.sqrt(mse*(inv*inv).sum(axis=1))
    se3=np.sqrt(((inv*(residual/(1-h)))**2).sum(axis=1))
    ss=(y-y.mean())@(y-y.mean())
    r2=1-residual@residual/ss
    cook=(residual**2/(k*mse))*h/(1-h)**2
    Z=(X-X.mean(axis=0))/X.std(axis=0)
    diag=dict(residual_normality=normal(residual), leverage_max=h.max(),
              cooks_d_max=cook.max(), cooks_threshold=4/n, cooks_n=int((cook>4/n).sum()),
              condition_number_standardized=np.linalg.cond(Z), residual_df=df)
    e2=residual**2
    if np.ptp(e2)>0:
        lm=n*(1-((e2-A@(inv@e2))**2).sum()/((e2-e2.mean())**2).sum())
        diag["koenker_bp"]=dict(statistic=max(0,lm),df=k-1,p=st.chi2.sf(max(0,lm),k-1))
    def table(se,kind):
        rows=[]
        for name, est, s in zip(["intercept",*names],b,se):
            if s<=0:
                raise ValueError("nonpositive standard error")
            t=est/s
            rows.append(dict(method=kind,term=name,statistic_name="t",statistic=t,df=df,p=2*st.t.sf(abs(t),df),
                             effect="conditional slope" if name!="intercept" else "intercept",
                             estimate=est,se=s,ci=ci(est,s,df,opt["alpha"])))
        return rows
    t3,t0=table(se3,"OLS HC3"),table(se0,"OLS classical")
    main,alt=(t3,t0) if method=="hc3" else (t0,t3)
    return dict(primary=main[1],coefficients=main, sensitivity=alt[1], alternative_coefficients=alt,
                diagnostics=diag, r_squared=r2, adjusted_r_squared=1-(1-r2)*(n-1)/df, rmse=np.sqrt(mse),
                warnings=["首个自变量为预设目标，其余系数探索性。HC3 只处理异方差，仍需检查线性、独立性、影响点与混杂。"],
                _model=(y-residual,residual,h,cook))
