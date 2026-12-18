"""Bundle a user-written solve(job) with the offline cleaning code and reproducible evidence."""
import argparse
import csv
import hashlib
import json
import shutil
import sys
import tempfile
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

TOOLS=Path(__file__).resolve().parent
# Allow the same core modules to run inside the standalone audit snapshot.
if str(TOOLS) not in sys.path:
    sys.path.insert(0,str(TOOLS))
import audit
import verify
from rules import decimal, require, unit_map

RUNTIME=audit.SCRIPTS+["pipeline.py","__init__.py"]


def inside(base, name):
    p=(base/name).resolve()
    require(base.resolve() in p.parents, "expected a path inside "+str(base)+": "+str(name))
    return p


def fingerprint(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""):
            h.update(block)
    return h.hexdigest()


def files(root):
    return {p.relative_to(root).as_posix():fingerprint(p)
            for p in sorted(root.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def copy_tools(root):
    dest=root/"scripts"
    dest.mkdir()
    for name in RUNTIME:
        shutil.copyfile(TOOLS/name,dest/name)


def why(r,c):
    """Human-readable reason alongside the original machine-readable state, flags and actions."""
    m=c["metrics"].get(r["metric"],{})
    parts=[]
    for k,v in r["key"].items():
        old=r["raw_key"][k]
        if v!=old:
            parts.append(f'{k}「{old}」→「{v}」')
    if r["metric"]!=r["raw_metric"]:
        parts.append(f'指标「{r["raw_metric"]}」→「{r["metric"]}」')
    for a in r["actions"]:
        if a.startswith("decode_"):
            parts.append(("原值" if a.startswith("decode_value") else "单位")+"逆转 "+a.split("_")[-1]+" 误解码")
        if a in ("strip_format","dictionary_recode","split_unit","trim_or_nfc","unit_label_only"):
            parts.append({"strip_format":"移除许可的不可见字符","dictionary_recode":"按字典还原词形",
                "split_unit":"拆出单位后缀","trim_or_nfc":"去外侧空白或统一 Unicode 组合形式",
                "unit_label_only":"只改单位标签，未换算数值"}[a])
    if r["raw_unit"]!=r["effective_unit"]:
        parts.append(f'单位「{r["raw_unit"]}」→「{r["effective_unit"]}」')
    if r["parsed"] and r["parsed"]!=r["raw_value"]:
        parts.append("解析为 "+r["parsed"])
    if r["scale"] and (decimal(r["scale"])!=1 or decimal(r["offset"])!=0):
        parts.append(f'{r["parsed"]} × {r["scale"]} + ({r["offset"]}) = {r["candidate"] or r["bound"]} {r["target_unit"]}')
    elif "unit_mapping" in r["actions"] and r["effective_unit"]!=r["target_unit"]:
        parts.append("等比例单位映射至 "+r["target_unit"])
    codes={"unknown_unit":"未获准的单位","absent_unit":"缺少单位","unit_disagreement":"单位列与后缀矛盾",
           "unknown_metric":"字典无此指标","unapproved_suffix":"未获准的单位后缀","unit_without_value":"仅有单位",
           "not_numeric":"整串不符合数值格式","bad_date":"日期不合法或不完整","ambiguous_date":"多种日期解释",
           "unknown_category":"字典未收录的类别","non_integer":"不满足整数要求","incomplete_key":"缺少业务键",
           "hard_qc":"未通过硬限","limit_unit_unresolved":"界限单位未决",
           "irreversible_text_damage":"原始字串无法唯一还原","damaged_value":"原值含 U+FFFD","damaged_unit":"单位含 U+FFFD"}
    for flag in r["flags"]:
        if flag in ("min","max","lt","gt","warn_min","warn_max"):
            op={"min":"低于下限","max":"超过上限","lt":"未严格小于","gt":"未严格大于",
                "warn_min":"低于预警线","warn_max":"高于预警线"}[flag]
            parts.append(f'{op} {m[flag]} {r["target_unit"]}')
        else:
            parts.append(codes.get(flag,flag))
    state=r["state"]
    if state=="missing":
        parts.append("缺失（"+r["reason"]+"），不插补")
    elif state=="censored":
        parts.append(("只保留界限 "+r["comparator"]+r["bound"]+" "+r["bound_unit"] if r["bound"]
                     else "原界限单位未决")+"，点值留空")
    elif state in ("review","invalid"):
        if r["reason"] not in r["flags"]:
            parts.append(codes.get(r["reason"],r["reason"]))
        parts.append(("待核" if state=="review" else "无效")+"，点值留空")
    elif r["warn"]:
        parts.append("预警，值仍有效")
    elif m.get("kind","number")=="number" and decimal(r["parsed"])==0 and decimal(r["scale"])!=0 and decimal(r["offset"])==0:
        parts.append("有效真零")
    else:
        parts.append("通过值质控")
    decision=r["decision"]
    if decision=="explicit_priority":
        p=c["priority"]
        parts.append("按 "+p["field"]+" 的优先序 "+" > ".join(map(str,p["order"]))+" 裁决")
    else:
        parts.append({"only_record":"键唯一","first_equivalent":"等价记录取首条",
                      "unique_valid_class":"唯一有效值类","unresolved_conflict":"同键冲突未解",
                      "incomplete_key":"不能可靠分组"}[decision])
    parts.append({"keep":"保留","superseded":"被 "+(r["chosen_id"] or r["selected"])+" 替代",
                  "hold":"搁置"}[r["disposition"]])
    return "，".join(parts)


class Batch:
    """Source-ordered typed records. No unknown or unselected value enters clean_value."""
    def __init__(self,name,path,captured,config):
        self.path=path
        self.raw,self.ledger,self.quality=captured
        self.rules=config
        self.source=str(name)
        for r in self.ledger:
            r["src"]=self.raw[r["record"]-1]
            r["key"]=json.loads(r["key"])
            r["raw_key"]=json.loads(r["raw_key"])
            r["where"]=f'{self.source}#{r["ref"]}'
            r["why"]=why(r,self.rules)
        self.kept=[r for r in self.ledger if r["disposition"]=="keep"]
        self.usable=[r for r in self.kept if r["usable"]]
        self.pending=[r for r in self.ledger if r["disposition"]=="hold" or r["state"]=="review"
                      or set(r["flags"]) & {"absent_unit","unknown_unit"}]
        self.groups=defaultdict(list)
        for r in self.ledger:
            if r["group_size"]>1:
                self.groups[r["group"]].append(r)
        self.stats=self.quality["all_cells"]
        self.impact=self.quality["impact"]
        require(len(self.usable)==self.stats["usable"] and len(self.kept)==self.stats["clean_rows"]
                and len(self.groups)==self.stats["duplicate_groups"],"batch counts disagree")

    def witnesses(self,location=None,examples=1):
        """Representative invertible calculations and decisions, without truncating the ledger."""
        def label(x):
            text=f'{x["source_id"]} ({x["where"]})'
            if location:
                text+=" "+x["src"][location]
            return text
        seen=defaultdict(int)
        for r in self.ledger:
            if not r["scale"] or not ({"convert","convert_bound"} & set(r["actions"])):
                continue
            k=r["metric"],r["effective_unit"],bool(r["bound"])
            if seen[k]<examples:
                y=r["bound"] or r["candidate"]
                value=(Fraction(y)-Fraction(r["offset"]))/Fraction(r["scale"])
                require(value==Fraction(r["parsed"]),r["ref"]+" inverse conversion")
                yield (f'{label(r)}　{"界限" if r["bound"] else "数值"}反算 '
                       f'({y} − ({r["offset"]})) ÷ {r["scale"]} = {r["parsed"]} {r["effective_unit"]}。'
                       f'依据 {r["basis"]}。')
            seen[k]+=1
        for g,members in self.groups.items():
            first=members[0]
            k=first["metric"],first["mode"],first["decision"]
            if seen[k]<examples:
                traces=[f'{label(x)} {x["priority"]} 值「{x["raw_value"]}」单位「{x["raw_unit"]}」' for x in members]
                winner=first["chosen_id"] or first["selected"] or "无"
                yield f'{g}　'+ "，".join(traces)+"。"+first["mode"]+"/"+first["decision"]+"，选中 "+winner+"。"
            seen[k]+=1

    def qc(self, examples=3, location=None):
        """Standalone Markdown for the complete selected population. Recompute for subsets."""
        a=self.stats
        q=self.quality
        quote=audit.quote
        def ident(r):
            return f'{r["source_id"]} ({r["where"]})'+(" "+r["src"][location] if location else "")
        lines=["## 清洗核算","",f'{self.source}。依据为 '+self.rules["basis"],"",
            f'原表 {len(self.raw)} 行，涉及 {len(self.ledger)} 格。保留 {len(self.kept)} 格，其中可用 {len(self.usable)} 格。'
            f'搁置 {a["disposition"].get("hold",0)} 格，替代 {a["disposition"].get("superseded",0)} 格。'
            f'变更或排除 {q["change_cells"]} 格，涉及 {q["change_records"]} 行。未插补或推断个体数据。',"",
            audit.impact_table(self.impact)]
        if "row_selection" in q:
            d=q["row_selection"]
            lines.append(f'按整行计算，保留 {d["kept"]} 行，替代 {d["superseded"]} 行，搁置 {d["held"]} 行。'
                         f'重复 {d["duplicates"]} 组，冲突 {d["conflicts"]} 组，未决 {d["unresolved"]} 组。\n')
        lines+=["## 规则与原格证据",""]
        for k,m in self.rules["metrics"].items():
            bounds=", ".join(key+"="+str(m[key]) for key in ("min","gt","max","lt","integer","warn_min","warn_max") if key in m)
            lines.append(f'- {quote(k)}　{quote(m.get("basis",self.rules["basis"]))}　{quote(m["unit"])} {bounds}')
        seen=defaultdict(int)
        for r in self.ledger:
            labels=[k for k in r["actions"] if k in ("convert","convert_bound","dictionary_recode","strip_format")
                    or k.startswith("decode_")]
            labels+=r["flags"]
            if r["state"] not in ("valid","review"):
                labels.append(r["state"]+"/"+(r["comparator"] or r["reason"]))
            keys=[(r["metric"],r["effective_unit"],event) for event in labels]
            if any(seen[k]<examples for k in keys):
                lines.append(f'- {ident(r)}　原值「{quote(r["raw_value"])}」 单位「{quote(r["raw_unit"])}」。{quote(r["why"])}')
            for k in keys:
                seen[k]+=1
        lines+=["","## 反算与去重样例",""]
        lines.extend("- "+quote(ex) for ex in self.witnesses(location,examples))
        if lines[-1]=="":
            lines.append("无非恒等换算或多成员组。")
        lines+=["","## 需复核的范围","",
                "列出搁置、待判、单位缺失或未知的原格。无效值另按上表统计。"]
        lines.extend("- "+ident(r)+"　"+quote(r["why"]) for r in self.pending)
        if not self.pending:
            lines.append("这些类别未检出待核记录。")
        return "\n".join(lines)+"\n"


class Job:
    def __init__(self,src,out,tmp,base,evidence):
        self.input,self.out,self.work,self.base=src,out,tmp,base
        self.case=verify.read_json(src/"case.json")
        self.inputs=files(src)
        self.keep_evidence=evidence
        self.checks=None
        self.support=set()
        self.batches={}
        self.tables={}

    def inventory(self):
        return "## 输入 SHA-256\n\n"+"\n".join("- "+k+"  "+v for k,v in self.inputs.items())+"\n"

    def config(self,name):
        self.support.add(name)
        return audit.load(inside(self.base,name).read_text(encoding="utf-8-sig"))

    def table(self,name,delimiter=None,encoding="utf-8-sig"):
        return audit.table(inside(self.input,name).read_bytes(),encoding,delimiter)[1]

    def units(self,name,metric="metric",source="from_unit",target="to_unit",scale="factor",
              offset=None,limits=None,basis=None,**dialect):
        """Compile exact metric × source-unit rules from documented columns. No inferred factors."""
        rows=self.table(name,**dialect)
        limits=limits or {}
        require(set(limits)<={"min","max","gt","lt","warn_min","warn_max"},"unsupported limit")
        cols={metric,source,target,scale,*limits.values()}
        if offset:cols.add(offset)
        if basis:cols.add(basis)
        require(cols<=set(rows[0]),"missing unit rule columns "+str(sorted(cols-set(rows[0]))))
        rules,entries,refs={},set(),defaultdict(list)
        for i,row in enumerate(rows,1):
            k,u,v=row[metric],row[source],row[target]
            tag=f"{name}#r{i}"
            require(k.strip() and (k,u) not in entries,"blank metric or duplicate dictionary key "+tag)
            entries.add((k,u))
            m=rules.setdefault(k,dict(unit=v,units={}))
            require(m["unit"]==v,"inconsistent target unit "+tag)
            factor=row[scale].strip()
            bias=row[offset].strip() if offset else "0"
            require(decimal(factor)!=0,"zero factor "+tag)
            decimal(bias)
            m["units"][u]=[factor,bias]
            for label,col in limits.items():
                s=row[col].strip()
                if s:
                    require(decimal(m.setdefault(label,s))==decimal(s),"conflicting limits "+tag+" "+label)
            refs[k].append(tag+(" "+row[basis] if basis else ""))
        for k,m in rules.items():
            unit_map(m)
            m["basis"]=", ".join(refs[k])
        return rules

    def clean(self,name,rules,tag="main",prepared=False):
        require(tag not in self.batches and Path(tag).name==tag and tag not in ("",".",".."),"invalid or repeated batch tag")
        cfg=self.config(rules) if isinstance(rules,str) else rules
        spec=self.work/(tag+".json")
        audit.save(spec,cfg)
        path=(self.out/"evidence" if self.keep_evidence else self.work)/tag
        captured=audit.emit(inside(self.work if prepared else self.input,name),spec,path,capture=True)
        b=Batch(name,path,captured,cfg)
        self.batches[tag]=b
        return b

    def new(self,name):
        p=inside(self.out,name)
        require(not p.exists(),"duplicate artifact "+str(name))
        p.parent.mkdir(parents=True,exist_ok=True)
        return p

    def csv(self,name,rows,columns=None,key=None,delimiter=","):
        """Write exact columns, reread the actual file and return its string rows."""
        rows=list(rows)
        if isinstance(columns,str):
            columns=columns.split()
        if isinstance(key,str):
            key=[key]
        fields=columns or (list(rows[0]) if rows else [])
        require(fields and all(k.strip() for k in fields) and len(set(fields))==len(fields),
                str(name)+" needs unique headers, including for zero rows")
        require(not key or set(key)<=set(fields),"unknown key "+str(key))
        path=self.new(name)
        with path.open("w",encoding="utf-8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=fields,delimiter=delimiter)
            w.writeheader()
            for r in rows:
                require(set(r)==set(fields),str(name)+" row does not match specified columns")
                w.writerow({k:audit.js(v) if isinstance(v,(list,dict)) else v for k,v in r.items()})
        with path.open(encoding="utf-8",newline="") as f:
            reader=csv.DictReader(f,delimiter=delimiter,strict=True)
            actual=list(reader)
            require(reader.fieldnames==list(fields) and len(actual)==len(rows),"CSV re-read failed")
        if key:
            keys={tuple(r[k] for k in key) for r in actual}
            require(len(keys)==len(actual) and all(x.strip() for row in keys for x in row),"blank or repeated key "+str(name))
        self.tables[str(name)]=len(actual)
        return actual

    def text(self,name,body):
        self.new(name).write_bytes(body.encode("utf-8"))

    def json(self,name,obj):
        audit.save(self.new(name),obj)


def run(solve, *, evidence=True, package=True, validate=True):
    """CLI entry for an adapter. Publish only after validation to a fresh/empty output directory."""
    cli=argparse.ArgumentParser()
    cli.add_argument("input",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    src,dst=args.input.resolve(),args.output.resolve()
    script=Path(solve.__code__.co_filename).resolve()
    require(src!=dst and src not in dst.parents,"do not write under the input directory")
    require((src/"case.json").is_file(),"missing case.json")
    require(not dst.exists() or (dst.is_dir() and not any(dst.iterdir())),"choose a new or empty output directory")
    dst.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix=".build-",dir=dst) as tmp:
        stage=Path(tmp)/"publish"
        stage.mkdir()
        j=Job(src,stage,Path(tmp),script.parent,evidence)
        result=solve(j)
        require(isinstance(result,dict),"solve(job) must return the result object")
        result.setdefault("case_id",j.case["case_id"])
        require(type(result["case_id"]) is type(j.case["case_id"]) and result["case_id"]==j.case["case_id"],"case_id")
        if package:
            shutil.copyfile(script,j.new("rerun.py"))
            copy_tools(stage)
            for name in sorted(j.support):
                shutil.copyfile(inside(script.parent,name),j.new(name))
        j.json("result.json",result)
        require(files(src)==j.inputs,"source changed during execution")
        validation={"manual_review":["custom contract assertions in solve(job)"]}
        if validate:
            checks=None
            folder=None
            if j.checks:
                checks=Path(tmp)/"delivery-checks.json"
                audit.save(checks,j.checks)
                if any("match" in a for a in j.checks.get("tables",[])):
                    require(len(j.batches)==1,"match requires a single audit")
                    folder=next(iter(j.batches.values())).path
            validation=verify.contract(src/"case.json",stage/"result.json",checks,folder)
        if evidence:
            j.json("evidence/run.json",dict(version=audit.VERSION,python=sys.version.split()[0],
                inputs=j.inputs,outputs=files(stage),tables=j.tables,validation=validation,
                sources={name:batch.source for name,batch in j.batches.items()},
                status=result.get("status"),case_id=result["case_id"],
                replay="python3 -B rerun.py INPUT NEW_OUTPUT" if package else None,checks=j.checks))
        publish=sorted(stage.iterdir(),key=lambda p:p.name=="result.json")
        require(not any((dst/p.name).exists() for p in publish),"output conflict")
        for path in publish:
            path.rename(dst/path.name)
        print(audit.js({"case_id":result["case_id"],"tables":j.tables,"manual_review":validation["manual_review"][:12],
                        "empty_or_null":validation.get("empty_or_null",[])[:12],
                        "omitted_optional":validation.get("omitted_optional",[])[:12]}))


def initialize(src,dst):
    require(src.is_dir() and not dst.exists() and src.resolve() not in dst.resolve().parents,
            "use an input directory and a fresh work directory outside it")
    spec=verify.read_json(src/"case.json")
    inventory=files(src)
    dst.mkdir(parents=True)
    copy_tools(dst)
    (dst/"rerun.py").write_bytes(('from scripts import run\n\n'
        'def solve(j):\n    raise NotImplementedError("Implement the actual work order before running")\n\n'
        'if __name__ == "__main__":\n    run(solve)\n').encode())
    audit.save(dst/"input-sha256.json",inventory)
    print(audit.js(dict(case_id=spec["case_id"],files=list(inventory)[:60],count=len(inventory),
                        driver=str(dst/"rerun.py"),contract=spec["output_contract"])))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Initialize a portable work folder with the offline runtime.")
    parser.add_argument("command",choices=["init"])
    parser.add_argument("input",type=Path)
    parser.add_argument("work",type=Path)
    args=parser.parse_args()
    initialize(args.input,args.work)
