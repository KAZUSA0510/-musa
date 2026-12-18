"""Reversible storage experiment with source identities and protected negative controls.
Only synthetic rows are used. Expected values are specified before calling the cleaner.
"""
import argparse
import csv
import hashlib
import json
import sys
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"scripts"))
import audit


def make(path,panels):
    truth={}
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f)
        w.writerow(["id","panel","region","reading","unit"])
        for p in range(panels):
            def wrong(s):
                # A data-entry round trip, not a substitution table.
                v=s.encode("utf-8").decode("cp1252")
                assert v!=s
                return v
            def sample(kind,token,unit,state="valid",number=None,bound=None,group=None,disp="keep",protected=False):
                idx=f"{p:03d}/{kind}"
                w.writerow([idx,str(p),group or kind,token,unit])
                truth[idx]=(state,disp,number,bound,protected)
            x=Decimal(20+p%61)
            sample("unit",str(x),wrong("µm"),number=x)
            sample("micro",str(x),wrong("μm"),number=x)
            sample("sentinel",wrong("−999"),"μm","missing")
            sample("limit",wrong("≤"+str(x)),"nm","censored",bound=x/1000)
            sample("exponent",wrong(str(x)+"×10³"),"nm",number=x)
            sample("pair_a",wrong("−999.00"),"μm","missing",group="paired")
            sample("pair_b","-999","μm","missing",group="paired",disp="superseded")
            sample("ordinary",str(x),"µm",number=x,protected=True)
            sample("number_zero","0","nm",number=0,protected=True)
            sample("unknown",str(x),wrong("µs"),"review",protected=True)
            sample("invalid","-0.1","μm","invalid",protected=True)
            sample("composite","1±0.1","μm","invalid",protected=True)
            sample("nd","ND","μm","missing",protected=True)
            sample("real_limit","<10","nm","censored",bound=Decimal("0.01"),protected=True)
    return truth


def experiment(panels):
    if panels<1:
        raise ValueError("positive number of panels required")
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)
        raw=p/"raw.csv"
        truth=make(raw,panels)
        config=dict(basis="Synthetic optical table. Panel and region identify a cell. Equivalent sentinel spellings collapse, first wins. Known storage channel: UTF-8 read as cp1252.",
                    id="id",key=["panel","region"],delimiter=",",
                    cells=[dict(value="reading",metric="size",unit_col="unit")],
                    metrics={"size":dict(unit="μm",units={"nm":"0.001"},missing={"ND":"nd"},
                        numeric_missing={"-999":"sentinel"},min="0",max="100")})
        def test(repair):
            if repair:
                config["metrics"]["size"]["repair_encoding"]=["cp1252"]
            cfg=p/"rules.json"
            cfg.write_text(json.dumps(config),encoding="utf-8")
            dest=p/("with" if repair else "without")
            audit.emit(raw,cfg,dest)
            with (dest/"ledger.csv").open(encoding="utf-8",newline="") as f:
                ledger=list(csv.DictReader(f))
            if len(ledger)!=len(truth) or set(truth)!={r["source_id"] for r in ledger}:
                raise ValueError("incorrect source coverage")
            by_kind=Counter()
            bad_controls=0
            for r in ledger:
                ident=r["source_id"]
                state,disp,value,limit,protected=truth[ident]
                good=(r["state"],r["disposition"],r["usable"],r["target_unit"])==(
                    state,disp,str(int(value is not None)),"μm")
                good=good and (r["clean_value"]=="" if value is None else Decimal(r["clean_value"])==value)
                if limit is not None:
                    op="<" if protected else "≤"
                    good=good and r["comparator"]==op and Decimal(r["bound"])==limit and r["bound_unit"]=="μm"
                if not good:
                    by_kind[ident.split("/")[1]]+=1
                    bad_controls+=int(protected)
            return dict(mismatches=sum(by_kind.values()),protected_errors=bad_controls,kinds=dict(by_kind))
        return dict(rows=len(truth),protected=sum(v[-1] for v in truth.values()),
                    sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),strict=test(False),recovery=test(True))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panels",type=int,default=50)
    r=experiment(parser.parse_args().panels)
    print(json.dumps(r))
    if r["strict"]["protected_errors"] or r["recovery"]["mismatches"]:
        raise SystemExit("unexpected mismatches")
