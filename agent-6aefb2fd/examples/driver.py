"""Executable synthetic example only. Use a new driver for each real task."""
import sys
from pathlib import Path
from lab import Run, mdtable

inp, out = map(Path, sys.argv[1:])
with Run(inp, out, __file__) as r:
    raw = r.read("survey", "measurements.csv")
    db = r.query("extract", "archive.sqlite",
                 "SELECT code,site,value_mm FROM readings ORDER BY rowid")
    agreement = r.reconcile("archive", raw, db, {"read_id":"code","station":"site","depth_mm":"value_mm"})
    r.check("multiset agreement including repeats", agreement["equal"], "audit/archive.match.json")
    rows, qa = r.clean(raw, {
        "read_id": {"note":"task.md • keep leading zeros"},
        "station": {"allowed":["NA","B"], "note":"NA is a station"},
        "depth": {"source":"depth_mm", "kind":"number", "source_unit":"mm", "unit":"cm",
                  "scale":0.1, "min":0, "missing":["","NA"], "note":"task.md"}
    }, key=["read_id"], drop_exact=True, iqr=["depth"], within=["station"])
    r.check("no conflicting values per reading ID",
            not any(g["varying"] for g in qa["repeated_keys"]), qa["repeated_keys"])
    stats = r.summarize("depth_by_station", rows, "depth", "station", unit="cm")
    flagged = set(qa["iqr_flags"]["rids"])
    other = r.stage("no_iqr", [t for t in rows if t["_rid"] not in flagged],
                    "Sensitivity only. Omit station-specific IQR flags.", rows)
    sensitivity = r.summarize("sensitivity", other, "depth", "station", unit="cm", population="no_iqr")
    plot = r.plot("distribution", stats, rows, title="Observed depth by station",
                  xlabel="Depth (cm)", fmt="svg")
    main = [{k:v for k,v in d.items() if k in ("group","n","missing","mean","median","sd")} for d in stats]
    for j, d in enumerate(main):
        for k in d:
            r.bind(f"/primary/{j}/{k}", "depth_by_station.json", f"/{j}/{k}")
    limits = "测站抽样设计未知，仅描述本批读数。极端值保留，缺测和非法数值未插补。"
    report = r.report("""# 合成示例 · 测站深度

原始 {{audit/cleaned.quality.json#/n_raw}} 行。按任务书移除完全重复的额外记录后，
保留 {{audit/cleaned.quality.json#/n_kept}} 行。两站均值分别为
{{depth_by_station.json#/0/group/station}} 站 {{depth_by_station.json#/0/mean|.3f}} cm 和
{{depth_by_station.json#/1/group/station}} 站 {{depth_by_station.json#/1/mean|.3f}} cm。
用毫米值乘 0.1 转为厘米。按非缺失深度统计，sd 是样本标准差。
缺测 {{audit/cleaned.quality.json#/event_counts/missing}} 格，
另有 {{audit/cleaned.quality.json#/event_counts/invalid_numeric}} 格未能解析。
站内 1.5 倍四分位距规则标出 {{audit/cleaned.quality.json#/iqr_flags/n_in_population}} 行。
若仅作敏感性分析，暂时排除这些行，NA 站的有效 n 降为 {{sensitivity.json#/0/n}}，
均值变为 {{sensitivity.json#/0/mean|.3f}} cm，低于 B 站的 {{sensitivity.json#/1/mean|.3f}} cm。
两站的均值排序依赖高值，应复核该次读数。

""" + mdtable(main, ["group","n","missing","mean","median","sd"]) +
        f"\n\n![每个点为读数，菱形为均值]({plot})\n\n" + limits +
        "\n\n查阅 [原记录](audit/survey.raw.json)、[改动](audit/cleaned.changes.csv)、"
        "[表库核对](audit/archive.match.json) 和 [分母明细](audit/depth_by_station.members.csv)。\n")
    r.finish(dict(case_id=r.case["case_id"], status="complete", primary=main, figure=plot, report=report,
                  evidence=["cleaned.csv","depth_by_station.json","audit/run.json","sql/extract.sql",
                            "audit/archive.match.json","audit/depth_by_station.members.csv","sensitivity.json"],
                  uncertainty=limits, changes="audit/cleaned.changes.csv"))
