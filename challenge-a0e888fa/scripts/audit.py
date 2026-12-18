"""Build an immutable, replayable audit directory. Python 3.9+, no packages."""
import argparse
import csv
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from rules import classify, evaluate, norm, require, validate, value_signature

VERSION = "1.0.0"
SCRIPTS = ["audit.py", "rules.py", "verify.py"]
BASE = Path(__file__).resolve().parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def js(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def save(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode())


def unique(items):
    d = dict(items)
    require(len(d) == len(items), "duplicate JSON field")
    return d


def load(s):
    def invalid(x):
        raise ValueError("non-finite JSON: " + x)
    return json.loads(s, object_pairs_hook=unique, parse_int=str, parse_float=str, parse_constant=invalid)


def table(b, encoding="utf-8-sig", delim=None):
    text = b.decode(encoding, "strict")
    require("\0" not in text and "\ufffd" not in text, "NUL/replacement character; check source encoding")
    if not delim:
        try:
            delim = csv.Sniffer().sniff(text[:32768], delimiters=",\t;|").delimiter
        except csv.Error:
            raise ValueError("set delimiter explicitly, check ragged rows/empty input") from None
    require(delim in (",", "\t", ";", "|"), "unsupported delimiter")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim, strict=True)
    names = next(reader, [])
    require(names and all(f.strip() for f in names) and len(names) == len(set(names)), "blank or duplicate header")
    records = []
    for i, row in enumerate(reader, 1):
        require(len(row) == len(names), f"record {i}, ends line {reader.line_num}: expected {len(names)} columns, got {len(row)}")
        records.append(dict(zip(names, row)))
    require(records, "header only, no data")
    return names, records, delim


def inspect(b, enc, delim):
    cols, records, sep = table(b, enc, delim)
    def profile(col):
        count = Counter(r[col] for r in records)
        return {"field":col, "distinct":len(count), "blank":sum(n for k,n in count.items() if not k.strip()),
                "top":[[v[:100],n] for v,n in count.most_common(5)]}
    return dict(sha256=digest(b), encoding=enc, delimiter=sep, rows=len(records), columns=[profile(x) for x in cols])


def write_csv(path, rows, columns=None):
    columns = columns or list(rows[0])
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\r\n")
        w.writeheader()
        for row in rows:
            w.writerow({k: js(row[k]) if isinstance(row[k], (list, dict)) else row[k] for k in columns})


def build(data, c):
    groups, ledger = defaultdict(list), []
    absent = set(c.get("missing_keys", []))
    for i, row in enumerate(data, 1):
        rawkey = {k:row[k] for k in c["key"]}
        key = {k:norm(v,k,c) for k,v in rawkey.items()}
        for cell in c["cells"]:
            field = cell["value"]
            rawmetric = row[cell["metric_col"]] if "metric_col" in cell else cell["metric"]
            unit = row[cell["unit_col"]] if "unit_col" in cell else cell["unit"]
            metric = norm(rawmetric, "@metric", c)
            m = c["metrics"].get(metric)
            invalid_key = any(not v.strip() or v.strip() in absent or key[k] in absent for k,v in rawkey.items()) or not metric.strip() or metric in absent
            r = dict(ref=f"r{i}:{field}", record=i, source_id=row[c["id"]] if "id" in c else str(i),
                     field=field, raw_key=js(rawkey), key=js(key), raw_metric=rawmetric, metric=metric,
                     raw_value=row[field], raw_unit=unit, priority=row[c["priority"]["field"]] if "priority" in c else "",
                     basis=(m or {}).get("basis", c["basis"]))
            r.update(evaluate(row[field],unit,m,c))
            if rawkey != key or rawmetric != metric:
                r["actions"].append("normalize_key")
            if invalid_key:
                r["flags"].append("incomplete_key")
            groupkey = (r["key"], metric, r["ref"] if invalid_key else None)
            groups[groupkey].append(r)
            ledger.append(r)
    clean, duplicates, row_groups = [], [], []
    vectors = None
    if c.get("selection")=="row":
        vectors = defaultdict(list)
        for r in ledger:
            vectors[r["record"]].append(r)
    for gid, members in enumerate(groups.values(), 1):
        group = "g"+str(gid)
        mode, winner, decision = classify(members,c,vectors)
        if "incomplete_key" in members[0]["flags"]:
            mode, winner, decision = "unkeyed", None, "incomplete_key"
        selected = winner["ref"] if winner else ""
        if vectors is not None and members[0]["field"]==c["cells"][0]["value"]:
            ids=[r["record"] for r in members]
            differing=[cell["value"] for j,cell in enumerate(c["cells"])
                       if len({value_signature(vectors[i][j],c) for i in ids})>1]
            row_groups.append(dict(key=members[0]["key"],records=ids,source_ids=[r["source_id"] for r in members],
                                   different_fields=differing,mode=mode,decision=decision,
                                   selected_record=winner["record"] if winner else ""))
        if len(members) > 1:
            duplicates.append(dict(group=group, key=members[0]["key"], metric=members[0]["metric"], mode=mode,
                                   members=[r["ref"] for r in members], selected=selected, decision=decision))
        for r in members:
            disposition = "hold" if not winner else ("keep" if winner is r else "superseded")
            usable = disposition == "keep" and r["state"] == "valid"
            r.update(group=group, group_size=len(members), mode=mode, selected=selected, decision=decision,
                     disposition=disposition, usable=int(usable), clean_value=r["candidate"] if usable else "")
            if disposition == "keep":
                clean.append({**{"key."+k:v for k,v in json.loads(r["key"]).items()},
                              "metric":r["metric"], "value":r["clean_value"], "unit":r["target_unit"],
                              "state":r["state"], "reason":r["reason"], "flags":r["flags"],
                              "usable":r["usable"], "group":group, "ref":r["ref"], "source_id":r["source_id"]})
    return ledger, clean, duplicates, row_groups


def summary(ledger, nrows):
    def stats(rows):
        def tally(k):
            return dict(sorted(Counter(r[k] for r in rows).items()))
        def flat(k):
            return dict(sorted(Counter(v for r in rows for v in r[k]).items()))
        kept = [r for r in rows if r["disposition"] == "keep"]
        missing = sum(r["state"] == "missing" for r in rows)
        return dict(cells=len(rows), states=tally("state"), reasons=tally("reason"),
                    flags=flat("flags"), actions=flat("actions"), missing_rate=missing/len(rows),
                    duplicate_groups=len({r["group"] for r in rows if r["group_size"]>1}),
                    conflict_groups=len({r["group"] for r in rows if r["mode"]=="conflict"}),
                    unresolved_groups=len({r["group"] for r in rows if r["decision"]=="unresolved_conflict"}),
                    disposition=tally("disposition"), clean_rows=len(kept), usable=sum(r["usable"] for r in kept),
                    clean_missing=sum(r["state"]=="missing" for r in kept),
                    clean_blank=sum(not r["usable"] for r in kept),
                    attention=sum(needs_attention(r) for r in rows))
    def grouped(k):
        by = defaultdict(list)
        for r in ledger:
            by[r[k]].append(r)
        return {name:stats(rows) for name,rows in by.items()}
    return dict(input_records=nrows, all_cells=stats(ledger), by_field=grouped("field"), by_metric=grouped("metric"))


def needs_attention(r):
    return bool(r["flags"] or r["state"] != "valid" or r["mode"] in ("conflict","unkeyed"))


def write_wide(path,ledger,c):
    rows={}
    fields=["record","source_id"]+["key."+k for k in c["key"]]
    for cell in c["cells"]:
        fields.extend(prefix+"."+cell["value"] for prefix in ("value","unit","state","reason","flags","usable"))
    for r in ledger:
        if r["disposition"]=="keep":
            row=rows.setdefault(r["record"],dict(record=r["record"],source_id=r["source_id"],
                **{"key."+k:v for k,v in json.loads(r["key"]).items()}))
            for prefix,k in (("value","clean_value"),("unit","target_unit"),("state","state"),
                             ("reason","reason"),("flags","flags"),("usable","usable")):
                row[prefix+"."+r["field"]]=r[k]
    write_csv(path,list(rows.values()),fields)


def report(q, basis):
    def quote(s):
        return str(s).replace("|", "&#124;").replace("\n"," ").replace("\r"," ")
    a=q["all_cells"]
    lines = ["# 转录表质量核算", "", "依据为 "+basis, "",
             f"输入 {q['input_records']} 条记录，展开 {a['cells']} 个值单元。保留 {a['clean_rows']} 个值单元，其中可用 {a['usable']} 个，值为空 {a['clean_blank']} 个。待核对清单含 {a['attention']} 个值单元，包含已按规则处理的问题。",
             f"按指标格计，冲突已裁定 {a['conflict_groups']-a['unresolved_groups']} 组，未裁定 {a['unresolved_groups']} 组。", "",
             "缺失率分母是去重前该栏的值单元数。无效、删失、待判与缺失分列。转换数只计非恒等的数值换算，包含换算后未通过质控的值。重复组按组计，跨栏时不可相加。", "",
             "|对象|值单元|缺失|缺失率|删失|无效|待判|换算|重复组|冲突组|搁置|被替代|保留|可用|",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for label, branch in [("总计", {"全部":a}), ("原字段", q["by_field"]), ("指标", q["by_metric"])]:
        for k,v in branch.items():
            s,d = v["states"],v["disposition"]
            row=[label+" "+quote(k),v["cells"],s.get("missing",0),f"{v['missing_rate']:.2%}",s.get("censored",0),
                 s.get("invalid",0),s.get("review",0),v["actions"].get("convert",0),v["duplicate_groups"],
                 v["conflict_groups"],d.get("hold",0),d.get("superseded",0),v["clean_rows"],v["usable"]]
            lines.append("|"+"|".join(map(str,row))+"|")
    if "row_selection" in q:
        g=q["row_selection"]
        lines.extend(["", f"整行选优共保留 {g['kept']} 条原记录，搁置 {g['held']} 条，被替代 {g['superseded']} 条。按行键计重复 {g['duplicates']} 组，冲突 {g['conflicts']} 组，其中已裁定 {g['conflicts']-g['unresolved']} 组，未裁定 {g['unresolved']} 组。上表按指标格分组计入整行决定，差异列见 row_groups.csv。"])
    lines.extend(["","仅 usable=1 可进入相应指标的下游处理。其余请看 issues.csv 和 groups.csv。按 ref 可查 ledger.csv 中的原值与规则，再按 record 回查原始快照的逻辑记录。未对汇总值作插补、总体推断或跨指标合并。",""])
    return "\n".join(lines)


def emit(src, spec, out):
    require(not out.exists(), f"destination exists: {out}. Choose a fresh directory")
    raw, conf = src.read_bytes(), spec.read_bytes()
    c = load(conf.decode("utf-8-sig"))
    enc = c.get("encoding","utf-8-sig")
    names, data, sep = table(raw,enc,c.get("delimiter"))
    validate(c,names)
    ledger, clean, dup, row_groups = build(data,c)
    quality = summary(ledger,len(data))
    if row_groups:
        kept=sum(bool(r["selected_record"]) for r in row_groups)
        held=sum(len(r["records"]) for r in row_groups if not r["selected_record"])
        quality["row_selection"]=dict(kept=kept,held=held,superseded=len(data)-kept-held,
                unresolved=sum(r["decision"]=="unresolved_conflict" for r in row_groups),
                duplicates=sum(len(r["records"])>1 for r in row_groups),conflicts=sum(r["mode"]=="conflict" for r in row_groups))
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".audit-",dir=out.parent) as tmp:
        stage = Path(tmp)/"audit"
        stage.mkdir()
        (stage/"source.csv").write_bytes(raw)
        (stage/"rules.json").write_bytes(conf)
        for f in SCRIPTS:
            shutil.copyfile(BASE/f,stage/f)
        write_csv(stage/"ledger.csv",ledger)
        if row_groups:
            write_csv(stage/"row_groups.csv",row_groups)
            write_wide(stage/"wide.csv",ledger,c)
        write_csv(stage/"issues.csv",[r for r in ledger if needs_attention(r)], list(ledger[0]))
        write_csv(stage/"groups.csv",dup,["group","key","metric","mode","members","selected","decision"])
        write_csv(stage/"clean.csv",clean,["key."+k for k in c["key"]]+["metric","value","unit","state","reason","flags","usable","group","ref","source_id"])
        save(stage/"quality.json",quality)
        (stage/"report.md").write_bytes(report(quality,c["basis"]).encode())
        a=quality["all_cells"]
        save(stage/"manifest.json",dict(version=VERSION, python=sys.version.split()[0], encoding=enc, delimiter=sep,
                original=src.name, basis=c["basis"], randomness=None,
                status="review" if any(r["state"]=="review" or r["disposition"]=="hold" or
                                       set(r["flags"]) & {"unknown_unit","absent_unit"} for r in ledger) or not a["usable"] else "processed",
                steps=["strict_decode","validate_rules","normalize_qc","resolve_keys","reconcile"],
                sha256={p.name:digest(p.read_bytes()) for p in sorted(stage.iterdir())}))
        from verify import verify
        verify(stage)
        require(not out.exists(), "output path appeared during run")
        os.rename(stage,out)
    return a


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode",required=True)
    p = sub.add_parser("inspect")
    p.add_argument("input",type=Path)
    p.add_argument("--encoding",default="utf-8-sig")
    p.add_argument("--delimiter")
    p = sub.add_parser("run")
    for arg in ("input","rules","out"):
        p.add_argument(arg,type=Path)
    a=parser.parse_args()
    if a.mode == "inspect":
        print(js(inspect(a.input.read_bytes(),a.encoding,a.delimiter)))
    else:
        print(js(emit(a.input,a.rules,a.out)))


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
