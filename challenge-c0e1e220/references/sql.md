# 用原库独立复算

先看 `sqlite_master`、`PRAGMA table_info`、唯一性、空值与存储类型。脚本用只读连接。不要把已清洗的数据重新导入库再称为独立复算。下面是**合成称重示例**，仅在字段、单位、缺失语义与业务键相符时借用。正式库要依据实际字典改写。禁止不经检查把任意文本 CAST 为实数，SQLite 的无效文本转换可能产生零。

```sql
SELECT sql FROM sqlite_master WHERE type='table' AND name='weighing';
PRAGMA table_info("weighing");
SELECT typeof(mass) AS storage, unit, COUNT(*) AS rows,
       COUNT(mass) AS non_null, COUNT(DISTINCT id) AS ids
FROM weighing GROUP BY typeof(mass),unit;
SELECT id,COUNT(*) AS n FROM weighing GROUP BY id HAVING COUNT(*)>1;
```

查回重复编号的原行。只有同一测量事件、同内容并经授权保留唯一记录时才能按业务键去重。下例假设 id 非空、行号可用、mass 是数值列，且重复键已证实内容一致。若原库无 rowid 则用可靠排序字段。无键不应对所有实数做 DISTINCT。

```sql
WITH numbered AS (
 SELECT *, ROW_NUMBER() OVER(PARTITION BY id ORDER BY rowid) AS rn
 FROM weighing
), normalized AS (
 SELECT arm, CASE
   WHEN mass IS NULL OR mass=-999 THEN NULL
   WHEN unit='mg' THEN mass/1000.0
   WHEN unit='g' THEN mass
 END AS grams
 FROM numbered WHERE rn=1
)
SELECT arm, COUNT(*) AS eligible, COUNT(grams) AS n,
       COUNT(*)-COUNT(grams) AS missing, AVG(grams) AS mean_g,
       MIN(grams) AS min_g, MAX(grams) AS max_g
FROM normalized GROUP BY arm ORDER BY arm;
```

将实际汇总 SQL 单独保存为 `summary.sql`，查询和导出可用以下片段。路径、表、分组顺序按任务调整。

```python
import csv, sqlite3
from pathlib import Path
from contextlib import closing
db = Path("/input/measurements.db").resolve()
out = Path("/app/output")
with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as conn:
    conn.execute("PRAGMA query_only=ON")
    cur = conn.execute((out/"summary.sql").read_text(encoding="utf8"))
    with (out/"summary.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([col[0] for col in cur.description])
        writer.writerows(cur)
```

用原始完整精度比较每组有效 n、均值、最小与最大值。行数与类别要求精确一致。无源精度损失时浮点比较可用绝对容差 1e−10 加相对容差 1e−9，另列实际差值。若源表舍入，依据字典调整容差并同时报告未取整差异。数据库字段缺失、异量纲、编码冲突、关联使行数膨胀或查询失败时保留原错误与影响范围，避免将部分查询宣称为完全核对。
