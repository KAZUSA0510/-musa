---
name: research-data-workflow
description: Run reproducible multistep scientific data analysis from case files, data dictionaries, CSV, spreadsheets or SQLite through cleaning, statistics, plots and a source-linked report. Use for 科研多步骤数据分析、清洗审计、分组比较、数据库核对、图表与报告复算. Preserve the original output contract, row lineage and uncertainty.
---

# 科研多步骤分析

在当前案例实际运行分析。先找任务书和数据字典，按原文交付每一问的答案、计算证据和可重跑的代码。按案例选择下列工具，遇到特殊要求可直接扩展 Python 或 SQL。原件只读。不要从数据集名、领域标签、示例或记忆推数值。

## 1 · 先核实问题与原件

安装路径默认如下。换目录时修改 S。每个 shell 重新设变量或使用绝对路径。

```sh
S=/skills/weekly-skill
mkdir -p /app/work /app/output
cd /app/work
python "$S/scripts/probe.py" /input /app/work
cat /input/task.md
```

读取实际的 /input/case.json、任务正文、字典、出处/版本与所有关联素材。task.md 不在该处时按清单定位。inventory.json 含首行预览、粗略分布、表结构和哈希，长内容已截断，回到原件看全。若 JSON 内嵌数组，先看键、长度、首尾行和非数据字段。探测按有表头预读，列数、分隔符、缺失标记和首条是否是观测都要亲自确认。

* 在工作区列“原问题或合同字段 → 口径/单位/分母 → 来源表列或文件位置 → 所需文件/值 → 验证方式”。保存原 case_id，逐项读取 output_contract 的类型、嵌套、必填、命名和路径。JSON 中要求的实值直接填，路径不能替代要求的记录或数值。
* 确认实验单位、唯一键、重复测量、响应与分组、派生公式及时间范围。全文表、预览、SQL 镜像不能拼成更多观测。字典规定和观测冲突时保留两个证据、量化影响，说明选哪一版及原因。类别数字不能自动做连续变量，ID 保留前导零，零与空值分开。
* 优先完成最小可交付结果。先保存已证实的数值、证据和明确标作部分完成的结果，再加专项分析。给复算与核图留出时间。平台预算 64 次请求、900 秒，避免打印整张表。

## 2 · 在工作区编写并执行本例脚本

先读 [可执行短例](examples/driver.py) 和 [接口与选法](references/analysis.md) 的相应段落。新写 /app/work/run_case.py，用实际字段、查询、问题、结论和路径。示例的测站、去重许可、报告句式和字段集合仅适用于示例。脚本从 sys.argv[1:] 接收原件目录和新的结果目录，便于复跑。

```sh
cd /app/work
S=/skills/weekly-skill
PYTHONPATH="$S/scripts" python run_case.py /input /app/work/v1
python "$S/scripts/audit.py" /input/case.json /app/work/v1
```

建议用 `with Run(inp,out,__file__) as r:`，参见示例。每次重跑换 v2 等新目录，复用已核准的参数和脚本。脚本会把操作日志、行级证据、运行版本和重跑代码写入结果目录。自编辅助模块、外部配置和绘图源码也要保存进 reproduce/，用相对路径。也可只用 probe、统计函数或独立 audit 完成本例。

1. **读入和核对**。保存快照与字段映射（原名、语义、类型、单位、变换和依据）。读取真正的 SQLite 表结构、键、粒度与行数，运行题目指定的 SQL，保存语句、参数、输出和失败。用同口径独立计算再核对。表库对齐须计入重复次数，定位差异行，不能只比 COUNT。连接前后检查空键、基数、未匹配和行膨胀。
2. **清洗**。按字典标缺失、解析类型、统一单位、查范围与类别、识别完全重复与同键冲突、标异常、确定各分析子集。逐步记录前后行数、变化的分布、原值、新值、行号、原因。默认标记可疑值，保留重复观测。删除、填补、合并需要依据。有争议时并列保留/排除两种结果，量化主结论变化。用 qa['iqr_flags'] 区分异常格数和唯一行数，报告中的计数也从文件填入。分母按分析所需列确定，列出每组总数、有效 n 和排除数。
3. **计算与解释**。按原问题给总体、分组、差值、单位、效应大小和不确定性。明确样本标准差、分位算法、配对/独立、方差/分布证据、阈值和多重比较范围。相关检查成对缺失、异常点、分层和混杂。r.correlate 和 r.scatter 可分别核验系数和成对观测。推断要有设计依据，不能用 p 值代替科学解释。任务要求的其他统计、模型、查询、质量检查和特定文件须另写并运行。
4. **图和报告**。图要实际生成，交可打开的图片、底表和代码。按意图选图，注明变量、单位、样本量、颜色、聚合与误差线含义。检查渲染、字体、遮挡、坐标与极端值。报告先直答，再给关键数值、方法理由、质量影响、图表引用、限制与待确认事项。数字从未舍入结果回填。用 r.bind 把关键结果指向 JSON 证据，用 r.report 生成正文，避免二次抄数。
5. **交付**。r.finish 接收按原合同填好的字典，必须含原 case_id 与全部原字段。明确运行状态、来源、改动、不确定性。额外字段受限时写入相邻文件并按允许方式引用。缺材料、证据不足、执行失败分别说明，保留异常记录及未完成项。结构化空缺用合同允许的 null 或缺省值，严禁 NaN、Infinity、臆造数据、以零代替失败。

## 3 · 交回前

audit 会核对可识别的合同字段、哈希、行数、统计复算、只读 SQL 重放、已绑定数字、模板和点图底表。逐条修复错误并阅读 notes。它不能判断科学口径、自由文本内容或所有自定义合同。手工对照第一步清单逐项核验，挑关键数字从原始行独立重算，检查图形实际呈现与相对路径。若脚本中途退出，部分记录在 audit/run.json，未通过校验的草稿若存在则保留于 audit/unverified_result.json，修复后从原件复跑。无法恢复时仍按原合同补齐可证字段、如实披露局限。

把最新核验过的版本完整交到 /app/output，保证根下直接有 result.json，无旧版混入。例如首次交付用 `cp -a /app/work/v1/. /app/output/`，用实际版本替换 v1。再次运行 `python /skills/weekly-skill/scripts/audit.py /input/case.json /app/output` 并检查输出目录。若要求可编辑 Office 等，另交真正渲染的 PDF/PNG 预览。最后用任务要求的语言报告发现、证据路径和边界。
