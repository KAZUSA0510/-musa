"""Check the supplied contract without inventing domain answers or remapping fields."""
import csv
import json
from pathlib import Path
from audit import load, sha, checked


def required(c):
    def fields(seq):
        if isinstance(seq,dict):
            return list(seq)
        if isinstance(seq,str):
            return [seq]
        return [v if isinstance(v,str) else v.get("name",v.get("field",v.get("key")))
                for v in seq if isinstance(v,str) or isinstance(v,dict) and v.get("required",True)]
    if isinstance(c,list):
        return [v for v in fields(c) if v]
    if not isinstance(c,dict):
        return []
    need=[]
    for k in ("required","required_fields","required_keys","required_output_fields"):
        if isinstance(c.get(k),(str,list,dict)):
            need.extend(fields(c[k]))
    if not need:
        need.extend(fields(c.get("fields",c.get("properties",{}))))
    for k in ("schema","result_schema","json_schema","result.json"):
        need.extend(required(c.get(k)))
    if not need and not any(k in c for k in ("properties","fields","required","type","schema","required_files")):
        need=[k for k in c if k not in ("description","instructions","format","files","artifacts","example")]
    return list(dict.fromkeys(k for k in need if isinstance(k,str)))


def verify(root,out,evidence):
    errors=[]
    notices=[]
    case=load(root/"case.json")
    c=case.get("output_contract")
    try:
        def bad(v):
            raise ValueError("nonfinite "+str(v))
        def pairs(items):
            d=dict(items)
            if len(d)!=len(items):
                raise ValueError("duplicate JSON key")
            return d
        result=json.loads((out/"result.json").read_text(encoding="utf-8-sig"),
                          parse_constant=bad,object_pairs_hook=pairs)
        json.dumps(result,allow_nan=False)
        if not isinstance(result,dict):
            raise ValueError("result.json must contain an object")
        if "case_id" not in case or result.get("case_id")!=case["case_id"]:
            errors.append("case_id mismatch")
        need=required(c)
        print("Review actual contract. Detected fields",need)
        if not need:
            notices.append("no explicit required fields detected; inspect original")
        for k in need:
            if k not in result:
                errors.append("missing key "+k)
            elif result[k] in ("",None,[],{}):
                notices.append("empty or null; verify rationale for "+k)
        if isinstance(c,dict):
            for f in c.get("required_files",[]):
                if isinstance(f,dict):
                    f=f.get("path",f.get("name"))
                if not f or not isinstance(f,str):
                    notices.append("inspect required_files manually")
                    continue
                path=f.removeprefix("/app/output/")
                try:
                    if not checked(out,path).stat().st_size:
                        errors.append("empty "+path)
                except (FileNotFoundError,ValueError):
                    errors.append("missing file "+path)
            for schema in [c,c.get("schema"),c.get("result_schema"),c.get("json_schema")]:
                if isinstance(schema,dict) and "properties" in schema:
                    if '"$ref"' in json.dumps(schema):
                        notices.append("validate $ref locally with supplied schema resources")
                        continue
                    try:
                        import jsonschema
                        jsonschema.validate(result,schema)
                    except ImportError:
                        notices.append("jsonschema unavailable; verify type and nested requirements manually")
                    except Exception as exc:
                        errors.append("schema: "+str(exc)[:350])
    except Exception as e:
        errors.append("result: "+str(e))
    if evidence:
        a=load(evidence/"analysis.json")
        if case.get("case_id")!=a["case_id"]:
            errors.append("analysis case_id mismatch")
        template=evidence/"delivery/template.json"
        if template.is_file():
            from compose import expand
            refs=[]
            regenerated=expand(load(template),a,refs)
            regenerated.setdefault("case_id",a["case_id"])
            if regenerated!=load(out/"result.json"):
                errors.append("result.json differs from delivery/template.json and analysis")
            if load(evidence/"delivery/bindings.json")!=dict(links=refs,analysis_sha256=sha(evidence/"analysis.json")):
                errors.append("binding list or analysis fingerprint mismatch")
        for rel,digest in load(evidence/"hashes.json").items():
            if not (evidence/rel).is_file() or sha(checked(evidence,rel))!=digest:
                errors.append("changed or absent "+rel)
        if a["jobs"] and (evidence/"clean.csv").is_file():
            try:
                from recheck import crosscheck
                errors.extend(crosscheck(evidence))
            except Exception as e:
                errors.append("cannot recompute sample statistics: "+str(e))
        if a["status"]!="ok":
            notices.append("review partial analysis "+str(a["issues"]))
        for key,v in a["jobs"].items():
            if "flow" not in v:
                continue
            path=evidence/"jobs"/key
            with (path/"membership.csv").open(encoding="utf8",newline="") as f:
                rows=list(csv.DictReader(f))
            ids=[r["row"] for r in rows if r["included"]=="1"]
            if len(set(ids))!=v["flow"]["used_rows"] or len(rows)!=a["quality"]["kept_n"]:
                errors.append("membership mismatch "+key)
            if ids:
                with (path/"sample.csv").open(encoding="utf8",newline="") as f:
                    samples=list(csv.DictReader(f))
                if sorted(ids)!=sorted(s["_audit_row"] for s in samples):
                    errors.append("sample identity mismatch "+key)
            if "primary" in v:
                m=v["primary"]
                if not 0<=m["p"]<=m["p_holm"]<=1:
                    errors.append("p out of range "+key)
                if m["effect"] in ("mean difference","conditional slope") and m["ci"]:
                    lo,hi=m["ci"]
                    if (lo>0 or hi<0)!=(m["p"]<a["options"]["alpha"]):
                        errors.append("unadjusted CI/test disagreement "+key)
    for s in notices:
        print("REVIEW",s)
    for s in errors:
        print("ERROR",s)
    print(len(errors),"blocking errors;",len(notices),"review notices. Check field meanings, units, numbers and files manually.")
    return 2 if errors else 0
