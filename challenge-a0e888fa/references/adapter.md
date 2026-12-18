# 工单脚本速查

先读 [短例](../examples/adapter.py)。`init` 只写新工作目录，不处理案例。把 `rerun.py` 中的 `solve` 改成实际工单逻辑，保留导入和入口。所有运行需要的自定义函数可放在该文件。无需访问网络或修改安装目录。

```python
from scripts import run

def solve(j):
    # 在工作目录另存本案的 rules.json，或直接在此从原始字典构建配置。
    b = j.clean("raw.csv", "rules.json")
    rows = j.csv("cleaned.csv", [dict(
        id=r["source_id"], metric=r["metric"], value=r["clean_value"],
        unit=r["target_unit"], state=r["state"]) for r in b.kept],
        columns="id metric value unit state", key=["id","metric"])
    j.text("qc.md", b.qc())
    # 以下仅为演示，按真实合同重写全部字段。
    return {"case_id":j.case["case_id"], "n":len(rows)}

if __name__=="__main__":
    run(solve)
```

## 从材料到规则

- `j.input`、`j.out` 和 `j.work` 分别为输入、临时交付区、私有中间目录的 Path。`j.case` 为原始案例对象。`j.table("raw.tsv", delimiter="\t", encoding="utf-8-sig")` 返回保留原字串的记录字典列表。`j.inputs` 为相对路径到 SHA-256 的映射。`j.inventory()` 生成 Markdown 指纹清单。
- `j.config("rules.json")` 读取与入口相邻的自编配置，随复跑包复制。要读工单原件用 `j.input`。额外的、自编的依赖文件用 `j.support.add("my_map.csv")` 登记，按相对路径放在入口旁。
- `j.units` 将每行一个“指标 × 源单位”的字典表编译为 `metrics`。列名逐项传入，缺省乘数列名为 factor，未传 offset 视为零。各条数值取自表内，不推导反向系数。重复字典键、目标单位不唯一、矛盾倍率或界限均中止。目标单位自身隐含恒等映射。若字典另列误码修复、新增别名、缺失原因或整数限制，按相应条款补充到返回的指标字典中。界限必须已经是目标尺度。不同面板的口径不同时先构建复合指标或分批处理。

```python
m = j.units("units.csv", metric="measure", source="raw_unit", target="canonical",
            scale="multiply", offset="add", basis="clause",
            limits={"min":"low","max":"high","warn_max":"soft_high"})
# 下列仅在材料明确授权时使用
m["coverage"]["embedded"] = ["%"]
m["height"]["repair_encoding"] = ["cp1252"]
m["height"]["strip_format"] = ["U+200B"]
```

`j.clean("raw.csv", cfg, tag="panelA")` 会从原件创建内部快照，解析并复核。`cfg` 可为字典或入口旁配置文件名。多表独立清洗用不同 tag。先投影或合并时，将转换脚本写在 `solve` 内，临时表放 `j.work`，用 `j.clean("projected.csv", cfg, prepared=True)`。将源文件、页表坐标、原行号、值列与中间行号的映射写入允许的交付物。跨表业务键需要共同去重时先合并再分组。

## 取对字段

| 对象 | 说明 |
|---|---|
| `b.raw`、`b.ledger` | 原始行、按原顺序的全部值格。宽表一行有多个值格。`b.kept` 含保留的空值格。`b.usable` 只含可用点值。 |
| `r["src"]`、`r["key"]`、`r["raw_key"]` | 原行、规范键、原键，均为字典。示例为 `r["src"]["page"]`。`record` 是从 1 起的逻辑记录号。`ref` 唯一到格。`where` 包含来源表名。 |
| `source_id, raw_metric, raw_value, raw_unit` | 均为原字串。`metric, target_unit, clean_value` 为规范指标、目标单位、最终值。未知单位不得将原数字直接换标签。 |
| `state, reason, comparator, bound, bound_unit` | 五种状态及具体原因。比较号与界限只描述删失。空白与真零严格区分。 |
| `actions, flags` | 字符串列表。`warn, usable` 在内存中为 0/1 整数。`j.csv` 返回的 CSV 列全为字符串，须用 `=="1"` 判断，字符串 "0" 也是真值。 |
| `disposition, chosen_id, selected` | 记录去向 keep / superseded / hold，赢家原 ID 及赢家格号。`why` 汇总中文处理理由、实际阈值、换算与裁决。`basis` 给规则来源，另加工单和字典条款、原件坐标。 |
| `b.pending, b.groups` | 前者列出需核对的格，后者按组号映射到所有多成员组的候选列表。整行模式下行组数另见 `b.quality["row_selection"]`。 |
| `b.path, b.quality, b.stats` | 内部审计目录、完整统计、全体值格统计。`b.impact[指标]["input"]` 与 `["kept"]` 用相同定义核算前后。`b.qc(examples=2)` 输出 Markdown。原表有定位列时可传 `location="page"`。`list(b.witnesses("page"))` 返回带页码的反算与冲突证据，省略参数时用源 ID 和原格号。 |

`j.csv(name,rows,columns=None,key=None,delimiter=",")` 写字典列表并读取落盘文件。明确列顺序，可能为零行时必传 columns。键为非空唯一联合键。`j.text`、`j.json` 生成其他文件。`solve` 返回的字典由程序写入 result.json，自动带回原 case_id。请勿再手写同名文件。

## 交付与失败

- 默认 `run(solve)` 会在通过检查后发布工单产物、`rerun.py`、`scripts/`、已登记的依赖、`evidence/`。后者包含原表快照、规则、变更明细、报告、脚本、输入输出指纹与校验日志。工单限制文件、原件禁止复制或另交证据时用 `run(solve, evidence=False)`。若不能附脚本再加 `package=False`。复跑保留脚本和所需资源的相对位置，执行 `python3 -B rerun.py INPUT NEW_OUTPUT`。
- 对嵌套结果、必交文件、实际计数、比例、原格匹配使用 [交付核对](delivery.md) 中的 `j.checks`。只有一个批次时支持 match。多个批次可分别调用核对或在 solve 内自行断言。合同完全为自然语言时自写断言后才用 `validate=False`，不能跳过工单核对。
- 失败时错误会指向缺列、规则或交付约束。未通过的临时结果不发布，已交付文件不覆盖。先在工作目录另存真实阶段结果。材料不足时返回具备合同结构的部分成果，列明缺项及影响。审计与报告只保证所选规则下的一致性，来源或语义错误需另查。
