"""Read-only verification. Works on plain result.json too, even without the Run helper."""
import csv
import math
import sys
import re
from pathlib import Path
from collections import Counter, defaultdict
from sources import encode, load, sha, select


def pointer(obj, ptr):
    if ptr == "":
        return obj
    if not ptr.startswith("/"):
        raise ValueError(f"invalid JSON pointer: {ptr}")
    for part in ptr[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def render(template, out):
    def resolve(m):
        name, ptr, spec = m.groups()
        path = (out/name).resolve()
        if out.resolve() not in path.parents:
            raise ValueError("report reference outside output")
        value = pointer(load(path), ptr)
        if value is None:
            return "—"
        if isinstance(value, (list,dict)):
            return encode(value)
        return format(value, spec or "")
    text = re.sub(r"\{\{([^{}#]+\.json)#([^{}|]*)(?:\|([^{}]+))?\}\}", resolve, template)
    if "{{" in text:
        raise ValueError("unresolved report expression")
    return text


def field_names(x):
    if isinstance(x, list):
        for v in x:
            if isinstance(v, str):
                yield v
            elif isinstance(v, dict):
                n = v.get("name", v.get("field", v.get("key")))
                if isinstance(n, str) and v.get("required", True):
                    yield n
    elif isinstance(x, dict):
        for k, v in x.items():
            if not isinstance(v, dict) or v.get("required", True):
                yield k


def contract(case, result, errors, notes):
    if not isinstance(result, dict):
        errors.append("result.json must be an object")
        return
    if "case_id" not in result or result["case_id"] in (None, ""):
        errors.append("missing case_id")
    elif "case_id" in case and encode(case["case_id"]) != encode(result["case_id"]):
        errors.append("case_id mismatch")
    c = case.get("output_contract")
    if isinstance(c, dict):
        for k in ("json_schema", "schema"):
            if isinstance(c.get(k), dict) and "properties" in c[k]:
                c = c[k]
                break
    keys = []
    if isinstance(c, list):
        keys.extend(field_names(c))
    elif isinstance(c, dict):
        for k in ("required", "required_fields", "required_keys", "required_output_fields"):
            keys.extend(field_names(c.get(k)))
        if not keys and "fields" in c:
            keys.extend(field_names(c["fields"]))
        if "properties" in c:
            try:
                import jsonschema
                if '"$ref"' in encode(c) or '"$dynamicRef"' in encode(c):
                    notes.append("schema references present: validate local definitions separately")
                else:
                    jsonschema.validate(result, c)
            except ImportError:
                notes.append("jsonschema unavailable: check field types and nesting manually")
            except Exception as exc:
                if type(exc).__name__ == "ValidationError":
                    errors.append(f"schema mismatch: {str(exc)[:350]}")
                else:
                    notes.append("nonstandard schema, check manually: "+str(exc)[:150])
        elif not keys:
            meta = {"format","description","version","notes","optional_fields","constraints","examples",
                    "files","artifacts","file","path","schema","example","type","outputs","instructions"}
            if not meta.intersection(c):
                keys.extend(field_names(c))
    if not keys:
        notes.append("no unambiguous required-key list, inspect the original contract manually")
    for k in dict.fromkeys(keys):
        if k not in result:
            errors.append(f"missing required field {k!r}")
        elif result[k] in (None, "", [], {}):
            notes.append(f"empty field {k!r}: explain missing evidence or fill")
    if result.get("status") in ("partial","failed","error"):
        notes.append("result is explicitly incomplete")
    notes.append("Check prose, scientific assumptions, artifact names and all case-specific constraints manually.")


def near(a, b):
    if a is None or b is None:
        return a is b
    return math.isclose(float(a), float(b), rel_tol=1e-10, abs_tol=1e-12)


def csvrows(p):
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def csv_matches(p, rows):
    def text(v):
        if isinstance(v, (list, dict)):
            return encode(v)
        return "" if v is None else str(v)
    return csvrows(p) == [{k:text(v) for k,v in r.items()} for r in rows]


def paired(out, log, errors):
    from statistics import correlation

    def ranks(values):
        indices = defaultdict(list)
        for i, v in enumerate(sorted(values),1):
            indices[v].append(i)
        return [sum(indices[x])/len(indices[x]) for x in values]

    for kind in ("correlations", "scatters"):
        for name, spec in log.get(kind,{}).items():
            rows = load(out/"audit"/(spec["population"]+".rows.json"))
            x, y = spec["x"], spec["y"]
            eligible = [r for r in rows if r[x] is not None and r[y] is not None]
            if kind == "correlations":
                d = load(out/f"{name}.json")
                a, b = ([float(r[k]) for r in eligible] for k in (x,y))
                if spec["method"] == "spearman":
                    a, b = ranks(a), ranks(b)
                if (not near(d["coefficient"],correlation(a,b)) or d["n"] != len(eligible)
                        or d["rids"] != [r["_rid"] for r in eligible] or d["method"] != spec["method"]
                        or d["excluded"] != len(rows)-len(eligible)):
                    errors.append(f"correlation or pairwise sample: {name}")
            else:
                pts = csvrows(out/f"{name}_points.csv")
                def aligns(r,p):
                    g = r[spec["group"]] if spec["group"] else "All"
                    return (p["rid"] == r["_rid"] and near(p["x"],r[x]) and near(p["y"],r[y])
                            and p["group"] == ("" if g is None else str(g)))
                if len(pts)!=len(eligible) or any(not aligns(r,p) for r,p in zip(eligible,pts)):
                    errors.append(f"scatter mismatch: {name}")


def recompute(out, name, spec, errors):
    """Independent regrouping and two-pass sums. No reuse of computed group membership."""
    rows = load(out / "audit" / (spec["population"]+".rows.json"))
    by, field = spec["by"], spec["field"]
    by = [by] if isinstance(by, str) else by
    actual = defaultdict(list)
    for r in rows:
        actual[encode({k:r[k] for k in by})].append(r)
    stats = load(out / f"{name}.json")
    csvstats = csvrows(out / f"{name}.csv")
    if len(csvstats) != len(stats) or Counter(encode(d["group"]) for d in stats) != Counter(actual.keys()):
        errors.append(f"{name} group coverage")
        return
    for d, record in zip(stats, csvstats):
        group = encode(d["group"])
        subset = actual[group]
        pairs = [(r["_rid"], r[field]) for r in subset if r[field] is not None]
        x = sorted(float(v) for _, v in pairs)
        n = len(x)
        if sorted(d["rids"]) != sorted(i for i, _ in pairs) or d["field"] != field or d["unit"] != spec["unit"]:
            errors.append(f"{name} lineage/label mismatch: {group}")
        avg = math.fsum(x)/n if n else None
        sd = math.sqrt(math.fsum((a-avg)**2 for a in x)/(n-1)) if n > 1 else None

        def q(p):
            if not n:
                return None
            t = (n-1)*p
            f = t % 1
            return (1-f)*x[math.floor(t)] + f*x[math.ceil(t)]

        expected = dict(n=n, total=len(subset), missing=len(subset)-n, min=min(x, default=None),
                        max=max(x, default=None), sum=math.fsum(x) if n else None, mean=avg, sd=sd,
                        q1=q(.25), median=q(.5), q3=q(.75))
        if spec["ci"] and n > 1:
            try:
                from scipy.stats import t
                h = t.isf(.025, n-1)*sd/math.sqrt(n)
                expected.update(ci95_low=avg-h, ci95_high=avg+h)
            except ImportError:
                errors.append("cannot recompute t CI: missing scipy")
        else:
            expected.update(ci95_low=None, ci95_high=None)
        for key, v in expected.items():
            if not near(d[key], v) or not near(record[key] if record[key] != "" else None, v):
                errors.append(f"{name} {group} {key} mismatch")
        if record["group"] != group or record["unit"] != d["unit"] or record["field"] != field:
            errors.append(f"{name} group/unit/field mismatch in CSV")
    return stats


def verify(case, out, root=None):
    out, errors, notes = Path(out), [], []
    a = out / "audit"
    result = load(out / "result.json")
    encode(result)
    contract(case, result, errors, notes)
    if not (a / "run.json").exists():
        return errors, notes+["no run recorder: only checked the result contract"]
    log = load(a / "run.json")
    if log["execution"] != "completed":
        errors.append("run did not finalize")
        return errors, notes + [str(x) for x in log["issues"]]
    if log["issues"]:
        notes.append(f"{len(log['issues'])} issue(s) recorded, check disclosures")
    if any(not c["passed"] for c in log["checks"]):
        errors.append("failed analytical check")
    for path, digest in load(a / "manifest.json").items():
        p = (out/path).resolve()
        if out.resolve() not in p.parents or not p.is_file() or sha(p) != digest:
            errors.append(f"changed/missing artifact: {path}")
    if root:
        root = Path(root).resolve()
        for path, info in log["inputs"].items():
            p = (root/path).resolve()
            if root not in p.parents or not p.is_file() or sha(p) != info["sha256"]:
                errors.append(f"changed/missing input: {path}")
        for tag, q in log["queries"].items():
            if q["status"] in ("ok","empty"):
                db = (root/q["database"]).resolve()
                if root not in db.parents:
                    raise ValueError("database outside input directory")
                actual, cols = select(db, q["sql"], q["params"])
                original = load(out / "sql" / f"{tag}.json")
                if (cols != q["columns"] or Counter(map(encode,actual)) != Counter(map(encode,original))
                        or not csv_matches(out/"sql"/f"{tag}.csv",original)
                        or (out/"sql"/f"{tag}.sql").read_text(encoding="utf-8").strip()!=q["sql"].strip()):
                    errors.append(f"SQL replay differs: {tag}")
    for tag, spec in log["data"].items():
        raw = load(a/f"{tag}.raw.json")
        loc = csvrows(a/f"{tag}.locations.csv")
        if len(raw) != spec["n"] or [r["rid"] for r in loc] != [r["_rid"] for r in raw]:
            errors.append(f"raw row accounting: {tag}")
    for p in a.glob("*.stage.json"):
        tag = p.name[:-len(".stage.json")]
        if not csv_matches(out/f"{tag}.csv",load(a/f"{tag}.rows.json")):
            errors.append(f"stage table mismatch: {tag}")
    for p in a.glob("*.quality.json"):
        qa = load(p)
        pop = load(a / p.name.replace(".quality.json", ".rows.json"))
        if "raw_tag" in qa:
            from cleaning import clean
            source = load(a/(qa["raw_tag"]+".raw.json"))
            replay, evidence, changes = clean(source, qa["field_map"],
                    **{k:qa[k] for k in ("key","drop_missing","drop_exact","iqr","within")})
            if (encode(pop)!=encode(replay) or any(encode(qa[k])!=encode(v) for k,v in evidence.items())
                    or changes!=load(a/p.name.replace(".quality.json",".changes.json"))
                    or not csv_matches(a/p.name.replace(".quality.json",".changes.csv"),changes)):
                errors.append(f"cleaning replay differs: {p.name}")
        if (qa["n_kept"] != len(pop) or qa["n_raw"] != len(pop)+len(qa["exclusions"])
                or set(qa["exclusions"]) & {r["_rid"] for r in pop}):
            errors.append(f"row balance: {p.name}")
    paired(out,log,errors)
    stats = {k:recompute(out,k,v,errors) for k,v in log["summaries"].items()}
    for name, spec in log["plots"].items():
        marks = csvrows(out / f"{name}_marks.csv")
        points = csvrows(out / f"{name}_points.csv")
        ds = stats.get(spec["summary"])
        if not ds or len(ds) != len(marks):
            errors.append(f"plot missing its summary: {name}")
            continue
        pop = log["summaries"][spec["summary"]]["population"]
        rows = {r["_rid"]:r for r in load(a/f"{pop}.rows.json")}
        expected = Counter((str(j),i) for j,d in enumerate(ds) for i in d["rids"])
        if expected != Counter((p["index"],p["rid"]) for p in points):
            errors.append(f"plot membership: {name}")
        if any(not near(p["value"],rows[p["rid"]][ds[0]["field"]]) for p in points):
            errors.append(f"plot raw values: {name}")
        for d, m in zip(ds,marks):
            if m["group"] != encode(d["group"]) or any(not near(d[k],m[k] or None)
                    for k in ("mean","n","ci95_low","ci95_high")):
                errors.append(f"plot mark: {name}")
    for name in log.get("reports", []):
        src = (a/f"{name}.template.md").read_text(encoding="utf-8")
        if (out/f"{name}.md").read_text(encoding="utf-8") != render(src,out):
            errors.append(f"report mismatch: {name}")
    for link in log["links"]:
        evidence = (out/link["file"]).resolve()
        if out.resolve() not in evidence.parents:
            raise ValueError("linked evidence outside destination")
        v = pointer(load(evidence), link["source"])
        if encode(pointer(result, link["target"])) != encode(v):
            errors.append(f"broken result binding {link['target']}")
    return errors, notes


if __name__ == "__main__":
    p, dest = map(Path, sys.argv[1:])
    try:
        err, note = verify(load(p), dest, p.parent)
    except Exception as exc:
        err, note = [f"{type(exc).__name__}: {exc}"], []
    print(encode({"errors":err,"notes":note}))
    sys.exit(int(bool(err)))
