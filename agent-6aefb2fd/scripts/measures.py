"""Statistics with explicit denominators. Missing values must be None, never sentinel numbers."""
import math
from statistics import stdev, median
from itertools import combinations
from cleaning import buckets
from sources import quantile, numeric


def values(rows, field):
    data = [(r["_rid"], numeric(r[field])) for r in rows if r[field] is not None]
    return [i for i, v in data], [v for i, v in data]


def describe(xs):
    n = len(xs)
    return dict(n=n, sum=math.fsum(xs) if n else None, mean=math.fsum(xs)/n if n else None,
                sd=stdev(xs) if n > 1 else None, min=min(xs, default=None),
                q1=quantile(xs, .25), median=quantile(xs, .50), q3=quantile(xs, .75),
                max=max(xs, default=None))


def summary(rows, field, by=(), unit="", ci=False):
    """A t interval is opt-in, conditional on independent sampling and a suitable mean model."""
    if not rows:
        raise ValueError("empty analysis population")
    results = []
    for group, rs in buckets(rows, by):
        ids, xs = values(rs, field)
        n = len(xs)
        d = describe(xs)
        bounds = [None, None]
        if ci and n >= 2:
            from scipy.stats import t
            half = float(t.ppf(.975, n-1)) * d["sd"] / math.sqrt(n)
            bounds = [d["mean"]-half, d["mean"]+half]
        results.append(dict(group=group, field=field, unit=unit, total=len(rs), missing=len(rs)-n,
                            **d, ci95_low=bounds[0], ci95_high=bounds[1], rids=ids))
    if all(len(r["group"]) == 1 and all(isinstance(x,(float,int)) or x is None
               for x in r["group"].values()) for r in results):
        results.sort(key=lambda r: tuple(math.inf if x is None else x for x in r["group"].values()))
    return results


def holm(ps):
    if any(p is None or not 0 <= p <= 1 for p in ps):
        raise ValueError("invalid p-value in family")
    adj = [None] * len(ps)
    last = 0
    for j, i in enumerate(sorted(range(len(ps)), key=ps.__getitem__)):
        last = max(last, min(1., (len(ps)-j) * ps[i]))
        adj[i] = last
    return adj


def finite(x):
    return float(x) if math.isfinite(x) else None


def compare(rows, field, by, *, design):
    """Independent group means, Welch t pairs and Welch ANOVA, all planned pairs in one family."""
    if not design or not by:
        raise ValueError("state the design and grouping variable")
    from scipy import stats
    groups, xs, diagnostics = [], [], []
    for g, rs in buckets(rows, by):
        if None in g.values():
            raise ValueError("missing group: specify and log an analysis subset")
        ids, vals = values(rs, field)
        n = len(vals)
        if n < 2 or min(vals) == max(vals):
            raise ValueError(f"{g}: too few observations or constant, report descriptives")
        groups.append(g)
        xs.append(vals)
        diagnostics.append(dict(group=g, rids=ids, n=n, missing=len(rs)-n,
                                shapiro_p=finite(stats.shapiro(vals).pvalue) if 3 <= n <= 5000 else None))
    k = len(groups)
    if k < 2:
        raise ValueError("need at least two groups")
    means = [math.fsum(x)/len(x) for x in xs]
    var = [stdev(x)**2 / len(x) for x in xs]
    weights = [1/v for v in var]
    W = math.fsum(weights)
    grand = math.fsum(m*w for m, w in zip(means, weights))/W
    h = math.fsum((1-w/W)**2/(len(x)-1) for x, w in zip(xs, weights))/(k*k-1)
    F = math.fsum(w*(m-grand)**2 for w, m in zip(weights, means))/(k-1)/(1+2*(k-2)*h)
    df2 = 1/(3*h)
    pairs = []
    for i, j in combinations(range(k), 2):
        v, w = var[i], var[j]
        df = (v+w)**2/(v*v/(len(xs[i])-1)+w*w/(len(xs[j])-1))
        diff, se = means[i]-means[j], math.sqrt(v+w)
        t = diff/se
        half = float(stats.t.ppf(.975, df))*se
        pairs.append(dict(a=groups[i], b=groups[j], mean_a_minus_b=diff, t=t, df=df,
                          p=finite(2*stats.t.sf(abs(t), df)), ci95_unadjusted=[diff-half, diff+half]))
    for p, adj in zip(pairs, holm([v["p"] for v in pairs])):
        p["p_holm"] = adj
    spread = [abs(y-m) for x in xs for m in [median(x)] for y in x]
    lev = None if min(spread) == max(spread) else finite(stats.levene(*xs, center="median").pvalue)
    return dict(method="Welch ANOVA and two-sided Welch t, Holm across all pairs for this endpoint",
                design=design, field=field, groups=diagnostics, levene_median_p=lev,
                omnibus=dict(F=F, df1=k-1, df2=df2, p=finite(stats.f.sf(F, k-1, df2))), pairs=pairs)


def association(rows, x, y, method="pearson", *, design):
    from scipy import stats
    if method not in ("pearson", "spearman") or not design:
        raise ValueError("specify pearson/spearman and design")
    data = [(r["_rid"], numeric(r[x]), numeric(r[y])) for r in rows if r[x] is not None and r[y] is not None]
    n = len(data)
    if n < 3:
        raise ValueError("fewer than 3 complete pairs")
    ids, a, b = zip(*data)
    if min(a) == max(a) or min(b) == max(b):
        raise ValueError("constant input: undefined correlation")
    fn = stats.pearsonr if method == "pearson" else stats.spearmanr
    r, p = fn(a, b)
    if not math.isfinite(r) or not math.isfinite(p):
        raise ValueError("undefined correlation/test")
    result = dict(x=x, y=y, n=n, excluded=len(rows)-n, rids=list(ids), method=method, design=design,
                  coefficient=float(r), p_two_sided=float(p),
                  p_method="Pearson null beta" if method == "pearson" else "asymptotic, check small n and ties")
    if method == "pearson" and n > 3 and abs(r) < 1:
        z, h = math.atanh(r), 1.959963984540054/math.sqrt(n-3)
        result["fisher_ci95"] = [math.tanh(z-h), math.tanh(z+h)]
    return result
