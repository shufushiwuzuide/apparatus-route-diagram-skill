# 实验装置图与技术路线图：实体—连接—步骤—流向的结构化中间表示 + 分层可编辑导出

## 好任务

科研人员要把「装置怎么搭、步骤怎么走、物料从哪来到哪去、技术路线分几个阶段」画成一张别人
能看懂的图。这类图不是装饰：每个部件、每条管路、每个箭头都对应真实实验条件，错一个连接
方向、漏一个关键单元，读者对整套方案的理解就会偏。现有 Agent 的典型失败不是画不出来，而是
「画得像却不对」——部件名对不上、管路凭空补齐、流向反向、步骤编号错位、图例颜色不一致，
且交付物常只有一张栅格截图，没有可编辑源文件，字体未嵌入导致中文成方框，改一个标注都得重画。

本作品选择「从材料解析出『实体—连接—步骤—流向』的结构化中间表示，再据此布图与自检」作为
明确问题。它交付：每个元素可追溯（quote/locator/source）、连接端点与流向有校验、一次渲染出
**分层可编辑 SVG + 匹配 PNG/PDF（+ 可选 PPTX）**，图表用真实数据绘制，对既有源图可做
source-preserving 最小就地编辑，并能被他人复跑出同一张图。不负责数据分析、数值拟合或判断
实验方案科学合理性。

## 好作品

使用者在 `/input` 提供任务说明与科研材料。Skill 流程：

1. **解析**：从材料逐条提取实体、连接、步骤、流向、图例与图表数据（`chart_type` +
   `data_encoding` + `x_labels`），每条绑定 quote/locator/source，生成 `diagram-ir.json`
   （schema `apparatus-route-diagram/1.0`）。
2. **校验与布图**：`plan_diagram.py` 画前拒绝悬空连接端点、断号步骤、缺失证据、图例键
   不一致、chart 缺真实数据或 x_labels 不对齐；通过后计算确定性布局 `layout.json`（技术路线/
   流程单列自上而下、装置图平衡网格 ×≈√n、图表按 constraints 画布；内容在画布内水平居中，
   画布宽度由内容实际宽度决定；`geometry_hint`/`route_offset`/`waypoints` 可覆盖同侧平行连线
   的错开与走线）。
3. **渲染**：`render_diagram.py` 用 matplotlib 作确定性第一渲染源，后处理成**分层 SVG**
   （frame/entities/relations/steps/title/legend/chart 命名 `<g>` 层）+ 可编辑 `<text>` +
   每元素 gid + `<metadata id="ir-embed">` 内嵌完整 IR，再经**导出转换链**（rsvg-convert →
   cairosvg → inkscape）重导出字体嵌入的 PNG/PDF（matplotlib 兜底），`--pptx` 追加可编辑
   PPTX 镜像。标题与图例居中；跨行/跨列连接优先走正交折线并自动避开与其它实体框相交的走法
   （两条候选 L 形都相交时退回直线），显式 `waypoints` 按给定折点绘制；图表 y 轴按峰值留
   ≥18% 余量，保证最高柱的数值标签不被裁切。
4. **读回**：`verify_diagram.py` 重开 SVG 核对 gid/分层/文本/完整 IR 元数据、PNG 尺寸、PDF 头，
   并做版面自检（实体框两两不重叠、标签宽度不超出所属框，以 warning 报出），再核对图表系列
   与数据值。
5. **就地编辑**：`edit_source.py` 对既有 SVG 做 `relabel`/`recolor`/`remove`/`add_text_annotation`
   的最小就地编辑，只改列出的元素、其余逐字节保留，自动备份原图并记录 before/after sha256 与
   edit_log，再用同一转换链重导出 PNG/PDF。
6. **结果**：`result.json` 保留 case_id 与全部 `output_contract` 字段，加 sources/uncertainty/
   change_records，登记 SVG/PNG/PDF/PPTX/IR/layout/验证/编辑报告路径，并在根目录放
   `<case_id>_` 前缀主图副本。

核心资源：`SKILL.md`、`references/ir-schema.md`（字段与校验码）、`references/limitations.md`、
8 个脚本（`diagram_ir`/`plan_diagram`/`render_diagram`/`verify_diagram`/`edit_source`/
`smoke_diagram`/`init_result`/`check_result`）、两个显式合成示例（技术路线 + 柱状图）。
依赖 `matplotlib`/`numpy`/`Pillow`（平台 scientific-python）；`rsvg-convert`/`cairosvg`/
`inkscape`/`python-pptx` 可选，缺失时降级并记录。SVG/PNG/PDF/PPTX 只在运行时生成，不进入
只允许文本的提交包。

## 好效果

本地合成回归覆盖：IR 校验通过；确定性布局（内容居中、装置图平衡网格）；SVG+PNG+PDF（+PPTX）
一次渲染且读回通过；SVG 含命名分层与完整 IR 元数据、可编辑 `<text>`；柱状图按 `data_encoding`
真实数据绘制且每系列每点带 gid，y 轴按峰值留余量；跨行连接的正交折线避开了其它实体框；
source-preserving 编辑（改标签/改色）成功且未改元素逐字节保留；PNG 尺寸≈画布×DPI、PDF 头有效；
版面自检在长标签与重叠框上正确报出 `label_may_overflow` / `boxes_overlap`；悬空连接、断号步骤、
缺失证据、非法实体角色、图例缺证据等负面输入均被非零拒绝。

本作品在同输入、同材料、同软件版本下相对基础 Agent 的图稿准确性与效率增益，应由平台三案例、
三重复的实际对照得出；合成示例明确标注**非官方案例答案、非白板、非对照**，不以文字自述替代。

公开作品与入口见同目录 `GITHUB_URL.txt`；调用顺序、输入输出、失败处理见 `SKILL.md`。
