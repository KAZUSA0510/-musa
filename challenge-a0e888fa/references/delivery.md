# 工单适配和最终交付

## 从原件到一条可检查的链

先做只读清单。给每个输入记录文件相对路径、SHA-256、编码、行数、版本、工作表或来源表号。先查字段的 distinct 值与频数，再决定哪些允许折叠，特别检查 U+00A0、U+200B、BOM、Unicode 减号、全角符号、脚注、十进制逗号、×10 指数和错误解码的单位。凡修复需给旧串、新串、规则 ID、依据位置、受影响 ID。不能唯一解码则隔离，不反复转码到「看似正常」。

针对单元格转录，按工单把读入的字段逐一映射到业务键、值、指标、单位、溯源字段和状态。不要遗漏字典未覆盖的剩余列，记录其保留方式。多个文件先加文件 ID 和原行号，工作表与 PDF 保留 sheet/格坐标或页、表、行、列及脚注范围。只在表层级上有清晰合并关系时展开合并标题，不能向下填充测量值。将临时投影行号和列到原件的对应关系写入 `origins.csv`。只为保留证据而加的文件名、行号、唯一流水号不能随意进入业务键。

- 只有原始 JSON 时用 `json.load(f, parse_float=str, parse_int=str)` 保留数值词形，同时单独区分 null 与缺键。Excel 先查公式与缓存值、日期系统、百分号显示及标识列零填充格式。原表若经 OCR，逐个目视复核疑点和极端值。
- 字典、单位表或主数据关联必须检查预期的多对一关系。在连接前列出重复字典键、左右未匹配和缺键记录，连接后断言原格数守恒，防止内联丢值及多对多放大。字典同指标不同面板有不同单位规则时，可用面板加指标生成复合规则名，交付时还原原名。
- 数据库只对获准的本地副本做只读查询。以 SQLite 为例，用 `sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)`，先读 schema、列类型、主键、空值分布，再做参数化查询。记录 SQL、绑定值、版本、行数、去重口径和异常。不要把查询失败当成零行。
- 联合字段如均值 ± SD、n (%)、区间，先确认统计量、分母和表注，按字典作整串匹配并保留共同来源。分别校验边界、整数、下界与上界、组内和、舍入容差与分母，仅在工单要求时做相应一致性检查。不从百分数倒算缺失个数。发现矛盾记录两端来源与受影响集合，按工单隔离或标记，不擅自改写。
- 判定异常时区分格式损坏、硬性不可能和可疑但合法。没有授权阈值时只作描述性 QC。工单若要求按分布标记，先限定同尺度同统计量的可比层，列样本数、四分位算法和阈值，处理样本不足与 IQR=0。不得由这些汇总格构造总体估计、显著性或个体分布。

## 整行去重、定制报告

整行选优优先用 `selection:"row"` 和工单指定的 `priority`。若动态指标、按完整性排序等超出内置规则，将来源行号临时加入内置键，使用 ledger 的解析结果按原业务键重新分组。逐组比较全行向量，按工单指定的可信来源、有效性、完整性、版本或时间顺序和并列处理规则选择**同一原行**。不要把「第一行」默认视作更可靠。近似文本匹配、容差比较仅生成候选，获准合并时记录距离、阈值和比较基准，避免 A≈B、B≈C 就传递成 A≈C。未裁定时保留全部冲突记录并明确排除范围。

示例片段展示如何把内部结果投影回原表顺序。按实际工单补充列名、缺失码、标志、去向及最终汇总。

```python
import csv, json
from collections import Counter
from pathlib import Path
audit = Path("/app/work/audit-1")
with (audit/"ledger.csv").open(encoding="utf-8",newline="") as f:
    rows = list(csv.DictReader(f))
by_cell = {(int(r["record"]), r["field"]):r for r in rows}
assert len(by_cell)==len(rows)
dispositions = Counter(r["disposition"] for r in rows)
usable = [r for r in rows if r["usable"]=="1"]
assert all(r["state"]=="valid" and r["clean_value"]!="" for r in usable)
changed = [r for r in rows if json.loads(r["actions"]) or
           r["disposition"]!="keep" or r["raw_value"]!=r["clean_value"]]
```

若工单要求每条源记录的处理状态，必须从全量 ledger 出发，不能只读 clean。把保留、折叠、冲突、待核对与值有效性分开记录。最终筛选和改名后重新聚合，不能把中间报告当最终质量数字。变更明细须使用实际最终值。交付路径、行序、数值精度、空值和状态码完全遵守合同。若要求独立脚本，将适配、审计、投影与复核串成一个入口，使用相对路径或参数，列出环境、命令、退出状态和输入指纹。仅提交必要文件，敏感材料留在授权范围。

## 完成前的反证检查

1. 对原件、解析表、去重表和交付表分别核算。输入单元数 = 保留 + 被替代 + 搁置；清洗记录 = 可用 + 保留空值；组数、组内行数、冗余条数各有定义。一个格同时有格式、单位、范围问题时按 ref 求并集。列出未受影响范围和零计数项。按工单另算原行数，切勿以值格数冒充原行数。
2. 对每项非恒等换算反算一例并核对字典方向。检查所有原始真零与空值去向，未识别单位、无效、冲突不能混入可用数值。确认不同来源、统计量、分组和时间点没有误并。全缺失列的分母为原行数，空表的率未定义。
3. 重新读回每个最终文件，断言原始 ID 覆盖、有效键唯一、规则引用可解、行列数和分类合计一致、合同每个路径存在。JSON 使用 `allow_nan=False`。比较重跑后的有序数据和内容哈希，时间与运行路径分开记录。
4. 若要求可视化，问题率用标明分母的点图或条形图，单位映射前后只在共同尺度比较，规则分布标出边界和排除数。附图源数据与代码。说明分析单位、独立性是否可判和不确定性。若不要求图，优先准确清洗与质量核对。
5. 文件损坏、权限不足、查询失败要附失败原因、影响范围和已保存结果。面向空表、全列缺失、字典缺席、未识别单位分别说明无记录、无有效值或无法判断。修正后在新目录重跑，不能沿用旧输出冒充本次结果。

## 对照最终交付物

[checks 示例](../examples/checks.json) 假定示例合同中 `files` 是相对文件名列表，`stats` 含 `retained`、`usable`、`missing` 三个整数。正式运行只采用真实字段名，不能照抄示例结果。检查配置仅在工作目录使用。

- `paths` 为 result 的 JSON 指针列表，如 `["/files/0/path","/report"]`。每个指针应指向一个文件名或一组文件名。可另用 `files` 声明工单固定路径。检查文件必须位于结果目录内、存在且不为空，返回 SHA-256。
- `tables` 每项的 `file` 相对于结果目录。`columns` 为必需列，`exact_columns` 可独立声明完整列名及顺序，`key` 为非空唯一联合键，例如 `["table","day","group","metric"]`。没有唯一键时省略此项。支持 `encoding`、`delimiter`，默认 UTF-8-sig 和逗号。
- `counts` 把结果中的整数指针与最终 CSV 的筛选条件对应。`{}` 统计全部行，`{"usable":"1","metric":"load"}` 统计同时匹配两列的行。筛选值为原 CSV 字符串。比例用 `rates` 另算，跨表运算及派生列由适配代码核对。
- `verify.py CASE RESULT` 支持字段名列表、字段说明映射、required_fields、显式 required_files 中的文件、常见 JSON Schema 的 properties、required、type、items、enum、const、数值范围、长度、additionalProperties。显式声明的必需字段严格检查。可选字段缺省会提示。按题面核对每个需交字段，即使声明中没有 required。它只实现部分约束，不解析自然语言语义。对 manual_review 中的条目、输出文件内容和合同的条件分支逐项检查。

## 按键复核交付表

当工单要求筛行、改名或调序时，下面的合成例子把 `clean.csv` 中的可用行投影为四列。配置中的 `key` 使用交付列名。按实际工单改写文件、键和映射。

```json
{"tables":[{"file":"final.csv","key":["ID","metric"],
 "match":{"source":"clean.csv","where":{"usable":"1"},
          "map":{"ID":"source_id","metric":"metric","reading":"value","u":"unit"},
          "decimal":["reading"]}}]}
```

```sh
python3 "$S/scripts/verify.py" /input/case.json "$O/result.json" --checks "$W/checks.json" --audit "$W/audit-1"
```

1. 先复算审计目录。`source` 默认 `clean.csv`，也可选择 ledger、changes、issues、groups、row_groups 或 wide 的 CSV 文件。`where` 在源表上按原文等值筛选，多个条件须同时满足。省略则选全部。
2. `map` 从交付列指向源列，省略时按全部交付列同名匹配。源列还可写 `src.原列名` 从源快照还原元数据，例如 `"map":{"ID":"source_id","page":"src.print_ref","warn":"warn"}`。适用于可定位到单行的表，不适用于多来源组表。`ledger.csv` 可映射 `chosen_id` 检查选择结果。两边的键必须非空且唯一。按键比对完整集合与逐列内容，顺序不限。键不唯一时应补入原格号或真实联合键。若工单指定顺序，单独检查。
3. 默认逐字符相同。仅 `decimal` 列允许 0 与 0.00 等数值等价写法。空值始终区别于零，键保留前导零。按合同另验舍入、有效位和日期格式。
4. 对 `unchecked_columns` 列出的未映射列和多行汇总，写独立断言。派生统计先用 `counts` 从落盘文件核对计数，再复算分母、比例和分类。`match` 与 `--audit` 配套使用，只有文件和计数检查时省略两者。

## 分子和分母来自同一份落盘文件

使用工单脚本时把整份检查配置赋给 `j.checks`。例如只核对保留的 load 指标的缺失率，另核对全表行数。

```python
j.checks = {"tables":[{
    "file":"selected.csv", "key":["id","metric"],
    "counts":{"/retained":{}},
    "rates":{"/stats/missing_rate":{
        "of":{"metric":"load"}, "where":{"state":"missing"}, "atol":"1e-12"}}
}]}
```

`of` 筛选分母，省略时用全部交付行。`where` 在分母内筛选分子。`scale` 默认 1，交付百分数数值时设 100。`atol` 是交付尺度的绝对容差，默认零。按工单允许的舍入精度设定。支持零分母对应 JSON null。若规定其他表达，另写对应断言。核对记录保留实际分子、分母和容差。多标签计数先按 ref 或 record 去重。重跑时如结果有变化先检查输入指纹，不把旧版报告复制到新结果中。
