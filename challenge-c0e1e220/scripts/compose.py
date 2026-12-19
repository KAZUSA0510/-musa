"""Materialize case-specific JSON from an authored template and bind numeric facts to analysis.json."""
import argparse
from pathlib import Path
import math
import shutil
import sys
from audit import load,save,sha
from contract import verify


def expand(v, data, refs, loc=()):
    if isinstance(v,dict) and set(v)=={"$stat"}:
        keys=v["$stat"]
        if isinstance(keys,str):
            keys=keys.split(".")
        if not isinstance(keys,list) or not keys:
            raise ValueError("use a dot path or array of literal keys for $stat")
        r=data
        for key in keys:
            r=r[int(key)] if isinstance(r,list) else r[key]
        refs.append(dict(output=list(loc),source=keys))
        return r
    if isinstance(v,dict):
        return {k:expand(x,data,refs,loc+(k,)) for k,x in v.items()}
    if isinstance(v,list):
        return [expand(x,data,refs,loc+(i,)) for i,x in enumerate(v)]
    return v


def build(template, evidence, out, root, check=False):
    doc=load(template)
    data=load(evidence/"analysis.json")
    refs=[]
    result=expand(doc,data,refs)
    if not isinstance(result,dict):
        raise ValueError("expected object at root of result")
    result.setdefault("case_id",data["case_id"])
    if result["case_id"]!=data["case_id"]:
        raise ValueError("case ID mismatch")
    target=out/"result.json"
    if check:
        if load(target)!=result:
            raise ValueError("result differs from recomputed template")
    else:
        out.mkdir(exist_ok=True,parents=True)
        if target.exists():
            raise FileExistsError("preserve existing result first or use --check")
        folder=evidence/"delivery"
        folder.mkdir(exist_ok=True)
        save(folder/"template.json",doc)
        save(folder/"bindings.json",dict(links=refs,analysis_sha256=sha(evidence/"analysis.json")))
        save(target,result)
    print(len(refs),"bindings resolved")
    return verify(root,out,evidence)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("template",type=Path)
    p.add_argument("evidence",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--input",type=Path,default=Path("/input"))
    p.add_argument("--check",action="store_true")
    a=p.parse_args()
    sys.exit(build(a.template,a.evidence,a.out,a.input,a.check))
