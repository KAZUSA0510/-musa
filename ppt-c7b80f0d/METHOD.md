# 操作说明 · 3.1

适合有真实目标模板的科研组会、答辩、跨学科限时报告。输入和成稿可含二进制；Skill 安装目录只有文本。本版本在同一作者的 ppt-710fbc72 模板工具基础上扩展，按 ECMA-376 Transitional 格式读写，路径相对当前工作目录解析。使用可独立取得的本地文件，不抓取外链，不运行宏。

## 3.0 关键接口

运行时只需要本目录。常规输入、生成和结构回读可用 Python 3.9+ 标准库，PDF 解析与导出依赖见下文。先从 `example/plan.json` 仿写。当前独立版在上一版源码上实现，部署不需要旧目录或外部 Skill。保留原始计划，运行命令一律传原计划，`*.evidence.json` 是展开快照。路径从启动命令的工作目录解析，输入使用绝对路径最稳妥。正式运行不执行样例。

使用 `contract.py` 检查交付物时，纯字段名列表默认每项必交。`fields` 数组中的对象可用 `required: false` 或 `optional: true` 标明选填。显式的必填清单优先。描述式契约和带特殊封装的字段请直接核对原文。脚本只检查字段及常用类型约束，不能代替对交付路径和内容的核查。

### 把数值绑定到组别和单位

Excel 示例为 `{"source":"runs.xlsx","page":2,"cell":[3,2],"locator":"Measurements!B3","group":"New","header":"Time (s)","unit":"s"}`。工作表和行列都从 1 起算。工作表名称不占数据行，表头计入行号。读取的是原始缓存值，百分比格式、舍入和公式有效性需与工作簿核对。

```json
{
  "bindings": {
    "a": {"source":"time.csv","locator":"A 行 / Time (s)","cell":[2,2],"group":"A","header":"Time (s)","metric":"time","unit":"s","condition":"same device"},
    "b": {"source":"time.csv","locator":"B 行 / Time (s)","cell":[3,2],"group":"B","header":"Time (s)","metric":"time","unit":"s","condition":"same device"},
    "gap": {"op":"-","args":["a","b"],"unit":"s"}
  }
}
```

当 A 大于 B 时，在页内写 `"comparison":{"left":"a","relation":">","right":"b","difference":"gap"}`，允许 `>`、`<` 和 `=`。difference 可省略，若给出必须是两项相减的非负绝对差，按未舍入值验证。相对变化用 pct_change 单独展示。检查语义时还要确认指标是越大越好还是越小越好。每页多项比较可拆成多个派生绑定，comparison 只校验主比较。绑定差值后，脚本在主张和标题等短文本中尝试核对常见直接比较词和组名，例如“加盖杯高出”和“新组少用”。只支持部分紧邻数字的单位及同义词。比较词省略、否定、嵌套比较、自由改写、复杂单位和没用绑定的文本须人工核对。

- CSV/TSV 默认第一列为行组别，第一行为列名。`group_col`、`header_row` 可指定其他一基位置。group、header、unit 为可选断言，分别核查原组别、原列名和单位。unit 应确实出现在值或列名中。展示表格默认把第一列视为组别、第一行视为标题，使用 `[["Group","Time (s)"],["A","{{a}}"],["B","{{b}}"]]`。翻译或简写时明确声明 `display_group` 和 `display_header`。复杂多级表先人工厘清行列和合并关系。
- 文字来源使用短且完整的 quote 和 value。group 必须唯一，组名后第一个数就是目标值，unit 要紧随数值。若句中有其他数字夹在中间，缩小引文，或改用表格单元、图证和人工判定。不要把有歧义的句子简化成不存在的原引文。数值运算前核对 metric、condition 和 unit，填写后脚本检查一致性。研究本身比较不同条件时写明共同的控制条件，组间差异放到组名或另加说明。
- 展开前保存的绑定位置可核对标题、表格、论点、备注与限制。对确需语义判断的内容，保留 claim_type、证据范围、推断理由、反例。claim_type 为 causal 时给 causal_basis。outline 会列出每页标题、主张、时间和复核提示。按每分钟 260 个中文字符和 135 个英文词估算，超过分配时间 20% 时提示试讲，无语音合成也无实测语速承诺。

### 图表、对象和导出

给迁移图表的 item 增加 `"series":[[["A","{{a}}"],["B","{{b}}"]]]`，最外层按图表在页面 XML 中出现的顺序及系列顺序列出，每个系列由成对的分类与数值组成。常规分类图或散点图回读缓存和原稿中内嵌工作簿的字节摘要。多级分类、动态公式、缺失点、外链和无缓存图表需单独复核。相同的工作簿只能说明迁移时未改变，不能证明原始公式正确。仅有位图时不要伪造数值。标明图号、面板、分组、采样单位和误差区间类型。核对黑白打印下的图例区分度，新增数据图不用颜色作为唯一编码。

`verify.py deck.pptx` 独立检查内部关系、内容类型、重复 ID、备注回链和表格类型。可加 `--plan deck.evidence.json --out checks.json` 核查图表。未进行完整 XSD 验证。定点修订指定对象时，items 可以只列待查表格，使用 `id` 定位现有对象。PDF 审查按原生表格单元区域统计词中心，对比每格文本。字体替换、行高变化和阅读顺序均可能误报，合并表格需目视复核。保留真实导出和复查意见。

`run.py` 默认尽早保存成稿，使用 `--strict` 时证据预检、回读、映射或导出待复核会返回 3；渲染缺失时返回 2。严格模式下有预检疑点先读 `*.evidence.check.json` 再修订。`review` 需复核，`partial` 表示未完成，`automated_checks_passed` 仅表示自动检查通过。执行异常从 `*.run.json` 定位阶段。复跑使用全新目录。

### 本地对照

`python3 -B example/compare.py --report checks.json` 在内存注入 12 个错误并运行两项正常对照，无需额外库。对早期版本用 `--engine 旧版Skill目录` 指向含 scripts 的根目录。两个版本在相同计划上逐例比较，旧版存在漏检时返回 1。`example/check.py` 另查结构、可编辑性和图表，需 python-pptx。若评估真实使用增益，固定相同模型、输入、模板、任务和预算，分别记录每次页级错误、返工页、用时与未交付项，再比较重复运行分布。脚本单元测试不代表 Agent 或正式评测增益。

## 部署与复跑

Python 3.9+ 标准库即可检查模板和生成文件。PDF 预览用 LibreOffice Impress 7+ 的 soffice 或 libreoffice 命令及 PyMuPDF 1.23+，或 Poppler 的 pdftotext、pdftoppm、pdfinfo、pdffonts。Linux 可用发行版包 `apt install libreoffice-impress poppler-utils fontconfig fonts-noto-cjk`，可选虚拟环境 `python -m pip install pymupdf jsonschema`。扫描件另需 Tesseract 和相应语言包。优先使用环境已有工具。无需网络服务。字体须有使用授权；迁移前 `fc-match '字体全名'`，发现回退时记录原字体、实际字体与受影响页。可用 Noto Sans CJK SC / Liberation Sans 等本地可用字族做显式回退，重审字宽、缺字、行数和对比度。

最小调用示例（虚构的计时数据，只说明接口）。将本目录设为 S，另建工作目录。示例用 python-pptx 1.0.2 在本地创建空模板，可用自有标准 PowerPoint 主题演示替换。模板需有标题页与双栏内容页；实际编号以 inspect 为准。示例只在这一步假设布局 1/4，标题 idx 0，副标题和左栏 1，右栏 2，页码 12。若不同，按清单调整 plan.json，缺页码槽可依模板规范用 box。

```sh
S=/skills/weekly-skill
mkdir -p /app/work/demo
cd /app/work/demo
cp "$S/example/plan.json" "$S/example/source.txt" .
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

### 核对指定模板与冻结页

同时给出 `template` 与 `start` 时，脚本以 `template` 核对成品尺寸、实际版式到母版的链、主题、关联媒体及字体部件。`layout` 使用 inspect 的版式键。只有任务指定完整原页须保持时才填 `immutable_pages`（原稿一基页号列表）。以 `from_pages` 建立唯一映射。局部编辑默认保持原页序。检查会沿冻结页关联核对备注、图表与内嵌数据。若文件由编辑器重存或重编号，差异也可能来自序列化。检查具体对象与渲染后记录影响。

`python3 -B "$S/scripts/fidelity.py" plan.json talk.pptx talk.fidelity.json` 可单独审查已制作的稿件。`run.py` 自动保存同类报告，并将证据、成稿回读和版本对照的提醒传播至最终运行状态。普通 PDF 出现告警时仍保留文件，逐页给出复核结论。检查脚本使用 Python 3.9 或以上版本。渲染用评测环境提供的 LibreOffice Impress 或案例指定的引擎，PDF/PNG 审查支持 PyMuPDF 或 Poppler。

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

在 `run.py` 中，修改幻灯片上的数字时，同一页的 `items` 应逐一列出目标对象的 `id`、`role` 及改后的完整 `text` 或 `table`。例如标题改为“耗时减少 6 s”时，填 `{"id":2,"role":"title","text":"耗时减少 {{saving}} s"}`，替换操作也指向实际对象 2。只填替换片段无法验证整行、表头和单位，严格模式会要求补齐。讲稿按原生备注正文核对，排除日期、页码和页脚。保留原有补充说明时要把它们写入预期讲稿。无标准正文占位符时需人工确认。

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




