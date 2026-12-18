"""Small offline checker for a case's declared result and user-mapped artifacts."""
import csv
import hashlib
from decimal import Decimal
import re

TYPES = {"string": str, "integer": int, "number": (int,float), "array": list,
         "object": dict, "boolean": bool, "null": type(None)}
ALIASES = {"str":"string", "int":"integer", "float":"number", "list":"array", "dict":"object", "bool":"boolean"}


def require(ok, message):
    if not ok:
        raise ValueError("delivery: "+message)


def same(a,b):
    return type(a) is type(b) and a==b


def names(items):
    if isinstance(items,dict):
        return list(items)
    require(isinstance(items,list), "inspect non-list field specification manually")
    out=[x if isinstance(x,str) else x.get("name",x.get("field")) if isinstance(x,dict) else None for x in items]
    require(all(isinstance(x,str) and x for x in out), "unrecognized field list; inspect manually")
    return out


def contract_form(form):
    if isinstance(form, list):
        return {"type":"object","required":names(form),
                "properties":{k:x for k,x in zip(names(form),form) if isinstance(x,dict)}}
    require(isinstance(form,dict) and form, "free-text or empty output_contract; inspect manually")
    if isinstance(form.get("properties"),dict):
        return form
    if isinstance(form.get("fields"),(list,dict)):
        f=form["fields"]
        return {"type":"object","required":names(form.get("required_fields", form.get("required",f))),
                "properties": f if isinstance(f,dict) else dict(zip(names(f),f))}
    for tag in ("required_fields","required"):
        if isinstance(form.get(tag),(list,dict)):
            return contract_form(form[tag]) if isinstance(form[tag],list) else {
                "type":"object","required":names(form[tag]),"properties":form[tag]}
    return {"type":"object","required":list(form),"properties":form}


def check_result(spec, result):
    require(isinstance(result,dict) and "case_id" in result and "case_id" in spec and
            same(spec["case_id"],result["case_id"]), "case_id or its type differs")
    schema=contract_form(spec["output_contract"])
    manual=set()
    missing_optional=[]
    def visit(value, rule, at):
        if isinstance(rule,str):
            kind=ALIASES.get(rule,rule)
            if kind not in TYPES:
                manual.add(at+" description")
                return
            rule={"type":kind}
        if not isinstance(rule,dict):
            manual.add(at+" non-schema declaration")
            return
        unknown=set(rule)-{"type","properties","required","items","enum","const","minItems","maxItems",
                           "minimum","maximum","minLength","maxLength","additionalProperties","title",
                           "name","field","description","$schema","examples","default"}
        if unknown:
            manual.add(at+" "+",".join(sorted(unknown)))
        kinds=rule.get("type", "object" if "properties" in rule else "array" if "items" in rule else None)
        if kinds is not None:
            kinds=kinds if isinstance(kinds,list) else [kinds]
            require(all(isinstance(k,str) for k in kinds),at+" ambiguous type")
            kinds=[ALIASES.get(k,k) for k in kinds]
            if not all(k in TYPES for k in kinds):
                manual.add(at+" unknown type")
            else:
                require(any(isinstance(value,TYPES[k]) and (type(value)!=bool or k=="boolean") for k in kinds),
                        f"{at} expected {kinds}, got {type(value).__name__}")
        if "enum" in rule:
            require(any(same(value,item) for item in rule["enum"]),at+" enum")
        if "const" in rule:
            require(same(value,rule["const"]),at+" const")
        if isinstance(value,dict):
            props=rule.get("properties",{})
            required=rule.get("required",[])
            if type(required)==bool:
                required=[]
            required=set(names(required)) | {k for k,v in props.items() if isinstance(v,dict) and v.get("required") is True}
            require(required<=value.keys(),at+" missing "+str(sorted(required-value.keys())))
            if rule.get("additionalProperties") is False:
                require(not set(value)-set(props),at+" undeclared "+str(sorted(set(value)-set(props))))
            elif isinstance(rule.get("additionalProperties"),dict):
                for k in set(value)-set(props):
                    visit(value[k],rule["additionalProperties"],at+"/"+k)
            for k,desc in props.items():
                if k in value:
                    visit(value[k],desc,at+"/"+k)
                else:
                    missing_optional.append(at+"/"+k)
        if isinstance(value,list):
            if "items" in rule:
                for i,item in enumerate(value):
                    visit(item,rule["items"],at+"/"+str(i))
            require(rule.get("minItems",0)<=len(value)<=rule.get("maxItems",len(value)),at+" array size")
        if isinstance(value,str):
            require(rule.get("minLength",0)<=len(value)<=rule.get("maxLength",len(value)),at+" length")
        if type(value) in (int,float):
            require(rule.get("minimum",value)<=value<=rule.get("maximum",value),at+" range")
    visit(result,schema,"$")
    fields=sorted(set(schema.get("properties",{}))|set(names(schema.get("required",[]))))
    require(fields,"no recognizable result keys")
    return dict(checked="case_id, declared names and supported constraints", fields=fields,
                empty_or_null=[k for k in fields if k in result and result[k] in (None,"",[],{})],
                omitted_optional=missing_optional, manual_review=sorted(manual))


def pointer(obj,path):
    require(isinstance(path,str) and path.startswith("/"),"expected JSON pointer: "+str(path))
    for part in path[1:].split("/"):
        key=part.replace("~1","/").replace("~0","~")
        if isinstance(obj,list):
            require(key.isascii() and key.isdigit() and int(key)<len(obj),"missing "+path)
            obj=obj[int(key)]
        else:
            require(isinstance(obj,dict) and key in obj,"missing "+path)
            obj=obj[key]
    return obj


def match_projection(audit, path, header, rows, key, match):
    """A one-to-one join back to a verified audit table. Row order is irrelevant."""
    require(audit is not None, "match requires --audit DIR")
    require(isinstance(match,dict) and not set(match)-{"source","where","map","decimal"},"invalid match")
    table=match.get("source","clean.csv")
    require(table in ("clean.csv","wide.csv","ledger.csv","changes.csv","issues.csv",
                      "groups.csv","row_groups.csv"), "unsupported audit table")
    source=audit/table
    require(source.is_file() and not source.is_symlink(), "missing audit table "+table)
    mapping=match.get("map",{k:k for k in header})
    where=match.get("where",{})
    numeric=match.get("decimal",[])
    require(isinstance(mapping,dict) and set(mapping)<=set(header) and key and set(key)<=set(mapping),
            "match needs a unique key and a map from final to audit columns")
    require(isinstance(numeric,list) and set(numeric)<=set(mapping) and not set(key)&set(numeric),
            "match decimal columns must be mapped non-keys")
    require(isinstance(where,dict) and all(isinstance(v,str) for v in where.values()),"match filter needs strings")
    expected={}
    with source.open(encoding="utf-8",newline="") as f:
        reader=csv.DictReader(f,strict=True)
        require(set(mapping.values())|set(where)<=set(reader.fieldnames or []), "missing audit column in "+table)
        for row in reader:
            if not all(row[k]==v for k,v in where.items()):
                continue
            ident=tuple(row[mapping[k]] for k in key)
            require(all(v.strip() for v in ident) and ident not in expected,
                    "ambiguous audit identity, use ref or a composite key: "+str(ident))
            expected[ident]=row
    # Numeric comparison is opt-in. Empty means empty, never zero. Text keys keep leading zeroes.
    number=re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
    for row in rows:
        ident=tuple(row[k] for k in key)
        ref=expected.pop(ident,None)
        require(ref is not None, f"{path.name} extra identity {ident}")
        for col,original in mapping.items():
            got,want=row[col],ref[original]
            if col in numeric and (got or want):
                same_value=number.fullmatch(got) and number.fullmatch(want) and Decimal(got)==Decimal(want)
            else:
                same_value=got==want
            require(same_value, f"{path.name} identity {ident} column {col} differs from {table}/{original}")
    if expected:
        raise ValueError(f"{path.name} missing {len(expected)} identities, first {next(iter(expected))}")
    return dict(matched=len(rows),source=table,matched_columns=list(mapping),
                unchecked_columns=[k for k in header if k not in mapping])


def check_files(root,result,checks,audit=None):
    """Only paths explicitly declared by the case adapter. No inferred filenames."""
    require(isinstance(checks,dict) and checks and not set(checks)-{"paths","files","tables"},"unknown checks")
    root=root.resolve()
    hashes={}
    def locate(label):
        require(isinstance(label,str) and label.strip(),"empty filename")
        path=(root/label).resolve()
        require(root in path.parents and path.is_file() and path.stat().st_size>0, "absent, empty or out of scope "+label)
        hashes[path.relative_to(root).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
        return path
    for key in checks:
        require(isinstance(checks[key],list),key+" must be a list")
    for path in checks.get("files",[]):
        locate(path)
    for ptr in checks.get("paths",[]):
        labels=pointer(result,ptr)
        if not isinstance(labels,list):
            labels=[labels]
        require(labels,"empty file list "+ptr)
        for label in labels:
            locate(label)
    tables={}
    for rule in checks.get("tables",[]):
        require(not set(rule)-{"file","columns","key","counts","delimiter","encoding","match"},"unknown table check")
        path=locate(rule["file"])
        with path.open(encoding=rule.get("encoding","utf-8-sig"),newline="") as f:
            reader=csv.DictReader(f,delimiter=rule.get("delimiter",","),strict=True)
            header=reader.fieldnames or []
            require(header and all(k.strip() for k in header) and len(header)==len(set(header)),path.name+" bad header")
            key=rule.get("key",[])
            cols=rule.get("columns",[])
            require(isinstance(cols,list) and isinstance(key,list) and set(key+cols)<=set(header),path.name+" columns")
            rows=list(reader)
        require(all(None not in r and None not in r.values() for r in rows),path.name+" ragged")
        if key:
            ids=[tuple(r[k] for k in key) for r in rows]
            require(all(all(v.strip() for v in item) for item in ids) and len(ids)==len(set(ids)),path.name+" blank or duplicate key")
        counts={}
        for ptr,where in rule.get("counts",{}).items():
            require(isinstance(where,dict) and set(where)<=set(header) and all(isinstance(v,str) for v in where.values()),ptr+" filter must use CSV strings")
            counts[ptr]=sum(all(r[k]==v for k,v in where.items()) for r in rows)
            require(same(counts[ptr],pointer(result,ptr)),f"{path.name} -> {ptr} expected {counts[ptr]} from records")
        tables[rule["file"]]=dict(records=len(rows),counts=counts)
        if "match" in rule:
            tables[rule["file"]].update(match_projection(audit,path,header,rows,key,rule["match"]))
    if audit is not None:
        require(any("matched" in t for t in tables.values()),"--audit supplied without a match rule")
    require(hashes,"no files checked")
    return dict(sha256=hashes,tables=tables)
