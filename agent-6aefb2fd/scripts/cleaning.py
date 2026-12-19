"""Typed projection and an append-only decision record. All exclusions are explicit."""
import math
from collections import Counter, defaultdict
from sources import encode, numeric, quantile, profile

RULE_KEYS = {"source", "kind", "unit", "source_unit", "scale", "offset", "missing", "map",
             "strip", "min", "max", "allowed", "note", "integer"}


def duplicates(rows, columns):
    buckets = defaultdict(list)
    for r in rows:
        vs = [r[k] for k in columns]
        buckets[encode(vs)].append(r["_rid"])
    return [g for g in buckets.values() if len(g) > 1]


def buckets(rows, by):
    if isinstance(by, str):
        by = [by]
    data = defaultdict(list)
    for r in rows:
        data[tuple(r[k] for k in by)].append(r)
    return [(dict(zip(by, k)), v) for k, v in data.items()]


def flags(events, rows, rule="outside_iqr_fence", fields=()):
    """Distinguish affected cells, unique observations and eligible observations."""
    eligible = {r["_rid"] for r in rows}
    selected = [e for e in events if e["rule"] == rule and (not fields or e["field"] in fields)]
    ids = {e["rid"] for e in selected}
    retained = [r["_rid"] for r in rows if r["_rid"] in ids]
    return dict(rule=rule, fields=fields, n_events=len(selected), n_rows=len(ids),
                n_in_population=len(eligible & ids), rids=retained,
                n_population=len(rows), n_without=len(rows)-len(retained))


def clean(raw, rules, *, key=(), drop_missing=(), drop_exact=False, iqr=(), within=()):
    if not raw:
        raise ValueError("no rows to clean")
    if not rules or "_rid" in rules or not all(isinstance(s, dict) for s in rules.values()):
        raise ValueError("provide target names and rule dictionaries, reserve _rid")
    for arg in (key, drop_missing, iqr, within):
        if isinstance(arg, str) or not set(arg) <= set(rules):
            raise ValueError(f"expected a list of target columns, got {arg!r}")
    cols = list(raw[0])
    if any(set(r) != set(cols) for r in raw):
        raise ValueError("ragged records: align source columns first")
    if len({r["_rid"] for r in raw}) != len(raw):
        raise ValueError("duplicate lineage id")
    cols.remove("_rid")
    mapping = {}
    for k, rule in rules.items():
        if set(rule) - RULE_KEYS:
            raise ValueError(f"{k}: unknown rules {set(rule)-RULE_KEYS}")
        source = rule.get("source", k)
        if source not in cols:
            raise KeyError(f"missing {source!r}, available {cols}")
        kind = rule.get("kind", "text")
        if kind not in ("number", "text"):
            raise ValueError(f"{k}: kind must be number or text")
        if kind != "number" and set(rule) & {"scale", "offset", "integer", "min", "max"}:
            raise ValueError(f"numeric rules on text: {k}")
        if k in iqr and kind != "number":
            raise ValueError(f"non-numeric IQR field: {k}")
        if "missing" in rule and not isinstance(rule["missing"], (list, tuple)):
            raise ValueError(f"{k}: missing must be a list")
        mapping[k] = {"source": source, "kind": kind, "missing": [""], "strip": True, **rule}
    events, typed = [], []

    def event(row, field, rule, old, new, action):
        events.append(dict(rid=row["_rid"], field=field, rule=rule, raw=old, after=new, action=action))

    for r in raw:
        out = {"_rid": r["_rid"]}
        for k, spec in mapping.items():
            old = r[spec["source"]]
            v = str(old).strip() if spec["strip"] else str(old)
            if old is None or v in {str(x) for x in spec["missing"]}:
                out[k] = None
                event(r, k, "missing", old, None, "mark_null")
                continue
            x = spec.get("map", {}).get(v, v)
            if spec["kind"] == "number":
                try:
                    x = numeric(numeric(x) * spec.get("scale", 1) + spec.get("offset", 0))
                except (ValueError, TypeError, OverflowError):
                    out[k] = None
                    event(r, k, "invalid_numeric", old, None, "mark_null_review")
                    continue
                if (x < spec.get("min", -math.inf) or x > spec.get("max", math.inf)
                        or (spec.get("integer") and not x.is_integer())):
                    event(r, k, "constraint", old, x, "flag_keep_review")
            if "allowed" in spec and x not in spec["allowed"]:
                event(r, k, "unknown_level", old, x, "flag_keep_review")
            if x != v and (v in spec.get("map", {}) or "scale" in spec or "offset" in spec):
                event(r, k, "recode_or_unit", old, x, "transform")
            elif str(old) != v:
                event(r, k, "trim", old, x, "transform")
            out[k] = x
        typed.append(out)
    exact = duplicates(raw, cols)
    exact_extra = {i for g in exact for i in g[1:]}
    keys = []
    if key:
        keyed = []
        for r in typed:
            if any(r[k] is None for k in key):
                event(r, "+".join(key), "null_key", [r[k] for k in key], None, "flag_keep_review")
            else:
                keyed.append(r)
        by_id = {r["_rid"]: r for r in keyed}
        for g in duplicates(keyed, key):
            varying = [k for k in rules if len({encode(by_id[i][k]) for i in g}) > 1]
            keys.append({"rids": g, "varying": varying})
    kept, removed = [], {}
    for r in typed:
        why = []
        if r["_rid"] in exact_extra and drop_exact:
            why.append("raw_exact_extra")
        why.extend("missing:" + k for k in drop_missing if r[k] is None)
        if why:
            removed[r["_rid"]] = why
            event(r, "*", "+".join(why), r["_rid"], None, "exclude_row")
        else:
            kept.append(r)
    fences = []
    for group, rs in buckets(kept, within):
        for k in iqr:
            vals = [r[k] for r in rs if r[k] is not None]
            info = dict(group=group, field=k, n=len(vals))
            fences.append(info)
            if len(vals) < 4:
                info.update(status="insufficient_n")
                continue
            q1, q3 = quantile(vals, .25), quantile(vals, .75)
            spread = q3-q1
            lo, hi = q1-1.5*spread, q3+1.5*spread
            info.update(q1=q1, q3=q3, low=lo, high=hi, status="zero_iqr" if not spread else "ok")
            for r in rs:
                if r[k] is not None and not lo <= r[k] <= hi:
                    event(r, k, "outside_iqr_fence", r[k], r[k], "flag_keep_review")
    counts = Counter(e["rule"] for e in events)
    meta = dict(field_map=mapping, unmapped=[c for c in cols if c not in {s["source"] for s in mapping.values()}],
                key=key, drop_missing=drop_missing, drop_exact=drop_exact, iqr=iqr, within=within,
                n_raw=len(raw), n_kept=len(kept), n_excluded=len(removed), exclusions=removed,
                exact_groups=exact, exact_excess=len(exact_extra), repeated_keys=keys, fences=fences,
                event_counts=dict(counts), typed_before_filter=profile(typed), after_filter=profile(kept))
    meta["iqr_flags"] = flags(events, kept)
    return kept, meta, events


def match(left, right, pairs, numbers=()):
    """Compare multisets after explicit, lossless-in-count projection. Missing differs from zero."""
    if not pairs or not left or not right or not set(numbers) <= set(pairs):
        raise ValueError("empty source, projection or unknown numeric field")
    if len(set(pairs.values())) != len(pairs):
        raise ValueError("duplicate right-side mapping")

    def index(rows, side):
        out = defaultdict(list)
        for i, row in enumerate(rows, 1):
            cells = []
            for a, b in pairs.items():
                v = row[a if side == "left" else b]
                if v is not None:
                    if a in numbers:
                        v = numeric(v)
                        v = v if v != 0 else 0.0
                    else:
                        v = str(v)
                cells.append(v)
            out[encode(cells)].append(row.get("_rid", i))
        return out
    l, r = index(left, "left"), index(right, "right")
    diff = [{"tuple": k, "left": l[k], "right": r[k]} for k in sorted(set(l) | set(r))
            if len(l[k]) != len(r[k])]
    return dict(pairs=pairs, numeric=sorted(numbers), left_n=len(left), right_n=len(right),
                equal=not diff, unmatched_left=sum(max(0, len(d["left"])-len(d["right"])) for d in diff),
                unmatched_right=sum(max(0, len(d["right"])-len(d["left"])) for d in diff), differences=diff)
