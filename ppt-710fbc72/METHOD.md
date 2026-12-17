# 操作说明 · 1.0

适合有真实目标模板的科研组会、答辩、跨学科限时报告。输入和成稿可含二进制；Skill 安装目录只有文本。脚本由本项目编写，按 ECMA-376 Transitional 格式读写，路径相对当前工作目录解析。使用可独立取得的本地文件，不抓取外链，不运行宏。

## 部署与复跑

Python 3.9+ 标准库即可检查模板和生成文件。PDF 预览用 LibreOffice Impress 7+ 的 soffice 或 libreoffice 命令及 PyMuPDF 1.23+，或 Poppler 的 pdftotext、pdftoppm、pdfinfo、pdffonts。Linux 可用发行版包 `apt install libreoffice-impress poppler-utils fontconfig fonts-noto-cjk`，可选虚拟环境 `python -m pip install pymupdf jsonschema`。扫描件另需 Tesseract 和相应语言包。优先使用环境已有工具。无需网络服务。字体须有使用授权；迁移前 `fc-match '字体全名'`，发现回退时记录原字体、实际字体与受影响页。可用 Noto Sans CJK SC / Liberation Sans 等本地可用字族做显式回退，重审字宽、缺字、行数和对比度。

最小调用示例（虚构的计时数据，只说明接口）。将本目录设为 S，另建工作目录，复制一份自有标准 PowerPoint 主题的空白演示为 template.pptx。模板需有标题页与双栏内容页；实际编号以 inspect 为准。示例只在这一步假设布局 1/4，标题 idx 0，副标题和左栏 1，右栏 2，页码 12。若不同，按清单调整 plan.json，缺页码槽可依模板规范用 box。

```sh
S=/skills/weekly-skill
mkdir -p /app/work/demo
cd /app/work/demo
cp "$S/example/"* .
# 在此放入 template.pptx
python3 -B "$S/scripts/deck.py" inspect template.pptx inventory.json
python3 -B "$S/scripts/deck.py" build plan.json out/talk.pptx
python3 -B "$S/scripts/review.py" out/talk.pptx
```

示意输出（非正式案例）为 `out/talk.pptx` 两页，第二页含可编辑数据表和备注；`talk.evidence.json` 的 pages[1].evidence[0] 指向 source.txt 的 Table 1，派生值为 30−24=6 s；`talk.layout.json` 记录页码、继承与偏差；导出成功时有 `talk.pdf`、`talk-preview/page-*.png`；`talk.review.json` 汇总逐页核验。用 `review.py out/talk.pptx --pdf out/talk.pdf` 可核对独立导出件，须另记引擎及版本。正式任务应按原契约改文件名、写 result.json。

## 数据接口

`inspect 输入.pptx 清单.json` 同时给出版式、占位符、母版、主题字体及色值、原稿逐页正文、对象、关系路径和备注。layout 的键按文件尾号，不是 UI 序号。box 为页面百分数 [左,上,宽,高]，EMU 除以 12700 得 pt。继承框估算只到主母版同类型槽，非矩形、旋转、组合对象、复杂主题以原件渲染为准。原稿图像可用 Python zipfile 按 slides[].links 中的 ppt/media/... 读取，保留图像本体和原裁切含义；核验被隐藏的部分是否适合展示。

`build 计划.json 输出.pptx` 从目标母版重排全册。计划示例见 example。额外字段随计划归档，可加源文件哈希、难点和选择理由。顶层 template 指模板实际路径，expected_count 是含封面总页数，seconds 为时长上限。styles 按角色给默认属性。每页写 layout、claim、seconds、notes、evidence、uncertainty、items；evidence 每条最少 source（真实路径）、locator（章/表/图/行列），PDF 和 PPTX 声明 page（物理页从 1 起），可写 quote、calculation、panel、crop、tolerance 和支持的 claim_id。引文仅做同页归一化子串检查，不证明蕴含。角色名称自由，title/footer/folio/subtitle 自动比较同版式位置和样式。保留原页到新页、原始编号到展示编号双向映射。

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

**保留模式。** 仅做局部修订、必须保留动画或原生对象时，不能直接运行 build 覆盖现稿。复制原件，用 zipfile 和 XML 在指定 slide 的现有 a:r/a:t 上定点改文，保留 rPr、占位、备注、关系和对象 ID。模板和原件母版不同时优先用整册迁移并记录不支持项。若版式依赖样例页独有图形、页脚或不可丢的动效，在工作副本补迁相关 XML 和对应关系再复查。不可将临时修改写入原件。未成功保留的特性列入偏差表。

## 量化检查与修复

1. 先按模板的字体、留白、字号和强调色。文字过长先删重复解释、移细节至讲稿、换宽槽或双栏，再调整段间距。没有明确规范时可从标题 32、正文 22、图注 16 pt 起，以 2 pt 为阶梯，正文低于 18 或图注低于 14 应回到信息取舍。不是固定门槛。脚本按字符宽估算行数，只预警显式字号；未设字号的继承文本必须看最终渲染。用相对亮度比 (L亮+0.05)/(L暗+0.05) 辅助审查，普通文字优先达到 4.5，大字 3。图线除颜色外配文字、点型或线型。
2. `review.py extract source.pdf pages` 按物理页提取，`review.py crop source.pdf 5 32 90 530 420 fig.png` 用 PDF 左上角点坐标 x0 y0 x1 y1 输出 216 dpi 图。先定位原图边界，裁切工具会提示截断词与邻边文字。位图文字不能靠此判断，须看四边。无 PyMuPDF 时用 `pdftoppm -f 5 -l 5 -singlefile -r 216 -x 96 -y 270 -W 1494 -H 990 -png source.pdf fig`。扫描页可用 `tesseract fig.png stdout -l eng+chi_sim` 并回看字形。PNG/JPEG 不拉伸；矢量图若需光栅化，保存原矢量来源、比例和分辨率。检查最小标注和误差棒，必要时拆面板，禁止改变坐标尺度。
3. review 记录成品哈希、主题、页数、版式链、讲稿、图像摘要、文本、来源和跨页漂移。PyMuPDF 可追加坐标、最小字号、实际字体和图片框核查。Poppler 模式须另看文字边缘与图片。查看 pdffonts 的 emb、sub 和名称，与指定字体及主题比对。抽查标题和图例字形；字体替代不能只看 PDF 有文本就放行。若有两种引擎，各导出一次同尺寸图，逐页比较关键区域，避免将抗锯齿差误判为内容差。PNG 来源与 PDF 相同不算独立交叉验证。
4. 保存每页记录 `旧页/对象 → 新页/版式/idx → 证据 → 预期与容差 → 实测 → 偏差/动作 → 复测 → 未知项`。图号、单位与主张方向必须吻合，数值按原文精度，推导显示公式；视觉差可按模板容差或声明合理理由。自动检测重叠超过 1 pt、图片低于 120 ppi、图片框差约 4 pt 会提示，均需判读。检查 PDF 页数、每页标题与顺序、备注在 PPTX 中归属正确，讲稿不应误印进普通幻灯片 PDF。
5. 构建报错依页号修正未知 idx、超界框、损坏媒体或外链依赖；无适用版式时在最接近的版式用明确框并记录。导出使用独立用户配置，150 秒超时；返回 2 表示部分完成。检查工具是否存在、输入和输出路径、字体及日志，修正后重试一次或用可用的另一引擎。不得以手工画 PDF、源论文截图或旧版预览替代。脚本不自动断言科学结论、对比增益或正式通过。
6. 保留生成命令、脚本版本、源及最终哈希、渲染器和字体环境、运行秒数、标记页与返工页、失败记录。若有合法对照，固定输入、设备、检查口径和时限，同时报告分子分母、各页配对差值、失败数及无法比较项；无对照不估算提升。维护时仅在副本更新规则，以两种宽高比、缺槽、错误 PDF 和原生图表回归。
