---
name: weekly-skill
description: "把真实科研材料、论文或现有汇报制作成符合指定母版、时长和页数的可编辑 PPTX。支持按对象改稿、讲稿同步、原图与原生图表迁移、逐页溯源、导出复核和改动追踪。Use for evidence-grounded academic slides, template adaptation and targeted PowerPoint edits."
---

# 从科研材料到限时汇报

先读本例 task.md、case.json、所有原始材料和 output_contract。案例决定语言、受众、文件名、结构、页数、格式和必交物。以下命令只处理机械步骤，内容取舍和最终判断由你负责。本地使用时将 S 改成随附 scripts 的绝对路径，W、O 指向独立工作目录和交付目录。

## 1. 核清输入，尽早保存阶段结果

```sh
S=/skills/weekly-skill/scripts
W=/app/work
O=/app/output
mkdir -p "$W" "$O"
cd "$W"
python3 -B "$S/contract.py" /input/case.json > inputs.json
cat /input/case.json inputs.json
find /input /app -name task.md -o -name resources.yaml
```

明确 case_id 原值和类型、嵌套字段、听众、时长、页数是否含封面与附录、必用图表、保留项和禁改对象。按原始契约先存诚实的阶段性 result.json。网络、外部模型和额外安装均无需使用。保留足够时间导出、查错和复跑。

把变量设为实际路径，仅执行有对应输入的命令。原稿和模板并存时两者都要看。缺必需文件就说明受影响的页和可交付范围。

```sh
python3 -B "$S/deck.py" inspect "$TEMPLATE" template.json
python3 -B "$S/deck.py" inspect "$START" original.json
python3 -B "$S/review.py" extract "$PAPER" pages
cat "$S/../example/plan.json"
```

检查原稿全部 slides 的文字、表格、关系、对象 id、隐藏页和备注。模板看 masters、layouts、占位符 idx、页脚、字体和色板，辨别样例页独有装饰。文章和附录逐页索引，区分物理页和刊印页。遇到乱码、双栏错序、上下标、负号和图例回看原页，必要时 OCR 后复核。初稿与论文矛盾时列出改前、改后和依据，保留未决项。

## 2. 用标题串起研究问题与证据

先在工作区写出目标听众需要回答的问题。按场景取舍，不套固定页数。限时评审可先给有条件的答案再展示依据，组会先解释比较方法，跨学科场合先解释指标及其方向。实验报告写清样本、分母和对照，综述注明证据范围和分歧，理论报告给出假设、适用边界和反例。避免用相关性宣称因果，区分观测、作者解释和你的判断。

逐页写 `role, claim, seconds, notes, evidence, uncertainty`。每个内容页只承担一个能被原文支持的论点。试着只读全部标题，若读不出问题、方法、结果和限制，先修顺序或过渡。讲稿给读图路径、口头解释和下一页的衔接。总时长含停顿，脚本估时仅供试讲。固定页数下把次要细节移入备注。

按 [METHOD.md](METHOD.md) 和示例写 `plan.json`。在来源记录中保留文件、章/表/图/子图、物理页、短引文或数据单元格、条件与误差定义。重要值用 `bindings` 绑定，表格的原组名、列名和单位可用 `group, header, unit` 锁定。比较页写 `comparison`，让数值方向和差值可验证。缺数据不猜测，不能把单纯的数值命中当成结论成立。

## 3. 按任务选制作方式

- **换模板或整册编排**。指定 `template`，有原稿时加 `start`。每页写 `layout, items`，用 `from_pages, change` 和顶层 `removed` 解释旧页去向。选实测版式和 idx，优先继承模板几何。槽位不足才用百分比 box，说明例外。原生表格用 table，迁移图表用 native 并声明 series，原图用 image 等比放入并配可编辑图注。轴、单位、样本量、误差棒、标尺、引用编号必须能辨认。复杂公式核对上下标并标明编辑边界。整稿会移除模板样例页，先处理其中必须保留的独有元素。
- **定点改稿**。保留原页序和母版，用 `start, edits` 指定页、对象 id、旧片段、新片段和原因，必要时同步备注。pages 覆盖全部成品页并写出最终讲稿全文。改动页面数字时，在同页 items 给出同一 `id` 和修改后的完整 `text` 或 `table`，用绑定标明组别和单位，逐对象回读。其余对象可省略。只能替换唯一定位的现有文字。图表数据或新增对象另行处理。不要覆写原件。

```sh
D="$O/talk.pptx"  # 按案例改名
python3 -B "$S/run.py" plan.json "$D"
```

默认保留阶段产物并报告疑点。可先运行 `python3 -B "$S/evidence.py" plan.json ready.json` 查看标题顺序和证据检查，再将**原始计划**传给 run.py。`--strict` 可阻止带已知错误的计划出稿。只构建用 `--build-only`，独立导出后以同一计划和成稿路径改用 `--pdf 实际导出件.pdf` 复核。每轮使用新目录或先将旧版整体归档。失败时查 run.json 与已生成文件，不要重用旧预览。

## 4. 逐页检查并交付

1. 读取 `*.evidence.check.json` 的 outline 和 flags、`*.changes.json` 的原页与证据索引、`*.verify.json` 的成品回读、`*.layout.json` 或 `*.diff.json`，以及 `*.review.json` 的实际导出结果。对每一页记录预期、实测、偏差、修复、复查及仍无法确认的内容。检查页数、页序、时间和原稿遗漏。
2. 逐页看真实 PDF/PNG，对照模板和论文，检查遮挡、换行、色差、字体替换、标题、脚注、图例、图表刻度、原图四边及讲稿归属。复核数值与组别、分母、单位、统计区间和条件。不能看图时写明坐标检查覆盖范围及未目视项。修订后重建、重新导出并复查。禁止用整页截图替代可编辑稿或模拟导出。
3. 逐字段完成 `/app/output/result.json`，严格保留 output_contract 和 case_id 类型，填写真实路径、来源、状态、变更与不确定性。材料缺失、无法判断和执行失败分别说明。内部计划和报告不能直接充作结果。将契约要求的成稿、证据、预览、版本和复跑材料保留在交付目录，其他工作文件移回工作区。核对文件存在性和最终哈希，执行 `python3 -B "$S/contract.py" /input/case.json "$O/result.json"` 并人工对照契约全文。
