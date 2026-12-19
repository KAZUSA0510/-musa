# 分析接口与决策依据

脚本放在 PYTHONPATH 后使用 `from lab import Run, mdtable`、`from sources import dump, table, load, save, quote` 和 `import measures, figures`。默认仅需 Python 3.10+ 标准库。函数参数中的路径相对输入目录，写自定义文件用 `r.out / "文件名"`。所有 tag 用唯一英文短名。示例片段中的字段需换成实测原名，不能据示例猜数据。输入为适合放入内存的普通表。

## 读取与 SQLite

- `r.source("dictionary.md")` 注册输入并返回原件 Path。字典、来源说明和使用的其他文件也要注册。case.json、同层 task.md、read 和 query 读取的文件自动注册。
- `raw = r.read("obs","observations.csv")` 返回字典列表，保留原字符串和唯一 _rid。可传 sep、encoding、skip、names。无表头必须传 names，CSV 默认逗号，TSV 默认制表符。编码失败先查 BOM 和来源，明确指定后严格解码，别丢字符。多工作表文件先核每页表头、尺寸和有效区，再传 sheet=工作表名。xlsx 用 openpyxl，xls 用 xlrd，均看缓存值，须另核公式、日期和空白行。旧 xls 日期按序列值读入。JSON 或 SQL 结果用 `r.ingest("obs", records, "case.json#/data", positions=list(range(len(records))))` 显式标明位置。SQL 无固定行序时带主键输出并稳定排序。不同来源使用不同 tag。
- `r.query("counts","data.sqlite","SELECT grp,COUNT(*) AS n,COUNT(y) AS ny FROM t WHERE age>=? GROUP BY grp ORDER BY grp",(28,))`。先用 inventory 的真实表名与字段。值使用绑定，已核实的标识符用 quote(name)。只读，单句，默认限十万行和约 15 秒。若有数据库但未指定 SQL，用它复查核心分组或结果。SELECT 要保留 SQL 原件证据，SQL 失败不能伪称已经执行。空结果、缺表、连接失败、权限错误分开报告。捕获可修复的错误，再以新名称运行修正语句。数据库不可用时披露，独立的文件分析仍可继续。
- COUNT(*) 包含空值，COUNT(x) 排除 NULL 但包含空字符串。SQLite 的 AVG/CAST 可能把非数字文本当 0。先查 typeof、原始 token 和分组键。用明确的 CASE/WHERE 和浮点除法，分母用 NULLIF(d,0)。GROUP BY 前检查一对多，阈值边界用任务规定的开闭区间。比较文件与库时说明比较全行、部分投影还是同一筛选后的聚合。不要用原库统计替代清洗后统计。
- `a = r.reconcile("cross", raw, sql_rows, {"column":"db_column"}, numbers=["column"])`。映射按左→右，重复次数参与匹配，默认文本精确相等，NULL 不等于空字符串。numbers 只用于两侧均已校验的数值列，按浮点相等，长整数 ID 用文本。先统一单位和缺测表示。返回 equal、差异明细和各侧未配对数量，严禁仅投影一列就声称全表一致。浮点汇总用 math.isclose 并记录容差。若不一致，核对版本、缺行、精度、排序、键、分组和过滤，保留差异及其对结论的影响。
- 横向合并可用 pandas.merge(validate="many_to_one", indicator=True, how="left")，先隔离空键，保存左右 _rid，查外连接双方未配对和合并前后唯一实验单位数。勿把同一表的两种载体当作不同批次或独立验证样本。

## 类型、规则与分析集

```python
rules = {
    "id": {"source":"Sample", "note":"字典中的样本号"},
    "class": {"kind":"text","allowed":["A","B"],"map":{"a":"A"}},
    "x": {"source":"X in g","kind":"number","source_unit":"g","unit":"mg",
          "scale":1000,"offset":0,"min":0,"missing":["","ND"],"note":"记录依据或字典行"},
}
rows, qa = r.clean(raw, rules, key=["id"], iqr=["x"], within=["class"])
```

- 只选择 rules 中的字段，未映射列仍在原始快照，完整清洗表需纳入全部要求的列。顺序为去首尾空白（可 strip=False）、按列缺测、按字符串 map、数值解析、乘 scale 加 offset、检查范围。若 ND 是检出限删失应另作上下界或删失分析，禁止默认视同 0。默认仅空串或 None 缺测，非法或非有限数转 None 留痕，min/max 为转换后的闭区间，integer=True 检查整数。越界、未知类别和冲突仅标记，后续需明确是否纳入。
- 默认保留重复。qa 提供 exact_groups、exact_excess、repeated_keys（varying 为冲突字段）、exclusions、event_counts 和前后分布。同键不等于同一记录，相同特征也可能有多次实验。仅当有依据时 drop_exact=True 按所有原字段完全一致留第一条。drop_missing=["x"] 显式排除指定列为 None 的行。原始行数等于保留数加唯一排除数，事件数不能当作删行数。
- iqr 按 within 分层，在已筛行上使用线性插值 Q1、Q3 和 1.5 倍四分位距的外侧严格不等式，仅提示。n<4 跳过，IQR=0 标明退化。偏态、结构性零、小组样本或自然极端要结合字典和领域解释。对可疑点重算含与不含时的效应及方向，避免按结果挑删除规则。
- 新建分析集 `subset = r.stage("valid", [v for v in rows if v["x"] is not None], "x observed", rows)`，记录筛选公式、排除的 _rid 与分布，summarize 必须传 population="valid"。派生列在新字典里算，保存原分子分母、单位与零分母异常。自定义更改保存逐行规则表，保持 _rid。合并或聚合改变粒度时另存成员映射。

### 别把异常格数写成样本数

qa["iqr_flags"] 含 n_events（标记格数）、n_rows（不同原始行）、n_in_population（当前分析集内受影响行数）、rids、n_without。用审核记录生成敏感性分析，按所需指标和实际有效行计算。正文里的标记数也用报告模板插值。没有关注字段的标记就如实写零。下例只比较 x 的均值，若计算相关，先把 eligible 限为 x、y 均有效者，fields 也设为两列。

    from cleaning import flags
    eligible = [v for v in rows if v["x"] is not None]
    events = load(r.audit/"cleaned.changes.json")
    info = flags(events, eligible, fields=["x"])
    dump(r.out/"flags.json", info)
    ids = set(info["rids"])
    kept = [v for v in eligible if v["_rid"] not in ids]
    r.check("sensitivity denominator", len(kept)==len(eligible)-len(ids), info)
    if ids and kept:
        alt = r.stage("omit_flags", kept, "sensitivity only, omit flagged x", eligible)
        s_alt = r.summarize("x_alternative", alt, "x", population="omit_flags", unit="mg")

主分析保留原始观测。对照原始有效 n 与剔除后 n，记录差值和方向是否改变。相关的完整观测数看实际返回的 n，排除两列缺失的并集。如果剔除后无法估计，说明原因。正文例句可用「本分析中有 {{flags.json#/n_in_population}} 条观测被标记」。

## 统计、图形与交付

- `s = r.summarize("by_class",rows,"x","class",unit="mg")`，by 可省略、列名或列名列表。返回列表，每项有 group 字典、total、missing、n、sum、mean、sd（n−1）、min、q1、median、q3、max、ci95_low/high 和实际 rids。分位点位置为 (n−1)p。缺组仍单列，每个指标排除自身空值。n=0 的数值为空，n=1 无样本 SD。ci=True 用 SciPy 双侧 95% t 均值区间，需独立单位和合适的均值模型。单列数值组自动升序，其他组为首次出现顺序。有序类别先按字典排序并用 r.stage 保存。全量快照的组间差异可直接作描述，若推广到总体须说明目标总体与抽样假设。
- `plot = r.plot("dot",s,rows,title="...",xlabel="X (mg)")` 生成原始点和组均值，有 CI 时展示，另存点、标记底表。默认 Matplotlib PNG，无 Matplotlib 可 fmt="svg"。多组过密时分面或改用分布图。数值关系用 `r.scatter("xy",rows,"x","y",xlabel="X (mg)",ylabel="Y (s)",title="...",group="class")`，成对有效值，输出 PNG、底表和缺失计数，需 Matplotlib。若缺中文字形，用含单位的英文图签与双语图注。检查分辨率、图例、极端点、类别顺序、轴范围和每组 n。条形图基线通常为零，散点或区间图按量程标明刻度。
- SciPy 可用且有独立性依据时，`test = measures.compare(rows,"x","class",design="写明独立单位与假设依据")`，再 `dump(r.out/"test.json",test)`。返回各组 n、分布与方差诊断、Welch 总体 F 与自由度、两两均值差 A−B、未校正 95% 区间、双侧 p 和该指标全部配对 Holm p。两组只需解释一次 Welch t。多指标预先定义检验族再用 measures.holm(ps) 整体校正。缺组标签应先明示筛选，任一组 n<2 或常量需回退描述。Shapiro、Levene 仅作辅助，结合分布图、偏态、离群、组大小与抽样设计，不能证明独立性。小样本强偏态可按设计做置换或秩检验，说明改变的估计目标。配对用配对差，重复测量按受试单位聚合或用分层模型，别把技术重复当独立样本。
- `r.correlate("xy_corr",rows,"x","y","spearman",design="...")`，返回 n、excluded、rids、coefficient、p_two_sided 和 p_method，自动留存 JSON。若给子集，correlate 和 scatter 同样传 population。Pearson 在线性关系及相应条件下另有 Fisher 区间，Spearman 用渐近 p，少量样本或大量并列时以置换复查。按组看散点，辨别批次、时长等混杂，不作因果宣称。若要求预测，先按独立单位或时间划分，插补、标准化和特征筛选只在训练折拟合，保留种子、折 ID、朴素基线与单位一致的验证指标。
- `r.issue("missing_material","...")` 留痕，`r.check("name",ok,detail)` 假时中断。自定义观测、统计、模型与证据可用 dump(path,obj)、table(path,list_of_dicts)、save(path,text)。非原生数值先转 Python 标量，NaN 转 None 并解释。字段中若有不可信公式样文本，按纯文本读 CSV。
- `r.report("均值 {{by_class.json#/0/mean|.3f}} mg")` 以 JSON 指针填入数值，返回 report.md。表格可拼接 mdtable(s,["group","n","mean","sd"])。文件引用和指针在结果目录内解析。先核实分组顺序或按键找索引，别预设首组。若 result 的 /answer/x 取自该值，在 finish 前用 `r.bind("/answer/x","by_class.json","/0/mean")` 保证同一未舍入数。绑定核对类型和值，若合同指定舍入，保存精确值和显式舍入后的证据再绑定。
- r.finish(result) 在所有成品写完后调用一次。审计失败保留诊断，在新目录修复重跑。合同是自然语言时须手查，语义、任意自编图、外部链接和统计适用性无法自动保证。数据规模超内存时改用分块、SQLite 分组或专门工具，保留跨块去重与全局分母。
