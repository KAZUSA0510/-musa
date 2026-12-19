# 方案接口与复跑

入口为 `python scripts/study.py run PLAN NEW_DIR --input ROOT`。输入方案为 UTF-8 JSON。现场有 `ROOT/case.json` 时读取其 `case_id`，否则在方案中显式填写。文件路径相对 ROOT。输出目录须为空以免混用旧证据。仅在获准的分析区保存原始快照。

## 顶层键

| 键 | 取值、默认与作用 |
|---|---|
| source | 必需。`{"file":"table.csv"}` 默认首行标题、UTF-8 可带 BOM。可指定 `encoding`、`delimiter`。无标题才提供 `columns` 数组。TSV 按制表符。JSON 数组或 JSONL 每行一个对象，嵌套 JSON 用 `"path":["dataset","rows"]`。SQLite 用 `{"file":"a.db","table":"observations"}` 或 `{"file":"a.db","sql":"SELECT * FROM t WHERE v>? ORDER BY id","params":[0]}`。 |
| dictionary, source_refs | 写字典来源、位置及依据。source_refs 为其他需打包的原始输入相对文件名数组。缺字典时如实说明未知字段。 |
| database | 若有独立 SQLite，使用同上 table 或 sql 形式。加 `"map":{"id":"sample_id","y":"value"}` 指定原表列到查询列，缺省取同名交集。查询返回应与原表同一粒度。额外任务 SQL 单独执行。 |
| numeric | 要用于统计和精确数值核对的列。`{"y":"mm","x":{"unit":"d","integer":true,"min":0,"max":365}}`。单位不明用 `"?"`，确认读数同尺度才可作带保留的描述。转换示例见下。 |
| missing | `{"*":["NA"],"y":["below detection"]}`。只有字典允许时才作缺失处理，删失数据需保留限值并另选模型。空白和 NULL 缺省视为缺失。字符串去外空格、区分大小写。数值哨兵由对应 numeric 下的 sentinels 指定，十进制等值识别。 |
| dates, allowed | `{"date":"%Y-%m-%d"}` 指定严格日期格式，输出 ISO。`{"arm":["A","B"]}` 限定原始类别，其他值标记待核对。ID 默认为文本，保留前导零。 |
| key, duplicate_fields, deduplicate | key 是业务唯一键列名数组，可含时间/条件。duplicate_fields 为比较相同值所用列，默认全部。默认 keep 报告但保留。key 策略要求明确业务键，隔离缺键和同键冲突，完全一致仅留首条。exact 只在明确授权时按 duplicate_fields 留首条。逐项保存依据和变更。 |
| alpha, seed, draws, max_loss | 默认 0.05、20261、2000、0.5。重抽次数 200–50000。任一组在候选行中的无效或未配对比例超过 max_loss 时保留描述并暂停推断，门槛属工程提醒，可依任务预设调整。还需核查缺组标签、抽样和筛选损失。 |
| jobs | 必需。每项一个问题，用以下对象组合。 |

```json
{"numeric":{"mass":{"unit":"g","unit_field":"unit","factors":{"mg":0.001,"g":1},"sentinels":[-999],"min":0}}}
```

`unit_field` 指**原始单位列**，清洗表另存 `_audit_raw_原单位列`。转换成功时该列更新为目标单位，若同一单位列对应多个不同目标单位，改按字段使用 `_audit_unit_数值列`。倍数须为正，未知映射隔离。不同量纲、带偏移换算、混合字符串、比例和小数逗号先写明规则并单独变换。全局审查 `quality.json`、`descriptive.csv` 和 `global_flags.csv` 覆盖所有声明的数值字段。

## jobs 每项一个对象

`id` 用 1–60 位字母、数字、下划线或短横线。`y` 必须声明在 numeric。`question` 写研究问题，`justification` 说明选择理由，`independence` 写独立分析单位的设计依据，明确存在未处理依赖时传布尔 false 暂停推断。每项可用 `where` 精确筛选清洗后值，数组表示任一，键之间为且。按分组字段实际类型填值。

```json
[
  {"id":"profile","kind":"describe","y":"mass","group":"arm"},
  {"id":"diff","kind":"groups","y":"mass","group":"arm","levels":["B","A"],"method":"welch","where":{"visit":"pre"}},
  {"id":"paired","kind":"paired","y":"mass","group":"visit","levels":["post","pre"],"pair_id":"id"},
  {"id":"strata","kind":"groups","y":"mass","group":"age","bins":{"cuts":[5,10],"labels":["low","middle","high"],"right":true},"method":"rank"},
  {"id":"trend","kind":"association","x":"time","y":"mass","method":"spearman"},
  {"id":"adjusted","kind":"regression","x":["dose","time"],"y":"mass","method":"hc3"}
]
```

以上是独立的写法示意，实际只选择有依据的任务。`levels` 决定纳入组与方向，两组为第一组减第二组，缺省按首次出现顺序。分箱 right 为真时区间右闭，等于切点的值归低组。原始类别保留为字符串，数值类型按浮点比较。`threshold` 是与主效应同尺度、同方向的已知阈值。`labels` 可映射字段、单位、组名到简洁图中文字。默认 `plot` 和 `sensitivity` 为真，批量探索可设假减少重复出图与删点重算，关键图仍需提交。

- `describe` 输出分组或整体描述。`groups` 用 welch、classic 或 rank。两组以上先检验总体，再按 `pairwise` 查看每组对。超过十组应确认分组与比较计划。
- `paired` 要求长表且每个对象每个条件至多一条有效记录，先按 ID 对齐。`association` 用 pearson 或 spearman。`regression` 用 hc3 或 ols，首个 x 为主效应，全部系数和诊断见 `coefficients`、`influence.csv`。
- 各问题独立取所需完整记录。`flow.analysis_n` 的配对单位为对，`used_rows` 为行。所有推断问题的主检验组成一个 Holm 族，无法检验者留在族内按 1 占位校正但不报告虚构 p。每个多组问题的两两比较单独成族。若任务规定其他比较族或 FDR，按其定义另算并明确标记。

## 从输入追到报告

1. `raw/` 原件与 `raw_records.csv` 记录表。`_audit_row` 为去掉表头和空记录后从 1 开始的记录号，空 CSV 记录位置见 source。SQL 应指定稳定排序。`changes.csv` 保留原值与规则，`decisions.csv` 给逐行取舍，`clean.csv` 为保留表。无效格留空，其他有效列仍可用。
2. `database.json`、`query.sql`、`query.csv` 和 `db_diff.csv` 记录只读查询及逐值多重集核对。数值列按十进制值比较，文本精确比较，空白与 NULL 视为相同，另列查询空值计数。差异先查字段映射、精度、版本和空值语义。匹配仅适用于映射投影。SQLite 为主表时结构与 SQL 在 `analysis.json/source` 与 `source.sql`。
3. `jobs/ID/` 下的 `sample.csv`、`membership.csv`、`statistics.json` 和 `figure.png` 对应该问题。`analysis.json` 包含全精度数值，`report.md` 仅供阅读。来源定位可写 `analysis.json → jobs → diff → primary → ci`。`run.log`、`hashes.json`、`plan.json`、`code/`、`replay.txt` 用于复现。证据内不要改原文件，在新目录复跑并更新结果。
4. 选用 compose 时，把原契约需要的文本、数组、对象与 `{"$stat":"jobs.diff.primary.ci"}` 组合。含点的列名或数组索引用 `{"$stat":["jobs","diff","primary","ci",0]}`。模板不执行表达式。原样保留来源与模板于 `delivery/`，重验用 `compose.py TEMPLATE EVIDENCE OUT --input ROOT --check`。普通 check 同时检查已绑定结果与模板的一致性。自编结果需自行验证数字。自动检测支持常见键列表、required_fields、required_files 和普通 JSON Schema 的部分检查，异形合同以原文为准。
5. 缺库、查错表、查询不一致时可先交标明限制的可信主表分析，不能伪造 SQL 结果。缺输入、无可用记录、零方差、不可估、错误配置、契约不符均先查日志修复对应环节。必要时只报告描述与未完成原因。
