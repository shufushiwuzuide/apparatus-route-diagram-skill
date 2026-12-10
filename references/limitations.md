# 适用范围与限制

## 适用场景

- 从装置清单、装配说明、方法段落、工艺描述提取「实体—连接—步骤—流向」并画成装置图、
  机制图、流程图或技术路线图；从数据表画柱/线/散点图（`chart_type` + `data_encoding`）；
- 需要每一元素可溯源（quote/locator/source）并可复跑（同一 IR 同一图）的场景；
- 需要同时交付分层可编辑 SVG + 匹配 PNG/PDF（+ 可选 PPTX），且字体/分辨率/画布/转换器
  有记录的场景；
- 需要对既有 SVG 图稿做 source-preserving 最小就地编辑（改标签/改色/删除/加标注）的场景。

## 不适用场景

- 数据分析、数值拟合或从数据推断新结论；
- 判断实验方案本身科学合理性；
- 论文排版、期刊投稿格式适配；
- 没有源材料的凭空示意图或装饰性插画。

## 依赖

- Python 科学绘图栈：`matplotlib`、`numpy`、`Pillow`（平台 scientific-python 提供）。
- 导出增强（可选，缺失时降级并记录）：`rsvg-convert`/`cairosvg`/`inkscape`（PNG/PDF 转换链）、
  `python-pptx`（PPTX 镜像）。matplotlib 始终作为确定性兜底，保证 SVG/PNG/PDF 可产出。
- CJK 字体：运行时 `font-discovery` 提供；检测不到时如实写入渲染报告，不静默出方框。

## 失败与不确定处理

- 悬空连接、断号步骤、缺失证据、chart 缺真实数据、chart_type 非法、x_labels 与 points
  不对齐：`plan_diagram.py` 非零退出并报码，不布图。
- 材料缺失/歧义/冲突、接口信息冲突、画布溢出、字体缺失、导出失败、编辑 op 匹配不到元素：
  写入 uncertainty 与 change_records，分列 partial 或失败，不冒名完成。
- `edit_source.py` 只改 ops 列出的元素，其余逐字节保留；原图自动备份，任何未要求的内容
  不得删除。
- 技术读回（gid/分层/尺寸/PDF 头/字体/转换器）不认证科学正确性；实体名称数量、连接方向、
  步骤顺序、图例一致性、数据值与来源一致由 LLM Judge 做最终科学判断。

## 已知边界

- 布局是确定性网格/流程排布（可选 `geometry_hint`/`route_offset`/`waypoints`），不保证与
  源论文原图视觉一致；原图重绘与否由任务决定。
- 布局会在画布内水平居中，装置图用 ×≈√n 的平衡网格；跨行/跨列连接优先走正交折线，并只在
  两种 L 形走法都不与其它实体框相交时才折线，否则退回直线，因此它不是完整的最短路径/避障
  布线器，密集复杂拓扑仍可能出现折线绕行或直线交叠。
- 版面自检只报 `boxes_overlap`、`label_may_overflow` 这类可测量的几何问题，不判断语义上的
  连接是否合理。
- matplotlib 的 CJK 加粗在部分字体上会回退到常规字重（仅影响字重，不影响内容与可编辑性）。
- 合成示例 `examples/synthetic-apparatus/`、`examples/synthetic-chart/` 仅用于接口与回归，
  不是官方案例答案、白板或对照。
- 官方三案例、三重复的实际表现与增益以平台评分为准，不以文字自述替代。
