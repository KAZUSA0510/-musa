# 规则接口 1.0

先复制并改写 `examples/rules.json`。全部字段名区分大小写，字符串保留前导零。数值规则优先用十进制字符串，禁止 NaN 和 Infinity。输入为一行表头的矩形文本表，每个逻辑记录须同宽。原表若非此形状，在工作区投影并保留来源映射。工作区只写入新目录，重复执行请换路径。

## 从字典到配置

| 顶层键 | 类型与含义 |
|---|---|
| `basis` | 必填。工单版本、字典表号或定位，业务键和选优依据。按指标加 `basis` 细化依据。 |
| `encoding`、`delimiter` | 默认严格 UTF-8-sig、自动猜分隔符。建议显式指定，如 `"gb18030"`、`"\t"`，还支持逗号、分号、竖线。inspect 支持 `--encoding` 与 `--delimiter`。遇乱码核对原字节和表头，不用忽略错误解码。 |
| `id` | 可选追踪列名。缺省为从 1 起的逻辑记录序号。即使 ID 重复，也以 `ref` 区分原格。 |
| `key` | 必填，除指标外的业务键列名数组。指标自动加入。仅全表每个指标确实只有一个事实时才用空数组。`missing_keys` 可列出额外的无效键标记，空键总搁置。 |
| `normalize` | 按键列名或 `@metric` 指定 `exact` 原样（默认），`trim` 去两端空白并 NFC，`upper` 去两端空白并大写，`space` 去两端并合并内部空白，`fold` 在 space 基础上 casefold，`compact` 再去内部空白。只在获准字段使用。 |
| `selection` | 默认 `cell` 按业务键加指标逐格选择。`row` 要求宽表各值列对应互异的固定指标，联合比较整行向量，所有列共享一条来源或一起搁置。`unique_valid` 此时要求整行有效。 |
| `aliases` | 按键列或 `@metric` 映射规范化后词形到标准串，如 `{"@metric":{"temp.":"temperature"}}`。不模糊匹配。规范化前后分别保留。 |
| `cells` | 每个值列一项。`value` 写列名，`metric_col` 或 `metric` 二选一提供指标列或固定指标，`unit_col` 或 `unit` 同理。固定单位要有表头或字典依据。 |
| `missing` | 字面量到语义标签的映射，局部同名项覆盖全局。先去两端空白，空缺省为 blank，数值字段兼容全角数与 Unicode 负号。ND 等含义依字典决定。 |
| `metrics` | 键为规范指标名，值为下述规则。未定义指标进入 review。 |
| `priority` | 可选 `{"field":"version","order":["verified","draft"]}`。按原文精确匹配，未列值排末位，同优先级同值取第一条。优先级能选中无效或缺失版本，其值仍留空。 |
| `resolve` | 默认 `hold`。只有工单规定有效来源优先时才用 `unique_valid`，在最高优先层仅有一种有效规范值时取其首条。不同有效值绝不取平均。 |

## 指标规则

- `unit` 是必填目标单位，非空目标自动允许恒等映射。`units` 给其他**明确许可**的源单位到乘数或 `[乘数,偏移]`，执行 `目标 = 原数 × 乘数 + 偏移`。无量纲且允许空单位须写 `"unit":"","units":{"":"1"}`。若空单位有唯一默认含义，在 `units` 显式设置空串对应的因子。仅对 µ/μ、％/% 与两端空白作等价处理，绝不自动将 m/M、ppm、比例和百分数混用。`embedded:true` 允许值尾的已知单位，单位列另有冲突则搁置。
- 默认 `kind:"number"`。`decimal` 默认点，可选逗号。`thousands` 可为逗号、点、空格或单引号，严格校验三位分组。接受普通小数、E 记数和 `1.25×10³` 等，拒绝任意提取混合文本中的第一个数。显式 `<、≤、>、≥` 加合法数值按删失界限保留，界限保留原单位，不作为实测值。非删失语义需在适配层另判。`numeric_missing` 以换算前的数值等价判哨兵，如 `{"-999":"sentinel"}` 能匹配 `-999.00`。不默认设哨兵。
- `min/max` 为闭边界，`gt/lt` 为严格边界，`integer:true` 要求换算后是整数。硬失败保留候选和触发条件，空出清洗值。`warn_min/warn_max` 之外标记保留。不要把文献极值自动当成异常。精度保留在 raw 与十进制候选中。非有限小数的换算、原刊舍入规则或容差相等需在适配层显式实现并记录精度。
- `recode` 仅可把有确证的存储词形映射到原义，例如字典明确的破损小数点。禁止用它补缺失、猜未知值或修理真实越界值。`kind:"category"` 需 `values` 列明每个允许词形及标准词，包括合法原词。`kind:"date"` 需 `formats` 指定完整年月日格式，如 `["%Y-%m-%d","%Y/%m/%d"]`。多解或未列词形不猜。带时区保留偏移，按工单另做时间对齐。

宽表示例。按组和月份识别两个指标，百分比已明示在表头。月份是键，不是日期推断的结果。

```json
{
  "basis":"示例字典 表2，group 和 month 唯一标识一行",
  "delimiter":",",
  "key":["group","month"],
  "selection":"row",
  "cells":[
    {"value":"ratio_pct","metric":"ratio","unit":"%"},
    {"value":"count","metric":"n","unit":""}
  ],
  "metrics":{
    "ratio":{"unit":"%","min":"0","max":"100"},
    "n":{"unit":"","units":{"":"1"},"integer":true,"min":"0"}
  }
}
```

## 读取产物

| 文件 | 用途 |
|---|---|
| `source.csv`、`rules.json` | 运行输入的逐字节快照，源编码和分隔符见 manifest，扩展名不决定编码。适配前的原件另记指纹。 |
| `ledger.csv` | 所有输入值格。`r3:reading` 指表头之后第 3 条逻辑记录的 reading 列，带引号换行不另算一条。`raw_*` 为原格，`parsed` 为解析值，`candidate` 包括未通过硬 QC 的候选，不能直接分析。`flags/actions` 是 JSON 数组。 |
| `groups.csv` | 重复组的成员、胜者和选择理由。exact 只表示业务键、指标、值和单位原文相同，equivalent 是按规则等价，conflict 是不一致。缺键逐条挂起。 |
| `wide.csv`、`row_groups.csv` | 仅 row 模式生成。前者按原序保留所选记录的键、值、单位、状态及原因，后者列出每个行组的原记录、差异列和胜者。按行计数见 `quality.json` 的 `row_selection`，逐格报告中的冲突包含因同行其他列冲突而受影响的格。 |
| `issues.csv` | 状态非 valid、有标记、冲突或缺键的并集，含已处置项。全部纯格式变化及被去重成员还见 ledger。 |
| `clean.csv` | 长表，每个有选定来源的键一行。`value` 仅对 `usable=1` 有值，含留存的软告警。`unit` 为目标字段口径，未知原单位见 ledger。 |
| `quality.json`、`report.md` | 全局、值列和规范指标三个角度。状态计输入格，clean_blank 计保留后空值格，clean_missing 专指保留后的缺失格。动作和标记可多重命中。 |
| `manifest.json`、三个 py 文件 | 输入、规则、输出与脚本 SHA-256、版本、执行步骤。processed/review 是工具状态，案例是否完成须另判。 |

可在审计目录中用 `python3 audit.py run source.csv rules.json ../repeat` 重跑。若 CSV 含可能执行的公式内容，用文本解析器读，导入表格软件时将相关列指定为文本。
