# Synthetic apparatus/route example

此目录只提供一个**绘图接口示例**。`source.md` 顶部已明确它是非实证合成 fixture；
`diagram-ir.json` 的五个阶段与连接全部来自本目录合成输入，不代表实验发现、正式固定案例、
对照白板或平台评分。

文件：

- `source.md`：合成输入，明示五个阶段的顺序与「正向物料流」图例；
- `diagram-ir.json`：结构化的实体—连接—步骤—图例，每条都带 quote/locator/source。

最小执行（Skill 安装到 `/skills/weekly-skill` 后）：

```bash
export SKILL=/skills/weekly-skill
export PYTHONUTF8=1
python "$SKILL/scripts/plan_diagram.py" "$SKILL/examples/synthetic-apparatus/diagram-ir.json" --out /app/work/ex-layout.json
python "$SKILL/scripts/render_diagram.py" "$SKILL/examples/synthetic-apparatus/diagram-ir.json" /app/work/ex-layout.json --outdir /app/work/ex --prefix figure03
python "$SKILL/scripts/verify_diagram.py" "$SKILL/examples/synthetic-apparatus/diagram-ir.json" --svg /app/work/ex/figure03.svg --png /app/work/ex/figure03.png --pdf /app/work/ex/figure03.pdf --layout /app/work/ex-layout.json --out /app/work/ex-verify.json
```

生成的 SVG/PNG/PDF 只在运行时产生，不进入提交包；SVG 含可编辑 `<text>` 与
`<metadata id="source-map">` 来源映射。
