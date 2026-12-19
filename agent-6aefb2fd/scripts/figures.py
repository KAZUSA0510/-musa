"""Render source-linked summaries and observation-level scatter, no network."""
from html import escape
import math
import random
from sources import save, table, dump


def label(g):
    return " / ".join("(missing)" if v is None else str(v) for v in g.values()) or "All"


def axis(name, unit):
    return f"{name} ({unit})" if unit else name


def mpl():
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt, font_manager
    names = {f.name for f in font_manager.fontManager.ttflist}
    matplotlib.rcParams.update({"font.family": [n for n in ("DejaVu Sans", "Noto Sans CJK SC",
                                "WenQuanYi Zen Hei", "Microsoft YaHei", "SimHei") if n in names],
                                "axes.spines.top": False, "axes.spines.right": False,
                                "axes.spines.left": False, "axes.edgecolor": "#bbcbcf",
                                "axes.labelcolor": "#143450", "text.color": "#143450",
                                "font.size": 10, "svg.fonttype": "none", "svg.hashsalt": "analysis"})
    return plt


def export(plt, fig, dest):
    import warnings
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("error", message="Glyph .* missing.*")
            fig.savefig(dest, dpi=180, bbox_inches="tight", facecolor="white", pad_inches=.22)
    finally:
        plt.close(fig)


def dotplot(folder, name, stats, rows, *, title=None, xlabel=None, fmt="auto"):
    """Horizontal dot plot with raw observations, no interpolation or SD/SE ambiguity."""
    if not stats or not any(d["n"] for d in stats):
        raise ValueError("no observations to plot")
    k = stats[0]["field"]
    unit = stats[0]["unit"]
    lookup = {r["_rid"]: r[k] for r in rows}
    data, dots = [], []
    title = title or f"{k} by group"
    xlabel = xlabel or k
    if unit and unit.casefold() not in xlabel.casefold().split() and f"({unit})" not in xlabel and f"({unit}," not in xlabel:
        xlabel = axis(xlabel, unit)
    rng = random.Random(37)
    for j, d in enumerate(stats):
        xs = [lookup[i] for i in d["rids"]]
        if len(xs) != d["n"] or (xs and not math.isclose(math.fsum(xs)/len(xs), d["mean"], abs_tol=1e-12)):
            raise ValueError("stats and plotted observations disagree")
        group = label(d["group"])
        data.append(dict(index=j, label=group, **{a: b for a, b in d.items() if a != "rids"}))
        dots.extend(dict(index=j, group=group, rid=i, value=lookup[i], jitter=rng.uniform(-.21,.21))
                    for i in d["rids"])
    if len({d["label"] for d in data}) != len(data):
        raise ValueError("ambiguous group labels, create unique display labels")
    table(folder / (name + "_points.csv"), dots)
    table(folder / (name + "_marks.csv"), data)
    ci = any(d["ci95_low"] is not None for d in data)
    caption = "Dots: observations     Diamond: mean" + ("     Line: 95% t CI (n >= 2)" if ci else "")
    labels = [d["label"] + f'   (n={d["n"]})' for d in data]
    if fmt == "auto":
        try:
            import matplotlib
            fmt = "png"
        except ImportError:
            fmt = "svg"
    if fmt not in {"png", "svg"}:
        raise ValueError("choose png or svg")
    dest = folder / f"{name}.{fmt}"
    if fmt == "svg":
        svg(dest, title, xlabel, labels, data, dots, caption)
    else:
        plt = mpl()
        fig, ax = plt.subplots(figsize=(8.6, 1.9+.68*len(data)), layout="constrained")
        ax.scatter([d["value"] for d in dots], [d["index"]+d["jitter"] for d in dots],
                   color="#007c83", alpha=.34, s=19, linewidths=0)
        for d in data:
            if d["n"]:
                if d["ci95_low"] is not None:
                    ax.plot([d["ci95_low"], d["ci95_high"]], [d["index"]]*2, color="#192e47", lw=2.3)
                ax.scatter(d["mean"], d["index"], marker="D", color="#e17b23", edgecolors="#192e47",
                           linewidths=.9, s=56, zorder=3)
        ax.set_yticks(range(len(data)), labels)
        ax.set_ylim(len(data)-.6, -.6)
        ax.tick_params(axis="y", length=0, pad=10)
        ax.grid(axis="x", color="#dee7e9", lw=.7)
        ax.set_axisbelow(True)
        ax.set_xlabel(xlabel, labelpad=8)
        ax.set_title(title, loc="left", fontsize=15, weight="bold", pad=27)
        ax.annotate(caption, xy=(0,1), xycoords="axes fraction", xytext=(0,6),
                    textcoords="offset points", color="#456076", fontsize=9)
        export(plt, fig, dest)
    return dest.name


def svg(dest, title, xlabel, labels, marks, dots, caption):
    xs = [d["value"] for d in dots] + [d[k] for d in marks for k in ("ci95_low", "ci95_high") if d[k] is not None]
    lo, hi = min(xs), max(xs)
    pad = (hi-lo)*.05 if hi != lo else max(abs(lo)*.05, 1)
    lo, hi = lo-pad, hi+pad
    left = max(170, 28+max(len(x) for x in labels)*14)
    w, h = left+780, 168+len(labels)*72
    X = lambda x: left+710*(x-lo)/(hi-lo)
    Y = lambda i: 111+72*i
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
             'font-family="sans-serif" font-size="14" fill="#143450">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="20" y="31" font-weight="bold" font-size="21">{escape(title)}</text>',
             f'<text x="20" y="57">{escape(caption)}</text>']
    for j in range(6):
        x, v = left+142*j, lo+j*(hi-lo)/5
        parts += [f'<path d="M{x},77 V{h-78}" stroke="#dee7e9"/>',
                  f'<text x="{x}" y="{h-53}" text-anchor="middle">{v:.5g}</text>']
    for d in dots:
        parts.append(f'<circle cx="{X(d["value"]):.3f}" cy="{Y(d["index"]+d["jitter"]):.3f}" '
                     'r="3.6" fill="#007c83" opacity=".4"/>')
    for m, lab in zip(marks, labels):
        y = Y(m["index"])
        parts.append(f'<text text-anchor="end" x="{left-18}" y="{y+5}">{escape(lab)}</text>')
        if m["ci95_low"] is not None:
            parts.append(f'<path d="M{X(m["ci95_low"])},{y} H{X(m["ci95_high"])}" stroke="#192e47" stroke-width="3"/>')
        if m["n"]:
            parts.append(f'<path d="M{X(m["mean"])},{y-7} l7,7 -7,7 -7,-7 z" fill="#e17b23" stroke="#192e47"/>')
    parts += [f'<text text-anchor="middle" x="{left+355}" y="{h-19}">{escape(xlabel)}</text>', '</svg>']
    save(dest, "\n".join(parts))


def scatter(folder, name, rows, x, y, *, xlabel, ylabel, title, group=None):
    from sources import numeric
    from cleaning import buckets
    data = [dict(rid=r["_rid"], x=numeric(r[x]), y=numeric(r[y]),
                 group=r[group] if group else "All") for r in rows if r[x] is not None and r[y] is not None]
    if not data:
        raise ValueError("no complete pairs")
    table(folder / f"{name}_points.csv", data)
    dump(folder / f"{name}_axes.json", dict(x=x, y=y, xlabel=xlabel, ylabel=ylabel, group=group,
                                         n=len(data), excluded=len(rows)-len(data), title=title))
    plt = mpl()
    fig, ax = plt.subplots(figsize=(7.3, 4.8), layout="constrained")
    for j, (g, subset) in enumerate(buckets(data, "group")):
        ax.scatter([r["x"] for r in subset], [r["y"] for r in subset], alpha=.62, s=21,
                   marker="o^sDXPv"[j % 7], linewidths=0, label=f"{label(g)} (n={len(subset)})")
    ax.set(xlabel=xlabel, ylabel=ylabel)
    ax.set_title(title, loc="left", fontsize=15, weight="bold", pad=14)
    ax.set_axisbelow(True)
    ax.grid(color="#e3e9eb", lw=.7)
    if group:
        ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1, 1))
    dest = folder / (name+".png")
    export(plt, fig, dest)
    return dest.name
