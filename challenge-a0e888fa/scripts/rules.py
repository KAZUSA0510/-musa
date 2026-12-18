"""Rule-driven normalization of transcribed aggregate cells. Python 3.9+."""
import re
import unicodedata as ud
from datetime import datetime
from decimal import Decimal as D, Inexact, InvalidOperation, localcontext
from functools import lru_cache

NUM = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
SUP = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "+-0123456789")
SUB = str.maketrans("０１２３４５６７８９＋－−．，％＜＞＝", "0123456789+--.,%<>=")
BASE = "basis id key cells metrics normalize aliases missing missing_keys resolve priority encoding delimiter selection quarantine_replacement".split()
METRIC = ("basis kind unit units min max gt lt warn_min warn_max integer decimal thousands "
          "missing numeric_missing embedded values formats recode strip_format repair_encoding").split()
CELL = "value metric metric_col unit unit_col".split()
FORMAT_MARKS={"U+200B":"\u200b","U+FEFF":"\ufeff","U+2060":"\u2060"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_fields(obj, names, label):
    require(isinstance(obj, dict), f"{label} must be an object")
    extra = set(obj) - set(names)
    require(not extra, f"{label}: unsupported keys {sorted(extra)}")


def txt(s):
    return ud.normalize("NFC", str(s)).strip()


def usym(s):
    return txt(s).replace("µ", "μ").replace("％", "%")


def decimal(s):
    return _decimal(str(s))


@lru_cache(maxsize=2048)
def _decimal(s):
    require(NUM.fullmatch(s) and len(s) < 256, f"invalid finite decimal {s!r}")
    try:
        d = D(s)
    except InvalidOperation:
        raise ValueError("unsupported exponent") from None
    require(d.is_finite() and abs(d.as_tuple().exponent) <= 1000 and abs(d.adjusted()) <= 1000, "unsafe exponent")
    return d


def unit_map(m):
    target = m["unit"]
    result = {}
    for u, f in m.get("units", {}).items():
        pair = f if isinstance(f, list) else [f, "0"]
        require(len(pair) == 2, f"expected [scale,offset] for {u}")
        scale, offset = map(decimal, pair)
        require(scale != 0, "zero unit scale")
        k = usym(u)
        require(k not in result or result[k] == (scale, offset), f"ambiguous unit {u}")
        result[k] = (scale, offset)
    if target:
        require(result.get(usym(target), (1, 0)) == (1, 0), "target unit cannot rescale itself")
        result[usym(target)] = (D(1), D(0))
    require(result, 'for unitless quantities declare units={"":"1"}')
    return result


def validate(c, columns):
    check_fields(c, BASE, "rules")
    require(isinstance(c.get("basis"), str) and c["basis"].strip(), "cite the dictionary and work order in basis")
    require(isinstance(c.get("quarantine_replacement",False),bool),"quarantine_replacement must be boolean")
    key = c["key"]
    require(isinstance(key, list) and len(set(key)) == len(key) and "@metric" not in key, "bad key")
    require(c["cells"] and c["metrics"], "no cells or metric rules")
    absent=c.get("missing_keys",[])
    if isinstance(absent,dict):
        check_fields(absent,key+["@metric"],"missing_keys")
    for markers in (absent.values() if isinstance(absent,dict) else [absent]):
        require(isinstance(markers,list) and all(isinstance(v,str) for v in markers),
                "missing_keys must be a list or map fields to lists")
    require(c.get("resolve", "hold") in ("hold", "unique_valid"), "unknown conflict policy")
    used = set(key)
    if "id" in c:
        used.add(c["id"])
    if "priority" in c:
        p = c["priority"]
        check_fields(p, ["field", "order"], "priority")
        require(isinstance(p["order"], list) and p["order"] and len(set(p["order"])) == len(p["order"]), "bad priority order")
        used.add(p["field"])
    for opt in ("normalize", "aliases"):
        check_fields(c.get(opt, {}), key + ["@metric"], opt)
    for k, op in c.get("normalize", {}).items():
        require(op in ("exact", "trim", "space", "fold", "compact","upper"), f"bad normalization {k}")
    for k, mapping in c.get("aliases", {}).items():
        require(isinstance(mapping, dict) and all(isinstance(v, str) and v.strip() for v in mapping.values()), f"bad aliases {k}")
    for cell in c["cells"]:
        check_fields(cell, CELL, "cell")
        require(("metric" in cell) != ("metric_col" in cell), "supply metric or metric_col")
        require(("unit" in cell) != ("unit_col" in cell), "supply unit or unit_col")
        if "metric" in cell:
            require(norm(cell["metric"], "@metric", c) in c["metrics"], "undefined fixed metric")
            require(not absent_key(cell["metric"], "@metric", c), "fixed metric marked missing")
        used.add(cell["value"])
        used.update(cell[f] for f in ("metric_col", "unit_col") if f in cell)
    require(used <= set(columns), f"missing columns: {sorted(used - set(columns))}")
    require(len({cell["value"] for cell in c["cells"]}) == len(c["cells"]), "repeated value column")
    require(c.get("selection","cell") in ("cell","row"), "expected cell or row selection")
    if c.get("selection")=="row":
        require(all("metric" in a for a in c["cells"]) and
                len({norm(a["metric"],"@metric",c) for a in c["cells"]})==len(c["cells"]),
                "row selection requires distinct fixed metrics")
    for name, m in c["metrics"].items():
        check_fields(m, METRIC, name)
        require(name.strip() and isinstance(m["unit"], str), f"missing name or unit {name}")
        kind = m.get("kind", "number")
        require(kind in ("number", "date", "category"), f"unknown kind {kind}")
        if kind == "category":
            require(isinstance(m.get("values"), dict) and m["values"] and all(isinstance(x,str) and x for x in m["values"].values()), f"bad categories for {name}")
        if kind == "date":
            require(isinstance(m.get("formats"), list) and m["formats"], f"date formats needed for {name}")
        if kind != "number":
            check_fields(m, "basis kind unit units values formats missing recode".split(), name)
            require(all(pair == (1, 0) for pair in unit_map(m).values()), "non-numeric scaling")
        else:
            require(isinstance(m.get("integer",False),bool),"integer must be boolean")
            suffixes=m.get("embedded",False)
            require(isinstance(suffixes,bool) or
                    (isinstance(suffixes,list) and all(isinstance(v,str) and usym(v) and usym(v) in unit_map(m)
                                                       for v in suffixes)), "embedded must be boolean or list authorized unit suffixes")
            marks=m.get("strip_format",False)
            require(isinstance(marks,bool) or
                    (isinstance(marks,list) and all(isinstance(k,str) and k in FORMAT_MARKS for k in marks)),
                    "strip_format: boolean or a list drawn from U+200B, U+FEFF, U+2060")
            codecs=m.get("repair_encoding",[])
            require(isinstance(codecs,list) and all(k in ("latin1","cp1252") for k in codecs),
                    "repair_encoding must list the documented misdecodings: latin1 or cp1252")
            require(m.get("decimal", ".") in (".", ",") and m.get("thousands") in (None, ".", ",", " ", "'") and m.get("decimal", ".") != m.get("thousands"), f"bad separators for {name}")
            unit_map(m)
            seen = {}
            for token, label in m.get("numeric_missing", {}).items():
                n = decimal(token)
                require(isinstance(label, str) and label and seen.setdefault(n, label)==label, "ambiguous numeric sentinel")
            if "warn_min" in m and "warn_max" in m:
                require(decimal(m["warn_min"]) <= decimal(m["warn_max"]), "inconsistent warning limits")
            for k in ("min", "max", "gt", "lt", "warn_min", "warn_max"):
                if k in m:
                    decimal(m[k])
            for lo in ("min", "gt"):
                for hi in ("max", "lt"):
                    if lo in m and hi in m:
                        a, b = decimal(m[lo]), decimal(m[hi])
                        require(a < b or (a == b and lo == "min" and hi == "max"), f"inconsistent limits {name}")
        for d in (c, m):
            require(isinstance(d.get("missing", {}), dict) and all(isinstance(x, str) and x for x in d.get("missing", {}).values()), "missing must map tokens to labels")
        for token, replacement in m.get("recode",{}).items():
            require(isinstance(replacement,str) and replacement.strip() and not token_type(token,m,c), "cannot recode a missing token")


def norm(s, field, c):
    op = c.get("normalize", {}).get(field, "exact")
    if op != "exact":
        s = txt(s)
    if op in ("fold", "space", "compact"):
        s = " ".join(s.split())
    if op in ("fold", "compact"):
        s = s.casefold()
    if op == "upper":
        s = s.upper()
    if op == "compact":
        s = "".join(s.split())
    return c.get("aliases", {}).get(field, {}).get(s, s) if s.strip() else ""


def absent_key(raw, field, c):
    """Markers obey exactly the same field-specific normalization as the keys."""
    if not raw.strip():
        return True
    value = norm(raw,field,c)
    markers=c.get("missing_keys",[])
    if isinstance(markers,dict):
        markers=markers.get(field,[])
    return not value.strip() or any(raw.strip()==marker or value==norm(marker,field,c)
                                  for marker in markers)


def parse_number(s, m):
    return _parse_number(s,m.get("decimal","."),m.get("thousands"))


@lru_cache(maxsize=1024)
def _parse_number(s,sep,group):
    s = s.translate(SUB).replace("\u00a0", " ").replace("\u202f", " ")
    if "10" in s and any(k in s for k in "×xX·"):
        s = re.sub(r"\s*[×xX·]\s*10\s*([⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)$", lambda a: "e"+a[1].translate(SUP), s)
        s = re.sub(r"\s*[×xX·]\s*10\s*\^\s*([+-]?[0-9]+)$", r"e\1", s)
        s = re.sub(r"\s*[×xX·]\s*10\s*\^\s*\{([+-]?[0-9]+)\}$", r"e\1", s)
    if group and group in s:
        g, dot = re.escape(group), re.escape(sep)
        require(re.fullmatch(rf"[+-]?[0-9]{{1,3}}(?:{g}[0-9]{{3}})+(?:{dot}[0-9]+)?(?:[Ee][+-]?[0-9]+)?", s), "malformed groups")
        s = s.replace(group, "")
    if sep == ",":
        require("." not in s, "unexpected decimal point")
        s = s.replace(",", ".")
    return decimal(s)


def token_type(s, m, c):
    mapping = {**c.get("missing", {}), **m.get("missing", {})}
    if s in mapping:
        return mapping[s]
    if m.get("kind","number")=="number" and s.translate(SUB) in mapping:
        return mapping[s.translate(SUB)]
    if not s:
        return "blank"
    if m.get("numeric_missing"):
        try:
            value = parse_number(s,m)
        except ValueError:
            return None
        for token, label in m["numeric_missing"].items():
            if decimal(token)==value:
                return label
    return None


def convert(n, a, b):
    with localcontext() as ctx:
        ctx.prec = 4600
        ctx.traps[Inexact] = True
        return n * a + b


def recover_utf8(raw, codecs):
    """Reverse one explicitly authorized misdecoding, never discard bytes or guess a chain."""
    if not codecs or raw.isascii():
        return raw, ""
    choices={}
    for codec in codecs:
        require(codec in ("cp1252","latin1"),"unsupported recovery codec")
        try:
            value=raw.encode(codec).decode("utf-8")
            if (value!=raw and value.encode("utf-8").decode(codec)==raw
                    and not any(x in value for x in ("\ufffd","\0"))):
                choices.setdefault(value,codec)
        except UnicodeError:
            continue
    return next(iter(choices.items())) if len(choices)==1 else (raw,"")


def evaluate(raw, unit, m, c, *, _units=None):
    """Preserve parser/QC and duplicate decisions on independent axes."""
    s=raw
    x = dict(state="invalid", reason="", parsed="", effective_unit=unit,
             scale="", offset="", candidate="", target_unit="", bound="", comparator="", bound_unit="",
             flags=[], actions=[])
    def stop(state, reason):
        x.update(state=state, reason=reason, effective_token=s)
        return x
    if m is None:
        return stop("review", "unknown_metric")
    x["target_unit"] = m["unit"]
    if "\ufffd" in raw or "\ufffd" in unit:
        if "\ufffd" in raw:
            x["flags"].append("damaged_value")
        if "\ufffd" in unit:
            x["flags"].append("damaged_unit")
        x["actions"].append("quarantine")
        return stop("review","irreversible_text_damage")
    rules = unit_map(m) if _units is None else _units
    s, u = txt(raw), usym(unit)
    if s != raw:
        x["actions"].append("trim_or_nfc")
    typ = token_type(s, m, c)
    kind = m.get("kind", "number")
    if kind=="number" and m.get("repair_encoding"):
        if not typ:
            repaired,codec=recover_utf8(raw,m["repair_encoding"])
            if codec:
                s=txt(repaired)
                x["actions"].append("decode_value_"+codec)
                typ=token_type(s,m,c)
        if u not in rules:
            repaired,codec=recover_utf8(unit,m["repair_encoding"])
            if codec and usym(repaired) in rules:
                u=usym(repaired)
                x["actions"].append("decode_unit_"+codec)
    if kind=="number" and m.get("strip_format",False):
        marks=m["strip_format"]
        invisible = dict.fromkeys(ord(FORMAT_MARKS[k]) for k in (FORMAT_MARKS if marks is True else marks))
        clean_s, clean_u = s.translate(invisible).strip(), u.translate(invisible).strip()
        if (clean_s,clean_u)!=(s,u):
            x["actions"].append("strip_format")
            s,u = clean_s, clean_u
            typ = typ or token_type(s, m, c)
    if not typ and kind == "number" and m.get("embedded", False):
        for suffix in sorted((a for a in rules if a), key=lambda v:(-len(v),v)):
            if usym(s).endswith(suffix):
                # A dimensionless unit "1" must never eat the last digit of a number.
                # Require a separate unit column for numeric or sign-only symbols.
                if re.fullmatch(r"[0-9.+,−\-]+",suffix.translate(SUB)):
                    continue
                num = s[:-len(suffix)].strip()
                if m["embedded"] is not True and suffix not in {usym(v) for v in m["embedded"]}:
                    return stop("review","unapproved_suffix")
                if not num:
                    return stop("invalid","unit_without_value")
                if u and u != suffix and (u not in rules or rules[u]!=rules[suffix]):
                    return stop("review", "unit_disagreement")
                s, u = num, suffix
                x["actions"].append("split_unit")
                typ = token_type(s, m, c)
                break
    if not typ and s in m.get("recode", {}):
        s = m["recode"][s]
        x["actions"].append("dictionary_recode")
        typ = token_type(s, m, c)
    x["effective_unit"] = u
    if u not in rules:
        x["flags"].append("unknown_unit" if u else "absent_unit")
    if typ:
        if unit != m["unit"]:
            x["actions"].append("unit_label_only" if u in rules else "unit_check")
        return stop("missing", typ)
    if u != unit or u != m["unit"]:
        x["actions"].append("unit_mapping" if u in rules else "unit_check")
    if kind == "category":
        if s not in m["values"]:
            return stop("review", "unknown_category")
        val = m["values"][s]
        x["parsed"] = s
    elif kind == "date":
        dates = set()
        for fmt in m["formats"]:
            parts=fmt.replace("%%","")
            if not (re.search(r"%[Yy]",parts) and "%d" in parts and re.search(r"%[mbB]",parts)):
                continue
            try:
                d = datetime.strptime(s, fmt)
                dates.add(d.isoformat() if re.search(r"%[HIMSpfzX]", fmt) else d.date().isoformat())
            except ValueError:
                continue
        if len(dates) != 1:
            return stop("review" if dates else "invalid", "ambiguous_date" if dates else "bad_date")
        val = dates.pop()
        x["parsed"] = s
    else:
        match = re.fullmatch(r"(<=|>=|[<>≤≥])\s*(.+)", s.translate(SUB))
        try:
            n = parse_number(match[2] if match else s, m)
        except ValueError:
            return stop("invalid", "not_numeric")
        x["parsed"] = str(n)
        if match:
            if u not in rules:
                return stop("censored", "limit_unit_unresolved")
            a,b = rules[u]
            op = match[1] if a>0 else match[1].translate(str.maketrans("<>≤≥","><≥≤"))
            bound=format(convert(n,a,b),"f")
            x.update(scale=str(a),offset=str(b),comparator=op,bound=bound,bound_unit=m["unit"])
            if (a,b)!=(1,0):
                x["actions"].append("convert_bound")
            return stop("censored",op+bound)
        if u not in rules:
            return stop("review", x["flags"][0])
        a, b = rules[u]
        x.update(scale=str(a), offset=str(b))
        y = convert(n,a,b)
        if (a,b) != (1,0):
            x["actions"].append("convert")
        val = format(y, "f")
        x["candidate"] = val
        for k, fail in [("min", D.__lt__), ("max", D.__gt__), ("gt", D.__le__), ("lt", D.__ge__),
                        ("warn_min", D.__lt__), ("warn_max", D.__gt__)]:
            if k in m and fail(y, decimal(m[k])):
                x["flags"].append(k)
        if m.get("integer") and y != y.to_integral_value():
            x["flags"].append("non_integer")
        if any(not f.startswith("warn_") for f in x["flags"]):
            return stop("invalid", "hard_qc")
    if u not in rules:
        return stop("review", x["flags"][0])
    x["candidate"] = val
    if val != s:
        x["actions"].append("format")
    return stop("valid", "soft_qc_keep" if x["flags"] else "pass")


def value_signature(r,c):
    v = r["candidate"]
    m = c["metrics"].get(r["metric"], {})
    if r["state"] == "valid":
        return ("valid", D(v) if m.get("kind", "number") == "number" else v, r["target_unit"])
    if r["state"]=="censored" and r["bound"]:
        op={"<=":"≤",">=":"≥"}.get(r["comparator"],r["comparator"])
        return ("censored",op,D(r["bound"]),r["bound_unit"])
    if r["state"]=="missing" and m and not ({"unknown_unit","absent_unit"} & set(r["flags"])):
        # Only lexical variants of the same marker are interchangeable.
        # Distinct missing codes, even if given the same broad label, stay distinct.
        s=txt(r.get("effective_token",r["raw_value"]))
        if m.get("kind","number")=="number":
            s=s.translate(SUB)
            if m.get("numeric_missing"):
                try:
                    number=parse_number(s,m)
                    if any(number==decimal(k) for k in m["numeric_missing"]):
                        s=number
                except ValueError:
                    pass
        return ("missing",r["reason"],s,r["effective_unit"])
    return (r["state"], r["reason"], r["raw_value"], r["raw_unit"])


def classify(rows, c, vectors=None):
    """Choose only among source rows. Never synthesize a value."""
    def cells(r):
        return vectors[r["record"]] if vectors is not None else [r]
    def signature(r):
        return tuple(value_signature(x,c) for x in cells(r))
    equal = len({signature(r) for r in rows}) == 1
    if len(rows) == 1:
        return "single", rows[0], "only_record"
    raw = {tuple((x["raw_key"], x["raw_metric"], x["raw_value"], x["raw_unit"]) for x in cells(r)) for r in rows}
    mode = ("exact" if len(raw) == 1 else "equivalent") if equal else "conflict"
    pool = rows
    if "priority" in c:
        order = c["priority"]["order"]
        ranks = {s:i for i,s in enumerate(order)}
        best = min(ranks.get(r["priority"],len(order)) for r in rows)
        pool = [r for r in rows if ranks.get(r["priority"],len(order)) == best]
        if len(pool) < len(rows) and len({signature(r) for r in pool}) == 1:
            return mode, pool[0], "explicit_priority"
    if equal:
        return mode, rows[0], "first_equivalent"
    if c.get("resolve") == "unique_valid":
        valid = [r for r in pool if all(x["state"]=="valid" for x in cells(r))]
        if valid and len({signature(r) for r in valid}) == 1:
            return mode, valid[0], "unique_valid_class"
    return mode, None, "unresolved_conflict"
