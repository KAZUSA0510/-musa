"""Build an explicitly synthetic offline input directory, including a real SQLite fixture."""
import csv
import json
import shutil
import sqlite3
import sys
from pathlib import Path
from contextlib import closing


def build(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(Path(__file__).with_name("measurements.csv"), folder/"measurements.csv")
    with (folder/"measurements.csv").open(encoding="utf-8", newline="") as f:
        with closing(sqlite3.connect(folder/"archive.sqlite")) as db:
            db.execute("CREATE TABLE readings (code TEXT, site TEXT, value_mm TEXT)")
            db.executemany("INSERT INTO readings VALUES (?,?,?)", list(csv.reader(f))[1:])
            db.commit()
    case = {"case_id":"synthetic-depth-example", "output_contract":{
            "required_fields":["case_id","status","primary","evidence","uncertainty","changes","figure","report"]}}
    (folder/"case.json").write_text(json.dumps(case,indent=2),encoding="utf-8")
    (folder/"task.md").write_text(
        "合成示例。核对 CSV 与 archive.sqlite，按测站描述深度，单位 cm。read_id 为文本读数编号，"
        "同一编号全行完全相同仅保留首行。station 的 NA 是站名。depth_mm 为非负数，"
        "NA 表示缺测，非法输入留空，异常标记保留，按站内非缺失值计算。输出表、图、复核证据和不确定性。",
        encoding="utf-8")


if __name__ == "__main__":
    build(sys.argv[1])
