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
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from rules import absent_key, classify, evaluate, norm, require, unit_map, validate, value_signature

VERSION = "3.0.0"
SCRIPTS = ["audit.py", "rules.py", "verify.py", "delivery.py"]
BASE = Path(__file__).resolve().parent
ENCODER = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def js(obj):
    return ENCODER.encode(obj)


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


def table(b, encoding="utf-8-sig", delim=None, *, allow_replacement=False):
    text = b.decode(encoding, "strict")
    require("\0" not in text, "NUL in decoded text; verify encoding and data type")
    require(allow_replacement or "\ufffd" not in text,
            "U+FFFD in source; inspect first. Use quarantine_replacement only for damaged values/units, never for broken keys.")
    if not delim:
        try:
            delim = csv.Sniffer().sniff(text[:32768], delimiters=",\t;|").delimiter
        except csv.Error:
            raise ValueError("set delimiter explicitly, check ragged rows/empty input") from None
    require(delim in (",", "\t", ";", "|"), "unsupported delimiter")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim, strict=True)
    names = next(reader, [])
    require(names and all(f.strip() for f in names) and len(names) == len(set(names)), "blank or duplicate header")
    require(not any("\ufffd" in k for k in names),"damaged header, verify original columns")
    records = []
    for i, row in enumerate(reader, 1):
        require(len(row) == len(names), f"record {i}, ends line {reader.line_num}: expected {len(names)} columns, got {len(row)}")
        records.append(dict(zip(names, row)))
    require(records, "header only, no data")
    return names, records, delim


def signals(raw):
    """Flag lexical evidence without deciding what a token means."""
    result=[]
    if "\ufffd" in raw:
        result.append("replacement_character")
    if raw and raw!=raw.strip():
        result.append("outer_space")
    if any(unicodedata.category(ch)=="Cf" for ch in raw):
        result.append("invisible")
    if any(ch in raw for ch in "\u00a0\u202f\u3000"):
        result.append("special_space")
    if any(ch in raw for ch in "−－＋．，％０１２３４５６７８９×⁻"):
        result.append("numeric_variant")
    if any(t in raw for t in ("Â","Ã","â€","Î¼","ï»¿","锟斤")):
        result.append("possible_mojibake")
    if raw.strip().startswith(("<",">","≤","≥","＜","＞")):
        result.append("inequality")
    return result


def inspect(b, enc, delim, inventory=None):
    cols, records, sep = table(b, enc, delim,allow_replacement=True)
    items=[]
    def profile(col):
        count = Counter(r[col] for r in records)
        first={}
        for i,r in enumerate(records,1):
            first.setdefault(r[col],i)
        examples=[]
        flagged=0
        for raw,n in count.items():
            flags=signals(raw)
            if flags:
                flagged+=n
                if len(examples)<3:
                    examples.append([first[raw],ascii(raw[:60]),n,flags])
            if inventory is not None:
                items.append(dict(field=col,raw=raw,escaped=ascii(raw),count=n,first_record=first[raw],signals=flags))
        return {"field":col, "distinct":len(count), "blank":sum(n for k,n in count.items() if not k.strip()),
                "signals":flagged,"inspect":examples,
                "top":[[v[:100],n] for v,n in count.most_common(5)]}
    result=dict(sha256=digest(b), encoding=enc, delimiter=sep, rows=len(records), columns=[profile(x) for x in cols])
    if inventory is not None:
        require(not inventory.exists(), "choose a new inventory path")
        write_csv(inventory,items)
    return result


def write_csv(path, rows, columns=None):
    columns = columns or list(rows[0])
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\r\n")
        w.writeheader()
        for row in rows:
            w.writerow({k: js(row[k]) if isinstance(row[k], (list, dict)) else row[k] for k in columns})


def build(data, c):
    groups, ledger = defaultdict(list), []
    units={name:unit_map(m) for name,m in c["metrics"].items()}
    if c.get("quarantine_replacement"):
        allowed={cell[k] for cell in c["cells"] for k in ("value","unit_col") if k in cell}
        protected=set(c["key"])|{c.get("id"),c.get("priority",{}).get("field")}|{v.get("metric_col") for v in c["cells"]}
        allowed-=protected
        for i,row in enumerate(data,1):
            for key,token in row.items():
                if "\ufffd" in token:
                    require(key in allowed, f"damaged identity or context at record {i}, {key}; check original")
    for i, row in enumerate(data, 1):
        rawkey = {k:row[k] for k in c["key"]}
        key = {k:norm(v,k,c) for k,v in rawkey.items()}
        incomplete=any(absent_key(v,k,c) for k,v in rawkey.items())
        original_key,canonical_key=js(rawkey),js(key)
        for cell in c["cells"]:
            field = cell["value"]
            rawmetric = row[cell["metric_col"]] if "metric_col" in cell else cell["metric"]
            unit = row[cell["unit_col"]] if "unit_col" in cell else cell["unit"]
            metric = norm(rawmetric, "@metric", c)
            m = c["metrics"].get(metric)
            invalid_key = incomplete or absent_key(rawmetric,"@metric",c)
            r = dict(ref=f"r{i}:{field}", record=i, source_id=row[c["id"]] if "id" in c else str(i),
                     field=field, raw_key=original_key, key=canonical_key, raw_metric=rawmetric, metric=metric,
                     raw_value=row[field], raw_unit=unit, priority=row[c["priority"]["field"]] if "priority" in c else "",
                     basis=(m or {}).get("basis", c["basis"]))
            r.update(evaluate(row[field],unit,m,c,_units=units.get(metric)))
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
                     chosen_id=winner["source_id"] if winner else "", warn=int(any(k.startswith("warn_") for k in r["flags"])),
                     disposition=disposition, usable=int(usable), clean_value=r["candidate"] if usable else "")
            if disposition == "keep":
                clean.append({**{"key."+k:v for k,v in json.loads(r["key"]).items()},
                              "metric":r["metric"], "value":r["clean_value"], "unit":r["target_unit"],
                              "comparator":r["comparator"],"bound":r["bound"],"bound_unit":r["bound_unit"],
                              "state":r["state"], "reason":r["reason"], "flags":r["flags"],
                              "usable":r["usable"],"warn":r["warn"], "group":group, "ref":r["ref"], "source_id":r["source_id"]})
    return ledger, clean, duplicates, row_groups


def change_rows(ledger):
    """One event per materially changed or excluded source cell."""
    for r in ledger:
        keep=r["disposition"]=="keep"
        if (keep and not r["actions"] and r["raw_value"]==r["clean_value"]
                and r["raw_unit"]==r["target_unit"] and not r["comparator"]):
            continue
        old=dict(key=json.loads(r["raw_key"]),metric=r["raw_metric"],value=r["raw_value"],unit=r["raw_unit"])
        new=dict(key=json.loads(r["key"]),metric=r["metric"],value=r["clean_value"],unit=r["target_unit"],
                 comparator=r["comparator"],bound=r["bound"],bound_unit=r["bound_unit"]) if keep else None
        yield dict(ref=r["ref"],source_id=r["source_id"],field=r["field"],before=js(old),after=js(new),
                   steps=js(r["actions"]),state=r["state"],reason=r["reason"],flags=js(r["flags"]),
                   disposition=r["disposition"],decision=r["decision"],selected=r["selected"],basis=r["basis"])


def summary(ledger, nrows):
    def stats(rows):
        def tally(k):
            return dict(sorted(Counter(r[k] for r in rows).items()))
        def flat(k):
            return dict(sorted(Counter(v for r in rows for v in r[k]).items()))
        kept = [r for r in rows if r["disposition"] == "keep"]
        missing = sum(r["state"] == "missing" for r in rows)
        post = sum(r["state"]=="missing" for r in kept)
        return dict(cells=len(rows), states=tally("state"), reasons=tally("reason"),
                    flags=flat("flags"), actions=flat("actions"), missing_rate=missing/len(rows),
                    duplicate_groups=len({r["group"] for r in rows if r["group_size"]>1}),
                    conflict_groups=len({r["group"] for r in rows if r["mode"]=="conflict"}),
                    unresolved_groups=len({r["group"] for r in rows if r["decision"]=="unresolved_conflict"}),
                    disposition=tally("disposition"), clean_rows=len(kept), usable=sum(r["usable"] for r in kept),
                    clean_missing=post,clean_missing_rate=post/len(kept) if kept else None,
                    post_states=dict(sorted(Counter(r["state"] for r in kept).items())),
                    reassigned_or_removed=len(rows)-len(kept),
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


def source_columns(data,c):
    """Distinguish physical blanks in every input column from dictionary missingness."""
    roles=defaultdict(set)
    for k in c["key"]:
        roles[k].add("key")
    if "id" in c:
        roles[c["id"]].add("source_id")
    if "priority" in c:
        roles[c["priority"]["field"]].add("priority")
    for cell in c["cells"]:
        for item,role in [("value","value"),("metric_col","metric"),("unit_col","unit")]:
            if item in cell:
                roles[cell[item]].add(role)
    result={}
    for name in data[0]:
        blanks=[i for i,r in enumerate(data,1) if not r[name].strip()]
        result[name]=dict(roles=sorted(roles[name]) or ["context"],distinct=len({r[name] for r in data}),
                          blank=len(blanks),blank_rate=len(blanks)/len(data),first_blank_records=blanks[:3])
    return result


def impact(rows):
    """Same denominator and definitions on the source and the selected population."""
    metrics=defaultdict(list)
    for r in rows:
        metrics[r["metric"]].append(r)
    def count(group):
        flags=Counter(k for r in group for k in r["flags"])
        stages=Counter(k for r in group for k in r["actions"])
        states=Counter(r["state"] for r in group)
        sizes=Counter(r["group"] for r in group)
        repeated={k for k,n in sizes.items() if n>1}
        clashes={r["group"] for r in group if r["mode"]=="conflict" and r["group"] in repeated}
        warnings=sum(any(k.startswith("warn_") for k in r["flags"]) for r in group)
        return dict(n=len(group), physical_blank=sum(not r["raw_value"].strip() for r in group),
            missing=states["missing"],invalid=states["invalid"],censored=states["censored"],
            review=states["review"],hard=sum(r["reason"]=="hard_qc" for r in group),warn=warnings,
            valid=states["valid"],no_point=len(group)-states["valid"],
            groups=len(repeated),members=sum(sizes[k] for k in repeated),extra=sum(sizes[k]-1 for k in repeated),
            conflicts=len(clashes),missing_key=flags["incomplete_key"],
            measured=stages["convert"],limits=stages["convert_bound"],
            label_only=stages["unit_label_only"],unknown_unit=flags["unknown_unit"]+flags["absent_unit"]+flags["damaged_unit"]+
                sum(r["reason"] in ("unit_disagreement","unapproved_suffix") for r in group))
    return {name:{"input":count(members),"kept":count([r for r in members if r["disposition"]=="keep"])}
            for name,members in metrics.items()}


def quote(s):
    return str(s).replace("|", "&#124;").replace("\n"," ").replace("\r"," ")


def impact_table(by_metric):
    lines=["## 指标处理前后对照","",
           "分母为该指标在当前阶段的值格数。有效指通过值质控，原表有效格可能因冲突或缺键搁置。保留后的有效格才可用。无点值包括缺失、无效、删失和待判。预警可与其他状态重叠。重复组、组内格及冗余格分别计算，整行选优时另按行键核对。换算也包括换算后才判越界的格。","",
           "|指标|阶段|格数|缺失率|无效|删失|待判|无点值|预警|有效率|",
           "|---|---|"+"---:|"*8]
    operations=["","|指标|阶段|重复组|组内格|冗余格|冲突组|值换算|界限换算|单位疑点|",
                "|---|---|"+"---:|"*7]
    def rate(n,d):
        return f"{n}/{d} ({n/d:.2%})" if d else "无分母"
    for k,both in by_metric.items():
        for phase,label in (("input","原表"),("kept","保留")):
            v=both[phase]
            row=[quote(k),label,v["n"],rate(v["missing"],v["n"]),v["invalid"],v["censored"],v["review"],
                 v["no_point"],v["warn"],rate(v["valid"],v["n"])]
            lines.append("|"+"|".join(map(str,row))+"|")
            ops=[quote(k),label,v["groups"],v["members"],v["extra"],v["conflicts"],v["measured"],v["limits"],v["unknown_unit"]]
            operations.append("|"+"|".join(map(str,ops))+"|")
    return "\n".join(lines+operations)+"\n"


def decision_index(ledger):
    """Index evidence by event. Keep overlapping issue counts separate from row totals."""
    events={}
    for r in ledger:
        labels=[]
        if r["state"]!="valid":
            detail=r["comparator"] or r["reason"]
            labels.append(("state",r["state"]+"/"+detail))
        labels.extend(("flag",k) for k in r["flags"])
        if r["mode"]!="single":
            labels.append(("selection",r["mode"]+"/"+r["decision"]))
        for action in r["actions"]:
            if action in ("convert","convert_bound"):
                action+=f" {r['effective_unit']} → {r['target_unit']} (×{r['scale']}, offset {r['offset']})"
            labels.append(("action",action))
        for channel,label in labels:
            k=(r["metric"],r["field"],channel,label)
            if k not in events:
                events[k]=dict(metric=k[0],field=k[1],channel=channel,event=label,
                               cells=0,kept=0,usable=0,examples=[],basis=r["basis"])
            item=events[k]
            item["cells"]+=1
            item["kept"]+=int(r["disposition"]=="keep")
            item["usable"]+=r["usable"]
            if len(item["examples"])<3:
                item["examples"].append(dict(ref=r["ref"],source_id=r["source_id"]))
    return list(events.values())


def write_wide(path,ledger,c):
    rows={}
    fields=["record","source_id"]+["key."+k for k in c["key"]]
    for cell in c["cells"]:
        fields.extend(prefix+"."+cell["value"] for prefix in ("value","unit","comparator","bound","bound_unit","state","reason","flags","usable"))
    for r in ledger:
        if r["disposition"]=="keep":
            row=rows.setdefault(r["record"],dict(record=r["record"],source_id=r["source_id"],
                **{"key."+k:v for k,v in json.loads(r["key"]).items()}))
            for prefix,k in (("value","clean_value"),("unit","target_unit"),("state","state"),
                             ("comparator","comparator"),("bound","bound"),("bound_unit","bound_unit"),
                             ("reason","reason"),("flags","flags"),("usable","usable")):
                row[prefix+"."+r["field"]]=r[k]
    write_csv(path,list(rows.values()),fields)


def report(q, basis):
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
    lines.extend(["","## 保留后的质量与变更","",
                  f"变化或被排除的值单元共 {q['change_cells']} 个，涉及原记录 {q['change_records']} 条。changes.csv 每格至多一条，多个动作不重复计数。未变值的软告警另见 issues.csv。","",
                  impact_table(q["impact"])])
    lines.extend(["","## 输入列检查","",
                  "按原始记录计数。空白只指空串或全空格。缺失码按指标在上表另计。context 表示该列只保留在源快照中，请核对是否应作为分组键或输出列。",
                  "","|列名|角色|原始不同值|空白数|空白率|空白记录号示例|","|---|---|---:|---:|---:|---|"])
    for name,v in q["source_columns"].items():
        lines.append("|"+"|".join([quote(name),", ".join(v["roles"]),str(v["distinct"]),str(v["blank"]),
                                  f"{v['blank_rate']:.2%}",", ".join(map(str,v["first_blank_records"])) or "—"])+"|")
    if q["decision_index"]:
        lines.extend(["","## 按规则回查","",
                      "下列各项可重叠。selection 按组内值格计数，组数见前表。每项列前 3 个来源 ID 和格号，完整去向以 ledger.csv 为准。",
                      "","|指标与值列|类别|事件|涉及格|保留格|可用格|ID / 格号示例|","|---|---|---|---:|---:|---:|---|"])
        for item in q["decision_index"]:
            refs=", ".join(str(e["source_id"])+" / "+e["ref"] for e in item["examples"])
            cols=[item["metric"]+" · "+item["field"],item["channel"],item["event"],item["cells"],item["kept"],item["usable"],refs]
            lines.append("|"+"|".join(map(quote,cols))+"|")
    lines.extend(["","仅 usable=1 可进入相应指标的下游处理。其余请看 issues.csv 和 groups.csv。按 ref 可查 ledger.csv 中的原值与规则，再按 record 回查原始快照的逻辑记录。未对汇总值作插补、总体推断或跨指标合并。",""])
    return "\n".join(lines)


def emit(src, spec, out, capture=False):
    require(not out.exists(), f"destination exists: {out}. Choose a fresh directory")
    raw, conf = src.read_bytes(), spec.read_bytes()
    c = load(conf.decode("utf-8-sig"))
    enc = c.get("encoding","utf-8-sig")
    names, data, sep = table(raw,enc,c.get("delimiter"),allow_replacement=c.get("quarantine_replacement",False))
    validate(c,names)
    ledger, clean, dup, row_groups = build(data,c)
    quality = summary(ledger,len(data))
    quality["source_columns"]=source_columns(data,c)
    quality["decision_index"]=decision_index(ledger)
    quality["impact"]=impact(ledger)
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
        changes=list(change_rows(ledger))
        quality.update(change_cells=len(changes),change_records=len({x["ref"].split(":",1)[0] for x in changes}))
        write_csv(stage/"changes.csv",changes,"ref source_id field before after steps state reason flags disposition decision selected basis".split())
        del changes
        if row_groups:
            write_csv(stage/"row_groups.csv",row_groups)
            write_wide(stage/"wide.csv",ledger,c)
        write_csv(stage/"issues.csv",[r for r in ledger if needs_attention(r)], list(ledger[0]))
        write_csv(stage/"groups.csv",dup,["group","key","metric","mode","members","selected","decision"])
        write_csv(stage/"clean.csv",clean,["key."+k for k in c["key"]]+["metric","value","unit","comparator","bound","bound_unit","state","reason","flags","usable","warn","group","ref","source_id"])
        save(stage/"quality.json",quality)
        (stage/"report.md").write_bytes(report(quality,c["basis"]).encode())
        a=quality["all_cells"]
        save(stage/"manifest.json",dict(version=VERSION, python=sys.version.split()[0], encoding=enc, delimiter=sep,
                original=src.name, basis=c["basis"], randomness=None,
                status="review" if any(r["state"]=="review" or r["disposition"]=="hold" or
                                       set(r["flags"]) & {"unknown_unit","absent_unit"} for r in ledger) or not a["usable"] else "processed",
                steps=["strict_decode","validate_rules","normalize_qc","resolve_keys","reconcile"],
                sha256={p.name:digest(p.read_bytes()) for p in sorted(stage.iterdir())}))
        if not capture:
            del ledger, clean, dup, data, row_groups
        from verify import verify
        verify(stage)
        require(not out.exists(), "output path appeared during run")
        os.rename(stage,out)
    if capture:
        return data,ledger,quality
    return a


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode",required=True)
    p = sub.add_parser("inspect")
    p.add_argument("input",type=Path)
    p.add_argument("--encoding",default="utf-8-sig")
    p.add_argument("--delimiter")
    p.add_argument("--inventory",type=Path,help="Write every field/token/count and example location to a new CSV")
    p = sub.add_parser("run")
    for arg in ("input","rules","out"):
        p.add_argument(arg,type=Path)
    a=parser.parse_args()
    if a.mode == "inspect":
        print(js(inspect(a.input.read_bytes(),a.encoding,a.delimiter,a.inventory)))
    else:
        print(js(emit(a.input,a.rules,a.out)))


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
