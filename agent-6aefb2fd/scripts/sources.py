"""Small-table input and read-only SQLite. No third-party dependencies for CSV/JSON/SQL."""
import csv
import hashlib
import io
import json
import math
import os
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def save(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".writing")
    tmp.write_text(text, encoding="utf-8", newline="")
    os.replace(tmp, p)


def encode(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, sort_keys=True)


def dump(path, x):
    save(path, json.dumps(x, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate JSON key: {k}")
        out[k] = v
    return out


def load(path):
    def bad(x):
        raise ValueError("non-finite JSON " + x)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique, parse_constant=bad)


def table(path, rows, fields=None):
    rows = list(rows)
    fields = fields or list(dict.fromkeys(k for r in rows for k in r))
    s = io.StringIO(newline="")
    w = csv.DictWriter(s, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: encode(v) if isinstance(v, (list, dict)) else v for k, v in r.items()})
    save(path, s.getvalue())


def header(names):
    names = [str(h) if h is not None else "" for h in names]
    keys = Counter(k.strip() for k in names)
    if not names or "" in keys or max(keys.values()) > 1:
        raise ValueError(f"blank/duplicate headers, specify explicit names: {names}")
    return names


def read_table(path, *, sep=None, encoding="utf-8-sig", names=None, sheet=None, skip=0):
    """Return raw records, record locators, and parser metadata. No implicit NA/type conversion."""
    p = Path(path)
    meta = dict(skip=skip, supplied_header=names is not None)
    if p.suffix.lower() == ".xls":
        import xlrd
        wb = xlrd.open_workbook(str(p), on_demand=True)
        try:
            if sheet is None and wb.nsheets != 1:
                raise ValueError(f"choose sheet: {wb.sheet_names()}")
            ws = wb.sheet_by_name(sheet) if sheet is not None else wb.sheet_by_index(0)
            lines = []
            for i in range(skip, ws.nrows):
                if xlrd.XL_CELL_ERROR in ws.row_types(i):
                    raise ValueError(f"spreadsheet error in row {i+1}")
                lines.append((i+1, ws.row_values(i)))
            meta.update(sheet=ws.name, datemode=wb.datemode, formula="cached values, dates are serials")
        finally:
            wb.release_resources()
    elif p.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook
        with closing(load_workbook(p, read_only=True, data_only=True)) as wb:
            if sheet is None and len(wb.sheetnames) != 1:
                raise ValueError(f"choose sheet: {wb.sheetnames}")
            ws = wb[sheet] if sheet is not None else wb.active
            lines = [(i, [x.isoformat() if hasattr(x, "isoformat") else x for x in r])
                     for i, r in enumerate(ws.values, 1) if i > skip]
            meta.update(sheet=ws.title, formula="cached values only")
    else:
        with p.open("r", encoding=encoding, errors="strict", newline="") as f:
            for _ in range(skip):
                next(f, "")
            raw = f.read()
        if sep is None:
            sep = {".tsv": "\t", ".csv": ","}.get(p.suffix.lower())
            if sep is None:
                sep = csv.Sniffer().sniff(raw[:8192], delimiters=",;\t|").delimiter
        rd = csv.reader(io.StringIO(raw, newline=""), delimiter=sep, strict=True)
        meta.update(encoding=encoding, sep=sep)
        lines = [(rd.line_num + skip, r) for r in rd]
    if not lines:
        raise ValueError("empty file")
    cols = header(names if names is not None else lines.pop(0)[1])
    records, positions, blanks = [], [], []
    for i, r in lines:
        if not r:
            blanks.append(i)
            continue
        if len(r) != len(cols):
            raise ValueError(f"record ending line {i}: expected {len(cols)} fields, found {len(r)}")
        records.append(dict(zip(cols, r)))
        positions.append(i)
    meta.update(columns=cols, blank_lines=blanks)
    return records, positions, meta


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def db_open(path, seconds=15):
    p = Path(path).resolve(strict=True)
    if not p.is_file() or p.stat().st_size == 0:
        raise ValueError(f"empty/non-file database {p.name}")
    db = sqlite3.connect(p.as_uri() + "?mode=ro", uri=True, timeout=3)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    deadline = time.monotonic() + seconds
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
    return db


def schema(path):
    with closing(db_open(path)) as db:
        tabs = {}
        for name, typ, ddl in db.execute(
                "SELECT name,type,sql FROM sqlite_master WHERE type IN ('table','view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            t = quote(name)
            item = tabs[name] = {"type": typ, "ddl": ddl}
            try:
                item["fields"] = [dict(zip(("cid", "name", "type", "notnull", "default", "pk"), r))
                                  for r in db.execute(f"PRAGMA table_info({t})")]
                item["foreign_keys"] = db.execute(f"PRAGMA foreign_key_list({t})").fetchall()
                item["n"] = db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                item["sample"] = [list(map(str, r)) for r in db.execute(f"SELECT * FROM {t} LIMIT 2")]
            except sqlite3.Error as e:
                item["error"] = str(e)
        return tabs


def select(path, sql, params=(), limit=100000):
    allowed = {sqlite3.SQLITE_READ, sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}

    def auth(action, a, b, database, obj):
        if action not in allowed or (action == sqlite3.SQLITE_FUNCTION and str(b).lower() == "load_extension"):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with closing(db_open(path)) as db:
        db.set_authorizer(auth)
        cur = db.execute(sql, params)
        cols = header([d[0] for d in cur.description])
        data = cur.fetchmany(limit + 1)
        if len(data) > limit:
            raise ValueError(f"query larger than {limit}, aggregate or paginate explicitly")
        rows = [dict(zip(cols, row)) for row in data]
        encode(rows)  # reject BLOB/non-finite results, do not silently stringify
        return rows, cols


def quantile(seq, prob):
    v = sorted(seq)
    if not v:
        return None
    k = (len(v) - 1) * prob
    i = int(k)
    return v[i] + (k - i) * (v[min(i + 1, len(v) - 1)] - v[i])


def numeric(value):
    if isinstance(value, bool):
        raise ValueError("boolean")
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("not finite")
    return x


def profile(rows):
    """Lightweight diagnostics, not inferred column roles."""
    out = {}
    for k in dict.fromkeys(k for r in rows for k in r):
        vs = [r.get(k) for r in rows]
        present = [v for v in vs if v is not None and str(v).strip() != ""]
        vals = []
        for v in present:
            try:
                vals.append(numeric(v))
            except (ValueError, TypeError, OverflowError):
                pass
        item = out[k] = dict(missing_blank_null=len(vs) - len(present), distinct=len(set(map(encode, present))),
                             numeric=len(vals), examples=list(dict.fromkeys(map(str, present)))[:3])
        if vals:
            item.update(min=min(vals), median=quantile(vals, .5), max=max(vals), mean=math.fsum(vals)/len(vals))
    return out
