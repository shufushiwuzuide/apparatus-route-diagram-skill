---
name: apparatus-route-diagram
description: Turn research materials (apparatus lists, protocol paragraphs, workflow descriptions) into a source-bound editable scientific diagram — an experimental setup, mechanism, flowchart or technical route — with every entity, connection, step and flow traced to a quote/locator, rendered once to a layered editable SVG plus matching PNG and PDF, and verified by re-opening the actual files. Use when asked to draw an apparatus schematic, technical route, mechanism or process flowchart from given material, or to fix/edit such a figure while preserving its sources. Requires actual source reading and real SVG/PNG/PDF exports, not decorative illustration or data analysis.
---

# 实验装置图与技术路线图（科研绘图，保留可编辑来源）

本 Skill 负责把**给定科研材料 → 可编辑、可溯源、可复跑的科研图稿**（装置图、机制图、
流程图或技术路线图），核心是先把材料解析成「实体—连接—步骤—流向」的**结构化中间表示**，
校验通过后再布图与自检。它不负责数据分析/数值拟合、不判断实验方案科学合理性、不负责
论文排版或期刊格式适配。

最邻近的非触发请求：只做数据分析图、只做装饰性插画、只写论文正文、或没有源材料的凭空
绘图——这些不应把本 Skill 的可溯源流程当作替代。

运行位置：`/input/case.json` 与 task.md 是实际输入；工作目录 `/app/work`；最终源文件、
导出件与结构化结果在 `/app/output`。平台把本 Skill 安装到 `/skills/weekly-skill`。
单案例预算 64 requests / 900 s / 16384 tokens。尽早写保底 `result.json`，不把预制正式
案例内容放进资源。

```bash
export SKILL=/skills/weekly-skill
export PYTHONUTF8=1
mkdir -p /app/work /app/output
find /input -maxdepth 3 -type f -print
cat environment/resources.yaml
python "$SKILL/scripts/init_result.py" --case /input/case.json --work /app/work --output /app/output
```

`init_result.py` 镜像 case 原始 `output_contract`，不以后来的默认键替换原契约；只认可实际
`case_id/caseId/id/caseID`（含 `case` 对象内字段），缺失则 `case_id:null` 并写理由。

## 1. 从材料解析实体、连接、步骤与流向

先通读任务与全部材料（PDF/文本/表格/已有图），再决定要画哪种图
（`apparatus`/`flowchart`/`technical_route`/`chart`/`mechanism`）。**逐条提取并逐条绑定来源**：

- **实体（entities）**：部件、容器、试剂、样品、阶段、里程碑等。名称必须与材料逐字一致，
  同类部件用不同 id 区分（如 `pump_a`、`pump_b`），数量以材料为准。
- **连接（relations）**：实体间的接口/管路/依赖。`from`/`to` 必须指向已有实体，不凭空补连接；
  `kind` 取 material/energy/information/mechanical/control/data；`direction` 取
  forward/reverse/bidirectional。
- **步骤（steps）**：工艺/路线编号，编号必须是 1..N 连续序列，与正文顺序逐条一致；
  并行支路、循环回流、废料出口、终止条件若材料没有，就不画，并写入 uncertainty。
- **流向**：箭头方向、线型、颜色必须表达真实的物料/能量/信息流向，不得反向或断头。
- **图例（legend）**：每种用到的 kind/direction 都要有 key/label 条目，图例颜色/线型与图面一致。
- **数据编码（data_encoding / parameters）**：图表必须用材料的真实数值，数值逐字保留精度并出现在
  source quote；`chart_type` 取 bar/line/scatter，`x_labels` 与 points 一一对应。装置图、机制图与
  技术路线图用顶层 `parameters` 把材料里的数值画到对应部件上（`label`+`value`+`unit`+`attach_to`），
  quote 必须逐字包含该数值与单位；没有数值就留空并在 uncertainty 里说明，不按领域常识补一个数。

每个元素都要有 `evidence:{quote, locator, source}`。quote 是材料原句片段，locator 是
章节/页码/图表位置，source 是文件名。缺失、歧义、冲突、无法判断分别记录，不补造。

结构化中间表示 schema 见 [references/ir-schema.md](references/ir-schema.md)，字段与校验码
的权威实现是 `scripts/diagram_ir.py`。生成 `/app/work/diagram-ir.json`。

## 2. 校验与布图

```bash
python "$SKILL/scripts/plan_diagram.py" /app/work/diagram-ir.json --out /app/work/layout.json
```

`plan_diagram.py` 先校验 IR：悬空连接端点、断号步骤、缺失证据、图例键与用到的 kind 不一致、
chart 缺真实数据等都会非零退出并报码。校验通过后按 IR 计算**确定性布局**（技术路线/流程图
单列自上而下，装置图按平衡网格 ×≈√n 避免孤立换行框；`geometry_hint` 可显式覆盖），并把内容
**在画布内水平居中**（画布宽度由内容实际宽度决定，不留单侧大片空白），输出 `layout.json`。
同一 IR 永远得到同一布局，保证可复跑。

## 3. 一次渲染出 SVG + PNG + PDF + PPTX（分层可编辑 + 转换链）

```bash
python "$SKILL/scripts/render_diagram.py" /app/work/diagram-ir.json /app/work/layout.json \
  --outdir /app/output --prefix <figure_id> --dpi 300 --pptx
```

以 matplotlib 作为**确定性第一渲染源**，再后处理成**分层 SVG**（frame/entities/relations/steps/
title/legend/chart 命名 `<g>` 层），`<text>` 保持可编辑（`svg.fonttype=none`），每个实体/连接/步骤/
图例/数据系列都有稳定 gid，并把**完整 IR 嵌入 `<metadata id="ir-embed">`**（SVG 自包含、可据此复跑）。
标题与图例居中；跨行/跨列的连接优先走**正交折线**（L 形），并自动避开与其它实体框相交的走法，
明确写了 `waypoints` 时按给定折点绘制，否则才是直线；箭头方向按 `direction` 表达，双向/反向边保留
双端箭头。图表 y 轴按峰值留 ≥18% 余量，保证最高柱/点的数值标签不被裁掉。PDF 嵌 TrueType 字体
（`pdf.fonttype=42`）；PNG/PDF 再经**导出转换链**（rsvg-convert → cairosvg → inkscape）用专用矢量
转换器重导出以保证字体嵌入,matplotlib 文件作为确定性兜底。`--pptx` 追加可编辑 PPTX 镜像
（python-pptx 可用时）。渲染报告含画布、DPI、CJK 字体名、所用 PNG/PDF 转换器、分层清单与 PPTX 状态。

## 4. 独立读回与导出检查

```bash
python "$SKILL/scripts/verify_diagram.py" /app/work/diagram-ir.json \
  --svg /app/output/<figure_id>.svg --png /app/output/<figure_id>.png \
  --pdf /app/output/<figure_id>.pdf --layout /app/work/layout.json --dpi 300 \
  --out /app/output/verification.json
```

重开 SVG 作 XML 解析，核对每个实体/连接/步骤/图例/数据系列的 gid 存在、`<text>` 可编辑、
分层 `<g>` 存在、`<metadata id="ir-embed">` 完整 IR 存在；检查 PNG 尺寸与画布×DPI 一致、
PDF 头有效；再做**版面自检**：实体框两两不重叠、每个标签宽度不超出所属框。版面自检以 warning
报出（`boxes_overlap` / `label_may_overflow`），提示改布局或缩短标签，不冒充科学判断。
打开 PNG 逐项目检：部件名称与数量、连接方向、步骤编号、图例颜色线型、有无断头/反向/溢出、
数据值与刻度。技术检查通过不证明科学正确性，最终科学判断由 LLM Judge 完成。

## 5. 编辑既有图稿（source-preserving）

若任务是修改/重绘**既有源图**，两条路径：

1. **IR 层重绘**：把原图全部实体与连接先完整提取进 IR（不遗漏），只做任务要求的改动，
   重新校验、布图、渲染；旧图不覆盖。
2. **最小就地编辑**（`edit_source.py`，只改列出的元素、其余逐字节保留）：

```bash
python "$SKILL/scripts/edit_source.py" /app/work/edits.json \
  --outdir /app/output --dpi 300 --report /app/output/edit-report.json
```

`edits.json` = `{source, ops[]}`；ops 支持 `relabel`/`set_text`/`recolor`/`remove`/
`add_text_annotation`，每条带 `selector`（按 id 或文本定位）、`reason`、`basis`。脚本自动备份
原图（`*-before.svg`）、记录 before/after sha256 与逐条 edit_log、并用同一转换链重导出 PNG/PDF。
改动写入 change_records；任何未要求的内容不得删除，超出最小编辑能力的结构变化诚实标出。

## 6. 结构化结果

```bash
python "$SKILL/scripts/check_result.py" --case /input/case.json --result /app/output/result.json
```

`result.json` 保留 `case_id` 与全套原 `output_contract` 字段，加 sources/uncertainty/
change_records；把可编辑 SVG、PNG、PDF（+PPTX）、`diagram-ir.json`、`layout.json`、
`verification.json`、`render-report.json`（+ `edit-report.json`）的路径写入对应契约字段。
`completed` 要有产物与验证支持；材料缺失/解析失败/导出失败分列 partial 或失败状态，不冒名完成。
对每个案例在 `/app/output/` 根再放一份带 `<case_id>_` 前缀的主图副本，便于评审直接找到。

## 最小调用示例与边界

`examples/synthetic-apparatus/`（五阶段技术路线）与 `examples/synthetic-chart/`（柱状图）是
显式合成的 fixture，不是官方案例、白板或平台得分；其中阶段与数值只与自身 source 绑定。

```bash
python "$SKILL/scripts/plan_diagram.py" "$SKILL/examples/synthetic-apparatus/diagram-ir.json" --out /app/work/ex-layout.json
python "$SKILL/scripts/render_diagram.py" "$SKILL/examples/synthetic-apparatus/diagram-ir.json" /app/work/ex-layout.json --outdir /app/work/ex --prefix figure03 --pptx
python "$SKILL/scripts/plan_diagram.py" "$SKILL/examples/synthetic-chart/diagram-ir.json" --out /app/work/ex-chart-layout.json
python "$SKILL/scripts/render_diagram.py" "$SKILL/examples/synthetic-chart/diagram-ir.json" /app/work/ex-chart-layout.json --outdir /app/work/ex-chart --prefix figure04 --pptx
python "$SKILL/scripts/smoke_diagram.py" --work /app/work/smoke
```

适用范围、依赖、失败处理见 [references/limitations.md](references/limitations.md)。
