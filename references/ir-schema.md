# 结构化中间表示 schema 与校验码

本文档补充 `SKILL.md`。字段的权威实现是 `scripts/diagram_ir.py`（`validate`），本文只作索引。

## schema：apparatus-route-diagram/1.0

顶层字段：

| 字段 | 含义 |
|---|---|
| `schema` | 固定 `apparatus-route-diagram/1.0` |
| `figure_id` | 图编号，如 `figure03` |
| `figure_kind` | apparatus / flowchart / technical_route / chart / mechanism |
| `title` + `title_evidence` | 图标题及其 quote/locator/source |
| `entities[]` | 实体 |
| `relations[]` | 连接 |
| `steps[]` | 步骤（flowchart/technical_route 必需） |
| `legend[]` | 图例 |
| `data_encoding[]` | 图表真实数据（chart 必需） |
| `chart_type` | bar / line / scatter（chart 时必需） |
| `constraints` | `canvas_width_in/height_in/target_dpi`（chart 的画布以它为准） |

实体字段：`id`（稳定 slug）、`label`（材料原名称）、`role`（part/container/source/sink/
waste/instrument/sample/reagent/stage/milestone/input/output/branch/terminus/other）、
可选 `geometry_hint:{x,y,w,h}`、`evidence:{quote,locator,source}`。

连接字段：`id`、`from`/`to`（必须指向实体 id）、`kind`（material/energy/information/
mechanical/control/data）、`direction`（forward/reverse/bidirectional）、可选 `label`、
`route_offset`（同侧平行连线垂直错开）、`from_frac`/`to_frac`（端点错开）、`waypoints`
（[x,y] 显式走线）、`evidence`。

步骤字段：`id`、`number`（1..N 连续）、`entity_id`（可选，绑定实体）、`text`、`evidence`。

图例字段：`key`（与 relation kind 对齐）、`label`、`evidence`。

数据编码字段：`series`、`points[]`（数值）、可选 `x_labels[]`（与 points 一一对应）、
`evidence`；`chart_type` 在顶层。

参数标注字段（装置/流程图上的数值编码，顶层可选 `parameters`）：`id`（稳定 slug）、
`label`（量名，如 flow rate / temperature）、`value`（有限实数）、`unit`（显式单位，无量纲用 ""）、
`attach_to`（必须是已存在的实体 id，数值画在该部件框内）、`evidence:{quote,locator,source}`，
且 quote 必须**逐字**包含 `value` 的写法与 `unit`。它对应评分要素「数据编码」：图表用
`data_encoding`，装置/机制/路线图用 `parameters`。

## 校验错误码（diagram_ir.validate）

参数标注：`parameters_not_list`、`parameter_not_object`、`parameter_id_invalid`、
`duplicate_parameter_id`、`parameter_label_missing`、`parameter_value_invalid`、
`parameter_unit_missing`、`parameter_attach_invalid`、`parameter_value_not_verbatim`、
`parameter_unit_not_verbatim`。

结构：`schema_mismatch`、`figure_id_missing`、`title_missing`、`figure_kind_invalid`、
`entities_missing`、`entity_id_invalid`、`duplicate_entity_id`、`entity_label_missing`、
`entity_role_invalid`、`relations_not_list`、`relation_id_invalid`、`relation_kind_invalid`、
`relation_direction_invalid`、`steps_missing`、`step_number_invalid`、`step_sequence_broken`、
`step_text_missing`、`data_missing`、`data_series_missing`、`data_points_missing`、
`data_point_invalid`。

溯源：`evidence_missing`、`evidence_quote_missing`、`evidence_locator_missing`、
`evidence_source_missing`（每个实体/连接/步骤/图例/数据都必须有）。

连接：`relation_endpoint_missing`（from/to 悬空，即凭空补连接）。

警告（不阻断）：`entity_label_duplicated`、`relation_self_loop`、`legend_missing`、
`legend_key_unused`、`data_point_not_in_quote`。

## 布图规则（plan_diagram.layout）

- 技术路线/流程图：单列自上而下，顺序 = 步骤编号顺序；未绑步骤的实体按清单顺序接续。
- 装置图/机制图：网格（最多 4 列，行主序，索引 0 在左上）。
- 图表：每实体一列。
- `geometry_hint` 显式覆盖；箭头锚点按两盒相对方位取最近边（水平优先）。
- 画布：标题在上（自动换行），图例在底部，实体区居中；宽度取实体右边界 + 边距。
- 确定性：同一 IR 永远得到同一 `layout.json`，可复跑。

## 渲染与导出

- 确定性第一渲染源 matplotlib；`svg.fonttype=none` 保持 `<text>` 可编辑。
- 后处理成**分层 SVG**：`layer-frame`/`layer-entities`/`layer-relations`/`layer-steps`/
  `layer-title`/`layer-legend`/`layer-chart` 命名 `<g>` 层，完整 IR 嵌入 `<metadata id="ir-embed">`。
- `pdf.fonttype=42` 嵌 TrueType 字体；PNG/PDF 经**导出转换链**（rsvg-convert → cairosvg →
  inkscape）重导出以保证字体嵌入，matplotlib 兜底；`--pptx` 追加可编辑 PPTX 镜像。
- CJK 字体自动检测（Noto Sans CJK 系列优先），检测不到写入渲染报告而非静默方框。
- chart 图用 `data_encoding` + `chart_type` 画柱/线/散点，每系列每点带 gid，刻度用 `x_labels`。

## 读回检查（verify_diagram）

`svg_parses`（含可编辑 `<text>` 计数）、`svg_layers`（命名分层存在）、`elements_present`
（实体/连接/步骤/图表系列/标题 gid 齐备）、`png_resolution`（尺寸≈画布×DPI）、`pdf_valid`
（%PDF 头）、完整 IR 元数据存在（缺失为警告）。技术检查不认证科学正确性。

## 就地编辑（edit_source）

对既有 SVG 做最小就地编辑：`relabel`/`set_text`/`recolor`/`remove`/`add_text_annotation`，
只改列出的元素、其余逐字节保留；自动备份原图、记录 before/after sha256 与逐条 edit_log
（reason/basis），并用同一转换链重导出 PNG/PDF。
