# 从原始读数到可复算的分析报告

**科研多步骤数据分析 Skill · v1.0.0**　[公开目录](https://github.com/KAZUSA0510/-musa/tree/xxx/agent-6aefb2fd)　[Agent 入口](SKILL.md)　[参数与方法](references/analysis.md)

## 好任务

两个测站哪个读数更高？对于下面的合成示例，仅一条高读数就能改变两站均值的排序。读数未超出字典允许范围，把它静默删除会把复核问题变成错误结论。研究者需要看到主分析保留了什么、哪些观测值得复查、另一种处理会怎样改变判断。

作品把这个需求落实到从表格和数据库到报告的一条流程。每个主要数字都可以关联到统计对象、参与计算的行、原始字段和处理依据。Agent 承担任务理解与科学解释，脚本处理可重复的记录、计算和核对。

## 好作品

### 调用

将整个目录作为一个 Skill 安装。由 Agent 阅读 SKILL.md、原任务书、case.json 和实际附件，运行探测器，再以案例脚本执行分析。评测时 Skill 位于 /skills/weekly-skill，原件位于 /input，工作区为 /app/work，最终交到 /app/output。正式字段、数据口径和交付路径一律服从该次原合同。无需网络服务、个人配置或写入原数据库。

普通用户可在本目录用 Python 3.10+ 复跑以下**合成示例**。demo-in、demo-work、demo-out 均为示例相对路径，重试时保留原件并换用新的结果目录。

```sh
python examples/make_demo.py demo-in
python scripts/probe.py demo-in demo-work
PYTHONPATH=scripts python examples/driver.py demo-in demo-out
python scripts/audit.py demo-in/case.json demo-out
python demo-out/reproduce/run_case.py demo-in demo-replay
python examples/selftest.py
```

在 PowerShell 中，第三行改为先运行 `$env:PYTHONPATH=(Resolve-Path scripts).Path`，再运行 `python examples/driver.py demo-in demo-out`。复跑脚本自带所需模块。

### 输入与规则

[示例 CSV](examples/measurements.csv) 和 [造例脚本](examples/make_demo.py) 提供合成任务书、输出合同与同源 SQLite 快照。后者用于核对存储与查询过程。两份载体只计一次。正式使用时将 [驱动脚本](examples/driver.py) 换成按当前问题编写的版本。

| 示例字段 | 含义和处理 |
|---|---|
| read_id | 一次读数的文本标识，保留前导零。仅在本例授权下，全字段完全相同的重复导出留首条。同键不同值暂停裁决 |
| station | 分组标签。本例 NA 和 B 都是有效站名，不能把 NA 自动解析为缺测 |
| depth_mm | 毫米，零有效，NA 缺测，非法输入标空并留原值。乘 0.1 转为厘米 |
| _rid | 脚本生成的来源内行标识，映射到原始文件与记录结束行，独立于业务主键 |

### 示例输出与解释

下表为示例的可核算结果，仅用于验证接口。11 行输入移除 1 行获准去重的记录，保留 10 行。1 个缺测和 1 个非法单元留空，每站 4 条有效读数。

| 站点 | 有效深度 cm | 均值 cm | 样本标准差 cm | 中位数 cm |
|---|---|---:|---:|---:|
| NA | 0.1、0.2、0.3、1.0 | 0.400 | 0.408248 | 0.250 |
| B | 0、0.3、0.6、0.5 | 0.350 | 0.264575 | 0.400 |

NA 站的 1.0 cm 被站内 1.5 倍四分位距规则标记。保留时 NA 站均值高 0.050 cm。仅作敏感性检查，移去该点后 NA 站剩 3 条，均值为 0.200 cm，低于 B 站 0.150 cm。应核实高值对应的原始读数。样本小且抽样机制未知，结论仅适用于这批读数。

| 交付位置 | 复核内容 |
|---|---|
| result.json、report.md | 原 case_id、按合同组织的主结果、证据、状态、限制和结论。模板从 JSON 取数 |
| cleaned.csv、audit/ | 清洗表、原始快照、行位置、字段映射、规则与变化、分析集、来源哈希、版本和操作日志 |
| depth_by_station.json、.csv、audit/depth_by_station.members.csv | 完整精度数值、分组表、计算分母中的每一个行标识 |
| distribution.svg、distribution_points.csv、distribution_marks.csv | 图、原始点和均值标记。示例未作总体推断 |
| sql/、sensitivity.json、reproduce/ | 只读语句、库结构和实际返回，敏感性统计，重放脚本与依赖模块 |

正式运行可改名并增加专项产物。按需使用转换、重复检查、数据源多重集比对、分组统计、Welch 检验与 Holm 校正、相关、点图或散点。每步保留独立产物。若中断，查 audit/run.json 的最后成功步骤、问题类型和原错误。修正范围、字段或参数后，在新目录从原件重跑。原件缺失、结果不可判定、执行失败在报告中分开交代。未核验的草稿不作完整结果。

### 依赖、适用范围与维护

- 自编脚本及合成数据随包提供。标准库即可运行完整示例及 SVG 路径。对中小型结构化表、只读 SQLite、JSON 记录和明确口径的研究任务适用。大表要改分块或数据库聚合。表格缓存值不代表公式已重算，旧 xls 日期仍需按工作簿约定转换。
- 可选包来自 PyPI。独立环境按需安装，例如 `python -m pip install scipy matplotlib openpyxl xlrd jsonschema`。SciPy 支持推断与区间，Matplotlib 支持 PNG 和散点图，openpyxl 与 xlrd 分别读 xlsx 与 xls，jsonschema 校验可识别的无外部引用合同。缺依赖时采用可解释的可用路径，说明未完成的部分。评测运行不要求联网安装。
- 本地实测 Python 3.12.16、SQLite 3.55.0、SciPy 1.18.1、Matplotlib 3.11.2、xlrd 2.0.2、jsonschema 4.26.0。输入探测与正式执行分开，具体使用环境写入 audit/run.json。规则维护在驱动脚本。修改算法后更新 scripts/lab.py 的 VERSION，复跑自测与原件回归。可在公开仓库本题目录对应的 Issues 中提交脱敏最小复现。
- 审计覆盖由助手函数记录的产物。文字解释、假设、任意自编分析与图中文字仍须人工或 Agent 回看。快照与复跑代码可能含原始研究信息，按原件权限保存。

## 好效果

**同输入的局部对照**。运行 `python examples/selftest.py Tests.test_paired_ablation`。以一份可复跑的合成输出为起点，每次只改一处，重新计算清单哈希以隔离统计核对的作用。两种检查读取相同结果和合同，完整审计还使用目录中已有的证据和原件。每项输出都列出检测理由。

| 检查 | 合同字段与标识检查 | 完整审计 |
|---|---:|---:|
| 必填字段缺失、案例标识错误 | 2 / 2 | 2 / 2 |
| 均值、有效数、成员行、点图数值各错一处 | 0 / 4 | 4 / 4 |
| SQL 返回、正文回填、结果中位数、清洗表各错一处 | 0 / 4 | 4 / 4 |
| 原样对照误报 | 0 / 1 | 0 / 1 |

本地带 SciPy 的 14 组测试通过，覆盖 10,007 行重排、空表和编码错误、无权限写库、冲突键、异常格数与行数、独立复跑等。30 组随机合成样本的 Welch 统计量和两两检验与 SciPy 对照。自测在无 SciPy 环境跳过两组可选推断测试。另用 [UCI Concrete](https://archive.ics.uci.edu/dataset/165/concrete+compressive+strength)、[Iris](https://archive.ics.uci.edu/dataset/53/iris) 和 [Wine](https://archive.ics.uci.edu/dataset/109/wine) 公开原件做本地格式与规模检查，按各自一个数值列、一个分组列对照 pandas。归档原件、数据库和结果均未打包。

这些检查量化的是特定错误能否被发现。合成错误由作者设计，未测 Agent 节省的时间和请求数。正式案例、平台基础 Agent 对照、实际增益与得分由平台独立评测。
