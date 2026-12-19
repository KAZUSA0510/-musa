# 可复核的统计分析与结果解读

**audit-statistics 1.0.0** · [Skill 入口](SKILL.md) · [公开目录](https://github.com/KAZUSA0510/-musa/tree/xxx/challenge-c0e1e220) · [方案接口](references/plan.md) · [统计方法](references/methods.md) · [数据库复核](references/sql.md)

## 好任务

两组材料的平均测量值相差多少，区间是否足以支持研究判断？同一张表可能把毫克与克混用，把未测记成负数，或把同一件物品录入两遍。直接比较数值列仍然能得到一个 p 值。研究者需要知道哪些观测参与了计算、统计假设有何依据，以及结论对可疑记录有多敏感。

本作品聚焦连续结局的组间比较，也支持配对差、连续相关和多元线性回归。每个问题绑定分析单位、样本行、检验、效应量、区间、复核依据和不确定性。病例、试片、配方或时间点能否独立，须由设计资料判断。无法确认时限定结论，保留人工裁定事项。

## 好作品

将本目录交给 Agent，先读 [SKILL.md](SKILL.md)。以原始文件、数据字典和研究问题为输入。命令行只需 Python 3.10+，依赖见 [requirements.txt](requirements.txt)。SQLite 使用 Python 标准库。脚本由本项目提供，无需联网、外部服务、私有模型、专有软件或个人路径。已有依赖的评测环境可直接运行。新环境按需在独立环境执行 `python -m pip install -r requirements.txt`，可选 `jsonschema>=4` 用于普通 JSON Schema 检查。本地验证环境为 Python 3.12.14、NumPy 2.5.3、SciPy 1.18.1、Matplotlib 3.11.2 和 SQLite 3.53.1。每次实际版本在 analysis.json 中记录。

### 最小调用示例

在本目录执行。示例为自建的合成称重数据，与正式测评无关。输出目录请使用新路径。

```sh
python scripts/study.py inspect --input examples
python scripts/study.py run examples/plan.json demo-output --input examples
python scripts/recheck.py demo-output
python scripts/selftest.py
```

[输入表](examples/demo.csv) 中 id 是独立物品编号，arm 是批次，mass 为读数，unit 是原始单位。字典与分析计划见 [plan.json](examples/plan.json)。同一编号同内容只保留首条，−999 表示未测，mg 乘 0.001 转为 g。问题为 A 批减 B 批的均值差。B 批最高值 30 g 没有被认定为录入错误。

**示意输出，取自本地示例运行。** 原始 13 行，去掉 1 条重复后保留 12 行，排除 1 个缺失读数，本次使用 A 批 5 件与 B 批 6 件。A 平均比 B 轻 5.33 g，A−B 的 95% CI 为 [−16.55, 5.88] g。Welch t = −1.20434，df = 5.26055，双侧 p = 0.279833。Hedges g = −0.60541。样本小且 B 批右偏，区间很宽。暂去高值后均差变为 −1.00 g。当前数据不足以断言两批相同，结论幅度对该读数敏感，需核对原始记录。

### 复核与交付

| 使用者要确认的事 | 证据与操作 |
|---|---|
| 数据版本、字典、单位和重复 | 输入快照与指纹、plan.json、quality.json、changes.csv、decisions.csv 追溯至原始记录。原始单位与转换结果并存。 |
| 查询与数据表是否一致 | database.json 保存表结构、SQL、参数和字段类型。db_diff.csv 追踪逐值与次数差异。即使总数和均值相同，也能定位投影中的不一致。 |
| 谁进入每个检验 | 每项独立的 membership.csv 与 sample.csv，保留缺失、筛选和配对损失。围栏外原值不自动删除。 |
| 检验、区间与图是否一致 | 各问题 statistics.json、报告和图共用同一组数值。主检验、两两校正、组内异常、单点影响及敏感性分开列出。 |
| 能否重跑与检查 | 输出中的 code 和 plan.json 可换目录复跑。recheck.py 从核定样本重算。compose.py 用当前契约模板引用计算结果。study.py check 检查身份、必需字段、文件、数值来源与指纹。 |

正式任务按案例实际契约生成 result.json 和要求的文件，附能复算的案例特有脚本、实际 SQL 与解释。采样单位不明、查询失败、极高缺失、零方差、单位歧义或奇异设计时，查看 run.log、issues、blocked 和 warnings，修正源映射或另选适用方法，在新目录复跑。仍不可判断的项目说明原因及影响。复杂聚类、重复测量多时点、生存分析、因果识别、删失测量和缺失机制建模须另行实现，不能套用独立组检验。

## 好效果

### 可重复的小对照

同一份示例、同一 Welch 实现，改变是否按字典处理。运行 [selftest.py](scripts/selftest.py) 的 `test_same_input_unchecked_vs_dictionary` 可复核。对照只展示省略字典和清洗可能造成的后果。

| 处理 | 分析行数 | A−B | 双侧 p |
|---|---:|---:|---:|
| 直接对原始数字列运行，混合单位，结果不可解释 | 13 | −5.47619，单位混杂 | 0.980787 |
| 按字典去重复录入、识别缺失、统一为克 | 11 | −5.33333 g | 0.279833 |

两行差值碰巧接近，原始列的离散程度却被错误编码放大。核查分母、单位和方差才能发现问题。以手算的有效计数 5、6 及均差 −16/3 g 为金标准，复核区间、方向和离群敏感性。自测还覆盖配对乱序、主键冲突、转换失败、等计数等均值但明细不符、只读查询、缺库、零方差、错误字段与结果被改写，共 19 组。本地全部通过。

### 真实表格与独立试用

另从 UCI 公开档案本地读取 [Iris](https://archive.ics.uci.edu/dataset/53/iris) 的 bezdekIris.data、[Wine](https://archive.ics.uci.edu/dataset/109/wine) 的 wine.data 及 [Concrete](https://archive.ics.uci.edu/dataset/165/concrete+compressive+strength) 的 Concrete_Data.xls，用原值构建本地 SQLite 镜像。各执行 4、3、3 个自拟分析。用标准库 statistics、SciPy 及 statsmodels 0.15.0 对照描述量、Welch 与经典 F、秩效应、Holm 校正、相关和 HC3 系数与区间，47 项组合检查通过。自带 recheck.py 对保存样本进行了 229 次标量比对，差异超出容差为 0。两类检查有重叠。重算采用相对容差 2×10⁻⁸，常规绝对容差 10⁻¹¹，p 值绝对容差 10⁻²⁹⁰。

独立试用者仅拿到另一份合成膜厚工单和 Skill，在本地交付 6 个要求文件并额外保留复现材料，41 项独立检查通过。新目录下顶层 10 个文件复跑一致。试用还暴露出单位标签、同时区间解读与单点影响的改进空间，已修订。

上述记录用于说明可复核性与适用边界。平台固定案例及其数据库、基础 Agent 对照、正式增益与得分均由组织方评测。提交物不含正式结果、测试数据库或预置答案。后续维护建议在本目录对应仓库反馈可公开的最小复现，修改统计方法或口径时更新版本、方案文档和自测金标准。
