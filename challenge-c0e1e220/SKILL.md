---
name: audit-statistics
description: 统计分析与结果解读。读取科研表格、数据字典及 SQLite，核对来源，按独立组、配对或连续变量设计计算描述统计、检验、效应量与区间，生成可复算图表并核查交付字段。用于数据分析与结果复核，范围不含实验设计、样本量规划或论文写作。
---

# 从原始记录到可复核结论

先看问题与数据，再决定分析。正式交付由当前案例的任务书和 `output_contract` 决定。下面的命令以比赛路径为例，其他环境换根目录即可。只读输入，在工作区写方案、转换与复算代码。

## 1. 读原件，确定要回答的问题

```sh
S=/skills/weekly-skill/scripts
mkdir -p /app/work /app/output
python "$S/study.py" inspect --input /input
```

- 读完 `/input/case.json`、实际 `task.md`、字典、来源说明与限制。清单只显示开头。打开表格并只读查询真实库，核对列名、类型、主键、行数、单位、精度、缺失编码和版本。若有资源清单，核查可用包。记录具体文件、表/列或页码，冲突按原始证据与任务授权裁定。
- 在工作区列出“问题 → 分析单位 → 分母/方向 → 指标与单位 → 要交的字段/文件 → 复算方式”。先保存能确认的输入标识、来源、缺口和状态。时间紧优先交主结果与可复算证据，再补图与敏感性。保留时间复查最终文件。
- 数据标签、示例、网上同名数据不能替代现场文件。核查变体和原始精度，勿擅自替换行、四舍五入后去重、把类号当连续量、臆造化学单位或把合法零当缺失。数值相同不证明观察对象相同。先分清业务重复、相同测量、不同时间的重复测量和跨表一对多连接。

## 2. 把字典和设计写成一份小方案

看 [方案接口](references/plan.md) 与 [最小方案](examples/plan.json)。先写 `/app/work/plan.json`。下面仅示意键名，字段、单位、层级顺序、问题、独立性依据都要取自案例。不要在正式分析中运行示例数据。

```json
{
  "source": {"file":"records.csv"},
  "source_refs":["dictionary.md"],
  "dictionary":"dictionary.md 的 measurement 与 condition 定义",
  "database":{"file":"records.sqlite","table":"observations"},
  "numeric":{"measurement":"mm"},
  "jobs":[{"id":"main","kind":"groups","group":"condition","y":"measurement","method":"welch",
           "question":"条件间平均测量值相差多少？","justification":"目标为均值，允许组间异方差。"}]
}
```

- 依问题预定方向、显著性水平、比较族和实际意义阈值。独立均值差选 `groups/welch`，三组以上先给总体 Welch ANOVA，再看带 Holm 校正的组对。题目指定经典 ANOVA 时核对假设并用 `classic`。偏态小样本、顺序尺度且问题关注排序时用 `rank`。诊断辅助判断模型是否合适，不能根据 p 值择优换检验。
- 配对数据用 `paired` 加 `pair_id`，看差值分布。连续关联用 `association`，线性或单调需看散点。调整协变量用 `regression`，目标自变量放首位，核查残差、影响点、非线性和混杂。只要求描述时用 `describe`。详见[方法与边界](references/methods.md)。
- 任务指定的规则、SQL、变换、区间、方法与产物优先。需要派生分组、精确查询、长宽转换、聚类推断或脚本不支持的方法时，在工作区写小型案例脚本完成对应步骤。保留原表、行号对应、实际代码和变换前后计数。不要为套脚本改变问题。

## 3. 跑出证据，检查异常

```sh
python "$S/study.py" run /app/work/plan.json /app/output/evidence --input /input
```

选择全新证据目录。查看 `run.log`、`analysis.json` 的 `issues` 和各 job，再看 `report.md` 与实际 PNG。退出码 2 表示有缺口，保留可用结果，依据报错修复后在新目录重跑。环境缺包时先用已有工具交付可验证部分。原始材料缺失、科学上无法判断、代码执行失败须分开报告。

- 逐项核对 `quality.json`、`changes.csv`、`decisions.csv`、`global_flags.csv`、`jobs/<id>/membership.csv`。总数应能从原始行、重复/冲突、筛选、缺失、未配对逐步对到有效 n。组内围栏与总体围栏分开。比较保留与排除可疑行的估计、区间和方向，不能自动删掉极端真值。
- SQLite 看 `database.json` 的实际结构、SQL 与返回类型，用 `db_diff.csv` 定位差异。核对投影是否覆盖全部要求字段，复查主键、NULL、单位和数值精度。另存题目要求的具体分组查询与返回值。未查询或失败时不要声称数据库已验证。
- 运行 `python "$S/recheck.py" /app/output/evidence` 复核样本表与数字。再从原始行或另一条 SQL 独立复算至少一个关键估计及区间或自由度，记录数值、容差与差值。数据库分组汇总可参考[查询示例](references/sql.md)。检查检验和区间对应同一个量、同一方向和分母。手工查看图的轴、单位、点数、图例、异常值、置信水平与中文缺字。

## 4. 按原契约完成交付

`analysis.json` 是计算底稿。实际 `/app/output/result.json` 必须有原始类型的 `case_id`、所有指定字段、层级、单位和实际值。按要求交付文件名、相对路径和格式。把证据定位、运行状态、限制、变更与待人工确认项放在相应字段，严格封闭的结构用附属报告补充。

可写一份匹配契约的模板，例 `{"estimate":{"$stat":"jobs.main.primary.estimate"},"n":{"$stat":"jobs.main.flow.analysis_n"}}`。按实际字段扩充或改写，用下面首条命令生成结果并记录数字来源。已有自编结果可直接用第二条检查。字段语义和非标准契约需人工逐个核对。

```sh
python "$S/compose.py" /app/work/template.json /app/output/evidence /app/output --input /input
python "$S/study.py" check /app/output --input /input --evidence /app/output/evidence
```

最后写出能独立阅读的案例解读。先回答谁比谁高或低、相差多少、区间有多宽，再给方法理由、假设诊断、统计量、自由度、原始与校正 p、效应量定义、图表、敏感性和适用范围。说明剩余混杂、测量误差与实际意义。无阈值时保留判断，证据不足不能宣称等效。把新增脚本、SQL、模板及复跑命令一起交付。不得把演示结果、通用报告或未核查的占位内容当作答案。
