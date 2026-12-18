---
name: clean-research-tables
description: "Clean published scientific aggregate tables and transcriptions using a data dictionary, unit and QC rules and a cleaning work order. 科研数据清洗与处理，追踪缺失、异常、重复、格式及单位转换，交付可复算的清洗表、问题明细和质量报告。"
---

# 让每个清洗值都能回到原表

适用于有字段依据的科研表格。读取真实材料，执行清洗并交付文件。已发表的汇总数不能当成个体观测。禁止插补缺失或无效源值、拟合总体分布、把不同组取平均或由常识补出「正确值」。同一份表的存储表示可按明确规则修复，保留原文。不要寻找或假设存在 gold 文件。

## 1. 先读工单与真实材料

平台上用 Python 3.9+，无需安装包。每个 shell 可能独立运行，需要时重新定义路径。本地把 S 换成本文件所在目录。

```sh
S=/skills/weekly-skill
W=/app/work
O=/app/output
mkdir -p "$W" "$O"
find /input -type f | sort
cat /input/case.json
```

打开实际的 `task.md`、工单、字典、逐指标单位与 QC 规则、转录表和必要的表注原文。在 W 记下每项任务的要求、依据定位、输出文件名或 JSON 键、行粒度、排序、分母和检查方法。优先实现工单指定的文件和 `output_contract` 全部字段。不要按示例臆测原始列名、状态码或输出结构。

## 2. 从输入生成规则，先看罕见值

对每份矩形文本表，用实际路径替代 RAW。编码和分隔符以材料为准。其他格式、跨表、复合统计量和数据库按 [适配与交付](references/delivery.md) 先做可复跑投影，保留原文件哈希、原始 ID、表号和行列映射。

```sh
python3 "$S/scripts/audit.py" inspect "$RAW" --inventory "$W/tokens.csv"
```

按频数和 `signals` 排查全部单位、缺失标记和罕见写法。字段名、键、数值、单位分别处理。只按工单依据修复可确定的表示错误。阅读 [规则接口](references/rules.md) 和 [示例配置](examples/rules.json)，为真实材料写 W 下的 `rules.json`。规则多时用适配脚本从字典和单位表生成，校验每项映射恰有一个来源。**字典未覆盖的指标和单位必须列明。**

- 业务键要区分表、组、时间、分层、指标和统计量。流水号通常只用于追溯。规范化后检查键碰撞，按工单区分等价副本、真实冲突和独立组。整行选优用 `"selection":"row"`，按 `priority` 选择同一来源，禁止拼接候选行。
- 空白、未测、未检出、删失、无效、不适用、真零分别记录。先判缺失码，再换算，再按目标单位判边界与整数。检出限单列，禁止把界限当测量值。未知单位不猜。核对比例与百分数、换算方向和有效位，区分硬失败与带标记保留的软告警。不要按汇总行分布擅删高值。
- 内置行为不符合工单时，用 `scripts/rules.py` 的 `evaluate(raw,unit,metric_spec,config)` 或专用适配代码执行所需规则。保留处理前后值、单位、动作、依据、去向及不确定性。不要为迁就配置省掉任务。

## 3. 立即执行，保存真实阶段产物

```sh
python3 "$S/scripts/audit.py" run "$RAW" "$W/rules.json" "$W/audit-1"
head -n 60 "$W/audit-1/report.md"
```

run 已自动从原表重算并核验，出错看 stderr 后换新目录重跑。先把已有的真实结果和标明局限的阶段 JSON 写到 O，再完善。不要把大表全部打印到对话里。汇总异常原因，逐类至少反查一条原格并手算，检查所有冲突和未匹配项。修正有证据的规则后整批复跑。

| 工单关心什么 | 从哪里取数 |
|---|---|
| 每条原始记录及去向 | `ledger.csv` 包括搁置和被替代项。`changes.csv` 每个变化或排除的格一条，`issues.csv` 含未改值的告警。 |
| 下游值 | `clean.csv` 为所选长表，`usable=1` 才可用。整行模式用 `wide.csv`。按工单另存全部行或仅可用行，别擅自删空值。 |
| 重复与质量 | `groups.csv` 计值格组，`row_groups.csv` 计整行组。`quality.json` 分去重前、保留后，缺失、无效、删失、待判与总空值分别计数。 |

先读 `quality.json` 的 `source_columns` 核对所有列的角色与原始空白，检查被标为 context 的列是否漏配。按 `decision_index` 的影响格数、保留数、可用数及原格示例逐类复算。动作可能重叠，按 `ref` 去重后再报受影响格数。

## 4. 交付后从最终文件反查

在 `/app/output` 按工单生成精确命名的清洗表、问题与变更明细、规则、报告及其他指定文件。保留允许的快照、适配代码、依赖版本、命令与日志，使原材料能一键复算。按要求提供图表或查询证据，可编辑办公文件附真实渲染预览。涉及统计时说明汇总粒度与适用边界。

从**最终落盘文件**重算数量、率及分母，写 `result.json`。逐字保留 `case_id` 及其类型、原合同键名与层级。给实际数值、证据定位、运行状态、变化和不确定性。分别说明材料缺失、证据不足、执行失败以及影响范围。遵守文件白名单。

按 [交付核对方法](references/delivery.md) 在 W 写 `checks.json`，将文件和计数指向本案真实字段。对可按唯一键还原的 CSV，配置 `tables[].match`，即使改名或排序也要从原表复核每个交付值。

```sh
python3 "$S/scripts/verify.py" /input/case.json "$O/result.json" --checks "$W/checks.json" --audit "$W/audit-1"
```

无 `match` 时省略 `--audit`。无文件约定时两项都省略。对 `unchecked_columns`、无法一一对应的变换及派生统计，在适配脚本逐项补验。检查空项、`manual_review`、未覆盖的约束与所有工单要求。自由文本合同由适配脚本补断言。通过核对只能证明已检查部分一致，不能替代原始依据。
