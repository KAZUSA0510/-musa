"""Read sources without modifying them. One-based record numbers exclude headers."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from datetime import datetime
from pathlib import Path
from contextlib import closing
import csv
import hashlib
import json
import math
import sqlite3


def checked(root, name):
    path = (root / name).resolve()
    path.relative_to(root.resolve())
    if not path.is_file():
        raise FileNotFoundError(name)
    return path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, obj):
    def scalar(x):
        if hasattr(x, "item"):
            return x.item()
        raise TypeError(type(x).__name__)
    text = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False, default=scalar)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text + "\n", encoding="utf8")
    temp.replace(path)


def csvout(path, rows, fields=None):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields or list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def quote(s):
    return '"' + s.replace('"', '""') + '"'


def connect(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def schema(db):
    return {name: [dict(zip(("cid", "name", "type", "notnull", "default", "pk"), row))
                   for row in db.execute("PRAGMA table_info(" + quote(name) + ")")]
            for name, in db.execute("SELECT name FROM sqlite_master WHERE type IN "
                                    "('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")}


def inventory(root):
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = str(p.relative_to(root))
        print(rel, p.stat().st_size, "bytes", sha(p)[:16])
        try:
            ext = p.suffix.lower()
            with p.open("rb") as f:
                head = f.read(500)
            if head.startswith(b"SQLite format 3"):
                with closing(connect(p)) as db:
                    for name, cols in schema(db).items():
                        print("  SQLite", repr(name), [(x["name"], x["type"], x["pk"]) for x in cols])
            elif p.name == "case.json":
                c = load(p)
                print("  keys", list(c), "\n  case_id", c.get("case_id"))
                print("  output_contract", json.dumps(c.get("output_contract"), ensure_ascii=False))
            elif ext in (".csv", ".tsv", ".txt", ".md", ".json", ".jsonl", ".data", ".yaml", ".sql"):
                print(" ", head.decode("utf-8-sig", errors="replace").strip())
        except Exception as e:
            print("  inspect manually", type(e).__name__, str(e))


def validate_columns(fields):
    if not fields or len(fields) != len(set(fields)) or any(
            not isinstance(x, str) or not x.strip() or x.startswith("_audit_") for x in fields):
        raise ValueError("empty/duplicate/reserved (_audit_) field in " + str(fields))


def query(path, spec):
    with closing(connect(path)) as db:
        catalog = schema(db)
        sql = spec.get("sql") or "SELECT * FROM " + quote(spec["table"])
        params = spec.get("params", [])
        cur = db.execute(sql, params)
        cols = [x[0] for x in cur.description]
        validate_columns(cols)
        rows = [dict(zip(cols, r)) for r in cur]
        profiles = {}
        for f in cols:
            values = [r[f] for r in rows]
            profiles[f] = dict(nulls=values.count(None), distinct_nonnull=len(set(values) - {None}),
                               result_types=dict(Counter(type(v).__name__ for v in values)))
        return cols, rows, dict(file=spec["file"], sha256=sha(path), schema=catalog,
                                sql=sql, params=params, row_count=len(rows), profile=profiles,
                                sqlite_version=sqlite3.sqlite_version)


def read(root, spec):
    path = checked(root, spec["file"])
    base = dict(file=spec["file"], sha256=sha(path))
    ext = path.suffix.lower()
    if "table" in spec or "sql" in spec:
        return query(path, spec)
    if ext in {".json", ".jsonl", ".ndjson"}:
        rows = load(path) if ext == ".json" else [json.loads(s) for s in
                path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        for key in spec.get("path", []):
            rows = rows[key]
        if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
            raise ValueError("point source.path to a non-empty list of records")
        cols = list(dict.fromkeys(k for r in rows for k in r))
        validate_columns(cols)
        rows = [{k:r.get(k) for k in cols} for r in rows]
    else:
        with path.open("r", encoding=spec.get("encoding", "utf-8-sig"), newline="") as f:
            reader = csv.reader(f, delimiter=spec.get("delimiter", "\t" if ext == ".tsv" else ","), strict=True)
            cols = spec.get("columns") or next(reader)
            validate_columns(cols)
            rows = []
            blanks = []
            for i, cells in enumerate(reader, 1):
                if not cells:
                    blanks.append(i)
                    continue
                if len(cells) != len(cols):
                    raise ValueError(f"record {i}, ending on line {reader.line_num}: {len(cells)} cells for {len(cols)} fields")
                rows.append(dict(zip(cols, cells)))
            base["empty_csv_records_skipped"] = blanks
    if not rows:
        raise ValueError("empty source")
    return cols, rows, dict(base, row_count=len(rows), columns=cols)


def numeric_marker(value, markers):
    try:
        d = Decimal(value)
        return d.is_finite() and any(d == m for m in markers)
    except (InvalidOperation, ValueError):
        return False


def clean(cols, rows, plan, out):
    numbers = {k: (dict(unit=v) if isinstance(v, str) else v) for k,v in plan["numeric"].items()}
    dates = plan.get("dates", {})
    key = plan.get("key", [])
    dup_fields = plan.get("duplicate_fields", cols)
    missing = plan.get("missing", {})
    valid = plan.get("allowed", {})
    units = [cfg["unit_field"] for cfg in numbers.values() if "unit_field" in cfg]
    required = set([*key, *numbers, *dates, *units, *dup_fields, *valid, *missing]) - {"*"}
    if required - set(cols):
        raise KeyError(f"unknown columns {sorted(required - set(cols))}")
    if not dup_fields or set(numbers) & set(dates):
        raise ValueError("invalid duplicate_fields or numeric/date overlap")
    unknown = {f for f, cfg in numbers.items() if not cfg.get("unit") or cfg.get("unit") == "?"}
    for f, cfg in numbers.items():
        bad = set(cfg) - {"unit","unit_field","factors","min","max","sentinels","integer"}
        if bad:
            raise ValueError(f"{f}: unknown rules {bad}")
    markers = {k:[Decimal(str(v)) for v in rule.get("sentinels", [])] for k,rule in numbers.items()}
    miss = {f:{str(m).strip() for m in [*missing.get("*", []), *missing.get(f, []), ""]} for f in cols}
    reasons = defaultdict(list)
    changes = []
    counts = {k:Counter() for k in cols}
    def issue(i, f, code, new, detail=""):
        counts.setdefault(f,Counter())[code] += 1
        changes.append(dict(row=i, field=f, raw=rows[i-1].get(f), value=new, rule=code, detail=detail))
    parsed = []
    for i, row in enumerate(rows, 1):
        item = {"_audit_row": i}
        for f, raw in row.items():
            v = "" if raw is None else str(raw).strip()
            cfg = numbers.get(f)
            reason = None
            if v in miss[f] or (f in markers and numeric_marker(v, markers[f])):
                reason = "missing"
            elif f in valid and v not in [str(a) for a in valid[f]]:
                reason = "unknown_level"
            elif cfg is not None:
                try:
                    v = float(v)
                    if not math.isfinite(v):
                        reason = "nonfinite"
                    if "unit_field" in cfg and not reason:
                        u = str(row[cfg["unit_field"]]).strip()
                        factor = cfg.get("factors", {}).get(u)
                        if u in miss[cfg["unit_field"]] or factor is None:
                            reason = "unmapped_unit"
                        else:
                            if float(factor) <= 0 or not math.isfinite(float(factor)):
                                raise ArithmeticError("invalid conversion factor")
                            v *= float(factor)
                            if not math.isfinite(v):
                                reason = "overflow"
                            elif factor != 1:
                                issue(i, f, "converted", v, f"{u} × {factor} → {cfg['unit']}")
                    if not reason and (v < cfg.get("min", -math.inf) or v > cfg.get("max", math.inf)
                                       or (cfg.get("integer") and not v.is_integer())):
                        reason = "outside_dictionary"
                except (ValueError, OverflowError):
                    reason = "invalid_number"
            elif f in dates:
                try:
                    v = datetime.strptime(v, dates[f]).isoformat()
                except ValueError:
                    reason = "invalid_date"
            if reason:
                issue(i, f, reason, None)
                v = None
            elif isinstance(raw, str) and raw.strip() != raw:
                issue(i, f, "trim", v)
            item[f] = v
        parsed.append(item)
    # Missing fields with conflicting raw invalid values are not evidence of equality.
    def signature(r, fields):
        return tuple(r[f] if r[f] is not None else ("null", str(rows[r["_audit_row"]-1][f]).strip()) for f in fields)
    mode = plan.get("deduplicate","keep")
    if mode not in ("keep","key","exact") or (mode=="key" and not key):
        raise ValueError("deduplicate needs keep, key + key fields, or authorised exact")
    by_key, by_value, raw_counts = defaultdict(list), defaultdict(list), Counter()
    for r in parsed:
        i = r["_audit_row"]
        raw_counts[tuple(str(rows[i-1][k]) for k in cols)] += 1
        by_value[signature(r, dup_fields)].append(i)
        if key:
            identity = tuple(r[k] for k in key)
            if None in identity:
                issue(i, "_key", "missing_key", None)
                if mode=="key":
                    reasons[i].append("missing_key")
            else:
                by_key[identity].append(i)
    conflicts, key_extra = [], []
    for ids in by_key.values():
        if len(ids) < 2:
            continue
        conflict = len({signature(parsed[i-1],cols) for i in ids}) > 1
        if conflict:
            conflicts.append(ids)
        else:
            key_extra.extend(ids[1:])
        for i in (ids if conflict else ids[1:]):
            code = "conflicting_key" if conflict else "repeated_key"
            issue(i, "_key", code, None, f"records={ids}")
            if mode=="key":
                reasons[i].append(code)
    duplicates = [ids for ids in by_value.values() if len(ids)>1]
    for ids in duplicates:
        for i in ids[1:]:
            issue(i, "_values", "same_values", None, f"first={ids[0]}")
            if mode=="exact":
                reasons[i].append("authorised_exact")
    kept = [r for r in parsed if not reasons[r["_audit_row"]]]
    # Never leave an old unit next to a converted quantity without a target-unit field.
    extra=[]
    for field in sorted(set(units)):
        related={k:cfg["unit"] for k,cfg in numbers.items() if cfg.get("unit_field")==field}
        extra.append("_audit_raw_"+field)
        if len(set(related.values()))>1:
            extra.extend("_audit_unit_"+k for k in related)
        for r in kept:
            r["_audit_raw_"+field]=rows[r["_audit_row"]-1][field]
            if len(set(related.values()))==1:
                if any(r[k] is not None for k in related):
                    r[field]=next(iter(related.values()))
            else:
                for k,u in related.items():
                    r["_audit_unit_"+k]=u if r[k] is not None else None
                r[field]=None
    csvout(out/"decisions.csv", [dict(row=i, action="excluded" if reasons[i] else "retained",
            reasons="|".join(reasons[i])) for i in range(1,len(parsed)+1)])
    csvout(out/"clean.csv", kept, ["_audit_row"]+cols+extra)
    csvout(out/"changes.csv", changes, ["row","field","raw","value","rule","detail"])
    stats = {f:dict(changes=dict(counts[f]), raw_nonblank=sum(
        row[f] is not None and str(row[f]).strip() != "" for row in rows),
        valid_retained=sum(row[f] is not None for row in kept),
        null_retained=sum(row[f] is None for row in kept),
        distinct_retained=len({row[f] for row in kept if row[f] is not None})) for f in cols}
    qa = dict(raw_n=len(rows), kept_n=len(kept), excluded_n=len(rows)-len(kept), fields=stats,
              raw_duplicate_excess=sum(n-1 for n in raw_counts.values()), duplicate_fields=dup_fields,
              same_value_groups=duplicates, same_value_excess=sum(len(ix)-1 for ix in duplicates),
              repeated_key_excess=len(key_extra), conflicting_keys=conflicts, policy=mode,
              unknown_units=sorted(unknown), rule_source=plan.get("dictionary","unconfirmed"))
    save(out/"quality.json", qa)
    return kept, qa, numbers


def reconcile(root, spec, rows, numbers, out):
    cols, other, info = query(checked(root, spec["file"]), spec)
    csvout(out/"query.csv",other,cols)
    save(out/"database.json", info)
    (out/"query.sql").write_text(info["sql"].rstrip("; \n") + ";\n", encoding="utf8")
    fields = spec.get("map") or {c:c for c in rows[0] if c in cols}
    if not fields or set(fields) - rows[0].keys() or set(fields.values()) - set(cols):
        raise ValueError("empty/invalid DB field map (source -> SQL output)")
    def normalize(x, field):
        if x is None or str(x).strip()=="":
            return ("null",)
        if field in numbers:
            try:
                d = Decimal(str(x).strip())
                if d.is_finite():
                    return ("numeric", d)
            except InvalidOperation:
                pass
        return ("text", str(x))
    def collect(data, mapping):
        return Counter(tuple(normalize(r[v], k) for k,v in mapping.items()) for r in data)
    left = collect(rows, {k:k for k in fields})
    right = collect(other,fields)
    diffs = []
    for side, diff in [("source",left-right),("db",right-left)]:
        for vals,n in diff.items():
            diffs.append(dict(side=side, excess=n, values=json.dumps(
                dict(zip(fields,vals)), default=str, ensure_ascii=False)))
    csvout(out/"db_diff.csv",diffs,["side","excess","values"])
    return dict(status="matched" if not diffs else "mismatch", source_n=len(rows), db_n=len(other),
                mapped=fields, source_only=sum((left-right).values()), db_only=sum((right-left).values()),
                unmapped_source=sorted(set(rows[0])-set(fields)), unmapped_query=sorted(set(cols)-set(fields.values())),
                scope="raw projected multiset, numeric decimal equality, null ~ blank",
                schema_and_query="database.json", differences="db_diff.csv")
