"""Small offline checker for a case's declared result and user-mapped artifacts."""
import csv
import hashlib
from decimal import Decimal
from fractions import Fraction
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
        fields=names(form)
        require(len(fields)==len(set(fields)),"duplicate field names")
        return {"type":"object","required":[k for k,x in zip(fields,form)
                if not isinstance(x,dict) or x.get("required") is not False],
                "properties":{k:x if isinstance(x,dict) else {} for k,x in zip(fields,form)}}
    require(isinstance(form,dict) and form, "free-text or empty output_contract; inspect manually")
    if isinstance(form.get("properties"),dict):
        return form
    if isinstance(form.get("fields"),(list,dict)):
        f=form["fields"]
        declared=contract_form(f) if isinstance(f,list) else {
            "properties":f, "type":"object",
            "required":[k for k,x in f.items() if not isinstance(x,dict) or x.get("required") is not False]}
        if "required_fields" in form or "required" in form:
            declared["required"]=names(form.get("required",[]))+names(form.get("required_fields",[]))
        return declared
    for tag in ("required_fields","required"):
        if isinstance(form.get(tag),(list,dict)):
            return contract_form(form[tag]) if isinstance(form[tag],list) else {
                "type":"object","required":names(form[tag]),"properties":form[tag]}
    return {"type":"object","required":[k for k,v in form.items()
            if not isinstance(v,dict) or v.get("required") is not False],"properties":form}


def as_key(v):
    """Structural equality for uniqueItems. True and 1 are different JSON values."""
    if type(v) in (int,float):
        return ("number",v)
    if isinstance(v,list):
        return ("array",tuple(map(as_key,v)))
    if isinstance(v,dict):
        return ("object",tuple((k,as_key(x)) for k,x in sorted(v.items())))
    return (type(v).__name__,v)


def file_declarations(form):
    """Read only explicit file declarations, not narrative instructions."""
    if not isinstance(form,dict) or not any(k in form for k in ("fields","properties","required_fields","required")):
        return [],[]
    paths,manual=[],[]
    items=form.get("required_files",[])
    if not isinstance(items,list):
        return [],["required_files format"]
    for i,item in enumerate(items):
        if isinstance(item,dict):
            if item.get("required") is False:
                continue
            item=item.get("path",item.get("filename"))
        if not isinstance(item,str) or not item.strip() or any(c in item for c in "*?{}<>"):
            manual.append(f"required_files/{i}")
        else:
            paths.append(item)
    return paths,manual


def table_rates(rows,header,result,rules):
    """Check count-based rates via exact rational arithmetic. Zero denominator is undefined."""
    verified={}
    for ptr,query in rules.items():
        require(isinstance(query,dict) and "where" in query and
                not set(query)-{"where","of","scale","atol"},"invalid rate "+ptr)
        den,num=query.get("of",{}),query["where"]
        for test in (den,num):
            require(isinstance(test,dict) and set(test)<=set(header) and
                    all(isinstance(v,str) for v in test.values()),"invalid rate filter "+ptr)
        def fits(r,test):
            return all(r[k]==v for k,v in test.items())
        scope=[r for r in rows if fits(r,den)]
        hits=sum(fits(r,num) for r in scope)
        measured=pointer(result,ptr)
        scale,atol=[Fraction(str(query.get(k,x))) for k,x in (("scale",1),("atol",0))]
        require(scale>0 and atol>=0,"invalid rate scale/tolerance")
        if scope:
            require(type(measured) in (int,float) and
                    abs(Fraction(str(measured))-scale*hits/len(scope))<=atol,
                    f"rate {ptr} expected {hits}/{len(scope)} × {scale}")
        else:
            require(measured is None,"zero denominator must be null at "+ptr)
        verified[ptr]=dict(numerator=hits,denominator=len(scope),observed=measured,scale=str(scale),atol=str(atol))
    return verified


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
        unknown=set(rule)-{"type","properties","required","required_fields","items","enum","const","minItems","maxItems",
                           "uniqueItems","exclusiveMinimum","exclusiveMaximum","minProperties","maxProperties",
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
            required=set(names(required)) | set(names(rule.get("required_fields",[]))) | {
                     k for k,v in props.items() if isinstance(v,dict) and v.get("required") is True}
            require(required<=value.keys(),at+" missing "+str(sorted(required-value.keys())))
            require(rule.get("minProperties",0)<=len(value)<=rule.get("maxProperties",len(value)),at+" property count")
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
            if rule.get("uniqueItems") is True:
                require(len({as_key(v) for v in value})==len(value),at+" duplicate items")
            if "items" in rule:
                for i,item in enumerate(value):
                    visit(item,rule["items"],at+"/"+str(i))
            require(rule.get("minItems",0)<=len(value)<=rule.get("maxItems",len(value)),at+" array size")
        if isinstance(value,str):
            require(rule.get("minLength",0)<=len(value)<=rule.get("maxLength",len(value)),at+" length")
        if type(value) in (int,float):
            require(rule.get("minimum",value)<=value<=rule.get("maximum",value),at+" range")
            for bound in ("exclusiveMinimum","exclusiveMaximum"):
                if bound not in rule:
                    continue
                if type(rule[bound]) not in (int,float):
                    manual.add(at+" "+bound)
                else:
                    require(value>rule[bound] if bound=="exclusiveMinimum" else value<rule[bound],at+" "+bound)
    visit(result,schema,"$")
    fields=sorted(set(schema.get("properties",{}))|set(names(schema.get("required",[])))|
                  set(names(schema.get("required_fields",[]))))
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
    wanted=set(mapping.values())|set(where)
    rawcols={k for k in wanted if k.startswith("src.")}
    if rawcols:
        from audit import load, table as read_table
        require(table not in ("groups.csv","row_groups.csv"),"group has no unique source row")
        cfg=load((audit/"rules.json").read_text(encoding="utf-8-sig"))
        labels,source_rows,_=read_table((audit/"source.csv").read_bytes(),cfg.get("encoding","utf-8-sig"),cfg.get("delimiter"),
                                       allow_replacement=cfg.get("quarantine_replacement",False))
        require(all(k[4:] in labels for k in rawcols),"unknown original field in "+str(sorted(rawcols)))
    expected={}
    with source.open(encoding="utf-8",newline="") as f:
        reader=csv.DictReader(f,strict=True)
        require(wanted<=set(reader.fieldnames or [])|rawcols, "missing audit column in "+table)
        for row in reader:
            if rawcols:
                record=int(row["record"]) if "record" in row else int(row["ref"].split(":",1)[0][1:])
                require(1<=record<=len(source_rows),"invalid source record")
                row.update({k:source_rows[record-1][k[4:]] for k in rawcols})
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
        require(not set(rule)-{"file","columns","exact_columns","key","counts","rates","delimiter","encoding","match"},"unknown table check")
        require(rule["file"] not in tables,"combine checks for the same table")
        path=locate(rule["file"])
        with path.open(encoding=rule.get("encoding","utf-8-sig"),newline="") as f:
            reader=csv.DictReader(f,delimiter=rule.get("delimiter",","),strict=True)
            header=reader.fieldnames or []
            require(header and all(k.strip() for k in header) and len(header)==len(set(header)),path.name+" bad header")
            key=rule.get("key",[])
            cols=rule.get("columns",[])
            require(isinstance(cols,list) and isinstance(key,list) and set(key+cols)<=set(header),path.name+" columns")
            if "exact_columns" in rule:
                require(rule["exact_columns"]==header,path.name+" exact column order")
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
        if "rates" in rule:
            tables[rule["file"]]["rates"]=table_rates(rows,header,result,rule["rates"])
        if "match" in rule:
            tables[rule["file"]].update(match_projection(audit,path,header,rows,key,rule["match"]))
    if audit is not None:
        require(any("matched" in t for t in tables.values()),"--audit supplied without a match rule")
    require(hashes,"no files checked")
    return dict(sha256=hashes,tables=tables)
