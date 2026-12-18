"""Controlled synthetic aggregate-table corruption and replay, no official cases."""
import argparse
import csv
import hashlib
import io
import json
import sys
import tempfile
import time
from collections import Counter
from decimal import Decimal as D
from pathlib import Path


def fixture(blocks):
    """Start from known values. Define representations independently of the cleaner."""
    raw=io.StringIO(newline="")
    writer=csv.writer(raw)
    writer.writerow(["rid","panel","arm","reading","unit"])
    truth={}
    for p in range(blocks):
        for j in range(100):
            rid=f"{p:04}-{j:02}"
            arm=f"Film-{j}"
            value=(p*73+j*19)%7900+100
            source=str(value)
            unit="µg/L"
            expected=D(value)/1000
            disposition,state,kind="keep","valid","ordinary"
            if j==0:
                source,expected,kind="0",D(0),"zero"
            elif j==1:
                source,state,expected,kind="ND","missing",None,"ND"
            elif j==2:
                source,state,expected,kind="<50","censored",D("0.05"),"limit"
            elif j==3:
                source=source[:1]+"\u200b"+source[1:]
                kind="invisible"
            elif j==4:
                arm,disposition,expected,kind=" na ","hold",None,"missing_key"
            elif j==5:
                source,state,expected,kind="−1","invalid",None,"hard_limit"
            elif j==6:
                source,state,expected,kind="-999.0","missing",None,"sentinel"
            elif j==7:
                kind="equivalent"
            elif j==8:
                disposition,expected,kind="hold",None,"conflict"
            elif j==9:
                unit,state,expected,kind="ppm","review",None,"unknown_unit"
            elif j%3==0:
                source=f"{value}e-3"
                unit="mg/L"
            writer.writerow([rid,p,arm,source,unit])
            truth[rid]=(disposition,state,expected,kind)
            if j in (7,8):
                writer.writerow([rid+"b",p," "+arm.upper()+" ",str(D(value+(j==8))/1000),"mg/L"])
                truth[rid+"b"]=("superseded" if j==7 else "hold","valid",None,kind)
    return raw.getvalue().encode(),truth


def run(audit,blocks,repair):
    raw,truth=fixture(blocks)
    spec={"basis":"Synthetic film table. Panel plus arm, case/outer spaces insignificant. NA is missing. First equivalent wins. Different observations held. U+200B is a known copying fault.",
          "delimiter":",","id":"rid","key":["panel","arm"],"normalize":{"arm":"fold"},"missing_keys":["NA"],
          "cells":[{"value":"reading","metric":"load","unit_col":"unit"}],
          "metrics":{"load":{"unit":"mg/L","units":{"μg/L":"0.001"},"missing":{"ND":"not_detected"},
                              "numeric_missing":{"-999":"sentinel"},"min":"0","max":"10"}}}
    if repair:
        spec["metrics"]["load"]["strip_format"]=["U+200B"]
    def read(path):
        with path.open(encoding="utf-8",newline="") as f:
            return list(csv.DictReader(f))
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        data,conf=root/"input.csv",root/"rules.json"
        data.write_bytes(raw)
        conf.write_text(json.dumps(spec),encoding="utf-8")
        times=[]
        snapshots=[]
        for name in ("one","two"):
            folder=root/name
            start=time.perf_counter()
            audit.emit(data,conf,folder)
            times.append(round(time.perf_counter()-start,3))
            snapshots.append({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()})
        ledger=read(root/"one"/"ledger.csv")
        cleaned=read(root/"one"/"clean.csv")
        kept={r["source_id"]:r for r in cleaned}
        if len(kept)!=len(cleaned) or len(ledger)!=len(truth) or {r["source_id"] for r in ledger}!=set(truth):
            raise ValueError("source ID coverage or uniqueness")
        failures=Counter()
        for r in ledger:
            rid=r["source_id"]
            disposition,state,number,kind=truth[rid]
            ok=(r["disposition"],r["state"])==(disposition,state)
            row=kept.get(rid)
            ok=ok and (row is not None)==(disposition=="keep")
            if row is not None:
                ok=ok and row["state"]==state and row["usable"]==str(int(state=="valid"))
                if state=="valid" and number is not None:
                    ok=ok and row["unit"]=="mg/L" and row["value"]!="" and D(row["value"])==number
                else:
                    ok=ok and row["value"]==""
                if state=="censored":
                    ok=ok and row["unit"]=="mg/L" and row["reason"].startswith("<") and D(row["reason"][1:])==number
            if not ok:
                failures[kind]+=1
        return dict(version=audit.VERSION,strip_format=["U+200B"] if repair else [],source_sha256=hashlib.sha256(raw).hexdigest(),
                    input_rows=len(truth),retained=len(kept),usable=sum(r["usable"]=="1" for r in cleaned),
                    mismatches=sum(failures.values()),by_kind=dict(failures),seconds=times,identical_replay=snapshots[0]==snapshots[1])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blocks",type=int,default=2,help="102 records per synthetic panel")
    args=parser.parse_args()
    if args.blocks<1:
        parser.error("positive block count required")
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
    import audit
    for repair in (False,True):
        result=run(audit,args.blocks,repair)
        print(json.dumps(result))
        if not result["identical_replay"] or result["by_kind"]!=({} if repair else {"invisible":args.blocks}):
            raise SystemExit("unexpected synthetic result")
