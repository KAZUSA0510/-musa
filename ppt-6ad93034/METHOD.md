# 操作说明 · 2.0

适合有真实目标模板的科研组会、答辩、跨学科限时报告。输入和成稿可含二进制；Skill 安装目录只有文本。本版本在同一作者的 ppt-710fbc72 模板工具基础上扩展，按 ECMA-376 Transitional 格式读写，路径相对当前工作目录解析。使用可独立取得的本地文件，不抓取外链，不运行宏。

## 部署与复跑

Python 3.9+ 标准库即可检查模板和生成文件。PDF 预览用 LibreOffice Impress 7+ 的 soffice 或 libreoffice 命令及 PyMuPDF 1.23+，或 Poppler 的 pdftotext、pdftoppm、pdfinfo、pdffonts。Linux 可用发行版包 `apt install libreoffice-impress poppler-utils fontconfig fonts-noto-cjk`，可选虚拟环境 `python -m pip install pymupdf jsonschema`。扫描件另需 Tesseract 和相应语言包。优先使用环境已有工具。无需网络服务。字体须有使用授权；迁移前 `fc-match '字体全名'`，发现回退时记录原字体、实际字体与受影响页。可用 Noto Sans CJK SC / Liberation Sans 等本地可用字族做显式回退，重审字宽、缺字、行数和对比度。

最小调用示例（虚构的计时数据，只说明接口）。将本目录设为 S，另建工作目录。示例用 python-pptx 1.0.2 在本地创建空模板，可用自有标准 PowerPoint 主题演示替换。模板需有标题页与双栏内容页；实际编号以 inspect 为准。示例只在这一步假设布局 1/4，标题 idx 0，副标题和左栏 1，右栏 2，页码 12。若不同，按清单调整 plan.json，缺页码槽可依模板规范用 box。

```sh
S=/skills/weekly-skill
mkdir -p /app/work/demo
cd /app/work/demo
cp "$S/example/"* .
python3 -c "from pptx import Presentation; Presentation().save('template.pptx')"
python3 -B "$S/scripts/deck.py" inspect template.pptx inventory.json
python3 -B "$S/scripts/run.py" plan.json out/talk.pptx

```

示意输出（非正式案例）为 `out/talk.pptx` 两页，第二页含可编辑数据表和备注；`talk.evidence.json` 的 pages[1].evidence[0] 指向 source.txt 的 Table 1，派生值为 30−24=6 s；`talk.layout.json` 记录页码、继承与偏差；导出成功时有 `talk.pdf`、`talk-preview/page-*.png`；`talk.review.json` 汇总逐页核验。用 `review.py out/talk.pptx --pdf out/talk.pdf` 可核对独立导出件，须另记引擎及版本。正式任务应按原契约改文件名、写 result.json。

## 数据接口

`inspect 输入.pptx 清单.json` 同时给出版式、占位符、母版、主题字体及色值、原稿逐页正文、对象、关系路径和备注。layout 的键按文件尾号，不是 UI 序号。box 为页面百分数 [左,上,宽,高]，EMU 除以 12700 得 pt。继承框估算只到主母版同类型槽，非矩形、旋转、组合对象、复杂主题以原件渲染为准。原稿图像可用 Python zipfile 按 slides[].links 中的 ppt/media/... 读取，保留图像本体和原裁切含义；核验被隐藏的部分是否适合展示。

`build 计划.json 输出.pptx` 从目标母版重排全册。计划示例见 example。仅用于已展开的计划，含绑定时优先用 run.py。额外字段随计划归档，可加源文件哈希、难点和选择理由。顶层 template 指模板实际路径，expected_count 是含封面总页数，seconds 为时长上限。styles 按角色给默认属性。每页写 layout、claim、seconds、notes、evidence、uncertainty、items；evidence 每条最少 source（真实路径）、locator（章/表/图/行列），PDF 和 PPTX 声明 page（物理页从 1 起），可写 quote、calculation、panel、crop、tolerance 和支持的 claim_id。引文仅做同页归一化子串检查，不证明蕴含。角色名称自由，title/footer/folio/subtitle 自动比较同版式位置和样式。保留原页到新页、原始编号到展示编号双向映射。

每个 item 包含 role、idx 或 box，另选下列一种内容。实例属性覆盖 styles。idx 必须来自当前版式，每槽仅用一次。文字只给 idx 会保留几何继承。idx 与 box 并用时保留占位身份但覆盖框。缺少合适槽才用独立 box；记下原因。文本默认取消项目符号，bullet=true 使用继承列表。pt、bold、color（主题名或 #RRGGBB）、latin、ea、align（l/ctr/r）、anchor（t/ctr/b）可选。folio 自动写原生页码。图片等比居中，表格填框。allow_overlap 仅限有意重叠并说明原因。

```json
[
  {"role":"title","idx":0,"text":"研究问题"},
  {"role":"figure","idx":1,"image":"panel.png","alt":"原图号、面板和读图要点"},
  {"role":"caption","box":[6,80,85,7],"pt":14,"text":"原文图号与单位"},
  {"role":"data","idx":2,"table":[["组别","n"],["示例","5"]],"widths":[2,1],"pt":18},
  {"role":"chart","idx":3,"native":{"file":"start.pptx","page":2,"frame":1}}
]
```

以上为分散语法片段，不表示同一页。原生迁移的 frame 是指定页顶层 graphicFrame 从 1 起的序号，支持标准表和内嵌工作簿图表。检查数据缓存、公式、图例、主题和工作簿能否打开；特殊样式表、SmartArt、外链和活动对象不保证迁移。不要猜读曲线点值。原文只有图片时保留原图并说明可编辑边界；要求全可编辑时按原始数据重建并校对，数据缺失则如实标为部分完成。

## 从源值到演讲备注

正式执行阶段使用预装工具。复跑示例可在自己的环境中先安装 `python -m pip install python-pptx==1.0.2`，Excel 引文可选 `openpyxl>=3.1`。脚本本体不依赖示例的 python-pptx。示例的 source.txt 是虚构计时记录，plan.json 的两个来源值通过 `{{prior}}`、`{{current}}` 复用于表格与备注，`{{saving}}` 由十进制减法产生。用 `python3 -B "$S/example/check.py"` 在临时目录独立回归示例，检查组件无需 Office，实际渲染另做。

```json
{
  "bindings": {
    "prior": {"source":"source.txt","locator":"Table 1","quote":"Old 30 s.","value":"30"},
    "current": {"source":"source.txt","locator":"Table 1","quote":"New 24 s.","value":"24"},
    "saving": {"op":"-","args":["prior","current"],"unit":"s"}
  }
}
```

- `bindings` 可省略，放在顶层，先定义输入再定义派生值。`quote` 必须命中声明的来源页，`value` 按字符串保留精度，避免将 24 中的 4 当成独立值。多个数在同一句时，手工核对对象、条件和单位。计算参数为无单位数字字符串，明确同量纲后才计算。支持 +、-、*、/ 和 pct_change（从第一项变为第二项的相对变化百分数），`places` 使用十进制四舍五入。分母为零即停止。百分号和计量单位在文本中明确写出。误差、置信区间、有效数字和方向须另查。
- CSV 可用 `{"source":"runs.csv","locator":"New / Time (s)","cell":[3,2],"value":"24"}`，行列从 1 起并计入表头，TSV 另设 `delimiter` 为制表符。PDF、PPTX 和 XLSX 的 quote 指向从 1 起的物理页、幻灯片或工作表，必须填 `page`。DOCX 提取段落，Excel 读取缓存结果，缺缓存不得猜算。表数据有合并单元、公式或多行时核对原件。图证即便无引文也要有位置和人工核查说明。
- 每页提供真实 evidence。若引用绑定值，展开器会补充直接及间接的值来源。`python3 -B "$S/scripts/evidence.py" plan.json ready.json` 可单独预检，不写 PPT。`*.check.json` 汇总引文命中、超时、未找到来源的数值等。数字扫描包括页主张、文本、表格与计划讲稿，图像像素、图表缓存和组合公式不在扫描范围。参考文献号、范围、计时、聚合表或百分号可能触发误报，逐条说明原因。不能用空引文、裁剪数字或降低精度清除告警。

## 局部修改与版本对照

整稿迁移中，顶层 `start` 指向原稿。输出页填 `"from_pages":[2,3],"change":"合并相同设置下的两组对照"`，新增页用空列表。删除旧页在顶层注明 `"removed":{"4":"与第 3 页重复且无新增数据"}`。同一旧页可拆到多页。`*.changes.json` 索引旧页到新页、原文与实稿、对象、备注、证据反向查找和被删除页。未解释的缺页会告警。

局部修订保留原文件。以示例的第一版为输入，新建 changes.json 即可演示小范围修改。

```json
{
  "start":"out/talk.pptx",
  "edits":[
    {"page":2,"id":3,"old":"Old","new":"Prior","reason":"统一表格术语"},
    {"page":2,"part":"notes","old":"first run","new":"prior run","reason":"同步讲稿"}
  ]
}
```

```sh
python3 -B "$S/scripts/edit.py" changes.json revision/talk.pptx
```

独立 edit.py 只写 PPTX 和 `*.diff.json`。要全流程复核，给 changes.json 增补 case_id、expected_count、seconds 以及 `pages`，每页至少有 role、claim、seconds、完整的更新后 notes、evidence、uncertainty，按需指定 layout 和 items。用 `run.py changes.json revision2/talk.pptx` 改稿与审查。若沿用旧版计划，要同时修正 items 和讲稿，防止拿旧预期检查新稿。

`id` 是 inspect 的顶层对象 id，并非占位符 idx。`page` 从 1 开始。可用 `start_sha256` 锁定底稿。指定片段在所在页或对象中必须唯一，按列表依次操作；不能跨段或覆盖自动字段。原生表格、文本框、已有备注支持同段跨 run 定位，替换文字采用首个 run 的样式，其余节点保留。复杂混合样式需缩小片段并复核。签名包、宏、SmartArt、组合图的内部选择、增删页、新增备注、修改图表引用及外链工作簿不适用此模式。文件中的旧缩略图不代表正式导出，以重新渲染为准。恢复时从未改动的原件和上一次计划再跑。

## 文件与运行边界

`run.py` 在指定 PPTX 旁原子保存每阶段已有的文件，写入时间、命令、脚本及产物摘要、检查请求、版式差异和来源。新一轮使用新目录，保留原始计划。运行记录中 seconds 从当次调用开始计时。直接执行 run.py 时会尝试 LibreOffice。渲染器缺失仍保留已生成稿件和错误记录；若改用另一引擎，先以 `--build-only` 构建，导出后在原命令上换成 `--pdf 实际文件.pdf`。此模式比对原计划、展开计划和成稿摘要，仍需核实 PDF 真由本版导出。若模板以 POTX 交付，按实际母版读取，成稿统一 PPTX。Office 旧格式先用副本转换。缺有效母版时先报告，只有任务允许才用替代主题，并标为部分完成。

正式输出按案例字段整理。可把 `*.changes.json` 中的 page、role、from_pages、change、expected_claim 和证据与 `*.review.json` 同页的 master、layout、export、flags 拼接，再补人工判定、修订原因和不确定性。图片、脚本日志及附加清单按案例许可保留。`contract.py` 对常用 required、properties、type 和数组约束作部分校验，装有 jsonschema 时可校验无外部引用的常规 JSON Schema。描述式字段与文件语义需要逐项人工比对。

## 量化检查与修复

1. 先按模板的字体、留白、字号和强调色。文字过长先删重复解释、移细节至讲稿、换宽槽或双栏，再调整段间距。没有明确规范时可从标题 32、正文 22、图注 16 pt 起，以 2 pt 为阶梯，正文低于 18 或图注低于 14 应回到信息取舍。不是固定门槛。脚本按字符宽估算行数，只预警显式字号；未设字号的继承文本必须看最终渲染。用相对亮度比 (L亮+0.05)/(L暗+0.05) 辅助审查，普通文字优先达到 4.5，大字 3。图线除颜色外配文字、点型或线型。
2. `review.py extract source.pdf pages` 按物理页提取，`review.py crop source.pdf 5 32 90 530 420 fig.png` 用 PDF 左上角点坐标 x0 y0 x1 y1 输出 216 dpi 图。先定位原图边界，裁切工具会提示截断词与邻边文字。位图文字不能靠此判断，须看四边。无 PyMuPDF 时用 `pdftoppm -f 5 -l 5 -singlefile -r 216 -x 96 -y 270 -W 1494 -H 990 -png source.pdf fig`。扫描页可用 `tesseract fig.png stdout -l eng+chi_sim` 并回看字形。PNG/JPEG 不拉伸；矢量图若需光栅化，保存原矢量来源、比例和分辨率。检查最小标注和误差棒，必要时拆面板，禁止改变坐标尺度。
3. review 记录成品哈希、主题、页数、版式链、讲稿、图像摘要、文本、来源和跨页漂移。PyMuPDF 可追加坐标、最小字号、实际字体和图片框核查。Poppler 模式须另看文字边缘与图片。查看 pdffonts 的 emb、sub 和名称，与指定字体及主题比对。抽查标题和图例字形；字体替代不能只看 PDF 有文本就放行。若有两种引擎，各导出一次同尺寸图，逐页比较关键区域，避免将抗锯齿差误判为内容差。PNG 来源与 PDF 相同不算独立交叉验证。
4. 保存每页记录 `旧页/对象 → 新页/版式/idx → 证据 → 预期与容差 → 实测 → 偏差/动作 → 复测 → 未知项`。图号、单位与主张方向必须吻合，数值按原文精度，推导显示公式；视觉差可按模板容差或声明合理理由。自动检测重叠超过 1 pt、图片低于 120 ppi、图片框差约 4 pt 会提示，均需判读。检查 PDF 页数、每页标题与顺序、备注在 PPTX 中归属正确，讲稿不应误印进普通幻灯片 PDF。
5. 构建报错依页号修正未知 idx、超界框、损坏媒体或外链依赖；无适用版式时在最接近的版式用明确框并记录。导出使用独立用户配置，150 秒超时；返回 2 表示部分完成。检查工具是否存在、输入和输出路径、字体及日志，修正后重试一次或用可用的另一引擎。不得以手工画 PDF、源论文截图或旧版预览替代。脚本不自动断言科学结论、对比增益或正式通过。
6. 保留生成命令、脚本版本、源及最终哈希、渲染器和字体环境、运行秒数、标记页与返工页、失败记录。若有合法对照，固定输入、设备、检查口径和时限，同时报告分子分母、各页配对差值、失败数及无法比较项；无对照不估算提升。维护时仅在副本更新规则，以两种宽高比、缺槽、错误 PDF 和原生图表回归。


