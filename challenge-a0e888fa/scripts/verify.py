"""Read artifacts back from disk, check source coverage, values and totals."""
import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path


def check(condition, where):
    if not condition:
        raise ValueError("verification failed: " + str(where))


def read_json(path, exact=False):
    def obj(items):
        d=dict(items)
        check(len(d)==len(items), f"duplicate JSON key in {path}")
        return d
    def num(v):
        n=float(v)
        check(math.isfinite(n), "nonfinite JSON")
        return n
    return json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=obj,
                      parse_float=str if exact else num,parse_constant=num)


def verify(root):
    def get(name):
        with (root/name).open(encoding="utf-8",newline="") as f:
            return list(csv.DictReader(f,strict=True))
    meta=read_json(root/"manifest.json")
    from audit import build, load, table, js, report, change_rows, source_columns, decision_index, impact
    from rules import validate, unit_map
    conf=load((root/"rules.json").read_text(encoding="utf-8-sig"))
    files=set("source.csv rules.json ledger.csv clean.csv changes.csv issues.csv groups.csv quality.json report.md audit.py rules.py verify.py delivery.py".split())
    if conf.get("selection")=="row":
        files.update(["row_groups.csv","wide.csv"])
    check(files==set(meta["sha256"]), "manifest coverage")
    for f in files:
        check(hashlib.sha256((root/f).read_bytes()).hexdigest()==meta["sha256"][f],f+" digest")
    enc=conf.get("encoding","utf-8-sig")
    names,data,sep=table((root/"source.csv").read_bytes(),enc,conf.get("delimiter"),
                         allow_replacement=conf.get("quarantine_replacement",False))
    check((enc,sep,conf["basis"])==(meta["encoding"],meta["delimiter"],meta["basis"]),"source settings")
    validate(conf,names)
    coefficients={k:unit_map(m) for k,m in conf["metrics"].items()}
    # Rebuild from the frozen input. A candidate, its copied scale and the net
    # table can agree with one another while all three disagree with the rules.
    expected_rows, expected_clean, _, expected_groups = build(data,conf)
    def serialized(row):
        return {k:js(v) if isinstance(v,(dict,list)) else str(v) for k,v in row.items()}
    ledger=get("ledger.csv")
    clean=get("clean.csv")
    issues=get("issues.csv")
    dup=get("groups.csv")
    q=read_json(root/"quality.json")
    expected={f"r{i}:{cell['value']}":(i,row,cell) for i,row in enumerate(data,1) for cell in conf["cells"]}
    check(q["input_records"]==len(data) and len(ledger)==len(expected)==len(data)*len(conf["cells"]), "coverage")
    check(len(set(r["ref"] for r in ledger))==len(ledger), "duplicate references")
    for r,canonical in zip(ledger,expected_rows):
        truth=serialized(canonical)
        if r!=truth:
            diff=sorted(k for k in truth if r.get(k)!=truth[k])
            check(False,canonical["ref"]+" differs from source replay "+str(diff))
    check([r["ref"] for r in clean]==[r["ref"] for r in expected_clean],"selected ref order")
    check(q["source_columns"]==source_columns(data,conf),"source column profile")
    check(q["decision_index"]==decision_index(expected_rows),"decision index")
    check(q["impact"]==impact(expected_rows),"pre/post impact")
    changes=get("changes.csv")
    check(changes==list(change_rows(expected_rows)),"changes replay")
    check(len(changes)==q["change_cells"] and len({x["ref"].split(":",1)[0] for x in changes})==q["change_records"],"change coverage")
    del changes
    del expected_rows, expected_clean
    kept, groups, buckets, attention = {}, defaultdict(list), defaultdict(list), []
    bykey={}
    for r in ledger:
        ref=r["ref"]
        i,row,cell=expected[ref]
        check(r["record"]==str(i) and r["field"]==cell["value"] and r["raw_value"]==row[cell["value"]],ref+" raw")
        check(r["raw_unit"]==(row[cell["unit_col"]] if "unit_col" in cell else cell["unit"]),ref+" unit")
        check(r["raw_metric"]==(row[cell["metric_col"]] if "metric_col" in cell else cell["metric"]),ref+" metric")
        check(json.loads(r["raw_key"])=={k:row[k] for k in conf["key"]},ref+" key")
        check(r["source_id"]==(row[conf["id"]] if "id" in conf else str(i)),ref+" id")
        if r["scale"]:
            factor,offset=coefficients[r["metric"]][r["effective_unit"]]
            check(Fraction(factor)==Fraction(r["scale"]) and Fraction(offset)==Fraction(r["offset"]),ref+" rule coefficients")
            value=r["bound"] if r["state"]=="censored" else r["candidate"]
            check(Fraction(r["parsed"])*Fraction(factor)+Fraction(offset)==Fraction(value),ref+" scale")
        if r["bound"]:
            check(r["state"]=="censored" and r["bound_unit"]==r["target_unit"] and
                  not r["candidate"] and r["reason"]==r["comparator"]+r["bound"],ref+" bound")
        if r["state"]=="valid":
            spec=conf["metrics"][r["metric"]]
            check(r["target_unit"]==spec["unit"] and r["candidate"]!="",ref+" missing measurement")
            if spec.get("kind","number")=="number":
                value=Fraction(r["candidate"])
                for k,op in [("min",Fraction.__ge__),("max",Fraction.__le__),("gt",Fraction.__gt__),("lt",Fraction.__lt__)]:
                    if k in spec:
                        check(op(value,Fraction(str(spec[k]))),ref+" limit "+k)
                check(not spec.get("integer") or value.denominator==1,ref+" integer")
        use=r["state"]=="valid" and r["disposition"]=="keep"
        check(r["usable"]==str(int(use)) and r["clean_value"]==(r["candidate"] if use else ""),ref+" leakage")
        check(r["warn"]==str(int(any(k.startswith("warn_") for k in json.loads(r["flags"])))),ref+" warning")
        if r["disposition"]=="keep":
            kept[ref]=r
        if r["flags"]!="[]" or r["state"]!="valid" or r["mode"] in ("unkeyed","conflict"):
            attention.append(r)
        pair=(r["key"],r["metric"])
        if r["mode"]!="unkeyed":
            check(bykey.setdefault(pair,r["group"])==r["group"],ref+" split key")
        groups[r["group"]].append(r)
        buckets["by_field",r["field"]].append(r)
        buckets["by_metric",r["metric"]].append(r)
    check(attention==issues, "issues coverage")
    if conf.get("selection")=="row":
        by_record=defaultdict(list)
        for r in ledger:
            by_record[int(r["record"])].append(r)
        rg=get("row_groups.csv")
        check(rg==[serialized(r) for r in expected_groups],"row group replay")
        seen=[]
        totals=Counter()
        for g in rg:
            ids=json.loads(g["records"])
            seen.extend(ids)
            check(json.loads(g["source_ids"])==[by_record[i][0]["source_id"] for i in ids],"row origins")
            totals["duplicates"]+=int(len(ids)>1)
            totals["conflicts"]+=int(g["mode"]=="conflict")
            totals["unresolved"]+=int(g["mode"]=="conflict" and not g["selected_record"])
            for i in ids:
                state="hold" if not g["selected_record"] else ("keep" if str(i)==g["selected_record"] else "superseded")
                totals[state]+=1
                for r in by_record[i]:
                    check(r["disposition"]==state and r["key"]==g["key"] and r["mode"]==g["mode"] and
                          r["decision"]==g["decision"] and r["selected"]==(f"r{g['selected_record']}:{r['field']}" if g["selected_record"] else ""),"row selection")
        check(sorted(seen)==list(range(1,len(data)+1)), "row group coverage")
        wide=get("wide.csv")
        check([int(w["record"]) for w in wide]==sorted({int(r["record"]) for r in kept.values()}),"wide coverage")
        for w in wide:
            for r in by_record[int(w["record"])]:
                check(w["source_id"]==r["source_id"] and all(w["key."+k]==v for k,v in json.loads(r["key"]).items()),"wide id")
                for prefix,k in (("value","clean_value"),("unit","target_unit"),("state","state"),
                                 ("comparator","comparator"),("bound","bound"),("bound_unit","bound_unit"),
                                 ("reason","reason"),("flags","flags"),("usable","usable")):
                    check(w[prefix+"."+r["field"]]==r[k],"wide "+r["ref"])
        check(q["row_selection"]==dict(kept=totals["keep"],held=totals["hold"],superseded=totals["superseded"],
              unresolved=totals["unresolved"],
              duplicates=totals["duplicates"],conflicts=totals["conflicts"]), "row totals")
    check(len(kept)==len(clean) and {r["ref"] for r in clean}==set(kept),"clean coverage")
    for r in clean:
        src=kept[r["ref"]]
        check(all(r[k]==src[k] for k in ("metric","state","flags","reason","group","source_id","usable","warn","comparator","bound","bound_unit")),r["ref"]+" carried fields")
        check(all(r["key."+k]==v for k,v in json.loads(src["key"]).items()),"clean key")
        check((r["value"],r["unit"])==(src["clean_value"],src["target_unit"]),"clean value")
    multi={r["group"]:r for r in dup}
    check(len(multi)==len(dup) and set(multi)=={k for k,g in groups.items() if len(g)>1},"duplicate groups")
    for gid,rows in groups.items():
        winners=[r["ref"] for r in rows if r["ref"] in kept]
        check(len(winners)<=1 and len({(r["key"],r["metric"]) for r in rows})==1,gid+" winner or identity")
        for r in rows:
            check(int(r["group_size"])==len(rows) and r["selected"]==(winners or [""])[0],gid+" selection")
            check(r["chosen_id"]==(kept[winners[0]]["source_id"] if winners else ""),gid+" selected source ID")
            check(r["disposition"]==("keep" if r["ref"] in winners else ("superseded" if winners else "hold")), gid+" disposition")
            if len(rows)>1:
                check(all(multi[gid][k]==r[k] for k in ("key","metric","selected","decision","mode")),gid+" duplicate metadata")
        if len(rows)>1:
            check(json.loads(multi[gid]["members"])==[r["ref"] for r in rows],gid+" membership")
    issue_ids={r["ref"] for r in issues}
    def counts(rows, label):
        holds=[r for r in rows if r["ref"] in kept]
        n=len(rows)
        s=Counter(r["state"] for r in rows)
        post=Counter(kept[r["ref"]]["state"] for r in holds)
        counts=dict(cells=n,states=s,reasons=Counter(r["reason"] for r in rows),
                    flags=Counter(x for r in rows for x in json.loads(r["flags"])),
                    actions=Counter(x for r in rows for x in json.loads(r["actions"])),
                    missing_rate=s["missing"]/n, duplicate_groups=len(set(r["group"] for r in rows)&set(multi)),
                    conflict_groups=len({r["group"] for r in rows if r["mode"]=="conflict"}),
                    unresolved_groups=len({r["group"] for r in rows if r["mode"]=="conflict" and not r["selected"]}),
                    disposition=Counter(r["disposition"] for r in rows),clean_rows=len(holds),
                    usable=sum(bool(r["clean_value"]) for r in rows),clean_missing=sum(r["state"]=="missing" for r in holds),
                    clean_missing_rate=post["missing"]/len(holds) if holds else None,post_states=post,
                    reassigned_or_removed=sum(r["disposition"]!="keep" for r in rows),
                    clean_blank=sum(not r["clean_value"] for r in holds),attention=sum(r["ref"] in issue_ids for r in rows))
        return counts
    check(counts(ledger,"all")==q["all_cells"],"global counts")
    for b in ("by_field","by_metric"):
        check({k:counts(rows,k) for (branch,k),rows in buckets.items() if branch==b}==q[b],b)
    for metric,pair in q["impact"].items():
        v=q["by_metric"][metric]
        for phase,states,n in (("input",v["states"],v["cells"]),("kept",v["post_states"],v["clean_rows"])):
            a=pair[phase]
            check(a["n"]==n==a["valid"]+a["no_point"] and
                  all(a[name]==states.get(name,0) for name in ("valid","missing","invalid","censored","review"))
                  and a["extra"]==a["members"]-a["groups"],metric+" "+phase+" impact balance")
        check(pair["kept"]["valid"]==v["usable"] and pair["kept"]["groups"]==0 and
              pair["input"]["groups"]==v["duplicate_groups"],metric+" impact groups")
    check((root/"report.md").read_bytes()==report(q,conf["basis"]).encode(),"report")
    return dict(checked=True,records=len(data),cells=len(ledger),clean=len(clean),groups=len(dup),attention=len(issues),status=meta["status"])


def contract(case, output, checks=None, audit=None):
    from delivery import check_files, check_result, file_declarations
    result=read_json(output)
    spec=read_json(case)
    report=check_result(spec,result)
    filenames,manual=file_declarations(spec["output_contract"])
    if filenames:
        report["required_files"]=check_files(output.parent,result,{"files":filenames})["sha256"]
    if isinstance(spec["output_contract"],dict) and "required_files" in spec["output_contract"]:
        report["manual_review"]=[x for x in report["manual_review"] if x!="$ required_files"]
    report["manual_review"].extend(manual)
    if audit is not None:
        check(checks is not None, "--audit requires --checks")
        report["audit"]=verify(audit)
    if checks is not None:
        report["artifacts"]=check_files(output.parent,result,read_json(checks),audit)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("path",type=Path,help="audit directory, or case.json followed by result.json")
    p.add_argument("result",nargs="?",type=Path)
    p.add_argument("--checks",type=Path,help="Artifact and count mapping from the work order")
    p.add_argument("--audit",type=Path,help="Replay this audit before keyed comparisons with the delivered tables")
    args=p.parse_args()
    if args.checks and not args.result:
        p.error("--checks requires case.json and result.json")
    if args.audit and not args.checks:
        p.error("--audit requires --checks")
    try:
        print(json.dumps(contract(args.path,args.result,args.checks,args.audit) if args.result else verify(args.path), ensure_ascii=False))
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
