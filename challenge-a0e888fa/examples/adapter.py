"""Synthetic example. Copy into the work folder as rerun.py. Replace the whole contract for a real case."""
from scripts import run


def solve(j):
    m=j.units("units.csv", limits={"min":"min","max":"max","warn_max":"warn_max"})
    m["load"]["numeric_missing"]={"-999":"sentinel"}
    m["share"]["embedded"]=["%"]
    cfg=dict(basis="dictionary.csv lines 2–8. First equivalent retained, unresolved conflicts held.",
             delimiter=",",id="rid",key=["table","arm","day"],normalize={"arm":"fold"},
             missing={"":"blank","ND":"not_detected","-999":"sentinel"},
             cells=[dict(metric_col="measure",value="reading",unit_col="unit")],metrics=m)
    b=j.clean("table.csv",cfg)
    clean=j.csv("selected.csv",[
        dict(id=r["source_id"],**r["key"],metric=r["metric"],reading=r["clean_value"],unit=r["target_unit"],
             op=r["comparator"],limit=r["bound"],state=r["state"],usable=r["usable"]) for r in b.kept],
        columns="id table arm day metric reading unit op limit state usable",key=["table","arm","day","metric"])
    log=j.csv("audit.csv",[
        dict(id=r["source_id"],ref=r["ref"],raw=r["raw_value"],unit=r["raw_unit"],state=r["state"],
             choice=r["disposition"],winner=r["chosen_id"],reason=r["why"],basis=r["basis"]) for r in b.ledger],
        key=["ref"])
    if len(log)!=len(b.raw) or any(bool(r["reading"])!=(r["usable"]=="1") for r in clean):
        raise ValueError("Coverage or missingness invariant failed")
    j.text("quality.md","# 合成示例\n\n"+b.qc()+"\n"+j.inventory())
    j.checks={"paths":["/files"],"tables":[
        {"file":"selected.csv","key":["id","metric"],"counts":{"/retained":{},"/usable":{"usable":"1"}},
         "rates":{"/missing_rate":{"where":{"state":"missing"},"atol":"1e-12"}},
         "match":{"map":{"id":"source_id","table":"key.table","arm":"key.arm","day":"key.day",
                         "metric":"metric","reading":"value","unit":"unit","op":"comparator",
                         "limit":"bound","state":"state","usable":"usable"}}}]}
    return dict(status="review" if b.pending or not b.usable else "processed",
                files=["selected.csv","audit.csv","quality.md","rerun.py"],retained=len(clean),
                usable=sum(r["usable"]=="1" for r in clean),
                missing_rate=sum(r["state"]=="missing" for r in clean)/len(clean) if clean else None,
                evidence=["audit.csv / ref → table.csv, logical row and field", "quality.md / 规则与原格证据"],
                uncertainty=[r["where"]+" "+r["why"] for r in b.pending])


if __name__=="__main__":
    run(solve)
