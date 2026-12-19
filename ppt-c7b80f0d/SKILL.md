---
name: paper-to-academic-ppt
description: "Turn a paper or research package into a timed, editable academic PPTX, or revise an existing presentation against its sources and required master/layouts. Use for slide-level evidence, scientific figures and tables, speaker notes, and rendered delivery checks."
---

# 论文转学术汇报

## 读取案例和实物

读实际 `task.md`、`/input/case.json`、`environment/resources.yaml`（若提供）、原论文、补充材料、目标模板与起始稿。案例决定语言、听众、时长、指定版式、精确页数或上限、材料优先级、允许改动范围及交付字段。区分模板、模板样例页和起始稿。发现矛盾时引用实际材料定位，记录选用依据或尚未裁决的冲突。输出放 `/app/output`，中间文件放 `/app/work`。

```sh
S=/skills/weekly-skill/scripts
mkdir -p /app/work /app/output
cd /app/work
python3 -B "$S/contract.py" /input/case.json > inputs.json
python3 -B "$S/deck.py" inspect "$TEMPLATE" template.json  # 使用实际路径
python3 -B "$S/deck.py" inspect "$START" start.json        # 有起始稿时
python3 -B "$S/review.py" extract "$PAPER" pages           # PDF 论文
```

先保存带原始 `case_id` 和所需 `output_contract` 字段的阶段结果，按契约标记已完成、材料缺失、无法判断和运行失败。优先完成证据齐备的核心页及可编辑稿，至少预留最后约四分钟用于实际渲染、逐页修订和结果核对。脚本示例见 [METHOD.md](METHOD.md)，提供的字段和页数只是示范。

## 从证据编排页序

1. 写出听众要回答的问题，用几句结论标题串起研究动机、足以解释结果的方法、主要结果与局限。只读标题能复述这条主线。按时长分配每页秒数并试讲。把次要细节移入备注。综述交代证据覆盖和分歧，理论研究交代适用假设与边界，实验研究交代比较条件、分母和指标方向。
2. 逐页锁定主张及每个关键证据的真实文件、物理页、印刷页（若不同）、章节或图表/子图号和源数据行列。用 `supports` 说明证据支持该页的哪项主张或对象，用短原句、数据单元或图中可复核特征表明依据。关键数值用 `bindings` 关联正确的组别、指标、单位、来源和条件，用 `comparison` 核对方向。核实绝对差与相对变化、样本与观察单位、误差定义以及作用范围。区分观测、作者解释、示意和已有工作。图中未读到的精确点值保持未知。
3. 读 PDF 图及原图注，回看双栏、扫描、数学符号、负号、上下标或断行区域。需要 OCR 时逐项回看。图证保留图号、面板、坐标、图例、标尺、单位和结果相关条件。只有图片时保留原图，正文、图注和结论仍做原生文本，记录图本身的编辑边界。原始数据可用时，要求编辑的定量图表优先保留原生对象或以核对过的数据重建。
4. 每页用 `role, claim, seconds, notes, evidence, uncertainty` 记录主线。备注单独写读图顺序、取舍理由、过渡和必要的限制，避免逐句照读。固定页数时用任务书确定封面、问答和附录是否计数。证据定位保留在映射中，页脚或备注也按案例的可见署名要求落位。

## 用真实母版和起始稿制作

- 局部改稿以原始 `start` 为基底，给定模板时同时写在 `template`，原稿要求冻结的完整页用 `immutable_pages`。用 `edits` 按源页、对象 id、唯一原片段和理由修改。改动数值须给出成稿对应对象的完整预期文本或单元格及定位，必要时同步图表、正文、备注和源映射。保持未改对象、关联、版式及页序。脚本仅支持现有原生文字的同段替换。新增对象或修改工作簿数据时用可用的编辑器保存到副本，再独立核对。
- 整稿编排以实际模板为基底，通过 `layout` 和 `idx` 使用真实版式及占位符。核查模板样例页是否含母版没有的标识、页脚或对象，题目要求保留时从样例页保留。`from_pages` 和 `change` 说明源页去向和改因，`removed` 记录删除/合并。文本占位优先保持模板的框、字号和颜色，空间不足先缩短文本或换允许的版式。优先保存 logo、主题、表格单元格、图表缓存、内嵌工作簿和备注的相应对象。必要的框覆盖记录原因，随后检查导出。

```sh
python3 -B "$S/run.py" plan.json /app/output/talk.pptx
```

命令使用未展开的计划文件。PPTX 按案例实际文件名保存。默认运行会尽量保留阶段结果及检查单，`--strict` 用于二次复核。若需要另一渲染器，先用 `--build-only`，从本版真实导出，再用同一计划和路径追加 `--pdf 实际预览.pdf`。其他编辑器制作后可独立运行 `verify.py`、`fidelity.py` 和 `review.py`。`fidelity.py` 报告母版、版式、主题、尺寸、字体部件及冻结页与关联对象的字节差异。对 Office 重存引发的差异复查语义与渲染。

## 逐页复核并交付

按 `*.evidence.check.json`、`*.verify.json`、`*.fidelity.json`、`*.changes.json` 和 `*.review.json` 同页核对成品。实际打开全部 PDF/PNG 页，检查页序、尺寸、字体替代、裁切、遮挡、最小字与图例、图表读数、logo/页脚和讲稿归属。对照原材料复核主张、组别、单位和不确定性，保留问题、修改及复查结果。改动后重新导出。无法目检时记录实际检查覆盖面和受影响页。任何自动检查通过都需要语义和视觉复核。

按原始 `output_contract` 填 `result.json`，保留 `case_id` 类型和所有要求的嵌套字段。核对每个路径能定位交付区真实文件，并记录源文件标识、成品与 PDF/PNG、逐页证据、模板/字体/渲染器版本、必要回放指令、修订、状态及不确定项。运行 `python3 -B "$S/contract.py" /input/case.json /app/output/result.json` 后逐字段回对任务书。关键材料缺失时交付可用的部分和影响范围。加密或损坏的 PDF 请求可读副本，先完成其余证据齐备的页。缺模板、版式或字体时记录缺失项及允许的处理，只有案例允许才采用替代。缺渲染器时保留可编辑源并明确导出失败。最后确认实际成品和预览来自同一版本。
